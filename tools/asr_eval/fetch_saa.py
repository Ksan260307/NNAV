"""Speech Accent Archive (https://accent.gmu.edu, CC BY-NC-SA 4.0) から評価用の音声を集める。

    python -I tools/asr_eval/fetch_saa.py <出力フォルダ>

全員が同じ英文(Please call Stella ...)を読んでいるので、聞き取りの正確さを比べやすい。
日本語話者・英語話者・その他の言語の話者から、年齢と性別が偏らないように選び、
<出力フォルダ>/raw に mp3、<出力フォルダ>/wav に 16kHz モノラルの WAV、
<出力フォルダ>/meta.json に話者の情報を書き出す。音声はリポジトリには入れない。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request

BASE = "https://accent.gmu.edu"
UA = {"User-Agent": "Mozilla/5.0 (asr-eval; research use)"}
# 言語ごとに集める人数(年齢・性別の幅が出るように選ぶ)
PLAN = {"japanese": 18, "english": 16, "korean": 3, "mandarin": 3, "spanish": 3, "hindi": 2}
PASSAGE = ("Please call Stella. Ask her to bring these things with her from the store: Six spoons "
           "of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother "
           "Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop "
           "these things into three red bags, and we will go meet her Wednesday at the train station.")


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def samples_of(language: str) -> list:
    html = get(f"{BASE}/language/{language}/").decode("utf-8", "replace")
    names = re.findall(rf'href="{BASE}/samples/({language}\d+)/"', html)
    return sorted(set(names), key=lambda n: int(re.sub(r"\D", "", n)))


def speaker_info(name: str) -> dict:
    html = get(f"{BASE}/samples/{name}/").decode("utf-8", "replace")
    text = re.sub(r"<[^>]+>", "\n", html)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    info = {"id": name}
    for i, l in enumerate(lines[:-1]):
        if l == "age, sex":
            m = re.match(r"(\d+)\s*,\s*(\w+)", lines[i + 1])
            if m:
                info["age"], info["sex"] = int(m.group(1)), m.group(2).lower()
        if l in ("birth place", "native language", "english residence", "age of english onset"):
            info[l.replace(" ", "_")] = lines[i + 1]
    m = re.search(r'src="([^"]+\.mp3)"', html)
    info["mp3"] = m.group(1) if m else ""
    return info


def pick(infos: list, n: int) -> list:
    """年齢帯 × 性別ができるだけ散らばるように n 人選ぶ。"""
    bands = [(0, 17), (18, 29), (30, 49), (50, 64), (65, 120)]
    buckets: dict = {}
    for s in infos:
        if "age" not in s or not s["mp3"]:
            continue
        b = next(i for i, (lo, hi) in enumerate(bands) if lo <= s["age"] <= hi)
        buckets.setdefault((b, s["sex"]), []).append(s)
    chosen = []
    while len(chosen) < n and any(buckets.values()):
        for key in sorted(buckets):
            if buckets[key] and len(chosen) < n:
                chosen.append(buckets[key].pop(0))
    return chosen


def to_wav(src: str, dst: str) -> None:
    import av

    with av.open(src) as inp, av.open(dst, "w", format="wav") as out:
        stream = out.add_stream("pcm_s16le", rate=16000, layout="mono")
        res = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in inp.decode(audio=0):
            for f in res.resample(frame):
                for p in stream.encode(f):
                    out.mux(p)
        for f in res.resample(None):
            for p in stream.encode(f):
                out.mux(p)
        for p in stream.encode(None):
            out.mux(p)


def main() -> None:
    out = sys.argv[1]
    raw, wav = os.path.join(out, "raw"), os.path.join(out, "wav")
    os.makedirs(raw, exist_ok=True)
    os.makedirs(wav, exist_ok=True)
    meta = []
    for lang, n in PLAN.items():
        names = samples_of(lang)
        # 候補を広めに読む(話者ページは 1 件ずつ取得するので、間隔をあける)
        step = max(1, len(names) // (n * 3))
        infos = []
        for name in names[::step][: n * 3]:
            try:
                infos.append(speaker_info(name))
            except Exception as exc:
                print("skip", name, exc)
            time.sleep(0.3)
        for s in pick(infos, n):
            s["language"] = lang
            mp3 = os.path.join(raw, s["id"] + ".mp3")
            if not os.path.exists(mp3):
                with open(mp3, "wb") as f:
                    f.write(get(s["mp3"]))
                time.sleep(0.3)
            to_wav(mp3, os.path.join(wav, f"saa_{s['id']}.wav"))
            s["ref"] = PASSAGE
            meta.append(s)
            print(f"{s['id']}: {s.get('age')} {s.get('sex')} {s.get('birth_place', '')}", flush=True)
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    size = sum(os.path.getsize(os.path.join(raw, x)) for x in os.listdir(raw))
    print(f"{len(meta)} clips, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
