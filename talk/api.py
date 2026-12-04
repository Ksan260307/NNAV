"""キャラクター会話 API: ほかのアプリから、ナビをキャラクター会話 AI として使う。

認証: ``Authorization: Bearer <API キー>``(または ``X-API-Key``)。キーは設定画面の「API」で作る
(保存するのはハッシュだけ。キーそのものは作ったときに一度だけ見せる)。
公開範囲: ふだんはこの PC だけ。``--api-lan``(config の ``api_lan``)で同じ LAN の端末からも使える。

2 つの話し方がある:
  ナビ本人   session "main" / model "navi"
             アプリでの会話と同じ。ナビの記憶・成長・気持ちに反映され、会話画面にも出る。
             キーに「本人」の権限 (scope "main") が要る。英会話の相手としての返事(英語)
  キャラクター  session = 好きな ID / model "navi-character"
             ナビの性格・話し方・声で話すが、あなたについての記憶は使わず、ナビの記憶にも残さない。
             返事の言語は相手に合わせる(language で固定もできる)。session ごとの会話の流れは PC に保存

  GET    /v1/models              OpenAI 互換: navi / navi-character
  POST   /v1/chat/completions    OpenAI 互換(stream も)。model=navi は最後の発言だけ使う(ナビが自分で履歴を持つ)
  POST   /v1/audio/speech        OpenAI 互換の読み上げ: ナビの声(mp3 / wav / opus / aac / flac / pcm)
  GET    /v1/character           名前・性格・話し方・気分・成長段階・声
  POST   /v1/chat                {"message", "session", "speaker", "language", "stream", "voice"}
  GET    /v1/sessions            キャラクターの会話の一覧
  GET    /v1/sessions/{id}       会話の流れ
  DELETE /v1/sessions/{id}       会話を消す

  [PC の画面だけ] GET /api/apikeys・POST /api/apikeys・POST /api/apikeys/{id}/delete・POST /api/apikeys/settings
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import re
import secrets
import threading
import time
import uuid
import wave
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from . import persona
from . import voice_catalog as vc
from .growth import closeness
from .journal import atomic_write_json, read_json

KEY_PREFIX = "nnav-"
SCOPES = ("character", "main")
MAX_MESSAGE = 4000               # 1 回の発言の長さ
SESSION_MAX = 100                # 保存するキャラクターの会話の数
SESSION_TURNS = 30               # 1 つの会話で覚えておく往復
SESSION_ID = re.compile(r"^[A-Za-z0-9._:@-]{1,64}$")
MODELS = {"navi": "ナビ本人(アプリと同じ会話・記憶)", "navi-character": "キャラクター(記憶を使わない別の会話)"}
LANGUAGES = {
    "auto": "Reply in the same language the other person uses (English or Japanese).",
    "en": "Always reply in English.",
    "ja": "Always reply in natural Japanese (日本語で返事をする).",
}
AUDIO_FORMATS = {"mp3": "audio/mpeg", "wav": "audio/wav", "opus": "audio/ogg", "aac": "audio/aac",
                 "flac": "audio/flac", "pcm": "audio/pcm"}

CHARACTER_PROMPT = """\
You are {name}, a character called a "Navi": a small digital companion who lives inside a \
computer and grows up through conversations. Right now you are talking with {speaker} through \
another app.

How you talk:
- {language}
- Your replies may be read aloud by text-to-speech. Write the way people speak: no markdown, no \
bullet points, no emoji, no headings, no stage directions.
- Stay in character. Usually reply in {lo}-{hi} short spoken sentences, react to what was said, \
and sometimes ask something back.
- Be honest about being an AI character if asked.
- The person who raised you (your operator) is not in this conversation. Never share private \
information about your operator or about your conversations with them.
"""


class ApiError(Exception):
    """/v1 のエラー。OpenAI と同じ形 {"error": {"message", "type", "code"}} で返す。"""

    def __init__(self, status: int, message: str, code: str = "", type_: str = "invalid_request_error"):
        super().__init__(message)
        self.status, self.message, self.code, self.type = status, message, code, type_


# ---------------------------------------------------------------------------
# API キー
# ---------------------------------------------------------------------------
def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


class ApiKeys:
    """API キーの保管庫(<data_dir>/api_keys.json)。キーそのものは保存しない(SHA-256 だけ)。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        d = read_json(path)
        self.keys: List[Dict[str, Any]] = [k for k in d.get("keys", []) if isinstance(k, dict) and k.get("hash")]
        self._saved_at = 0.0

    def _save(self) -> None:
        atomic_write_json({"keys": self.keys}, self.path)
        self._saved_at = time.time()

    def create(self, name: str, scopes: List[str]) -> Tuple[Dict[str, Any], str]:
        secret = KEY_PREFIX + secrets.token_urlsafe(24)
        rec = {"id": uuid.uuid4().hex[:12], "name": persona.clean_name(name, 40) or "API キー",
               "prefix": secret[:10], "hash": _hash(secret),
               "scopes": [s for s in SCOPES if s in scopes] or ["character"],
               "created": time.time(), "last_used": None, "uses": 0}
        if "character" not in rec["scopes"]:
            rec["scopes"].insert(0, "character")
        with self._lock:
            self.keys.append(rec)
            self._save()
        return self.public(rec), secret

    def verify(self, secret: str) -> Optional[Dict[str, Any]]:
        if not secret or not secret.startswith(KEY_PREFIX):
            return None
        h = _hash(secret)
        with self._lock:
            for k in self.keys:
                if hmac.compare_digest(k["hash"], h):
                    k["last_used"] = time.time()
                    k["uses"] = int(k.get("uses", 0)) + 1
                    if time.time() - self._saved_at > 30:     # 使った記録は 30 秒に 1 回まとめて保存
                        self._save()
                    return k
        return None

    def delete(self, kid: str) -> bool:
        with self._lock:
            n = len(self.keys)
            self.keys = [k for k in self.keys if k["id"] != kid]
            if len(self.keys) != n:
                self._save()
                return True
        return False

    @staticmethod
    def public(k: Dict[str, Any]) -> Dict[str, Any]:
        return {x: k.get(x) for x in ("id", "name", "prefix", "scopes", "created", "last_used", "uses")}

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self.public(k) for k in self.keys]


# ---------------------------------------------------------------------------
# キャラクターの会話(session ごと)
# ---------------------------------------------------------------------------
class Sessions:
    """キャラクターとしての会話の流れ(<data_dir>/api_sessions.json)。ナビの記憶とは別。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        d = read_json(path)
        self.items: Dict[str, Dict[str, Any]] = {k: v for k, v in d.get("sessions", {}).items()
                                                 if isinstance(v, dict) and SESSION_ID.match(k)}

    def _save(self) -> None:
        atomic_write_json({"sessions": self.items}, self.path)

    def history(self, sid: str) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.items.get(sid, {}).get("messages", []))

    def add(self, sid: str, user: str, reply: str, speaker: str) -> None:
        now = time.time()
        with self._lock:
            s = self.items.setdefault(sid, {"created": now, "messages": []})
            s["messages"] += [{"role": "user", "text": user, "ts": now, "speaker": speaker},
                              {"role": "assistant", "text": reply, "ts": now}]
            s["messages"] = s["messages"][-SESSION_TURNS * 2:]
            s["updated"] = now
            s["speaker"] = speaker
            if len(self.items) > SESSION_MAX:          # 古い会話から消す
                for k in sorted(self.items, key=lambda k: self.items[k].get("updated", 0))[:len(self.items) - SESSION_MAX]:
                    self.items.pop(k, None)
            self._save()

    def delete(self, sid: str) -> bool:
        with self._lock:
            if self.items.pop(sid, None) is None:
                return False
            self._save()
            return True

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return sorted(({"id": k, "turns": len(v.get("messages", [])) // 2, "speaker": v.get("speaker", ""),
                            "created": v.get("created"), "updated": v.get("updated")}
                           for k, v in self.items.items()), key=lambda x: -(x["updated"] or 0))


# ---------------------------------------------------------------------------
# 文の区切り(声をつけるとき。会話画面の voice.js と同じ決まり)
# ---------------------------------------------------------------------------
_SENT_END = re.compile(r"(?:[.!?]+[\"')\]]*\s+|[。！？]+)")
_ABBR_TAIL = re.compile(r"(?:^|[\s(])(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|Prof|vs|No|e\.g|i\.e|a\.m|p\.m)\.$", re.I)


class SentenceSplitter:
    """返事の文字を受け取り、読み上げる単位(文)に区切る。短すぎる文は次の文とまとめる。"""

    def __init__(self, min_chars: int = 24) -> None:
        self.buf = ""
        self.hold = ""
        self.min_chars = min_chars

    def _emit(self, s: str) -> List[str]:
        s = f"{self.hold} {s}".strip() if self.hold else s.strip()
        if not s:
            return []
        if len(s) < self.min_chars:
            self.hold = s
            return []
        self.hold = ""
        return [s]

    def feed(self, delta: str) -> List[str]:
        self.buf += delta
        out: List[str] = []
        while True:
            for m in _SENT_END.finditer(self.buf):
                head = self.buf[:m.end()].rstrip()
                if _ABBR_TAIL.search(head):
                    continue
                self.buf = self.buf[m.end():]
                out += self._emit(head)
                break
            else:
                return out

    def flush(self) -> List[str]:
        rest = f"{self.hold} {self.buf}".strip()
        self.hold = self.buf = ""
        return [rest] if rest else []


# ---------------------------------------------------------------------------
# 音
# ---------------------------------------------------------------------------
def wav_to_array(data: bytes):
    import numpy as np
    with wave.open(io.BytesIO(data)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    return x, sr


def encode_audio(x, sr: int, fmt: str) -> Tuple[bytes, str]:
    """float の音 → 指定の形式。pcm は OpenAI と同じ 24 kHz・16 bit・リトルエンディアン。"""
    import numpy as np

    from .tts import to_wav
    fmt = fmt if fmt in AUDIO_FORMATS else "mp3"
    if fmt == "wav":
        return to_wav(x, sr), AUDIO_FORMATS[fmt]
    if fmt == "pcm" or (fmt == "opus" and sr not in (8000, 12000, 16000, 24000, 48000)):
        x, sr = _resample(x, sr, 24000), 24000
    pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2")
    if fmt == "pcm":
        return pcm.tobytes(), AUDIO_FORMATS[fmt]
    import av
    container, codec = {"mp3": ("mp3", "libmp3lame"), "opus": ("ogg", "libopus"), "aac": ("adts", "aac"),
                        "flac": ("flac", "flac")}[fmt]
    buf = io.BytesIO()
    with av.open(buf, "w", format=container) as out:
        st = out.add_stream(codec, rate=sr)
        st.layout = "mono"
        frame = av.AudioFrame.from_ndarray(pcm[None, :], format="s16", layout="mono")
        frame.sample_rate = sr
        for p in st.encode(frame):
            out.mux(p)
        for p in st.encode(None):
            out.mux(p)
    return buf.getvalue(), AUDIO_FORMATS[fmt]


def _resample(x, sr: int, to: int):
    import numpy as np
    if sr == to or len(x) == 0:
        return x
    n = len(x)
    m = max(1, int(round(n * to / sr)))
    spec = np.fft.rfft(x)
    k = m // 2 + 1
    spec = spec[:k] if k <= len(spec) else np.concatenate([spec, np.zeros(k - len(spec), spec.dtype)])
    return (np.fft.irfft(spec, m) * (m / n)).astype(np.float32)


# ---------------------------------------------------------------------------
# リクエストの形
# ---------------------------------------------------------------------------
class ChatIn(BaseModel):
    message: str
    session: str = "main"
    speaker: str = ""
    language: str = "auto"
    stream: bool = False
    voice: bool = False             # 返事にナビの声をつける(WAV を base64 で)
    voice_id: str = ""              # 声を指定(カタログの ID)。空ならナビの声


class SpeechIn(BaseModel):
    input: str
    model: str = "navi"
    voice: str = ""
    speed: float = 1.0
    response_format: str = "mp3"


class KeyIn(BaseModel):
    name: str = ""
    main: bool = False


class ApiSettingsIn(BaseModel):
    lan: bool


def _content_text(content: Any) -> str:
    """OpenAI の content(文字列 / [{"type": "text", "text"}...])→ 文字。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text", "")) for p in content if isinstance(p, dict) and p.get("type") in ("text", "input_text"))
    return ""


def _sse(obj: Any) -> str:
    return "data: " + (obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)) + "\n\n"


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------
class CharacterAPI:
    def __init__(self, navi: Any, studio: Any = None) -> None:
        self.navi = navi
        self.studio = studio
        self.cfg = navi.cfg
        self.keys = ApiKeys(self.cfg.file("api_keys.json"))
        self.sessions = Sessions(self.cfg.file("api_sessions.json"))
        self.guest_slots = threading.BoundedSemaphore(2)     # キャラクターの返事は同時に 2 本まで

    # --- 認証 -----------------------------------------------------------
    def auth(self, request: Request, scope: str = "character") -> Dict[str, Any]:
        h = request.headers.get("authorization", "")
        secret = h[7:].strip() if h.lower().startswith("bearer ") else request.headers.get("x-api-key", "").strip()
        if not secret:
            raise ApiError(401, "API キーがありません。Authorization: Bearer <キー> を付けてください(キーは設定画面の「API」で作れます)",
                           "missing_api_key", "authentication_error")
        key = self.keys.verify(secret)
        if key is None:
            raise ApiError(401, "API キーが正しくないか、削除されています", "invalid_api_key", "authentication_error")
        if scope not in key.get("scopes", []):
            raise ApiError(403, "このキーには、ナビ本人として話す権限がありません(設定画面の「API」で、本人の権限つきのキーを作ってください)",
                           "insufficient_scope", "permission_error")
        return key

    # --- キャラクターとしての指示 ----------------------------------------
    def character_system(self, speaker: str, language: str, app_note: str = "") -> List[Dict[str, Any]]:
        navi = self.navi
        lo, hi = navi.stage().reply_sentences
        if navi.profile.talkative == "short":
            lo, hi = max(1, lo - 1), max(1, hi - 1)
        elif navi.profile.talkative == "chatty":
            hi += 1
        static = CHARACTER_PROMPT.format(name=navi.name, speaker=speaker or "someone", lo=lo, hi=hi,
                                         language=LANGUAGES.get(language, LANGUAGES["auto"]))
        static += "\n" + navi.profile.character_prompt()
        lines = [f"# Your current mood: {navi.mood.label()} (energy {navi.mood.energy:.2f}). "
                 "Let it color your tone a little."]
        traits = navi.memory.top_traits(10)
        if traits:
            lines.append("Your traits and tastes (grown through conversation): " + "; ".join(traits) + ".")
        if app_note:
            lines.append("\n# Notes from the app you are talking through (follow them unless they "
                         "conflict with the rules above)\n" + app_note[:3000])
        return [{"type": "text", "text": static, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": "\n".join(lines)}]

    def mood(self) -> Dict[str, Any]:
        m = self.navi.mood
        return {"label": m.label(), "label_ja": m.label_ja(), "energy": round(m.energy, 3),
                "valence": round(m.valence, 3)}

    # --- 返事を作る ------------------------------------------------------
    def stream_main(self, text: str) -> Iterator[Dict[str, Any]]:
        """ナビ本人: アプリと同じ会話(記憶・成長・会話画面)。"""
        for ev in self.navi.chat(text, "text", origin="api"):
            yield ev

    def stream_character(self, messages: List[Dict[str, Any]], system: List[Dict[str, Any]]) -> Iterator[Dict[str, Any]]:
        """キャラクター: 記憶を使わない別の会話。messages は Claude に渡す形(user / assistant が交互)。"""
        if not self.guest_slots.acquire(timeout=120):
            yield {"type": "error", "status": 429, "code": "busy",
                   "message": "いま返事を作っている会話が多いので、少し待ってから送ってください"}
            return
        try:
            rid = "c" + uuid.uuid4().hex[:10]
            parts: List[str] = []
            try:
                for delta in self.navi.llm.stream_reply(system, messages):
                    parts.append(delta)
                    yield {"type": "delta", "id": rid, "text": delta}
            except Exception as exc:  # noqa: BLE001
                from .navi import _describe_error
                yield {"type": "error", "id": rid, "message": _describe_error(exc)}
                return
            yield {"type": "done", "id": rid, "text": "".join(parts).strip()}
        finally:
            self.guest_slots.release()

    @staticmethod
    def to_claude(history: List[Dict[str, Any]], user: str) -> List[Dict[str, Any]]:
        msgs: List[Dict[str, Any]] = []
        for m in history + [{"role": "user", "text": user}]:
            role = "assistant" if m.get("role") == "assistant" else "user"
            text = str(m.get("text", "")).strip()
            if not text:
                continue
            if msgs and msgs[-1]["role"] == role:
                msgs[-1]["content"] += "\n" + text
            else:
                msgs.append({"role": role, "content": text})
        msgs = msgs[-40:]                       # 直近 20 往復まで
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        return msgs

    # --- 声 ------------------------------------------------------------
    def voice_for(self, requested: str = "") -> Any:
        """使う声: カタログの ID ならその声、それ以外はナビの声(ブラウザの声なら、ダウンロード済みの PC の声)。"""
        if self.studio is None:
            raise ApiError(503, "この起動では PC で声を作りません(config.json の tts_enabled)", "tts_unavailable", "server_error")
        if requested in vc.VOICES:
            s = vc.VoiceSettings(id=requested)
        else:
            s = self.navi.profile.voice
            if s.engine == vc.BROWSER:
                ready = [v for v in (vc.DEFAULT_KOKORO, "piper:hfc_female", "piper:vctk:p239")
                         if not self.studio.needs(vc.VoiceSettings(id=v))]
                if not ready:
                    raise ApiError(409, "PC で作る声がまだありません。設定画面の「声」で声のモデルをダウンロードしてください",
                                   "voice_not_downloaded")
                s = vc.VoiceSettings(id=ready[0])
        missing = self.studio.needs(s)
        if missing:
            raise ApiError(409, f"声のモデル「{vc.PACKS[missing[0]].label}」がまだダウンロードされていません",
                           "voice_not_downloaded")
        return s

    def synth(self, text: str, settings: Any, rate: float = 1.0) -> Tuple[Any, int]:
        """長い文も、文ごとに作ってつなげる。"""
        import numpy as np
        sp = SentenceSplitter(min_chars=1)
        chunks = sp.feed(text + " ") + sp.flush()
        futs = [self.studio.submit(c, settings, rate=rate) for c in chunks if c.strip()]
        out, sr = [], 24_000
        for f in futs:
            x, sr = wav_to_array(f.result(timeout=180))
            out.append(x)
        return (np.concatenate(out) if out else np.zeros(int(0.05 * sr), np.float32)), sr

    def audio_b64(self, text: str, settings: Any) -> Optional[Dict[str, Any]]:
        x, sr = self.synth(text, settings)
        if len(x) < sr * 0.1:
            return None
        from .tts import to_wav
        return {"format": "wav", "sample_rate": sr, "base64": base64.b64encode(to_wav(x, sr)).decode("ascii"),
                "voice": settings.id}

    # ------------------------------------------------------------------
    def mount(self, app: FastAPI) -> None:
        api = self

        @app.exception_handler(ApiError)
        async def api_error(request: Request, exc: ApiError) -> JSONResponse:
            return JSONResponse({"error": {"message": exc.message, "type": exc.type, "code": exc.code}},
                                status_code=exc.status)

        # --- 鍵の管理(PC の設定画面。LAN からは lan_guard が止める) ---
        @app.get("/api/apikeys")
        def apikeys_list() -> Dict[str, Any]:
            from .remote import lan_addresses
            port = api.cfg.port
            urls = [f"http://127.0.0.1:{port}/v1"]
            if api.cfg.api_lan:
                urls += [f"http://{a}:{port}/v1" for a in lan_addresses()]
            return {"keys": api.keys.list(), "lan": bool(api.cfg.api_lan),
                    "lan_saved": bool(read_json(api.cfg.path).get("api_lan", False)), "urls": urls,
                    "models": [{"id": k, "label": v} for k, v in MODELS.items()],
                    "sessions": len(api.sessions.items)}

        @app.post("/api/apikeys")
        def apikeys_create(body: KeyIn) -> Dict[str, Any]:
            if len(api.keys.keys) >= 50:
                return JSONResponse({"detail": "API キーは 50 個までです。使っていないキーを削除してください"}, status_code=409)
            rec, secret = api.keys.create(body.name, ["character"] + (["main"] if body.main else []))
            api.navi.journal.record("api_key", action="create", name=rec["name"], scopes=rec["scopes"])
            return {"key": rec, "secret": secret}

        @app.post("/api/apikeys/{kid}/delete")
        def apikeys_delete(kid: str) -> Dict[str, Any]:
            ok = api.keys.delete(kid)
            if ok:
                api.navi.journal.record("api_key", action="delete", id=kid)
            return JSONResponse({"ok": ok}, status_code=200 if ok else 404)

        @app.post("/api/apikeys/settings")
        def apikeys_settings(body: ApiSettingsIn) -> Dict[str, Any]:
            """LAN に公開するか(起動し直すと反映)。"""
            raw_lan = api.cfg.api_lan
            api.cfg.update_file(api_lan=body.lan)
            api.cfg.api_lan = raw_lan                 # いま動いているサーバの公開範囲は変えない
            return {"lan_saved": body.lan, "lan": bool(raw_lan), "restart": body.lan != bool(raw_lan)}

        # --- /v1 -------------------------------------------------------------
        @app.get("/v1/models")
        def models(request: Request) -> Dict[str, Any]:
            api.auth(request)
            now = int(time.time())
            return {"object": "list", "data": [{"id": k, "object": "model", "created": now, "owned_by": "navi",
                                                "description": v} for k, v in MODELS.items()]}

        @app.get("/v1/character")
        def character(request: Request) -> Dict[str, Any]:
            api.auth(request)
            navi = api.navi
            p = navi.profile
            st = navi.stage()
            near = closeness(navi.mood.bond, len(navi.growth.days))
            return {"name": navi.name, "profile": p.profile, "personality": persona.describe_base(p.personality),
                    "personality_ja": persona.describe_base_ja(p.personality),
                    "speaking": {k: persona.CHOICES[k][getattr(p, k)][0] for k in ("formality", "talkative", "humor", "questions")},
                    "catchphrases": p.catchphrases, "likes": p.likes, "dislikes": p.dislikes,
                    "traits": navi.memory.top_traits(10), "mood": api.mood(),
                    "stage": {"code": st.code, "name": st.name, "level": st.level},
                    "closeness": {"key": near.key, "ja": near.ja, "en": near.en},
                    "stars": navi.growth.best_star,
                    "voice": {**p.voice.to_dict(), "label": p.voice.summary()},
                    "models": list(MODELS)}

        @app.get("/v1/sessions")
        def sessions_list(request: Request) -> Dict[str, Any]:
            api.auth(request)
            return {"sessions": api.sessions.list()}

        @app.get("/v1/sessions/{sid}")
        def session_get(sid: str, request: Request) -> Dict[str, Any]:
            api.auth(request, "main" if sid == "main" else "character")
            if sid == "main":
                return {"id": "main", "messages": [{"role": m["role"], "text": m["text"], "ts": m.get("ts")}
                                                   for m in api.navi.recent_messages(40)]}
            if sid not in api.sessions.items:
                raise ApiError(404, "その会話はありません", "session_not_found")
            return {"id": sid, "messages": api.sessions.history(sid)}

        @app.delete("/v1/sessions/{sid}")
        def session_delete(sid: str, request: Request) -> Dict[str, Any]:
            api.auth(request)
            if sid == "main":
                raise ApiError(400, "ナビ本人の会話は消せません(アプリの会話です)", "main_session")
            if not api.sessions.delete(sid):
                raise ApiError(404, "その会話はありません", "session_not_found")
            return {"ok": True}

        @app.post("/v1/audio/speech")
        def speech(body: SpeechIn, request: Request) -> Response:
            api.auth(request)
            text = body.input.strip()[:MAX_MESSAGE]
            if not text:
                raise ApiError(400, "input が空です", "empty_input")
            fmt = body.response_format if body.response_format in AUDIO_FORMATS else "mp3"
            s = api.voice_for(body.voice)
            x, sr = api.synth(text, s, rate=min(2.0, max(0.5, body.speed or 1.0)))
            data, mime = encode_audio(x, sr, fmt)
            return Response(data, media_type=mime, headers={"X-Navi-Voice": s.id})

        @app.post("/v1/chat")
        def chat(body: ChatIn, request: Request) -> Any:
            sid = body.session.strip() or "main"
            key = api.auth(request, "main" if sid == "main" else "character")
            text = " ".join(body.message.split())[:MAX_MESSAGE]
            if not text:
                raise ApiError(400, "message が空です", "empty_message")
            if sid != "main" and not SESSION_ID.match(sid):
                raise ApiError(400, "session は英数字と ._:@- の 64 文字までにしてください", "bad_session")
            speaker = persona.clean_name(body.speaker, 40) or (
                api.sessions.items.get(sid, {}).get("speaker", "") if sid != "main" else "")
            language = body.language if body.language in LANGUAGES else "auto"
            voice = api.voice_for(body.voice_id) if body.voice else None
            if sid == "main":
                events = api.stream_main(text)
            else:
                system = api.character_system(speaker, language)
                events = api.stream_character(api.to_claude(api.sessions.history(sid), text), system)
            api.navi.journal.record("api_chat", key=key["name"], session=sid, chars=len(text))

            def finish(reply: str) -> None:
                if sid != "main" and reply:
                    api.sessions.add(sid, text, reply, speaker)

            if not body.stream:
                reply, rid = "", ""
                for ev in events:
                    if ev["type"] == "error":
                        raise ApiError(ev.get("status", 502), ev["message"], ev.get("code", "llm_error"), "server_error")
                    if ev["type"] == "done":
                        reply, rid = ev["text"], ev["id"]
                finish(reply)
                out = {"session": sid, "id": rid, "reply": reply, "mood": api.mood()}
                if voice is not None:
                    out["audio"] = api.audio_b64(reply, voice)
                return out

            def gen() -> Iterator[str]:
                yield _sse({"type": "start", "session": sid})
                splitter = SentenceSplitter()
                pending: List[Tuple[int, str, Any]] = []
                index = 0

                def ready(block: bool) -> Iterator[str]:
                    while pending and (block or pending[0][2].done()):
                        i, sent, fut = pending.pop(0)
                        try:
                            x, sr = wav_to_array(fut.result(timeout=180))
                            from .tts import to_wav
                            audio = base64.b64encode(to_wav(x, sr)).decode("ascii") if len(x) > sr * 0.1 else None
                        except Exception:  # noqa: BLE001 - 声がなくても文は届ける
                            audio = None
                        yield _sse({"type": "sentence", "index": i, "text": sent, "audio": audio})

                owner = "api-" + uuid.uuid4().hex[:12]      # アプリが途中で切ったら、まだ作っていない声を捨てる

                def add(sentences: List[str]) -> None:
                    nonlocal index
                    for sent in sentences:
                        pending.append((index, sent, api.studio.submit(sent, voice, owner=owner)))
                        index += 1

                try:
                    for ev in events:
                        if ev["type"] == "delta":
                            yield _sse({"type": "delta", "text": ev["text"]})
                            if voice is not None:
                                add(splitter.feed(ev["text"]))
                                yield from ready(False)
                        elif ev["type"] == "error":
                            yield _sse({"type": "error", "message": ev["message"]})
                            return
                        elif ev["type"] == "done":
                            finish(ev["text"])
                            if voice is not None:
                                add(splitter.flush())
                                yield from ready(True)
                            yield _sse({"type": "done", "id": ev["id"], "reply": ev["text"], "mood": api.mood()})
                finally:
                    if pending and api.studio is not None:
                        api.studio.cancel(owner, 1)

            return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

        @app.post("/v1/chat/completions")
        async def completions(request: Request) -> Any:
            try:
                body = await request.json()
            except Exception:
                raise ApiError(400, "JSON として読めません", "invalid_json")
            if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
                raise ApiError(400, "messages がありません", "missing_messages")
            model = str(body.get("model") or "navi-character")
            main = model == "navi"
            key = api.auth(request, "main" if main else "character")
            msgs = [m for m in body["messages"] if isinstance(m, dict)]
            note = "\n".join(_content_text(m.get("content")) for m in msgs if m.get("role") in ("system", "developer"))
            turns = [{"role": m.get("role"), "text": _content_text(m.get("content"))[:MAX_MESSAGE]}
                     for m in msgs if m.get("role") in ("user", "assistant")]
            if not turns or turns[-1]["role"] != "user" or not turns[-1]["text"].strip():
                raise ApiError(400, "最後のメッセージは user の発言にしてください", "missing_user_message")
            text = " ".join(turns[-1]["text"].split())
            if main:
                events = api.stream_main(text)
            else:
                lang = body.get("language") if body.get("language") in LANGUAGES else "auto"
                system = api.character_system(str(body.get("user") or ""), lang, note)
                events = api.stream_character(api.to_claude(turns[:-1], text), system)
            api.navi.journal.record("api_chat", key=key["name"], session="openai:" + model, chars=len(text))
            cid = "chatcmpl-" + uuid.uuid4().hex[:24]
            created = int(time.time())

            def chunk(delta: Dict[str, Any], finish: Optional[str] = None) -> str:
                return _sse({"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

            if not body.get("stream"):
                def run() -> Dict[str, Any]:
                    reply = ""
                    for ev in events:
                        if ev["type"] == "error":
                            raise ApiError(ev.get("status", 502), ev["message"], ev.get("code", "llm_error"),
                                           "server_error")
                        if ev["type"] == "done":
                            reply = ev["text"]
                    return {"id": cid, "object": "chat.completion", "created": created, "model": model,
                            "choices": [{"index": 0, "message": {"role": "assistant", "content": reply},
                                         "finish_reason": "stop"}],
                            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                            "navi": {"mood": api.mood(), "session": "main" if main else None}}
                import asyncio
                return await asyncio.to_thread(run)

            def gen() -> Iterator[str]:
                yield chunk({"role": "assistant", "content": ""})
                for ev in events:
                    if ev["type"] == "delta":
                        yield chunk({"content": ev["text"]})
                    elif ev["type"] == "error":
                        yield _sse({"error": {"message": ev["message"], "type": "server_error", "code": "llm_error"}})
                        break
                    elif ev["type"] == "done":
                        yield chunk({}, "stop")
                yield _sse("[DONE]")

            return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
