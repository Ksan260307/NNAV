"""ローカル Web サーバ。

画面 (talk/web/) はこのサーバからも、GitHub Pages からも配信できる。
Pages から開いた場合は、画面がこの PC のサーバ (http://127.0.0.1:8765) に接続する。

  GET  /                     会話画面   /learn.html 学ぶ画面   /growth.html 成長画面   /settings.html 設定画面
  GET  /api/health           接続確認
  GET  /api/hints?text=     ナビの発言の最後の質問への答え方の例 [{en, ja, start}](local_talk.py。どちらの版でも)
  GET  /api/state            会話画面用(名前・直近の会話)
  POST /api/chat             {"text", "source"} → 返事を SSE で少しずつ返す
  POST /api/feedback         {"id", "positive"}
  POST /api/translate        {"id"} → {"ja"}
  GET  /api/growth           成長画面用(段階・記憶・ABC の内面状態)
  GET  /api/profile          プロフィール・しゃべり方・性格(rev = 版番号)
  PUT  /api/profile          保存。送った項目だけ変わる。{"expected_rev"} が今の版と違えば 409
                             {"reset_inner": true} なら保存後に気持ちを性格の基準値へ戻す
  GET  /api/profile/meta     選択肢・文字数の上限・プリセット(画面とサーバで共有)
  POST /api/profile/preview  保存前の設定 → ナビへの指示(英文)・性格の説明・一致するプリセット
  POST /api/profile/sample   保存前の設定でナビに一言しゃべらせる(履歴には残さない)
  GET  /api/profile/history  保存の履歴(直近 20 件)
  POST /api/profile/restore  {"rev"} 履歴の設定に戻す(聞き取りの辞書は今のまま)
  POST /api/profile/reset    初期値に戻す(あなたの名前・聞き取りの辞書は残す)
  GET  /api/profile/export   設定を JSON ファイルで書き出す
  POST /api/profile/import   JSON を検証して返す(保存はしない。画面で確かめてから保存)
  POST /api/abc/reset        内面状態を性格の基準値に戻す
  POST /api/sleep            いま記憶を整理させる({"ok", "summary", "error"})
  POST /api/memory/forget・/fact・/trait/forget・/mistake/forget・/followup/done
                             覚えたことを忘れる・直す(成長画面から。memory_api.py)
  GET  /api/events           裏で起きたこと(添削・成長・自発発話)を SSE で受け取る
  GET  /api/diary            日記(journal.jsonl)の末尾
  POST /api/stt              録音(audio/wav・webm など)→ {"text", "advice", ...} Whisper で書き起こす(stt.py)
                             X-Chrome-Text ヘッダ = 同じ声の Chrome の聞き取り(記録用)
  POST /api/stt/model        {"model": "small.en" | "base.en"} Whisper のモデルを切り替える
  GET  /api/hearing          聞き取りの状態(モデル・平均の時間・記録の件数とあなたの声での正確さ)
  POST /api/hearing/settings {"log": bool} 聞き取りの記録の ON/OFF
  GET  /api/hearing/log      聞き取りの記録(新しい順)
  POST /api/hearing/log/clear              記録をすべて消す
  POST /api/hearing/log/{id}               {"ref"} 記録に正しい文を付ける
  GET  /api/hearing/log/{id}/audio         記録の録音
  POST /api/hearing/fix      {"id", "text"} 声で送った発言の聞き間違いを直す(辞書に覚える)
  GET  /api/navis            ナビの一覧(いま話しているナビ・作れる性格のプリセット)(navis.py)
  POST /api/navis            {"name", "preset", "copy_user"} 新しいナビを作って、そのナビに切り替える
  POST /api/navis/{id}/select・/delete  ナビを切り替える・消す(本文 {})
  GET  /api/learn/home       学習画面: 今日の予定・記録・教材・ロールプレイの一覧(learn.py)
  GET|POST /api/learn/review  復習するカード / 評価して次の日を決める
  GET|POST /api/learn/cards  カードの一覧 / 足す(会話の「⭐ 覚える」)。POST /api/learn/cards/{id}/delete
  POST /api/learn/decks/{id}/add  教材のフレーズをカードにする
  POST /api/learn/check      言うべき文と言った文を単語ごとに比べる
  GET  /api/learn/sentences  発音・書き取りの文。POST /api/learn/practice 1 回の記録
  GET  /api/learn/scenarios/{id}・POST .../check・POST .../done  ロールプレイ
  POST /api/learn/settings   1 日の目標・新しいカードの数・自動でカードにするか・目標フレーズを使うか
  GET  /api/learn/lessons(/{id})・POST .../{id}/done  文法レッスン(learn_lessons.py)
  GET  /api/learn/quiz?kind=&source=&n=・POST /api/learn/quiz/done  クイズ・発音の聞き分け(learn_quiz.py)
  GET|POST /api/learn/placement  レベル診断の問題 / 採点
  POST /api/learn/write      英作文の添削(Claude。ローカル版は決まりで)。GET /api/learn/writings
  POST /api/learn/roleplay/reply・/review  AI と自由に話すロールプレイ / ふり返り
  GET|POST /api/learn/targets(/shuffle)  今日の「会話で使ってみるフレーズ」(会話で使うと記録)
  POST /api/learn/cards/{id}/edit・/reset・GET /api/learn/export・POST /api/learn/import  カードを直す・書き出す・読み込む
  AI 先生(learn_ai.py): POST /api/learn/reading・GET /api/learn/readings(/{id})・POST .../{id}/retell  あなた専用の読み物
    POST /api/learn/ask・GET /api/learn/asks  質問箱 / POST /api/learn/aidrills  弱点ドリル
    POST /api/learn/debrief・GET /api/learn/debriefs  会話のふり返り
  GET  /api/voices           ナビの声のカタログ(163 声)・ダウンロードの状態・いまの声
  GET  /api/voices/status    声を作る係の状態(ダウンロードの進み具合など)
  POST /api/voices/download  {"pack"} 声のモデルを Hugging Face から落とし始める
  POST /api/tts              {"text", "rate", "owner", "gen", "voice"?} → audio/wav(ナビの声を PC で作る)
                             voice = 保存前の設定で試聴するとき。409 = モデルがまだない / ブラウザの声
  POST /api/tts/cancel       {"owner", "gen"} 読み上げを止めた。まだ作っていない文を捨てる

  スマホのコントローラー(remote.py。--remote で起動したときだけ LAN に公開)
  GET  /r/{token}            QR の行き先。合言葉を Cookie に移して /remote.html へ
  GET  /api/remote/info      [PC のみ] QR コードと接続先
  POST /api/remote/reissue   [PC のみ] 合言葉を作り直す
  POST /api/remote/pc        [PC のみ] 会話画面のマイク状態を知らせる
  POST /api/remote/interim   [PC のみ] {"text"} 聞き取り中の文字(スマホに字幕として出す)
  GET  /api/remote/state     [スマホ] 名前・直近の会話・マイク状態・気分・成長段階
  GET  /api/remote/status    [スマホ] 気分・成長段階・返事の途中か
  GET  /api/remote/history   [スマホ] ?before=<id> それより前の会話(さかのぼって読む)
  POST /api/remote/feedback  [スマホ] {"id", "positive"} 👍 / 👎
  POST /api/remote/fix       [スマホ] {"id", "text"} 声で送った発言の聞き間違いを直す(辞書に覚える)
  POST /api/remote/mic       [スマホ] {"on"} PC のマイクを ON/OFF
  POST /api/remote/chat      [スマホ] {"text"} 入力欄から送る(返事はイベントで流れる)
  POST /api/remote/translate [スマホ] {"id"} → {"ja"} 日本語訳
  POST /api/remote/hello     [スマホ] {"speaker"} 心拍。スマホから声を出すか
  POST /api/remote/bye       [スマホ] 画面を閉じた(PC が読み上げを引き継ぐ)
  POST /api/remote/spoken    [スマホ] {"id"} 返事を読み終えた(PC が聞き取りを再開する)
  POST /api/remote/tts       [スマホ] {"text", "rate", "owner", "gen"} → audio/wav(PC と同じナビの声)
  POST /api/remote/tts/cancel [スマホ] {"owner", "gen"}

  キャラクター会話 API(api.py。API キーが必要。--api-lan で LAN にも公開)
  GET  /v1/models・POST /v1/chat/completions・POST /v1/audio/speech   OpenAI 互換
  GET  /v1/character・POST /v1/chat・GET /v1/sessions・GET|DELETE /v1/sessions/{id}
  GET  /api/apikeys・POST /api/apikeys・POST /api/apikeys/{id}/delete・POST /api/apikeys/settings  [PC のみ] キーの管理
  GET  /api/remote/events    [スマホ] 会話とマイク状態の変化を SSE で受け取る

  スマホのアプリ(app_link.py。会話画面の 📱 で ON にしたときだけ、port + 1000 の口で答える。中身は暗号)
  GET  /api/app              [PC のみ] つなぐ口の様子と QR コード
  POST /api/app              [PC のみ] {"on"} 口を開ける・閉める / {"renew": true} 合言葉を作り直す

安全のため、別オリジンからの接続は allowed_origins に書いたものだけ許可し、
Host ヘッダは 127.0.0.1 / localhost のみ受け付ける(DNS リバインディング対策)。
LAN (スマホ) からは、合言葉の Cookie があるときにコントローラー用の画面と API だけ開ける。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import mimetypes
import os
import queue
import threading
import time
from urllib.parse import unquote
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import hearing
from . import persona
from . import voice_catalog
from .api import CharacterAPI
from .app_link import AppLink
from .learn import mount_learning
from .memory_api import mount_memory
from .navis import NaviHub, mount_navis
from .hearlog import HearingLog
from .stt import MODELS as STT_MODELS
from .navi import ProfileConflict, TalkNavi, _describe_error
from .remote import COOKIE, COOKIE_MAX_AGE, RemoteHub, is_loopback

# 画面 (talk/web) が使う API の版。画面が新しい API を使うようにしたら上げる(common.js の API_VERSION と同じ値)。
# 画面のファイルは毎回ディスクから読まれるので、コードを更新してサーバを起動し直さないと
# 「新しい画面 + 古いサーバ」になる。画面はこの値を見て「サーバを起動し直して」と案内する。
API_VERSION = 17
LOOPBACK_NAMES = {"127.0.0.1", "localhost", "::1"}
REMOTE_PC_ONLY = {"/api/remote/info", "/api/remote/reissue", "/api/remote/pc", "/api/remote/interim"}
REMOTE_EVENTS = {"chat_user", "chat_delta", "chat_done", "chat_error", "proactive", "mic_state",
                 "profile", "reflection", "stage_up", "closer", "star_up", "interim", "hearing_advice", "navi_switched"}
REMOTE_PAGES = {"/remote.html", "/remote.webmanifest"}   # LAN (スマホ) から開ける画面
REMOTE_TEXT_MAX = 1000          # スマホの入力欄から送れる長さ
REMOTE_MSG_KEYS = ("id", "role", "text", "proactive", "ja", "ts", "rating", "source")

mimetypes.add_type("application/manifest+json", ".webmanifest")
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class ChatIn(BaseModel):
    text: str
    source: str = "text"
    alts: List[str] = []        # 音声認識の別候補(声のときだけ)
    segments: List[List[str]] = []   # 区間ごとの候補 [[1 番目, 2 番目, 3 番目], ...]
    overlap: bool = False       # 聞き取りの最中にナビの声が流れていた
    heard: Dict[str, Any] = {}  # 聞き取りの情報 {"engine", "model", "chrome", "lid", "original"}


class FixIn(BaseModel):
    id: str
    text: str


class RefIn(BaseModel):
    ref: str


class ModelIn(BaseModel):
    model: str


class HearingSettingsIn(BaseModel):
    log: bool


class IdIn(BaseModel):
    id: str


class FeedbackIn(BaseModel):
    id: str
    positive: bool


class MicIn(BaseModel):
    on: bool


class HelloIn(BaseModel):
    speaker: bool = True


class AppIn(BaseModel):
    on: Optional[bool] = None
    renew: bool = False


class InterimIn(BaseModel):
    text: str = ""
    whisper: bool = False    # Whisper で書き起こし中


class TtsIn(BaseModel):
    text: str
    rate: float = 1.0
    owner: str = ""             # 頼んだ画面(止めるときに使う)
    gen: int = 0                # 画面が読み上げを止めるたびに増える番号
    voice: Optional[Dict[str, Any]] = None   # 設定画面の試聴(保存前の声の設定)
    preview: bool = False       # 試聴(気持ちで声を変えない)


class TtsCancelIn(BaseModel):
    owner: str
    gen: int


class PackIn(BaseModel):
    pack: str


class PcStateIn(BaseModel):
    conv: bool
    listening: bool = False
    busy: bool = False
    error: str = ""          # 直近の聞き取りのエラー (not-allowed / aborted / audio-capture ...)
    hidden: bool = False     # 会話画面が裏に隠れている


def _sse(event: Dict[str, Any]) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


MAX_AUDIO_BYTES = 8_000_000      # 録音 1 回の上限(webm/opus なら数分ぶん、16kHz の WAV なら約 4 分)


def hearing_advice(audio: Dict[str, Any]) -> List[Dict[str, str]]:
    """録音の様子から、聞き取りやすくするための一言(画面に出す)。値は tools/asr_eval の条件で決めた。"""
    out = []
    if not audio or audio.get("dur", 0) <= 0:
        return out
    # 評価の条件での値(stt.analyze): ふつうの声 -31〜-17 dB / 小さい声 (-28 dB) -50〜-43 dB /
    # ファンの雑音 SN 比 10 dB → 測ると 15〜17 dB / 周りの話し声 SN 比 10 dB → 16〜24 dB / 静かな部屋 → 20 dB 以上
    if audio.get("clip", 0) > 0.003:
        out.append({"code": "clip", "text": "音が割れています。マイクから少し離れるか、マイクの音量を下げてください。"})
    elif audio.get("speech_db", 0) < -40:
        out.append({"code": "quiet", "text": "声が小さいようです。マイクに近づくか、マイクの音量を上げてください。"})
    if audio.get("snr_db", 99) < 18 and audio.get("speech_db", 0) >= -40:
        out.append({"code": "noisy", "text": "周りの音が大きいようです。静かな場所だと聞き取りやすくなります。"})
    return out


def create_app(navi: TalkNavi, trusted_hosts: Optional[List[str]] = None, stt: Any = None,
               studio: Any = None) -> FastAPI:
    """studio = ナビの声を作る係 (tts.VoiceStudio)。None なら PC では声を作らない(ブラウザの声だけ)。"""
    # 複数のナビ (navis.py): 以下は hub を TalkNavi と同じように使う(いま話しているナビに渡る)
    hub = NaviHub.wrap(navi)
    navi = hub  # type: ignore[assignment]
    cfg = hub.base                            # 設定は全体のもの(ナビごとのファイルは各ナビが持つ)
    link = AppLink(cfg)                       # スマホのアプリとつなぐ口 (app_link.py)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        await link.start()
        try:
            yield
        finally:
            await link.stop()

    app = FastAPI(title="Navi English Talk", lifespan=lifespan)
    link.app = app
    app.state.link = link
    if studio is not None and hasattr(studio, "on_event"):
        studio.on_event = navi.bus.publish        # ダウンロードの進み具合を設定画面へ

    app.add_middleware(CORSMiddleware, allow_origins=list(cfg.allowed_origins),
                       allow_methods=["GET", "POST", "PUT"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def private_network(request: Request, call_next):
        """公開サイト (Pages) → localhost の接続に Chrome が求める許可ヘッダ。"""
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            # 画面の更新がスマホなどに古いまま残らないよう、毎回確かめてから使わせる
            response.headers.setdefault("Cache-Control", "no-cache")
        if request.headers.get("access-control-request-private-network") == "true":
            origin = request.headers.get("origin", "")
            if origin in cfg.allowed_origins:
                response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    remote = RemoteHub(cfg.file("remote_token"), cfg.remote_enabled, cfg.port)
    app.state.remote = remote

    lan_open = remote.enabled or bool(cfg.api_lan)     # LAN の端末から届く(スマホ・キャラクター API)
    if trusted_hosts is None and not lan_open:
        trusted_hosts = ["*"] if cfg.host in ("0.0.0.0", "::") else ["127.0.0.1", "localhost"]
    if trusted_hosts is not None:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)

    @app.middleware("http")
    async def lan_guard(request: Request, call_next):
        """LAN に公開しているとき: PC 自身は今まで通り、LAN の端末はコントローラーとキャラクター API だけ。"""
        if not lan_open:
            return await call_next(request)
        path = request.url.path
        if is_loopback(request.client.host if request.client else None):
            # DNS リバインディング対策(TrustedHost の代わり)
            if trusted_hosts is None and (request.url.hostname or "") not in LOOPBACK_NAMES:
                return JSONResponse({"detail": "invalid host"}, status_code=400)
            return await call_next(request)
        if path.startswith("/v1/") and cfg.api_lan:
            return await call_next(request)            # API キーは各 API で確かめる
        if not remote.enabled:
            return JSONResponse({"detail": "forbidden"}, status_code=403)
        if path == "/":
            return RedirectResponse("/remote.html", status_code=303)
        if path in REMOTE_PAGES or path.startswith("/assets/") or path.startswith("/r/"):
            return await call_next(request)
        if path.startswith("/api/remote/") and path not in REMOTE_PC_ONLY:
            if remote.check(request.cookies.get(COOKIE)):
                return await call_next(request)
            return JSONResponse({"detail": "PC の画面に出ている QR コードを読み取り直してください"},
                                status_code=401)
        return JSONResponse({"detail": "forbidden"}, status_code=403)

    # ------------------------------------------------------------------
    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {"ok": True, "name": navi.name, "navi": hub.current_id, "app": "navi-english-talk", "api": API_VERSION,
                "remote": remote.enabled, "llm": "local" if getattr(navi.llm, "local", False) else "claude",
                "stt": stt.status() if stt is not None else {"engine": "chrome", "ready": False}}

    @app.get("/api/hints")
    def answer_hints(text: str = "") -> Dict[str, Any]:
        """💡 答え方のヒント(決まりで作る。LLM は使わない)。"""
        from . import local_talk
        return {"hints": local_talk.answer_hints(str(text or "")[:600])}

    hearlog = HearingLog(os.path.join(cfg.data_dir, "hearing_log"), cfg.hearing_log_max)
    app.state.hearlog = hearlog

    @app.post("/api/stt")
    async def speech_to_text(request: Request) -> Dict[str, Any]:
        """会話画面の録音を Whisper で書き起こす。準備中なら 503(画面は Chrome の結果を使う)。

        Whisper には、あなたの名前・ナビの名前・辞書の言葉・記憶した固有名詞と、
        直前のナビの発言(あなたが何に答えているか)を先に教える。"""
        if stt is None or not stt.ready:
            raise HTTPException(503, "whisper is not ready")
        # audio/* 以外は受け付けない(text/plain などの「単純な」別サイトからの送信を防ぐ)
        ctype = request.headers.get("content-type", "")
        if not ctype.startswith("audio/"):
            raise HTTPException(415, "audio only")
        data = await request.body()
        if not data:
            raise HTTPException(400, "empty audio")
        if len(data) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "audio too long")
        chrome = unquote(request.headers.get("x-chrome-text", ""))[:1000]
        hints = navi.hearing_hints()
        if request.headers.get("x-no-context") == "1":       # マイクのテストなど、会話の外の録音
            hints["context"] = ""
        try:
            res = await asyncio.to_thread(stt.transcribe, data, chrome=chrome, **hints)
        except Exception as exc:
            raise HTTPException(500, f"transcription failed: {type(exc).__name__}")
        lid = ""
        if cfg.hearing_log and request.headers.get("x-no-log") != "1":
            lid = await asyncio.to_thread(hearlog.add, data, ctype, res, chrome, hints["context"])
        advice = hearing_advice(res.get("audio", {}))
        if advice and request.headers.get("x-no-context") != "1":
            navi.bus.publish({"type": "hearing_advice", "advice": advice})   # スマホにも出す
        return {"text": res.get("text", ""), "sec": res.get("sec"), "dur": res.get("dur"),
                "model": res.get("model", getattr(stt, "model_name", "")), "audio": res.get("audio", {}),
                "advice": advice, "skipped": res.get("skipped", ""),
                "dropped": [d.get("why", "") for d in res.get("dropped", [])],
                "avg_logprob": res.get("avg_logprob"), "lid": lid,
                "maybe_japanese": hearing.looks_like_japanese(
                    res.get("text", ""), res.get("avg_logprob") or 0.0,
                    [hints["user_name"], hints["navi_name"]] + list(hints["words"]))}

    @app.post("/api/stt/model")
    def stt_model(body: ModelIn) -> Dict[str, Any]:
        if stt is None:
            raise HTTPException(409, "Whisper を使っていません(--stt chrome で起動しています)")
        if body.model not in STT_MODELS:
            raise HTTPException(400, "unknown model")
        if body.model != stt.model_name or not stt.ready:
            stt.start_loading(model=body.model)
        cfg.update_file(whisper_model=body.model)
        return stt.status()

    @app.get("/api/hearing")
    def hearing_state() -> Dict[str, Any]:
        return {"stt": stt.status() if stt is not None else {"engine": "chrome", "ready": False},
                "log": {"enabled": bool(cfg.hearing_log), "max": cfg.hearing_log_max, **hearlog.summary()}}

    @app.post("/api/hearing/settings")
    def hearing_settings(body: HearingSettingsIn) -> Dict[str, Any]:
        cfg.update_file(hearing_log=bool(body.log))
        return hearing_state()

    @app.get("/api/hearing/log")
    def hearing_log(n: int = 50) -> Dict[str, Any]:
        return {"items": hearlog.items(max(1, min(n, 200))), **hearlog.summary()}

    @app.post("/api/hearing/log/clear")
    def hearing_log_clear() -> Dict[str, Any]:
        return {"removed": hearlog.clear()}

    @app.post("/api/hearing/log/{lid}")
    def hearing_log_ref(lid: str, body: RefIn) -> Dict[str, Any]:
        if not hearlog.update(lid, ref=" ".join(body.ref.split())):
            raise HTTPException(404, "not found")
        return {"item": hearlog.get(lid), **hearlog.summary()}

    @app.get("/api/hearing/log/{lid}/audio")
    def hearing_log_audio(lid: str):
        path = hearlog.audio_path(lid)
        if not path:
            raise HTTPException(404, "not found")
        return FileResponse(path)

    @app.post("/api/hearing/fix")
    def hearing_fix(body: FixIn) -> Dict[str, Any]:
        try:
            res = navi.fix_hearing(body.id, body.text)
        except KeyError:
            raise HTTPException(404, "message not found")
        except ValueError:
            raise HTTPException(400, "empty text")
        if res.get("lid"):
            hearlog.update(res["lid"], ref=res["text"])
        return res

    @app.get("/api/state")
    def state() -> Dict[str, Any]:
        return {
            "name": navi.name,
            "readings": navi.readings(),
            "messages": navi.recent_messages(40),
            "speech": {"lang": cfg.speech_lang, "rate": cfg.voice_rate},
            "voice": navi.profile.voice.to_dict(),
            "navi": hub.current_id,
            "hue": next((int(x.get("hue", 0)) for x in hub.items if x["id"] == hub.current_id), 0),
        }

    # ------------------------------------------------------------------
    # ナビの声 (tts.py)
    # ------------------------------------------------------------------
    def studio_status() -> Dict[str, Any]:
        if studio is None:
            return {"available": False, "reason": "この起動では PC で声を作りません(config.json の tts_enabled)",
                    "packs": {p: {"downloaded": False} for p in voice_catalog.PACKS}}
        return studio.status()

    def voice_error(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
        return JSONResponse({"detail": message, "code": code, **extra}, status_code=status)

    async def speak(body: TtsIn, allow_override: bool) -> Response:
        from . import tts as T
        if studio is None:
            return voice_error(503, "unavailable", studio_status()["reason"])
        s = navi.profile.voice
        if allow_override and isinstance(body.voice, dict):
            s = voice_catalog.VoiceSettings.from_dict(body.voice, base=s)
        if s.engine == voice_catalog.BROWSER:
            return voice_error(409, "browser", "ナビの声はブラウザの声に設定されています")
        mood = (T.mood_shift(navi.mood.energy, navi.mood.valence) if s.mood and not body.preview
                else (1.0, 0.0))
        try:
            fut = studio.submit(body.text[:2000], s, rate=body.rate, mood=mood, owner=body.owner[:64],
                                gen=body.gen)
        except T.NotDownloaded as exc:
            pack = voice_catalog.PACKS[exc.pack]
            return voice_error(409, "not_downloaded",
                               f"声のモデル「{pack.label}」がまだダウンロードされていません", pack=exc.pack)
        except T.Unavailable as exc:
            return voice_error(503, "unavailable", str(exc))
        try:
            wav = await asyncio.wrap_future(fut)
        except T.Cancelled:
            return Response(status_code=204)
        except Exception as exc:  # noqa: BLE001
            return voice_error(500, "error", f"声を作れませんでした: {type(exc).__name__}: {exc}"[:300])
        return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    def warm_voice() -> None:
        """保存した声のモデルを先に読み込む(次の返事の 1 文目が遅れないように)。"""
        if studio is not None:
            try:
                studio.preload(navi.profile.voice)
            except Exception:  # noqa: BLE001 - 読み込みは返事のときにもう一度試す
                pass

    @app.get("/api/voices")
    def voices() -> Dict[str, Any]:
        return {**voice_catalog.catalog(), "status": studio_status(),
                "current": navi.profile.voice.to_dict()}

    @app.get("/api/voices/status")
    def voices_status() -> Dict[str, Any]:
        return studio_status()

    @app.post("/api/voices/download")
    def voices_download(body: PackIn) -> Any:
        from . import tts as T
        if studio is None:
            return voice_error(503, "unavailable", studio_status()["reason"])
        if body.pack not in voice_catalog.PACKS:
            raise HTTPException(404, "unknown pack")
        try:
            return studio.download(body.pack)
        except T.Unavailable as exc:
            return voice_error(503, "unavailable", str(exc))

    @app.post("/api/tts")
    async def text_to_speech(body: TtsIn) -> Response:
        return await speak(body, allow_override=True)

    @app.post("/api/tts/cancel")
    def tts_cancel(body: TtsCancelIn) -> Dict[str, Any]:
        if studio is not None:
            studio.cancel(body.owner[:64], body.gen)
        return {"ok": True}

    @app.post("/api/chat")
    def chat(body: ChatIn, request: Request) -> StreamingResponse:
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "empty message")
        source = body.source if body.source in ("voice", "text") else "text"
        alts = [a for a in body.alts if isinstance(a, str)][:3]
        segments = body.segments[:40]
        heard = {k: v for k, v in (body.heard or {}).items()
                 if k in ("engine", "model", "chrome", "lid", "original", "maybe_japanese", "unsure")
                 and isinstance(v, str)}
        origin = "app" if request.scope.get("navi_app") else "pc"     # どちらの画面から送ったか

        def talk():
            for ev in navi.chat(text, source, alts=alts, origin=origin, segments=segments,
                                overlap=body.overlap, heard=heard):
                if ev["type"] == "user" and heard.get("lid"):
                    hearlog.update(heard["lid"], final=ev["text"])
                yield ev

        def to_the_end():
            """スマホは途中で電波や画面が切れることがある。返事は最後まで作って、会話に残す"""
            line: queue.Queue = queue.Queue()

            def run() -> None:
                try:
                    for ev in talk():
                        line.put(ev)
                finally:
                    line.put(None)

            threading.Thread(target=run, name="navi-app-chat", daemon=True).start()
            while (ev := line.get()) is not None:
                yield ev

        def gen():
            for ev in (to_the_end() if origin == "app" else talk()):
                yield _sse(ev)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    @app.post("/api/feedback")
    def feedback(body: FeedbackIn) -> Dict[str, Any]:
        try:
            navi.feedback(body.id, body.positive)
        except KeyError:
            raise HTTPException(404, "message not found")
        return {"ok": True}

    @app.post("/api/translate")
    def translate(body: IdIn) -> Dict[str, Any]:
        try:
            return {"id": body.id, "ja": navi.translate(body.id)}
        except KeyError:
            raise HTTPException(404, "message not found")
        except Exception as exc:
            raise HTTPException(502, _describe_error(exc))

    @app.get("/api/growth")
    def growth() -> Dict[str, Any]:
        return navi.status()

    def profile_out(extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p = navi.profile
        out = {"profile": p.to_dict(), "rev": p.rev, "effective_name": navi.name,
               "learned_name": navi.memory.get("navi", "name"),
               "describe_ja": persona.describe_base_ja(p.personality),
               "preset": persona.match_preset(p), "readings": navi.readings()}
        out.update(extra or {})
        return out

    async def json_body(request: Request) -> Dict[str, Any]:
        try:
            data = await request.json()
        except Exception:
            raise HTTPException(400, "invalid json")
        if not isinstance(data, dict):
            raise HTTPException(400, "invalid profile")
        return data

    @app.get("/api/profile")
    def get_profile() -> Dict[str, Any]:
        return profile_out()

    @app.put("/api/profile")
    async def put_profile(request: Request) -> Any:
        data = await json_body(request)
        expected = data.pop("expected_rev", None)
        if expected is not None and not isinstance(expected, int):
            raise HTTPException(400, "invalid expected_rev")
        reset_inner = data.pop("reset_inner", False) is True
        try:
            res = navi.set_profile(data, expected_rev=expected, reset_inner=reset_inner)
        except ProfileConflict:
            return JSONResponse({"detail": "別の画面で設定が更新されています", **profile_out()},
                                status_code=409)
        if any(c["key"] == "voice" for c in res["changes"]):
            warm_voice()
        return profile_out({"changes": res["changes"], "summary": res["summary"],
                            "change_size": res["change_size"], "inner_reset": res["inner_reset"]})

    @app.get("/api/profile/meta")
    def profile_meta() -> Dict[str, Any]:
        return persona.meta()

    @app.post("/api/profile/preview")
    async def profile_preview(request: Request) -> Dict[str, Any]:
        data = await json_body(request)
        data.pop("expected_rev", None)
        return navi.preview_profile(data)

    @app.post("/api/profile/sample")
    async def profile_sample(request: Request) -> Dict[str, Any]:
        data = await json_body(request)
        data.pop("expected_rev", None)
        try:
            return await asyncio.to_thread(navi.sample_reply, data)
        except Exception as exc:
            raise HTTPException(502, _describe_error(exc))

    @app.get("/api/profile/history")
    def profile_history() -> Dict[str, Any]:
        items = [{"rev": x.get("rev"), "ts": x.get("ts"), "summary": x.get("summary", ""),
                  "reason": x.get("reason", "")} for x in navi.profile_history()]
        return {"items": list(reversed(items)), "current_rev": navi.profile.rev}

    @app.post("/api/profile/restore")
    async def profile_restore(request: Request) -> Dict[str, Any]:
        data = await json_body(request)
        if not isinstance(data.get("rev"), int):
            raise HTTPException(400, "rev required")
        try:
            res = navi.restore_profile(data["rev"])
        except KeyError:
            raise HTTPException(404, "history not found")
        warm_voice()
        return profile_out({"summary": res["summary"]})

    @app.post("/api/profile/reset")
    def profile_reset() -> Dict[str, Any]:
        res = navi.reset_profile()
        return profile_out({"summary": res["summary"]})

    @app.get("/api/profile/export")
    def profile_export() -> JSONResponse:
        body = {"app": "navi-english-talk", "kind": "profile", "exported_at": int(time.time()),
                "profile": navi.profile.to_dict()}
        stamp = time.strftime("%Y%m%d")
        return JSONResponse(body, headers={
            "Content-Disposition": f'attachment; filename="navi-profile-{stamp}.json"'})

    @app.post("/api/profile/import")
    async def profile_import(request: Request) -> Dict[str, Any]:
        data = await json_body(request)
        raw = data.get("profile") if isinstance(data.get("profile"), dict) else data
        if data.get("kind") not in (None, "profile"):
            raise HTTPException(400, "設定のファイルではありません")
        known = set(persona.Profile().to_dict()) | {"vocab_text"}
        if not (set(raw) & known):
            raise HTTPException(400, "設定の項目が見つかりません")
        p = persona.Profile.from_dict(raw, base=persona.Profile())
        d = p.to_dict()
        d.pop("rev", None)
        return {"profile": d, "describe_ja": persona.describe_base_ja(p.personality)}

    @app.post("/api/abc/reset")
    def abc_reset() -> Dict[str, Any]:
        navi.reset_inner_state()
        return {"ok": True}

    @app.post("/api/sleep")
    def sleep() -> Dict[str, Any]:
        summary = navi.sleep()
        return {"ok": summary is not None, "summary": summary,
                "error": "" if summary is not None else (navi.sleep_error or ""),
                "nothing": summary is None and navi.turns_since_sleep < 1}

    @app.get("/api/diary")
    def diary(n: int = 50) -> Dict[str, Any]:
        return {"entries": navi.journal.tail(max(1, min(n, 500)))}

    def event_stream(types: Optional[set] = None, who: str = "") -> StreamingResponse:
        q = navi.bus.subscribe()

        def presence(delta: int) -> None:
            """会話画面・コントローラーが開いた/閉じたことを相手に知らせる。"""
            if not who or not remote.enabled:
                return
            speaker_before = remote.phone_state()["phone_speaker"]
            remote.attach(who, delta)
            if who == "pc":
                navi.bus.publish({"type": "mic_state", **remote.pc_state()})
            elif speaker_before != remote.phone_state()["phone_speaker"]:
                navi.bus.publish({"type": "phone_state", **remote.phone_state()})

        async def gen():
            presence(+1)
            try:
                yield _sse({"type": "hello"})
                while True:
                    try:
                        ev = await asyncio.to_thread(q.get, True, 15.0)
                        if types is None or ev.get("type") in types:
                            yield _sse(ev)
                    except queue.Empty:
                        yield ": keep-alive\n\n"
            finally:
                navi.bus.unsubscribe(q)
                presence(-1)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    @app.get("/api/events")
    async def events(role: str = "") -> StreamingResponse:
        # 会話画面は role=chat で接続する(スマホに「PC の画面が開いている」と伝えるため)
        return event_stream(who="pc" if role == "chat" else "")

    # ------------------------------------------------------------------
    # スマホのコントローラー
    # ------------------------------------------------------------------
    @app.get("/r/{token}")
    def remote_pair(token: str):
        if not remote.enabled or not remote.check(token):
            return HTMLResponse(
                "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                "<body style='font-family:sans-serif;padding:24px;line-height:1.7'>"
                "<h2>この QR コードは使えません</h2><p>PC の会話画面で 📱 ボタンを押し、"
                "表示された新しい QR コードを読み取ってください。</p></body>", status_code=403)
        resp = RedirectResponse("/remote.html", status_code=303)
        resp.set_cookie(COOKIE, token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="strict")
        return resp

    @app.get("/api/remote/info")
    def remote_info() -> Dict[str, Any]:
        return remote.info()

    @app.post("/api/remote/reissue")
    def remote_reissue() -> Dict[str, Any]:
        if not remote.enabled:
            raise HTTPException(409, "remote is disabled")
        remote.reissue()
        return remote.info()

    @app.post("/api/remote/pc")
    def remote_pc(body: PcStateIn) -> Dict[str, Any]:
        st = remote.set_pc(body.conv, body.listening, body.busy, body.error[:40], body.hidden)
        navi.bus.publish({"type": "mic_state", **st})
        return {**st, **remote.phone_state()}

    def remote_msgs(msgs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [{k: m.get(k) for k in REMOTE_MSG_KEYS if m.get(k) is not None} for m in msgs]

    def remote_status() -> Dict[str, Any]:
        st = navi.stage()
        return {"mood": navi.mood.label_ja(), "stage": st.name, "level": st.level,
                "busy": navi.busy()}

    @app.get("/api/remote/state")
    def remote_state() -> Dict[str, Any]:
        msgs = navi.recent_messages(40)
        return {"name": navi.name, "readings": navi.readings(), "messages": remote_msgs(msgs),
                "more": len(navi.history) > len(msgs), "mic": remote.pc_state(),
                "voice": navi.profile.voice.to_dict(), "voice_label": navi.profile.voice.summary(),
                "api": API_VERSION, **remote_status()}

    @app.get("/api/remote/status")
    def remote_status_api() -> Dict[str, Any]:
        """ヘッダーに出す気分・成長段階(振り返りのあとにスマホが取り直す)。"""
        return remote_status()

    @app.get("/api/remote/history")
    def remote_history(before: str, n: int = 30) -> Dict[str, Any]:
        """before より前の会話を n 件(古い順)。"""
        n = max(1, min(n, 100))
        with navi._lock:
            ids = [m["id"] for m in navi.history]
        if before not in ids:
            raise HTTPException(404, "message not found")
        i = ids.index(before)
        older = navi.recent_messages(len(ids))[max(0, i - n):i]
        return {"messages": remote_msgs(older), "more": i - n > 0}

    @app.post("/api/remote/feedback")
    def remote_feedback(body: FeedbackIn) -> Dict[str, Any]:
        return feedback(body)

    @app.post("/api/remote/fix")
    def remote_fix(body: FixIn) -> Dict[str, Any]:
        return hearing_fix(body)

    @app.post("/api/remote/interim")
    def remote_interim(body: InterimIn) -> Dict[str, Any]:
        navi.bus.publish({"type": "interim", "text": body.text.strip()[:500],
                          "whisper": body.whisper})
        return {"ok": True}

    @app.post("/api/remote/mic")
    def remote_mic(body: MicIn) -> Dict[str, Any]:
        navi.bus.publish({"type": "remote_mic", "on": body.on})
        return {"ok": True, "mic": remote.pc_state()}

    @app.post("/api/remote/chat")
    def remote_chat(body: ChatIn) -> Dict[str, Any]:
        """スマホの入力欄から送る。返事はイベント (chat_delta / chat_done) で全画面に流れる。"""
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "empty message")
        if len(text) > REMOTE_TEXT_MAX:
            raise HTTPException(413, f"{REMOTE_TEXT_MAX} 文字までにしてください")
        if navi.busy():
            raise HTTPException(409, "ナビが返事をしているところです。少し待ってから送ってください")

        def run() -> None:
            for _ in navi.chat(text, "text", origin="phone"):
                pass

        threading.Thread(target=run, name="navi-remote-chat", daemon=True).start()
        return {"ok": True}

    @app.post("/api/remote/translate")
    def remote_translate(body: IdIn) -> Dict[str, Any]:
        return translate(body)

    @app.post("/api/remote/hello")
    def remote_hello(body: HelloIn) -> Dict[str, Any]:
        """スマホの心拍(15 秒ごと)。speaker = スマホから声を出すか。"""
        if remote.set_phone(body.speaker):
            navi.bus.publish({"type": "phone_state", **remote.phone_state()})
        return {"ok": True, "mic": remote.pc_state()}

    @app.post("/api/remote/bye")
    def remote_bye() -> Dict[str, Any]:
        """スマホの画面が閉じられた(sendBeacon)。PC が読み上げを引き継ぐ。"""
        if remote.set_phone(False, online=False):
            navi.bus.publish({"type": "phone_state", **remote.phone_state()})
        return {"ok": True}

    @app.post("/api/remote/spoken")
    def remote_spoken(body: IdIn) -> Dict[str, Any]:
        """スマホが返事を読み終えた。PC はこれを待ってから聞き取りを再開する。"""
        navi.bus.publish({"type": "phone_spoken", "id": body.id})
        return {"ok": True}

    @app.post("/api/remote/tts")
    async def remote_tts(body: TtsIn) -> Response:
        """スマホから声を出すときも、PC で作った同じナビの声を使う(声の設定は変えられない)。"""
        return await speak(body, allow_override=False)

    @app.post("/api/remote/tts/cancel")
    def remote_tts_cancel(body: TtsCancelIn) -> Dict[str, Any]:
        return tts_cancel(body)

    @app.get("/api/remote/events")
    async def remote_events() -> StreamingResponse:
        return event_stream(REMOTE_EVENTS, who="phone")

    # ------------------------------------------------------------------
    # スマホのアプリとつなぐ口(app_link.py)。この 2 つは、アプリの側からは開けない
    # ------------------------------------------------------------------
    @app.get("/api/app")
    def app_view() -> Dict[str, Any]:
        return link.view()

    @app.post("/api/app")
    async def app_set(body: AppIn) -> Dict[str, Any]:
        if body.renew:
            link.renew()
        if body.on is not None:
            cfg.update_file(app_enabled=body.on)
        await link.refresh()
        return link.view()

    # ------------------------------------------------------------------
    # キャラクター会話 API (/v1)。ほかのアプリから使うので、どのオリジンからでも呼べる
    # (Cookie ではなく API キーで確かめるので、知らないサイトがキーなしで使うことはできない)
    # ------------------------------------------------------------------
    mount_learning(app, navi)                 # 英語の学習(learn.py)
    mount_navis(app, hub, studio)             # 複数のナビ(navis.py)
    mount_memory(app, navi)                   # 記憶の手直し(memory_api.py)

    character_api = CharacterAPI(navi, studio)
    character_api.mount(app)
    app.state.character_api = character_api

    @app.middleware("http")
    async def api_cors(request: Request, call_next):
        if not request.url.path.startswith("/v1/"):
            return await call_next(request)
        response = Response(status_code=204) if request.method == "OPTIONS" else await call_next(request)
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-API-Key"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        response.headers["Access-Control-Expose-Headers"] = "X-Navi-Voice"
        response.headers["Access-Control-Max-Age"] = "600"
        if request.headers.get("access-control-request-private-network") == "true":
            response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    # 画面(API より後にマウントする)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
