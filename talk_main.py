"""英会話ナビ起動スクリプト。

    python talk_main.py                 # サーバを起動してブラウザで開く
    python talk_main.py --mock          # Claude を呼ばずに画面だけ試す
    python talk_main.py --port 9000     # ポートを変える
    python talk_main.py --data-dir me2  # 別の個体を育てる
    python talk_main.py --remote        # スマホをコントローラーにする(同じ Wi-Fi に公開)
    python talk_main.py --local         # LLM を使わないローカル版(インターネット・サブスクリプション不要)
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from talk.config import Config  # noqa: E402


def local_llm(why: str = ""):
    """LLM を使わないローカル版(talk/local_llm.py)。"""
    from talk.local_llm import LocalLLM

    if why:
        print(f"[System] {why}")
    print("[System] ローカル版: Claude を使わずに起動しました。ナビは決まった話し方で話し、"
          "間違いは決まりで見つけます。学ぶ画面(ロールプレイ・読み物・質問箱・問題)もすべて使えます。")
    return LocalLLM()


def make_llm(cfg: Config):
    """設定に従って Claude への接続を作る。"""
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    backend = cfg.backend
    auto = backend == "auto"
    if backend == "local":
        return local_llm()
    if auto:
        backend = "api" if has_key else "cli"

    if backend == "api":
        from talk.llm import LLM

        if not has_key:
            print("[System] ANTHROPIC_API_KEY が設定されていません。会話するには設定してください。\n"
                  "         PowerShell:  $env:ANTHROPIC_API_KEY = \"sk-ant-...\"")
        print("[System] 接続: API キー (Claude Console の従量課金)")
        return LLM(cfg)

    from talk.llm_cli import ClaudeCodeLLM, CLIError, auth_status, login_command

    try:
        llm = ClaudeCodeLLM(cfg)
    except CLIError as exc:
        print(f"[System] {exc}")
        if auto:                    # 自動のときは止まらずにローカル版で始める
            return local_llm("Claude Code CLI も API キーも見つからないので、ローカル版で起動します"
                             "(Claude を使うときは CLI を入れるか API キーを設定して起動し直してください)。")
        sys.exit(1)
    print(f"[System] 接続: Claude Code CLI (サブスクリプションの使用量) — {llm.cli}")
    st = auth_status(llm.cli)
    if st.get("loggedIn"):
        print(f"[System] ログイン済み ({st.get('authMethod', '?')})")
    else:
        print("[System] Claude Code にログインしていません。次のコマンドでログインしてから話しかけてください:\n"
              f"         {login_command(llm.cli)}")
    return llm


def main() -> None:
    ap = argparse.ArgumentParser(description="Navi English Talk")
    ap.add_argument("--data-dir", default="talk_data", help="記憶の保存先")
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--mock", action="store_true", help="Claude を呼ばないフェイクで起動")
    ap.add_argument("--local", action="store_true",
                    help="LLM を使わないローカル版で起動(--backend local と同じ)")
    ap.add_argument("--backend", choices=["auto", "cli", "api", "local"], default=None,
                    help="cli = サブスクリプション(Claude Code CLI) / api = API キー")
    ap.add_argument("--no-daemon", action="store_true", help="睡眠・自発発話を無効化")
    ap.add_argument("--no-browser", action="store_true", help="ブラウザを自動で開かない")
    ap.add_argument("--stt", choices=["whisper", "chrome"], default=None,
                    help="聞き取り: whisper = PC 上の Whisper(正確) / chrome = Chrome の音声認識")
    ap.add_argument("--remote", action="store_true",
                    help="スマホをコントローラーにする(同じ Wi-Fi の端末から QR コードで接続)")
    ap.add_argument("--api-lan", action="store_true",
                    help="キャラクター会話 API (/v1) を同じ LAN の端末からも使えるようにする(API キーが必要)")
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

    cfg = Config.load(args.data_dir)
    if args.host:
        cfg.host = args.host
    if args.port:
        cfg.port = args.port
    if args.no_daemon:
        cfg.daemon_enabled = False
    if args.backend:
        cfg.backend = args.backend
    if args.stt:
        cfg.stt = args.stt
    cfg.save()
    if args.local:                  # その回だけ(いつもローカル版にするなら --backend local)
        cfg.backend = "local"
    if args.remote:                 # その回だけ有効(常に使うなら config.json の remote_enabled)
        cfg.remote_enabled = True
    if args.api_lan:                # その回だけ有効(常に使うなら config.json の api_lan)
        cfg.api_lan = True
    bind_host = cfg.host
    if (cfg.remote_enabled or cfg.api_lan) and cfg.host in ("127.0.0.1", "localhost") and not args.host:
        bind_host = "0.0.0.0"       # スマホ・ほかの端末から届くように LAN にも公開する

    import uvicorn

    from talk.daemon import NaviDaemon
    from talk.navi import TalkNavi
    from talk.navis import NaviHub
    from talk.server import create_app

    if args.mock:
        from talk.fake import FakeLLM

        navi = TalkNavi(cfg, llm=FakeLLM())
        print("[System] --mock: Claude を呼ばずに起動しました(返事は固定文です)。")
    else:
        navi = TalkNavi(cfg, llm=make_llm(cfg))

    # 複数のナビ: 前に話していたナビから始める(navis.json)。以下の navi は、いま話しているナビに渡る
    navi = NaviHub(cfg, navi)

    if cfg.daemon_enabled:
        NaviDaemon(navi).start()

    stt = None
    if cfg.stt == "whisper" and not args.mock:
        from talk.stt import WhisperSTT

        stt = WhisperSTT(cfg.whisper_model, cfg.whisper_threads)
        print(f"[System] 聞き取り: Whisper ({cfg.whisper_model}) を読み込んでいます。"
              "初回はモデル(small.en で約 480MB)をダウンロードするので数分かかります。"
              "準備ができるまでは Chrome の聞き取りを使います。")
        stt.start_loading()
    else:
        print("[System] 聞き取り: Chrome の音声認識")

    studio = None
    if cfg.tts_enabled:
        from talk.tts import VoiceStudio

        studio = VoiceStudio(cfg.tts_threads)
        ok, why = studio.engine_ready()
        voice = navi.profile.voice
        if not ok:
            print(f"[System] ナビの声: PC では作れません({why})。ブラウザの声で読み上げます。")
        elif voice.engine == "browser":
            print("[System] ナビの声: ブラウザの声(設定画面の「声」で、PC で作る声 163 種類から選べます)")
        else:
            missing = studio.needs(voice)
            print(f"[System] ナビの声: {voice.summary()}" + (
                f"(声のモデル {', '.join(missing)} がまだありません。設定画面の「声」でダウンロードしてください)"
                if missing else ""))
            if not missing:
                studio.preload(voice)

    url = f"http://{cfg.host}:{cfg.port}/"
    st = navi.status()
    print(f"[System] {st['name']} / 段階 {st['stage']['code']} / {st['turns']} ターン / {url}")
    if cfg.remote_enabled:
        from talk.remote import lan_addresses

        addrs = ", ".join(lan_addresses()) or "(LAN のアドレスが見つかりません)"
        print(f"[System] スマホのコントローラー: 有効 (この PC の LAN アドレス: {addrs})\n"
              "         会話画面の 📱 ボタンで QR コードを出し、同じ Wi-Fi のスマホで読み取ってください。\n"
              "         Windows のファイアウォールの確認が出たら「プライベート ネットワーク」を許可してください。")
    from talk.api import ApiKeys

    n_keys = len(ApiKeys(cfg.file("api_keys.json")).keys)
    api_where = "この PC と同じ LAN の端末からも" if cfg.api_lan else "この PC からだけ"
    print(f"[System] キャラクター会話 API: {url}v1 ({api_where}使えます。API キー {n_keys} 個。"
          "キーは設定画面の「API」で作れます)")
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    try:
        uvicorn.run(create_app(navi, stt=stt, studio=studio), host=bind_host, port=cfg.port,
                    log_level="warning")
    finally:
        navi.save_all()


if __name__ == "__main__":
    main()
