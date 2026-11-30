"""bench.py の結果を、声・条件ごとに並べる(設定どうしを同じクリップだけで比べる)。

    python -I tools/asr_eval/by_voice.py <結果 jsonl>... [--sets conv]

同じ (条件, クリップ) が全部の結果にそろっているものだけで比べるので、途中までの結果でも公平に比べられる。
「空」= Whisper が何も書かなかった本数(会話画面では Chrome の聞き取りを、当てにならない印つきで送る)。
--chrome に Chrome の結果 (chrome_asr.py) を渡すと、Whisper が空のときに Chrome の文(名前・辞書で直したもの)を
使った「アプリが送る文」での誤り率も出す(Chrome の結果がある条件だけ)。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from talk import hearing  # noqa: E402
from talk.hearing import word_errors  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="+")
    ap.add_argument("--sets", default="conv")
    ap.add_argument("--chrome", default="", help="Chrome の結果 jsonl(clean の条件のもの)")
    a = ap.parse_args()
    sets = set(a.sets.split(","))
    chrome = {}
    if a.chrome:
        from analyze import DICT_WORDS, USER_NAME, chrome_segments  # noqa: E402

        for line in open(a.chrome, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                segs = chrome_segments(r["events"])
                top = " ".join(x[0].strip() for x in segs)
                chrome[r["id"]] = hearing.clean_voice(top, segs, DICT_WORDS, USER_NAME)[0]
    runs = []
    for p in a.results:
        rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        rows = {(r["cond"], r["id"]): r for r in rows if r["set"] in sets}
        name = next(iter(rows.values()))
        runs.append((f"{name['model']}:{name['config']}", rows))
    common = set.intersection(*(set(r) for _, r in runs))
    groups = defaultdict(list)
    for key in common:
        cond, cid = key
        voice = runs[0][1][key].get("voice", "-")
        groups[(cond, voice)].append(key)
        groups[(cond, "(全員)")].append(key)
    app = bool(chrome)
    print("| 条件 | 声 | 本数 | " + " | ".join(f"{n} WER / 空" + (" / アプリ" if app else "") for n, _ in runs) + " |")
    print("|---|---|---:|" + "---:|" * len(runs))
    for (cond, voice), keys in sorted(groups.items()):
        cells = []
        for _, rows in runs:
            e = n = empty = ae = 0
            for k in keys:
                ee, nn = word_errors(rows[k]["ref"], rows[k]["text"])
                e += ee
                n += nn
                empty += 0 if rows[k]["text"].strip() else 1
                sent = rows[k]["text"].strip() or (chrome.get(k[1], "") if k[0] == "clean" else "")
                ae += word_errors(rows[k]["ref"], sent)[0]
            cell = f"{100 * e / max(1, n):.1f}% / {empty}"
            if app:
                cell += f" / {100 * ae / max(1, n):.1f}%" if cond == "clean" else " / -"
            cells.append(cell)
        print(f"| {cond} | {voice} | {len(keys)} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
