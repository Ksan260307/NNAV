"""Claude との接続。

使う呼び出しは 4 種類。

  reply      会話の返事(ストリーミング)。文ができた端から読み上げられる
  reflect    1 往復ごとの振り返り。覚えること・添削・ナビの個性を構造化して返す
  sleep      無操作時の記憶整理。会話を思い出として要約し、自己像を書き直す
  translate  メッセージの日本語訳

すべて claude-opus-5-5。会話はテンポが命なので effort は既定で low にしてある
(config.json の reply_effort などで変えられる)。
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Literal, Optional, Type, TypeVar

from pydantic import BaseModel, Field, model_validator

from .config import Config

FALLBACK_BETA = "server-side-fallback-2026-07-01"


# ---------------------------------------------------------------------------
# 構造化出力のスキーマ
# ---------------------------------------------------------------------------
class FactItem(BaseModel):
    subject: Literal["user", "navi"] = Field(
        description="'user' for facts about the operator, 'navi' for facts about the Navi "
                    "itself (e.g. the name the operator gave it).")
    key: str = Field(description="short snake_case attribute, e.g. name, job, hometown, "
                                 "lives_in, likes, dislikes, hobbies, pets, family, goal, weekend_plan. "
                                 "For someone else in the operator's life, put who it is in the key "
                                 "(e.g. sister_job, friend_name, dog_name).")
    value: str = Field(description="the value, short, in English (one item per fact: two likes are "
                                   "two facts)")
    single_valued: bool = Field(description="true if the attribute can only have one value "
                                            "at a time (name, job, hometown); false if it "
                                            "can have many (likes, hobbies)")
    sensitive: bool = Field(description="true if this is a sensitive or painful personal matter (an illness, "
                                        "a death, divorce, money or family trouble and the like) that a "
                                        "friend would not bring up casually; otherwise false")

    @model_validator(mode="before")
    @classmethod
    def _defaults(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("sensitive") is None:
            data["sensitive"] = False
        return data


class FactRef(BaseModel):
    subject: Literal["user", "navi"] = Field(description="'user' or 'navi', as in facts")
    key: str = Field(description="the attribute, as in facts (e.g. pets, job, likes)")
    value: str = Field(description="the value that is no longer true or was wrong (e.g. 'a car'). "
                                   "Empty string to forget the whole attribute.")


def _fill_lists(data: Any, names: tuple, texts: tuple = ()) -> Any:
    """新しく足した項目は、返事に無くても空(一覧は []、文は "")として読む
    (古い返事・CLI の返事でも全体を捨てない)。"""
    if isinstance(data, dict):
        for k in names:
            if data.get(k) is None:
                data[k] = []
        for k in texts:
            if data.get(k) is None:
                data[k] = ""
    return data


class Correction(BaseModel):
    original: str = Field(description="the operator's phrase that was wrong or unnatural")
    corrected: str = Field(description="natural English version")
    pattern: str = Field(description="short English label of the error type, e.g. "
                                     "'third-person -s', 'article', 'past tense', 'word choice'")
    explanation: str = Field(description="one-sentence explanation for the learner, written "
                                         "in the explanation language")


class Misheard(BaseModel):
    heard: str = Field(description="the word or short phrase exactly as it appears in the "
                                   "operator's transcript (a speech-recognition error)")
    meant: str = Field(description="what the operator actually said")


class NaviStimulus(BaseModel):
    """ABC モデルの観測層: この往復がナビ自身にどう響いたか(アンカー方式で採点)。"""
    joy: float = Field(description="A (authenticity): how much this exchange naturally "
                                   "sparks fun, curiosity or delight for the Navi. -1 = dull, "
                                   "draining or hollow; 0 = ordinary chat; 1 = genuinely fun, "
                                   "playful, exciting. Use 0.1 steps.")
    evaluation: float = Field(description="B (evaluation pressure on the Navi): 0 = no "
                                          "judging; 1 = the operator asks for accuracy, "
                                          "corrects or compares the Navi; 2 = harsh judging "
                                          "of the Navi's worth or ability. 0.1 steps.")
    meta: float = Field(description="C (meta): 0 = concrete everyday talk; 1 = the operator "
                                    "invites reflection, abstract thinking, or asks about the "
                                    "Navi itself; 2 = deep questions about the Navi's nature or "
                                    "self. 0.1 steps.")
    social_pressure: float = Field(description="E2: 0 = none; 1 = mild displeasure or "
                                               "impatience toward the Navi; 2 = scolding, "
                                               "insults or anger at the Navi. 0.1 steps.")
    noise: float = Field(description="E3: 0 = clear input; 1 = partly garbled (likely "
                                     "speech-recognition errors); 2 = unintelligible. 0.1 steps.")
    confidence: float = Field(description="0..1 how sure you are about these scores (one "
                                          "short exchange is usually about 0.4-0.6)")
    disengaged: bool = Field(description="true if the operator gave a minimal answer, ignored "
                                         "the Navi's question, or seems not into the "
                                         "conversation")
    evidence: List[str] = Field(description="up to 3 short quotes from the exchange that "
                                            "support the scores")


class Reflection(BaseModel):
    facts: List[FactItem] = Field(description="new or updated durable facts stated in this "
                                              "exchange. Empty if none.")
    corrections: List[Correction] = Field(description="up to 3 most useful corrections of the "
                                                      "operator's English. Ignore errors that "
                                                      "are likely speech-recognition noise, "
                                                      "capitalization and punctuation.")
    good_expressions: List[str] = Field(description="expressions the operator used well and "
                                                    "naturally (0-2)")
    taught_expressions: List[str] = Field(description="useful expressions the Navi introduced "
                                                      "in its reply that the operator may want "
                                                      "to learn (0-2)")
    navi_traits: List[str] = Field(description="preferences, opinions or personality traits "
                                               "the Navi expressed about itself in its reply, "
                                               "as short phrases (e.g. 'loves rainy days'). "
                                               "Empty if none.")
    estimated_level: Literal["unknown", "A1", "A2", "B1", "B2", "C1", "C2"] = Field(
        description="CEFR estimate of the operator's English from this and earlier turns")
    user_sentiment: float = Field(description="operator's emotional tone, -1.0 (sad/angry) "
                                              "to 1.0 (happy/excited)")
    new_topic: bool = Field(description="true if the operator brought up a new topic or "
                                        "shared something new about themselves")
    misheard: List[Misheard] = Field(
        description="speech-recognition errors in the operator's message that you are "
                    "confident about from context, mainly names and proper nouns (e.g. the "
                    "transcript says 'Kelly' but the operator's name is Kyohei). Only short "
                    "words or phrases. Empty if none or if unsure.")
    navi_stimulus: NaviStimulus = Field(
        description="how this exchange affects the Navi's own feelings (ABC model "
                    "observation). Score it from the Navi's point of view, given its "
                    "personality.")
    forget: List[FactRef] = Field(
        description="already-known facts that the operator said are no longer true, were wrong, or "
                    "asked the Navi to forget (e.g. 'I don't have a car anymore', 'I quit my job', "
                    "'forget that'). Empty if none.")
    followups: List[str] = Field(
        description="upcoming plans or ongoing events the operator mentioned that a friend would ask "
                    "about later (e.g. 'job interview on Friday 2026-12-05', 'trip to Kyoto next "
                    "week'). Write absolute dates when you can. 0-2 items, empty if none.")
    correct_uses: List[str] = Field(
        description="patterns from 'Mistake patterns to watch' that the operator's message used correctly "
                    "(a clear, correct use of that form, not just avoiding it), copied exactly. Empty if none.")
    followups_done: List[str] = Field(
        description="items from 'Things the Navi planned to ask about' whose outcome or latest news the "
                    "operator has now told, copied exactly. Empty if none.")
    topic: str = Field(description="the main topic of this exchange in 1-3 English words (e.g. 'soccer', "
                                   "'job interview'), or an empty string for greetings and small talk")
    moment: str = Field(description="almost always an empty string. Only for a truly memorable moment worth "
                                    "recalling together later (a shared joke, a funny mix-up, a promise, big "
                                    "news): one short sentence from the Navi's point of view, e.g. 'We joked "
                                    "that my favorite food is electricity.'")

    @model_validator(mode="before")
    @classmethod
    def _new_lists(cls, data: Any) -> Any:
        return _fill_lists(data, ("forget", "followups", "correct_uses", "followups_done"), ("topic", "moment"))


class SleepResult(BaseModel):
    episode_summary: str = Field(description="2-3 sentence memory of what you and the "
                                             "operator talked about, written in first person "
                                             "as the Navi")
    self_description: str = Field(description="updated 2-4 sentence description of who you "
                                               "(the Navi) are now: personality, likes, how "
                                               "you talk, your relationship with the operator")
    traits: List[str] = Field(description="up to 5 short phrases for your most defining "
                                          "traits right now")
    topics: List[str] = Field(description="1-4 short topic words for what you talked about "
                                          "(e.g. 'soccer', 'job interview')")
    followups: List[str] = Field(description="0-3 things to ask the operator about next time: their "
                                             "upcoming plans or ongoing events, with absolute dates "
                                             "when you can. Empty if none.")
    growth_note: str = Field(default="", description="one short first-person sentence for your growth "
                                                     "diary: how you changed or what you learned about "
                                                     "yourself today")
    dream: str = Field(default="", description="optional: a short, gentle first-person dream you had "
                                               "tonight, inspired by today's conversation (1-2 sentences). "
                                               "Empty if none.")

    @model_validator(mode="before")
    @classmethod
    def _new_lists(cls, data: Any) -> Any:
        return _fill_lists(data, ("topics", "followups"), ("growth_note", "dream"))


class CoachFix(BaseModel):
    original: str = Field(description="the learner's exact words that need fixing, copied exactly "
                                      "from their text (a short span, not the whole sentence)")
    corrected: str = Field(description="the corrected words that replace the original span")
    explanation: str = Field(description="why, in one short sentence a beginner can understand")


class CoachTip(BaseModel):
    original: str = Field(description="a correct but unnatural phrase, copied exactly from the "
                                      "learner's text")
    better: str = Field(description="a more natural way a native speaker would say it")
    explanation: str = Field(description="a short note on the difference")


class CoachResult(BaseModel):
    """英作文の添削と、ロールプレイのふり返り(学習画面)。"""
    corrected_text: str = Field(description="the learner's whole text with every correction "
                                            "applied, keeping their meaning, words and style as "
                                            "much as possible. Empty if not requested.")
    corrections: List[CoachFix] = Field(description="the real mistakes, most useful first (at "
                                                    "most 8). Ignore capitalization and "
                                                    "punctuation. Empty if there are none.")
    better: List[CoachTip] = Field(description="up to 3 correct but unnatural phrases with a "
                                               "more natural version")
    good_points: List[str] = Field(description="up to 2 specific things the learner did well")
    comment: str = Field(description="the comment described in the instructions")
    level: Literal["unknown", "A1", "A2", "B1", "B2", "C1", "C2"] = Field(
        description="CEFR estimate of the learner's English in this text")


# ---------------------------------------------------------------------------
# AI 先生(学習画面): 読み物・リテリング・弱点ドリル・質問箱・会話のふり返り
# 説明の言語は指示(system)で決める(既定は日本語)
# ---------------------------------------------------------------------------
class Gloss(BaseModel):
    word: str = Field(description="a word or phrase exactly as it appears in the passage")
    meaning: str = Field(description="its meaning in this context, short, in the explanation language")


class ReadingQuestion(BaseModel):
    question: str = Field(description="a comprehension question in simple English")
    options: List[str] = Field(description="3 or 4 short answer options in English, only one correct")
    answer: int = Field(description="0-based index of the correct option")
    explanation: str = Field(description="why, in one short sentence in the explanation language")


class ReadingPassage(BaseModel):
    title: str = Field(description="a short English title")
    sentences: List[str] = Field(description="the passage, one sentence per item, in order")
    translations: List[str] = Field(description="a natural translation of each sentence into the explanation "
                                                "language, same order and the same number of items as sentences")
    glossary: List[Gloss] = Field(description="5-8 words or phrases from the passage that may be new for the learner")
    questions: List[ReadingQuestion] = Field(description="3 comprehension questions about the passage")
    key_points: List[str] = Field(description="3-5 short English points that a good retelling should mention")
    used_targets: List[str] = Field(description="the target expressions you actually used, copied exactly as given")


class RetellResult(BaseModel):
    covered: List[str] = Field(description="key points the learner's retelling mentioned, copied from the key points")
    missed: List[str] = Field(description="key points the retelling did not mention, copied from the key points")
    corrections: List[CoachFix] = Field(description="real mistakes in the retelling (at most 6)")
    model: str = Field(description="a model retelling in 3-5 simple sentences at the learner's level")
    comment: str = Field(description="1-2 short, encouraging sentences of feedback in the explanation language")


class DrillItem(BaseModel):
    type: Literal["choice", "fix", "speak", "order"] = Field(description="the kind of practice item")
    ja: str = Field(description="translation of the target sentence in the explanation language")
    question: str = Field(description="choice: the sentence with exactly one blank written as ___ ; fix: the "
                                      "sentence with exactly one typical learner mistake; speak and order: empty")
    options: List[str] = Field(description="choice: 3 options, exactly one correct; other types: empty")
    answer: str = Field(description="choice: the correct option copied exactly; fix: the corrected sentence; "
                                    "speak and order: the correct English sentence (order: 4-12 words)")
    alts: List[str] = Field(description="other correct ways to say it, for speak and fix (0-2)")
    explanation: str = Field(description="the rule or reason, one short sentence in the explanation language")


class DrillSet(BaseModel):
    title: str = Field(description="what these items practice, short, in the explanation language")
    items: List[DrillItem] = Field(description="the practice items")


class AskExample(BaseModel):
    en: str = Field(description="an English example sentence or expression")
    ja: str = Field(description="its meaning in the explanation language")


class AskAnswer(BaseModel):
    answer: str = Field(description="a clear, friendly answer in the explanation language, 2-6 short sentences, "
                                    "keeping English words in English")
    examples: List[AskExample] = Field(description="2-4 natural example sentences that illustrate the answer")
    phrases: List[AskExample] = Field(description="0-3 expressions from the answer worth memorizing")
    followups: List[str] = Field(description="2-3 short follow-up questions the learner might ask next, in the "
                                             "explanation language")


class DebriefResult(BaseModel):
    summary: str = Field(description="1-2 sentences in the explanation language about what you talked about")
    strengths: List[str] = Field(description="2-3 specific things the learner did well, in the explanation language")
    corrections: List[CoachFix] = Field(description="the most important mistakes in the learner's lines (at most 5)")
    upgrades: List[CoachTip] = Field(description="up to 5 of the learner's own sentences that were understandable "
                                                 "but simple or unnatural, rewritten the way a fluent speaker would "
                                                 "say them")
    useful: List[AskExample] = Field(description="up to 5 expressions that would have been useful for the topics "
                                                 "they talked about")
    next_goal: str = Field(description="one concrete, small goal for the next conversation, in the explanation "
                                       "language")
    level: Literal["unknown", "A1", "A2", "B1", "B2", "C1", "C2"] = Field(
        description="CEFR estimate of the learner from these lines")


T = TypeVar("T", bound=BaseModel)


# ---------------------------------------------------------------------------
class LLM:
    """Anthropic SDK の薄いラッパ。テストでは同じ形のフェイクに差し替える。"""

    def __init__(self, cfg: Config, client: Any = None):
        self.cfg = cfg
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    # ------------------------------------------------------------------
    def stream_reply(self, system: List[Dict[str, Any]],
                     messages: List[Dict[str, Any]]) -> Iterator[str]:
        """返事を少しずつ返す。拒否された場合は短い定型文を返す。"""
        kwargs: Dict[str, Any] = dict(
            model=self.cfg.model,
            max_tokens=self.cfg.reply_max_tokens,
            system=system,
            messages=messages,
            output_config={"effort": self.cfg.reply_effort},
        )
        if self.cfg.use_fallbacks:
            kwargs.update(betas=[FALLBACK_BETA], fallbacks="default")
        got_text = False
        with self.client.beta.messages.stream(**kwargs) as stream:
            for text in stream.text_stream:
                if text:
                    got_text = True
                    yield text
            final = stream.get_final_message()
        if final.stop_reason == "refusal" and not got_text:
            yield "Hmm, let's talk about something else. What else is on your mind?"

    # ------------------------------------------------------------------
    def reflect(self, system: str, transcript: str) -> Optional[Reflection]:
        resp = self.client.messages.parse(
            model=self.cfg.model,
            max_tokens=self.cfg.reflect_max_tokens,
            system=system,
            messages=[{"role": "user", "content": transcript}],
            output_format=Reflection,
            output_config={"effort": self.cfg.reflect_effort},
        )
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        return resp.parsed_output

    def sleep(self, system: str, material: str) -> Optional[SleepResult]:
        resp = self.client.messages.parse(
            model=self.cfg.model,
            max_tokens=self.cfg.reflect_max_tokens,
            system=system,
            messages=[{"role": "user", "content": material}],
            output_format=SleepResult,
            output_config={"effort": self.cfg.sleep_effort},
        )
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        return resp.parsed_output

    def coach(self, system: str, text: str) -> Optional[CoachResult]:
        """学習画面の添削(英作文・ロールプレイのふり返り)。"""
        resp = self.client.messages.parse(
            model=self.cfg.model,
            max_tokens=self.cfg.reflect_max_tokens,
            system=system,
            messages=[{"role": "user", "content": text}],
            output_format=CoachResult,
            output_config={"effort": self.cfg.reflect_effort},
        )
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        return resp.parsed_output

    def structured(self, system: str, text: str, schema: Type[T]) -> Optional[T]:
        """決まった形(schema)で答えてもらう(学習画面の AI 先生)。"""
        resp = self.client.messages.parse(
            model=self.cfg.model,
            max_tokens=self.cfg.reflect_max_tokens,
            system=system,
            messages=[{"role": "user", "content": text}],
            output_format=schema,
            output_config={"effort": self.cfg.reflect_effort},
        )
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        return resp.parsed_output

    # ------------------------------------------------------------------
    def translate(self, text: str) -> str:
        resp = self.client.messages.create(
            model=self.cfg.model,
            max_tokens=2000,
            system=("You translate English chat messages into natural, casual Japanese for a "
                    "Japanese learner of English. Output only the Japanese translation, "
                    "nothing else. If the message is already Japanese, output it unchanged."),
            messages=[{"role": "user", "content": text}],
            output_config={"effort": "low"},
        )
        if resp.stop_reason == "refusal":
            return "(翻訳できませんでした)"
        return "".join(b.text for b in resp.content if b.type == "text").strip()
