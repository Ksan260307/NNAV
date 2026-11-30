"""PC 上の Whisper で声を書き起こす(faster-whisper, CPU)。

会話画面は Chrome の音声認識で「話し終えた」を判断しつつ、同じ声を録音してここへ送る。
Whisper のほうが聞き取りが正確で(tools/asr_eval の評価で誤り率 8.5% → 3.2%)、
あなたの名前や聞き取りの辞書の言葉を initial_prompt で先に教えられるため、固有名詞に強い。

  * モデルは起動時に裏で読み込む(初回は Hugging Face から small.en 約 480MB をダウンロード)
  * 準備ができるまで・失敗したときは、会話画面が Chrome の聞き取り結果をそのまま使う
"""

from __future__ import annotations

import io
import os
import threading
import time
from typing import Any, Dict, List, Optional


def make_prompt(hints: List[str]) -> Optional[str]:
    """名前・辞書の言葉を、Whisper が「前に出てきた言葉」として受け取る形にする。"""
    hints = [h for h in hints if h][:40]
    if not hints:
        return None
    return f"My name is {hints[0]}. Words: {', '.join(hints)}."


class WhisperSTT:
    engine = "whisper"

    def __init__(self, model: str = "small.en", threads: int = 0) -> None:
        self.model_name = model
        self.threads = threads or os.cpu_count() or 4
        self._model: Any = None
        self._lock = threading.Lock()
        self.loading = False
        self.error = ""

    @property
    def ready(self) -> bool:
        return self._model is not None

    def status(self) -> Dict[str, Any]:
        return {"engine": self.engine, "model": self.model_name, "ready": self.ready,
                "loading": self.loading, "error": self.error}

    def start_loading(self, log=print) -> None:
        """裏で読み込む(初回はダウンロードに数分かかる)。"""
        def run() -> None:
            self.loading = True
            t = time.time()
            try:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                           cpu_threads=self.threads)
                log(f"[System] Whisper ({self.model_name}) の準備ができました({time.time() - t:.0f} 秒)")
            except Exception as exc:     # 未インストール・ダウンロード失敗など
                self.error = f"{type(exc).__name__}: {exc}"[:300]
                log(f"[System] Whisper を使えません。Chrome の聞き取りを使います: {self.error}")
            finally:
                self.loading = False

        threading.Thread(target=run, name="whisper-load", daemon=True).start()

    def transcribe(self, data: bytes, hints: List[str]) -> Dict[str, Any]:
        """録音 (webm / ogg / wav など) を書き起こす。"""
        from faster_whisper import decode_audio

        t = time.time()
        audio = decode_audio(io.BytesIO(data), sampling_rate=16000)
        dur = len(audio) / 16000
        with self._lock:                 # CPU を取り合わないよう 1 本ずつ
            segs, _ = self._model.transcribe(audio, language="en", beam_size=1,
                                             initial_prompt=make_prompt(hints),
                                             condition_on_previous_text=False, vad_filter=True)
            text = " ".join(s.text.strip() for s in segs).strip()
        return {"text": text, "sec": round(time.time() - t, 2), "dur": round(dur, 2)}


class FakeSTT:
    """自己診断用(Whisper を読み込まない)。"""
    engine = "whisper"

    def __init__(self, ready: bool = True) -> None:
        self._ready = ready
        self.calls: List[Dict[str, Any]] = []

    @property
    def ready(self) -> bool:
        return self._ready

    def status(self) -> Dict[str, Any]:
        return {"engine": self.engine, "model": "fake", "ready": self._ready, "loading": False, "error": ""}

    def start_loading(self, log=print) -> None:
        self._ready = True

    def transcribe(self, data: bytes, hints: List[str]) -> Dict[str, Any]:
        self.calls.append({"bytes": len(data), "hints": list(hints), "prompt": make_prompt(hints)})
        return {"text": "Hi, my name is Kyohei.", "sec": 0.01, "dur": 1.0}
