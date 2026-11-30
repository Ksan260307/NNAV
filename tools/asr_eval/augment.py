"""評価用の音声に、実際の部屋で起きることを足した版を作る(音声はリポジトリに入れない)。

    python -I tools/asr_eval/augment.py <データフォルダ>

<データフォルダ>/conv/raw・libri/wav・tts/wav の WAV(16kHz モノラル)から、
<データフォルダ>/cond/<条件>/<id>.wav を作る。条件:

  clean    そのまま
  quiet    マイクから遠い・小さい声(-28 dB。録音機器の小さな雑音つき)
  loud     マイクが近すぎて音が割れる(+20 dB して ±1 で切る)
  white10  エアコン・ファンのような雑音(SN 比 10 dB)
  babble10 周りの話し声(別の話者 4 人を重ねたもの。SN 比 10 dB)
  opus24   ブラウザの録音 (MediaRecorder) と同じ Opus で 24 kbps に圧縮して戻したもの
  late     録音の開始が遅れて、話し始めの 0.45 秒が欠けたもの(話し始める前の無音は 0.3 秒)

あわせて <データフォルダ>/cond/nonspeech/ に「話していない」音(無音・雑音・キーボード・音楽・遠くの話し声)を作る。
乱数は固定なので、何度作っても同じ音になる。
"""

from __future__ import annotations

import glob
import io
import json
import os
import sys
import wave

import numpy as np

SR = 16000
RNG = np.random.default_rng(20261130)


def read(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return x.astype(np.float32) / 32768.0


def write(path: str, x: np.ndarray) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    y = (np.clip(x, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(y.tobytes())


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2)) + 1e-12)


def speech_rms(x: np.ndarray) -> float:
    """話している部分だけの音の大きさ(20ms ごとの上位 60%)。"""
    f = x[: len(x) // 320 * 320].reshape(-1, 320)
    e = np.sqrt(np.mean(f.astype(np.float64) ** 2, axis=1))
    e = np.sort(e)[int(len(e) * 0.4):]
    return float(np.sqrt(np.mean(e ** 2)) + 1e-12)


def add_noise(x: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    n = np.resize(noise, len(x))
    gain = speech_rms(x) / (rms(n) * 10 ** (snr_db / 20))
    return x + n * gain


def opus_roundtrip(x: np.ndarray, kbps: int) -> np.ndarray:
    import av

    buf = io.BytesIO()
    with av.open(buf, "w", format="webm") as out:
        st = out.add_stream("libopus", rate=48000, layout="mono")
        st.bit_rate = kbps * 1000
        res = av.AudioResampler(format="s16", layout="mono", rate=48000)
        frame = av.AudioFrame.from_ndarray((np.clip(x, -1, 1) * 32767).astype(np.int16)[None, :],
                                           format="s16", layout="mono")
        frame.sample_rate = SR
        for f in res.resample(frame) + res.resample(None):
            for p in st.encode(f):
                out.mux(p)
        for p in st.encode(None):
            out.mux(p)
    buf.seek(0)
    from faster_whisper import decode_audio

    y = decode_audio(buf, sampling_rate=SR)
    return y[: len(x)] if len(y) >= len(x) else np.pad(y, (0, len(x) - len(y)))


def make_babble(sources: list, seconds: float = 30.0) -> np.ndarray:
    n = int(seconds * SR)
    out = np.zeros(n, dtype=np.float32)
    for src in sources[:4]:
        s = read(src)
        s = s / speech_rms(s)
        out += np.resize(s, n)
    return out / 4


def main() -> None:
    data = sys.argv[1]
    sets = {
        "conv": sorted(glob.glob(os.path.join(data, "conv", "raw", "*.wav"))),
        "libri": sorted(glob.glob(os.path.join(data, "libri", "wav", "*.wav"))),
        "tts": sorted(glob.glob(os.path.join(data, "tts", "wav", "*.wav"))),
    }
    # 周りの話し声には、評価に使っていない話者を使う(SAA の英語話者 4 人)
    saa_meta = json.load(open(os.path.join(data, "saa", "meta.json"), encoding="utf-8"))
    babble_src = [os.path.join(data, "saa", "wav", f"saa_{m['id']}.wav") for m in saa_meta
                  if m["language"] == "english"][-4:]
    babble = make_babble(babble_src)
    white = RNG.standard_normal(SR * 30).astype(np.float32)

    root = os.path.join(data, "cond")
    count = 0
    for kind, files in sets.items():
        for path in files:
            cid = os.path.basename(path)[:-4]
            x = read(path)
            variants = {
                "clean": x,
                "quiet": x * 10 ** (-28 / 20) + RNG.standard_normal(len(x)).astype(np.float32) * 10 ** (-72 / 20),
                "loud": np.clip(x * 10 ** (20 / 20), -1.0, 1.0),
                "white10": add_noise(x, white[RNG.integers(0, SR * 10):], 10),
                "babble10": add_noise(x, babble[RNG.integers(0, SR * 10):], 10),
                "opus24": opus_roundtrip(x, 24),
                "late": x[int(0.75 * SR):],      # 0.3 秒の無音 + 話し始めの 0.45 秒が欠ける
            }
            for cond, y in variants.items():
                write(os.path.join(root, cond, cid + ".wav"), y)
                count += 1

    # 話していない音(何も書き起こさないのが正解)
    t = np.arange(SR * 4) / SR
    clicks = np.zeros(SR * 4, dtype=np.float32)
    for pos in RNG.integers(0, SR * 4 - 400, 18):
        clicks[pos:pos + 400] += (RNG.standard_normal(400) * np.exp(-np.arange(400) / 60)).astype(np.float32) * 0.3
    pink = np.cumsum(RNG.standard_normal(SR * 4)).astype(np.float32)
    pink -= np.convolve(pink, np.ones(400) / 400, mode="same")
    pink /= rms(pink)
    chord = sum(np.sin(2 * np.pi * f * t) for f in (261.6, 329.6, 392.0)) / 3
    chord = (chord * (0.5 + 0.5 * np.sin(2 * np.pi * 0.5 * t))).astype(np.float32)
    nonspeech = {
        "ns_silence": np.zeros(SR * 3, dtype=np.float32),
        "ns_hiss": RNG.standard_normal(SR * 4).astype(np.float32) * 10 ** (-50 / 20),
        "ns_room": pink * 10 ** (-38 / 20),
        "ns_fan": white[: SR * 4] * 10 ** (-30 / 20),
        "ns_keyboard": clicks,
        "ns_music": chord * 0.1,
        "ns_tv": babble[: SR * 5] / rms(babble[: SR * 5]) * 10 ** (-36 / 20),
        "ns_breath": (np.convolve(RNG.standard_normal(SR * 4), np.ones(30) / 30, mode="same")
                      * (np.sin(2 * np.pi * 0.25 * t) > 0.6)).astype(np.float32) * 0.05,
    }
    for cid, y in nonspeech.items():
        write(os.path.join(root, "nonspeech", cid + ".wav"), y)
        count += 1
    print(f"made {count} files in {root}")


if __name__ == "__main__":
    main()
