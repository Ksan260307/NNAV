"""書き起こしの待ち時間を測る(最初の 1 回・ウォームアップの効果・設定ごとの差)。

    python -I tools/asr_eval/latency.py <wav>... [--model small.en] [--repeat 3]

  1. モデルを読み込んだ直後の 1 回目(ウォームアップなし)と 2 回目
  2. ウォームアップ(短い音で一度動かす)をしてからの 1 回目
を、渡した WAV ごとに測る。他の重い処理が動いていないときに測ること。
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

import numpy as np  # noqa: E402

from talk.stt import WhisperSTT  # noqa: E402


def read(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def load(model: str, warm: bool) -> WhisperSTT:
    from faster_whisper import WhisperModel

    s = WhisperSTT(model)
    m = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=s.threads)
    if warm:
        s.warmup_sec = s._warmup(m)
    s._model = m
    return s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("wavs", nargs="+")
    ap.add_argument("--model", default="small.en")
    a = ap.parse_args()
    clips = [read(p) for p in a.wavs]
    kw = dict(user_name="Kyohei", navi_name="Navi", words=["Takumi", "Shibuya"], context="How was your weekend?")
    for warm in (False, True):
        s = load(a.model, warm)
        times = []
        for x in clips:
            t = time.time()
            s.transcribe_array(x, **kw)
            times.append(time.time() - t)
        again = []
        for x in clips:
            t = time.time()
            s.transcribe_array(x, **kw)
            again.append(time.time() - t)
        label = "ウォームアップあり" if warm else "ウォームアップなし"
        warm_s = f"{s.warmup_sec}s" if s.warmup_sec is not None else "なし"
        print(f"{a.model} {label}: 1 回目 {times[0]:.2f}s(ウォームアップ {warm_s})・"
              f"その後の平均 {sum(times[1:] + again) / max(1, len(times[1:] + again)):.2f}s")


if __name__ == "__main__":
    main()
