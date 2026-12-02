"""Claude Code CLI 経由の接続(サブスクリプションの使用量で動かす)。

`claude -p`(ヘッドレスモード)を毎回起動して呼ぶ。llm.LLM と同じメソッドを持つので
navi.py からはどちらを使っているか区別しない。

  * 認証は Claude Code のログイン(Pro / Max などのサブスクリプション)を使う。
    ANTHROPIC_API_KEY が環境にあると CLI はそちらを優先するので、子プロセスからは外す
  * --safe-mode: CLAUDE.md・フック・プラグイン・MCP などの個人設定を読み込まない
  * --tools "": ツールを一切使わせない(ファイルやコマンドには触れない)
  * --system-prompt-file: Claude Code 既定のシステムプロンプトを、ナビの人格で置き換える
  * --no-session-persistence: 会話ごとのセッションを Claude Code の履歴に残さない

注意: Anthropic のドキュメントは、自作アプリには API キーを使うよう求めている。
自分専用のアプリでの使用量の扱いは明記されていない。README の注意書きを参照。
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from typing import Any, Dict, Iterator, List, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError

from .config import Config
from .llm import CoachResult, Reflection, SleepResult

T = TypeVar("T", bound=BaseModel)

TRANSLATE_SYSTEM = ("You translate English chat messages into natural, casual Japanese for a "
                    "Japanese learner of English. Output only the Japanese translation, "
                    "nothing else. If the message is already Japanese, output it unchanged.")


class CLIError(RuntimeError):
    """CLI が失敗した(未ログイン・上限到達など)。message は画面にそのまま出す。"""


def find_cli(configured: str = "") -> Optional[str]:
    """claude の実行ファイルを探す。設定 → PATH → デスクトップアプリ同梱の順。"""
    if configured:
        return configured if os.path.exists(configured) else None
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        pattern = os.path.join(local, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe")
        found = glob.glob(pattern)
        if found:
            def ver(p: str):
                v = os.path.basename(os.path.dirname(os.path.dirname(p)))
                return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))
            found.sort(key=lambda p: (ver(p), os.path.getmtime(p)))
            return found[-1]
    return None


def _child_env() -> Dict[str, str]:
    env = dict(os.environ)
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(k, None)
    return env


def auth_status(cli: str) -> Dict[str, Any]:
    try:
        out = subprocess.run([cli, "auth", "status"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30, env=_child_env())
        return json.loads(out.stdout)
    except Exception as exc:
        return {"loggedIn": False, "error": str(exc)}


def login_command(cli: str) -> str:
    return "claude auth login" if shutil.which("claude") else f'& "{cli}" auth login'


def _describe_cli_error(text: str, cli: str = "claude") -> str:
    t = (text or "").strip()
    low = t.lower()
    if "not logged in" in low or "/login" in low:
        return (f"Claude Code にログインしていません。PowerShell で {login_command(cli)} を実行して、"
                "サブスクリプションのアカウントでログインしてください。")
    if "limit" in low and ("usage" in low or "reached" in low or "hit" in low):
        return "サブスクリプションの使用量の上限に達しました。リセットされるまでお待ちください。 (" + t + ")"
    return "Claude Code CLI エラー: " + (t[:300] or "原因不明")


class ClaudeCodeLLM:
    def __init__(self, cfg: Config, cli_path: Optional[str] = None,
                 cli_cmd: Optional[List[str]] = None):
        self.cfg = cfg
        if cli_cmd:                      # テスト用: [python, fake_cli.py] など
            self.cli_cmd = list(cli_cmd)
        else:
            cli = cli_path or find_cli(cfg.claude_cli_path)
            if not cli:
                raise CLIError("Claude Code CLI (claude) が見つかりません。インストールするか、"
                               "talk_data/config.json の claude_cli_path に場所を書いてください。")
            self.cli_cmd = [cli]
        self.cli = self.cli_cmd[-1]
        # CLI はカレントディレクトリの設定を探しに行くので、プロジェクト外の空フォルダで動かす
        self.workdir = os.path.abspath(cfg.file("cli_work"))
        os.makedirs(self.workdir, exist_ok=True)
        self.timeout = 240.0

    # ------------------------------------------------------------------
    def _base_args(self, system_file: str, effort: str) -> List[str]:
        return [*self.cli_cmd, "-p",
                "--safe-mode",
                "--tools", "",
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--no-session-persistence",
                "--model", self.cfg.model,
                "--effort", effort,
                "--system-prompt-file", system_file]

    def _system_file(self, text: str) -> str:
        fd, path = tempfile.mkstemp(dir=self.workdir, prefix="sys_", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def _popen(self, args: List[str]) -> subprocess.Popen:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=self.workdir, env=_child_env(),
                                text=True, encoding="utf-8", errors="replace",
                                creationflags=flags)

    def _run_json(self, system: str, prompt: str, effort: str,
                  schema: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """1 回呼んで、最後の result イベント(JSON)を返す。"""
        sys_file = self._system_file(system)
        try:
            args = self._base_args(sys_file, effort) + ["--output-format", "json"]
            if schema is not None:
                args += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
            proc = self._popen(args)
            try:
                out, err = proc.communicate(prompt, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise CLIError("Claude Code CLI が時間内に応答しませんでした。")
            try:
                res = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
            except json.JSONDecodeError:
                res = {}
            if not res or res.get("is_error"):
                raise CLIError(_describe_cli_error(res.get("result") or err or out, self.cli))
            return res
        finally:
            _silent_remove(sys_file)

    # ------------------------------------------------------------------
    def stream_reply(self, system: List[Dict[str, Any]],
                     messages: List[Dict[str, Any]]) -> Iterator[str]:
        sys_text = "\n\n".join(b["text"] for b in system)
        prompt = render_conversation(messages)
        sys_file = self._system_file(sys_text)
        args = self._base_args(sys_file, self.cfg.reply_effort) + [
            "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
        proc = self._popen(args)
        killer = threading.Timer(self.timeout, proc.kill)
        killer.start()
        got_text = False
        final: Dict[str, Any] = {}
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(prompt)
            proc.stdin.close()
            for line in proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ev.get("type") == "stream_event":
                    inner = ev.get("event") or {}
                    delta = inner.get("delta") or {}
                    if inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                        text = delta.get("text", "")
                        if text:
                            got_text = True
                            yield text
                elif ev.get("type") == "result":
                    final = ev
            proc.wait(timeout=30)
        finally:
            killer.cancel()
            if proc.poll() is None:
                proc.kill()
            _silent_remove(sys_file)
        if final.get("is_error") or not final:
            err = proc.stderr.read() if proc.stderr else ""
            raise CLIError(_describe_cli_error(final.get("result") or err, self.cli))
        if not got_text:
            # 部分メッセージが来なかった場合(古い CLI など)は最終結果をまとめて返す
            text = (final.get("result") or "").strip()
            yield text or "Hmm, let's talk about something else. What else is on your mind?"

    # ------------------------------------------------------------------
    def _parse(self, model: Type[T], system: str, prompt: str, effort: str) -> Optional[T]:
        schema = model.model_json_schema()
        res = self._run_json(system, prompt, effort, schema)
        data = res.get("structured_output")
        if data is None:
            data = _extract_json(res.get("result") or "")
        if data is None:
            return None
        try:
            return model.model_validate(data)
        except ValidationError:
            return None

    def reflect(self, system: str, transcript: str) -> Optional[Reflection]:
        return self._parse(Reflection, system, transcript, self.cfg.reflect_effort)

    def sleep(self, system: str, material: str) -> Optional[SleepResult]:
        return self._parse(SleepResult, system, material, self.cfg.sleep_effort)

    def coach(self, system: str, text: str) -> Optional[CoachResult]:
        return self._parse(CoachResult, system, text, self.cfg.reflect_effort)

    def structured(self, system: str, text: str, schema: Type[T]) -> Optional[T]:
        return self._parse(schema, system, text, self.cfg.reflect_effort)

    def translate(self, text: str) -> str:
        res = self._run_json(TRANSLATE_SYSTEM, text, "low")
        return (res.get("result") or "").strip() or "(翻訳できませんでした)"


# ---------------------------------------------------------------------------
def render_conversation(messages: List[Dict[str, Any]]) -> str:
    """CLI には 1 本のプロンプトしか渡せないので、会話履歴を台本の形にして渡す。"""
    if not messages:
        return ""
    *past, last = messages
    lines: List[str] = []
    if past:
        lines.append("Conversation so far (you are 'you'):")
        for m in past:
            who = "operator" if m["role"] == "user" else "you"
            lines.append(f"{who}: {m['content']}")
        lines.append("")
    lines.append("The operator now says:" if last["role"] == "user" else "Latest:")
    lines.append(str(last["content"]))
    lines.append("")
    lines.append("Write only your next spoken reply to the operator, nothing else.")
    return "\n".join(lines)


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _silent_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
