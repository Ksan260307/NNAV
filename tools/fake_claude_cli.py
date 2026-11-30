"""`claude -p` の出力形式を真似るフェイク CLI(自己診断用)。

環境変数 FAKE_CLAUDE_MODE で振る舞いを変える: ok / not_logged_in
受け取った引数と標準入力は FAKE_CLAUDE_LOG に追記する。
"""

import json
import os
import sys


def main() -> None:
    args = sys.argv[1:]
    prompt = sys.stdin.read()
    log = os.environ.get("FAKE_CLAUDE_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"args": args, "prompt": prompt,
                                "has_key": "ANTHROPIC_API_KEY" in os.environ}) + "\n")
    sysfile = args[args.index("--system-prompt-file") + 1]
    with open(sysfile, encoding="utf-8") as f:
        system = f.read()
    fmt = args[args.index("--output-format") + 1]
    out = sys.stdout

    if os.environ.get("FAKE_CLAUDE_MODE") == "not_logged_in":
        out.write(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                              "result": "Not logged in · Please run /login"}) + "\n")
        return

    if fmt == "stream-json":
        out.write(json.dumps({"type": "system", "subtype": "init"}) + "\n")
        for piece in ["Hello ", "there! ", "How are ", "you?"]:
            out.write(json.dumps({"type": "stream_event", "event": {
                "type": "content_block_delta", "index": 0,
                "delta": {"type": "text_delta", "text": piece}}}) + "\n")
            out.flush()
        out.write(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                              "result": "Hello there! How are you?"}) + "\n")
        return

    if "--json-schema" in args:
        schema = json.loads(args[args.index("--json-schema") + 1])
        props = schema.get("properties", {})
        if "corrections" in props:
            data = {"facts": [{"subject": "user", "key": "name", "value": "Kei",
                               "single_valued": True}],
                    "corrections": [], "good_expressions": [], "taught_expressions": [],
                    "navi_traits": [], "estimated_level": "B1", "user_sentiment": 0.2,
                    "new_topic": True, "misheard": [],
                    "navi_stimulus": {"joy": 0.5, "evaluation": 0.2, "meta": 0.1,
                                      "social_pressure": 0.0, "noise": 0.0, "confidence": 0.6,
                                      "disengaged": False, "evidence": ["Hi"]}}
        else:
            data = {"episode_summary": "We talked.", "self_description": "I am Navi.",
                    "traits": ["kind"]}
        out.write(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                              "result": "", "structured_output": data}) + "\n")
        return

    out.write(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                          "result": "こんにちは" if "Japanese" in system else "ok"}) + "\n")


if __name__ == "__main__":
    main()
