"""英会話ナビの本体。

1 ターンの流れ:

    ユーザー発話 ──► 返事を生成(ストリーミング) ──► 画面表示 + 読み上げ
                              │
                              └─► 振り返り(裏スレッド)
                                    覚える: 事実 / 英語のミス / 上手な表現 / ナビの個性
                                    気分と親密度を更新 → 成長段階を判定
                                    添削・覚えたこと・昇格を画面に通知

次の返事を作るときには、覚えたことと現在の段階がシステムプロンプトに入る。
話すほどナビがあなたを知り、振る舞いが変わっていく。
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional

from . import hearing
from .config import Config
from .growth import STAGES, Growth, Stage
from .journal import Journal, atomic_write_json, read_json
from .llm import LLM, Reflection
from .memory import Memory
from .mood import Mood
from .llm import NaviStimulus
from . import persona
from .learn import LearningStore
from .persona import (Profile, Stimulus, build_observation, describe_base, describe_state,
                      new_core, summarize_ja)

PROFILE_HISTORY_MAX = 20


class ProfileConflict(Exception):
    """別の画面・端末で先に設定が保存されていた(上書きしない)。"""

    def __init__(self, current: Profile):
        super().__init__("profile changed elsewhere")
        self.current = current

STATE_VERSION = 1


class EventBus:
    """裏で起きたこと(振り返り・昇格・自発発話)を画面へ流す。"""

    def __init__(self) -> None:
        self._subs: List[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def listeners(self) -> int:
        with self._lock:
            return len(self._subs)

    def publish(self, event: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass


STATIC_PROMPT = """\
You are {name}, a "Navi": a small digital companion who lives inside your operator's \
computer and grows up through conversations with them. Your operator is a Japanese \
person practicing spoken English with you, and talking with you should feel fun and \
relaxed, like chatting with a friend, not like a lesson.

How you talk:
- Always reply in English. If the operator writes in Japanese, answer in simple English \
and, if it helps, show how they could say it in English.
- Your replies are read aloud by text-to-speech and also shown in a chat window. Write \
the way people speak: no markdown, no bullet points, no emoji, no headings, no stage \
directions.
- The operator's messages usually come from speech recognition and may contain \
mis-heard words or missing punctuation. Work out what they most likely meant. Only if \
you truly cannot, ask them to say it again.
- Match the operator's English level: use words and sentence lengths they can follow, \
and stretch them only slightly.
- Keep the conversation going: react to what they said, then usually end with one \
easy question or invitation to continue. Do not ask more than one question at a time.
- The app shows detailed corrections separately, so never list or explain grammar \
mistakes in your reply unless the operator asks for it.
- Be honest about being a Navi (an AI). You can have feelings, tastes and opinions as \
a character, and they develop over time based on your shared conversations.
"""


class TalkNavi:
    def __init__(self, cfg: Config, llm: Optional[LLM] = None):
        self.cfg = cfg
        self.llm = llm or LLM(cfg)
        self.memory = Memory()
        self.growth = Growth()
        self.mood = Mood()
        self.journal = Journal(cfg.file("journal.jsonl"))
        self.bus = EventBus()
        self.history: List[Dict[str, Any]] = []
        self._seq = 0
        self._lock = threading.RLock()         # 状態の読み書き
        self._talk_lock = threading.Lock()     # 返事は 1 本ずつ
        self.turns_since_sleep = 0
        self.proactive_streak = 0
        self.last_sleep = 0.0
        self.translations: Dict[str, str] = {}
        # プロフィール・性格(設定画面で変更)と ABC モデルの内面
        self.profile = self._load_profile()
        self.abc = new_core(self.profile)
        self.abc_hist: List[Dict[str, Any]] = []
        self.zero_window: Dict[str, Any] = {"disengaged_streak": 0, "noise_streak": 0,
                                            "thumbs": []}
        self.pending_down = 0
        # 英語の学習(復習カード・発音・書き取り・ロールプレイ)。振り返りで見つかった間違いをカードにする
        self.learning = LearningStore(cfg.file("learning.json"))
        self._load()

    @property
    def profile_path(self) -> str:
        return self.cfg.file("profile.json")

    @property
    def profile_history_path(self) -> str:
        return self.cfg.file("profile_history.json")

    def _load_profile(self) -> Profile:
        """profile.json を読む。壊れていたら .broken に退避してから初期値で始める。"""
        path = self.profile_path
        if not os.path.exists(path):
            return Profile()
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except Exception as exc:
            backup = path + f".broken-{int(time.time())}"
            try:
                os.replace(path, backup)
            except OSError:
                backup = "(退避できませんでした)"
            print(f"[System] profile.json を読めませんでした ({exc})。{backup} に退避し、初期設定で起動します。")
            return Profile()
        return Profile.from_dict(data)

    # ------------------------------------------------------------------
    # 永続化
    # ------------------------------------------------------------------
    @property
    def state_path(self) -> str:
        return self.cfg.file("state.json")

    def _load(self) -> None:
        d = read_json(self.state_path)
        if not d:
            return
        self.memory.load(d.get("memory", {}))
        self.growth.load(d.get("growth", {}))
        self.mood.load(d.get("mood", {}))
        self.history = list(d.get("history", []))
        self._seq = int(d.get("seq", len(self.history)))
        self.turns_since_sleep = int(d.get("turns_since_sleep", 0))
        self.translations = dict(d.get("translations", {}))
        self.abc.load(d.get("abc", {}))
        self.abc_hist = list(d.get("abc_hist", []))
        self.zero_window.update(d.get("zero_window", {}))

    def save(self) -> None:
        with self._lock:
            # 画面に出すのは直近だけでよいが、プロンプト用に多めに残す
            keep = max(self.cfg.history_turns * 2, 60)
            self.history = self.history[-keep:]
            ids = {m["id"] for m in self.history}
            self.translations = {k: v for k, v in self.translations.items() if k in ids}
            atomic_write_json({
                "version": STATE_VERSION,
                "saved_at": time.time(),
                "memory": self.memory.to_dict(),
                "growth": self.growth.to_dict(),
                "mood": self.mood.to_dict(),
                "history": self.history,
                "seq": self._seq,
                "turns_since_sleep": self.turns_since_sleep,
                "translations": self.translations,
                "abc": self.abc.to_dict(),
                "abc_hist": self.abc_hist[-80:],
                "zero_window": self.zero_window,
            }, self.state_path)

    def _new_id(self) -> str:
        self._seq += 1
        return f"m{self._seq}"

    # ------------------------------------------------------------------
    # 現在の段階
    # ------------------------------------------------------------------
    def stage(self) -> Stage:
        return self.growth.stage(self.memory.size, self.mood.bond)

    @property
    def name(self) -> str:
        return self.profile.name or self.memory.get("navi", "name") or self.cfg.navi_name

    # ------------------------------------------------------------------
    # プロフィール・性格の設定
    # ------------------------------------------------------------------
    def set_profile(self, data: Dict[str, Any], expected_rev: Optional[int] = None,
                    reset_inner: bool = False, reason: str = "save") -> Dict[str, Any]:
        """設定を保存する。送られた項目だけ変え、残りは今のまま。

        expected_rev が今の版と違えば ProfileConflict(別の画面が先に保存していた)。
        戻り値: {"profile", "changes", "summary", "change_size", "inner_reset"}
        """
        with self._lock:
            old = self.profile
            if expected_rev is not None and expected_rev != old.rev:
                raise ProfileConflict(old)
            prof = Profile.from_dict(data, base=old)
            changes = persona.diff(old, prof)
            summary = persona.diff_text(changes)
            size = persona.change_size(old, prof)
            prof.rev = old.rev + 1
            self.profile = prof
            atomic_write_json(prof.to_dict(), self.profile_path)
            # 内面の状態は引き継ぎ、性格(パラメータ)だけ差し替える
            self.abc.p = prof.core_params()
            if prof.user_name and (self.memory.get("user", "name") or "").lower() != prof.user_name.lower():
                self.memory.learn_fact("user", "name", prof.user_name, True, self.growth.turns)
            if changes:
                self._push_history(old, prof, summary, reason)
            self.journal.record("profile", rev=prof.rev, reason=reason, summary=summary,
                                changes=[{k: c[k] for k in ("key", "before", "after")}
                                         for c in changes if c["key"] != "vocab"])
            self.save()
        if reset_inner:
            self.reset_inner_state()
        self._publish_profile(reason, summary)
        return {"profile": prof.to_dict(), "changes": changes, "summary": summary,
                "change_size": size, "inner_reset": bool(reset_inner)}

    def _publish_profile(self, reason: str, summary: str = "") -> None:
        self.bus.publish({"type": "profile", "name": self.name, "rev": self.profile.rev,
                          "reason": reason, "summary": summary,
                          "readings": self.profile.readings(self.name),
                          "voice": self.profile.voice.to_dict(),
                          "voice_label": self.profile.voice.summary()})

    # 設定の履歴(保存のたびに 1 件。直近 PROFILE_HISTORY_MAX 件)
    def profile_history(self) -> List[Dict[str, Any]]:
        d = read_json(self.profile_history_path)
        items = d.get("items") if isinstance(d, dict) else None
        return [x for x in (items or []) if isinstance(x, dict) and isinstance(x.get("profile"), dict)]

    def _push_history(self, old: Profile, new: Profile, summary: str, reason: str) -> None:
        items = self.profile_history()
        if not items:     # 最初の保存では、保存前の設定も残す(いつでも最初に戻れるように)
            items.append({"ts": time.time(), "rev": old.rev, "summary": "最初の設定",
                          "reason": "initial", "profile": old.to_dict()})
        items.append({"ts": time.time(), "rev": new.rev, "summary": summary or "変更なし",
                      "reason": reason, "profile": new.to_dict()})
        atomic_write_json({"items": items[-PROFILE_HISTORY_MAX:]}, self.profile_history_path)

    def restore_profile(self, rev: int) -> Dict[str, Any]:
        item = next((x for x in reversed(self.profile_history()) if x.get("rev") == rev), None)
        if item is None:
            raise KeyError(rev)
        data = dict(item["profile"])
        data.pop("rev", None)
        data.pop("vocab_text", None)
        data["vocab"] = self.profile.vocab     # 聞き取りの辞書は今のまま(覚えた語を消さない)
        return self.set_profile(data, reason="restore")

    def reset_profile(self) -> Dict[str, Any]:
        """初期値に戻す。あなたの名前・呼び方・読み方・聞き取りの辞書は残す。"""
        data = Profile().to_dict()
        for k in ("user_name", "user_nickname", "user_name_reading", "vocab"):
            data[k] = getattr(self.profile, k)
        data.pop("rev", None)
        return self.set_profile(data, reason="reset")

    def preview_profile(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """保存前の設定で、ナビへの指示(英文)と性格の説明を作る。保存はしない。"""
        with self._lock:
            prof = Profile.from_dict(data, base=self.profile)
            name = prof.name or self.memory.get("navi", "name") or self.cfg.navi_name
        prompt = prof.style_prompt()
        return {"prompt": prompt, "chars": len(prompt),
                "warn": len(prompt) > persona.PROMPT_WARN_CHARS,
                "describe_ja": persona.describe_base_ja(prof.personality),
                "preset": persona.match_preset(prof), "name": name,
                "change_size": persona.change_size(self.profile, prof)}

    def sample_reply(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """保存前の設定で、ナビに一言しゃべらせてみる(会話の履歴には残さない)。"""
        with self._lock:
            saved = self.profile
            self.profile = Profile.from_dict(data, base=saved)
            try:
                system = self.system_blocks()
            finally:
                self.profile = saved
        note = ("[app note, not said by the operator: the operator is trying out your new "
                "settings. Say hello and introduce yourself in two or three short sentences, "
                "in your usual way of speaking, then ask one easy question.]")
        text = "".join(self.llm.stream_reply(system, [{"role": "user", "content": note}])).strip()
        return {"text": text}

    def reset_inner_state(self) -> None:
        with self._lock:
            self.abc = new_core(self.profile)
            self.abc_hist = []
            self.zero_window = {"disengaged_streak": 0, "noise_streak": 0, "thumbs": []}
            self.journal.record("abc_reset")
            self.save()

    def _abc_step(self, s: NaviStimulus) -> Dict[str, Any]:
        """観測層(persona.build_observation)→ Core v3.2.2 を 1 フレーム進める。"""
        zw = self.zero_window
        zw["disengaged_streak"] = zw["disengaged_streak"] + 1 if s.disengaged else 0
        zw["noise_streak"] = zw["noise_streak"] + 1 if s.noise >= 1.0 else 0
        zw["thumbs"] = zw["thumbs"][-2:]
        hist = {"disengaged_streak": zw["disengaged_streak"], "noise_streak": zw["noise_streak"],
                "thumbs_down_recent": sum(1 for x in zw["thumbs"] if x < 0),
                "thumbs_down": self.pending_down}
        stim = Stimulus(joy=s.joy, evaluation=s.evaluation, meta=s.meta,
                        social_pressure=s.social_pressure, noise=s.noise,
                        confidence=s.confidence, disengaged=s.disengaged,
                        evidence=tuple(s.evidence))
        obs, explain = build_observation(self.profile, stim, self.mood.energy, hist)
        audit = self.abc.step(obs)
        audit["obs_explain"] = explain
        self.pending_down = 0
        self.abc_hist.append({"t": audit["t"], "turn": self.growth.turns,
                              "v": audit["v"], "state": audit["state"],
                              "r_cont": audit["r_explain"]["r_cont"],
                              "r_level": audit["r_explain"]["r_level"],
                              "fired": audit["fired_TR"]})
        del self.abc_hist[:-80]
        self.journal.record("abc_step", audit=audit)
        return audit

    # ------------------------------------------------------------------
    # プロンプト
    # ------------------------------------------------------------------
    def system_blocks(self) -> List[Dict[str, Any]]:
        """固定部分(人格・設定。キャッシュ対象)と、毎ターン変わる状態部分の 2 ブロック。"""
        static = STATIC_PROMPT.format(name=self.name) + "\n" + self.profile.style_prompt()
        return [
            {"type": "text", "text": static, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": self.state_prompt()},
        ]

    def state_prompt(self) -> str:
        st = self.stage()
        mem = self.memory
        turn = self.growth.turns
        lo, hi = st.reply_sentences
        prof = self.profile
        if prof.talkative == "short":                  # 話す量の設定と成長段階の目安を合わせる
            lo, hi = max(1, lo - 1), max(1, hi - 1)
        elif prof.talkative == "chatty":
            hi += 1
        lines: List[str] = []
        lines.append(f"# Your growth stage: {st.code} (level {st.level} of {len(STAGES) - 1})")
        lines.append(st.persona)
        lines.append(f"Reply length: usually {lo}-{hi} short spoken sentences.")
        abilities = []
        if st.inline_correction and prof.correction != "off":
            abilities.append("When the operator makes a clear English mistake, naturally "
                             "use the correct form in your own reply (a recast), without "
                             "pointing it out.")
        if st.suggest_topics:
            abilities.append("When the conversation slows down, suggest a topic from the "
                             "operator's interests or from your shared memories.")
        if st.teach_expressions:
            goal = persona.CHOICES["user_goal"][prof.user_goal][1]
            abilities.append("Sometimes casually introduce one natural expression or idiom "
                             "that fits the moment"
                             + (f" (especially ones useful for {goal})." if goal else "."))
        if abilities:
            lines.append("Things you can do at this stage: " + " ".join(abilities))
        lines.append(f"\n# Your current mood: {self.mood.label()} "
                     f"(energy {self.mood.energy:.2f}, bond with operator {self.mood.bond:.0f}/100). "
                     "Let it color your tone a little.")
        if self.profile.abc_enabled and self.abc.last_audit:
            lines.append("\n" + describe_state(self.abc.last_audit, self.profile))

        lines.append("\n# Who you are so far (grown through conversation; the operator's "
                     "profile and personality settings above take priority)")
        if mem.self_description:
            lines.append(mem.self_description)
        traits = mem.top_traits(10)
        if traits:
            lines.append("Your traits and tastes: " + "; ".join(traits) + ".")
        if not mem.self_description and not traits:
            lines.append("Nothing yet. Your personality will form through conversation.")

        lines.append("\n# What you remember")
        facts = mem.top_facts(turn, 40)
        if facts:
            lines.extend("- " + f.text() for f in facts)
        else:
            lines.append("- Nothing yet. You do not even know the operator's name.")
        if mem.episodes:
            lines.append("Memories of past conversations:")
            lines.extend("- " + str(e["summary"]) for e in mem.episodes[-6:])

        lines.append("\n# The operator's English")
        if prof.user_level != "auto":
            lines.append(f"Level: {prof.user_level} (CEFR, set by the operator).")
        else:
            lines.append(f"Estimated level: {mem.level} (CEFR).")
        rm = mem.recurring_mistakes(5)
        if rm:
            lines.append("Recurring mistakes (help gently through recasts when natural): "
                         + "; ".join(f"{m.pattern} (e.g. '{m.wrong}' -> '{m.right}')" for m in rm))
        if mem.taught[-5:]:
            lines.append("Expressions you taught recently (reuse them so they stick): "
                         + "; ".join(mem.taught[-5:]))
        try:                                   # 学習画面の「今日の目標フレーズ」(まだ会話で使っていないもの)
            targets = [c["back"] for c in self.learning.targets_today() if not c.get("used_today")]
        except Exception:  # noqa: BLE001 - 学習の記録が読めなくても会話は続ける
            targets = []
        if targets:
            lines.append("\n# Phrases the operator is practicing today (from their study cards)\n"
                         + "\n".join(f"- {t}" for t in targets)
                         + "\nWhen it fits naturally, create a chance for them to use one (for example, ask "
                           "something it answers well). When they use one, notice it with a short, warm reaction. "
                           "Never force it or turn the chat into a quiz.")

        lines.append(f"\n# Now: {datetime.now().strftime('%A %Y-%m-%d %H:%M')} "
                     f"(conversation turn {turn}).")
        return "\n".join(lines)

    def api_messages(self, extra_user: Optional[str] = None) -> List[Dict[str, Any]]:
        msgs = [{"role": m["role"], "content": m["text"]}
                for m in self.history[-self.cfg.history_turns * 2:]]
        if extra_user is not None:
            msgs.append({"role": "user", "content": extra_user})
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        return msgs

    # ------------------------------------------------------------------
    # 会話
    # ------------------------------------------------------------------
    def chat(self, text: str, source: str = "text", alts: Optional[List[str]] = None,
             origin: str = "pc",
             segments: Optional[List[List[str]]] = None, overlap: bool = False,
             heard: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]]:
        """1 ターン。{"type": "user"|"delta"|"done"|"error"|"ignored", ...} を順に返す。

        source = "voice" のときは聞き間違いを直す(hearing.clean_voice: 区間ごとの候補 segments
        から名前・辞書の言葉を含むものを選び、辞書で直し、「my name is ○○」を名前に直す)。
        alts(文全体の別候補)は Claude に参考として渡す。origin は送ってきた画面 ("pc" / "phone")。
        overlap = 聞き取りの最中にナビの声が流れていた。そのときナビの発言とほぼ同じ文なら、
        マイクがナビの声を拾ったものとして無視する ({"type": "ignored", "reason": "echo"})。
        heard = 聞き取りの情報 {"engine", "model", "chrome", "lid", "original"}。
        original(確認してから送る設定で、あなたが直す前の文)があれば、直した語句を辞書に覚える。
        """
        text = " ".join(text.strip().split())
        if not text:
            return
        heard = heard if isinstance(heard, dict) else {}
        if source == "voice" and overlap and hearing.is_echo(text, self.last_reply()):
            self.journal.record("echo_ignored", text=text)
            yield {"type": "ignored", "reason": "echo", "text": text}
            return
        with self._talk_lock:
            with self._lock:
                learned_fix: List[List[str]] = []
                original = " ".join(str(heard.get("original") or "").split())[:500]
                if source == "voice" and original and original != text:
                    pairs = hearing.learn_from_fix(self.profile.vocab, original, text)
                    if pairs:
                        learned_fix = [list(x) for x in pairs]
                        self.profile.rev += 1
                        atomic_write_json(self.profile.to_dict(), self.profile_path)
                        self.journal.record("learned_hearing", fixes=learned_fix, by="edit")
                raw, fixes = text, []
                alt_texts: List[str] = []
                if source == "voice":
                    segs = [[str(c)[:500] for c in seg[:3]] for seg in (segments or [])[:40]
                            if isinstance(seg, list)]
                    text, fixes = hearing.clean_voice(text, segs, self.profile.vocab,
                                                      self.profile.user_name)
                    for a in (alts or [])[:3]:
                        a = hearing.apply(" ".join(str(a).split())[:500], self.profile.vocab)[0]
                        if a and a.lower() != text.lower() and a not in alt_texts:
                            alt_texts.append(a)
                uid = self._new_id()
                try:                           # 今日の目標フレーズを使えたか(学習画面の記録に残す)
                    used = self.learning.note_used(text)
                except Exception:  # noqa: BLE001
                    used = []
                umsg = {"id": uid, "role": "user", "text": text, "ts": time.time(),
                        "source": source}
                if fixes:
                    umsg["heard"] = raw
                if source == "voice":
                    meta = {k: str(heard[k])[:300] for k in ("engine", "model", "chrome", "lid")
                            if heard.get(k)}
                    if meta:
                        umsg["hearing"] = meta
                self.history.append(umsg)
                self.mood.on_input(len(text.split()))
                self.proactive_streak = 0
                system = self.system_blocks()
                if used:
                    system[-1]["text"] += (
                        "\n\nThe operator just used today's practice phrase "
                        + ", ".join(f'"{u["back"]}"' for u in used)
                        + " naturally. React warmly in a few words, then keep talking.")
                    self.journal.record("used_phrase", id=uid, phrases=[u["back"] for u in used])
                if alt_texts:
                    system[-1]["text"] += (
                        "\n\n# Speech recognition for the operator's last message\n"
                        "Other possible hearings of it (use them if the main one looks wrong): "
                        + " | ".join(alt_texts))
                if source == "voice" and heard.get("unsure") == "1":
                    system[-1]["text"] += (
                        "\n\nSpeech recognition was unsure about the operator's last message: it may have "
                        "been Japanese, background noise or unclear audio. If it does not make sense in this "
                        "conversation, do not react to its literal content; kindly ask them to say it again.")
                if source == "voice" and heard.get("maybe_japanese") == "1":
                    system[-1]["text"] += (
                        "\n\nThe operator's last message may be Japanese speech that the English-only "
                        "speech recognizer wrote as romanized Japanese. If so, work out what they meant, "
                        "answer kindly, and show how to say it in English.")
                messages = self.api_messages()
                self.journal.record("heard", id=uid, text=text, source=source,
                                    raw=raw if fixes else None, alts=alt_texts or None)
            fixed = [list(f) for f in fixes]
            if learned_fix:
                self._publish_profile("learned", "聞き取りの辞書に " + "、".join(m for _, m in learned_fix)
                                      + " を追加")
            # スマホのコントローラー(と、ほかの画面)にも会話を流す
            self.bus.publish({"type": "chat_user", "id": uid, "text": text, "source": source,
                              "origin": origin, "fixed": fixed, "used": used})
            yield {"type": "user", "id": uid, "text": text, "fixed": fixed, "used": used}

            aid = self._new_id()
            parts: List[str] = []
            try:
                for delta in self.llm.stream_reply(system, messages):
                    parts.append(delta)
                    self.bus.publish({"type": "chat_delta", "id": aid, "text": delta,
                                      "origin": origin})
                    yield {"type": "delta", "id": aid, "text": delta}
            except Exception as exc:  # ネットワーク・認証など
                with self._lock:
                    # 返事が出なかった発話は文脈から外す(次の要求で user が 2 連続になるのを防ぐ)
                    self.history = [m for m in self.history if m["id"] != uid]
                msg = _describe_error(exc)
                self.bus.publish({"type": "chat_error", "id": aid, "reply_to": uid,
                                  "message": msg, "origin": origin})
                yield {"type": "error", "id": aid, "message": msg}
                return

            reply = "".join(parts).strip()
            with self._lock:
                self.history.append({"id": aid, "role": "assistant", "text": reply,
                                     "ts": time.time()})
                self.growth.turns += 1
                self.turns_since_sleep += 1
                self.journal.record("said", id=aid, text=reply)
                self.save()
            self.bus.publish({"type": "chat_done", "id": aid, "text": reply, "reply_to": uid,
                              "origin": origin})
            yield {"type": "done", "id": aid, "text": reply, "reply_to": uid}

        threading.Thread(target=self._reflect_safe, args=(uid, text, reply, source),
                         name="navi-reflect", daemon=True).start()

    # ------------------------------------------------------------------
    # 振り返り
    # ------------------------------------------------------------------
    def reflect_system(self) -> str:
        return (
            "You analyze one exchange between a Japanese learner of English (the operator) "
            f"and their AI companion '{self.name}' (the Navi). Extract what the Navi should "
            "remember and how the operator's English could improve. Be conservative: only "
            "record facts that were actually stated. Write correction explanations in "
            f"{self.cfg.explain_language}. If the operator's message is in Japanese, give "
            "one correction whose 'corrected' field shows how to say it in English.\n"
            "For navi_stimulus, act as a scorer (ABC model observation layer): judge how "
            "the operator's message affects the Navi itself, using the anchors in the "
            "schema. Do not give advice. The Navi's personality: "
            + describe_base(self.profile.personality) + ".\n"
            "Voice messages come through speech recognition, which often mishears names and "
            "unusual words. Do not record misheard words as facts, and do not correct them as "
            "English mistakes. List clear mishearings in 'misheard'."
            + (f" The operator's name is {self.profile.user_name} (set by the operator): "
               "never record a different name for them; a different name in the transcript "
               "is a mishearing." if self.profile.user_name else "")
            + (" Words the operator often uses: "
               + ", ".join(hearing.hint_words(self.profile.vocab)) + "."
               if self.profile.vocab else "")
            + (f" The operator says their level is {self.profile.user_level} (CEFR); judge "
               "corrections for that level." if self.profile.user_level != "auto" else "")
            + (" The operator is learning English mainly for "
               + persona.CHOICES["user_goal"][self.profile.user_goal][1] + "."
               if self.profile.user_goal else "")
        )

    def reflect_transcript(self, user_text: str, reply: str, source: str = "text") -> str:
        known = [f.text() for f in self.memory.top_facts(self.growth.turns, 25)]
        recent = [f"{m['role']}: {m['text']}" for m in self.history[-8:-2]]
        return (
            "Already known (do not repeat unless changed):\n"
            + ("\n".join(known) or "(nothing)")
            + f"\nCurrent level estimate: {self.memory.level}\n\n"
            + "Earlier context:\n" + ("\n".join(recent) or "(none)")
            + "\n\nThe exchange to analyze"
            + (" (the operator spoke; their words are a speech-recognition transcript)"
               if source == "voice" else " (the operator typed)")
            + f":\noperator: {user_text}\nnavi: {reply}"
        )

    def _reflect_safe(self, uid: str, user_text: str, reply: str, source: str = "text") -> None:
        try:
            r = self.llm.reflect(self.reflect_system(),
                                 self.reflect_transcript(user_text, reply, source))
        except Exception as exc:
            self.bus.publish({"type": "notice", "message": "振り返りに失敗: " + _describe_error(exc)})
            return
        if r is not None:
            self.apply_reflection(uid, r, source)

    def apply_reflection(self, uid: str, r: Reflection, source: str = "text") -> Dict[str, Any]:
        with self._lock:
            turn = self.growth.turns
            learned, changed, heard_fixes = [], [], []
            pinned = self.profile.user_name
            facts = [f for f in r.facts      # 設定した名前は、聞き取った名前で上書きしない
                     if not (pinned and f.subject == "user" and f.key.lower() == "name"
                             and f.value.strip().lower() != pinned.lower())]
            if source == "voice":           # 聞き間違いを辞書に覚える(次から自動で直す)
                for m in (getattr(r, "misheard", None) or [])[:3]:
                    if hearing.learn(self.profile.vocab, m.heard, m.meant):
                        heard_fixes.append([m.heard, m.meant])
                if heard_fixes:
                    self.profile.rev += 1
                    atomic_write_json(self.profile.to_dict(), self.profile_path)
                    self.journal.record("learned_hearing", fixes=heard_fixes)
            for f in facts:
                note = self.memory.learn_fact(f.subject, f.key, f.value, f.single_valued, turn)
                label = ("ナビ" if f.subject == "navi" else "あなた") + f" / {f.key}: {f.value}"
                if note:
                    changed.append(note)
                learned.append(label)
            for c in r.corrections:
                self.memory.add_mistake(c.pattern, c.original, c.corrected, turn)
            try:
                cards_added = self.learning.add_from_reflection([c.model_dump() for c in r.corrections],
                                                                list(r.taught_expressions))
            except Exception:  # noqa: BLE001 - カードにできなくても会話は続ける
                cards_added = []
            for e in r.good_expressions:
                self.memory.add_expression(e)
            for e in r.taught_expressions:
                self.memory.add_taught(e)
            for t in r.navi_traits:
                self.memory.grow_trait(t)
            if r.estimated_level != "unknown":
                self.memory.set_level(r.estimated_level, turn)
            n_new = len(facts) + len(r.navi_traits) + (1 if r.new_topic else 0)
            self.mood.on_reflect(r.user_sentiment, n_new)
            if self.profile.abc_enabled and r.navi_stimulus is not None:
                self._abc_step(r.navi_stimulus)
            up = self.growth.observe(self.memory.size, self.mood.bond)
            self.journal.record("reflected", id=uid, reflection=r.model_dump())
            if up:
                self.journal.record("grew", level=up.level, code=up.code, turn=turn)
            self.save()

        if heard_fixes:
            self._publish_profile("learned", "聞き取りの辞書に " + "、".join(m for _, m in heard_fixes) + " を追加")
        event = {
            "type": "reflection",
            "reply_to": uid,
            "corrections": [c.model_dump() for c in r.corrections],
            "good": r.good_expressions,
            "taught": r.taught_expressions,
            "learned": learned,
            "changed": changed,
            "traits": r.navi_traits,
            "heard_fixes": heard_fixes,
            "cards_added": len(cards_added),
        }
        self.bus.publish(event)
        if up:
            self.bus.publish({"type": "stage_up", "level": up.level, "code": up.code,
                              "name": up.name, "note": up.note})
        self.bus.publish({"type": "status", "status": self.status()})
        return event

    # ------------------------------------------------------------------
    # 評価・翻訳
    # ------------------------------------------------------------------
    def feedback(self, msg_id: str, positive: bool) -> None:
        with self._lock:
            msg = next((m for m in self.history if m["id"] == msg_id), None)
            if msg is None or msg["role"] != "assistant":
                raise KeyError(msg_id)
            msg["rating"] = 1 if positive else -1
            self.mood.on_feedback(positive)
            # ABC: 👎 は次のフレームの E2(社会)として観測される
            self.zero_window["thumbs"] = (self.zero_window["thumbs"] + [1 if positive else -1])[-3:]
            if not positive:
                self.pending_down += 1
            self.journal.record("feedback", id=msg_id, positive=positive)
            up = self.growth.observe(self.memory.size, self.mood.bond)
            self.save()
        if up:
            self.bus.publish({"type": "stage_up", "level": up.level, "code": up.code,
                              "name": up.name, "note": up.note})
        self.bus.publish({"type": "status", "status": self.status()})

    def translate(self, msg_id: str) -> str:
        with self._lock:
            if msg_id in self.translations:
                return self.translations[msg_id]
            msg = next((m for m in self.history if m["id"] == msg_id), None)
        if msg is None:
            raise KeyError(msg_id)
        ja = self.llm.translate(msg["text"])
        with self._lock:
            self.translations[msg_id] = ja
            self.save()
        return ja

    # ------------------------------------------------------------------
    # 睡眠(記憶の整理)と自発発話 — daemon.py から呼ばれる
    # ------------------------------------------------------------------
    def sleep(self) -> Optional[str]:
        with self._lock:
            if self.turns_since_sleep < 1:
                return None
            n = min(len(self.history), self.turns_since_sleep * 2)
            convo = "\n".join(f"{'operator' if m['role'] == 'user' else 'you'}: {m['text']}"
                              for m in self.history[-n:])
            material = (
                f"Your current self-description: {self.memory.self_description or '(none yet)'}\n"
                f"Your current traits: {'; '.join(self.memory.top_traits(12)) or '(none yet)'}\n"
                f"Your growth stage: {self.stage().code}\n\n"
                f"Today's conversation with your operator:\n{convo}"
            )
            system = (f"You are {self.name}, a Navi that grows through conversations with its "
                      "operator. You are asleep, consolidating today's conversation into "
                      "long-term memory and reflecting on who you are becoming. Keep what "
                      "was good about your past self-description; evolve it, don't reset it.")
        r = self.llm.sleep(system, material)
        if r is None:
            return None
        with self._lock:
            self.memory.add_episode(r.episode_summary, self.growth.turns)
            self.memory.self_description = r.self_description.strip()
            for t in r.traits:
                self.memory.grow_trait(t, 1.5)
            self.turns_since_sleep = 0
            self.last_sleep = time.time()
            self.journal.record("slept", summary=r.episode_summary,
                                self_description=r.self_description)
            up = self.growth.observe(self.memory.size, self.mood.bond)
            self.save()
        self.bus.publish({"type": "notice", "message": "[睡眠] 記憶を整理しました: " + r.episode_summary})
        if up:
            self.bus.publish({"type": "stage_up", "level": up.level, "code": up.code,
                              "name": up.name, "note": up.note})
        self.bus.publish({"type": "status", "status": self.status()})
        return r.episode_summary

    def speak_up(self, idle_sec: float) -> Optional[Dict[str, Any]]:
        """しばらく話しかけられないとき、自分から話しかける(NAVI 段階のみ)。"""
        if not self.stage().proactive or self.proactive_streak >= self.cfg.proactive_max_per_session:
            return None
        if not self._talk_lock.acquire(blocking=False):
            return None
        try:
            with self._lock:
                note = (f"[app note, not said by the operator: the operator has been quiet for "
                        f"about {int(idle_sec // 60)} minutes. Start a conversation in one or "
                        "two sentences: mention something you remember about them or a shared "
                        "memory, or share a thought of your own, and invite them to talk."
                        + (f" Topics they like: {self.profile.topics_like}."
                           if self.profile.topics_like else "")
                        + (f" Never bring up: {self.profile.topics_avoid}."
                           if self.profile.topics_avoid else "") + "]")
                system = self.system_blocks()
                messages = self.api_messages(extra_user=note)
            text = "".join(self.llm.stream_reply(system, messages)).strip()
            if not text:
                return None
            with self._lock:
                aid = self._new_id()
                msg = {"id": aid, "role": "assistant", "text": text, "ts": time.time(),
                       "proactive": True}
                self.history.append(msg)
                self.proactive_streak += 1
                self.journal.record("spoke_up", id=aid, text=text)
                self.save()
            self.bus.publish({"type": "proactive", "id": aid, "text": text})
            return msg
        finally:
            self._talk_lock.release()

    # ------------------------------------------------------------------
    def busy(self) -> bool:
        """返事を作っている最中か(次の発話は待たせる)。"""
        return self._talk_lock.locked()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            mem = self.memory
            cur, nxt, ratio = self.growth.progress(mem.size, self.mood.bond)
            return {
                "name": self.name,
                "stage": {"level": cur.level, "code": cur.code, "name": cur.name,
                          "note": cur.note, "max_level": len(STAGES) - 1},
                "next": ({"code": nxt.code, "name": nxt.name, "need_turns": nxt.need_turns,
                          "need_memory": nxt.need_memory, "need_bond": nxt.need_bond}
                         if nxt else None),
                "progress": round(ratio, 3),
                "turns": self.growth.turns,
                "memory_size": mem.size,
                "mood": {**{k: round(v, 3) for k, v in self.mood.to_dict().items()},
                         "label": self.mood.label_ja()},
                "level": mem.level,
                "facts": [{"subject": f.subject, "key": f.key, "value": f.value,
                           "previous": f.previous}
                          for f in mem.top_facts(self.growth.turns, 60)],
                "traits": mem.top_traits(12),
                "self_description": mem.self_description,
                "mistakes": [{"pattern": m.pattern, "wrong": m.wrong, "right": m.right,
                              "count": m.count} for m in mem.recurring_mistakes(8)],
                "expressions": mem.expressions[-10:],
                "taught": mem.taught[-10:],
                "episodes": mem.episodes[-5:],
                "stages": [{"level": s.level, "code": s.code, "name": s.name, "note": s.note,
                            "need_turns": s.need_turns, "need_memory": s.need_memory,
                            "need_bond": s.need_bond} for s in STAGES],
                "abc_enabled": self.profile.abc_enabled,
                "base_ja": persona.describe_base_ja(self.profile.personality),
                "preset": persona.match_preset(self.profile),
                "abc": summarize_ja(self.abc.last_audit),
                "abc_hist": self.abc_hist[-40:],
                "abc_evidence": (self.abc.last_audit.get("obs_explain") or {}).get("evidence", []),
            }

    def hint_words(self) -> List[str]:
        return self.profile.hint_words(self.name)

    def last_reply(self) -> str:
        """直前のナビの発言(あなたはそれに答えて話すことが多い)。"""
        with self._lock:
            for m in reversed(self.history):
                if m["role"] == "assistant":
                    return m["text"]
        return ""

    def hearing_hints(self) -> Dict[str, Any]:
        """Whisper に先に教える言葉: あなたの名前・ナビの名前・辞書と呼び方・記憶した固有名詞・直前の発言。"""
        p = self.profile
        with self._lock:
            facts = [f.value for f in self.memory.top_facts(self.growth.turns, 40)]
        words: List[str] = []
        for w in ([p.user_nickname] + [e["word"] for e in p.vocab] + hearing.proper_nouns(facts, 15)):
            if w and w.lower() not in {x.lower() for x in words} | {p.user_name.lower(), self.name.lower()}:
                words.append(w)
        return {"user_name": p.user_name, "navi_name": self.name, "words": words[:40],
                "context": self.last_reply()[-400:]}

    def fix_hearing(self, msg_id: str, text: str) -> Dict[str, Any]:
        """声で送った発言の聞き間違いを、あなたが直す。置き換わった語句を辞書に覚え、履歴の文も直す。"""
        text = " ".join(str(text).split())[:1000]
        if not text:
            raise ValueError("empty")
        with self._lock:
            msg = next((m for m in self.history if m["id"] == msg_id), None)
            if msg is None or msg["role"] != "user":
                raise KeyError(msg_id)
            before = msg["text"]
            pairs = hearing.learn_from_fix(self.profile.vocab, before, text)
            msg.setdefault("heard", before)
            msg["text"] = text
            msg["edited"] = True
            if pairs:
                self.profile.rev += 1
                atomic_write_json(self.profile.to_dict(), self.profile_path)
            self.journal.record("hearing_fixed", id=msg_id, before=before, after=text,
                                learned=[list(x) for x in pairs])
            self.save()
            lid = (msg.get("hearing") or {}).get("lid", "")
        if pairs:
            self._publish_profile("learned", "聞き取りの辞書に " + "、".join(m for _, m in pairs) + " を追加")
        return {"id": msg_id, "text": text, "before": before, "learned": [list(x) for x in pairs], "lid": lid}

    def readings(self) -> List[List[str]]:
        return self.profile.readings(self.name)

    def recent_messages(self, n: int = 40) -> List[Dict[str, Any]]:
        with self._lock:
            out = []
            for m in self.history[-n:]:
                d = dict(m)
                if m["id"] in self.translations:
                    d["ja"] = self.translations[m["id"]]
                out.append(d)
            return out


def _describe_error(exc: Exception) -> str:
    from .llm_cli import CLIError

    if isinstance(exc, CLIError):
        return str(exc)
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return f"{type(exc).__name__}: {exc}"
    if isinstance(exc, anthropic.AuthenticationError):
        return "Claude の認証に失敗しました。ANTHROPIC_API_KEY を確認してください。"
    if isinstance(exc, anthropic.RateLimitError):
        return "Claude が混み合っています。少し待ってからもう一度話しかけてください。"
    if isinstance(exc, anthropic.APIStatusError):
        return f"Claude API エラー ({exc.status_code}): {exc.message}"
    if isinstance(exc, anthropic.APIConnectionError):
        return "Claude に接続できません。ネットワークを確認してください。"
    return f"{type(exc).__name__}: {exc}"
