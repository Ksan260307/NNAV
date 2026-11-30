"""同じ音声を Whisper (faster-whisper, CPU) で書き起こし、Chrome と比べる材料を作る。

    python tools/asr_eval/whisper_asr.py <結果 jsonl> <wav フォルダ>... [--model base.en] [--hint "Kyohei"]

--hint を付けると、聞き取りの辞書の言葉を initial_prompt として先に教える(固有名詞が強くなる)。
1 クリップ 1 行で {id, text, sec(処理時間), dur(音声の長さ)} を書き出す。
"""

from __future__ import annotations

import argparse
import json
import os
import time
import wave


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--model", default="base.en")
    ap.add_argument("--hint", default="")
    ap.add_argument("--beam", type=int, default=1)
    ap.add_argument("--only", default="")
    a = ap.parse_args()

    from faster_whisper import WhisperModel

    t = time.time()
    model = WhisperModel(a.model, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    print(f"model {a.model} loaded in {time.time() - t:.1f}s", flush=True)
    prompt = (f"My name is {a.hint.split(',')[0].strip()}. Words: {a.hint}." if a.hint else None)
    with open(a.out, "w", encoding="utf-8") as f:
        for d in a.dirs:
            for name in sorted(os.listdir(d)):
                if not name.endswith(".wav") or a.only not in name:
                    continue
                path = os.path.join(d, name)
                with wave.open(path, "rb") as w:
                    dur = w.getnframes() / w.getframerate()
                t = time.time()
                segs, _ = model.transcribe(path, language="en", beam_size=a.beam, initial_prompt=prompt,
                                           condition_on_previous_text=False, vad_filter=True)
                text = " ".join(s.text.strip() for s in segs)
                sec = time.time() - t
                f.write(json.dumps({"id": name[:-4], "text": text, "sec": round(sec, 2),
                                    "dur": round(dur, 2)}, ensure_ascii=False) + "\n")
                f.flush()
                print(f"{name[:-4]} ({sec:.1f}s / {dur:.1f}s): {text[:80]}", flush=True)


if __name__ == "__main__":
    main()
