"""PC 上の Whisper で声を書き起こす(faster-whisper, CPU)。

会話画面は Chrome の音声認識で「話し終えた」を判断しつつ、同じ声を録音してここへ送る。
Whisper のほうが聞き取りが正確で(tools/asr_eval の評価で誤り率 8.5% → 3.2%)、
あなたの名前や聞き取りの辞書の言葉を initial_prompt で先に教えられるため、固有名詞に強い。

書き起こしの流れ(HearOptions で 1 つずつ切り替えられる。評価は tools/asr_eval/bench.py):

  1. 音を読む(WAV はそのまま、webm/ogg などは PyAV で)→ 16kHz モノラル
  2. 音を調べる: 長さ・大きさ・音割れ・雑音との差(画面に「声が小さい」などを出すのに使う)
  3. 前処理: 低い雑音(80Hz 以下のうなり)を除き、声の大きさをそろえる
  4. prompt: あなたの名前・ナビの名前・辞書の言葉と、直前のナビの発言(何に答えているか)を先に教える
  5. Whisper で書き起こす(話していない部分は VAD で飛ばす)
  6. 後処理: 雑音から生まれた言葉(「Thank you for watching」など)・同じ言葉の繰り返し・
     prompt の写し・(music) のような注記を取り除く

  * モデルは起動時に裏で読み込み、短い音で一度動かしておく(最初の 1 回が遅くならないように)
  * 準備ができるまで・失敗したときは、会話画面が Chrome の聞き取り結果をそのまま使う
"""

from __future__ import annotations

import io
import os
import re
import threading
import time
import wave
from dataclasses import asdict, dataclass, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SR = 16000
MODELS = ("small.en", "base.en")          # 設定画面で選べるモデル(どちらも英語専用)
MAX_AUDIO_SEC = 90                        # これより長い録音は先頭だけ使う


@dataclass
class HearOptions:
    """書き起こしの設定。既定値は tools/asr_eval/bench.py の評価で決めた(docs/asr_eval.md)。"""
    # 候補を 5 つ並べて選ぶ。評価で、静かな声 10.8% → 9.6%・小さい声 16.3% → 10.0%(周りの話し声は 24.7% → 27.1%)、
    # 時間は平均 0.1〜0.2 秒だけ延びた
    beam_size: int = 5
    prompt: str = "natural"         # natural: 自然な文で教える / legacy: 以前の形 / none: 教えない
    context: bool = True            # 直前のナビの発言を prompt に入れる
    hotwords: bool = False          # 名前・辞書の言葉を hotwords でも渡す
    vad: bool = True                # 話していない部分を飛ばす
    vad_threshold: float = 0.5
    vad_min_silence_ms: int = 2000
    vad_speech_pad_ms: int = 400
    highpass: bool = True           # 80Hz 以下を除く
    normalize: bool = True          # 声の大きさをそろえる
    target_dbfs: float = -23.0
    max_gain_db: float = 30.0
    filter: bool = True             # 雑音から生まれた言葉などを取り除く
    without_timestamps: bool = True  # 時刻を出さない(少し速い)
    min_audio_sec: float = 0.3      # これより短い録音は書き起こさない
    # 自信がないときに温度を上げてやり直す段階。やり直すほど時間がかかる(雑音や日本語で 20 秒近く)。
    # 評価で 2 段階にすると、誤り率はほぼ同じまま、時間の長い外れ値がなくなった(docs/asr_eval.md)
    temperatures: Tuple[float, ...] = (0.0, 0.4)
    # 書く言葉の上限(音声 1 秒あたりのトークン数)。同じ言葉を繰り返し続けるのを早めに止める。0 = 上限なし
    max_tokens_per_sec: float = 0.0


# 以前(2026-11-30 の評価時点)の書き起こし方。比較用
LEGACY = HearOptions(beam_size=1, prompt="legacy", context=False, highpass=False, normalize=False, filter=False,
                     without_timestamps=False, temperatures=(0.0, 0.2, 0.4, 0.6, 0.8, 1.0))


# ---------------------------------------------------------------------------
# prompt(Whisper に「前に出てきた言葉」として先に教える文)
# ---------------------------------------------------------------------------
def make_prompt(hints: List[str]) -> Optional[str]:
    """以前の形: 1 番目の言葉を名前として扱う。"""
    hints = [h for h in hints if h][:40]
    if not hints:
        return None
    return f"My name is {hints[0]}. Words: {', '.join(hints)}."


def _join_and(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def about_sentence(words: Sequence[str]) -> str:
    return "We often talk about " + _join_and(list(words)) + "."


def build_prompt(user_name: str = "", navi_name: str = "", words: Iterable[str] = (),
                 context: str = "", style: str = "natural") -> Optional[str]:
    """名前・辞書の言葉・直前のナビの発言から prompt を作る。

    natural: 「Kyohei is talking with Navi. We often talk about Takumi and Hokkaido. <ナビの発言>」
    ナビの発言を最後に置くのは、あなたの発言がその直後に続く(答えている)ことを Whisper に伝えるため。
    """
    if style == "none":
        return None
    words = [w for w in words if w]
    if style == "legacy":
        hints = ([user_name] if user_name else []) + [w for w in words if w != user_name]
        return make_prompt(hints)
    names = {n.lower() for n in (user_name, navi_name) if n}
    rest: List[str] = []
    for w in words:
        if w.lower() not in names and w.lower() not in (x.lower() for x in rest):
            rest.append(w)
    parts = []
    if user_name and navi_name:
        parts.append(f"{user_name} is talking with {navi_name}.")
    elif user_name or navi_name:
        parts.append(f"A chat with {user_name or navi_name}.")
    if rest:
        parts.append(about_sentence(rest[:30]))
    ctx = " ".join(str(context or "").split())
    if ctx:
        parts.append(ctx[-400:])
    text = " ".join(parts).strip()
    return text[-800:] or None


# ---------------------------------------------------------------------------
# 音: 読む・調べる・整える(numpy は使うときに読み込む)
# ---------------------------------------------------------------------------
def decode(data: bytes):
    """録音のバイト列 → 16kHz モノラル float32。WAV は PyAV を通さずに読む。"""
    import numpy as np

    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(data), "rb") as w:
                ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
                raw = w.readframes(min(w.getnframes(), rate * MAX_AUDIO_SEC))
            if width == 2:
                x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if ch > 1:
                    x = x.reshape(-1, ch).mean(axis=1)
                if rate != SR:
                    n = int(len(x) * SR / rate)
                    x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
                return x
        except (wave.Error, EOFError, ValueError):
            pass                       # 変わった WAV は PyAV に任せる
    from faster_whisper import decode_audio

    x = decode_audio(io.BytesIO(data), sampling_rate=SR)
    return x[: SR * MAX_AUDIO_SEC]


def _frame_db(x, frame: int = 320):
    import numpy as np

    n = len(x) // frame * frame
    if n == 0:
        return np.array([-120.0])
    f = x[:n].reshape(-1, frame).astype(np.float64)
    return 20 * np.log10(np.sqrt(np.mean(f * f, axis=1)) + 1e-9)


def analyze(x) -> Dict[str, float]:
    """音の様子: 長さ・最大値・音割れの割合・声の大きさ・雑音の大きさ (dBFS)。"""
    import numpy as np

    if len(x) == 0:
        return {"dur": 0.0, "peak": 0.0, "clip": 0.0, "speech_db": -120.0, "floor_db": -120.0, "snr_db": 0.0}
    db = np.sort(_frame_db(x))
    floor = float(np.mean(db[: max(1, int(len(db) * 0.2))]))
    # 声の大きさ = 雑音より 15dB 以上大きい 20ms の区間の大きさの中央値。
    # 短い発話は録音の大部分が無音なので、全体の平均や上位 n% だと小さく出てしまう
    active = db[db > max(floor + 15.0, -70.0)]
    speech = float(np.median(active)) if len(active) else float(db[-1])
    peak = float(np.max(np.abs(x)))
    return {"dur": round(len(x) / SR, 2), "peak": round(peak, 3),
            "clip": round(float(np.mean(np.abs(x) > 0.985)), 4),
            "speech_db": round(speech, 1), "floor_db": round(floor, 1),
            "snr_db": round(speech - floor, 1)}


def highpass(x, cutoff: float = 80.0):
    """低い雑音(机の振動・エアコンのうなり・直流分)を除く。端は滑らかに落とす。"""
    import numpy as np

    if len(x) < 64:
        return x
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    gain = np.clip((freqs - cutoff * 0.5) / (cutoff * 0.5), 0.0, 1.0)
    return np.fft.irfft(spec * gain, n=len(x)).astype(np.float32)


def normalize(x, stats: Dict[str, float], target_dbfs: float = -23.0, max_gain_db: float = 30.0):
    """声の部分の大きさを target_dbfs にそろえる(上げすぎず、割れないように)。"""
    import numpy as np

    if stats["peak"] <= 1e-5:
        return x
    gain_db = min(max_gain_db, max(-20.0, target_dbfs - stats["speech_db"]))
    peak_after = stats["peak"] * 10 ** (gain_db / 20)
    if peak_after > 0.95:                      # 割れないところまでに抑える
        gain_db -= 20 * np.log10(peak_after / 0.95)
    return (x * 10 ** (gain_db / 20)).astype(np.float32)


# ---------------------------------------------------------------------------
# 後処理: 雑音から生まれた言葉・繰り返し・prompt の写しを取り除く
# ---------------------------------------------------------------------------
# 話していない音から Whisper がよく作る文(字幕のデータで学んだ癖)
HALLUCINATIONS = {
    "thank you", "thank you very much", "thanks", "thanks for watching", "thank you for watching",
    "thank you so much for watching", "thanks for listening", "please subscribe", "subscribe",
    "like and subscribe", "bye", "bye bye", "goodbye", "you", "i'm sorry", "oh", "okay", "so",
    "subtitles by the amara org community", "transcription by castingwords", "the end",
    "see you next time", "see you in the next video", "i'll see you next time",
}
_TAG = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫♬]+")


def _words(s: str) -> List[str]:
    return re.sub(r"[^a-z0-9' ]+", " ", s.lower().replace("’", "'")).split()


def collapse_repeats(text: str, min_times: int = 3) -> str:
    """同じ言葉・語句が 3 回以上続いたら 1 回にする(Whisper が止まらなくなったとき)。"""
    words = text.split()
    for n in range(1, 9):
        i, out = 0, []
        while i < len(words):
            chunk = [w.lower().strip(".,!?") for w in words[i:i + n]]
            j = i + n
            times = 1
            while j + n <= len(words) and [w.lower().strip(".,!?") for w in words[j:j + n]] == chunk:
                times += 1
                j += n
            if len(chunk) == n and times >= min_times:
                out.extend(words[i:i + n])
                i = j
            else:
                out.append(words[i])
                i += 1
        words = out
    return " ".join(words)


def prompt_coverage(words: List[str], prompt_words: List[str], n_min: int = 3) -> float:
    """words のうち、prompt に 3 語以上続けて出てくる部分の割合(prompt を切り貼りした文ほど 1 に近い)。"""
    if not words or not prompt_words:
        return 0.0
    hay = " " + " ".join(prompt_words) + " "
    covered = [False] * len(words)
    i = 0
    while i < len(words):
        for n in range(len(words) - i, n_min - 1, -1):
            if " " + " ".join(words[i:i + n]) + " " in hay:
                for k in range(i, i + n):
                    covered[k] = True
                break
        i += 1
    return sum(covered) / len(words)


def heard_by_chrome(words: List[str], chrome: str) -> bool:
    """Chrome の聞き取りにも、その言葉の 6 割以上が出てくるか(本当に言った証拠)。"""
    cw = set(_words(chrome or ""))
    return bool(words) and bool(cw) and sum(w in cw for w in words) / len(words) >= 0.6


def clean_segments(segments: List[Dict[str, Any]], prompt: Optional[str], stats: Dict[str, float],
                   context: str = "", chrome: str = "") -> Tuple[str, List[Dict[str, str]]]:
    """区間ごとに、雑音から生まれた文・注記・prompt の写しを除いてつなぐ。(文, 取り除いたもの)

    prompt の写し: prompt の文(名前・辞書の文、直前のナビの発言の文)をそのまま書いたもの、または
    prompt の語句を切り貼りした文(8 割以上が prompt の 3 語以上の並び)で、自信がないもの。
    評価では、はっきりしない声のとき直前のナビの質問をそのまま書くことがあった。
    ただし、同じ声を聞いた Chrome も同じ言葉を書いていれば、本当に言ったものとして残す
    (「Thank you.」と本当に言ったのに捨ててしまうことが評価で 3 本あった)。"""
    kept: List[str] = []
    dropped: List[Dict[str, str]] = []
    prompt_sents = {" ".join(_words(s)) for s in re.split(r"(?<=[.!?])\s+", prompt or "") if len(_words(s)) >= 3}
    prompt_words = _words(prompt or "")
    weak_audio = stats.get("snr_db", 99) < 6 or stats.get("speech_db", 0) < -55
    for seg in segments:
        raw = seg["text"].strip()
        text = " ".join(_TAG.sub(" ", raw).split())
        if not text or not re.search(r"[A-Za-z0-9]", text):
            if raw:
                dropped.append({"text": raw, "why": "tag"})
            continue
        words = _words(text)
        key = " ".join(words)
        nsp, lp = seg.get("no_speech_prob", 0.0), seg.get("avg_logprob", 0.0)
        if heard_by_chrome(words, chrome):
            kept.append(collapse_repeats(text))
            continue
        if nsp > 0.6 and lp < -1.0:
            dropped.append({"text": text, "why": "no_speech"})
            continue
        if key in HALLUCINATIONS and (nsp > 0.3 or lp < -0.7 or weak_audio):
            dropped.append({"text": text, "why": "hallucination"})
            continue
        if key in prompt_sents or (len(words) >= 4 and lp < -0.3
                                   and prompt_coverage(words, prompt_words) >= 0.8):
            dropped.append({"text": text, "why": "prompt"})
            continue
        kept.append(collapse_repeats(text))
    return " ".join(kept).strip(), dropped


# ---------------------------------------------------------------------------
class WhisperSTT:
    engine = "whisper"

    def __init__(self, model: str = "small.en", threads: int = 0,
                 options: Optional[HearOptions] = None) -> None:
        self.model_name = model
        self.threads = threads or os.cpu_count() or 4
        self.options = options or HearOptions()
        self._model: Any = None
        self._lock = threading.Lock()
        self.loading = False
        self.loading_model = ""
        self.error = ""
        self.switch_error = ""          # モデルの切り替えに失敗した(今のモデルは使える)
        self.warmup_sec: Optional[float] = None
        self.stats = {"count": 0, "sec": 0.0, "empty": 0, "dropped": 0}

    @property
    def ready(self) -> bool:
        return self._model is not None

    def status(self) -> Dict[str, Any]:
        n = self.stats["count"]
        return {"engine": self.engine, "model": self.model_name, "ready": self.ready,
                "loading": self.loading, "loading_model": self.loading_model, "error": self.error,
                "switch_error": self.switch_error, "models": list(MODELS),
                "count": n, "avg_sec": round(self.stats["sec"] / n, 2) if n else None,
                "empty": self.stats["empty"], "dropped": self.stats["dropped"],
                "warmup_sec": self.warmup_sec}

    def start_loading(self, log=print, model: Optional[str] = None) -> None:
        """裏で読み込む(初回はダウンロードに数分かかる)。model を渡すと、そのモデルに切り替える。
        切り替えの間は、今のモデルで書き起こし続ける。"""
        name = model or self.model_name
        self.loading = True               # 呼んだ直後の状態にも「準備中」と出す
        self.loading_model = name

        def run() -> None:
            t = time.time()
            try:
                from faster_whisper import WhisperModel

                m = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=self.threads)
                self.warmup_sec = self._warmup(m)
                with self._lock:
                    self._model = m
                    self.model_name = name
                self.error = self.switch_error = ""
                log(f"[System] Whisper ({name}) の準備ができました({time.time() - t:.0f} 秒)")
            except Exception as exc:     # 未インストール・ダウンロード失敗など
                msg = f"{type(exc).__name__}: {exc}"[:300]
                if self._model is not None:      # 切り替えに失敗しても、今のモデルで続ける
                    self.switch_error = msg
                    log(f"[System] Whisper ({name}) に切り替えられませんでした。{self.model_name} を使い続けます: {msg}")
                else:
                    self.error = msg
                    log(f"[System] Whisper を使えません。Chrome の聞き取りを使います: {msg}")
            finally:
                self.loading = False
                self.loading_model = ""

        threading.Thread(target=run, name="whisper-load", daemon=True).start()

    @staticmethod
    def _warmup(model: Any) -> float:
        """読み込み直後に短い音で一度動かす(最初の書き起こしだけ遅くなるのを防ぐ)。"""
        import numpy as np

        t = time.time()
        noise = (np.random.default_rng(0).standard_normal(SR) * 0.003).astype(np.float32)
        segs, _ = model.transcribe(noise, language="en", beam_size=1, vad_filter=False,
                                   without_timestamps=True, condition_on_previous_text=False)
        list(segs)
        return round(time.time() - t, 2)

    def transcribe(self, data: bytes, hints: Optional[List[str]] = None, *, user_name: str = "",
                   navi_name: str = "", words: Optional[List[str]] = None, context: str = "",
                   options: Optional[HearOptions] = None, chrome: str = "") -> Dict[str, Any]:
        """録音 (wav / webm / ogg など) を書き起こす。hints は以前の呼び方(1 番目 = 名前)。
        chrome = 同じ声の Chrome の聞き取り(後処理で「本当に言った」証拠に使う)。"""
        t = time.time()
        audio = decode(data)
        res = self.transcribe_array(audio, hints, user_name=user_name, navi_name=navi_name,
                                    words=words, context=context, options=options, chrome=chrome)
        res["sec"] = round(time.time() - t, 2)
        return res

    def transcribe_array(self, audio, hints: Optional[List[str]] = None, *, user_name: str = "",
                         navi_name: str = "", words: Optional[List[str]] = None, context: str = "",
                         options: Optional[HearOptions] = None, chrome: str = "") -> Dict[str, Any]:
        o = options or self.options
        t = time.time()
        if hints and not (user_name or words):        # 以前の呼び方
            user_name, words = hints[0], list(hints[1:])
        stats = analyze(audio)
        out: Dict[str, Any] = {"text": "", "dur": stats["dur"], "audio": stats, "dropped": [],
                               "model": self.model_name}
        if stats["dur"] < o.min_audio_sec or stats["peak"] < 1e-4:
            out["skipped"] = "silent" if stats["peak"] < 1e-4 else "short"
            out["sec"] = round(time.time() - t, 2)
            self._count(out)
            return out
        x = audio
        if o.highpass:
            x = highpass(x)
        if o.normalize:
            x = normalize(x, analyze(x), o.target_dbfs, o.max_gain_db)
        prompt = build_prompt(user_name, navi_name, words or [], context if o.context else "", o.prompt)
        kw: Dict[str, Any] = dict(language="en", beam_size=o.beam_size, initial_prompt=prompt,
                                  condition_on_previous_text=False, vad_filter=o.vad,
                                  without_timestamps=o.without_timestamps,
                                  temperature=list(o.temperatures))
        if o.max_tokens_per_sec > 0:
            kw["max_new_tokens"] = int(min(30.0, stats["dur"]) * o.max_tokens_per_sec) + 16
        if o.vad:
            kw["vad_parameters"] = {"threshold": o.vad_threshold,
                                    "min_silence_duration_ms": o.vad_min_silence_ms,
                                    "speech_pad_ms": o.vad_speech_pad_ms}
        hot = [w for w in [user_name, navi_name] + list(words or []) if w]
        if o.hotwords and hot:
            kw["hotwords"] = " ".join(hot[:20])
        with self._lock:                 # CPU を取り合わないよう 1 本ずつ
            model = self._model
            segs, info = model.transcribe(x, **kw)
            segments = [{"text": s.text, "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob,
                         "compression_ratio": s.compression_ratio} for s in segs]
        if o.filter:
            text, dropped = clean_segments(segments, prompt, stats, context if o.context else "", chrome)
        else:
            text, dropped = " ".join(s["text"].strip() for s in segments).strip(), []
        out.update({
            "text": text, "dropped": dropped, "prompt": prompt, "segments": segments,
            "speech_sec": round(getattr(info, "duration_after_vad", stats["dur"]) or 0.0, 2),
            "avg_logprob": round(min((s["avg_logprob"] for s in segments), default=0.0), 3),
            "no_speech_prob": round(max((s["no_speech_prob"] for s in segments), default=0.0), 3),
            "sec": round(time.time() - t, 2),
        })
        self._count(out)
        return out

    def _count(self, out: Dict[str, Any]) -> None:
        self.stats["count"] += 1
        self.stats["sec"] += out.get("sec", 0.0)
        self.stats["empty"] += 0 if out["text"] else 1
        self.stats["dropped"] += len(out.get("dropped", []))


class FakeSTT:
    """自己診断用(Whisper を読み込まない)。"""
    engine = "whisper"

    def __init__(self, ready: bool = True, text: str = "Hi, my name is Kyohei.",
                 audio: Optional[Dict[str, float]] = None) -> None:
        self._ready = ready
        self.text = text
        self.audio = audio or {"dur": 1.0, "peak": 0.5, "clip": 0.0, "speech_db": -20.0, "floor_db": -60.0,
                               "snr_db": 40.0}
        self.model_name = "fake"
        self.calls: List[Dict[str, Any]] = []
        self.options = HearOptions()

    @property
    def ready(self) -> bool:
        return self._ready

    def status(self) -> Dict[str, Any]:
        return {"engine": self.engine, "model": self.model_name, "ready": self._ready, "loading": False,
                "error": "", "models": list(MODELS), "count": len(self.calls), "avg_sec": 0.01,
                "empty": 0, "dropped": 0, "warmup_sec": 0.0}

    def start_loading(self, log=print, model: Optional[str] = None) -> None:
        self._ready = True
        if model:
            self.model_name = model

    def transcribe(self, data: bytes, hints: Optional[List[str]] = None, *, user_name: str = "",
                   navi_name: str = "", words: Optional[List[str]] = None, context: str = "",
                   options: Optional[HearOptions] = None, chrome: str = "") -> Dict[str, Any]:
        if hints and not (user_name or words):
            user_name, words = hints[0], list(hints[1:])
        hints_all = ([user_name] if user_name else []) + ([navi_name] if navi_name else []) + list(words or [])
        prompt = build_prompt(user_name, navi_name, words or [], context)
        self.calls.append({"bytes": len(data), "hints": hints_all, "prompt": prompt, "context": context,
                           "chrome": chrome})
        return {"text": self.text, "sec": 0.01, "dur": 1.0, "prompt": prompt, "dropped": [],
                "audio": dict(self.audio), "model": self.model_name, "avg_logprob": -0.2}


def options_dict(o: HearOptions) -> Dict[str, Any]:
    return asdict(o)


def with_changes(o: HearOptions, **kw: Any) -> HearOptions:
    return replace(o, **kw)
