"""アプリと同じ書き起こし (talk/stt.py) を、評価用の音声と条件でまとめて走らせる。

    python -I tools/asr_eval/bench.py <データフォルダ> <結果 jsonl> --config new [--model small.en]
        [--conds clean,quiet,...] [--sets conv,tts,libri,nonspeech,ja] [--voices haruka,ichiro]

<データフォルダ>/cond/<条件>/<id>.wav(augment.py で作る)を、--config の設定で書き起こし、
1 クリップ 1 行で {id, cond, set, text, ref, sec, dur, ...} を書く。途中で止めても、続きから再開できる。

あなたの名前 Kyohei・ナビの名前 Navi・聞き取りの辞書 Takumi / Shibuya / Hokkaido / Osaka を設定した状態を想定する。
会話文(conv)には「直前のナビの発言」があり、context を使う設定ではそれも Whisper に渡す。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

import numpy as np  # noqa: E402

from talk.stt import LEGACY, HearOptions, WhisperSTT, with_changes  # noqa: E402

USER, NAVI = "Kyohei", "Navi"
VOCAB = ["Takumi", "Shibuya", "Hokkaido", "Osaka"]

NEW = HearOptions()
CONFIGS = {
    "legacy": LEGACY,                                        # 2026-11-30 時点のアプリ
    "new": NEW,                                              # 改善後の既定
    "new_noctx": with_changes(NEW, context=False),
    "new_noprep": with_changes(NEW, highpass=False, normalize=False),
    "new_nofilter": with_changes(NEW, filter=False),
    "new_legacyprompt": with_changes(NEW, prompt="legacy", context=False),
    "new_noprompt": with_changes(NEW, prompt="none", context=False),
    "new_hot": with_changes(NEW, hotwords=True),
    "new_beam5": with_changes(NEW, beam_size=5),
    "new_beam1": with_changes(NEW, beam_size=1),
    "new_vad35": with_changes(NEW, vad_threshold=0.35),
    "new_novad": with_changes(NEW, vad=False),
    "new_ts": with_changes(NEW, without_timestamps=False),
    "new_temp0": with_changes(NEW, temperatures=(0.0,)),
    "new_temp2": with_changes(NEW, temperatures=(0.0, 0.4)),
    "new_tempfull": with_changes(NEW, temperatures=(0.0, 0.2, 0.4, 0.6, 0.8, 1.0)),
    "new_cap": with_changes(NEW, max_tokens_per_sec=6.0),
}


def read(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return x.astype(np.float32) / 32768.0


def load_meta(data: str) -> dict:
    meta = {}
    for rel, kind in (("conv/meta_conv.json", "conv"), ("conv/meta_ja.json", "ja"),
                      ("tts/meta_tts.json", "tts"), ("libri/meta_libri.json", "libri")):
        p = os.path.join(data, rel)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8-sig") as f:
            items = json.load(f)
        for m in items if isinstance(items, list) else [items]:
            m["set"] = kind
            meta[m["id"]] = m
    for name in os.listdir(os.path.join(data, "cond", "nonspeech")):
        cid = name[:-4]
        meta[cid] = {"id": cid, "set": "nonspeech", "ref": "", "voice": "-"}
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("out")
    ap.add_argument("--config", default="new", choices=sorted(CONFIGS))
    ap.add_argument("--model", default="small.en")
    ap.add_argument("--conds", default="clean")
    ap.add_argument("--sets", default="conv,tts,libri,nonspeech")
    ap.add_argument("--voices", default="")
    ap.add_argument("--no-context", action="store_true", help="ナビの直前の発言を渡さない")
    a = ap.parse_args()

    opts = CONFIGS[a.config]
    meta = load_meta(a.data)
    sets = set(a.sets.split(","))
    voices = set(a.voices.split(",")) if a.voices else None
    done = set()
    if os.path.exists(a.out):
        with open(a.out, encoding="utf-8") as f:
            done = {(r["cond"], r["id"]) for r in map(json.loads, filter(str.strip, f))}

    stt = WhisperSTT(a.model, options=opts)
    t0 = time.time()
    stt.start_loading(log=lambda s: None)
    while stt.loading or not (stt.ready or stt.error):
        time.sleep(0.2)
    if stt.error:
        raise SystemExit(stt.error)
    print(f"model {a.model} ready in {time.time() - t0:.1f}s (warmup {stt.warmup_sec}s), config {a.config}",
          flush=True)

    jobs = []
    for cond in a.conds.split(","):
        conds_dir = os.path.join(a.data, "cond", "nonspeech" if cond == "nonspeech" else cond)
        for cid, m in sorted(meta.items()):
            if m["set"] not in sets or (voices and m["set"] in ("conv", "ja") and m["voice"] not in voices):
                continue
            if (m["set"] == "nonspeech") != (cond == "nonspeech") or (m["set"] == "ja" and cond != "clean"):
                continue
            path = os.path.join(conds_dir, cid + ".wav")
            if os.path.exists(path) and (cond, cid) not in done:
                jobs.append((cond, cid, m, path))
    print(f"{len(jobs)} clips to do", flush=True)
    with open(a.out, "a", encoding="utf-8") as f:
        for i, (cond, cid, m, path) in enumerate(jobs, 1):
            ctx = "" if a.no_context else m.get("context", "")
            words = ([NAVI] + VOCAB) if opts.prompt == "legacy" else VOCAB
            t = time.time()
            r = stt.transcribe_array(read(path), user_name=USER, navi_name=NAVI, words=words, context=ctx)
            sec = time.time() - t
            row = {"id": cid, "cond": cond, "set": m["set"], "voice": m.get("voice", "-"),
                   "tags": m.get("tags", []), "ref": m["ref"], "text": r["text"], "sec": round(sec, 2),
                   "dur": r["dur"], "avg_logprob": r.get("avg_logprob"), "no_speech_prob": r.get("no_speech_prob"),
                   "dropped": r.get("dropped", []), "skipped": r.get("skipped", ""), "audio": r.get("audio", {}),
                   "segments": r.get("segments", []), "prompt": r.get("prompt"), "context": ctx,
                   "config": a.config, "model": a.model}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            if i % 20 == 0 or i == len(jobs):
                print(f"{i}/{len(jobs)} {cond} {cid} ({sec:.1f}s): {r['text'][:60]}", flush=True)


if __name__ == "__main__":
    main()
