"""Claude を呼ばないフェイク。自己診断と `--mock` での画面確認に使う。

LLM と同じメソッドを持ち、決まった返事と振り返りを返す。API キーも料金も不要。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, Optional

from .llm import (AskAnswer, AskExample, CoachFix, CoachResult, CoachTip, Correction, DebriefResult, DrillItem,
                  DrillSet, FactItem, FactRef, Gloss, Misheard, NaviStimulus, ReadingPassage, ReadingQuestion, Reflection,
                  RetellResult, SleepResult)


def _listed(transcript: str, head: str) -> List[str]:
    """振り返りの文にある「見出し (for ...): a; b」の一覧。"""
    m = re.search(re.escape(head) + r"[^:]*: (.+)", transcript)
    return [x.strip() for x in m.group(1).split(";") if x.strip()] if m else []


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
        forget = [FactRef(subject="user", key="likes", value=m.group(1))
                  for m in re.finditer(r"i don't like (\w+) anymore", user, re.I)]
        followups = [m.group(0) for m in re.finditer(
            r"\b(?:exam|interview|trip|test|party)\b[^.!?]*?\b(?:tomorrow|next week|on \w+day)\b", user, re.I)]
        taught = re.findall(r'useful phrase: "([^"]+)"', transcript.rsplit("\nnavi:", 1)[-1])
        traits = re.findall(r"I (?:really )?(love|hate) ([a-z ]+?)[.!]", transcript.rsplit("\nnavi:", 1)[-1])
        m = re.search(r"\bmy (\w+) is in (?:the )?hospital\b", user, re.I)
        if m:                                          # デリケートな話
            facts.append(FactItem(subject="user", key=f"{m.group(1).lower()}_health", value="in the hospital",
                                  single_valued=True, sensitive=True))
        watch = _listed(transcript, "Mistake patterns to watch")
        correct = []
        if "third-person -s" in watch and re.search(r"\b(he|she) (goes|likes|plays)\b", user, re.I) and not corrections:
            correct.append("third-person -s")
        if "past tense" in watch and re.search(r"\b(went|played|watched|ate)\b", user, re.I):
            correct.append("past tense")
        plans = _listed(transcript, "Things the Navi planned to ask about")
        done = plans[:1] if plans and re.search(r"\b(went well|it was (?:great|good|fine|bad)|i passed)\b", user, re.I) else []
        topic = next((t for t in ("soccer", "jazz", "music", "work", "cooking", "movie", "exam") if t in low), "")
        moment = f"We made a promise: {user.strip()[:80]}" if "promise" in low else ""
        return Reflection(facts=facts, corrections=corrections, good_expressions=[],
                          taught_expressions=taught,
                          navi_traits=["curious about people"] + [f"{v}s {o}" for v, o in traits],
                          estimated_level="A2", user_sentiment=0.4, new_topic=bool(facts),
                          misheard=misheard, navi_stimulus=stim, forget=forget, followups=followups,
                          correct_uses=correct, followups_done=done, topic=topic, moment=moment)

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

    def structured(self, system: str, text: str, schema: Any) -> Any:
        """AI 先生のフェイク: 形ごとに決まった答え。添削は決まり(grammar.py)で。"""
        from . import grammar

        self.calls.append("structured:" + schema.__name__)
        self.last_structured = (system, text, schema.__name__)
        learner = " ".join(ln.split(":", 1)[1] for ln in text.splitlines() if ln.lower().startswith(("learner:", "operator:")))
        fixes = [CoachFix(original=c["original"], corrected=c["corrected"], explanation=c["explanation"])
                 for c in grammar.check(learner or text, limit=6)]
        if schema is ReadingPassage:
            return ReadingPassage(
                title="Mika's Rainy Saturday",
                sentences=["Mika wanted to go hiking on Saturday.", "But it rained all morning.",
                           "So she stayed home and baked cookies.", "In the evening, she shared them with her neighbor."],
                translations=["ミカは土曜日にハイキングに行きたかった。", "でも午前中ずっと雨だった。",
                              "それで家にいてクッキーを焼いた。", "夕方、近所の人にクッキーを分けた。"],
                glossary=[Gloss(word="baked", meaning="焼いた"), Gloss(word="neighbor", meaning="近所の人")],
                questions=[ReadingQuestion(question="Why did Mika stay home?", options=["It rained.", "She was sick.",
                                                                                       "She was busy."],
                                           answer=0, explanation="2 文目に雨だったとあります。"),
                           ReadingQuestion(question="What did she make?", options=["Bread", "Cookies", "Soup"], answer=1,
                                           explanation="3 文目にクッキーを焼いたとあります。")],
                key_points=["Mika wanted to go hiking", "it rained", "she baked cookies", "she shared them"],
                used_targets=[])
        if schema is RetellResult:
            points = [ln[2:].strip() for ln in text.split("Key points:", 1)[-1].splitlines() if ln.startswith("- ")]
            said = text.split("Retelling:", 1)[-1].lower()
            covered = [p for p in points if any(w in said for w in p.lower().split() if len(w) > 3)]
            return RetellResult(covered=covered, missed=[p for p in points if p not in covered], corrections=fixes,
                                model="Mika wanted to go hiking, but it rained. She baked cookies at home.",
                                comment="よく話せました。抜けたところも入れて、もう一度言ってみましょう。")
        if schema is DrillSet:
            return DrillSet(title="三人称単数の -s", items=[
                DrillItem(type="choice", ja="姉は毎朝走ります。", question="My sister ___ every morning.",
                          options=["run", "runs", "running"], answer="runs", alts=[], explanation="主語が 1 人なので -s。"),
                DrillItem(type="fix", ja="彼は大阪に住んでいます。", question="He live in Osaka.", options=[],
                          answer="He lives in Osaka.", alts=[], explanation="he のときは lives。"),
                DrillItem(type="speak", ja="父は野球が好きです。", question="", options=[],
                          answer="My father likes baseball.", alts=["My dad likes baseball."], explanation="likes に -s。"),
                DrillItem(type="order", ja="彼女は毎日英語を勉強します。", question="", options=[],
                          answer="She studies English every day.", alts=[], explanation="study → studies。"),
            ])
        if schema is AskAnswer:
            return AskAnswer(answer="look は「目を向ける」、see は「自然に見える」、watch は「動くものをじっと見る」です。",
                             examples=[AskExample(en="Look at this picture.", ja="この写真を見て。"),
                                       AskExample(en="I watched a movie last night.", ja="昨夜、映画を見ました。")],
                             phrases=[AskExample(en="Look at this.", ja="これを見て。")],
                             followups=["hear と listen の違いは?", "notice はどう使う?"])
        if schema is DebriefResult:
            return DebriefResult(summary="週末のことと好きな食べ物について話しました。",
                                 strengths=["質問にすぐ答えられました。", "自分から質問を返せました。"],
                                 corrections=fixes[:5],
                                 upgrades=[CoachTip(original="It was very fun.", better="It was a lot of fun.",
                                                    explanation="fun には very より a lot of が自然です。")],
                                 useful=[AskExample(en="I'm into cooking these days.", ja="最近、料理にはまっています。")],
                                 next_goal="次は、自分から 1 つ質問してみましょう。", level="A2")
        return None

    def sleep(self, system: str, material: str) -> Optional[SleepResult]:
        self.calls.append("sleep")
        return SleepResult(episode_summary="We chatted and I learned more about my operator.",
                           self_description="I am a curious young Navi who loves hearing "
                                            "about my operator's day.",
                           traits=["curious", "cheerful"], topics=["daily life"], followups=[],
                           growth_note="Today I learned to listen a little more patiently.",
                           dream="I dreamed that we walked through a library full of talking books.")

    def translate(self, text: str) -> str:
        self.calls.append("translate")
        return f"(和訳) {text}"
