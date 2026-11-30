"""Chrome の音声認識の結果(chrome_asr.py)を、会話文の評価セットでまとめる。

    python -I tools/asr_eval/chrome_conv.py <データフォルダ> <Chrome 結果 jsonl>... [--whisper <bench 結果 jsonl>]

声ごと・文の種類ごとの単語誤り率(アプリと同じく名前・辞書で直したもの)と、
会話画面の「話し終えた」の区切り方(1.4 秒 / 文の途中 3.0 秒 / 認識途中 2.6 秒)で途中で切れた割合、
日本語で話したときに Chrome が何と書いたかを出す。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from analyze import DICT_WORDS, USER_NAME, chrome_segments, simulate  # noqa: E402

from talk import hearing  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("chrome", nargs="+")
    ap.add_argument("--whisper", default="")
    a = ap.parse_args()
    meta = {}
    for name in ("meta_conv.json", "meta_ja.json"):
        p = os.path.join(a.data, "conv", name)
        if os.path.exists(p):
            meta.update({m["id"]: m for m in json.load(open(p, encoding="utf-8-sig"))})
    rows = {}
    for path in a.chrome:
        for line in open(path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                rows[r["id"]] = r
    whisper = {}
    if a.whisper:
        for line in open(a.whisper, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r["cond"] == "clean":
                    whisper[r["id"]] = r["text"]

    by = defaultdict(lambda: [0, 0, 0, 0, 0])      # e, n, whisper e, whisper n, cut
    print("| 声 | 本数 | Chrome | Whisper | 途中で切れた |")
    print("|---|---:|---:|---:|---:|")
    ja = []
    for cid, m in sorted(meta.items()):
        r = rows.get(cid)
        if not r:
            continue
        segs = chrome_segments(r["events"])
        top = " ".join(s[0].strip() for s in segs)
        text = hearing.clean_voice(top, segs, DICT_WORDS, USER_NAME)[0]
        if cid.startswith("ja_"):
            ja.append((cid, m["ref"], text))
            continue
        e, n = hearing.word_errors(m["ref"], text)
        sent, cut, _ = simulate(r["events"], 1400, 2600, 3000)
        for key in (m["voice"], "全体") + tuple("文: " + t for t in m.get("tags", [])):
            b = by[key]
            b[0] += e
            b[1] += n
            b[4] += cut
            b.append(1)
            if cid in whisper:
                we, wn = hearing.word_errors(m["ref"], whisper[cid])
                b[2] += we
                b[3] += wn
    for key in sorted(by, key=lambda k: (k != "全体", k.startswith("文"), k)):
        e, n, we, wn, cut, *count = by[key]
        w = f"{100 * we / wn:.1f}%" if wn else "-"
        print(f"| {key} | {len(count)} | {100 * e / n:.1f}% | {w} | {100 * cut / len(count):.0f}% |")
    if ja:
        print("\n日本語で話したとき Chrome が書いたもの:")
        for cid, ref, text in ja:
            print(f"- {cid}: {ref} → {text or '(なし)'}")


if __name__ == "__main__":
    main()
