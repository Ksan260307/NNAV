"""Claude を呼ばないフェイク。自己診断と `--mock` での画面確認に使う。

LLM と同じメソッドを持ち、決まった返事と振り返りを返す。API キーも料金も不要。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, Optional

from .llm import CoachFix, CoachResult, Correction, FactItem, Misheard, NaviStimulus, Reflection, SleepResult


class FakeLLM:
    def __init__(self) -> None:
        self.calls: List[str] = []
        self.last_system: List[Dict[str, Any]] = []
        self.last_messages: List[Dict[str, Any]] = []

    def stream_reply(self, system, messages) -> Iterator[str]:
        self.calls.append("reply")
        self.last_system, self.last_messages = system, messages
        user = str(messages[-1]["content"]) if messages else ""
        if user.startswith("[app note"):
            reply = "Hey, are you still there? I was just thinking about our last chat."
        else:
            m = re.search(r"my name is (\w+)", user, re.I)
            if m:
                reply = f"Nice to meet you, {m.group(1)}! What do you like to do for fun?"
            else:
                reply = "That sounds interesting. Can you tell me a little more about it?"
        for word in reply.split(" "):
            yield word + " "

    def reflect(self, system: str, transcript: str) -> Optional[Reflection]:
        self.calls.append("reflect")
        user = transcript.rsplit("operator: ", 1)[-1].split("\nnavi:", 1)[0]
        facts, corrections = [], []
        m = re.search(r"my name is (\w+)", user, re.I)
        if m:
            facts.append(FactItem(subject="user", key="name", value=m.group(1),
                                  single_valued=True))
        m = re.search(r"i like (\w+)", user, re.I)
        if m:
            facts.append(FactItem(subject="user", key="likes", value=m.group(1),
                                  single_valued=False))
        m = re.search(r"\b(he|she) (go|like|play)\b", user, re.I)
        if m:
            verb = {"go": "goes", "like": "likes", "play": "plays"}[m.group(2).lower()]
            corrections.append(Correction(original=m.group(0),
                                          corrected=f"{m.group(1)} {verb}",
                                          pattern="third-person -s",
                                          explanation="三人称単数の主語には動詞に -s を付けます。"))
        low = user.lower()
        stim = NaviStimulus(
            joy=-0.8 if "boring" in low else 0.8 if ("fun" in low or "!" in user) else 0.1,
            evaluation=1.6 if ("wrong" in low or "stupid" in low) else 0.2,
            meta=1.2 if "yourself" in low else 0.1,
            social_pressure=1.8 if "stupid" in low else 0.0,
            noise=1.6 if "#" in user else 0.0,
            confidence=0.6, disengaged=low.strip(" .") in ("ok", "yes", "no", "hmm"),
            evidence=[user[:40]])
        misheard = []
        known = re.search(r"operator's name is (\w+)", system)
        said = re.search(r"my name is (\w+)", user, re.I)
        if known and said and said.group(1).lower() != known.group(1).lower():
            misheard.append(Misheard(heard=said.group(1), meant=known.group(1)))
            facts = [f for f in facts if f.key != "name"]
        return Reflection(facts=facts, corrections=corrections, good_expressions=[],
                          taught_expressions=[], navi_traits=["curious about people"],
                          estimated_level="A2", user_sentiment=0.4, new_topic=bool(facts),
                          misheard=misheard, navi_stimulus=stim)

    def coach(self, system: str, text: str) -> Optional[CoachResult]:
        """添削のフェイク: 決まり(grammar.py)で見つけた間違いと、決まったひとこと。"""
        from . import grammar

        self.calls.append("coach")
        self.last_coach = (system, text)
        found = grammar.check(text, limit=8)
        return CoachResult(corrected_text=grammar.fix(text) if found else "",
                           corrections=[CoachFix(original=c["original"], corrected=c["corrected"],
                                                 explanation=c["explanation"]) for c in found],
                           better=[], good_points=["最後まで英語で書けました。"],
                           comment="Thanks for sharing! I enjoyed reading it.", level="A2")

    def sleep(self, system: str, material: str) -> Optional[SleepResult]:
        self.calls.append("sleep")
        return SleepResult(episode_summary="We chatted and I learned more about my operator.",
                           self_description="I am a curious young Navi who loves hearing "
                                            "about my operator's day.",
                           traits=["curious", "cheerful"])

    def translate(self, text: str) -> str:
        self.calls.append("translate")
        return f"(和訳) {text}"
