"""ローカル版のナビ: LLM(Claude)を使わずに話す相手。LLM と同じメソッドを持つ。

    python talk_main.py --local

  stream_reply  決まりで返事を作る: 言ったことに反応し(気持ち・好きなもの・したこと・予定)、
                間違いがあれば正しい形でさりげなく言い直し、話題の質問で会話を続ける。
                ときどき教材のフレーズを 1 つ教える(学習画面のカードになる)
  reflect       間違いは grammar.py の決まりで見つける。名前・住んでいる所・好きなものなどは文の形から覚える
  sleep         今日の話題を短くまとめる
  translate     教材にある文なら日本語訳を返す(ほかは訳せないと伝える)

Claude ほど自由には話せないが、インターネットもサブスクリプションもいらない。
学習画面(復習カード・発音・書き取り・ロールプレイ)はもともと LLM を使わないので、すべて使える。
"""

from __future__ import annotations

import random
import re
from typing import Any, Dict, Iterator, List, Optional, Tuple

from . import grammar
from . import learn_content as lc
from .llm import (CoachFix, CoachResult, Correction, DebriefResult, FactItem, FactRef, NaviStimulus, Reflection,
                  SleepResult)

# 話題: (名前, [(質問, やさしい言い方)])
TOPICS: List[Tuple[str, List[Tuple[str, str]]]] = [
    ("today", [("How was your day?", "Was today a good day?"),
               ("What was the best part of your day?", "What was fun today?"),
               ("Did anything interesting happen today?", "Was there anything new today?")]),
    ("weekend", [("What did you do last weekend?", "Last weekend, what did you do?"),
                 ("Did you go anywhere?", "Did you go out?"),
                 ("What are you doing this weekend?", "Do you have plans for this weekend?")]),
    ("food", [("What's your favorite food?", "What food do you like?"),
              ("Do you like cooking?", "Do you cook?"),
              ("What did you have for dinner yesterday?", "What did you eat last night?")]),
    ("hobbies", [("What do you like to do in your free time?", "What do you do for fun?"),
                 ("How did you get into it?", "When did you start it?"),
                 ("Do you want to try any new hobbies?", "Is there a new hobby you want to try?")]),
    ("work", [("Are you working or studying now?", "Do you work, or are you a student?"),
              ("What do you like about it?", "What is good about it?"),
              ("Was it busy this week?", "Were you busy this week?")]),
    ("travel", [("Where would you like to travel someday?", "Where do you want to go?"),
                ("What's the best trip you've ever taken?", "What was your best trip?"),
                ("Do you like traveling alone or with friends?", "Do you travel alone or with friends?")]),
    ("movies", [("Have you seen any good movies lately?", "Did you watch a good movie recently?"),
                ("What kind of movies do you like?", "Do you like action movies or comedies?"),
                ("Do you watch any TV shows?", "Do you watch TV?")]),
    ("music", [("What kind of music do you listen to?", "What music do you like?"),
               ("Do you play any instruments?", "Can you play the piano or the guitar?"),
               ("Who's your favorite singer?", "Which singer do you like?")]),
    ("english", [("Why are you learning English?", "Why do you study English?"),
                 ("What's the hardest part of English for you?", "What is difficult in English?"),
                 ("How do you practice English?", "How do you study English?")]),
    ("hometown", [("Where are you from?", "Where is your hometown?"),
                  ("What's your hometown famous for?", "What is famous in your hometown?"),
                  ("Do you like living there?", "Is it a nice place to live?")]),
    ("seasons", [("What's your favorite season?", "Do you like summer or winter?"),
                 ("What do you like to do in that season?", "What do you do in that season?"),
                 ("How's the weather today?", "Is it sunny today?")]),
    ("friends", [("Who do you usually hang out with?", "Who are your friends?"),
                 ("What do you like to do with your friends?", "What do you do with friends?"),
                 ("Do you have any brothers or sisters?", "Do you have a brother or a sister?")]),
]
FEELINGS = {
    "tired": "Oh no, you sound tired. Did you have a long day?",
    "sleepy": "You sound sleepy! Did you stay up late?",
    "happy": "That's great to hear! What made you happy?",
    "sad": "I'm sorry to hear that. Do you want to talk about it?",
    "busy": "Sounds like a busy day. What kept you so busy?",
    "hungry": "Me too, if Navis could eat! What do you want to eat?",
    "bored": "Bored? Let's fix that! Shall we talk about something fun?",
    "nervous": "It's okay to feel nervous. What's coming up?",
    "excited": "Ooh, you sound excited! What's happening?",
    "sick": "Oh no, take care of yourself. Do you have a cold?",
    "great": "Awesome! I'm glad you're doing great.",
    "good": "Good to hear!",
    "fine": "Glad you're fine.",
    "okay": "Okay! Thanks for telling me.",
    "ok": "Okay! Thanks for telling me.",
}
REACT = ["I see!", "Oh, really?", "That's interesting!", "Nice!", "Got it.", "Sounds good!", "Oh, cool!"]
PAST = {"went": "went", "ate": "ate", "watched": "watched", "saw": "saw", "played": "played", "visited": "visited",
        "bought": "bought", "made": "made", "cooked": "cooked", "read": "read", "met": "met", "had": "had"}
POSITIVE = ("fun", "great", "happy", "good", "love", "nice", "awesome", "amazing", "excited", "enjoy", "like")
NEGATIVE = ("sad", "tired", "bad", "terrible", "angry", "boring", "sick", "hate", "worried", "nervous")

# 練習中のミスの形を正しく使えたか(決まりで見つけられるものだけ)
_PEOPLE = r"(?:he|she|my (?:mother|father|mom|dad|sister|brother|friend|wife|husband|son|daughter|boss))"
CORRECT_USES: List[Tuple[str, "re.Pattern[str]"]] = [
    ("third-person -s", re.compile(r"\b" + _PEOPLE + r" (?:likes|goes|plays|works|lives|has|does|watches|eats|wants|"
                                   r"loves|studies|makes)\b", re.I)),
    ("past tense", re.compile(r"\b(?:went|played|watched|ate|saw|did|had|made|bought|visited|enjoyed|studied|worked)\b"
                              r".*\b(?:yesterday|last (?:night|week|weekend|month|year)|ago)\b", re.I)),
    ("future (will / going to)", re.compile(r"\b(?:I'll|I will|I'm going to|I am going to) [a-z]+", re.I)),
    ("present perfect", re.compile(r"\b(?:I've|I have) (?:been|seen|visited|tried|eaten|done|had|never)\b", re.I)),
    ("comparatives", re.compile(r"\b(?:[a-z]+er|more [a-z]+) than\b", re.I)),
]
# 予定の結果を話した(「うまくいった」「受かった」など)
OUTCOME = re.compile(r"\b(?:went (?:well|great|ok|badly)|it was (?:great|good|fine|ok|bad|terrible)|"
                     r"I (?:passed|failed|got the job))\b", re.I)
# その往復の話題(あなたの言葉から)
TOPIC_WORDS: List[Tuple[str, Tuple[str, ...]]] = [
    ("food", ("eat", "food", "ramen", "sushi", "cook", "dinner", "lunch", "breakfast")),
    ("work", ("work", "job", "office", "boss", "meeting")),
    ("music", ("music", "song", "jazz", "concert", "band")),
    ("sports", ("soccer", "baseball", "tennis", "sport", "gym", "running")),
    ("travel", ("trip", "travel", "kyoto", "vacation", "holiday")),
    ("movies", ("movie", "film", "anime", "drama")),
    ("family", ("family", "mother", "father", "sister", "brother", "son", "daughter")),
    ("study", ("exam", "study", "school", "test", "english")),
]


def _listed(transcript: str, head: str) -> List[str]:
    """振り返りの文にある「見出し (for ...): a; b」の一覧。"""
    m = re.search(re.escape(head) + r"[^:]*: (.+)", transcript)
    return [x.strip() for x in m.group(1).split(";") if x.strip()] if m else []


def _topic(text: str) -> str:
    low = set(re.findall(r"[a-z]+", text.lower()))
    return next((name for name, ws in TOPIC_WORDS if low & set(ws)), "")


def _context(system: List[Dict[str, Any]]) -> Dict[str, Any]:
    text = "\n".join(b.get("text", "") for b in system if isinstance(b, dict))

    def find(rx: str) -> str:
        m = re.search(rx, text)
        return m.group(1).strip() if m else ""
    lo_hi = re.search(r"Reply length: usually (\d+)-(\d+)", text)
    catch = find(r"Catchphrases you like to use now and then \(not every reply\): (.+)")
    tm = re.search(r"# Phrases the operator is practicing today[^\n]*\n((?:- .+\n?)+)", text)
    targets = [ln[2:].strip() for ln in tm.group(1).splitlines() if ln.startswith("- ")] if tm else []
    return {"navi": find(r'You are (.+?), a (?:"Navi"|character)') or "Navi",
            "user": find(r'Call the operator "([^"]+)"') or find(r"User — name: ([A-Za-z][\w-]*)"),
            "likes": find(r"Things you like: (.+)"), "catch": [c.strip() for c in catch.split(",") if c.strip()],
            "mood": find(r"# Your current mood: ([a-z ]+)"), "targets": targets,
            "used": bool(re.search(r"just used today's practice phrase", text)),
            "max": int(lo_hi.group(2)) if lo_hi else 3, "text": text}


def _user_text(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return str(m.get("content", "")).strip()
    return ""


def _last_question(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages[:-1]):
        if m.get("role") == "assistant":
            qs = re.findall(r"[^.!?]*\?", str(m.get("content", "")))
            return qs[-1].strip() if qs else ""
    return ""


# 名前: 「my name is」のあとの語(入力では小文字でも)。「call me」は大文字で始まる語だけ(call me later を名前にしない)
_NAME = re.compile(r"\b(?i:my name is) ([A-Za-z][a-z]+)\b|\b(?i:call me) ([A-Z][a-z]+)\b")
_NOT_NAMES = {"not", "just", "also", "really", "very", "so", "the", "a", "an", "maybe", "still", "too", "actually",
              "kind", "pretty", "quite", "secret", "long", "hard", "difficult", "unusual", "same"}


# 言い直しの文の先頭で小文字にする語(Oh, he goes to school?)
_LOWER_FIRST = {"he", "she", "it", "they", "the", "this", "that", "there", "his", "her", "their", "its", "a", "an"}


def _find_name(text: str) -> str:
    m = _NAME.search(text)
    name = (m.group(1) or m.group(2)) if m else ""
    return "" if name.lower() in _NOT_NAMES else name.capitalize()


_YOU = {"i": "you", "i'm": "you're", "am": "are", "my": "your", "me": "you", "mine": "yours", "myself": "yourself",
        "our": "your", "us": "you", "we": "you", "i've": "you've", "i'll": "you'll", "i'd": "you'd", "was": "were"}


def _swap(text: str) -> str:
    """自分のことを言った文を、相手の立場に言い換える(I went to my house → you went to your house)。"""
    words = text.split()
    out = []
    for i, w in enumerate(words):
        core = w.strip(".,!?").lower()
        tail = w[len(w.rstrip(".,!?")):]
        if core == "was" and not (i and words[i - 1].lower() in ("i", "we")):
            out.append(w)
            continue
        if core == "you" and i and words[i - 1].lower() in ("with", "to", "for", "about", "like", "and"):
            out.append("me" + tail)
            continue
        out.append(_YOU[core] + tail if core in _YOU else w)
    return " ".join(out)


def _clip(obj: str, n: int = 5) -> str:
    words = re.sub(r"[^\w' -]", " ", obj).split()
    return _swap(" ".join(words[:n]))


class LocalLLM:
    """LLM を使わない話し相手(ローカル版)。"""

    local = True

    def __init__(self, seed: Optional[int] = None) -> None:
        self.rng = random.Random(seed)
        self.topic = ""
        self.q_index = 0
        self.asked: List[str] = []
        self.turn = 0
        self.last_q = ("", "")            # 最後に聞いた話題の質問(「わからない」と言われたら、やさしく言い直す)

    # --- 話題の質問 ---------------------------------------------------------
    def _next_question(self) -> Tuple[str, str]:
        topics = dict(TOPICS)
        if self.topic and self.q_index < len(topics[self.topic]):
            q = topics[self.topic][self.q_index]
            self.q_index += 1
            if q[0] not in self.asked:
                self.asked.append(q[0])
                self.last_q = q
                return q
        fresh = [name for name, qs in TOPICS if qs[0][0] not in self.asked] or [name for name, _ in TOPICS]
        self.topic = self.rng.choice(fresh)
        self.q_index = 1
        q = topics[self.topic][0]
        self.asked = (self.asked + [q[0]])[-40:]
        self.last_q = q
        return q

    def _simple(self, question: str) -> str:
        for _, qs in TOPICS:
            for q, easy in qs:
                if q == question:
                    return easy
        return question

    # --- 返事 ------------------------------------------------------------
    def respond(self, user: str, ctx: Dict[str, Any], messages: List[Dict[str, Any]]) -> str:
        self.turn += 1
        name = ctx["user"]
        raw = " ".join(user.split())
        low = raw.lower()
        fixed = grammar.fix(raw)
        parts: List[str] = []
        ask = True
        generic = False                       # 決まり文句の相づちだけ(言い直しがあれば置き換える)

        if re.search(r"[぀-ヿ一-鿿]", raw) and not re.search(r"[A-Za-z]{3,}", raw):
            return ("Let's try it in English! You can start with \"I think...\" or \"I want to say...\". "
                    "Take your time.")
        if re.search(r"\b(bye|good night|see you|gotta go|talk (to you )?later)\b", low):
            return f"Bye{', ' + name if name else ''}! It was fun talking with you. See you next time!"
        if re.search(r"\b(don't understand|didn't understand|what do you mean|pardon|say that again|"
                     r"more slowly|didn't catch)\b", low):
            if self.last_q[1]:
                return "Sorry about that! Let me say it more simply: " + self.last_q[1]
            return "Sorry! Let's try something easier. " + self._next_question()[1]
        if re.search(r"what does (.+?) mean", low):
            return ("Good question! Try the translate button under my message to see it in Japanese. "
                    "Asking \"What does that mean?\" is a great way to learn, by the way.")
        echoed = False
        said_name = _find_name(raw)
        if not said_name and "your name" in _last_question(messages).lower():
            m = re.search(r"^(?i:i'm|i am|it's) ([A-Z][a-z]+)\b", raw)
            said_name = m.group(1) if m and m.group(1).lower() not in _NOT_NAMES else ""
        if said_name:
            name = said_name
            parts.append(f"Nice to meet you, {name}! I'm {ctx['navi']}.")
            echoed = True
            self.topic = ""                   # 自己紹介のあとは、新しい話題の最初の質問から
        elif re.search(r"^(hi|hello|hey|good (morning|afternoon|evening))\b", low):
            parts.append(f"Hi{', ' + name if name else ''}!" + (" How are you today?" if self.turn <= 1 else ""))
            ask = self.turn > 1
            if not ask:
                self.last_q = ("How are you today?", "Are you good today?")
        elif re.search(r"\b(how are you|how's it going|how are you doing)\b", low):
            parts.append("I'm doing great, thanks for asking! How about you?")
            ask = False
        elif re.search(r"\b(what's your name|what is your name|who are you)\b", low):
            parts.append(f"I'm {ctx['navi']}, a little Navi who lives in your computer. I love chatting in English!")
        elif re.search(r"\bwhat do you like\b|\bwhat's your favorite\b|\bwhat is your favorite\b", low):
            likes = re.sub(r",\s*([^,]+)$", r" and \1", ctx["likes"])
            parts.append(f"I really like {likes}!" if likes else "I'm curious about everything, especially you!")
        else:
            fm = re.search(r"\bi(?:'m| am| feel| felt| was)\s+(?:so |very |really |a little |a bit |kind of )?"
                           r"(tired|sleepy|happy|sad|busy|hungry|bored|nervous|excited|sick|great|good|fine|okay|ok)\b",
                           fixed.lower())
            lm = re.search(r"\bi (?:really )?(?:like|love|enjoy) ([\w' -]{2,40}?)(?:[.!?,]|$| because| but| and )",
                           fixed, re.I)
            pm = re.search(r"\bi (went|ate|watched|saw|played|visited|bought|made|cooked|read|met|had) "
                           r"([\w' -]{2,40}?)(?:[.!?,]|$| yesterday| last| with| and )", fixed, re.I)
            fu = re.search(r"\bi('m going to| am going to| will| want to| plan to|'ll|'d like to| would like to) "
                           r"([\w' -]{2,40}?)(?:[.!?,]|$)", fixed, re.I)
            echoed = bool(fm or pm or lm or fu)
            if fm:
                parts.append(FEELINGS[fm.group(1)])
                ask = fm.group(1) in ("great", "good", "fine", "okay", "ok")
            elif pm:
                verb, obj = pm.group(1).lower(), _clip(pm.group(2))
                parts.append(self.rng.choice([f"Oh, you {verb} {obj}!", f"Nice, you {verb} {obj}!"]) +
                             (" How was it?" if verb in ("went", "visited", "watched", "saw", "ate", "had") else
                              " That sounds fun."))
                ask = verb not in ("went", "visited", "watched", "saw", "ate", "had")
            elif lm:
                obj = _clip(lm.group(1))
                parts.append(self.rng.choice([f"Oh, you like {obj}! What do you like about it?",
                                              f"Nice! How long have you been into {obj}?"]))
                ask = False
            elif fu:
                modal = {"'m going to": "you're going to", " am going to": "you're going to", " will": "you'll",
                         "'ll": "you'll", " want to": "you want to", " plan to": "you plan to",
                         "'d like to": "you'd like to", " would like to": "you'd like to"}[fu.group(1).lower()]
                parts.append(f"Oh, {modal} {_clip(fu.group(2))}? That sounds exciting! Tell me more.")
                ask = False
            elif re.search(r"^(yes|yeah|yep|sure|of course)\b", low):
                parts.append(self.rng.choice(["Great!", "Nice!", "Cool!"]))
                generic = True
            elif re.search(r"^(no|nope|not really)\b", low):
                parts.append(self.rng.choice(["Oh, I see.", "That's okay.", "Got it."]))
                generic = True
            elif raw.endswith("?"):
                parts.append("Good question! I'm still learning about that. What do you think?")
                ask = False
            else:
                parts.append(self.rng.choice(REACT))
                generic = True
        if not echoed and fixed != raw:
            # 間違いのあった文を、正しい形でさりげなく言い直す(I → you のように相手の立場で)
            split = re.compile(r"(?<=[.!?])\s+")
            changed = next((f for f, r in zip(split.split(fixed), split.split(raw)) if f != r), "")
            if changed and len(changed.split()) <= 12 and not changed.endswith("?"):
                said = _swap(changed).rstrip(".!?")
                if said.split() and said.split()[0].lower() in _LOWER_FIRST:
                    said = said[:1].lower() + said[1:]
                if not said:
                    pass
                elif generic:
                    parts[0] = "Oh, " + said + "?"       # 決まり文句の相づちの代わりに
                else:
                    parts.insert(0, "Oh, " + said + "?")
        if ctx.get("used"):
            parts.insert(0, "Nice! You used today's phrase.")   # 学習画面の目標フレーズを会話で使えた
        elif ctx.get("targets") and self.turn % 3 == 2 and self.turn % 4 != 0:
            parts.append(f"Here's a little challenge: try using \"{self.rng.choice(ctx['targets'])}\" in our chat!")
        if self.turn % 4 == 0:
            deck = self.rng.choice(lc.DECKS)
            en, _ = self.rng.choice(deck["items"])
            parts.append(f"By the way, here's a useful phrase: \"{en}\"")
        if ask:
            parts.append(self._next_question()[0])
        if ctx["catch"] and self.rng.random() < 0.15:
            parts.insert(0, self.rng.choice(ctx["catch"]))
        return " ".join(parts[: max(2, ctx["max"] + 1)])

    def stream_reply(self, system: List[Dict[str, Any]], messages: List[Dict[str, Any]]) -> Iterator[str]:
        ctx = _context(system)
        user = _user_text(messages)
        if user.startswith("[app note"):
            if "trying out your new settings" in user:
                reply = f"Hi! I'm {ctx['navi']}. Nice to meet you! " + self._next_question()[0]
            else:
                reply = "Hey, are you still there? " + self._next_question()[0]
        else:
            reply = self.respond(user, ctx, messages)
        for i, word in enumerate(reply.split(" ")):
            yield ("" if i == 0 else " ") + word

    # --- 振り返り ----------------------------------------------------------
    def reflect(self, system: str, transcript: str) -> Optional[Reflection]:
        user = transcript.rsplit("operator: ", 1)[-1].split("\nnavi:", 1)[0].strip()
        navi = transcript.rsplit("\nnavi: ", 1)[-1] if "\nnavi: " in transcript else ""
        corrections = [Correction(original=c["original"], corrected=c["corrected"], pattern=c["pattern"],
                                  explanation=c["explanation"]) for c in grammar.check(user)]
        facts = self._facts(grammar.fix(user))
        taught = re.findall(r'here\'s a useful phrase: "([^"]+)"', navi, re.I)
        low = user.lower()
        pos = sum(w in low for w in POSITIVE)
        neg = sum(w in low for w in NEGATIVE)
        sentiment = max(-1.0, min(1.0, 0.3 * (pos - neg)))
        words = user.split()
        stim = NaviStimulus(joy=0.6 if (pos or "!" in user) else 0.3, evaluation=0.1, meta=0.1,
                            social_pressure=0.0, noise=0.0, confidence=0.3, disengaged=len(words) <= 2,
                            evidence=[user[:40]] if user else [])
        watch = _listed(transcript, "Mistake patterns to watch")
        erred = {c.pattern for c in corrections}
        plans = _listed(transcript, "Things the Navi planned to ask about")
        done = plans[:1] if plans and OUTCOME.search(user) else []
        return Reflection(facts=facts, corrections=corrections, good_expressions=[], taught_expressions=taught,
                          navi_traits=[], estimated_level="unknown", user_sentiment=sentiment,
                          new_topic=bool(facts), misheard=[], navi_stimulus=stim,
                          forget=self._forget(grammar.fix(user)), followups=self._followups(user),
                          correct_uses=[p for p, rx in CORRECT_USES if p in watch and p not in erred and rx.search(user)],
                          followups_done=done, topic=_topic(user), moment="")

    @staticmethod
    def _forget(text: str) -> List[FactRef]:
        """「もう〜ではない」: I don't like / have X anymore、I quit my job。"""
        out: List[FactRef] = []
        for m in re.finditer(r"\bI (?:don't|do not|no longer) (like|love|have|own)s? (?:an? |my )?"
                             r"([a-z][\w' -]{1,30}?)(?: anymore| any more)?[.!?,]?(?:$| )", text, re.I):
            if "no longer" not in m.group(0).lower() and not re.search(r"any ?more", m.group(0), re.I):
                continue
            key = "likes" if m.group(1).lower() in ("like", "love") else ""
            out.append(FactRef(subject="user", key=key, value=m.group(2).strip()))
        m = re.search(r"\bI (?:quit|left) my (job|school)\b", text, re.I)
        if m:
            out.append(FactRef(subject="user", key=m.group(1).lower(), value=""))
        return out[:4]

    @staticmethod
    def _followups(text: str) -> List[str]:
        """予定(tomorrow / next week / on Friday …)を言った文を、気にかけることにする。"""
        out = []
        for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
            if (re.search(r"\b(tomorrow|tonight|next (?:week|month|weekend)|this (?:weekend|week)|"
                          r"on (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", sent, re.I)
                    and re.search(r"\b(I|I'm|I am|I will|I'll|I have|we|we're|my)\b", sent)):
                out.append(sent.strip()[:100])
        return out[:2]

    @staticmethod
    def _facts(text: str) -> List[FactItem]:
        out: List[FactItem] = []

        def add(key: str, value: str, single: bool) -> None:
            value = value.strip(" .,!?")
            if value and len(value) <= 40:
                out.append(FactItem(subject="user", key=key, value=value, single_valued=single))
        name = _find_name(text)
        if name:
            add("name", name, True)
        m = re.search(r"\bI live in ([A-Z][\w]*(?: [A-Z][\w]*)*)", text)
        if m:
            add("lives_in", m.group(1), True)
        m = re.search(r"\bI(?:'m| am) from ([A-Z][\w]*(?: [A-Z][\w]*)*)", text)
        if m:
            add("hometown", m.group(1), True)
        m = re.search(r"\bI (?:really )?(?:like|love|enjoy) ([a-z][\w' -]{1,30}?)(?:[.!?,]|$| because| but| and )", text)
        if m:
            add("likes", m.group(1), False)
        m = re.search(r"\bI(?:'m| am) an? (student|teacher|engineer|nurse|doctor|designer|programmer|developer|"
                      r"office worker|manager|homemaker|cook|chef|writer|researcher)\b", text, re.I)
        if m:
            add("job", m.group(1).lower(), True)
        m = re.search(r"\bI have an? (dog|cat|son|daughter|brother|sister|husband|wife)\b", text, re.I)
        if m:
            add("family_or_pets", m.group(1).lower(), False)
        return out

    # --- 添削(学習画面の英作文・ロールプレイのふり返り)----------------------------
    def coach(self, system: str, text: str) -> Optional[CoachResult]:
        """決まり(grammar.py)で見つかる間違いだけを直す。ひとことは内容に軽く反応する。"""
        learner = "\n".join(ln.split(":", 1)[1].strip() for ln in text.splitlines()
                            if ln.lower().startswith("learner:")) or text
        found = grammar.check(learner, limit=8)
        low = learner.lower()
        words = len(learner.split())
        pos = sum(w in low for w in POSITIVE)
        neg = sum(w in low for w in NEGATIVE)
        if "role-play" in system.lower():
            comment = ("最後まで英語でやりとりできました。" if words >= 8 else "短くても大丈夫。次はもう一言足してみましょう。") + \
                ("決まりで見つかる間違いはありませんでした。" if not found else "下の直し方を確かめましょう。")
        elif neg > pos:
            comment = "Thanks for sharing. That sounds tough. I hope tomorrow is better!"
        elif pos:
            comment = "Thanks for sharing! That sounds really nice."
        else:
            comment = "Thanks for writing! I enjoyed reading it."
        good = ["最後まで英語で書けました。"] if words >= 5 else []
        if words >= 30:
            good.append("たくさん書けました。")
        return CoachResult(corrected_text=grammar.fix(learner) if found and "role-play" not in system.lower() else "",
                           corrections=[CoachFix(original=c["original"], corrected=c["corrected"],
                                                 explanation=c["explanation"]) for c in found],
                           better=[], good_points=good[:2], comment=comment, level="unknown")

    def structured(self, system: str, text: str, schema: Any) -> Any:
        """ローカル版で作れるのは会話のふり返りだけ(決まりで見つかる間違いと、話した量)。"""
        if schema is not DebriefResult:
            return None
        lines = [ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.lower().startswith("learner:")]
        found = grammar.check(" ".join(lines), limit=5)
        words = sum(len(ln.split()) for ln in lines)
        strengths = [f"{len(lines)} 回、英語で話しました(合わせて {words} 語)。"] if lines else []
        if lines and words / max(1, len(lines)) >= 6:
            strengths.append("1 回の発言が長めで、よく話せています。")
        return DebriefResult(summary="(ローカル版のふり返りです。決まりで見つかる間違いだけを確かめています)",
                             strengths=strengths,
                             corrections=[CoachFix(original=c["original"], corrected=c["corrected"],
                                                   explanation=c["explanation"]) for c in found],
                             upgrades=[], useful=[],
                             next_goal="次は、答えのあとに 1 文つけ足して話してみましょう。" if lines else "",
                             level="unknown")

    # --- 睡眠・翻訳 ---------------------------------------------------------
    def sleep(self, system: str, material: str) -> Optional[SleepResult]:
        lines = [ln[len("operator: "):] for ln in material.splitlines() if ln.startswith("operator: ")]
        topics = []
        for name, qs in TOPICS:
            if any(q.lower() in material.lower() for q, _ in qs):
                topics.append(name)
        about = ", ".join(topics[:3]) or "all sorts of things"
        m = re.search(r"Your current self-description: (.+)", material)
        desc = m.group(1).strip() if m and "none yet" not in m.group(1) else \
            "I'm a friendly Navi who practices English with my operator every day."
        note = (f"Today I talked about {about} and learned a little more about my operator."
                if lines else "")
        dream = (f"I dreamed that my operator and I were talking about {topics[0]} under a starry sky."
                 if topics else "")
        return SleepResult(episode_summary=f"We chatted for {len(lines)} turns today, mostly about {about}.",
                           self_description=desc, traits=[], topics=topics[:4], followups=[],
                           growth_note=note, dream=dream)

    def translate(self, text: str) -> str:
        ja = lc.phrase_ja(text)
        if ja:
            return ja
        parts = [lc.phrase_ja(s) for s in re.split(r"(?<=[.!?])\s+", text.strip())]
        if parts and all(parts):
            return " ".join(parts)
        return "(ローカル版では、教材にない文は日本語に訳せません。学習画面のフレーズには日本語訳があります)"
