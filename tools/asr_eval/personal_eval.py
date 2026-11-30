"""あなた自身の声で、聞き取りの正確さを測る(設定画面の「聞き取りの記録」を使う)。

    python tools/asr_eval/personal_eval.py [talk_data] [--rerun legacy,new] [--model small.en]

  1. 設定画面で「聞き取りの記録」を ON にして、ふだんどおり声で話す
  2. 会話画面の「🎧 直す」か、設定画面の記録の一覧で「本当に言った文」を入れる
  3. これを実行すると、正しい文が付いた記録で、Whisper・Chrome・辞書で直したあとの単語誤り率を出す
     --rerun を付けると、残した録音を今の設定(や以前の設定)で書き起こし直して比べる

録音は talk_data/hearing_log/ にあり、この PC から外へは出ない。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from talk import hearing  # noqa: E402
from talk.config import Config  # noqa: E402
from talk.hearlog import HearingLog  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="?", default="talk_data")
    ap.add_argument("--rerun", default="", help="書き起こし直す設定(bench.py の --config と同じ名前。カンマ区切り)")
    ap.add_argument("--model", default="")
    a = ap.parse_args()

    cfg = Config.load(a.data)
    log = HearingLog(os.path.join(a.data, "hearing_log"), cfg.hearing_log_max)
    items = [it for it in (log.get(i) for i in log.ids()) if it and it.get("ref")]
    print(f"記録 {len(log.ids())} 件のうち、正しい文が付いたもの {len(items)} 件")
    if not items:
        print("会話画面の「🎧 直す」か、設定画面の記録の一覧で、本当に言った文を入れてください。")
        return

    def score(key_or_texts) -> str:
        e = n = 0
        for it in items:
            hyp = key_or_texts[it["id"]] if isinstance(key_or_texts, dict) else it.get(key_or_texts, "")
            if hyp is None:
                continue
            ee, nn = hearing.word_errors(it["ref"], hyp)
            e += ee
            n += nn
        return f"{100 * e / n:.1f}%" if n else "-"

    print(f"  Whisper(記録したときの設定): {score('whisper')}")
    print(f"  Chrome:                        {score('chrome')}")
    print(f"  辞書で直したあと(送った文):     {score('final')}")

    if a.rerun:
        from bench import CONFIGS, NAVI  # noqa: E402

        from talk.persona import Profile
        from talk.stt import WhisperSTT, decode

        prof = Profile.from_dict(json.load(open(os.path.join(a.data, "profile.json"), encoding="utf-8"))
                                 if os.path.exists(os.path.join(a.data, "profile.json")) else {})
        stt = WhisperSTT(a.model or cfg.whisper_model)
        stt.start_loading(log=lambda s: None)
        while stt.loading or not (stt.ready or stt.error):
            time.sleep(0.2)
        if stt.error:
            raise SystemExit(stt.error)
        words = [prof.user_nickname] + [e["word"] for e in prof.vocab]
        for name in a.rerun.split(","):
            opts = CONFIGS[name]
            out = {}
            secs = []
            for it in items:
                path = log.audio_path(it["id"])
                if not path:
                    out[it["id"]] = None
                    continue
                audio = decode(open(path, "rb").read())
                t = time.time()
                w = ([prof.name or NAVI] + [x for x in words if x]) if opts.prompt == "legacy" else [x for x in words if x]
                r = stt.transcribe_array(audio, user_name=prof.user_name, navi_name=prof.name or NAVI,
                                         words=w, context=it.get("context", ""), options=opts)
                secs.append(time.time() - t)
                out[it["id"]] = r["text"]
            avg = sum(secs) / len(secs) if secs else 0
            print(f"  書き起こし直し [{stt.model_name}:{name}]: {score(out)}(平均 {avg:.2f} 秒)")


if __name__ == "__main__":
    main()
