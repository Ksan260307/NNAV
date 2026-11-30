"""「話し終えた」とみなす無音の長さの決め方を、Chrome の認識結果の時刻から比べる。

    python -I tools/asr_eval/endpoint_eval.py <Chrome 結果 jsonl>... [--meta <データフォルダ>]

会話画面 (chat.js の silenceLimit) と同じ判断を、規則を変えて模擬する。
  current  確定のあと 1.4 秒。最後の語が to / the / and など(文の途中)なら 3.0 秒。認識途中は 2.6 秒
  markers  current + 「well / so / actually / to be honest / you know / I mean」などのつなぎ言葉で止まったら 3.0 秒
  short    markers + まだ 2 語以下しか話していなければ 2.2 秒(「Well…」「Last summer…」で切らない)
  energy   current + 区切ろうとした時点の直前 0.8 秒にマイクの音(声)があれば、まだ話しているとみなして待つ
           (Chrome の認識サービスの返事が数秒止まることがあり、そのまま区切ると文の途中で送ってしまう)
出すもの: 途中で切れた割合・送った文の誤り率・話し終えてから送るまでの平均の待ち時間。
energy を使うには、評価の音声 (--meta のフォルダの cond/clean・saa/wav・libri/wav・tts/wav) が要る。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Callable, Dict, List, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from analyze import CONTINUES, load_meta  # noqa: E402

from talk import hearing  # noqa: E402

# chat.js と同じ: 文の途中で考え込みやすい、つなぎ言葉・前置き
MARKERS = {"well", "so", "actually", "honestly", "anyway", "also", "then", "maybe", "like", "oh", "ah",
           "okay", "ok", "yeah", "hmm", "um", "uh", "er", "erm"}
PHRASES = ["to be honest", "you know", "i mean", "i think", "i guess", "for example", "by the way",
           "first of all", "in my opinion", "let me see", "let me think", "how can i say", "what do you call"]


def words_of(text: str) -> List[str]:
    return re.sub(r"[^a-z' ]", " ", text.lower()).split()


def rule_current(text: str, interim: bool) -> int:
    if interim:
        return 2600
    w = words_of(text)
    return 3000 if w and w[-1] in CONTINUES else 1400


def rule_markers(text: str, interim: bool) -> int:
    if interim:
        return 2600
    w = words_of(text)
    tail = " ".join(w[-4:])
    if w and (w[-1] in CONTINUES or w[-1] in MARKERS or any(tail.endswith(p) for p in PHRASES)):
        return 3000
    return 1400


def rule_short(text: str, interim: bool) -> int:
    base = rule_markers(text, interim)
    if not interim and base == 1400 and 0 < len(words_of(text)) <= 2:
        return 2200
    return base


RULES: Dict[str, Callable[[str, bool], int]] = {"current": rule_current, "markers": rule_markers, "short": rule_short,
                                                "energy": rule_current}


def voice_times(wav_path: str) -> List[float]:
    """音声の中で声がある時刻 (ms) の一覧(128ms ごと。会話画面の recorder.js と同じ判定)。"""
    import wave

    import numpy as np

    with wave.open(wav_path, "rb") as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    out, floor = [], -60.0
    for i in range(0, len(x) - 2048, 2048):
        db = 10 * np.log10(float(np.mean(x[i:i + 2048] ** 2)) + 1e-12)
        floor = min(db, floor + 0.3)                 # 雑音の大きさ(ゆっくり上がり、すぐ下がる)
        if db > max(-50.0, floor + 12.0):
            out.append((i + 2048) / 16000 * 1000)
    return out


def simulate(events: List[dict], rule: Callable[[str, bool], int],
             voice: List[float] = None) -> Tuple[str, bool, int]:
    """会話画面と同じく、最後の認識結果から rule の時間なにも来なければ送る。(送る文, 途中で切れたか, 待ち時間)
    voice(声のある時刻)を渡すと、区切る前の 0.8 秒に声があれば 0.4 秒ずつ待つ(最大 8 秒)。"""
    results = [e for e in events if e["type"] in ("interim", "final")]
    if not results:
        return "", False, 0
    finals: Dict[int, str] = {}
    pending = ""
    prev_t = results[0]["t"]

    def speaking(t: float) -> bool:
        return bool(voice) and any(t - 800 <= v <= t for v in voice)

    for e in results:
        text = " ".join(finals[i] for i in sorted(finals))
        limit = rule(text if not pending else text + " " + pending, bool(pending))
        if e["t"] - prev_t > limit:
            cut_at, extra = prev_t + limit, 0
            while speaking(cut_at) and extra < 8000 and cut_at < e["t"]:
                cut_at += 400
                extra += 400
            if cut_at < e["t"]:
                return (text + (" " + pending if pending else "")).strip(), True, limit
        if e["type"] == "final":
            finals[e["index"]] = e["alts"][0]["text"]
            pending = ""
        else:
            pending = e["alts"][0]["text"]
        prev_t = e["t"]
    text = " ".join(finals[i] for i in sorted(finals))
    return (text + (" " + pending if pending else "")).strip(), False, rule(text, bool(pending))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("chrome", nargs="+")
    ap.add_argument("--meta", required=True)
    a = ap.parse_args()
    meta = load_meta(a.meta)
    for name in ("meta_conv.json",):
        p = os.path.join(a.meta, "conv", name)
        if os.path.exists(p):
            for m in json.load(open(p, encoding="utf-8-sig")):
                m["kind"] = "conv"
                meta[m["id"]] = m
    def wav_of(cid: str) -> str:
        for sub in (("cond", "clean"), ("saa", "wav"), ("libri", "wav"), ("tts", "wav")):
            p = os.path.join(a.meta, *sub, cid + ".wav")
            if os.path.exists(p):
                return p
        return ""

    rows = []
    for path in a.chrome:
        for line in open(path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r["id"] in meta:
                    rows.append(r)
    groups = {"会話文(新)": {"conv"}, "会話文(以前の合成音声)": {"tts"}, "朗読": {"saa", "libri"}}
    print("| 規則 | 文の種類 | 本数 | 途中で切れた | 送った文の WER | 待ち時間 |")
    print("|---|---|---:|---:|---:|---:|")
    for rname, rule in RULES.items():
        for gname, kinds in groups.items():
            sel = [r for r in rows if meta[r["id"]]["kind"] in kinds]
            if not sel:
                continue
            cuts = e_sum = n_sum = 0
            waits = []
            for r in sel:
                voice = voice_times(wav_of(r["id"])) if rname == "energy" and wav_of(r["id"]) else None
                text, cut, wait = simulate(r["events"], rule, voice)
                e, n = hearing.word_errors(meta[r["id"]]["ref"], text)
                cuts += cut
                e_sum += e
                n_sum += n
                if not cut:
                    waits.append(wait)
            print(f"| {rname} | {gname} | {len(sel)} | {100 * cuts / len(sel):.0f}% | {100 * e_sum / n_sum:.1f}% | "
                  f"{sum(waits) / max(1, len(waits)) / 1000:.2f}s |")


if __name__ == "__main__":
    main()
