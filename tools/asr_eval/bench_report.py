"""bench.py の結果をまとめる(設定 × 条件ごとの誤り率・名前・学習者の誤りの保存・雑音からの言葉・速さ)。

    python -I tools/asr_eval/bench_report.py <結果 jsonl>... [--out report.md] [--sets conv,tts,libri]

  * WER(単語誤り率)は、大文字小文字・句読点・数字の書き方(30 / thirty、6:30 / six thirty、
    15,000 / fifteen thousand、1992 / nineteen ninety two)の違いを誤りに数えない
  * 名前: 会話文の固有名詞(Kyohei・Saitama・Yui・okonomiyaki など)を正しく書けた割合
  * 学習者の誤り: 「He don't like …」のような文法の誤りを、直さずにそのまま書き起こせた割合
    (Whisper が勝手に直すと、ナビが添削できなくなる)
  * 雑音から: 話していない音(無音・雑音・音楽・遠くの話し声)から言葉を書いてしまった割合
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from typing import List, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from talk.hearing import word_errors as edits  # noqa: E402  数え方はアプリと同じ


NAMES = ["Kyohei", "Saitama", "Tokyo", "Kyoto", "Takumi", "Yui", "okonomiyaki", "Osaka", "Shibuya",
         "otsukaresama", "Fuji", "Hokkaido"]


def name_hits(ref: str, hyp: str) -> Tuple[int, int]:
    want = [n for n in NAMES if re.search(rf"\b{n}\b", ref, re.I)]
    got = sum(1 for n in want if re.search(rf"\b{n}\b", hyp, re.I))
    return got, len(want)


def load(paths: List[str]) -> List[dict]:
    rows = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            rows += [json.loads(l) for l in f if l.strip()]
    return rows


def pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f}%" if b else "-"


def report(rows: List[dict], sets: List[str]) -> str:
    lines: List[str] = []
    p = lines.append
    configs = list(dict.fromkeys(f"{r['model']}:{r['config']}" for r in rows))
    conds = list(dict.fromkeys(r["cond"] for r in rows if r["cond"] != "nonspeech"))
    by = defaultdict(list)
    for r in rows:
        by[(f"{r['model']}:{r['config']}", r["cond"])].append(r)

    p("### 単語誤り率 (WER)\n")
    p("| 設定 | " + " | ".join(conds) + " |")
    p("|---|" + "---:|" * len(conds))
    for c in configs:
        cells = []
        for cond in conds:
            rs = [r for r in by[(c, cond)] if r["set"] in sets]
            e = sum(edits(r["ref"], r["text"])[0] for r in rs)
            n = sum(edits(r["ref"], r["text"])[1] for r in rs)
            cells.append(f"{pct(e, n)} ({len(rs)})" if rs else "-")
        p(f"| {c} | " + " | ".join(cells) + " |")

    p("\n### 会話文の内訳(clean)\n")
    tags = ["short", "name", "number", "question", "learner", "pause"]
    p("| 設定 | " + " | ".join(tags) + " | 名前を正しく | 学習者の誤りをそのまま |")
    p("|---|" + "---:|" * (len(tags) + 2))
    for c in configs:
        rs = [r for r in by[(c, "clean")] if r["set"] == "conv"]
        if not rs:
            continue
        cells = []
        for t in tags:
            sel = [r for r in rs if t in r.get("tags", [])]
            e = sum(edits(r["ref"], r["text"])[0] for r in sel)
            n = sum(edits(r["ref"], r["text"])[1] for r in sel)
            cells.append(pct(e, n))
        hits = [name_hits(r["ref"], r["text"]) for r in rs if "name" in r.get("tags", [])]
        learn = [r for r in rs if "learner" in r.get("tags", [])]
        kept = sum(1 for r in learn if edits(r["ref"], r["text"])[0] == 0)
        p(f"| {c} | " + " | ".join(cells) + f" | {pct(sum(h for h, _ in hits), sum(n for _, n in hits))} "
          f"| {kept}/{len(learn)} |")

    ns = [r for r in rows if r["cond"] == "nonspeech"]
    if ns:
        p("\n### 話していない音から言葉を書いてしまった数\n")
        p("| 設定 | 件数 | 書いてしまった言葉 |")
        p("|---|---:|---|")
        for c in configs:
            rs = [r for r in ns if f"{r['model']}:{r['config']}" == c]
            bad = [f"{r['id'][3:]}: {r['text'][:40]}" for r in rs if r["text"].strip()]
            p(f"| {c} | {len(bad)}/{len(rs)} | {' / '.join(bad) or '-'} |")

    ja = [r for r in rows if r["set"] == "ja"]
    if ja:
        p("\n### 日本語で話したとき(英語のモデルなので、言葉にならないのが正しい)\n")
        p("| 設定 | 何か書いた | 平均 avg_logprob | 例 |")
        p("|---|---:|---:|---|")
        for c in configs:
            rs = [r for r in ja if f"{r['model']}:{r['config']}" == c]
            wrote = [r for r in rs if r["text"].strip()]
            lp = [r["avg_logprob"] for r in wrote if r.get("avg_logprob") is not None]
            ex = " / ".join(r["text"][:30] for r in wrote[:3])
            p(f"| {c} | {len(wrote)}/{len(rs)} | {sum(lp) / len(lp):.2f} |" if lp else f"| {c} | {len(wrote)}/{len(rs)} | - |",)
            lines[-1] += f" {ex} |"

    p("\n### 速さ(1 クリップあたりの書き起こし時間)\n")
    p("| 設定 | 会話文 | 朗読 |")
    p("|---|---:|---:|")
    for c in configs:
        conv = [r["sec"] for r in rows if f"{r['model']}:{r['config']}" == c and r["set"] in ("conv", "tts")]
        read = [r["sec"] for r in rows if f"{r['model']}:{r['config']}" == c and r["set"] == "libri"]
        avg = lambda xs: f"{sum(xs) / len(xs):.2f}s" if xs else "-"  # noqa: E731
        p(f"| {c} | {avg(conv)} | {avg(read)} |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="+")
    ap.add_argument("--out", default="")
    ap.add_argument("--sets", default="conv,tts,libri")
    a = ap.parse_args()
    text = report(load(a.results), a.sets.split(","))
    print(text)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
