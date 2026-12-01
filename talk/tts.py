"""ナビの声を PC で作る(Kokoro / Piper)。会話画面とスマホは、できた WAV を鳴らすだけ。

  studio = VoiceStudio()
  fut = studio.submit("Hello there!", settings, rate=1.0, owner="pc-1a2b", gen=3)
  wav = fut.result()            # bytes (audio/wav, 16 bit, モノラル)

- 声を作る処理は 1 本のスレッドで、届いた順に行う(会話画面は文ができるたびに頼むので、
  1 文目を鳴らしている間に 2 文目を作れる)。ONNX のスレッドは、待ち時間に CPU を回し続けない
  設定にする(Whisper と CPU を取り合わないように)。
- 会話画面が読み上げを止めたら cancel(owner, gen) で、まだ作っていない文を捨てる。
- 同じ文・同じ設定はキャッシュから返す(「もう一度聞く」・声の試聴)。
- モデルは download(pack) で Hugging Face から落とす(どの版かは voice_catalog で固定)。

文字 → 発音記号は espeak-ng (piper-tts に入っているもの)。Kokoro は、作者の G2P (misaki) が
espeak の記号を Kokoro の記号に直すときと同じ置き換え (misaki/espeak.py の E2M) をしてから渡す。
声の高さは「ゆっくり作ってから詰める」(速さを 1/p で作り、長さを 1/p に縮める)ので、
長さ(話す速さ)は変わらない。明るさは高い音の強さを変える。最後に音の大きさをそろえる。
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import importlib.util
import io
import json
import os
import queue
import re
import threading
import time
import unicodedata
import wave
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from . import voice_catalog as vc
from .voice_catalog import PACKS, Pack, VoiceSettings

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

MAX_CHARS = 600              # 1 回で作る文字数の上限(会話画面は 1〜2 文ずつ頼む)
CACHE_ITEMS = 64
KOKORO_MAX_TOKENS = 480      # Kokoro は 1 回 510 記号まで。余裕をみて区切る


class Cancelled(Exception):
    """読み上げが止められたので作らなかった。"""


class NotDownloaded(Exception):
    def __init__(self, pack: str):
        super().__init__(pack)
        self.pack = pack


class Unavailable(Exception):
    """声を作るためのライブラリがない。"""


# ---------------------------------------------------------------------------
# 文字の下ごしらえ(Kokoro・Piper 共通)
# ---------------------------------------------------------------------------
def _chars(*spans: Tuple[int, int]) -> str:
    """正規表現の [] の中身(文字コードの範囲)。"""
    return "".join(f"{chr(a)}-{chr(b)}" for a, b in spans)


_KANA_KANJI = _chars((0x3040, 0x30FF), (0x3400, 0x9FFF))            # ひらがな・カタカナ・漢字
_PAREN_JA = re.compile(r"\s*[（(][^()（）]*[" + _KANA_KANJI + r"][^()（）]*[)）]")   # 「(たぶん)」などの日本語の注
_CJK = re.compile("[" + _chars((0x3000, 0x303F), (0x3040, 0x30FF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
                               (0xFF00, 0xFFEF)) + "]+")
_EMOJI = re.compile("[" + _chars((0x1F000, 0x1FAFF), (0x2600, 0x27BF)) + chr(0xFE0F) + chr(0x200D)
                    + chr(0x20E3) + "]")
_MONEY = re.compile(r"([$£€¥])\s?(\d[\d,]*(?:\.\d+)?)")
_YEN = re.compile(r"(\d[\d,]*)\s?円")
_YEAR = re.compile(r"(?<![\d,.:$£€¥])\b(1[1-9]|20)(\d\d)(s?)\b(?![,.:]\d)")
_ABBR = [(re.compile(r"\bMr\.(?=\s)"), "Mister"), (re.compile(r"\bMrs\.(?=\s)"), "Missus"),
         (re.compile(r"\bMs\.(?=\s)"), "Miz"), (re.compile(r"\bDr\.(?=\s+[A-Z])"), "Doctor"),
         (re.compile(r"\be\.g\.", re.I), "for example"), (re.compile(r"\bi\.e\.", re.I), "that is"),
         (re.compile(r"\betc\.", re.I), "et cetera"), (re.compile(r"\bvs\.?(?=\s)", re.I), "versus")]
_UNITS = {"$": ("dollar", "dollars"), "£": ("pound", "pounds"), "€": ("euro", "euros"), "¥": ("yen", "yen")}


def _money(m: "re.Match[str]") -> str:
    one, many = _UNITS[m.group(1)]
    whole, _, cents = m.group(2).replace(",", "").partition(".")
    w = int(whole or 0)
    out = f"{w} {one if w == 1 else many}"
    if cents and m.group(1) != "¥":
        c = int((cents + "0")[:2])
        if c:
            out += f" {c}"
    return out


def _year(m: "re.Match[str]") -> str:
    a, b, s = m.group(1), m.group(2), m.group(3)
    if b == "00" or (a == "20" and b < "10"):
        return m.group(0)                      # 1900, 2000, 2005 は espeak の読み方でよい
    if b.startswith("0"):
        return f"{a} oh {int(b)}{s}"           # 1905 → nineteen oh five
    return f"{a} {b}{s}"                       # 1992 → nineteen ninety-two


def normalize_text(text: str) -> str:
    """読み上げる英文に整える: 日本語の注・絵文字・記号を除き、お金・年・略語を読みやすくする。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = _YEN.sub(r"\1 yen", t)
    t = _PAREN_JA.sub("", t)
    t = _CJK.sub(" ", t)
    t = _EMOJI.sub("", t)
    t = _MONEY.sub(_money, t)
    t = _YEAR.sub(_year, t)
    for pat, rep in _ABBR:
        t = pat.sub(rep, t)
    t = t.replace("&", " and ").replace("%", " percent")
    t = re.sub(r"[*_#`~<>|\\^]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not re.search(r"[A-Za-z0-9]", t):
        return ""
    if len(t) > MAX_CHARS:
        cut = t.rfind(" ", 0, MAX_CHARS)
        t = t[: cut if cut > 0 else MAX_CHARS]
    return t


# ---------------------------------------------------------------------------
# 発音記号 (espeak-ng)
# ---------------------------------------------------------------------------
_espeak_ready = False
_espeak_lock = threading.Lock()


def espeak_clauses(text: str, voice: str) -> List[Tuple[str, str, bool]]:
    """[(発音記号, 区切りの記号, 文の終わりか)]。"""
    global _espeak_ready
    from piper import espeakbridge                 # piper-tts に入っている espeak-ng
    with _espeak_lock:
        if not _espeak_ready:
            from piper.phonemize_espeak import ESPEAK_DATA_DIR
            espeakbridge.initialize(str(ESPEAK_DATA_DIR))
            _espeak_ready = True
        espeakbridge.set_voice(voice)
        return list(espeakbridge.get_phonemes(text))


# misaki/espeak.py (Apache-2.0) の EspeakFallback と同じ置き換え。espeak の出力には「つなぎ」の印が
# ないので、二重母音・破擦音は文字の並びで見つける(英語の espeak の記号では曖昧にならない)。
SYLLABIC = chr(0x0329)      # 音節になる子音の印(n の下の縦線)
NASAL = chr(0x0303)         # 鼻音の印(上の波線)
_K_COMMON = [("ʔˌn" + SYLLABIC, "ʔn"), ("ʔn" + SYLLABIC, "ʔn"), ("aɪ", "I"), ("aʊ", "W"), ("eɪ", "A"),
             ("ɔɪ", "Y"), ("dʒ", "ʤ"), ("tʃ", "ʧ"), ("ʲo", "jo"), ("ʲə", "jə"), ("ʲ", ""),
             ("ɚ", "əɹ"), ("r", "ɹ"), ("x", "k"), ("ç", "k"), ("ɐ", "ə"), ("ɬ", "l"), (NASAL, "")]
_K_US = [("oʊ", "O"), ("ɜːɹ", "ɜɹ"), ("ɜː", "ɜɹ"), ("ɪə", "iə"), ("ː", "")]
_K_GB = [("əʊ", "Q"), ("eə", "ɛː"), ("iə", "ɪə")]


def kokoro_phonemes(clauses: List[Tuple[str, str, bool]], british: bool) -> List[str]:
    """espeak の句ごとの記号 → Kokoro の記号(句ごと。区切りの記号つき)。"""
    out = []
    n = len(clauses)
    for i, (ph, term, _eos) in enumerate(clauses):
        s = unicodedata.normalize("NFC", re.sub(r"\([^)]*\)", "", ph))
        for a, b in (_K_GB if british else []):
            s = s.replace(a, b)
        for a, b in _K_COMMON:
            s = s.replace(a, b)
        s = re.sub(r"(\S)" + SYLLABIC, r"ᵊ\1", s).replace(SYLLABIC, "")
        for a, b in ([] if british else _K_US):
            s = s.replace(a, b)
        s = s.replace("o", "ɔ").replace("e", "A").replace("ɾ", "T").replace("ʔ", "t")
        s = re.sub(r"ɹ{2,}", "ɹ", s).strip()
        if not s:
            continue
        if not term and i < n - 1:
            term = "…"            # 「Wow...」のように、記号のない区切り
        out.append(s + term)
    return out


# ---------------------------------------------------------------------------
# 音の仕上げ
# ---------------------------------------------------------------------------
def _frames_rms(x: np.ndarray, frame: int) -> np.ndarray:
    n = len(x) // frame
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    return np.sqrt(np.mean(np.square(x[: n * frame].reshape(n, frame)), axis=1) + 1e-12)


def trim(x: np.ndarray, sr: int, lead: float = 0.05, tail: float = 0.25) -> np.ndarray:
    """前後の無音を詰める(文と文の間が空きすぎないように)。

    文の終わりは声が小さくなる(問いかけの語尾・息の音)ので、いちばん大きな所より 50 dB 小さい音までは
    声として残す。34 dB にしていたときは「...to your office?」の語尾を切っていた(Whisper で確かめた)。
    """
    frame = max(1, sr // 100)
    rms = _frames_rms(x, frame)
    if not len(rms):
        return x
    thr = max(10 ** (-70 / 20), float(rms.max()) * 10 ** (-50 / 20))
    idx = np.nonzero(rms > thr)[0]
    if not len(idx):
        return x[:0]
    a = max(0, idx[0] * frame - int(lead * sr))
    b = min(len(x), (idx[-1] + 1) * frame + int(tail * sr))
    return x[a:b]


def shape(x: np.ndarray, sr: int, pitch_ratio: float = 1.0, bright: float = 0.0) -> np.ndarray:
    """声の高さ(長さを 1/p に縮める = 周波数が p 倍)と明るさ(1 kHz を中心に高い音を ±6 dB)。"""
    if len(x) == 0 or (abs(pitch_ratio - 1.0) < 1e-4 and abs(bright) < 1e-4):
        return x
    pad = 512
    y = np.concatenate([np.zeros(pad, np.float32), x.astype(np.float32), np.zeros(pad, np.float32)])
    n = len(y)
    spec = np.fft.rfft(y)
    if abs(bright) >= 1e-4:
        f_out = np.fft.rfftfreq(n, 1.0 / sr) * pitch_ratio
        octaves = np.log2(np.maximum(f_out, 1.0) / 1000.0)
        gain_db = bright * 6.0 * np.clip(octaves / 3.0, -0.5, 1.0)
        spec = spec * (10.0 ** (gain_db / 20.0))
    n_out = max(1, int(round(n / pitch_ratio)))
    m = n_out // 2 + 1
    spec = spec[:m] if m <= len(spec) else np.concatenate([spec, np.zeros(m - len(spec), spec.dtype)])
    out = np.fft.irfft(spec, n_out) * (n_out / n)
    cut = int(round(pad / pitch_ratio))
    return out[cut: len(out) - cut].astype(np.float32)


def loudness(x: np.ndarray, sr: int, target_db: float = -20.0) -> np.ndarray:
    """声の部分の平均の大きさを target_db にそろえ、割れないように頭を抑える。"""
    if len(x) == 0:
        return x
    rms = _frames_rms(x, max(1, sr // 50))
    active = rms[rms > 10 ** (-45 / 20)]
    level = float(np.sqrt(np.mean(np.square(active)))) if len(active) else float(rms.max(initial=0.0))
    if level <= 1e-6:
        return x
    gain = min(10 ** (18 / 20), max(10 ** (-12 / 20), 10 ** (target_db / 20) / level))
    y = x * gain
    peak = float(np.max(np.abs(y)))
    if peak > 0.97:
        y = y * (0.97 / peak)
    return y.astype(np.float32)


def to_wav(x: np.ndarray, sr: int) -> bytes:
    pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def mood_shift(energy: float, valence: float) -> Tuple[float, float]:
    """ナビの気持ち → (速さの倍率, 高さ(半音))。元気・ご機嫌なら少し速く高く、沈んでいれば少し遅く低く。"""
    e = max(-1.0, min(1.0, (energy - 0.55) / 0.35))
    v = max(-1.0, min(1.0, valence))
    return round(1.0 + 0.06 * e + 0.02 * v, 3), round(0.5 * e + 0.5 * v, 2)


def _session_options(threads: int):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = max(1, threads)
    so.inter_op_num_threads = 1
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    so.log_severity_level = 3
    return so


# ---------------------------------------------------------------------------
# 声を作る係
# ---------------------------------------------------------------------------
class _Job:
    __slots__ = ("text", "settings", "rate", "mood", "owner", "gen", "key", "future", "t0")

    def __init__(self, text: str, settings: VoiceSettings, rate: float, mood: Tuple[float, float],
                 owner: str, gen: int, key: str):
        self.text, self.settings, self.rate, self.mood = text, settings, rate, mood
        self.owner, self.gen, self.key = owner, gen, key
        self.future: "concurrent.futures.Future[bytes]" = concurrent.futures.Future()
        self.t0 = time.time()


class VoiceStudio:
    """Kokoro と Piper の声を作る。モデルは最初に使うときに読み込む。"""

    def __init__(self, threads: int = 0, on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
                 cache_dir: Optional[str] = None) -> None:
        self.threads = threads or max(1, os.cpu_count() or 4)
        self.on_event = on_event or (lambda ev: None)
        self.cache_dir = cache_dir                 # None = Hugging Face の既定の場所
        self._q: "queue.Queue[Optional[_Job]]" = queue.Queue()
        self._cut: Dict[str, int] = {}
        self._cache: "OrderedDict[str, bytes]" = OrderedDict()
        self._lock = threading.Lock()
        self._kokoro: Optional[Tuple[Any, Dict[str, int]]] = None
        self._styles: Dict[str, np.ndarray] = {}
        self._piper: "OrderedDict[str, Any]" = OrderedDict()
        self._downloads: Dict[str, Dict[str, Any]] = {}
        self._dl_lock = threading.Lock()           # ダウンロードは 1 つずつ(進み具合を正しく出すため)
        self.loading = ""
        self.stats: Dict[str, Any] = {"count": 0, "sec": 0.0, "audio_sec": 0.0, "first_sec": None,
                                      "last_error": "", "cached": 0}
        self._worker = threading.Thread(target=self._run, name="navi-tts", daemon=True)
        self._worker.start()

    # ------------------------------------------------------------------
    # 使えるか・ダウンロード
    # ------------------------------------------------------------------
    @staticmethod
    def engine_ready() -> Tuple[bool, str]:
        if importlib.util.find_spec("onnxruntime") is None:
            return False, "onnxruntime が入っていません(pip install -r requirements.txt)"
        if importlib.util.find_spec("piper") is None:
            return False, "piper-tts が入っていません(pip install -r requirements.txt)"
        if importlib.util.find_spec("huggingface_hub") is None:
            return False, "huggingface_hub が入っていません(pip install -r requirements.txt)"
        return True, ""

    def _local(self, pack: Pack, path: str) -> Optional[str]:
        try:
            from huggingface_hub import try_to_load_from_cache
        except ImportError:
            return None
        p = try_to_load_from_cache(pack.repo, path, cache_dir=self.cache_dir, revision=pack.revision)
        return p if isinstance(p, str) and os.path.exists(p) else None

    def _path(self, pack: Pack, path: str) -> str:
        p = self._local(pack, path)
        if p is None:
            raise NotDownloaded(pack.id)
        return p

    def downloaded(self, pack_id: str) -> bool:
        pack = PACKS.get(pack_id)
        return pack is not None and all(self._local(pack, f) for f, _ in pack.files)

    def needs(self, s: VoiceSettings) -> List[str]:
        """この設定で声を作るのに、まだダウンロードしていないパック。"""
        packs = []
        for vid in (s.id, s.mix):
            v = vc.VOICES.get(vid)
            if v and v.pack not in packs:
                packs.append(v.pack)
        return [p for p in packs if not self.downloaded(p)]

    def download(self, pack_id: str) -> Dict[str, Any]:
        """パックを Hugging Face から落とし始める(裏で進む。進み具合は on_event と status で)。"""
        pack = PACKS.get(pack_id)
        if pack is None:
            raise KeyError(pack_id)
        ok, why = self.engine_ready()
        if not ok:
            raise Unavailable(why)
        with self._lock:
            st = self._downloads.get(pack_id)
            if st and st["state"] == "downloading":
                return dict(st)
            st = {"pack": pack_id, "state": "downloading", "done": 0, "total": pack.size, "error": ""}
            if self.downloaded(pack_id):
                st.update(state="done", done=pack.size)
                self._downloads[pack_id] = st
                return dict(st)
            self._downloads[pack_id] = st
        threading.Thread(target=self._download_run, args=(pack, st), name="navi-voice-dl", daemon=True).start()
        return dict(st)

    def _publish_download(self, st: Dict[str, Any]) -> None:
        self.on_event({"type": "voice_download", **st})

    def _download_run(self, pack: Pack, st: Dict[str, Any]) -> None:
        with self._dl_lock:
            self._download_files(pack, st)
        self._publish_download(st)

    def _download_files(self, pack: Pack, st: Dict[str, Any]) -> None:
        try:
            from huggingface_hub import hf_hub_download
            from huggingface_hub.utils import logging as hf_logging
            from tqdm.std import tqdm as std_tqdm
            hf_logging.set_verbosity_error()
            done = 0
            last = [0.0]
            studio = self

            class Progress(std_tqdm):         # Hugging Face の進み具合を受け取る(画面には出さない)
                def __init__(self, *a: Any, **kw: Any) -> None:
                    kw.pop("name", None)
                    kw["disable"] = False
                    kw["file"] = io.StringIO()
                    super().__init__(*a, **kw)

                def update(self, n: Any = 1) -> Any:
                    out = super().update(n)
                    st["done"] = min(pack.size, base + int(self.n))
                    if time.time() - last[0] > 0.5:
                        last[0] = time.time()
                        studio._publish_download(st)
                    return out

            for path, size in pack.files:
                if self._local(pack, path):
                    done += size
                    continue
                base = done
                hf_hub_download(pack.repo, path, revision=pack.revision, cache_dir=self.cache_dir,
                                tqdm_class=Progress)
                done += size
                st["done"] = done
                self._publish_download(st)
            st.update(state="done", done=pack.size)
        except Exception as exc:  # noqa: BLE001 - 画面に理由を出す
            st.update(state="error", error=f"{type(exc).__name__}: {exc}"[:300])

    # ------------------------------------------------------------------
    # 状態
    # ------------------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        ok, why = self.engine_ready()
        packs = {}
        for pid in PACKS:
            d = dict(self._downloads.get(pid, {}))
            d["downloaded"] = self.downloaded(pid) if ok else False
            packs[pid] = d
        s = self.stats
        n = max(1, s["count"])
        return {"available": ok, "reason": why, "packs": packs, "loading": self.loading,
                "loaded": (["kokoro"] if self._kokoro else []) + list(self._piper),
                "count": s["count"], "avg_sec": round(s["sec"] / n, 2) if s["count"] else None,
                "rtf": round(s["sec"] / s["audio_sec"], 2) if s["audio_sec"] else None,
                "first_sec": s["first_sec"], "last_error": s["last_error"], "queue": self._q.qsize()}

    # ------------------------------------------------------------------
    # 頼む・止める
    # ------------------------------------------------------------------
    def cancel(self, owner: str, gen: int) -> None:
        """owner が gen より前に頼んだ、まだ作っていない文を捨てる。"""
        if not owner:
            return
        with self._lock:
            if gen > self._cut.get(owner, -1):
                self._cut[owner] = gen
            if len(self._cut) > 200:
                for k in list(self._cut)[:100]:
                    self._cut.pop(k, None)

    @staticmethod
    def cache_key(text: str, s: VoiceSettings, rate: float, mood: Tuple[float, float]) -> str:
        d = s.to_dict()
        d.pop("mood", None)
        raw = json.dumps([text, d, round(rate, 3), mood], sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def submit(self, text: str, settings: VoiceSettings, rate: float = 1.0,
               mood: Tuple[float, float] = (1.0, 0.0), owner: str = "", gen: int = 0
               ) -> "concurrent.futures.Future[bytes]":
        if settings.engine not in ("kokoro", "piper"):
            raise ValueError("browser voice is played by the browser")
        ok, why = self.engine_ready()
        if not ok:
            raise Unavailable(why)
        missing = self.needs(settings)
        if missing:
            raise NotDownloaded(missing[0])
        text = normalize_text(text)
        rate = min(2.0, max(0.5, float(rate or 1.0)))
        key = self.cache_key(text, settings, rate, mood)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                self.stats["cached"] += 1
                f: "concurrent.futures.Future[bytes]" = concurrent.futures.Future()
                f.set_result(hit)
                return f
        job = _Job(text, settings, rate, mood, owner, gen, key)
        self._q.put(job)
        return job.future

    def preload(self, settings: VoiceSettings) -> None:
        """モデルを先に読み込み、短い文で一度動かしておく(最初の返事が遅れないように)。"""
        if settings.engine not in ("kokoro", "piper") or self.needs(settings) or not self.engine_ready()[0]:
            return
        self.submit("Okay.", settings, owner="_preload")

    def synth_now(self, text: str, settings: VoiceSettings, rate: float = 1.0,
                  mood: Tuple[float, float] = (1.0, 0.0)) -> Tuple[np.ndarray, int]:
        """(測定用)いまのスレッドで作って、仕上げた音と標本化周波数を返す。"""
        return self._render(normalize_text(text), settings, rate, mood)

    # ------------------------------------------------------------------
    # 作る
    # ------------------------------------------------------------------
    def _run(self) -> None:
        while True:
            job = self._q.get()
            if job is None:
                return
            if not job.future.set_running_or_notify_cancel():
                continue
            with self._lock:
                cut = self._cut.get(job.owner, -1) if job.owner else -1
            if job.gen < cut:
                job.future.set_exception(Cancelled())
                continue
            try:
                t = time.time()
                audio, sr = self._render(job.text, job.settings, job.rate, job.mood)
                wav = to_wav(audio, sr)
                dt = time.time() - t
                with self._lock:
                    self._cache[job.key] = wav
                    while len(self._cache) > CACHE_ITEMS:
                        self._cache.popitem(last=False)
                    if job.owner != "_preload":
                        s = self.stats
                        s["count"] += 1
                        s["sec"] += dt
                        s["audio_sec"] += len(audio) / sr
                        if s["first_sec"] is None:
                            s["first_sec"] = round(time.time() - job.t0, 2)
                job.future.set_result(wav)
            except Exception as exc:  # noqa: BLE001 - 呼んだ側に返す
                self.stats["last_error"] = f"{type(exc).__name__}: {exc}"[:300]
                job.future.set_exception(exc)

    def _render(self, text: str, s: VoiceSettings, rate: float, mood: Tuple[float, float]
                ) -> Tuple[np.ndarray, int]:
        info = s.info
        if info is None:
            raise ValueError(f"unknown voice: {s.id}")
        mood_speed, mood_pitch = mood if s.mood else (1.0, 0.0)
        ratio = 2.0 ** ((s.pitch + mood_pitch) / 12.0)
        speed = min(2.0, max(0.5, rate * mood_speed))
        if not text:
            sr = PACKS[info.pack].sample_rate
            return np.zeros(int(0.05 * sr), np.float32), sr
        if info.pack == "kokoro":
            audio, sr = self._kokoro_synth(text, s, speed / ratio), 24_000
        else:
            audio, sr = self._piper_synth(text, s, info, speed / ratio)
        audio = trim(audio, sr)
        audio = shape(audio, sr, ratio, s.bright)
        return loudness(audio, sr), sr

    # Kokoro ------------------------------------------------------------
    def _kokoro_model(self) -> Tuple[Any, Dict[str, int]]:
        if self._kokoro is None:
            import onnxruntime as ort
            pack = PACKS["kokoro"]
            self.loading = "kokoro"
            try:
                with open(self._path(pack, "tokenizer.json"), "r", encoding="utf-8") as f:
                    vocab = json.load(f)["model"]["vocab"]
                sess = ort.InferenceSession(self._path(pack, "onnx/model.onnx"), _session_options(self.threads),
                                            providers=["CPUExecutionProvider"])
            finally:
                self.loading = ""
            self._kokoro = (sess, vocab)
        return self._kokoro

    def _style(self, voice_id: str) -> np.ndarray:
        if voice_id not in self._styles:
            key = vc.VOICES[voice_id].key
            path = self._path(PACKS["kokoro"], f"voices/{key}.bin")
            self._styles[voice_id] = np.fromfile(path, dtype=np.float32).reshape(-1, 256)
        return self._styles[voice_id]

    def _kokoro_synth(self, text: str, s: VoiceSettings, speed: float) -> np.ndarray:
        sess, vocab = self._kokoro_model()
        british = vc.VOICES[s.id].accent == "gb"
        parts = kokoro_phonemes(espeak_clauses(text, "en" if british else "en-us"), british)
        style = self._style(s.id)
        if s.mix:
            style = (1.0 - s.mix_ratio) * style + s.mix_ratio * self._style(s.mix)
        # 句をつないで、記号が 480 を超えない固まりにする
        chunks: List[List[int]] = []
        cur: List[int] = []
        for p in parts:
            ids = [vocab[c] for c in p + " " if c in vocab]
            if cur and len(cur) + len(ids) > KOKORO_MAX_TOKENS:
                chunks.append(cur)
                cur = []
            cur.extend(ids[:KOKORO_MAX_TOKENS])
        if cur:
            chunks.append(cur)
        out = []
        for ids in chunks:
            while ids and ids[-1] == vocab.get(" "):
                ids = ids[:-1]
            ref = style[min(len(ids), len(style) - 1)][None, :]
            y = sess.run(None, {"input_ids": np.array([[0] + ids + [0]], dtype=np.int64),
                                "style": ref.astype(np.float32),
                                "speed": np.array([speed], dtype=np.float32)})[0]
            out.append(np.asarray(y, dtype=np.float32).reshape(-1))
            out.append(np.zeros(int(0.12 * 24_000), np.float32))
        return np.concatenate(out[:-1]) if out else np.zeros(0, np.float32)

    # Piper -------------------------------------------------------------
    def _piper_voice(self, pack: Pack) -> Any:
        if pack.id in self._piper:
            self._piper.move_to_end(pack.id)
            return self._piper[pack.id]
        import onnxruntime as ort
        from piper import PiperVoice
        from piper.config import PiperConfig
        self.loading = pack.id
        try:
            with open(self._path(pack, pack.files[1][0]), "r", encoding="utf-8") as f:
                cfg = PiperConfig.from_dict(json.load(f))
            sess = ort.InferenceSession(self._path(pack, pack.files[0][0]), _session_options(self.threads),
                                        providers=["CPUExecutionProvider"])
        finally:
            self.loading = ""
        voice = PiperVoice(session=sess, config=cfg)
        self._piper[pack.id] = voice
        while len(self._piper) > 2:
            self._piper.popitem(last=False)
        return voice

    def _piper_synth(self, text: str, s: VoiceSettings, info: vc.VoiceInfo, speed: float
                     ) -> Tuple[np.ndarray, int]:
        from piper.config import SynthesisConfig
        pack = PACKS[info.pack]
        voice = self._piper_voice(pack)
        cfg = voice.config
        sid = cfg.speaker_id_map.get(info.key) if info.key else None
        if info.key and sid is None:
            raise ValueError(f"speaker not found: {info.key}")
        syn = SynthesisConfig(speaker_id=sid, length_scale=cfg.length_scale / speed,
                              noise_scale=cfg.noise_scale * s.expr, noise_w_scale=cfg.noise_w_scale * s.expr,
                              normalize_audio=False)
        sr = cfg.sample_rate
        out = []
        for chunk in voice.synthesize(text, syn):
            out.append(np.asarray(chunk.audio_float_array, dtype=np.float32))
            out.append(np.zeros(int(0.15 * sr), np.float32))
        return (np.concatenate(out[:-1]) if out else np.zeros(0, np.float32)), sr


class FakeStudio:
    """テスト用: モデルなしで短い音を返す。"""

    def __init__(self, downloaded: Tuple[str, ...] = ("kokoro", "vctk")) -> None:
        self.have = set(downloaded)
        self.calls: List[Dict[str, Any]] = []
        self.cancels: List[Tuple[str, int]] = []
        self.started: List[str] = []

    @staticmethod
    def engine_ready() -> Tuple[bool, str]:
        return True, ""

    def downloaded(self, pack_id: str) -> bool:
        return pack_id in self.have

    def needs(self, s: VoiceSettings) -> List[str]:
        packs = [vc.VOICES[v].pack for v in (s.id, s.mix) if v in vc.VOICES]
        return [p for p in dict.fromkeys(packs) if p not in self.have]

    def download(self, pack_id: str) -> Dict[str, Any]:
        if pack_id not in PACKS:
            raise KeyError(pack_id)
        self.started.append(pack_id)
        self.have.add(pack_id)
        return {"pack": pack_id, "state": "done", "done": PACKS[pack_id].size, "total": PACKS[pack_id].size}

    def status(self) -> Dict[str, Any]:
        return {"available": True, "reason": "", "loading": "", "loaded": [], "count": len(self.calls),
                "packs": {p: {"downloaded": p in self.have} for p in PACKS}}

    def cancel(self, owner: str, gen: int) -> None:
        self.cancels.append((owner, gen))

    def preload(self, settings: VoiceSettings) -> None:
        pass

    def submit(self, text: str, settings: VoiceSettings, rate: float = 1.0,
               mood: Tuple[float, float] = (1.0, 0.0), owner: str = "", gen: int = 0
               ) -> "concurrent.futures.Future[bytes]":
        missing = self.needs(settings)
        if missing:
            raise NotDownloaded(missing[0])
        self.calls.append({"text": normalize_text(text), "id": settings.id, "rate": rate, "mood": mood,
                           "owner": owner, "gen": gen})
        sr = 24_000
        t = np.arange(int(0.2 * sr)) / sr
        f: "concurrent.futures.Future[bytes]" = concurrent.futures.Future()
        f.set_result(to_wav(0.2 * np.sin(2 * np.pi * 220 * t).astype(np.float32), sr))
        return f
