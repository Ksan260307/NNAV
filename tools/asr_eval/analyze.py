"""聞き取りの評価をまとめる。

    python tools/asr_eval/analyze.py <データフォルダ> [--whisper ラベル=結果.jsonl ...]

<データフォルダ> には saa/meta.json, tts/meta_tts.json, libri/meta_libri.json と
results/chrome.jsonl(chrome_asr.py の出力)がある前提。

  * 単語誤り率 (WER): 正解文に対して、置換・脱落・挿入された単語の割合(小さいほど良い)
  * 区切りの模擬: 会話画面は「最後の認識結果から一定時間なにも来なければ話し終えた」とみなす。
    Chrome の result イベントの時刻から、その時間の設定ごとに「文の途中で送ってしまう率」と
    「話し終えてから送るまでの待ち時間」を計算する。旧設定 (continuous=false) は最初の確定で止まる。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from talk import hearing  # noqa: E402

# アプリの直し方(候補の選び直し・辞書・名前の位置)を模擬するときの設定
USER_NAME = "Kyohei"
DICT_WORDS = [{"word": w, "heard": [], "learned": False} for w in ("Takumi", "Hokkaido", "Shibuya", "Osaka")]

NUM = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six",
       "7": "seven", "8": "eight", "9": "nine", "10": "ten"}
# 認識結果で表記が揺れるだけの語(誤りに数えない)
SAME = {"ok": "okay", "mr": "mister", "mrs": "missus", "&": "and"}


def norm(s: str) -> List[str]:
    s = s.lower().replace("’", "'")
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    out = []
    for w in s.split():
        w = w.strip("'")
        if not w:
            continue
        w = NUM.get(w, SAME.get(w, w))
        out.append(w)
    return out


def wer(ref: str, hyp: str) -> Tuple[float, int]:
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev = cur
    return d[len(h)] / max(1, len(r)), len(r)


def load_meta(data: str) -> Dict[str, dict]:
    meta = {}
    for rel, kind in (("saa/meta.json", "saa"), ("tts/meta_tts.json", "tts"), ("libri/meta_libri.json", "libri")):
        p = os.path.join(data, rel)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8-sig") as f:
            items = json.load(f)
        if isinstance(items, dict):
            items = [items]
        for m in items:
            cid = m["id"] if kind != "saa" else "saa_" + m["id"]
            m["kind"] = kind
            meta[cid] = m
    return meta


def chrome_text(events: List[dict], k: int = 0) -> str:
    """確定した区間をつなぐ。k 番目の候補(なければ 1 番目)。"""
    finals: Dict[int, List[dict]] = {}
    out = []
    for e in events:
        if e["type"] == "start":
            if finals:
                out.extend(finals[i][min(k, len(finals[i]) - 1)]["text"] for i in sorted(finals))
            finals = {}
        elif e["type"] == "final":
            finals[e["index"]] = e["alts"]
    out.extend(finals[i][min(k, len(finals[i]) - 1)]["text"] for i in sorted(finals))
    return " ".join(x.strip() for x in out)


def chrome_segments(events: List[dict]) -> List[List[str]]:
    segs: Dict[Tuple[int, int], List[str]] = {}
    run = 0
    for e in events:
        if e["type"] == "start":
            run += 1
        elif e["type"] == "final":
            segs[(run, e["index"])] = [a["text"] for a in e["alts"]]
    return [segs[k] for k in sorted(segs)]


def app_text(events: List[dict], with_dict: bool) -> str:
    """会話画面 → サーバの直し方(hearing.clean_voice)を通した文。"""
    segs = chrome_segments(events)
    top = " ".join(s[0].strip() for s in segs)
    return hearing.clean_voice(top, segs, DICT_WORDS if with_dict else [], USER_NAME)[0]


# 会話画面 (chat.js) の CONTINUES と同じ: 英文の最後に来ない語。ここで止まったら長めに待つ
CONTINUES = set(("a an the to of in on at for with from about into by as and or but so because "
                 "if when that which who than then my your his her our their its this these those some any very really "
                 "i you he she we they it is am are was were be been can could will would should must have has had do "
                 "does did not don't can't i'm i'd i'll i've it's there's want like going um uh er hmm").split())


def simulate(events: List[dict], final_ms: Optional[int], interim_ms: Optional[int],
             mid_ms: Optional[int] = None) -> Tuple[str, bool, int]:
    """会話画面の区切り方を模擬する。(送られる文, 途中で切れたか, 話し終えてから送るまでの ms)。

    final_ms=None は旧設定 (continuous=false): 最初の確定で止まる。
    """
    results = [e for e in events if e["type"] in ("interim", "final")]
    if not results:
        return "", False, 0
    last_t = results[-1]["t"]
    if final_ms is None:
        first = next((e for e in results if e["type"] == "final"), None)
        if first is None:
            return "", True, 0
        cut = any(e["type"] == "final" and e["t"] > first["t"] for e in results)
        return first["alts"][0]["text"], cut, 0
    finals: Dict[int, str] = {}
    pending = ""
    prev_t = results[0]["t"]
    for e in results:
        gap = e["t"] - prev_t
        limit = interim_ms if pending else final_ms
        if not pending and mid_ms and finals:
            last = re.sub(r"[^a-z' ]", " ", finals[max(finals)].lower()).split()
            if last and last[-1] in CONTINUES:
                limit = mid_ms
        if gap > limit:      # ここで「話し終えた」と判断して送ってしまう
            text = " ".join(finals[i] for i in sorted(finals)) + (" " + pending if pending else "")
            return text.strip(), True, limit
        if e["type"] == "final":
            finals[e["index"]] = e["alts"][0]["text"]
            pending = ""
        else:
            pending = e["alts"][0]["text"]
        prev_t = e["t"]
    text = " ".join(finals[i] for i in sorted(finals)) + (" " + pending if pending else "")
    return text.strip(), False, final_ms if not pending else interim_ms


def band(age: Optional[int]) -> str:
    if age is None:
        return "-"
    return "~17" if age < 18 else "18-29" if age < 30 else "30-49" if age < 50 else "50-64" if age < 65 else "65~"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--whisper", nargs="*", default=[])
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    meta = load_meta(a.data)
    chrome = {}
    with open(os.path.join(a.data, "results", "chrome.jsonl"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                chrome[r["id"]] = r
    whispers = {}
    for spec in a.whisper:
        label, path = spec.split("=", 1)
        with open(path, encoding="utf-8") as f:
            whispers[label] = {json.loads(l)["id"]: json.loads(l) for l in f if l.strip()}

    lines: List[str] = []
    p = lines.append

    # --- 1. 認識の正確さ(区切りは理想。音声全体を聞かせたとき) -------------------
    systems = ["chrome", "chrome+名前", "chrome+名前+辞書", "chrome(best alt)"] + list(whispers)
    rows = []
    for cid, m in sorted(meta.items()):
        if cid not in chrome:
            continue
        ev = chrome[cid]["events"]
        rec = {"id": cid, "kind": m["kind"], "lang": m.get("language", m.get("voice", "native")),
               "age": m.get("age"), "sex": m.get("sex", "-"), "ref": m["ref"]}
        rec["chrome"] = chrome_text(ev)
        alts = [chrome_text(ev, k) for k in range(3)]
        rec["wer_chrome"], rec["nref"] = wer(m["ref"], rec["chrome"])
        rec["wer_chrome(best alt)"] = min(wer(m["ref"], t)[0] for t in alts)
        rec["chrome+名前"] = app_text(ev, False)
        rec["wer_chrome+名前"] = wer(m["ref"], rec["chrome+名前"])[0]
        rec["chrome+名前+辞書"] = app_text(ev, True)
        rec["wer_chrome+名前+辞書"] = wer(m["ref"], rec["chrome+名前+辞書"])[0]
        for label, res in whispers.items():
            if cid in res:
                rec[label] = res[cid]["text"]
                rec["wer_" + label] = wer(m["ref"], res[cid]["text"])[0]
                rec["rtf_" + label] = res[cid]["sec"] / max(0.1, res[cid]["dur"])
        rows.append(rec)

    def avg(rs: List[dict], key: str) -> str:
        vals = [(r[key], r["nref"]) for r in rs if key in r]
        if not vals:
            return "-"
        return f"{100 * sum(v * n for v, n in vals) / sum(n for _, n in vals):.1f}%"

    p("## 1. 認識の正確さ(単語誤り率 WER・小さいほど良い)\n")
    p("| グループ | 本数 | " + " | ".join(systems) + " |")
    p("|---|---:|" + "---:|" * len(systems))
    groups = defaultdict(list)
    for r in rows:
        groups["全体"].append(r)
        groups[{"saa": "朗読(Speech Accent Archive)", "tts": "会話文(合成音声)", "libri": "朗読(LibriSpeech)"}[r["kind"]]].append(r)
        if r["kind"] == "saa":
            groups[f"母語: {r['lang']}"].append(r)
            groups[f"年齢: {band(r['age'])}"].append(r)
            groups[f"性別: {r['sex']}"].append(r)
        if r["kind"] == "tts":
            groups[f"合成音声: {r['lang']}"].append(r)
    order = sorted(groups, key=lambda g: (g != "全体", not g.startswith("朗読") and not g.startswith("会話"),
                                          g.split(":")[0], g))
    for g in order:
        p(f"| {g} | {len(groups[g])} | " + " | ".join(avg(groups[g], "wer_" + s) for s in systems) + " |")

    for label in whispers:
        rtfs = [r["rtf_" + label] for r in rows if "rtf_" + label in r]
        if rtfs:
            p(f"\n{label}: 処理時間は音声の長さの平均 {sum(rtfs) / len(rtfs):.2f} 倍(1 未満なら実時間より速い)")

    # --- 2. 名前 -------------------------------------------------------------
    p("\n## 2. 名前・固有名詞(合成音声の会話文)\n")
    named = ["chrome+名前", "chrome+名前+辞書"] + list(whispers)
    p("| クリップ | 正解 | chrome | " + " | ".join(named) + " |")
    p("|---|---|---|" + "---|" * len(named))
    for r in rows:
        if r["kind"] == "tts" and re.search(r"Kyohei|Shibuya|Takumi|Hokkaido|Osaka", r["ref"]):
            p(f"| {r['id'][4:]} | {r['ref']} | {r['chrome']} | " + " | ".join(r.get(l, "") for l in named) + " |")

    # --- 3. 区切りの設定 ------------------------------------------------------
    p("\n## 3. 区切りの設定(話し終えたとみなすまでの無音)\n")
    p("| 設定(確定後 / 認識途中) | 途中で切れた率 | 送られた文の WER | 話し終えてから送るまで |")
    p("|---|---:|---:|---:|")
    settings: List[Tuple[str, Optional[int], Optional[int]]] = [("旧: continuous=false", None, None)]
    settings.append(("**採用: 1.4s(文の途中なら 3.0s) / 2.6s**", 1400, 2600))
    settings += [(f"{f / 1000:.1f}s / {i / 1000:.1f}s", f, i) for f, i in
                 ((800, 1600), (1000, 2000), (1400, 2600), (1800, 3000), (2200, 3200), (2600, 3600), (3000, 4000))]
    # 朗読(長い)と会話文(短い)で傾向が違うので分けて出す
    for title, kinds in (("会話文(合成音声・言いよどみあり)", {"tts"}), ("朗読(SAA + LibriSpeech)", {"saa", "libri"})):
        p(f"| **{title}** | | | |")
        for label, fm, im in settings:
            mid = 3000 if label.startswith("**採用") else None
            sel = [r for r in rows if r["kind"] in kinds]
            if not sel:
                continue
            cuts, wsum, nsum, waits = 0, 0.0, 0, []
            for r in sel:
                text, cut, wait = simulate(chrome[r["id"]]["events"], fm, im, mid)
                cuts += cut
                w, n = wer(r["ref"], text)
                wsum += w * n
                nsum += n
                if not cut:
                    waits.append(wait)
            wait_s = f"{sum(waits) / len(waits) / 1000:.1f}s" if waits and fm else "すぐ"
            p(f"| {label} | {100 * cuts / len(sel):.0f}% | {100 * wsum / max(1, nsum):.1f}% | {wait_s} |")

    # --- 4. 間違いの例 --------------------------------------------------------
    p("\n## 4. 誤りの多かったクリップ(Chrome)\n")
    for r in sorted(rows, key=lambda r: -r["wer_chrome"])[:8]:
        who = f"{r['lang']} {r['age'] or ''} {r['sex']}".strip()
        p(f"- **{r['id']}** ({who}) WER {100 * r['wer_chrome']:.0f}%: {r['chrome'][:160]}")

    report = "\n".join(lines)
    print(report)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(report + "\n")


if __name__ == "__main__":
    main()
