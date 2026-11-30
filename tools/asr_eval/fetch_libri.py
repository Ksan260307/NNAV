"""LibriSpeech test-clean (https://www.openslr.org/12, CC BY 4.0) から評価用の文を少しだけ集める。

    python -I tools/asr_eval/fetch_libri.py <出力フォルダ> [人数]

Hugging Face の datasets-server から 1 文ずつ取得し(全体の tar はダウンロードしない)、
話者が重ならないように選ぶ。<出力フォルダ>/wav に 16kHz の WAV、meta_libri.json に正解文を書く。
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request

API = "https://datasets-server.huggingface.co/rows"
UA = {"User-Agent": "Mozilla/5.0 (asr-eval; research use)"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def to_wav(src: str, dst: str) -> None:
    import av

    with av.open(src) as inp, av.open(dst, "w", format="wav") as out:
        stream = out.add_stream("pcm_s16le", rate=16000, layout="mono")
        res = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in inp.decode(audio=0):
            for f in res.resample(frame):
                for p in stream.encode(f):
                    out.mux(p)
        for p in stream.encode(None):
            out.mux(p)


def main() -> None:
    out = sys.argv[1]
    want = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    raw, wav = os.path.join(out, "raw"), os.path.join(out, "wav")
    os.makedirs(raw, exist_ok=True)
    os.makedirs(wav, exist_ok=True)
    meta, speakers = [], set()
    offset = 0
    while len(meta) < want and offset < 2620:
        q = urllib.parse.urlencode({"dataset": "openslr/librispeech_asr", "config": "clean",
                                    "split": "test", "offset": offset, "length": 20})
        rows = json.loads(get(f"{API}?{q}"))["rows"]
        for r in rows:
            row = r["row"]
            words = len(row["text"].split())
            if row["speaker_id"] in speakers or not (8 <= words <= 30):
                continue
            speakers.add(row["speaker_id"])
            cid = f"libri_{row['id']}"
            flac = os.path.join(raw, cid + ".flac")
            with open(flac, "wb") as f:
                f.write(get(row["audio"][0]["src"]))
            to_wav(flac, os.path.join(wav, cid + ".wav"))
            meta.append({"id": cid, "speaker": row["speaker_id"], "ref": row["text"].lower()})
            print(cid, row["text"][:70], flush=True)
            time.sleep(0.3)
            break                       # 同じ範囲からは 1 文だけ(話者を散らす)
        offset += 220
    with open(os.path.join(out, "meta_libri.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    size = sum(os.path.getsize(os.path.join(raw, x)) for x in os.listdir(raw))
    print(f"{len(meta)} clips, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
