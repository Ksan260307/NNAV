"""ナビの声(Kokoro / Piper)を 1 声ずつ作って測り、声の一覧に出す値を talk/voice_traits.json に書く。

    python -I tools/voice_eval/measure.py                 # 全部の声(初回はモデルをダウンロード)
    python -I tools/voice_eval/measure.py --only kokoro   # ID がこれで始まる声だけ
    python -I tools/voice_eval/measure.py --g2p           # Kokoro の発音記号の置き換えの効果を測る
    python -I tools/voice_eval/measure.py --adjust        # 高さ・明るさ・抑揚・混ぜる で聞き取りやすさが落ちないか

測る値(1 声につきナビの台詞 8 文。アプリと同じ talk/tts.py で作る):
  f0      声の高さ(Hz)。声の出ている所の基本周波数の中央値(自己相関)
  wpm     話す速さ(1 分あたりの単語数。前後の無音を除いた長さで割る)
  bright  声の明るさ(Hz)。スペクトル重心の中央値
  wer     聞き取りやすさ。Whisper で書き起こしたときの単語誤り率 (%)(hearing.word_errors で数える)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402

from talk import hearing, tts  # noqa: E402
from talk import voice_catalog as vc  # noqa: E402
from talk.voice_catalog import VoiceSettings  # noqa: E402

# ナビが言いそうな文(tools/asr_eval/conv_sentences.json の「ナビの直前の発言」から)
LINES = [
    "Do you like coffee?",
    "How long does it take to get to your office?",
    "That was a bit awkward, wasn't it?",
    "You can use used to for past habits.",
    "Well, I was thinking we could talk about your plans for the summer holidays.",
    "Here is a fun fact: octopuses have three hearts.",
    "Any good memories from last summer?",
    "What time do you usually get up?",
]
OUT_DEFAULT = os.path.join(ROOT, "talk", "voice_traits.json")

# 声の聞き取りやすさとは関係のない書き方の違いは、誤りに数えない
# (「Here is」→「Here's」、「used to」と「use to」は同じ発音)
_CONTRACTIONS = {"here's": "here is", "it's": "it is", "that's": "that is", "what's": "what is",
                 "there's": "there is", "let's": "let us", "i'm": "i am", "you're": "you are",
                 "we're": "we are", "they're": "they are", "can't": "cannot", "don't": "do not",
                 "didn't": "did not", "isn't": "is not", "wasn't": "was not", "i've": "i have",
                 "you've": "you have", "i'll": "i will", "you'll": "you will", "won't": "will not"}


def tts_errors(ref: str, hyp: str):
    def norm(s: str) -> str:
        s = s.lower().replace("’", "'")
        for a, b in _CONTRACTIONS.items():
            s = re.sub(r"\b" + re.escape(a) + r"\b", b, s)
        return re.sub(r"\bused to\b", "use to", s)
    return hearing.word_errors(norm(ref), norm(hyp))


def resample(x: np.ndarray, sr: int, to: int) -> np.ndarray:
    if sr == to:
        return x.astype(np.float32)
    n = len(x)
    m = max(1, int(round(n * to / sr)))
    spec = np.fft.rfft(x)
    k = m // 2 + 1
    spec = spec[:k] if k <= len(spec) else np.concatenate([spec, np.zeros(k - len(spec), spec.dtype)])
    return (np.fft.irfft(spec, m) * (m / n)).astype(np.float32)


def f0_values(x: np.ndarray, sr: int) -> list:
    """声の出ている 40 ms ごとの基本周波数(60〜400 Hz)。"""
    frame, hop = int(0.04 * sr), int(0.01 * sr)
    lo, hi = int(sr / 400), int(sr / 60)
    win = np.hanning(frame).astype(np.float32)
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    out = []
    for i in range(0, len(x) - frame, hop):
        w = x[i:i + frame] * win
        if np.sqrt(np.mean(w * w)) < peak * 0.05:
            continue
        spec = np.fft.rfft(w, 2 * frame)
        ac = np.fft.irfft(spec * np.conj(spec))[:frame]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] < 0.45:
            continue
        half = lag // 2
        if half >= lo and ac[half] > 0.85 * ac[lag]:
            lag = half
        out.append(sr / lag)
    return out


def centroid_values(x: np.ndarray, sr: int) -> list:
    frame = 2048
    win = np.hanning(frame)
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    freqs = np.fft.rfftfreq(frame, 1.0 / sr)
    band = (freqs >= 50) & (freqs <= 8000)
    out = []
    for i in range(0, len(x) - frame, frame // 2):
        w = x[i:i + frame] * win
        if np.sqrt(np.mean(w * w)) < peak * 0.05:
            continue
        mag = np.abs(np.fft.rfft(w))[band]
        if mag.sum() > 0:
            out.append(float((freqs[band] * mag).sum() / mag.sum()))
    return out


PAD_SEC = 0.6     # 書き起こす前に足す無音。音がすぐ終わると、base.en は最後の言葉を書かないことがある


def for_whisper(audio, sr: int):
    """Whisper に渡す形(16 kHz・後ろに無音)。small.en は同じ音で最後まで書くので、声の欠けではない。"""
    x = resample(audio, sr, 16000)
    return np.concatenate([x, np.zeros(int(PAD_SEC * 16000), np.float32)])


def load_whisper(model: str, threads: int = 0):
    from faster_whisper import WhisperModel
    from talk.stt import WhisperSTT, with_changes
    s = WhisperSTT(model, threads)
    s._model = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=s.threads)
    s.options = with_changes(s.options, context=False)
    return s


def ensure(studio: tts.VoiceStudio, packs) -> None:
    for p in packs:
        if studio.downloaded(p):
            continue
        print(f"[download] {p} ({vc.PACKS[p].size / 1e6:.0f} MB)", flush=True)
        studio.download(p)
        while studio.status()["packs"][p].get("state") == "downloading":
            time.sleep(1.0)
        st = studio.status()["packs"][p]
        if not st.get("downloaded"):
            raise SystemExit(f"download failed: {p}: {st.get('error')}")


def measure_voice(studio, whisper, s: VoiceSettings, lines, detail=None) -> dict:
    f0s, cents, words, dur, errs, ref_words, t_syn, conf = [], [], 0, 0.0, 0, 0, 0.0, []
    for line in lines:
        t = time.time()
        audio, sr = studio.synth_now(line, s)
        t_syn += time.time() - t
        x = tts.trim(audio, sr, lead=0.0, tail=0.0)
        dur += len(x) / sr
        words += len(line.split())
        f0s += f0_values(x, sr)
        cents += centroid_values(x, sr)
        if whisper is not None:
            res = whisper.transcribe_array(for_whisper(audio, sr))
            hyp = res["text"]
            e, n = tts_errors(line, hyp)
            errs += e
            ref_words += n
            if res.get("segments"):
                conf.append(float(res["avg_logprob"]))
            if detail is not None and e:
                detail.write(json.dumps({"voice": s.id, "ref": line, "hyp": hyp, "errors": e},
                                        ensure_ascii=False) + "\n")
    out = {"f0": int(round(float(np.median(f0s)))) if f0s else None,
           "wpm": int(round(words / dur * 60)) if dur else None,
           "bright": int(round(float(np.median(cents)))) if cents else None,
           "rtf": round(t_syn / dur, 2) if dur else None}
    if whisper is not None and ref_words:
        out["wer"] = round(100.0 * errs / ref_words, 1)
        if conf:      # Whisper の自信(対数確率の平均)。単語誤り率より細かく、聞き取りやすさの差が出る
            out["conf"] = round(float(np.mean(conf)), 3)
    return out


def g2p_check(studio, whisper, voices) -> None:
    """Kokoro: 発音記号を Kokoro の記号に置き換えたとき(アプリ)と、espeak の記号のまま渡したときの比較。"""
    from talk import tts as T
    mapped = T.kokoro_phonemes

    def raw(clauses, british):
        return [ph + term for ph, term, _ in clauses]

    lines = [x["context"] for x in json.load(open(os.path.join(ROOT, "tools", "asr_eval", "conv_sentences.json"),
                                                  encoding="utf-8"))][:16]
    for name, fn in (("置き換えあり(アプリ)", mapped), ("espeak のまま", raw)):
        T.kokoro_phonemes = fn
        studio._cache.clear()
        e_all = n_all = 0
        per = []
        for vid in voices:
            e = n = 0
            for line in lines:
                audio, sr = studio.synth_now(line, VoiceSettings(id=vid))
                hyp = whisper.transcribe_array(for_whisper(audio, sr))["text"]
                a, b = tts_errors(line, hyp)
                e, n = e + a, n + b
            per.append(f"{vid.split(':')[1]} {100 * e / n:.1f}%")
            e_all, n_all = e_all + e, n_all + n
        print(f"{name}: 単語誤り率 {100 * e_all / n_all:.1f}%  ({', '.join(per)})", flush=True)
    T.kokoro_phonemes = mapped


ADJUST = [
    ("そのまま", {}),
    ("高さ -4", {"pitch": -4}), ("高さ -2", {"pitch": -2}), ("高さ +2", {"pitch": 2}), ("高さ +4", {"pitch": 4}),
    ("明るさ -1", {"bright": -1}), ("明るさ +1", {"bright": 1}),
    ("抑揚 0.3", {"expr": 0.3}), ("抑揚 1.8", {"expr": 1.8}),
    ("混ぜる 50%", {"mix": "kokoro:bf_emma", "mix_ratio": 0.5}),
    ("速さ 0.7", {"_rate": 0.7}), ("速さ 1.3", {"_rate": 1.3}),
]


def adjust_check(studio, whisper, voices) -> None:
    """調整ごとに、声の高さ (f0)・速さ (wpm)・Whisper の単語誤り率を測る(調整が効いて、崩れていないか)。"""
    for vid in voices:
        for name, kw in ADJUST:
            kw = dict(kw)
            rate = kw.pop("_rate", 1.0)
            if "expr" in kw and not vid.startswith("piper:"):
                continue
            if "mix" in kw and not vid.startswith("kokoro:"):
                continue
            s = VoiceSettings.from_dict({"id": vid, **kw})
            f0s, words, dur, errs, n = [], 0, 0.0, 0, 0
            for line in LINES:
                audio, sr = studio.synth_now(line, s, rate=rate)
                x = tts.trim(audio, sr, lead=0.0, tail=0.0)
                dur += len(x) / sr
                words += len(line.split())
                f0s += f0_values(x, sr)
                hyp = whisper.transcribe_array(for_whisper(audio, sr))["text"]
                e, m = tts_errors(line, hyp)
                errs, n = errs + e, n + m
            print(f"{vid:24s} {name:10s} f0 {np.median(f0s):5.0f} Hz  {words / dur * 60:4.0f} wpm  "
                  f"誤り {100 * errs / n:4.1f}%", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="ID がこれで始まる声だけ(例: kokoro / piper:vctk)")
    ap.add_argument("--ids", default="", help="この声だけ(カンマ区切り。例: kokoro:af_heart,piper:vctk:p239)")
    ap.add_argument("--whisper", default="base.en", help="聞き取りやすさに使う Whisper のモデル(none で測らない)")
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--g2p", action="store_true")
    ap.add_argument("--adjust", action="store_true")
    ap.add_argument("--detail", default="", help="聞き間違えた文を書き出す JSONL(誤り率の中身を見る)")
    ap.add_argument("--threads", type=int, default=0, help="CPU のスレッド数(0 = すべて。アプリを使いながら測るなら 2)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    studio = tts.VoiceStudio(a.threads)
    ok, why = studio.engine_ready()
    if not ok:
        raise SystemExit(why)
    whisper = None if a.whisper == "none" else load_whisper(a.whisper, a.threads)
    if a.adjust:
        ensure(studio, ["kokoro", "vctk"])
        adjust_check(studio, whisper, ["kokoro:af_heart", "piper:vctk:p239"])
        return
    if a.g2p:
        ensure(studio, ["kokoro"])
        g2p_check(studio, whisper, ["kokoro:af_heart", "kokoro:am_michael", "kokoro:bf_emma", "kokoro:bm_george"])
        return
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    voices = [v for v in vc.VOICES.values() if v.id.startswith(a.only) and (not ids or v.id in ids)]
    ensure(studio, sorted({v.pack for v in voices}))
    try:
        with open(a.out, "r", encoding="utf-8") as f:
            result = json.load(f)
    except (OSError, ValueError):
        result = {}
    result.setdefault("voices", {})
    result["meta"] = {"date": time.strftime("%Y-%m-%d"), "lines": LINES, "whisper": a.whisper,
                      "tool": "tools/voice_eval/measure.py",
                      "note": "f0 = 声の高さ (Hz, 中央値)・wpm = 話す速さ (語/分, 前後の無音を除く)・"
                              "bright = スペクトル重心 (Hz)・wer = Whisper の単語誤り率 (%, 8 文・約 65 語。"
                              "短縮形と used to / use to の違いは数えない。書き起こす前に 0.6 秒の無音を足す)"}
    t0 = time.time()
    detail = open(a.detail, "a", encoding="utf-8") if a.detail else None
    for i, v in enumerate(voices, 1):
        r = measure_voice(studio, whisper, VoiceSettings(id=v.id), LINES, detail)
        result["voices"][v.id] = r
        print(f"[{i}/{len(voices)}] {v.id:26s} {r}  ({time.time() - t0:.0f}s)", flush=True)
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")


if __name__ == "__main__":
    main()
