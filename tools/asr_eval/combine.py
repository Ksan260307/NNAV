"""Chrome と Whisper の聞き取りを、どう組み合わせると正確かを比べる。

    python -I tools/asr_eval/combine.py <chrome 結果 jsonl> <bench 結果 jsonl> [--cond clean]

  W      Whisper だけ
  C      Chrome だけ(アプリと同じく、名前・辞書で直したもの)
  W|C    Whisper が空なら Chrome(以前からのアプリの動き)
  guard  Whisper が「先に教えた言葉(名前・辞書)」を、Chrome が聞いていないのに書き、
         しかも自信がない(avg_logprob < -0.4)ときは Chrome を使う(先に教えた言葉に引っぱられた疑い)
         → 評価では、そういう声は Chrome も聞き間違えていて、かえって悪くなったので、アプリには入れていない
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Iterable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from analyze import DICT_WORDS, USER_NAME, chrome_segments  # noqa: E402

from talk import hearing  # noqa: E402
from talk.stt import _words  # noqa: E402

HINTS = [USER_NAME, "Navi"] + [d["word"] for d in DICT_WORDS]


def hint_pulled(whisper: str, chrome: str, hints: Iterable[str], avg_logprob: float,
                threshold: float = -0.4) -> bool:
    """Whisper が、先に教えた言葉(名前・辞書)を、Chrome は聞いていないのに書き、しかも自信がないか。
    はっきりしない声のとき、Whisper は先に教えた言葉に引っぱられることがある
    (例: 「What does awkward mean?」→「What does a Hokkaido mean?」)。"""
    if not chrome or avg_logprob >= threshold:
        return False
    w, c = set(_words(whisper)), set(_words(chrome))
    for h in hints:
        hw = _words(h or "")
        if hw and all(x in w for x in hw) and not any(x in c for x in hw):
            return True
    return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("chrome")
    ap.add_argument("bench", nargs="+")
    ap.add_argument("--cond", default="clean")
    a = ap.parse_args()

    chrome = {}
    with open(a.chrome, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                segs = chrome_segments(r["events"])
                top = " ".join(s[0].strip() for s in segs)
                chrome[r["id"]] = hearing.clean_voice(top, segs, DICT_WORDS, USER_NAME)[0]
    for path in a.bench:
        rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
        rows = [r for r in rows if r["cond"] == a.cond and r["id"] in chrome and r["set"] == "conv"]
        if not rows:
            continue
        tot = {k: [0, 0] for k in ("W", "C", "W|C", "guard")}
        switched = []
        for r in rows:
            c, w = chrome[r["id"]], r["text"]
            picks = {"W": w, "C": c, "W|C": w or c,
                     "guard": c if (not w or hint_pulled(w, c, HINTS, r.get("avg_logprob") or 0.0)) else w}
            if picks["guard"] != (w or c):
                switched.append((r["id"], w, c, r["ref"]))
            for k, hyp in picks.items():
                e, n = hearing.word_errors(r["ref"], hyp)
                tot[k][0] += e
                tot[k][1] += n
        name = f"{rows[0]['model']}:{rows[0]['config']}"
        print(f"\n## {name} ({a.cond}, {len(rows)} 本)")
        for k, (e, n) in tot.items():
            print(f"  {k:6s} {100 * e / n:5.1f}%")
        for cid, w, c, ref in switched[:12]:
            print(f"    switch {cid}: W={w!r} -> C={c!r} (ref {ref!r})")


if __name__ == "__main__":
    main()
