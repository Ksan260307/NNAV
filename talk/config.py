"""設定値。<data_dir>/config.json があればそれで上書きされる。

旧エンジン (navi/config.py) と同じく「dataclass の既定値 + JSON 上書き」方式。
壊れた設定ファイルで起動不能にはしない。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field


@dataclass
class Config:
    # --- 保存先 -----------------------------------------------------------
    data_dir: str = "talk_data"

    # --- Claude -----------------------------------------------------------
    # 接続方法: "cli" = Claude Code CLI 経由(サブスクリプションの使用量)
    #           "api" = API キー(Claude Console の従量課金)
    #           "auto" = ANTHROPIC_API_KEY があれば api、なければ cli
    #           "local" = LLM を使わないローカル版(決まりで話す。起動時の --local でも)
    backend: str = "auto"
    claude_cli_path: str = ""          # 空なら PATH とデスクトップアプリ同梱から探す
    model: str = "claude-opus-5-5"
    reply_effort: str = "low"          # 会話はテンポ重視。low / medium / high
    reflect_effort: str = "low"        # 振り返り(記憶の抽出)
    sleep_effort: str = "medium"       # 睡眠中の記憶整理は少し丁寧に
    reply_max_tokens: int = 4000
    reflect_max_tokens: int = 4000
    use_fallbacks: bool = True         # 拒否時にサーバ側で別モデルへ切り替える
    history_turns: int = 24            # プロンプトに載せる直近の往復数

    # --- 人格 -------------------------------------------------------------
    navi_name: str = "Navi"
    explain_language: str = "Japanese"  # 添削の解説に使う言語

    # --- 音声 (ブラウザ側で使う既定値) --------------------------------------
    speech_lang: str = "en-US"
    voice_rate: float = 1.0

    # --- 常駐スレッド -----------------------------------------------------
    daemon_enabled: bool = True
    daemon_tick_sec: float = 15.0
    sleep_idle_sec: float = 600.0       # 無操作がこれを超えたら記憶整理(睡眠)
    sleep_min_new_turns: int = 6        # 前回の睡眠から何往復あれば整理するか
    proactive_idle_sec: float = 180.0   # 自発的に話しかけるまでの無操作時間
    proactive_max_per_session: int = 2  # 返事がないまま話しかけ続けない
    quiet_hours: str = "23-7"           # この時間帯(時)は自分から話しかけない(空ならいつでも)

    # --- サーバ -----------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8765
    # GitHub Pages など別オリジンの画面から、このサーバへ接続を許可するオリジン
    allowed_origins: list = field(default_factory=lambda: ["https://ksan260307.github.io"])
    # スマホをコントローラーにする(同じ Wi-Fi に公開する)。起動時の --remote でも有効になる
    remote_enabled: bool = False
    # スマホのアプリ(android/)とつなぐ口。会話画面の 📱 で ON にする(talk/app_link.py)。中身は暗号
    app_enabled: bool = False
    app_port: int = 0                  # 口の番号。0 = port + 1000

    # --- 聞き取り ---------------------------------------------------------
    # whisper = 録音を PC 上の Whisper で書き起こす(正確。初回にモデルをダウンロード)
    # chrome  = Chrome の音声認識の結果をそのまま使う
    stt: str = "whisper"
    whisper_model: str = "small.en"    # base.en にすると速いが、子どもの声などに弱い
    whisper_threads: int = 0           # 0 = CPU のコア数
    # 聞き取りの記録(設定画面で ON)。録音と書き起こしを talk_data/hearing_log に残し、
    # 「聞き取りを直す」で直した文と比べて、あなたの声での正確さを測る。古いものから消す
    hearing_log: bool = False
    hearing_log_max: int = 200

    # --- ナビの声 ---------------------------------------------------------
    # PC で声を作る (Kokoro / Piper。talk/tts.py)。どの声にするかは設定画面の「声」で選ぶ
    # (プロフィールに保存)。モデルは選んだときにダウンロードする
    tts_enabled: bool = True
    tts_threads: int = 0               # 0 = CPU のコア数

    # --- キャラクター会話 API (talk/api.py) ----------------------------------
    # /v1 は API キー(設定画面の「API」で作る)があれば使える。ふだんはこの PC だけ。
    # true にすると同じ LAN の端末からも使える(起動時の --api-lan でもその回だけ有効)
    api_lan: bool = False

    # ------------------------------------------------------------------
    @property
    def path(self) -> str:
        return os.path.join(self.data_dir, "config.json")

    @classmethod
    def load(cls, data_dir: str = "talk_data") -> "Config":
        cfg = cls(data_dir=data_dir)
        os.makedirs(data_dir, exist_ok=True)
        if os.path.exists(cfg.path):
            try:
                with open(cfg.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                known = set(cls.__dataclass_fields__)
                for k, v in raw.items():
                    if k in known and k != "data_dir":
                        setattr(cfg, k, v)
            except Exception as exc:
                print(f"[System] config.json の読み込みに失敗 ({exc})。既定値で起動します。")
        return cfg

    def save(self) -> None:
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)

    def update_file(self, **values) -> None:
        """config.json の一部だけを書き換える(起動オプションで変えた値まで保存しないように)。"""
        raw = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                raw = {}
        for k, v in values.items():
            if k in self.__dataclass_fields__ and k != "data_dir":
                setattr(self, k, v)
                raw[k] = v
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)

    def file(self, name: str) -> str:
        os.makedirs(self.data_dir, exist_ok=True)
        return os.path.join(self.data_dir, name)
