"""ローカル版(LLM を使わない)ナビと、ターミナルで話す・中身を確かめる道具。

    python tools/talk_local_chat.py                  # ターミナルで話す(一時フォルダ。終わると消える)
    python tools/talk_local_chat.py --data-dir me    # そのフォルダのナビと話す(記憶が残る)
    python tools/talk_local_chat.py --demo           # 決まった会話・添削・ロールプレイ・読み物・質問箱を流して見せる
    python tools/talk_local_chat.py --stats          # 用意した材料の数(話題・文法の決まり・読み物…)

話している最中のコマンド:
    /ja       直前のナビの発言を日本語に訳す(ローカル版の訳)
    /hint     直前のナビの質問への答え方の例
    /check 文 その英文を文法の決まりで確かめる
    /ask 質問 質問箱に聞く(例: /ask for と to の違いは?)
    /stats    いまの会話の流れ(話題・聞いた質問の数など)
    /quit     終わる

サーバも Claude も使わない。ナビの成長・記憶は本物(talk/navi.py)を使う。
"""

from __future__ import annotations

import argparse
import os
import random
import shutil
import sys
import tempfile
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

DEMO_LINES = [
    "Hi! My name is Ken.",
    "I'm tired today.",
    "I went to Kyoto last weekend.",
    "I ate a lot of sushi there.",
    "My sister live in Osaka.",
    "What about you?",
    "I want go to Hokkaido next year.",
    "What can you do?",
    "Tell me a joke.",
    "Bye!",
]
DEMO_WRITING = "I go to Kyoto last week. My sister like temples. We want visit to Nara next time. It was very fun!"


def make_navi(data_dir: str):
    from talk.config import Config
    from talk.local_llm import LocalLLM
    from talk.navi import TalkNavi

    cfg = Config.load(data_dir)
    cfg.backend = "local"
    cfg.daemon_enabled = False
    return TalkNavi(cfg, llm=LocalLLM())


def say(navi, text: str) -> str:
    """1 往復。ナビの返事(全文)。"""
    out: List[str] = []
    for ev in navi.chat(text):
        if ev.get("type") == "delta":
            out.append(str(ev.get("text", "")))
        elif ev.get("type") == "done":
            return str(ev.get("text") or "".join(out)).strip()
        elif ev.get("type") == "error":
            return "(エラー: " + str(ev.get("message", "")) + ")"
    return "".join(out).strip()


def stats() -> None:
    from talk import grammar, learn_content as lc, local_ja as lj, local_talk as lt, local_teach as lte

    t = lte.stats()
    print("ローカル版の材料")
    print(f"  会話の話題        {len(lt.TOPICS)} 話題 × 質問 {sum(len(x['qs']) for x in lt.TOPICS)} 問")  # type: ignore[arg-type]
    print(f"  気持ちへの返事    {len(lt.FEELINGS)} 語")
    print(f"  ジョーク          {len(lt.JOKES)} 本")
    print(f"  単語の意味        {len(lt.GLOSSARY)} 語")
    print(f"  日本語訳の表      {len(lj.table())} 文")
    print(f"  文法の決まり      {len(grammar.RULES)} 個")
    print(f"  読み物            {t['readings']} 本(書きおろし {t['written']}・場面の会話 {t['readings'] - t['written']})")
    print(f"  質問箱の答え      {t['faq']} 問 + 文法レッスン・単語・言い方")
    print(f"  ロールプレイ      台本 {len(lc.SCENARIOS)} 場面 + よくある流れ {t['generic_scenes']} 種類"
          f"(自由な場面の手がかり {t['free_map']} 組)")
    print(f"  フレーズの教材    {len(lc.DECKS)} 組")


def demo(navi) -> None:
    from talk import grammar, local_talk as lt, local_teach as lte

    print("=== 会話(ローカル版) ===")
    for line in DEMO_LINES:
        print(f"あなた: {line}")
        print(f"ナビ  : {say(navi, line)}")
    print()
    print("=== 英作文の添削 ===")
    print("書いた文:", DEMO_WRITING)
    r = lte.coach("Correct the learner's English writing.", DEMO_WRITING)
    if r:
        print("直した文:", r.corrected_text)
        for c in r.corrections:
            print(f"  ・{c.original} → {c.corrected}({c.explanation})")
        for b in r.better[:2]:
            print(f"  もっと自然に: {b.original} → {b.better}")
        print("  よかったところ:", " / ".join(r.good_points))
        print("  レベルの目安:", r.level)
    print()
    print("=== ロールプレイ(カフェ。学ぶ画面の「自由に答える」と同じ指示) ===")
    from talk import learn as lr, learn_content as lc

    sc = lc.scenario_by_id("cafe")
    system = lr.roleplay_system("Navi", "A2", sc["title"], sc["desc"], sc["role"],
                                [st["task"] for st in sc["steps"] if not st.get("free")])
    msgs: List[dict] = []
    for line in ["", "Can I get a latte, please?", "A medium, please.", "For here, please.", "No, that's all. Thanks.",
                 "By card, please.", "Thank you!"]:
        if line:
            msgs.append({"role": "user", "content": line})
            print(f"あなた: {line}")
        reply = lte.roleplay_reply(system, msgs, random.Random(1))
        msgs.append({"role": "assistant", "content": reply})
        print(f"店員  : {reply}")
        if "[END]" in reply:
            break
    print()
    print("=== 読み物 ===")
    rd = lte.reading("A2", "story", "猫", rng=random.Random(2))
    print(rd.title)
    for en, ja in list(zip(rd.sentences, rd.translations))[:3]:
        print(f"  {en}  ({ja})")
    print(f"  …全 {len(rd.sentences)} 文・内容の質問 {len(rd.questions)} 問")
    print()
    print("=== 質問箱 ===")
    for q in ("for と to の違いは?", "「お腹すいた」は英語で?", "What does 'hang in there' mean?"):
        a = lte.ask(q, "")
        print(f"Q: {q}")
        print(f"A: {a.answer[:120]}")
    print()
    print("=== 文法の決まり ===")
    for s in ("I want go to Hokkaido.", "Do you know where is the station?", "I've been to Kyoto last year."):
        print(f"  {s} → {grammar.fix(s)}")
    print()
    print("=== 答え方のヒント ===")
    for h in lt.answer_hints("What did you do last weekend?")[:3]:
        print(f"  {h['en']}  ({h['ja']})")


def chat(navi) -> None:
    from talk import grammar, local_ja as lj, local_talk as lt, local_teach as lte

    print("ローカル版のナビと話します(Claude を使いません)。/quit で終わります。/ja /hint /check /ask /stats も使えます。")
    last = ""
    while True:
        try:
            text = input("あなた: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text in ("/quit", "/exit", "/q"):
            break
        if text == "/ja":
            print("  訳:", lj.translate(last) or "(訳せませんでした)")
            continue
        if text == "/hint":
            hints = lt.answer_hints(last)
            for h in hints[:3]:
                print(f"  💡 {h['en']}  ({h['ja']})")
            if not hints:
                print("  (直前のナビの発言に質問がありません)")
            continue
        if text.startswith("/check"):
            found = grammar.check(text[6:].strip(), limit=5)
            for c in found:
                print(f"  ・{c['original']} → {c['corrected']}({c['explanation']})")
            if not found:
                print("  決まりで見つかる間違いはありません。")
            continue
        if text.startswith("/ask"):
            a = lte.ask(text[4:].strip(), "")
            print("  " + a.answer)
            for en, ja in [(e.en, e.ja) for e in a.examples][:2]:
                print(f"    {en}  ({ja})")
            continue
        if text == "/stats":
            print("  ", navi.llm.stats())
            continue
        last = say(navi, text)
        print(f"ナビ  : {last}")
    navi.save_all() if hasattr(navi, "save_all") else navi.save()


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description="ローカル版のナビと、ターミナルで話す")
    ap.add_argument("--data-dir", default="", help="ナビのフォルダ(空なら一時フォルダ)")
    ap.add_argument("--demo", action="store_true", help="決まった会話・添削・ロールプレイ・読み物・質問箱を流す")
    ap.add_argument("--stats", action="store_true", help="用意した材料の数を出す")
    args = ap.parse_args(argv)
    if args.stats:
        stats()
        return
    tmp = "" if args.data_dir else tempfile.mkdtemp(prefix="navi_local_")
    try:
        navi = make_navi(args.data_dir or tmp)
        if args.demo:
            demo(navi)
        else:
            chat(navi)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
