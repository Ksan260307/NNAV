"""ローカル版(LLM を使わない)の学ぶ画面: 添削・ロールプレイ・読み物・リテリング・質問箱・ドリル・ふり返り。

Claude の版と同じ指示(system)と材料(text)を受け取り、同じ形(llm.py のスキーマ)で返す。
LocalLLM の coach / structured / stream_reply(ロールプレイ)から呼ばれる。

  coach           英作文の添削・ロールプレイのふり返り。grammar.py の決まりで直し、もっと自然な言い方・よかったところ・
                  ひとこと・レベルの目安を足す
  roleplay_reply  ロールプレイの相手役。台本の場面は台本の流れで話す(答えを確かめ、わからなければ 1 回だけ聞き直し、
                  先に答えた段は飛ばし、最後に [END])。自分で書いた場面は、近い台本か、よくある流れ(食事・買い物・会話)で
  reading         用意した読み物(書き下ろし 14 + 台本の会話 24)から、種類・レベル・話題・まだ読んでいないかで選ぶ
  retell          リテリング: 大事な点の言葉がどれだけ入っているかで「言えた点」を決め、直しとお手本を返す
  ask             質問箱: 文の確かめ → よくある質問 → 日本語 → 英語 → 英語の意味 → 文法レッスン の順に探す
  drills          テーマのドリル: テーマに合う「よくある質問」の例文・レッスンの問題・教材のフレーズから作る
  debrief         会話のふり返り: 直し・言い換え・話題に合う表現・次の目標・レベルの目安
"""

from __future__ import annotations

import random
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import grammar
from . import learn_ai as la
from . import learn_content as lc
from . import learn_lessons as ll
from . import learn_quiz as lq
from . import local_ja as lj
from . import local_talk as lt
from . import local_words as lw
from .llm import (AskAnswer, AskExample, CoachFix, CoachResult, CoachTip, DebriefResult, DrillItem, DrillSet, Gloss,
                  ReadingPassage, ReadingQuestion, RetellResult)

Pair = Tuple[str, str]
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
_LEVEL = re.compile(r"CEFR (?:about )?(A1|A2|B1|B2|C1|C2)\b")
_STOP = {"a", "an", "the", "is", "are", "was", "were", "be", "been", "am", "to", "of", "in", "on", "at", "and", "or",
         "but", "so", "it", "its", "it's", "this", "that", "these", "those", "he", "she", "they", "we", "i", "you",
         "his", "her", "their", "our", "my", "your", "me", "him", "them", "us", "for", "with", "from", "by", "as",
         "very", "there", "do", "does", "did", "not", "have", "has", "had", "will", "would", "can", "could", "then",
         "what", "who", "when", "where", "how", "why", "if", "about", "into", "up", "out", "just", "too", "also",
         "i'm", "i've", "i'll", "i'd", "you're", "don't", "didn't", "doesn't", "can't", "that's", "there's", "some"}
_WEAK = {"please", "get", "got", "thank", "thanks", "yes", "no", "okay", "ok", "sure", "really", "all", "one",
         "here", "let", "let's", "like", "say", "said", "go", "going", "make", "want", "need", "know", "think"}


def level_of(system: str, default: str = "A2") -> str:
    m = _LEVEL.search(str(system or ""))
    return m.group(1) if m else default


def _clean(s: Any, limit: int = 400) -> str:
    return " ".join(str(s or "").replace("’", "'").split())[:limit]


def _fold(text: str) -> str:
    """café → cafe のように、アクセント記号を外す(言い直しの café と cafe を同じ語に数える)。"""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z][a-z']*", _fold(str(text or "").lower().replace("’", "'")))


def _sentences(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", str(text or "")) if p.strip()]


def _has(text: str, kw: str) -> bool:
    return re.search(r"(?<![a-z0-9'])" + re.escape(kw.lower()) + r"(?![a-z0-9'])", text) is not None


def _lemmas(words: Iterable[str]) -> Set[str]:
    out: Set[str] = set()
    for w in words:
        out.update(lt.lemma_candidates(w))
    return out


def _content(text: str) -> List[str]:
    return [w for w in _words(text) if w not in _STOP and len(w) > 1]


def _keywords(text: str) -> List[str]:
    """大事な点の言葉(よく使う語・あいさつの語を除く)。"""
    return list(dict.fromkeys(w for w in _content(text) if w not in _WEAK))


def learner_lines(text: str) -> List[str]:
    lines = [ln.split(":", 1)[1].strip() for ln in str(text or "").splitlines() if ln.lower().startswith("learner:")]
    return [ln for ln in lines if ln]


def _fixes(found: Sequence[Dict[str, str]]) -> List[CoachFix]:
    return [CoachFix(original=c["original"], corrected=c["corrected"], explanation=c["explanation"]) for c in found]


def check_lines(lines: Sequence[str], limit: int) -> List[Dict[str, str]]:
    """行ごとに決まりで確かめる(同じ直しは 1 回だけ)。original はその行からそのまま。"""
    out: List[Dict[str, str]] = []
    seen: Set[Tuple[str, str]] = set()
    for ln in lines:
        for c in grammar.check(ln, limit=limit):
            key = (c["original"].lower(), c["corrected"].lower())
            if key not in seen:
                seen.add(key)
                out.append(c)
            if len(out) >= limit:
                return out
    return out


# ---------------------------------------------------------------------------
# レベルの目安・よかったところ・もっと自然な言い方
# ---------------------------------------------------------------------------
_CONNECT = ("because", "but", "so", "and then", "when", "if", "after", "before", "also", "actually", "then")
_ADVANCED = ("although", "though", "however", "while", "unless", "whether", "which", "whose", "would have",
             "could have", "should have", "had been", "have been", "has been", "used to", "if i were", "might",
             "instead", "until", "even though")


def estimate_level(text: str, errors: int = 0) -> str:
    """書いた・話した英語のレベルの目安。控えめに(短すぎると unknown、C1 以上は出さない)。"""
    words = _words(text)
    n = len(words)
    if n < 6:
        return "unknown"
    sents = [s for s in _sentences(text) if _words(s)] or [text]
    avg = n / len(sents)
    low = " " + " ".join(words) + " "
    conn = sum(1 for c in _CONNECT if f" {c} " in low)
    adv = sum(1 for c in _ADVANCED if f" {c} " in low)
    past = re.search(r" (went|ate|saw|was|were|had|did|made|got|took|bought|met|\w+ed) ", low) is not None
    future = re.search(r" (will|going to|i'll|we'll|gonna) ", low) is not None
    perfect = re.search(r" (have|has|i've|we've|you've) (been|seen|done|gone|eaten|made|had|\w+ed) ", low) is not None
    score = int(avg >= 6) + int(avg >= 9) + int(avg >= 13) + int(conn >= 1) + int(conn >= 3) \
        + int((past and future) or perfect) + int(adv >= 1) + int(adv >= 3) + int(n >= 60 and len(set(words)) / n >= 0.55)
    rate = errors / len(sents)
    score -= int(rate >= 0.5) + int(rate >= 1)
    return "A1" if score <= 1 else "A2" if score <= 3 else "B1" if score <= 5 else "B2"


_PAST_OK = re.compile(r"\b(went|ate|saw|bought|made|met|had|got|took|watched|played|visited|cooked|studied|enjoyed|"
                      r"talked|walked|stayed|tried|finished|learned|wrote|found|gave|came|felt)\b", re.I)
_THIRD_OK = re.compile(r"\b(?:he|she|my (?:mother|father|mom|dad|brother|sister|wife|husband|son|daughter|friend|boss))\s+"
                       r"(likes|lives|works|plays|goes|has|wants|watches|studies|loves|needs|knows|teaches|speaks)\b",
                       re.I)
_FEEL_WORDS = ("happy", "glad", "excited", "sad", "tired", "nervous", "surprised", "proud", "worried", "relaxed",
               "fun", "great", "love", "enjoyed")
_POLITE = re.compile(r"\b(please|could you|could i|would you|may i|i'd like|thank you|thanks|excuse me)\b", re.I)
# 文をつなぐ言葉(so much の so・When is …? の when・after school の after は数えない)
_JOIN = [("because", r"\bbecause\b"), ("but", r"\bbut\b"),
         ("so", r"(?:,\s*so\b|\bso (?:i|we|you|he|she|it|they|my|that|there)\b)"),
         ("when", r"\bwhen (?:i|we|you|he|she|it|they|my)\b(?![^.!?]*\?)"),
         ("if", r"\bif (?:i|we|you|he|she|it|they|my|there)\b"), ("and then", r"\band then\b"),
         ("after", r"\bafter (?:i|we|you|he|she|they)\b"), ("before", r"\bbefore (?:i|we|you|he|she|they)\b")]


def joined_with(text: str) -> str:
    """文をつなぐのに使った言葉(なければ "")。"""
    t = str(text or "").replace("’", "'")
    return next((c for c, rx in _JOIN if re.search(rx, t, re.I)), "")


def good_points(text: str, found: Sequence[Dict[str, str]], spoken: bool = False) -> List[str]:
    """具体的によかったところ(多くて 2 つ。決まった形をほめ、なければ量をほめる)。"""
    pats = {c["pattern"] for c in found}
    words = _words(text)
    low = " " + " ".join(words) + " "
    out: List[str] = []
    if not spoken and is_email(text):
        out.append("メールの形(宛名と結びのあいさつ)がきちんと書けています。")
    m = _THIRD_OK.search(text)
    if m and "third-person -s" not in pats:
        out.append(f"he / she のあとの動詞に -s を付けられています({m.group(1)})。")
    m = _PAST_OK.search(text)
    if m and not pats & {"base form", "past tense"}:
        out.append(f"過去のことを過去形で言えています({m.group(1)})。")
    conn = joined_with(text)
    if conn:
        out.append(f"{conn} を使って、文をつなげられています。")
    if spoken and _POLITE.search(text):
        out.append("please や Could you 〜? などで、ていねいに話せています。")
    if "?" in text:
        out.append("相手に質問できています。")
    if " i think " in low:
        out.append("I think で自分の考えを言えています。")
    feel = next((w for w in _FEEL_WORDS if f" {w} " in low), "")
    if feel:
        out.append(f"気持ちを言葉にできています({feel})。")
    if len(words) >= 30:
        out.append("たくさん話せました。" if spoken else "たくさん書けました。")
    if len(words) >= 5:
        out.append("最後まで英語でやりとりできました。" if spoken else "最後まで英語で書けました。")
    return list(dict.fromkeys(out))[:2]


# 正しいけれど、もっと自然な言い方がある文(文全体で見る。{1} は丸かっこの中)
MORE_BETTER: List[Tuple[str, str, str]] = [
    (r"^i enjoyed\.?!?$", "I had a great time!", "enjoy のあとには楽しんだもの(it など)が要ります。I had a great time! が自然です。"),
    (r"^let'?s enjoy[.!]*$", "Let's have fun!", "Let's enjoy! だけでは何を楽しむのか伝わりません。Let's have fun! が自然です。"),
    (r"^see you again[.!]*$", "See you soon!", "See you again はしばらく会えないときの言い方。ふだんは See you! / See you soon! です。"),
    (r"^i'?m fine,? thank you[.,]? and you\??$", "I'm good, thanks! How about you?",
     "教科書の言い方より、こちらのほうが自然に聞こえます。"),
    (r"^what'?s your hobby\??$", "What do you like to do in your free time?",
     "hobby は本格的な趣味に聞こえます。ふだんはこの聞き方がよく使われます。"),
    (r"^my hobby is (\w+ing)\.?$", "I enjoy {1} in my free time.",
     "My hobby is 〜 は少しかたく聞こえます。I enjoy 〜 / I'm into 〜 も使えます。"),
    (r"^(?:please )?teach me (.+?)[.?]?$", "Could you tell me {1}?", "情報を教えてもらうときは teach ではなく tell を使います。"),
    (r"^it was very very (\w+)[.!]*$", "It was really, really {1}!", "very very より really や so を使うと自然です。"),
    (r"^i can'?t speak english[.!]*$", "My English isn't very good yet.", "話せているので、こう言うと前向きに聞こえます。"),
]
# ロールプレイ(お店など)で、ていねいに聞こえる言い方
POLITE_BETTER: List[Tuple[str, str, str]] = [
    (r"^i want (?!to\b|(?:pay|go|eat|drink|buy|get|have|see|watch|try|take|make|do|order|sit|stay|leave|come|know|"
     r"ask|check|use|cancel|return|book|reserve|find|send|call|talk|speak|move|start|visit|wait|keep|pick|put)\b)(.+?)[.!]?$",
     "Could I get {1}, please?", "お店では I want 〜 より Could I get 〜, please? がていねいです。"),
    (r"^i want to (.+?)[.!]?$", "I'd like to {1}.", "I want to 〜 より I'd like to 〜 のほうがていねいです。"),
    (r"^give me (.+?)[.!]?$", "Could I have {1}, please?", "Give me 〜 は命令に聞こえます。Could I have 〜, please? を使いましょう。"),
    (r"^(?:what|huh)\??$", "Sorry, could you say that again?", "What? は失礼に聞こえることも。Sorry? や Could you say that again? が安心です。"),
    (r"^(?:again|one more time|once more)(?: please)?[.!]?$", "Could you say that again, please?", "文にして頼むと、ていねいに聞こえます。"),
    (r"^i don'?t understand[.!]?$", "Sorry, I didn't catch that.", "聞き取れなかったときは I didn't catch that. が自然です。"),
]
_OFFER = re.compile(r"\b(would you like|do you want|anything else|can i get you|do you need|how about)\b", re.I)


def better_lines(lines: Sequence[str], polite: bool = False, before: Optional[Sequence[str]] = None,
                 limit: int = 3) -> List[Tuple[str, str, str]]:
    """もっと自然な言い方 (元の文, よりよい言い方, 説明)。before = それぞれの行の直前の相手の行(ロールプレイ)。"""
    rules = (POLITE_BETTER if polite else []) + MORE_BETTER + lt.UPGRADES
    out: List[Tuple[str, str, str]] = []
    seen: Set[str] = set()
    for i, line in enumerate(lines):
        prev = before[i] if before and i < len(before) else ""
        for s in _sentences(line):
            s2 = _clean(s)
            if not s2 or s2.lower() in seen or grammar.check(s2, limit=1):
                continue
            got: Optional[Tuple[str, str, str]] = None
            if polite and _OFFER.search(prev or ""):
                if re.match(r"^(?:no|nope)[.!]?$", s2, re.I):
                    got = (s2, "No, thank you.", "すすめられて断るときは No, thank you. とていねいに。")
                elif re.match(r"^(?:yes|yeah)[.!]?$", s2, re.I):
                    got = (s2, "Yes, please.", "すすめられて受けるときは Yes, please. と言いましょう。")
            if got is None:
                for rx, better, why in rules:
                    m = re.match(rx, s2, re.I)
                    if m and m.groups() and (len(m.group(1).split()) > 4
                                             or re.search(r"\b(because|and|but|so|when|if)\b", m.group(1), re.I)):
                        break                     # 長い文・つないだ文はそのままがよい
                    if m:
                        b = better.replace("{1}", m.group(1) if m.groups() else "")
                        if b.lower() != s2.lower():
                            got = (s2, b, why)
                        break
            if got:
                seen.add(s2.lower())
                out.append(got)
                if len(out) >= limit:
                    return out
    return out


# ---------------------------------------------------------------------------
# 添削(英作文・ロールプレイのふり返り)
# ---------------------------------------------------------------------------
_POS = ("fun", "happy", "great", "good", "nice", "love", "enjoyed", "amazing", "wonderful", "delicious", "excited",
        "glad", "beautiful", "best", "interesting", "relaxed", "proud")
_NEG = ("sad", "tired", "bad", "sick", "angry", "hard", "difficult", "lonely", "worried", "stressed", "terrible",
        "boring", "lost", "hurt", "cold", "upset", "nervous")
TOPIC_COMMENT = {
    "food": "Now I'm hungry!", "cooking": "I wish I could taste it!", "cafe": "That sounds like a cozy time.",
    "travel": "I'd love to go there someday.", "music": "Now I want to listen to it too!",
    "movies": "Now I want to watch it!", "books": "I love a good story.", "games": "That sounds like a fun game!",
    "sports": "That sounds like great exercise!", "animals": "Animals make everything better.",
    "work": "Work can be a lot. You're doing great.", "school": "Keep up the good work!",
    "family": "They sound lovely.", "weekend": "What a nice weekend!", "seasons": "I love that kind of weather.",
    "nature": "That sounds so relaxing.", "health": "Take good care of yourself!", "shopping": "Nice find!",
    "english": "Your English practice is paying off!", "holidays": "That sounds like a special day.",
    "future": "I hope your dream comes true!", "memories": "What a nice memory.",
    "hometown": "It sounds like a nice place.", "fashion": "That sounds stylish!", "tech": "That sounds useful!",
}


_EMAIL_HEAD = re.compile(r"^\s*(?:dear|hi|hello|hey)\s+[A-Za-z][\w.]*(?:\s+[A-Za-z][\w.]*)?\s*,", re.I)
_EMAIL_SIGN = re.compile(r"\b(?i:best regards|kind regards|warm regards|regards|sincerely|best wishes|best|cheers|thanks|"
                         r"thank you|take care),?\s+[A-Z][a-z]+\.?\s*$")


def is_email(text: str) -> bool:
    """メールの形(宛名で始まり、結びのあいさつと名前で終わる)か。"""
    t = str(text or "").strip()
    return bool(_EMAIL_HEAD.search(t)) and bool(_EMAIL_SIGN.search(t))


def writing_comment(text: str) -> str:
    """英作文へのひとこと(友だちとして、内容に。やさしい英語で 1〜2 文)。"""
    low = " " + " ".join(_words(text)) + " "
    pos = sum(1 for w in _POS if f" {w} " in low)
    neg = sum(1 for w in _NEG if f" {w} " in low)
    if is_email(text):
        return "Thanks for the email! It's clear and polite."
    if neg > pos and (" english " in low or lt.find_topic(text) == "english"):
        return "Thanks for sharing. English can be hard, but you're making progress. Keep going!"
    if neg > pos:
        second = "I hope tomorrow is a better day!" if _PAST_OK.search(text) else "I'm here if you want to talk."
        return f"Thanks for sharing. That sounds tough. {second}"
    first = "Thanks for sharing! That sounds really nice." if pos else "Thanks for writing! I enjoyed reading it."
    second = TOPIC_COMMENT.get(lt.find_topic(text), "")
    if not second and re.search(r" (will|going to|tomorrow|next week|next month|someday) ", low):
        second = "Good luck with your plans!"
    return f"{first} {second}".strip()


def roleplay_comment(lines: Sequence[str], found: Sequence[Dict[str, str]]) -> str:
    """ロールプレイ全体へのひとこと(日本語で 2〜3 文: ようす・直し・次のコツ)。"""
    words = sum(len(_words(ln)) for ln in lines)
    first = f"{len(lines)} 回、英語でやりとりできました。" if words >= 8 else "短くても大丈夫。次はもう一言足してみましょう。"
    second = ("決まりで見つかる間違いはありませんでした。" if not found
              else f"直したいところが {len(found)} つあります。下の直し方を確かめましょう。")
    joined = " ".join(lines)
    if not _POLITE.search(joined):
        tip = "次は please や Could I 〜? を使うと、よりていねいに聞こえます。"
    elif words / max(1, len(lines)) < 4:
        tip = "次は答えに理由や数を 1 つ足して、文で言ってみましょう。"
    elif "?" not in joined:
        tip = "次は自分からも質問を 1 つしてみましょう(Do you have 〜? / Could you 〜?)。"
    else:
        tip = "この調子で、ほかの場面にも挑戦してみましょう。"
    return first + second + tip


def _transcript(text: str) -> Tuple[List[str], List[str]]:
    """ロールプレイの台本 → (学習者の行, その直前の相手の行)。"""
    lines, before, prev = [], [], ""
    for ln in str(text or "").splitlines():
        who, _, said = ln.partition(":")
        said = said.strip()
        if not said:
            continue
        if who.strip().lower() == "learner":
            lines.append(said)
            before.append(prev)
        else:
            prev = said
    return lines, before


def coach(system: str, text: str) -> CoachResult:
    """英作文の添削・ロールプレイのふり返り(決まりで直し、言い換え・よかったところ・ひとこと・レベルを足す)。"""
    if "role-play" in str(system or "").lower():
        lines, before = _transcript(text)
        lines = lines or [str(text or "")]
        found = check_lines(lines, 8)
        better = better_lines(lines, polite=True, before=before)
        joined = " ".join(lines)
        return CoachResult(corrected_text="", corrections=_fixes(found),
                           better=[CoachTip(original=o, better=b, explanation=w) for o, b, w in better],
                           good_points=good_points(joined, found, spoken=True), comment=roleplay_comment(lines, found),
                           level=estimate_level(joined, len(found)))
    learner = str(text or "")
    found = grammar.check(learner, limit=8)
    errors = len(found)
    # 大文字だけの直し(i → I・english → English・文の頭)は、文法の直しのあとに 3 つまで
    seen = {(c["original"], c["corrected"]) for c in found}
    caps: List[Dict[str, str]] = []
    for c in grammar.check(learner, limit=16, case=True):
        k = (c["original"], c["corrected"])
        if c["original"].lower() == c["corrected"].lower() and k not in seen:   # 同じ直しは 1 回だけ
            seen.add(k)
            caps.append(c)
    found += caps[:max(0, min(3, 8 - len(found)))]
    corrected = "\n".join(grammar.fix(ln, case=True) for ln in learner.splitlines()) if found else ""
    better = better_lines(_sentences(corrected or learner))
    level = estimate_level(learner, errors)
    if is_email(learner) and level == "A1" and errors <= 1:
        level = "A2"                                # 宛名・結びのあるメールが書ける
    return CoachResult(corrected_text=corrected, corrections=_fixes(found),
                       better=[CoachTip(original=o, better=b, explanation=w) for o, b, w in better],
                       good_points=good_points(learner, found), comment=writing_comment(learner), level=level)


# ---------------------------------------------------------------------------
# ロールプレイの相手役
# ---------------------------------------------------------------------------
# 自分で書いた場面のための、よくある流れ
GENERIC_SCENES: Dict[str, Dict[str, Any]] = {
    "food": {"title": "食事の注文", "role": "店員", "steps": [
        {"navi": "Hi, welcome! How many people?", "ja": "いらっしゃいませ! 何名様ですか?", "task": "人数を伝える",
         "expect": [["one", "two", "three", "four", "five", "six", "just me", "alone", "people", "person", "of us",
                     "myself", "1", "2", "3", "4"]], "model": "Two people, please."},
        {"navi": "Right this way. Here's the menu. What would you like?", "ja": "こちらへどうぞ。メニューです。何になさいますか?",
         "task": "食べたいものを注文する", "free": True, "model": "I'd like the ramen, please."},
        {"navi": "Good choice! Would you like something to drink?", "ja": "いいですね! お飲み物はいかがですか?",
         "task": "飲み物を頼む、またはいらないと伝える", "free": True, "model": "Just water, please."},
        {"navi": "Here you are. Enjoy your meal!", "ja": "お待たせしました。ごゆっくりどうぞ!", "task": "お礼を言う",
         "expect": [["thank", "thanks", "looks", "great", "delicious", "good", "nice"]], "model": "Thank you! It looks delicious."},
        {"navi": "How was everything?", "ja": "お味はいかがでしたか?", "task": "感想を言って、会計を頼む", "free": True,
         "model": "It was really good. Can I have the check, please?"},
        {"navi": "Thank you! That'll be twenty dollars. Cash or card?", "ja": "ありがとうございます。20 ドルです。現金ですか、カードですか?",
         "task": "支払い方法を伝える", "expect": [["card", "cash", "credit", "phone", "pay"]], "model": "Card, please."},
    ]},
    "shop": {"title": "買い物", "role": "店員", "steps": [
        {"navi": "Hi! Can I help you find something?", "ja": "いらっしゃいませ! 何かお探しですか?", "task": "探しているものを伝える",
         "free": True, "model": "Yes, I'm looking for a gift for my friend."},
        {"navi": "Sure. Do you have anything in mind?", "ja": "かしこまりました。何かお考えのものはありますか?",
         "task": "どんなものがいいか伝える", "free": True, "model": "Something small, like a mug or a bag."},
        {"navi": "How about this one? It's very popular.", "ja": "こちらはいかがですか? とても人気があるんです。",
         "task": "値段をたずねる、または感想を言う", "free": True, "model": "It's nice. How much is it?"},
        {"navi": "It's fifteen dollars. Would you like it?", "ja": "15 ドルです。こちらになさいますか?", "task": "買うかどうか伝える",
         "free": True, "model": "Yes, I'll take it."},
        {"navi": "Great. Would you like a gift bag?", "ja": "ありがとうございます。ギフト用の袋はおつけしますか?", "task": "答える",
         "free": True, "model": "Yes, please. Thank you."},
    ]},
    "talk": {"title": "会話", "role": "相手", "steps": [
        {"navi": "Hi! Nice to see you. How are you today?", "ja": "こんにちは! 会えてうれしいです。今日の調子はどうですか?",
         "task": "あいさつを返す", "free": True, "model": "I'm good, thanks. How about you?"},
        {"navi": "I'm doing well, thanks. So, what can I do for you today?", "ja": "元気です、ありがとう。それで、今日はどうしましたか?",
         "task": "用件を伝える", "free": True, "model": "I'd like to ask you about something."},
        {"navi": "I see. Can you tell me a little more?", "ja": "なるほど。もう少しくわしく教えてもらえますか?", "task": "くわしく話す",
         "free": True, "model": "Sure. It's about my plans for next week."},
        {"navi": "Got it. Is there anything else?", "ja": "わかりました。ほかに何かありますか?", "task": "ほかにあるか答える",
         "free": True, "model": "No, that's all. Thank you."},
        {"navi": "It was nice talking with you. Have a good day!", "ja": "お話しできてよかったです。よい一日を!", "task": "あいさつする",
         "expect": [["thank", "thanks", "you too", "bye", "see you"]], "model": "Thanks, you too!"},
    ]},
}
# 自分で書いた場面 → 近い台本(上から順に見る。細かい場面を先に)
FREE_MAP: List[Tuple[Tuple[str, ...], str]] = [
    (("入国", "immigration", "passport control"), "immigration"),
    (("チェックイン", "check-in", "check in", "搭乗", "空港", "airport", "flight", "飛行機"), "airport"),
    (("落とし物", "忘れ物", "なくし", "遺失物", "lost and found", "left my"), "lost"),
    (("道", "行き方", "迷", "directions", "the way", "lost my way"), "directions"),
    (("ホテル", "hotel"), "hotel"),
    (("苦情", "クレーム", "complain", "broken"), "complaint"),
    (("予約", "reservation", "reserve", "book a table"), "restaurant"),
    (("病院", "医者", "症状", "doctor", "hospital", "clinic"), "doctor"),
    (("薬", "pharmacy", "drugstore", "medicine"), "pharmacy"),
    (("交換", "返品", "return", "exchange", "refund"), "return"),
    (("同僚", "職場", "雑談", "coworker", "colleague", "office"), "monday"),
    (("遅刻", "遅れ", "late"), "late"),
    (("面接", "interview"), "interview"),
    (("会議", "meeting"), "meeting"),
    (("誘", "映画", "invite", "movie"), "invite"),
    (("週末", "weekend"), "weekend"),
    (("タクシー", "taxi", "cab"), "taxi"),
    (("切符", "駅", "電車", "ticket", "station", "train"), "station"),
    (("美容院", "髪", "haircut", "hair", "salon", "barber"), "hair"),
    (("ピザ", "デリバリー", "出前", "pizza", "delivery"), "delivery"),
    (("試着", "服", "clothes", "shirt", "jacket", "fitting"), "clothes"),
    (("近所", "neighbor", "neighbour"), "neighbor"),
    (("自己紹介", "パーティー", "はじめまして", "初対面", "introduce", "party"), "intro"),
    (("カフェ", "コーヒー", "喫茶", "cafe", "café", "coffee", "latte"), "cafe"),
    (("レストラン", "注文", "ラーメン", "寿司", "食堂", "ハンバーガー", "居酒屋", "restaurant", "order", "ramen", "sushi",
      "burger", "menu", "lunch", "dinner"), "food"),
    (("買い物", "お店", "お土産", "プレゼント", "shop", "store", "souvenir", "buy", "gift"), "shop"),
]
_NOTE = re.compile(r"\[[^\]]*\]")
_REPEAT = re.compile(r"\b(sorry\??$|pardon|say (?:that|it) again|one more time|once more|repeat|again\??$|slowly|"
                     r"didn't catch|what did you say)", re.I)
_LEAVE = re.compile(r"\b(bye|goodbye|good-bye|see you|gotta go|have to go|i'm done|let's stop|stop here)\b", re.I)
_SAY_AGAIN = "Sure, no problem. "
_HINT_SAY = "Here's a hint: "
_HELP = re.compile(r"^(?:help|help me|hint|a hint|hint,? please|ヒント|たすけて|助けて)[.!?!?]*$|"
                   r"\b(?:give me|can i (?:have|get)|could i (?:have|get)|i need|any) (?:a |another |some )?hints?\b|"
                   r"^i(?:'m| am) stuck[.!?]*$|ヒントを?(?:ください|ちょうだい|教えて)|"
                   r"\bwhat (?:should|can|do) i say\b|\bi don'?t know what to say\b|なんて言えば|何て言えば|どう言えば", re.I)


def _key_in(key: str, text: str) -> bool:
    """場面の手がかりの言葉があるか(英語は単語の区切りで。chocolate の late・chair の hair に当たらない)。"""
    k = key.lower()
    if re.search(r"[a-z]", k):
        return re.search(r"(?<![a-z])" + re.escape(k) + r"(?:s|es)?(?![a-z])", text) is not None
    return k in text


def scene_for(system: str) -> Dict[str, Any]:
    """ロールプレイの指示から場面(台本の場面か、近い台本・よくある流れ)。"""
    m = re.search(r"^Situation: (.*)$", system, re.M)
    sit = m.group(1).strip() if m else ""
    for s in lc.SCENARIOS:
        if sit.startswith(s["title"] + ". ") or sit == s["title"] + ".":
            return {"id": s["id"], "steps": s["steps"]}
    m = re.search(r"^You play: (.*?)\. The learner plays themselves\.", system, re.M)
    role = m.group(1) if m and "choose a fitting role" not in m.group(1) else ""
    text = (sit.rstrip(". ") + " " + role).lower()
    for keys, sid in FREE_MAP:
        if any(_key_in(k, text) for k in keys):
            if sid in GENERIC_SCENES:
                return {"id": sid, "steps": GENERIC_SCENES[sid]["steps"]}
            return {"id": sid, "steps": lc.scenario_by_id(sid)["steps"]}
    return {"id": "talk", "steps": GENERIC_SCENES["talk"]["steps"]}


def step_ok(step: Dict[str, Any], said: str) -> bool:
    """台本の 1 段に答えられたか(決まった言葉が入っているか。自由に答える段は英語が 1 語あれば)。"""
    low = " ".join(str(said or "").lower().replace("’", "'").split())
    if step.get("free") or not step.get("expect"):
        return len(_words(low)) >= 1
    return all(any(_has(low, k) for k in g) for g in step["expect"])


def _text_of(m: Dict[str, Any]) -> str:
    c = m.get("content", "")
    if isinstance(c, list):
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    return str(c or "")


def _closing(said: str) -> str:
    low = said.lower()
    if "thank" in low:
        return "You're welcome! Take care."
    if re.search(r"\b(sure|love to|sounds good|great|yes|okay|ok|let's)\b", low):
        return "Great! See you soon."
    if _LEAVE.search(low):
        return "Bye! Take care."
    return "Take care! Bye."


def roleplay_reply(system: str, messages: Sequence[Dict[str, Any]], rng: Optional[random.Random] = None) -> str:
    """ロールプレイの相手役の 1 行(台本の流れで。終わるときは最後に [END])。"""
    steps = scene_for(str(system or ""))["steps"]
    said = [(m.get("role"), _text_of(m)) for m in messages]
    mine = [t for r, t in said if r == "assistant"]
    last = _clean(_NOTE.sub(" ", said[-1][1])) if said and said[-1][0] == "user" else ""
    silent = bool(said) and said[-1][0] == "user" and "[The learner is silent" in said[-1][1] and not last
    if not mine:                                  # 最初のひとこと(先に話しかけられたら、答えになっていれば次の段へ)
        if last and not steps[0].get("free") and step_ok(steps[0], last) and len(steps) > 1:
            return _advance(steps, 0, last)
        return steps[0]["navi"]
    cur = max((i for i, st in enumerate(steps) if st["navi"] in mine[-1]), default=-1)
    if cur < 0:                                   # 台本の行が見つからない(前の版の会話など): 最後に言った段から
        cur = max((i for i, st in enumerate(steps) for t in mine if st["navi"] in t), default=0)
    st = steps[cur]
    tries = sum(1 for t in mine if st["navi"] in t and not t.startswith((_SAY_AGAIN, _HINT_SAY)))
    if last and _LEAVE.search(last) and cur < len(steps) - 1:
        return "Oh, okay. " + _closing(last) + " [END]"
    if silent:
        return ("Take your time. " + st["navi"]) if tries < 2 else _advance(steps, cur, "", "Okay. ")
    if last and _HELP.search(last):              # 言い方がわからない: 例を 1 つ
        model = st.get("model")
        return (f"{_HINT_SAY}you can say \"{model}\" {st['navi']}" if model else "Take your time. " + st["navi"])
    if last and _REPEAT.search(last) and not step_ok(st, last):
        return _SAY_AGAIN + st["navi"]
    if lj.has_japanese(last) and not _words(last):
        return ("Sorry, I only speak English. " + st["navi"]) if tries < 2 else _advance(steps, cur, "", "Okay. ")
    if step_ok(st, last):
        return _advance(steps, cur, last)
    if tries >= 2:
        return _advance(steps, cur, "", "Okay. ")
    return "Sorry, I didn't quite catch that. " + st["navi"]


def _advance(steps: Sequence[Dict[str, Any]], cur: int, last: str, prefix: str = "") -> str:
    """次の段へ(同じ答えで次の段にも答えていれば、その段は飛ばす)。最後なら締めくくって [END]。"""
    nxt = cur + 1
    while last and nxt < len(steps) - 1 and not steps[nxt].get("free") and step_ok(steps[nxt], last):
        nxt += 1
    if nxt >= len(steps):
        return _closing(last) + " [END]"
    line = steps[nxt]["navi"]
    if last and "thank" in last.lower() and not re.match(r"(you're welcome|no problem|my pleasure)", line, re.I):
        prefix = "You're welcome! " + prefix
    return (prefix + line).strip()


# ---------------------------------------------------------------------------
# 読み物(書き下ろし)
# lines = (英語, 日本語)、questions = (質問, 選択肢(最初が正解), 説明)、points = リテリングで言えるとよいこと
# ---------------------------------------------------------------------------
READINGS: List[Dict[str, Any]] = [
    {"id": "bike", "kind": "story", "level": "A1", "title": "Mika's New Bike", "tags": "bike birthday park father sports",
     "lines": [("Mika is ten years old.", "ミカは 10 歳です。"),
               ("On her birthday, her father gave her a new blue bike.", "誕生日に、お父さんが新しい青い自転車をくれました。"),
               ("Mika could not ride it well at first.", "最初、ミカはうまく乗れませんでした。"),
               ("She fell down three times in the park.", "公園で 3 回転びました。"),
               ("Her father held the back of the bike and said, \"Don't look down. Look ahead!\"",
                "お父さんは自転車の後ろを持って、「下を見ないで。前を見て!」と言いました。"),
               ("Mika tried again and again.", "ミカは何度も挑戦しました。"),
               ("In the evening, she rode all the way around the park by herself.", "夕方には、ひとりで公園を一周できました。"),
               ("\"I did it!\" she shouted.", "「できた!」とミカは叫びました。"),
               ("Now she rides her bike to her friend's house every weekend.", "今では毎週末、自転車で友だちの家に行きます。")],
     "glossary": [("bike", "自転車"), ("at first", "最初は"), ("fell down", "転んだ"), ("ahead", "前を・前方を"),
                  ("by herself", "ひとりで"), ("shouted", "叫んだ")],
     "questions": [("Who gave Mika the bike?", ["Her father", "Her friend", "Her teacher"], "お父さんが誕生日にくれました。"),
                   ("What happened in the park at first?", ["She fell down three times.", "She lost her bike.", "She met a friend."],
                    "最初は 3 回転びました。"),
                   ("Where does Mika ride her bike every weekend?", ["To her friend's house", "To school", "To the station"],
                    "毎週末、自転車で友だちの家に行きます。")],
     "points": ["Mika got a new bike for her birthday.", "She fell down at first.", "Her father helped her.",
                "She learned to ride by herself."]},
    {"id": "rain", "kind": "diary", "level": "A1", "title": "A Rainy Sunday", "tags": "rain weekend home cooking movies sister",
     "lines": [("Sunday, June 9", "6 月 9 日(日)"),
               ("It rained all day today, so I stayed home.", "今日は一日じゅう雨だったので、家にいました。"),
               ("In the morning, I made pancakes with my sister.", "朝は妹とパンケーキを作りました。"),
               ("They were a little burnt, but they tasted good.", "少しこげたけど、おいしかったです。"),
               ("After lunch, we watched an old movie on TV.", "昼ごはんのあと、テレビで古い映画を見ました。"),
               ("It was funny, and we laughed a lot.", "おもしろくて、たくさん笑いました。"),
               ("In the evening, I read a book and listened to the rain.", "夕方は本を読んで、雨の音を聞きました。"),
               ("I like rainy days like this.", "こんな雨の日が好きです。"),
               ("Tomorrow I want to go to the park if it is sunny.", "明日、晴れたら公園に行きたいです。")],
     "glossary": [("all day", "一日じゅう"), ("stayed home", "家にいた"), ("burnt", "こげた"), ("tasted", "〜な味がした"),
                  ("laughed", "笑った"), ("sunny", "晴れた")],
     "questions": [("Why did the writer stay home?", ["Because it rained", "Because she was sick", "Because she had work"],
                    "一日じゅう雨だったからです。"),
                   ("What did they make in the morning?", ["Pancakes", "Cookies", "Curry"], "朝、妹とパンケーキを作りました。"),
                   ("What does the writer want to do tomorrow?", ["Go to the park", "Watch a movie", "Make pancakes again"],
                    "晴れたら公園に行きたいと書いています。")],
     "points": ["It rained, so the writer stayed home.", "She made pancakes with her sister.", "They watched a funny movie.",
                "She wants to go to the park tomorrow."]},
    {"id": "lunch", "kind": "dialog", "level": "A1", "title": "Lunch Plans", "tags": "food lunch ramen sushi friends station",
     "lines": [("Ken: Hey, Emma! Are you hungry?", "ケン: やあ、エマ! おなかすいてる?"),
               ("Emma: Yes, I'm starving. Let's get lunch.", "エマ: うん、ぺこぺこ。お昼を食べに行こう。"),
               ("Ken: Do you want ramen or sushi?", "ケン: ラーメンとお寿司、どっちがいい?"),
               ("Emma: Hmm, I had sushi yesterday. How about ramen?", "エマ: うーん、お寿司は昨日食べたんだ。ラーメンはどう?"),
               ("Ken: Sounds good. I know a great place near the station.", "ケン: いいね。駅の近くにすごくいい店を知ってるよ。"),
               ("Emma: Is it expensive?", "エマ: 高い?"),
               ("Ken: No, it's cheap, and the soup is amazing.", "ケン: ううん、安いし、スープが最高なんだ。"),
               ("Emma: Great! Let's go now before it gets crowded.", "エマ: いいね! 混む前にいま行こう。")],
     "glossary": [("starving", "おなかがぺこぺこ"), ("How about", "〜はどう?"), ("Sounds good", "いいね"),
                  ("expensive", "値段が高い"), ("cheap", "安い"), ("crowded", "混んでいる")],
     "questions": [("What did Emma eat yesterday?", ["Sushi", "Ramen", "Pizza"], "エマは昨日お寿司を食べました。"),
                   ("Where is the ramen place?", ["Near the station", "Near the school", "In the park"], "駅の近くにあります。"),
                   ("Why do they go now?", ["Before it gets crowded", "Because it closes soon", "Because Ken is late"],
                    "混む前に行こうと言っています。")],
     "points": ["Ken and Emma are hungry.", "Emma had sushi yesterday, so they choose ramen.",
                "Ken knows a cheap ramen place near the station.", "They go before it gets crowded."]},
    {"id": "catcafe", "kind": "article", "level": "A2", "title": "A Café with Cats", "tags": "cafe cats animals coffee town",
     "lines": [("There is a small café near Sakura Station.", "さくら駅の近くに小さなカフェがあります。"),
               ("It is not a normal café, because eight cats live there.", "ふつうのカフェではありません。猫が 8 匹住んでいるからです。"),
               ("Visitors can drink coffee and play with the cats.", "お客さんはコーヒーを飲みながら猫と遊べます。"),
               ("The owner, Ms. Tanaka, saved all of the cats from the street.", "店主の田中さんは、すべての猫を路上から保護しました。"),
               ("\"I want people to know that these cats need homes,\" she says.",
                "「この猫たちには家が必要だと知ってほしいんです」と彼女は言います。"),
               ("Since the café opened two years ago, twenty cats have found new families.",
                "2 年前に開店してから、20 匹の猫が新しい家族を見つけました。"),
               ("The café is open from 10 a.m. to 7 p.m., but it is closed on Wednesdays.",
                "営業は午前 10 時から午後 7 時まで。水曜日は休みです。"),
               ("On weekends, it is very crowded, so it is a good idea to come early.", "週末はとても混むので、早めに来るのがおすすめです。")],
     "glossary": [("normal", "ふつうの"), ("visitors", "訪れる人・お客さん"), ("owner", "店主・持ち主"), ("saved", "救った"),
                  ("homes", "住む家"), ("crowded", "混んでいる")],
     "questions": [("How many cats live in the café?", ["Eight", "Twenty", "Two"], "猫は 8 匹住んでいます。"),
                   ("Why did the owner start the café?", ["To help cats find homes", "To sell cat food", "To make a lot of money"],
                    "猫に家が必要だと知ってほしいからです。"),
                   ("When is the café closed?", ["On Wednesdays", "On weekends", "In the morning"], "水曜日が休みです。")],
     "points": ["A café near Sakura Station has eight cats.", "The owner saved the cats from the street.",
                "Twenty cats have found new families.", "It is closed on Wednesdays and crowded on weekends."]},
    {"id": "firstweek", "kind": "email", "level": "A2", "title": "My First Week at Work", "tags": "work job office boss mistake",
     "lines": [("Hi Lisa,", "リサへ"),
               ("How are you? I just finished my first week at my new job.", "元気? 新しい仕事の最初の 1 週間が終わったところだよ。"),
               ("The office is in a tall building, and I can see the sea from my desk.", "会社は高いビルにあって、机から海が見えるんだ。"),
               ("My coworkers are very kind, and they helped me a lot.", "同僚はとても親切で、たくさん助けてくれたよ。"),
               ("The work is a little difficult, but I'm learning something new every day.",
                "仕事は少し難しいけど、毎日新しいことを学んでいるよ。"),
               ("On Wednesday, I made a mistake in an email to a customer.", "水曜日に、お客さんへのメールでミスをしちゃった。"),
               ("I was really nervous, but my boss said, \"Don't worry. Everyone makes mistakes.\"",
                "すごく緊張したけど、上司が「心配しないで。だれでも間違えるよ」と言ってくれたんだ。"),
               ("I felt much better after that.", "それで、ずっと気が楽になったよ。"),
               ("Let's have dinner next weekend and talk more!", "来週末に夕食を食べて、もっと話そう!"),
               ("Best, Yuki", "ではまた、ユキより")],
     "glossary": [("coworkers", "同僚"), ("learning", "学んでいる"), ("customer", "お客さん"), ("mistake", "間違い"),
                  ("nervous", "緊張して"), ("felt much better", "ずっと気が楽になった")],
     "questions": [("What can Yuki see from the desk?", ["The sea", "A mountain", "A park"], "机から海が見えます。"),
                   ("What happened on Wednesday?", ["Yuki made a mistake in an email.", "Yuki was late for work.",
                                                    "Yuki met a new customer."], "お客さんへのメールでミスをしました。"),
                   ("What did the boss say?", ["Don't worry. Everyone makes mistakes.", "Please be careful next time.",
                                               "You can go home early."], "上司は「だれでも間違える」とはげましました。")],
     "points": ["Yuki finished the first week at a new job.", "The coworkers are kind and helpful.",
                "Yuki made a mistake in an email.", "The boss said everyone makes mistakes.",
                "Yuki wants to have dinner with Lisa."]},
    {"id": "umbrella", "kind": "story", "level": "A2", "title": "The Lost Umbrella", "tags": "train rain station grandmother lost",
     "lines": [("One rainy morning, Taro left his umbrella on the train.", "ある雨の朝、太郎は電車に傘を忘れました。"),
               ("It was a special umbrella, because it was a gift from his grandmother.",
                "それは特別な傘でした。おばあさんからの贈り物だったからです。"),
               ("He went to the lost and found office at the station.", "彼は駅の遺失物取扱所に行きました。"),
               ("The staff member asked, \"What color is it?\"", "係の人が「何色ですか?」とたずねました。"),
               ("\"It's dark green, with a wooden handle,\" Taro answered.", "「濃い緑で、持ち手が木なんです」と太郎は答えました。"),
               ("She checked the computer and made a phone call.", "係の人はコンピューターを確かめて、電話をかけました。"),
               ("\"Good news! Someone found it at the last station,\" she said.",
                "「よかったですね! 終点の駅でだれかが見つけてくれました」と彼女は言いました。"),
               ("Taro was so happy that he thanked her three times.", "太郎はとてもうれしくて、3 回もお礼を言いました。"),
               ("That evening, he called his grandmother and told her the story.", "その晩、彼はおばあさんに電話して、その話をしました。")],
     "glossary": [("left", "置き忘れた"), ("gift", "贈り物"), ("lost and found", "遺失物取扱所"), ("staff member", "係の人"),
                  ("wooden handle", "木の持ち手"), ("the last station", "終点")],
     "questions": [("Why was the umbrella special?", ["It was a gift from his grandmother.", "It was very expensive.",
                                                     "It was very big."], "おばあさんからの贈り物でした。"),
                   ("Where did someone find the umbrella?", ["At the last station", "At Taro's school", "In a café"],
                    "終点の駅で見つかりました。"),
                   ("What did Taro do that evening?", ["He called his grandmother.", "He bought a new umbrella.",
                                                       "He went to the station again."], "おばあさんに電話しました。")],
     "points": ["Taro left his umbrella on the train.", "The umbrella was a gift from his grandmother.",
                "Someone found it at the last station.", "Taro called his grandmother and told her the story."]},
    {"id": "kyoto", "kind": "diary", "level": "A2", "title": "A Weekend in Kyoto", "tags": "travel kyoto temple food japan tea",
     "lines": [("Saturday, October 12", "10 月 12 日(土)"),
               ("Today I visited Kyoto with my friend Aya.", "今日は友だちのアヤと京都に行きました。"),
               ("We took the bullet train early in the morning.", "朝早く新幹線に乗りました。"),
               ("First, we went to a famous temple on a hill.", "まず、丘の上の有名なお寺に行きました。"),
               ("There were many tourists, but the view of the city was beautiful.", "観光客がたくさんいましたが、街の眺めがきれいでした。"),
               ("For lunch, we ate tofu and drank green tea.", "お昼は豆腐を食べて、緑茶を飲みました。"),
               ("In the afternoon, we walked along a quiet river and took a lot of photos.",
                "午後は静かな川沿いを歩いて、写真をたくさん撮りました。"),
               ("My feet hurt a little, but it was a wonderful day.", "足が少し痛かったけど、すばらしい一日でした。"),
               ("I want to come back in spring to see the cherry blossoms.", "春にまた来て、桜を見たいです。")],
     "glossary": [("bullet train", "新幹線"), ("temple", "お寺"), ("tourists", "観光客"), ("view", "眺め"),
                  ("along", "〜に沿って"), ("cherry blossoms", "桜の花")],
     "questions": [("How did they go to Kyoto?", ["By bullet train", "By car", "By bus"], "新幹線で行きました。"),
                   ("What did they have for lunch?", ["Tofu and green tea", "Ramen and juice", "Sushi and coffee"],
                    "豆腐と緑茶でした。"),
                   ("When does the writer want to come back?", ["In spring", "In summer", "Next week"], "春に桜を見に来たいと書いています。")],
     "points": ["The writer visited Kyoto with a friend.", "They saw a famous temple and a beautiful view.",
                "They ate tofu for lunch.", "The writer wants to come back in spring."]},
    {"id": "doctor", "kind": "dialog", "level": "A2", "title": "At the Doctor's", "tags": "health doctor sick cold medicine",
     "lines": [("Doctor: Hello. What seems to be the problem?", "医師: こんにちは。どうされましたか?"),
               ("Sam: I've had a sore throat and a fever since yesterday.", "サム: 昨日からのどが痛くて、熱があります。"),
               ("Doctor: I see. Do you have a cough?", "医師: なるほど。せきは出ますか?"),
               ("Sam: Yes, a little, especially at night.", "サム: はい、少し。特に夜に。"),
               ("Doctor: Let me check your throat. Please open your mouth.", "医師: のどを見てみましょう。口を開けてください。"),
               ("Doctor: It looks like a cold. You need to rest and drink lots of water.",
                "医師: 風邪のようですね。休んで、水をたくさん飲んでください。"),
               ("Sam: Can I go to work tomorrow?", "サム: 明日は仕事に行けますか?"),
               ("Doctor: It's better to stay home for two days. I'll give you some medicine.",
                "医師: 2 日は家にいたほうがいいでしょう。薬を出しておきますね。"),
               ("Sam: Thank you, doctor.", "サム: ありがとうございます、先生。")],
     "glossary": [("sore throat", "のどの痛み"), ("fever", "熱"), ("cough", "せき"), ("especially", "特に"), ("rest", "休む"),
                  ("medicine", "薬")],
     "questions": [("How long has Sam been sick?", ["Since yesterday", "For a week", "Since this morning"], "昨日からです。"),
                   ("What does the doctor think it is?", ["A cold", "A broken arm", "Hay fever"], "風邪のようだと言っています。"),
                   ("What should Sam do?", ["Stay home and rest for two days", "Go to work tomorrow", "Run every morning"],
                    "2 日は家で休むように言われました。")],
     "points": ["Sam has a sore throat and a fever.", "The doctor says it is a cold.",
                "Sam should rest and drink lots of water.", "The doctor gives Sam some medicine."]},
    {"id": "sleep", "kind": "article", "level": "A2", "title": "Tips for Better Sleep", "tags": "sleep health phone routine bed",
     "lines": [("Many people feel tired because they do not sleep well.", "よく眠れないせいで疲れを感じている人はたくさんいます。"),
               ("Here are some simple tips for better sleep.", "よく眠るための簡単なコツを紹介します。"),
               ("First, try to go to bed and get up at the same time every day, even on weekends.",
                "まず、週末も含めて、毎日同じ時間に寝て起きるようにしましょう。"),
               ("Second, stop using your phone about one hour before bed.", "次に、寝る 1 時間くらい前にはスマホを使うのをやめましょう。"),
               ("The bright light from the screen can make it hard to fall asleep.", "画面の明るい光は、寝つきを悪くすることがあります。"),
               ("Third, do not drink coffee or tea in the evening.", "3 つ目に、夕方以降はコーヒーやお茶を飲まないようにしましょう。"),
               ("Finally, keep your bedroom cool, dark and quiet.", "最後に、寝室は涼しく、暗く、静かにしておきましょう。"),
               ("If you follow these tips, you may feel more energetic in the morning.",
                "このコツを守れば、朝もっと元気に感じられるかもしれません。")],
     "glossary": [("tips", "コツ"), ("get up", "起きる"), ("bright", "明るい"), ("screen", "画面"), ("fall asleep", "眠りにつく"),
                  ("energetic", "元気な")],
     "questions": [("When should you stop using your phone?", ["About one hour before bed", "Right after dinner", "In the morning"],
                    "寝る 1 時間くらい前です。"),
                   ("Why is a phone bad before bed?", ["Its bright light makes it hard to fall asleep.", "It is too heavy.",
                                                       "It makes you hungry."], "画面の光で寝つきが悪くなるからです。"),
                   ("How should your bedroom be?", ["Cool, dark and quiet", "Warm and bright", "Noisy and cold"],
                    "涼しく、暗く、静かにします。")],
     "points": ["Go to bed and get up at the same time every day.", "Stop using your phone before bed.",
                "Do not drink coffee in the evening.", "Keep your bedroom cool, dark and quiet."]},
    {"id": "party", "kind": "email", "level": "A2", "title": "Planning a Birthday Party",
     "tags": "party birthday friends plan cake work",
     "lines": [("Hi everyone,", "みなさんへ"),
               ("Next Friday is Mai's birthday, so let's have a surprise party for her!",
                "来週の金曜日はマイの誕生日なので、サプライズパーティーをしましょう!"),
               ("We can use the meeting room on the third floor after work.", "仕事のあとに 3 階の会議室を使えます。"),
               ("Ben will buy a cake, and Chika will bring some drinks.", "ベンがケーキを買って、チカが飲み物を持ってきます。"),
               ("Could someone get flowers or a small gift?", "だれか花か小さなプレゼントを用意してもらえますか?"),
               ("Please don't tell Mai about the party.", "パーティーのことはマイには言わないでください。"),
               ("I'll ask her to come to the room at six.", "6 時に部屋に来るよう、私が彼女に頼みます。"),
               ("Let me know by Wednesday if you can come.", "来られるかどうか、水曜日までに教えてください。"),
               ("Thanks, Ken", "よろしく、ケンより")],
     "glossary": [("surprise party", "サプライズパーティー"), ("meeting room", "会議室"), ("floor", "階"), ("bring", "持ってくる"),
                  ("gift", "贈り物"), ("Let me know", "知らせて")],
     "questions": [("Whose birthday is it?", ["Mai's", "Ben's", "Chika's"], "マイの誕生日です。"),
                   ("Who will buy the cake?", ["Ben", "Chika", "Ken"], "ベンがケーキを買います。"),
                   ("When should people answer?", ["By Wednesday", "By Friday", "Today"], "水曜日までに知らせてほしいと書いています。")],
     "points": ["Ken is planning a surprise party for Mai.", "The party is in the meeting room after work next Friday.",
                "Ben will buy a cake and Chika will bring drinks.", "People should not tell Mai."]},
    {"id": "yawn", "kind": "article", "level": "B1", "title": "Why Do We Yawn?", "tags": "science sleep body health brain dogs",
     "lines": [("Everyone yawns, but scientists still do not fully understand why.",
                "だれでもあくびをしますが、その理由は科学者にもまだ完全にはわかっていません。"),
               ("For a long time, people believed that we yawn to get more oxygen.",
                "長い間、人はもっと酸素を取り入れるためにあくびをすると信じていました。"),
               ("However, recent studies have not found strong evidence for this idea.",
                "しかし最近の研究では、この考えを強く支える証拠は見つかっていません。"),
               ("Another theory says that yawning helps to cool down the brain.", "別の説では、あくびは脳を冷やすのに役立つと言われています。"),
               ("In one study, people yawned less often when they held something cold against their forehead.",
                "ある研究では、額に冷たいものを当てると、あくびの回数が減りました。"),
               ("Yawning is also contagious.", "あくびはうつるものでもあります。"),
               ("When you see someone yawn, you often start yawning too.", "だれかがあくびをするのを見ると、自分もあくびが出ることがよくあります。"),
               ("Some researchers think this is connected to empathy, the ability to understand other people's feelings.",
                "これは共感、つまり他の人の気持ちを理解する力と関係があると考える研究者もいます。"),
               ("Even dogs sometimes yawn after their owners do.", "犬でさえ、飼い主のあとにあくびをすることがあります。")],
     "glossary": [("yawn", "あくびをする"), ("oxygen", "酸素"), ("evidence", "証拠"), ("theory", "説"), ("contagious", "うつる"),
                  ("empathy", "共感"), ("forehead", "額")],
     "questions": [("What did people believe for a long time?", ["We yawn to get more oxygen.", "We yawn because we are bored.",
                                                                 "We yawn to warm the brain."], "酸素を取り入れるためだと信じられていました。"),
                   ("What happened when people held something cold against their forehead?",
                    ["They yawned less often.", "They yawned more often.", "They fell asleep."], "あくびの回数が減りました。"),
                   ("What may contagious yawning be connected to?", ["Empathy", "Hunger", "Cold weather"],
                    "共感と関係があると考える研究者がいます。")],
     "points": ["Scientists do not fully understand why we yawn.", "The oxygen idea does not have strong evidence.",
                "Yawning may help to cool down the brain.", "Yawning is contagious and may be connected to empathy."]},
    {"id": "robot", "kind": "story", "level": "B1", "title": "The Robot Who Wanted to Sing",
     "tags": "robot music dream technology factory song",
     "lines": [("In a small factory, there was a robot named Bolt that packed boxes all day.",
                "小さな工場に、一日じゅう箱を詰めるボルトという名前のロボットがいました。"),
               ("Every evening, after the workers went home, Bolt listened to the radio.",
                "毎晩、働く人たちが帰ったあと、ボルトはラジオを聞いていました。"),
               ("He loved music more than anything, and he secretly wished he could sing.",
                "ボルトは何よりも音楽が好きで、こっそり歌えたらいいのにと願っていました。"),
               ("One night, he tried, but his voice sounded like a broken door.", "ある夜、歌ってみましたが、その声は壊れたドアのような音でした。"),
               ("A young engineer named Rina heard him and laughed, but not in a mean way.",
                "リナという若いエンジニアがそれを聞いて笑いましたが、意地悪な笑い方ではありませんでした。"),
               ("\"You need practice, not a new body,\" she said.", "「あなたに必要なのは練習よ。新しい体じゃない」と彼女は言いました。"),
               ("For the next three months, she stayed after work and taught him how to listen carefully and control his voice.",
                "それから 3 か月、彼女は仕事のあとに残って、よく聞くことと声のコントロールを教えました。"),
               ("At the factory's summer party, Bolt finally sang in front of everyone.",
                "工場の夏のパーティーで、ボルトはついにみんなの前で歌いました。"),
               ("His voice was still a little strange, but the workers cheered louder than ever.",
                "声はまだ少し変でしたが、働く人たちはこれまでにないほど大きな歓声を上げました。")],
     "glossary": [("factory", "工場"), ("packed", "詰めた"), ("secretly", "こっそり"), ("wished", "願った"), ("mean", "意地悪な"),
                  ("control", "コントロールする"), ("cheered", "歓声を上げた")],
     "questions": [("What did Bolt do every evening?", ["He listened to the radio.", "He packed more boxes.",
                                                        "He went home with the workers."], "毎晩ラジオを聞いていました。"),
                   ("What did Rina say Bolt needed?", ["Practice", "A new body", "A new radio"], "必要なのは練習だと言いました。"),
                   ("How did the workers react to his song?", ["They cheered loudly.", "They laughed at him.", "They left the party."],
                    "大きな歓声を上げました。")],
     "points": ["Bolt was a factory robot who loved music.", "His first song sounded strange.",
                "An engineer named Rina helped him practice.", "Bolt sang at the summer party, and everyone cheered."]},
    {"id": "games", "kind": "article", "level": "B1", "title": "Learning English with Games",
     "tags": "games english learning study online",
     "lines": [("More and more people are learning English by playing video games.", "テレビゲームをしながら英語を学ぶ人が増えています。"),
               ("In many online games, players need to talk with people from other countries to win.",
                "多くのオンラインゲームでは、勝つために外国の人と話す必要があります。"),
               ("Because they want to win, they listen carefully and try to answer quickly.",
                "勝ちたいので、よく聞いて、すばやく答えようとします。"),
               ("Some teachers say this is a natural way to learn, because the language is used for a real purpose.",
                "言葉が本当の目的のために使われるので、これは自然な学び方だと言う先生もいます。"),
               ("Story games can also help, since players read a lot of text to understand what is happening.",
                "物語のゲームも役に立ちます。何が起きているか理解するために、たくさんの文を読むからです。"),
               ("However, game language is often very casual, and it can include rude words.",
                "ただし、ゲームの言葉はとてもくだけていることが多く、失礼な言葉が含まれることもあります。"),
               ("Experts suggest mixing games with other ways of learning, such as reading books or talking with a teacher.",
                "専門家は、本を読んだり先生と話したりする、ほかの学び方と組み合わせることをすすめています。"),
               ("The most important thing is to enjoy using the language.", "いちばん大切なのは、言葉を使うことを楽しむことです。")],
     "glossary": [("purpose", "目的"), ("casual", "くだけた"), ("rude", "失礼な"), ("Experts", "専門家"), ("suggest", "すすめる"),
                  ("mixing", "組み合わせること")],
     "questions": [("Why do players listen carefully in online games?", ["Because they want to win",
                                                                         "Because the teacher tells them to",
                                                                         "Because the games are slow"], "勝ちたいからです。"),
                   ("What is one problem with game language?", ["It can be rude.", "It is too formal.", "It is always in Japanese."],
                    "失礼な言葉が含まれることがあります。"),
                   ("What do experts suggest?", ["Mixing games with other ways of learning", "Stopping all games",
                                                 "Playing only story games"], "ほかの学び方と組み合わせることです。")],
     "points": ["Many people learn English by playing video games.", "Players use English for a real purpose.",
                "Game language can be casual or rude.", "Experts suggest mixing games with other ways of learning."]},
    {"id": "garden", "kind": "diary", "level": "B1", "title": "My Grandfather's Garden",
     "tags": "family garden vegetables summer countryside grandfather",
     "lines": [("August 3", "8 月 3 日"),
               ("This summer, I'm staying with my grandfather in the countryside for a week.",
                "この夏は、田舎のおじいちゃんの家に 1 週間泊まっています。"),
               ("Every morning, he wakes up at five and works in his garden before it gets hot.",
                "毎朝、おじいちゃんは 5 時に起きて、暑くなる前に畑で働きます。"),
               ("He grows tomatoes, cucumbers and corn, and he knows exactly when each one is ready to pick.",
                "トマト、きゅうり、とうもろこしを育てていて、それぞれの食べごろを正確に知っています。"),
               ("Today he taught me how to water the plants without wasting water.", "今日は、水をむだにせずに植物に水をやる方法を教えてくれました。"),
               ("I was surprised that the tomatoes tasted so sweet.", "トマトがあんなに甘いことにおどろきました。"),
               ("In the evening, we sat on the porch and he told me stories about my mother when she was a child.",
                "夕方には縁側に座って、母が子どもだったころの話をしてくれました。"),
               ("I never knew she was so naughty!", "母があんなにいたずらっ子だったなんて、知りませんでした!"),
               ("I think I'll start a small garden on my balcony when I get home.", "家に帰ったら、ベランダで小さな菜園を始めようと思います。")],
     "glossary": [("countryside", "田舎"), ("grows", "育てる"), ("ready to pick", "収穫できる"), ("wasting", "むだにすること"),
                  ("porch", "縁側・玄関ポーチ"), ("naughty", "いたずらな"), ("balcony", "ベランダ")],
     "questions": [("Why does the grandfather work early in the morning?", ["Before it gets hot", "Because he can't sleep",
                                                                           "To sell vegetables at the market"],
                    "暑くなる前に働くためです。"),
                   ("What surprised the writer?", ["The tomatoes were very sweet.", "The garden was very small.",
                                                   "Her grandfather was a teacher."], "トマトがとても甘かったことです。"),
                   ("What does the writer want to do at home?", ["Start a small garden on the balcony", "Buy a lot of tomatoes",
                                                                 "Visit the countryside every week"],
                    "ベランダで小さな菜園を始めたいと書いています。")],
     "points": ["The writer is staying with her grandfather in the countryside.", "He works in his garden every morning.",
                "The tomatoes were very sweet.", "He told stories about the writer's mother.",
                "The writer wants to start a garden at home."]},
    # --- 季節の読み物(months = 選ばれやすい月)---
    {"id": "hanami", "kind": "diary", "level": "A1", "title": "Cherry Blossoms in the Park", "months": (3, 4),
     "tags": "spring hanami cherry blossoms park picnic friends april season",
     "lines": [("Saturday, April 5", "4 月 5 日(土)"),
               ("Today I went to see the cherry blossoms with my friends.", "今日は友だちとお花見に行きました。"),
               ("We went to a big park near my house.", "家の近くの大きな公園に行きました。"),
               ("The trees were pink and white, and they were very beautiful.", "木はピンクと白で、とてもきれいでした。"),
               ("Many families had picnics under the trees.", "たくさんの家族が木の下でピクニックをしていました。"),
               ("We ate rice balls and sweets, and we took a lot of pictures.", "おにぎりとお菓子を食べて、写真をたくさん撮りました。"),
               ("It was a little cold in the evening, so I was glad I had a jacket.", "夕方は少し寒かったので、上着を持っていてよかったです。"),
               ("Cherry blossoms only last about a week, so I want to go again tomorrow.",
                "桜は 1 週間くらいしかもたないので、明日もまた行きたいです。")],
     "glossary": [("cherry blossoms", "桜の花"), ("picnics", "ピクニック"), ("rice balls", "おにぎり"), ("pictures", "写真"),
                  ("jacket", "上着"), ("last", "続く・もつ")],
     "questions": [("Where did the writer see the cherry blossoms?", ["In a big park near the house", "At school", "In Kyoto"],
                    "家の近くの大きな公園で見ました。"),
                   ("What did they eat?", ["Rice balls and sweets", "Ramen", "Pizza and cake"], "おにぎりとお菓子を食べました。"),
                   ("Why does the writer want to go again tomorrow?", ["Cherry blossoms only last about a week.",
                                                                     "The writer lost a jacket.", "The park is closed today."],
                    "桜は 1 週間くらいしかもたないからです。")],
     "points": ["The writer saw the cherry blossoms with friends.", "Many families had picnics under the trees.",
                "They ate rice balls and took a lot of pictures.", "The writer wants to go again tomorrow."]},
    {"id": "matsuri", "kind": "story", "level": "A2", "title": "The Summer Festival", "months": (7, 8),
     "tags": "summer festival fireworks goldfish yukata friends august season",
     "lines": [("Every August, there is a summer festival in Taro's town.", "毎年 8 月、太郎の町では夏祭りがあります。"),
               ("This year, Taro went with his friend Ken.", "今年、太郎は友だちのケンと行きました。"),
               ("They both wore yukata, a light summer kimono.", "ふたりとも浴衣(夏の薄い着物)を着ました。"),
               ("There were many food stands, and the air smelled of grilled corn.", "屋台がたくさん並んでいて、焼きとうもろこしのにおいがしました。"),
               ("Ken tried the goldfish game five times, but he could not catch any fish.",
                "ケンは金魚すくいを 5 回やりましたが、1 匹もすくえませんでした。"),
               ("Taro caught two on his first try and gave one to Ken.", "太郎は 1 回目で 2 匹すくって、1 匹をケンにあげました。"),
               ("At nine o'clock, the fireworks started over the river.", "9 時に、川の上で花火が始まりました。"),
               ("Everyone looked up and said, \"Wow!\"", "みんなが見上げて「わあ!」と言いました。"),
               ("On the way home, Ken said, \"Let's come again next year!\"", "帰り道、ケンは「来年もまた来よう!」と言いました。")],
     "glossary": [("festival", "祭り"), ("food stands", "屋台"), ("grilled", "焼いた"), ("goldfish", "金魚"),
                  ("first try", "1 回目"), ("fireworks", "花火")],
     "questions": [("Who did Taro go to the festival with?", ["His friend Ken", "His grandmother", "His sister"],
                    "友だちのケンと行きました。"),
                   ("How many fish did Ken catch?", ["None", "Two", "Five"], "ケンは 1 匹もすくえませんでした。"),
                   ("Where were the fireworks?", ["Over the river", "Over the school", "In the park"], "川の上で花火が上がりました。")],
     "points": ["Taro and Ken went to the summer festival.", "They wore yukata.", "Taro caught two goldfish and gave one to Ken.",
                "They watched the fireworks over the river."]},
    {"id": "momiji", "kind": "email", "level": "A2", "title": "Autumn Leaves in Kyoto", "months": (10, 11),
     "tags": "autumn fall leaves kyoto travel temple tea november season",
     "lines": [("Hi Anna,", "アンナへ"),
               ("I'm writing to you from Kyoto!", "京都からメールしているよ!"),
               ("I came here with my family to see the autumn leaves.", "家族と紅葉を見に来たんだ。"),
               ("The trees are red, orange and yellow, and the temples look even more beautiful than usual.",
                "木が赤やオレンジや黄色で、お寺がいつもよりもっときれいに見えるよ。"),
               ("This morning, we walked along a small river for about an hour.", "今朝は小さな川沿いを 1 時間くらい歩いたよ。"),
               ("After that, we had matcha and Japanese sweets at an old tea house.", "そのあと、古い茶屋で抹茶と和菓子をいただいたよ。"),
               ("The matcha was a little bitter, but it was perfect with the sweets.", "抹茶は少し苦かったけど、和菓子とよく合ったよ。"),
               ("It's getting cold at night, so don't forget your coat if you come in November.",
                "夜は寒くなってきたから、11 月に来るならコートを忘れないでね。"),
               ("I'll send you some photos tonight.", "今夜、写真を送るね。"),
               ("Love, Yuki", "ユキより")],
     "glossary": [("autumn leaves", "紅葉"), ("than usual", "いつもより"), ("along", "〜に沿って"), ("tea house", "茶屋"),
                  ("bitter", "苦い"), ("getting cold", "寒くなってきている")],
     "questions": [("Why did Yuki go to Kyoto?", ["To see the autumn leaves", "To visit a friend", "To work"],
                    "家族と紅葉を見に行きました。"),
                   ("What did Yuki have at the tea house?", ["Matcha and Japanese sweets", "Coffee and cake", "Ramen"],
                    "茶屋で抹茶と和菓子をいただきました。"),
                   ("What does Yuki tell Anna to bring?", ["A coat", "An umbrella", "A camera"],
                    "夜は寒いので、コートを忘れないように言っています。")],
     "points": ["Yuki went to Kyoto with family to see the autumn leaves.", "The trees are red, orange and yellow.",
                "They had matcha and sweets at an old tea house.", "It is cold at night, so Anna should bring a coat."]},
    {"id": "xmas", "kind": "article", "level": "B1", "title": "Christmas in Japan and Around the World", "months": (12,),
     "tags": "christmas winter december holiday cake chicken presents season",
     "lines": [("Christmas is celebrated in many countries, but not always in the same way.",
                "クリスマスは多くの国で祝われますが、いつも同じやり方とは限りません。"),
               ("In many Western countries, it is mainly a family holiday.", "欧米の多くの国では、おもに家族で過ごす祝日です。"),
               ("People decorate a tree, exchange presents and eat a big dinner together at home.",
                "ツリーを飾り、プレゼントを交換して、家でいっしょに豪華な夕食を食べます。"),
               ("In Japan, Christmas is not a national holiday, so most people go to work or school as usual.",
                "日本ではクリスマスは祝日ではないので、多くの人はいつもどおり仕事や学校に行きます。"),
               ("Christmas Eve is often a romantic night for couples, a bit like Valentine's Day.",
                "クリスマスイブは、バレンタインデーに少し似て、恋人たちのロマンチックな夜になることが多いです。"),
               ("Many families also eat fried chicken and strawberry shortcake.", "多くの家族は、フライドチキンといちごのショートケーキも食べます。"),
               ("This tradition became popular in the 1970s, partly because of a famous advertising campaign.",
                "この習慣は 1970 年代に広まりました。有名な広告がひとつのきっかけでした。"),
               ("In Australia, Christmas comes in summer, so some people have a barbecue on the beach.",
                "オーストラリアではクリスマスは夏なので、ビーチでバーベキューをする人もいます。"),
               ("Although the customs are different, the holiday is usually about spending time with the people you love.",
                "習慣はちがっても、この日はたいてい、大切な人といっしょに過ごす日です。")],
     "glossary": [("celebrated", "祝われる"), ("decorate", "飾る"), ("exchange", "交換する"), ("national holiday", "国民の祝日"),
                  ("tradition", "伝統・習慣"), ("customs", "習慣")],
     "questions": [("Is Christmas a national holiday in Japan?", ["No, most people go to work or school.",
                                                                 "Yes, everyone stays home.", "Yes, but only for children."],
                    "日本では祝日ではありません。"),
                   ("What do many Japanese families eat at Christmas?", ["Fried chicken and strawberry shortcake",
                                                                        "Turkey and pudding", "Rice cakes"],
                    "フライドチキンといちごのショートケーキを食べます。"),
                   ("Why do some people in Australia have a barbecue on the beach?",
                    ["Because Christmas comes in summer", "Because it is snowing", "Because the shops are closed"],
                    "オーストラリアではクリスマスが夏だからです。")],
     "points": ["Christmas is celebrated in different ways.", "In many Western countries, it is a family holiday.",
                "In Japan, many families eat fried chicken and strawberry shortcake.", "In Australia, Christmas comes in summer."]},
    {"id": "oshogatsu", "kind": "dialog", "level": "A1", "title": "Happy New Year!", "months": (12, 1),
     "tags": "new year january shrine fortune holiday family season",
     "lines": [("Mia: Happy New Year, Sota!", "ミア: あけましておめでとう、ソウタ!"),
               ("Sota: Happy New Year! What did you do yesterday?", "ソウタ: あけましておめでとう! 昨日は何をしたの?"),
               ("Mia: I stayed home and ate special New Year food with my family.", "ミア: 家にいて、家族とおせち料理を食べたよ。"),
               ("Sota: Nice! I went to a shrine with my parents.", "ソウタ: いいね! ぼくは両親と神社に行ったよ。"),
               ("Mia: Was it crowded?", "ミア: 混んでた?"),
               ("Sota: Yes, very! We waited for an hour.", "ソウタ: うん、すごく! 1 時間待ったよ。"),
               ("Mia: Did you draw a fortune slip?", "ミア: おみくじは引いた?"),
               ("Sota: Yes, and I got the best one!", "ソウタ: うん、大吉だったよ!"),
               ("Mia: Lucky you! Let's go to the shrine together next year.", "ミア: いいなあ! 来年はいっしょに神社に行こうよ。")],
     "glossary": [("Happy New Year", "あけましておめでとう"), ("shrine", "神社"), ("crowded", "混んでいる"),
                  ("fortune slip", "おみくじ"), ("the best one", "いちばんいいもの(ここでは大吉)"), ("Lucky you", "いいなあ")],
     "questions": [("What did Mia do yesterday?", ["She ate special New Year food with her family.", "She went to a shrine.",
                                                   "She went shopping."], "家族とおせち料理を食べました。"),
                   ("How long did Sota wait at the shrine?", ["For an hour", "For ten minutes", "For three hours"],
                    "1 時間待ちました。"),
                   ("What fortune did Sota get?", ["The best one", "A bad one", "He didn't draw one."], "大吉でした。")],
     "points": ["Mia ate special New Year food with her family.", "Sota went to a shrine with his parents.",
                "The shrine was crowded.", "Sota got the best fortune."]},
    {"id": "valentine", "kind": "article", "level": "A2", "title": "Valentine's Day in Japan", "months": (2,),
     "tags": "valentine february chocolate love friends white day season",
     "lines": [("In many countries, Valentine's Day is on February 14.", "多くの国で、バレンタインデーは 2 月 14 日です。"),
               ("In the United States, people often give cards, flowers or chocolate to someone they love.",
                "アメリカでは、好きな人にカードや花やチョコレートを贈ることがよくあります。"),
               ("In Japan, it is a little different.", "日本では少しちがいます。"),
               ("Traditionally, women gave chocolate to men on this day.", "昔から、この日は女性が男性にチョコレートを贈ってきました。"),
               ("Today, many people also give \"friend chocolate\" to their friends.",
                "今では、友だちに「友チョコ」を贈る人もたくさんいます。"),
               ("Some people make chocolate by hand at home.", "家で手作りのチョコレートを作る人もいます。"),
               ("Then, one month later, on March 14, there is White Day.", "そして 1 か月後の 3 月 14 日には、ホワイトデーがあります。"),
               ("On White Day, people give a present back to say thank you.", "ホワイトデーには、お礼にお返しを贈ります。")],
     "glossary": [("someone they love", "好きな人"), ("different", "ちがう"), ("traditionally", "昔から・伝統的に"),
                  ("by hand", "手で(手作りで)"), ("later", "〜後に"), ("give a present back", "お返しを贈る")],
     "questions": [("When is Valentine's Day?", ["February 14", "March 14", "December 25"], "2 月 14 日です。"),
                   ("What is \"friend chocolate\"?", ["Chocolate for friends", "Chocolate for teachers", "Very expensive chocolate"],
                    "友だちに贈るチョコレートです。"),
                   ("What do people do on White Day?", ["They give a present back to say thank you.", "They eat a big dinner.",
                                                        "They go to a shrine."], "お礼にお返しを贈ります。")],
     "points": ["Valentine's Day is on February 14.", "In Japan, women traditionally gave chocolate to men.",
                "Many people also give chocolate to their friends.", "On White Day, people give a present back."]},
]
# 台本の会話を読み物に(英語の題・相手の呼び名)
SCENE_EN: Dict[str, Tuple[str, str]] = {
    "cafe": ("At a Café", "Clerk"), "intro": ("Meeting Someone New", "Alex"), "directions": ("Asking the Way", "Man"),
    "hotel": ("Hotel Check-in", "Receptionist"), "immigration": ("At Immigration", "Officer"),
    "restaurant": ("Booking a Table", "Staff"), "doctor": ("At the Clinic", "Doctor"), "return": ("Exchanging Clothes", "Clerk"),
    "monday": ("Monday at the Office", "Coworker"), "invite": ("Going to the Movies", "Friend"), "taxi": ("In a Taxi", "Driver"),
    "station": ("Buying a Ticket", "Staff"), "clothes": ("Shopping for Clothes", "Clerk"),
    "neighbor": ("Saying Hello to a Neighbor", "Neighbor"), "pharmacy": ("At the Pharmacy", "Pharmacist"),
    "airport": ("Airport Check-in", "Agent"), "lost": ("Lost and Found", "Staff"), "late": ("Sorry I'm Late", "Boss"),
    "weekend": ("Weekend Plans", "Friend"), "hair": ("At the Hair Salon", "Stylist"), "delivery": ("Ordering Pizza", "Staff"),
    "interview": ("A Job Interview", "Interviewer"), "complaint": ("A Problem with the Room", "Receptionist"),
    "meeting": ("In a Meeting", "Chair"),
}
_ALL: Optional[List[Dict[str, Any]]] = None


def _scene_reading(s: Dict[str, Any]) -> Dict[str, Any]:
    title, role = SCENE_EN.get(s["id"], (s["title"], "Staff"))
    lines: List[Pair] = []
    models = [st["model"] for st in s["steps"] if st.get("model")]
    for st in s["steps"]:
        lines.append((f"{role}: {st['navi']}", f"{s['role']}: {st['ja']}"))
        if st.get("model"):
            ja = lj.sentence_ja(st["model"])
            lines.append((f"Me: {st['model']}", "わたし: " + (ja or f"〔{st['task']}〕")))
    rng = random.Random(s["id"])
    cands = [st for st in s["steps"] if st.get("model")]
    rng.shuffle(cands)
    questions = []
    for st in cands:
        others = [m for m in models if m != st["model"]]
        if len(others) < 2:
            continue
        rng.shuffle(others)
        questions.append((f"What do you say after \"{st['navi']}\"?", [st["model"]] + others[:2], f"台本の流れ: {st['task']}"))
        if len(questions) >= 3:
            break
    words: List[str] = []
    for w in _words(" ".join(en for en, _ in lines)):
        if len(w) >= 5 and w not in words and w not in _STOP and lt.gloss(w):
            words.append(w)
    return {"id": "scene-" + s["id"], "kind": "dialog", "level": s["level"], "title": title,
            "tags": " ".join([s["id"], role.lower()] + _keywords(" ".join(models))), "lines": lines,
            "glossary": [(w, lt.gloss(w)) for w in words[:6]], "questions": questions,
            "points": [m for m in models if _keywords(m)][:5]}


def all_readings() -> List[Dict[str, Any]]:
    """読み物の全部(書き下ろし + 台本の会話)。"""
    global _ALL
    if _ALL is None:
        _ALL = READINGS + [_scene_reading(s) for s in lc.SCENARIOS]
    return _ALL


# 季節の行事の日本語 → 英語の話題の言葉(読み物を選ぶとき。単語の意味表にない言葉)
_SEASON_JA: Dict[str, str] = {
    "クリスマス": "christmas", "サンタ": "christmas", "イブ": "christmas eve",
    "お正月": "new year shrine", "正月": "new year shrine", "初詣": "shrine new year", "おみくじ": "fortune shrine",
    "大晦日": "new year", "元旦": "new year", "新年": "new year", "年末年始": "new year",
    "バレンタイン": "valentine chocolate", "ホワイトデー": "valentine white day", "チョコ": "chocolate",
    "花見": "hanami cherry blossoms", "桜": "cherry blossoms", "さくら": "cherry blossoms",
    "夏祭り": "summer festival", "祭り": "festival", "まつり": "festival", "浴衣": "yukata festival", "金魚": "goldfish",
    "紅葉": "autumn leaves", "もみじ": "autumn leaves",
}


def _topic_words(text: str) -> Set[str]:
    """話題の言葉(英語はそのまま、日本語は単語の意味表と話題の名前から英語に)。"""
    text = str(text or "")
    out = _lemmas(_content(text))
    if lj.has_japanese(text):
        for ja, en in _SEASON_JA.items():
            if ja in text:
                out.update(_lemmas(en.split()))
        for seg, ens in lj._reverse().items():
            if (len(seg) >= 2 or re.match(r"[一-鿿]", seg)) and seg in text:
                out.update(_lemmas(ens))
        for t in lt.TOPICS:
            if any(part and part in text for part in str(t["ja"]).split("・")):
                out.update(_lemmas(list(t["words"])[:12]))  # type: ignore[call-overload]
    return out


def pick_reading(level: str, kind: str, topic: str = "", interests: Sequence[str] = (), avoid: Sequence[str] = (),
                 rng: Optional[random.Random] = None, length: Optional[Tuple[int, int]] = None,
                 month: int = 0) -> Dict[str, Any]:
    """種類・レベル・話題・興味・まだ読んでいないか(・長さ・季節)で、いちばん合う読み物を選ぶ。"""
    rng = rng or random.Random()
    want = _topic_words(topic)
    likes = _topic_words(" ".join(interests))
    lv = LEVELS.index(level) if level in LEVELS else 1
    seen = {a.lower() for a in avoid}
    best, best_score = all_readings()[0], -1e9
    for r in all_readings():
        bag = _lemmas(_words(r["tags"] + " " + " ".join(en for en, _ in r["lines"])))
        score = -100.0 if r["title"].lower() in seen else 0.0
        score += 10 if r["kind"] == kind else 0
        score -= 3 * abs(LEVELS.index(r["level"]) - min(lv, 3))
        score += 15 * len(want & bag) + 1.5 * min(3, len(likes & bag)) + rng.random()
        if month and not want and month in r.get("months", ()) and abs(LEVELS.index(r["level"]) - min(lv, 3)) <= 1:
            score += 4              # 季節の読み物は、その季節に(話題の指定がなく、レベルが近いとき)
        if length:                  # 「長めにする」: 頼まれた長さに近いものを少しだけ選びやすく
            n = sum(len(en.split()) for en, _ in r["lines"])
            score -= max(0, length[0] - n, n - length[1]) / 15
        if score > best_score:
            best, best_score = r, score
    return best


def reading(level: str, kind: str, topic: str = "", interests: Sequence[str] = (), targets: Sequence[str] = (),
            avoid: Sequence[str] = (), rng: Optional[random.Random] = None,
            length: Optional[Tuple[int, int]] = None, month: int = 0) -> ReadingPassage:
    rng = rng or random.Random()
    r = pick_reading(level, kind, topic, interests, avoid, rng, length, month)
    qs = []
    for q, opts, why in r["questions"]:
        o = list(opts)
        rng.shuffle(o)
        qs.append(ReadingQuestion(question=q, options=o, answer=o.index(opts[0]), explanation=why))
    text = " ".join(en for en, _ in r["lines"]).lower()
    return ReadingPassage(title=r["title"], sentences=[en for en, _ in r["lines"]], translations=[ja for _, ja in r["lines"]],
                          glossary=[Gloss(word=w, meaning=m) for w, m in r["glossary"]], questions=qs,
                          key_points=list(r["points"]), used_targets=[t for t in targets if t and t.lower() in text])


def _after(text: str, header: str) -> List[str]:
    """「header」の行のあとの「- 〜」の行。"""
    lines = str(text or "").splitlines()
    for i, ln in enumerate(lines):
        if ln.strip().startswith(header):
            out = []
            for x in lines[i + 1:]:
                if not x.startswith("- "):
                    break
                out.append(x[2:].strip())
            return out
    return []


def reading_from(system: str, text: str, avoid: Sequence[str] = (), rng: Optional[random.Random] = None,
                 month: int = 0) -> ReadingPassage:
    """Claude に渡すのと同じ指示から(learn_ai.reading_system / reading_prompt)。month = いまの月(季節の読み物)。"""
    kind = next((k for k, (_, desc) in la.READING_KINDS.items() if desc in str(system or "")), "story")
    m = re.search(r"^Topic: (.*)$", str(text or ""), re.M)
    topic = m.group(1).strip() if m and not m.group(1).startswith("(choose") else ""
    n = re.search(r"Length: about (\d+)-(\d+) words", str(system or ""))
    return reading(level_of(system), kind, topic, _after(text, "The learner's interests and facts:"),
                   _after(text, "Target expressions to recycle:"), avoid, rng,
                   (int(n.group(1)), int(n.group(2))) if n else None, month)


# ---------------------------------------------------------------------------
# リテリング
# ---------------------------------------------------------------------------
def covered_points(key_points: Sequence[str], said: str) -> List[str]:
    """言い直しに入っていた大事な点(その点の言葉の半分以上が入っていれば言えたとみなす)。"""
    have = _lemmas(_words(said))
    out = []
    for k in key_points:
        kw = _keywords(k)
        if not kw:
            continue
        hit = sum(1 for w in kw if set(lt.lemma_candidates(w)) & have)
        if hit / len(kw) >= 0.5:
            out.append(k)
    return out


def retell(key_points: Sequence[str], said: str) -> RetellResult:
    covered = covered_points(key_points, said)
    missed = [k for k in key_points if k not in covered]
    found = grammar.check(said, limit=6)
    score = len(covered) / len(key_points) if key_points else 0.0
    if score >= 0.8:
        comment = "大事なところをほとんど言えました! すばらしい。"
    elif score >= 0.5:
        comment = "半分以上言えました。抜けたところを足すと、もっと伝わります。"
    elif covered:
        comment = "いくつか言えました。お手本を声に出して読んでから、もう一度言ってみましょう。"
    else:
        comment = "まずは 1 文ずつで大丈夫。お手本をまねして言ってみましょう。"
    if found:
        comment += f"直したいところが {len(found)} つあります。"
    return RetellResult(covered=covered, missed=missed, corrections=_fixes(found), model=" ".join(key_points[:5]),
                        comment=comment)


def retell_from(text: str) -> RetellResult:
    """Claude に渡すのと同じ材料から(learn_ai.retell_prompt)。"""
    said = str(text or "").rsplit("\n\nRetelling: ", 1)[-1]
    return retell(_after(text, "Key points:"), said)


# ---------------------------------------------------------------------------
# 質問箱
# q = 代表の聞き方、keys = 聞き方の手がかり(need 個以上で当たり)、words = ドリルで空欄にする語
# ---------------------------------------------------------------------------
FAQ: List[Dict[str, Any]] = [
    {"q": "「よろしくお願いします」は英語で?", "keys": [r"よろしく"], "need": 1,
     "answer": "「よろしくお願いします」にぴったり合う英語はないので、場面で言い分けます。はじめて会ったときは Nice to meet you.、"
               "何かを頼んだあとは Thank you in advance. / I appreciate your help.、これからいっしょに働く人には "
               "I look forward to working with you. です。メールの最後なら Best regards, などで締めくくります。",
     "ex": [("Nice to meet you.", "はじめまして、よろしくお願いします。"), ("Thank you in advance.", "(先にお礼を言って)よろしくお願いします。"),
            ("I look forward to working with you.", "いっしょにお仕事できるのを楽しみにしています。"),
            ("I appreciate your help.", "ご協力に感謝します。")],
     "ph": [("Nice to meet you.", "はじめまして。")], "fu": ["「お疲れさま」は英語で?", "自己紹介はどうすればいい?"]},
    {"q": "「お疲れさま」は英語で?", "keys": [r"お疲れ|おつかれ"], "need": 1,
     "answer": "「お疲れさま」も 1 つの英語にはなりません。仕事の帰りぎわなら See you tomorrow! / Have a good evening!、"
               "がんばった人をねぎらうなら Good job! / Thanks for your hard work. / You must be tired. と言います。",
     "ex": [("Good job today!", "今日はお疲れさま!"), ("Thanks for your hard work.", "お疲れさまでした(がんばってくれてありがとう)。"),
            ("Have a good evening!", "(帰るとき)お疲れさま!"), ("You must be tired.", "疲れたでしょう。")],
     "ph": [("Good job!", "よくやったね!"), ("See you tomorrow!", "また明日!")],
     "fu": ["「よろしくお願いします」は英語で?", "「がんばって」は英語で?"]},
    {"q": "「いただきます」は英語で?", "keys": [r"いただきます|頂きます|ごちそうさま|ご馳走様"], "need": 1,
     "answer": "英語には決まった言い方がありません。食べる前なら Let's eat! / This looks delicious!、作ってくれた人がいれば "
               "Thank you for the meal. / That was delicious! と言うと、気持ちが伝わります。",
     "ex": [("Let's eat!", "(いっしょに)いただきます!"), ("This looks delicious!", "おいしそう!"),
            ("Thank you for the meal.", "ごちそうさまでした。"), ("That was delicious!", "おいしかった!")],
     "ph": [("Let's eat!", "食べよう!")], "fu": ["「お疲れさま」は英語で?", "「よろしくお願いします」は英語で?"]},
    {"q": "「がんばって」は英語で?", "keys": [r"がんば|頑張"], "need": 1,
     "answer": "「がんばって」は場面で言い分けます。試験や試合の前なら Good luck! / You can do it!、つらい状況の人には Hang in there.、"
               "いまがんばっている人には Keep it up! / You're doing great! です。自分が「がんばる」は I'll do my best. と言います。",
     "ex": [("Good luck on your test!", "テストがんばってね!"), ("You can do it!", "あなたならできる!"),
            ("Hang in there.", "(つらいけど)がんばって。"), ("I'll do my best.", "がんばります。")],
     "ph": [("Keep it up!", "その調子!"), ("I'll do my best.", "全力をつくします。")],
     "fu": ["「お疲れさま」は英語で?", "「大丈夫」は英語で?"]},
    {"q": "「大丈夫」は英語で?", "keys": [r"大丈夫|だいじょうぶ"], "need": 1,
     "answer": "「大丈夫?」と様子をたずねるなら Are you okay?、「大丈夫です(気にしないで)」は It's okay. / No problem. / "
               "Don't worry about it. です。すすめられて断る「大丈夫です」は No, thank you. / I'm good, thanks. と言いましょう"
               "(It's okay. だけだと、受けるのか断るのかあいまいです)。",
     "ex": [("Are you okay?", "大丈夫?"), ("Don't worry about it.", "気にしないで。"), ("No, thank you. I'm good.", "いえ、大丈夫です。"),
            ("It's no problem at all.", "まったく問題ありません。")],
     "ph": [("No worries.", "気にしないで。"), ("I'm good, thanks.", "(断って)大丈夫です、ありがとう。")],
     "fu": ["「すみません」は英語で?", "「がんばって」は英語で?"]},
    {"q": "「すみません」は英語で?", "keys": [r"すみません|すいません", r"excuse me", r"\bsorry\b"], "need": 1,
     "answer": "人に声をかけるとき・前を通るときの「すみません」は Excuse me.、謝るときは Sorry. / I'm sorry. です。"
               "何かしてもらったときの「すみません(ありがとう)」は Thank you. と言いましょう。お礼の場面で Sorry と言うと、"
               "何か悪いことをしたように聞こえます。",
     "ex": [("Excuse me, where is the station?", "すみません、駅はどこですか?"), ("Sorry, I'm late.", "遅れてすみません。"),
            ("Excuse me, can I get through?", "すみません、通してもらえますか?"),
            ("Thank you for waiting.", "お待たせしてすみません(お待ちいただきありがとうございます)。")],
     "ph": [("Excuse me.", "すみません(声をかける)。"), ("I'm sorry.", "ごめんなさい。")],
     "fu": ["「大丈夫」は英語で?", "ていねいなお願いの仕方は?"]},
    {"q": "「楽しみにしてる」は英語で?", "keys": [r"楽しみ", r"look(?:ing)? forward"], "need": 1,
     "answer": "「楽しみにしている」は I'm looking forward to 〜. です。to のあとは名詞か -ing の形です(I'm looking forward to the trip. / "
               "I'm looking forward to seeing you.)。くだけた言い方なら I can't wait! もよく使います。",
     "ex": [("I'm looking forward to the weekend.", "週末が楽しみです。"), ("I'm looking forward to seeing you.", "会えるのを楽しみにしています。"),
            ("I can't wait!", "待ちきれない!"), ("I'm excited about the trip.", "旅行が楽しみでわくわくしています。")],
     "ph": [("I'm looking forward to ~.", "〜を楽しみにしています。"), ("I can't wait!", "待ちきれない!")],
     "fu": ["動詞のあとは to と -ing のどっち?", "interested と interesting の違いは?"]},
    {"q": "「〜してもいい?」は英語で?", "keys": [r"してもいい|してもよい|しても大丈夫", r"\bmay i\b"], "need": 1,
     "answer": "許可を求めるときは Can I 〜? がいちばんよく使われます(Can I sit here?)。May I 〜? や Could I 〜? はよりていねいです。"
               "答えるときは Sure. / Of course. / Go ahead.、断るときは Sorry, but 〜. と理由を添えましょう。",
     "ex": [("Can I sit here?", "ここに座ってもいい?"), ("May I ask a question?", "質問してもよろしいですか?"),
            ("Could I use your pen?", "ペンをお借りしてもいいですか?"), ("Sure, go ahead.", "どうぞ。")],
     "ph": [("Can I ~?", "〜してもいい?"), ("Go ahead.", "どうぞ。")], "fu": ["ていねいなお願いの仕方は?", "borrow と lend の違いは?"]},
    {"q": "for と to の違いは?", "keys": [r"\bfor\b", r"\bto\b"], "need": 2, "words": ["for", "to"],
     "answer": "to は「〜へ・〜に」と、行き先や受け取る相手に向かう動きを表します。for は「〜のために・〜向けに」と、目的や恩恵を受ける人を表します。"
               "I gave a present to Ken.(プレゼントがケンの手に渡る)/ I bought a present for Ken.(ケンのために買った)。"
               "迷ったら「届く先なら to、だれかのため・目的なら for」と考えましょう。",
     "ex": [("I'm going to Osaka tomorrow.", "明日、大阪に行きます。"), ("This is a present for you.", "これはあなたへのプレゼントです。"),
            ("I sent an email to my boss.", "上司にメールを送りました。"), ("Thank you for your help.", "手伝ってくれてありがとう。"),
            ("I bought flowers for my mother.", "母のために花を買いました。"), ("Can you explain it to me?", "私に説明してくれますか?")],
     "ph": [("Thank you for ~.", "〜をありがとう。"), ("This is for you.", "これ、あなたに。")],
     "fu": ["in / on / at の違いは?", "say / tell / speak / talk の違いは?"]},
    {"q": "in / on / at の違いは?", "keys": [r"\bin\b", r"\bon\b", r"\bat\b"], "need": 2, "words": ["in", "on", "at"],
     "answer": "時間では、at は時刻(at seven)、on は日付や曜日(on Monday / on May 3)、in は月・年・季節・朝晩など幅のある時間"
               "(in May / in the morning)に使います。場所では、at は地点(at the station)、on は面の上(on the table / on the wall)、"
               "in は空間や地域の中(in the box / in Tokyo)です。「点 → at、面 → on、中・広がり → in」とイメージすると覚えやすいです。",
     "ex": [("See you at seven.", "7 時に会おう。"), ("My birthday is on May 3.", "誕生日は 5 月 3 日です。"),
            ("I was born in 1995.", "1995 年に生まれました。"), ("I'll wait for you at the station.", "駅で待っています。"),
            ("Your phone is on the table.", "スマホはテーブルの上にあるよ。"), ("I live in Tokyo.", "東京に住んでいます。")],
     "ph": [("in the morning", "朝に"), ("on the weekend", "週末に"), ("at night", "夜に")],
     "fu": ["for と to の違いは?", "a と the の違いは?"]},
    {"q": "a と the の違いは?", "keys": [r"冠詞", r"\ban?\b.*\bthe\b|\bthe\b.*\ban?\b"], "need": 1, "words": ["a", "an", "the"],
     "alt": [r"\b(?:why|when)\b.*['\"“]an? \w+|\ban (?:hour|honest|umbrella|apple|egg|orange|idea|uniform|university)\b.*(?:\?|なぜ|どうして)"],
     "answer": "a / an は「(いくつもある中の)ひとつ」で、相手がまだどれか知らないものに使います。the は「(話し手も聞き手も)どれのことかわかる、その」です。"
               "I saw a cat. The cat was very cute.(1 回目は a、2 回目は the)。the sun のように 1 つしかないものや、その場でどれかわかるもの"
               "(Close the door, please.)にも the を使います。母音の音で始まる語の前は an(an apple / an hour)です。",
     "ex": [("I have a dog.", "犬を 1 匹飼っています。"), ("The dog is very friendly.", "その犬はとても人なつっこいです。"),
            ("Can you open the window?", "窓を開けてくれる?"), ("She is an engineer.", "彼女はエンジニアです。")],
     "ph": [("a cup of coffee", "コーヒー 1 杯"), ("the same", "同じもの")],
     "fu": ["much / many / a lot of の違いは?", "some と any の違いは?"]},
    {"q": "現在完了(have + 過去分詞)はいつ使う?", "keys": [r"現在完了", r"have \+|has \+|過去分詞", r"have been|has been|have gone|has gone",
                                                      r"have you ever|ever been", r"したことがある|したことある"], "need": 1,
     "answer": "現在完了(have + 過去分詞)は、過去のできごとが「いま」とつながっているときに使います。代表的なのは 3 つです: "
               "経験「〜したことがある」(I have been to Kyoto.)、完了「〜したところだ」(I have just finished my homework.)、"
               "継続「ずっと〜している」(I have lived here for five years.)。yesterday や last year のように過去の時点をはっきり言うときは、"
               "過去形を使います(I went to Kyoto last year.)。",
     "ex": [("Have you ever been to Okinawa?", "沖縄に行ったことはありますか?"), ("I have never eaten durian.", "ドリアンを食べたことはありません。"),
            ("I've just finished my report.", "ちょうどレポートを終えたところです。"),
            ("We have known each other for ten years.", "私たちは知り合って 10 年になります。")],
     "ph": [("Have you ever ~?", "〜したことはありますか?"), ("I've never ~.", "〜したことがありません。")],
     "fu": ["過去形の作り方は?", "will と be going to の違いは?"]},
    {"q": "will と be going to の違いは?", "keys": [r"\bwill\b", r"going to|gonna"], "need": 2, "alt": [r"未来"],
     "answer": "どちらも未来のことですが、be going to は「もう決めている予定」や「いまの様子から確実に起きそうなこと」に使います"
               "(I'm going to visit my parents this weekend. / Look at the clouds. It's going to rain.)。will は「その場で決めたこと」"
               "「申し出」「予想」に使います(It's cold. I'll close the window. / I think she will like it.)。"
               "会話で迷ったら、予定は be going to、その場の決心は will と考えましょう。",
     "ex": [("I'm going to see a movie tonight.", "今夜は映画を見に行く予定です。"), ("I'll help you.", "手伝うよ。"),
            ("It's going to rain soon.", "もうすぐ雨が降りそうだ。"), ("I think you'll love it.", "きっと気に入ると思うよ。")],
     "ph": [("I'm going to ~.", "〜するつもりです。"), ("I'll ~.", "(その場で決めて)〜します。")],
     "fu": ["現在完了(have + 過去分詞)はいつ使う?", "have to と must の違いは?"]},
    {"q": "say / tell / speak / talk の違いは?", "keys": [r"\bsay\b|\bsaid\b", r"\btell\b|\btold\b", r"\bspeak\b|\bspoke\b",
                                                         r"\btalk\b|\btalked\b"], "need": 2, "words": ["say", "tell", "speak", "talk"],
     "answer": "say は「(言葉を)言う」で、言った内容が続きます(She said \"Good morning.\")。tell は「(人に)伝える」で、すぐあとに人が来ます"
               "(Tell me your name.)。speak は「(言語を)話す・(人前で)話す」(I speak a little English.)、talk は「(人と)おしゃべりする」で、"
               "相手は with / to、話題は about で続けます(Let's talk about it.)。",
     "ex": [("What did you say?", "何て言ったの?"), ("Can you tell me the way to the station?", "駅への行き方を教えてくれますか?"),
            ("Do you speak Japanese?", "日本語を話しますか?"), ("Let's talk about our plans.", "予定について話そう。")],
     "ph": [("Tell me about ~.", "〜について教えて。"), ("Can I talk to you for a minute?", "ちょっと話せる?")],
     "fu": ["see / look / watch の違いは?", "hear と listen の違いは?"]},
    {"q": "see / look / watch の違いは?", "keys": [r"\bsee\b|\bsaw\b", r"\blook\b", r"\bwatch\b"], "need": 2,
     "words": ["see", "look", "watch"],
     "answer": "see は「(自然に)目に入る・見える」(I saw a bird in the garden.)、look は「(意識して)目を向ける」で、見る対象は at で続けます"
               "(Look at this!)。watch は「(動くものを)しばらくじっと見る」(watch TV / watch a soccer game)です。映画は、映画館なら "
               "see a movie、家なら watch a movie がよく使われます。",
     "ex": [("Can you see the mountain?", "山が見える?"), ("Look at this picture.", "この写真を見て。"),
            ("I watch the news every morning.", "毎朝ニュースを見ます。"), ("Let's watch a movie tonight.", "今夜、映画を見よう。")],
     "ph": [("Look at ~.", "〜を見て。"), ("I see.", "なるほど。")], "fu": ["hear と listen の違いは?", "say / tell / speak / talk の違いは?"]},
    {"q": "hear と listen の違いは?", "keys": [r"\bhear\b|\bheard\b", r"\blisten\b"], "need": 2, "words": ["hear", "listen"],
     "answer": "hear は「(自然に)聞こえる」(I heard a strange noise.)、listen は「(意識して)耳を傾ける」で、聞く対象の前に to が要ります"
               "(I listen to music every day.)。電話で「聞こえますか?」は Can you hear me? です。",
     "ex": [("Can you hear me?", "聞こえますか?"), ("I like to listen to the radio.", "ラジオを聞くのが好きです。"),
            ("I heard the news yesterday.", "昨日そのニュースを聞きました。"), ("Please listen carefully.", "よく聞いてください。")],
     "ph": [("listen to ~", "〜を聞く"), ("I heard that ~.", "〜だと聞きました。")],
     "fu": ["see / look / watch の違いは?", "聞き取れなかったときは何て言う?"]},
    {"q": "much / many / a lot of の違いは?", "keys": [r"\bmuch\b", r"\bmany\b", r"a lot of|lots of"], "need": 2,
     "words": ["much", "many"],
     "answer": "many は数えられるもの(many books / many people)、much は数えられないもの(much water / much time)に使います。"
               "much はふつう否定文・疑問文で使い(I don't have much time.)、ふつうの文では a lot of が自然です(I have a lot of time.)。"
               "a lot of は数えられるもの・数えられないもの、どちらにも使えます。",
     "ex": [("How many people are coming?", "何人来ますか?"), ("I don't have much money.", "あまりお金がありません。"),
            ("There are a lot of cafes here.", "ここにはカフェがたくさんあります。"), ("How much is this?", "これはいくらですか?")],
     "ph": [("How much ~?", "(量・値段)どれくらい?"), ("How many ~?", "(数)いくつ?")],
     "fu": ["some と any の違いは?", "few と a few の違いは?"]},
    {"q": "some と any の違いは?", "keys": [r"\bsome\b", r"\bany\b"], "need": 2, "words": ["some", "any"],
     "answer": "some はふつうの文(I have some questions.)、any は否定文と疑問文(I don't have any plans. / Do you have any questions?)で"
               "よく使います。ただし、ものをすすめたり頼んだりするときは、疑問文でも some を使います(Would you like some tea? / "
               "Can I have some water?)。",
     "ex": [("I bought some apples.", "りんごをいくつか買いました。"), ("Do you have any pets?", "ペットを飼っていますか?"),
            ("I don't have any plans this weekend.", "今週末は何も予定がありません。"), ("Would you like some coffee?", "コーヒーはいかがですか?")],
     "ph": [("Do you have any ~?", "〜はありますか?"), ("Would you like some ~?", "〜はいかがですか?")],
     "fu": ["much / many / a lot of の違いは?", "a と the の違いは?"]},
    {"q": "few と a few の違いは?", "keys": [r"\bfew\b", r"\blittle\b"], "need": 1,
     "answer": "a few(数えられるもの)と a little(数えられないもの)は「少しある」という前向きな意味です。a のない few / little は"
               "「ほとんどない」という否定的な意味になります。I have a few friends here.(ここに友だちが何人かいる)/ "
               "I have few friends here.(ここには友だちがほとんどいない)。会話では a few / a little をよく使います。",
     "ex": [("I have a few questions.", "いくつか質問があります。"), ("Can I have a little more time?", "もう少し時間をもらえますか?"),
            ("Few people know this place.", "この場所を知っている人はほとんどいません。"), ("I speak a little English.", "英語を少し話します。")],
     "ph": [("a few days", "数日"), ("a little bit", "ほんの少し")], "fu": ["much / many / a lot of の違いは?", "some と any の違いは?"]},
    {"q": "過去形の作り方は?", "keys": [r"過去形", r"\bpast\b", r"-ed\b|ed を", r"不規則"], "need": 1,
     "answer": "過去形は、多くの動詞で -ed を付けます(play → played, watch → watched)。e で終わる語は -d だけ(like → liked)、"
               "「子音 + y」で終わる語は y を i にして -ed(study → studied)です。go → went、eat → ate、see → saw のように形が変わる動詞"
               "(不規則動詞)もあるので、よく使うものから覚えましょう。疑問文・否定文では did を使い、動詞は元の形に戻します"
               "(Did you go? / I didn't go.)。",
     "ex": [("I played tennis yesterday.", "昨日テニスをしました。"), ("We went to the beach last weekend.", "先週末、海に行きました。"),
            ("Did you see the game?", "試合を見た?"), ("I didn't sleep well last night.", "昨夜はよく眠れませんでした。")],
     "ph": [("How was your weekend?", "週末はどうだった?"), ("What did you do yesterday?", "昨日は何をしたの?")],
     "fu": ["現在完了(have + 過去分詞)はいつ使う?", "三単現の s はいつ付ける?"]},
    {"q": "三単現の s はいつ付ける?", "keys": [r"三単現|三人称", r"s を付け|s をつけ|s がつく|s が付く|-s を|-s は"], "need": 1,
     "answer": "主語が he / she / it や「私の母」「ケン」のように 1 人・1 つで、いまのこと(習慣・事実)を言うとき、動詞に -s を付けます"
               "(She likes cats. / My father works in a bank.)。have → has、go → goes、watch → watches、study → studies のように"
               "形が変わるものがあります。否定・疑問は doesn't / Does を使い、動詞は元の形に戻します(He doesn't eat meat. / "
               "Does she play tennis?)。",
     "ex": [("My sister lives in Osaka.", "姉は大阪に住んでいます。"), ("He has two cats.", "彼は猫を 2 匹飼っています。"),
            ("Does your brother drive?", "お兄さんは運転しますか?"), ("She doesn't drink coffee.", "彼女はコーヒーを飲みません。")],
     "ph": [("He / She ~s.", "彼・彼女は〜する。"), ("Does he / she ~?", "彼・彼女は〜しますか?")],
     "fu": ["過去形の作り方は?", "a と the の違いは?"]},
    {"q": "比較級(-er と more)の使い分けは?", "keys": [r"比較|最上級", r"-er\b|-est\b", r"\bmore\b|\bmost\b", r"\bthan\b"], "need": 1,
     "answer": "短い語(1 音節や -y で終わる語)は -er / -est を付けます(tall → taller → the tallest、easy → easier)。長い語は "
               "more / most を前に置きます(beautiful → more beautiful → the most beautiful)。good → better → best、bad → worse → "
               "worst は形が変わります。「〜より」は than を使い(She is taller than me.)、more taller のように重ねないよう注意しましょう。",
     "ex": [("This bag is cheaper than that one.", "このかばんはあれより安いです。"), ("Tokyo is bigger than Osaka.", "東京は大阪より大きいです。"),
            ("This is the most interesting book I've read.", "これは今まで読んだ中でいちばんおもしろい本です。"),
            ("I feel better today.", "今日は気分がよくなりました。")],
     "ph": [("~ than ...", "…より〜"), ("the best ~", "いちばんよい〜")],
     "fu": ["much / many / a lot of の違いは?", "interested と interesting の違いは?"]},
    {"q": "動詞のあとは to と -ing のどっち?", "keys": [r"動名詞|不定詞", r"-ing\b|ing ?形", r"enjoy -?ing|enjoy to"], "need": 1,
     "answer": "enjoy / finish / mind / stop のあとは -ing(I enjoy cooking. / I finished reading the book.)、want / hope / decide / plan "
               "のあとは to + 動詞の元の形(I want to go. / I decided to study abroad.)です。like / love / start / begin はどちらも使えます"
               "(I like swimming. / I like to swim.)。look forward to のあとは -ing(I'm looking forward to seeing you.)です。",
     "ex": [("I enjoy walking in the park.", "公園を散歩するのが好きです。"), ("I want to learn Spanish.", "スペイン語を習いたいです。"),
            ("She finished writing the report.", "彼女はレポートを書き終えました。"), ("I hope to see you soon.", "近いうちに会えるといいな。")],
     "ph": [("I enjoy ~ing.", "〜するのが楽しい。"), ("I want to ~.", "〜したい。")],
     "fu": ["「楽しみにしてる」は英語で?", "interested と interesting の違いは?"]},
    {"q": "ていねいなお願いの仕方は?", "keys": [r"丁寧|ていねい", r"お願い|頼み|頼む", r"\bpolite\b", r"could you|would you"], "need": 1,
     "answer": "人にお願いするときは、Can you 〜? より Could you 〜? / Would you 〜? のほうがていねいです。お店で何かを頼むときは "
               "Could I have 〜, please? / I'd like 〜, please. が便利です。I want 〜 は子どもっぽく聞こえることがあるので、I'd like 〜 に"
               "言いかえましょう。最後に please を付けるだけでも、ぐっとやわらかくなります。",
     "ex": [("Could you say that again?", "もう一度言っていただけますか?"), ("Could I have some water, please?", "お水をいただけますか?"),
            ("I'd like a coffee, please.", "コーヒーをお願いします。"), ("Would you mind opening the window?", "窓を開けていただけますか?")],
     "ph": [("Could you ~?", "〜していただけますか?"), ("I'd like ~, please.", "〜をお願いします。")],
     "fu": ["聞き取れなかったときは何て言う?", "「すみません」は英語で?"]},
    {"q": "聞き取れなかったときは何て言う?", "keys": [r"聞き取れ|聞きとれ|聞き返|ききかえ", r"もう一度|もういちど",
                                                 r"\bpardon\b|\brepeat\b|say that again"], "need": 1,
     "answer": "聞き取れなかったときは、Sorry? / Pardon? と短く聞き返してかまいません。ていねいに言うなら Could you say that again? / "
               "Could you speak a little more slowly? です。知らない単語があれば What does \"〜\" mean? と聞きましょう。黙ってしまうより、"
               "聞き返すほうがずっと会話が続きます。",
     "ex": [("Sorry, could you say that again?", "すみません、もう一度言っていただけますか?"),
            ("Could you speak more slowly?", "もう少しゆっくり話していただけますか?"), ("What does that mean?", "それはどういう意味ですか?"),
            ("Sorry, I didn't catch that.", "すみません、聞き取れませんでした。")],
     "ph": [("Sorry?", "(聞き返して)え?"), ("I didn't catch that.", "聞き取れませんでした。")],
     "fu": ["相づちは何て言う?", "ていねいなお願いの仕方は?"]},
    {"q": "相づちは何て言う?", "keys": [r"相づち|あいづち|相槌", r"リアクション|反応", r"\breact"], "need": 1,
     "answer": "英語の相づちには、I see.(なるほど)/ Really?(本当?)/ That's nice!(いいね)/ That sounds hard.(大変そう)/ "
               "Me too.(私も)などがあります。Uh-huh や Yeah も軽い相づちとしてよく使います。相手の言葉を少しくり返す"
               "(You went to Kyoto? Nice!)と、ちゃんと聞いていることが伝わります。",
     "ex": [("Oh, really?", "え、本当?"), ("That sounds fun!", "楽しそう!"), ("I know what you mean.", "わかるよ。"), ("No way!", "うそでしょ!")],
     "ph": [("I see.", "なるほど。"), ("That makes sense.", "それなら納得。")],
     "fu": ["聞き取れなかったときは何て言う?", "How are you? にはどう答える?"]},
    {"q": "borrow と lend の違いは?", "keys": [r"\bborrow\b|借り", r"\blend\b|貸し|貸す"], "need": 1, "words": ["borrow", "lend"],
     "answer": "borrow は「借りる」(Can I borrow your pen?)、lend は「貸す」(Can you lend me your pen?)です。トイレや電話など、"
               "その場で使わせてもらう「借りる」は use を使います(Can I use your bathroom?)。お金を借りるのも borrow です。",
     "ex": [("Can I borrow your umbrella?", "傘を借りてもいい?"), ("Could you lend me some money?", "お金を少し貸してもらえますか?"),
            ("Can I use your phone?", "電話を借りてもいいですか?"), ("I borrowed this book from the library.", "この本は図書館で借りました。")],
     "ph": [("Can I borrow ~?", "〜を借りてもいい?"), ("Can I use ~?", "(その場で)〜を使ってもいい?")],
     "fu": ["say / tell / speak / talk の違いは?", "ていねいなお願いの仕方は?"]},
    {"q": "interested と interesting の違いは?", "keys": [r"interest", r"興味", r"bored|boring|excited|exciting"], "need": 1,
     "answer": "interesting は「(ものごとが)おもしろい」、interested は「(人が)興味を持っている」です(This book is interesting. / "
               "I'm interested in history.)。excited / exciting、bored / boring、tired / tiring も同じで、自分の気持ちは -ed の形で言います。"
               "I'm boring. と言うと「私は退屈な人間です」になってしまうので注意しましょう。",
     "ex": [("I'm interested in Japanese history.", "日本の歴史に興味があります。"), ("That's an interesting idea.", "それはおもしろい考えですね。"),
            ("I was so bored.", "とても退屈でした。"), ("The game was really exciting.", "試合はすごくわくわくしました。")],
     "ph": [("I'm interested in ~.", "〜に興味があります。")], "fu": ["fun と funny の違いは?", "比較級(-er と more)の使い分けは?"]},
    {"q": "fun と funny の違いは?", "keys": [r"\bfun\b", r"\bfunny\b", r"楽しい|おもしろい|面白い"], "need": 1, "words": ["fun", "funny"],
     "answer": "fun は「楽しい(こと)」(The party was fun. / We had a lot of fun.)、funny は「笑える・おかしい」(He's so funny!)です。"
               "「楽しかった」と言いたいときに It was funny. と言うと「笑えた」の意味になってしまうので、It was fun! と言いましょう。",
     "ex": [("It was so much fun!", "すごく楽しかった!"), ("That movie was really funny.", "あの映画は本当に笑えた。"),
            ("Have fun!", "楽しんでね!"), ("My brother is a funny guy.", "兄はおもしろいやつです。")],
     "ph": [("Have fun!", "楽しんで!"), ("That's funny.", "それ、おもしろいね(笑える)。")],
     "fu": ["interested と interesting の違いは?", "相づちは何て言う?"]},
    {"q": "have to と must の違いは?", "keys": [r"have to|has to", r"\bmust\b", r"しなければ|しないといけない|なきゃ|ねばならない"], "need": 1,
     "answer": "どちらも「〜しなければならない」ですが、会話では have to のほうがよく使われます(I have to work tomorrow.)。must は"
               "自分の強い気持ちや、規則・掲示などのかたい言い方に使います(You must wear a seat belt.)。否定にすると意味が変わり、"
               "don't have to は「〜しなくてもいい」、must not は「〜してはいけない」です。",
     "ex": [("I have to get up early tomorrow.", "明日は早起きしなければなりません。"), ("You don't have to come.", "来なくてもいいですよ。"),
            ("You must not smoke here.", "ここでたばこを吸ってはいけません。"), ("I have to go now.", "もう行かなきゃ。")],
     "ph": [("I have to go.", "もう行かなきゃ。"), ("You don't have to ~.", "〜しなくていいよ。")],
     "fu": ["will と be going to の違いは?", "ていねいなお願いの仕方は?"]},
    {"q": "How are you? にはどう答える?", "keys": [r"how are you|how's it going|how are things", r"元気(?:ですか|[??])|調子"], "need": 1,
     "answer": "How are you? には、I'm good, thanks. / Pretty good! / Not bad. などと答えてから、How about you? と聞き返すのが自然です。"
               "I'm fine, thank you. And you? も間違いではありませんが、少しかたく聞こえます。疲れているときは I'm a bit tired today. と"
               "正直に言ってもかまいません。",
     "ex": [("I'm good, thanks. How about you?", "元気だよ、ありがとう。あなたは?"), ("Pretty good!", "かなりいいよ!"),
            ("Not bad. How are you?", "悪くないよ。そっちは?"), ("I'm a little tired today.", "今日は少し疲れています。")],
     "ph": [("How about you?", "あなたは?"), ("Not bad.", "まあまあかな(悪くない)。")], "fu": ["相づちは何て言う?", "自己紹介はどうすればいい?"]},
    {"q": "自己紹介はどうすればいい?", "keys": [r"自己紹介", r"introduce myself|self-introduction|self introduction"], "need": 1,
     "answer": "名前・住んでいる所・仕事や学校・好きなことを 1 文ずつ言うと、自然な自己紹介になります。最後に相手への質問を 1 つ入れると、"
               "会話が続きます。長く話すより、短い文をつなげるほうが伝わりやすいです。",
     "ex": [("Hi, I'm Ken. Nice to meet you.", "こんにちは、ケンです。はじめまして。"), ("I live in Saitama.", "埼玉に住んでいます。"),
            ("I work as an engineer.", "エンジニアとして働いています。"), ("I like playing the guitar. How about you?", "ギターを弾くのが好きです。あなたは?")],
     "ph": [("I work as ~.", "〜として働いています。"), ("I'm into ~.", "〜にはまっています。")],
     "fu": ["How are you? にはどう答える?", "「よろしくお願いします」は英語で?"]},
    {"q": "L と R の発音のコツは?", "keys": [r"\bl\b.*\br\b|\br\b.*\bl\b", r"発音"], "need": 1,
     "answer": "L は舌の先を上の前歯のうしろの歯ぐきにつけたまま、声を出します。R は舌の先をどこにもつけずに、少しうしろに丸めて、"
               "唇を軽くすぼめます。light / right、play / pray、glass / grass のようなペアで、ゆっくり言い分ける練習をしましょう。"
               "学ぶ画面の「発音: L と R の聞き分け」も使えます。",
     "ex": [("light / right", "光 / 右・正しい"), ("play / pray", "遊ぶ / 祈る"), ("glass / grass", "ガラス / 草"),
            ("collect / correct", "集める / 正しい")],
     "ph": [], "fu": ["聞き取れなかったときは何て言う?", "How are you? にはどう答える?"]},
    {"q": "時刻や日付はどう言う?", "keys": [r"時刻|日付|何時|なんじ", r"o'?clock|what time|\bdate\b"], "need": 1,
     "answer": "時刻は It's seven thirty.(7 時半)/ It's a quarter past seven.(7 時 15 分)/ It's ten to eight.(8 時 10 分前)のように"
               "言います。日付は May 3rd(the third)のように序数で読みます。「〜時に」は at seven、「〜日に」は on May 3rd です。",
     "ex": [("What time is it?", "いま何時?"), ("It's half past six.", "6 時半です。"), ("The meeting is at 3 p.m.", "会議は午後 3 時からです。"),
            ("My birthday is on July 7th.", "誕生日は 7 月 7 日です。")],
     "ph": [("What time ~?", "何時に〜?"), ("What's the date today?", "今日は何日?")], "fu": ["in / on / at の違いは?", "過去形の作り方は?"]},
    {"q": "英語のメールの書き方は?", "keys": [r"メール|e-?mail"], "need": 1,
     "answer": "英語のメールは「宛名 → 用件 → 結び」の順に、短く書きます。宛名は親しい相手なら Hi Tom,、ていねいにするなら "
               "Dear Mr. Smith,。はじめの 1 文で用件を伝え(I'm writing to ask about the meeting.)、頼みごとは Could you 〜? で"
               "ていねいに。最後は Thank you. や Best regards, のあとに名前を書きます。",
     "ex": [("I'm writing to ask about the meeting.", "会議についてお聞きしたくて、ご連絡しました。"),
            ("Could you send me the file by Friday?", "金曜日までにファイルを送っていただけますか?"),
            ("Thank you for your quick reply.", "早いお返事をありがとうございます。"),
            ("I look forward to hearing from you.", "お返事をお待ちしています。")],
     "ph": [("Best regards,", "よろしくお願いします(メールの結び)"), ("Thank you for your email.", "メールをありがとうございます。")],
     "fu": ["ていねいなお願いの仕方は?", "「お世話になっております」は英語で?"]},
    {"q": "「お世話になっております」は英語で?", "keys": [r"お世話|おせわ"], "need": 1,
     "answer": "メールの書き出しの「お世話になっております」にあたる決まり文句は、英語にはありません。I hope you're doing well. と"
               "一言添えるか、そのまま用件から書き始めるのが自然です。お礼を伝えたいときは Thank you for your continued support."
               "(いつもありがとうございます)と言えます。",
     "ex": [("I hope you're doing well.", "お元気でお過ごしのことと思います。"),
            ("Thank you for your continued support.", "いつもお世話になっております。"),
            ("Thank you for your help last week.", "先週はお世話になりました。")],
     "ph": [("I hope you're doing well.", "お元気ですか(メールの書き出し)")], "fu": ["英語のメールの書き方は?", "「よろしくお願いします」は英語で?"]},
    {"q": "used to の使い方は?", "keys": [r"\bused? to\b"], "need": 1, "alt": [r"\bused to\b.*(?:使い方|意味|違い)|昔はよく"],
     "answer": "used to + 動詞の元の形 で、「(今はしていないけれど)昔はよく〜した」「昔は〜だった」を表します(I used to play soccer.)。"
               "否定は I didn't use to 〜、質問は Did you use to 〜? です。be used to + -ing(〜に慣れている)は別の表現なので"
               "気をつけましょう(I'm used to getting up early.)。",
     "ex": [("I used to play soccer.", "昔はサッカーをしていました。"), ("There used to be a park here.", "昔ここには公園がありました。"),
            ("Did you use to live in Osaka?", "以前は大阪に住んでいたの?"), ("I'm used to getting up early.", "早起きには慣れています。")],
     "ph": [("I used to ~.", "昔はよく〜した。")], "fu": ["過去形の作り方は?", "現在完了(have + 過去分詞)はいつ使う?"]},
    {"q": "can と be able to の違いは?", "keys": [r"\bcan\b|\bcould\b", r"\bable to\b"], "need": 2, "alt": [r"be able to"],
     "answer": "どちらも「〜できる」ですが、can は今のこと(過去は could)にしか使えません。未来や「〜できるようになった」は "
               "be able to を使います(I'll be able to drive next year.)。過去に 1 回「なんとかできた」ことは、could より "
               "was able to が自然です(I was able to catch the last train.)。",
     "ex": [("I can swim.", "泳げます。"), ("I'll be able to drive next year.", "来年は運転できるようになります。"),
            ("I was able to catch the last train.", "なんとか終電に間に合いました。")],
     "ph": [("I was able to ~.", "(なんとか)〜できた。")], "fu": ["have to と must の違いは?", "「〜すればよかった」は英語で?"]},
    {"q": "「〜すればよかった」は英語で?", "keys": [r"すればよかった|しておけばよかった|すべきだった|ばよかった", r"should have|should've"],
     "need": 1,
     "answer": "should have + 過去分詞 で「〜すればよかった(のに、しなかった)」という後悔を言えます(I should have studied harder.)。"
               "「〜しなければよかった」は shouldn't have + 過去分詞 です(I shouldn't have eaten so much.)。人に言うと"
               "「〜すればよかったのに」という意味になります。",
     "ex": [("I should have studied harder.", "もっと勉強すればよかった。"), ("I shouldn't have eaten so much.", "あんなに食べなければよかった。"),
            ("You should have told me.", "言ってくれればよかったのに。")],
     "ph": [("I should have ~.", "〜すればよかった。")], "fu": ["過去形の作り方は?", "can と be able to の違いは?"]},
    {"q": "「〜かもしれない」は英語で?", "keys": [r"かもしれ", r"\bmight\b|\bmaybe\b|\bperhaps\b"], "need": 1,
     "answer": "「〜かもしれない」は might(または may)+ 動詞の元の形で言います(It might rain tomorrow.)。文の頭に Maybe を"
               "付けても同じ意味です(Maybe I'll stay home tonight.)。may は少し改まった言い方で、会話では might がよく使われます。",
     "ex": [("It might rain tomorrow.", "明日は雨が降るかもしれない。"), ("Maybe I'll stay home tonight.", "今夜は家にいるかも。"),
            ("She may be late.", "彼女は遅れるかもしれません。")],
     "ph": [("It might ~.", "〜かもしれない。")], "fu": ["will と be going to の違いは?", "「〜みたい」「〜そう」は英語で?"]},
    {"q": "「〜すぎる」は英語で?", "keys": [r"すぎる|すぎた|過ぎる|過ぎた|すぎて"], "need": 1,
     "answer": "「(形容詞)すぎる」は too + 形容詞です(This coffee is too hot.)。「〜しすぎた」は 動詞 + too much です"
               "(I ate too much.)。too には「多すぎて困る」という気持ちがあるので、ほめるときは so や very を使いましょう"
               "(It's so beautiful!)。",
     "ex": [("This coffee is too hot.", "このコーヒーは熱すぎる。"), ("I ate too much.", "食べすぎた。"),
            ("It's too expensive for me.", "わたしには高すぎます。")],
     "ph": [("too + 形容詞", "〜すぎる")], "fu": ["比較級(-er と more)の使い分けは?", "much / many / a lot of の違いは?"]},
    {"q": "「〜みたい」「〜そう」は英語で?", "keys": [r"(?<!て)みたい|っぽい|(?:おいし|楽し|たのし|難し|むずかし)そう",
                                               r"\bseems?\b|\blooks? like\b|\bsounds? like\b"], "need": 1,
     "answer": "見た目から「〜そう」は look(That cake looks delicious.)、聞いた話から「〜そう」は sound(That sounds fun!)、"
               "様子から「〜みたい」は seem(He seems tired.)を使います。後ろに名詞が続くときは like を付けます"
               "(It looks like rain.)。",
     "ex": [("That cake looks delicious.", "あのケーキ、おいしそう。"), ("That sounds fun!", "それは楽しそう!"),
            ("He seems tired today.", "彼は今日、疲れているみたい。"), ("It looks like rain.", "雨が降りそうだね。")],
     "ph": [("That sounds ~!", "それは〜そう!")], "fu": ["「〜かもしれない」は英語で?", "相づちは何て言う?"]},
    {"q": "make と let と have(〜させる)の違いは?", "keys": [r"\bmake\b|\bmade\b", r"\blet\b", r"させる|させて"], "need": 2,
     "answer": "どれも「人 + 動詞の元の形」で「人に〜させる」ですが、気持ちが違います。make は「(いやでも)〜させる」"
               "(My mom made me clean my room.)、let は「(したいように)〜させてあげる」(Let me help you.)、have は"
               "「(頼んで・仕事として)〜してもらう」(I had my hair cut.)です。",
     "ex": [("My mom made me clean my room.", "母に部屋を掃除させられた。"), ("Let me help you.", "手伝わせて。"),
            ("I had my hair cut yesterday.", "昨日、髪を切ってもらった。")],
     "ph": [("Let me ~.", "〜させて。")], "fu": ["動詞のあとは to と -ing のどっち?", "ていねいなお願いの仕方は?"]},
    {"q": "大きな数や値段はどう言う?", "keys": [r"値段|数字|大きな数|桁|金額", r"how much is|\bprice\b|thousand|million"], "need": 1,
     "answer": "英語は 3 けたごとに区切って数えます。1,000 = one thousand、10,000(1 万)= ten thousand、100,000(10 万)= "
               "one hundred thousand、1,000,000(100 万)= one million です。1,500 円は one thousand five hundred yen、会話では "
               "fifteen hundred yen とも言います。値段は How much is it? で聞きます。",
     "ex": [("How much is this?", "これはいくらですか?"), ("It's three thousand yen.", "3,000 円です。"),
            ("About ten thousand people came.", "約 1 万人が来ました。")],
     "ph": [("How much is it?", "いくらですか?")], "fu": ["時刻や日付はどう言う?", "ていねいなお願いの仕方は?"]},
    {"q": "電話で使う表現は?", "keys": [r"電話", r"on the phone|phone call"], "need": 1,
     "answer": "電話では、名乗るときに This is 〜 を使います(Hello, this is Ken.)。相手を呼んでもらうときは May I speak to 〜?、"
               "待ってもらうときは Could you hold on a moment?、聞き取れないときは Could you speak a little louder? と言います。",
     "ex": [("Hello, this is Ken speaking.", "もしもし、ケンです。"), ("May I speak to Ms. Tanaka?", "田中さんはいらっしゃいますか?"),
            ("Could you hold on a moment?", "少々お待ちください。"),
            ("Could you speak a little louder?", "もう少し大きな声で話していただけますか?")],
     "ph": [("This is ~.", "(電話で)〜です。")], "fu": ["聞き取れなかったときは何て言う?", "ていねいなお願いの仕方は?"]},
    {"q": "道を聞く・教える表現は?", "keys": [r"道(?:を|案内|順)|みちを", r"directions|how (?:do|can) i get to|turn (?:left|right)"],
     "need": 1,
     "answer": "道を聞くときは Excuse me, how can I get to the station? / Where is the nearest station?。教えるときは "
               "Go straight.(まっすぐ)、Turn left at the corner.(角を左に)、It's on your right.(右側にあります)、"
               "It's next to the bank.(銀行の隣)のように言います。",
     "ex": [("Excuse me, how can I get to the station?", "すみません、駅へはどう行けばいいですか?"),
            ("Go straight and turn left at the corner.", "まっすぐ行って、角を左に曲がってください。"),
            ("It's on your right.", "右側にあります。"), ("It's next to the bank.", "銀行の隣です。")],
     "ph": [("How can I get to ~?", "〜へはどう行けばいい?")], "fu": ["「すみません」は英語で?", "in / on / at の違いは?"]},
    {"q": "ていねいに断るには?", "keys": [r"断(?:る|り|わ)|ことわ", r"\bdecline\b|say no|turn down"], "need": 1,
     "alt": [r"断(?:る|り|わ)|ことわ"],
     "answer": "英語でも、まずお礼や「行きたいけれど」を言ってから断ると、やわらかく聞こえます。Thanks for asking, but I can't make it."
               "(誘ってくれてありがとう、でも行けないんだ)、I'd love to, but I have other plans.(行きたいけど予定があって)、"
               "Maybe next time!(また今度ね!)のように言います。",
     "ex": [("Thanks for asking, but I can't make it.", "誘ってくれてありがとう、でも行けないんだ。"),
            ("I'd love to, but I have other plans.", "行きたいけど、ほかに予定があるんだ。"), ("Maybe next time!", "また今度ね!"),
            ("No, thank you. I'm fine.", "いいえ、けっこうです。大丈夫です。")],
     "ph": [("I'd love to, but ~.", "ぜひそうしたいけど、〜。")], "fu": ["ていねいなお願いの仕方は?", "「すみません」は英語で?"]},
    {"q": "Hello 以外のあいさつは?", "keys": [r"あいさつ|挨拶", r"greetings?|\bhello\b"], "need": 1, "alt": [r"あいさつ|挨拶|greeting"],
     "answer": "親しい人には Hi! / Hey! が自然です。続けて How's it going? / What's up?(元気?)と聞くとよく使われます。"
               "久しぶりなら Long time no see! / It's good to see you again!、朝なら Good morning! です。How do you do? は今では"
               "ほとんど使いません。",
     "ex": [("Hi! How's it going?", "やあ! 元気?"), ("Long time no see!", "久しぶり!"),
            ("It's good to see you again!", "また会えてうれしい!"), ("Good morning! Did you sleep well?", "おはよう! よく眠れた?")],
     "ph": [("How's it going?", "元気?")], "fu": ["How are you? にはどう答える?", "自己紹介はどうすればいい?"]},
    {"q": "「もったいない」は英語で?", "keys": [r"もったいな|勿体な"], "need": 1,
     "answer": "「もったいない」にぴったりの 1 語はないので、場面で言い分けます。食べ物を残すときなどは What a waste!、"
               "It's a waste of food.、お金や時間なら a waste of money / a waste of time です。「(自分には)もったいない」は "
               "That's too good for me. と言えます。",
     "ex": [("What a waste!", "もったいない!"), ("It's a waste of food.", "食べ物がもったいない。"),
            ("Don't waste your time.", "時間をむだにしないで。")],
     "ph": [("What a waste!", "もったいない!")], "fu": ["「しょうがない」は英語で?", "「いただきます」は英語で?"]},
    {"q": "「しょうがない」は英語で?", "keys": [r"しょうがない|仕方(?:が)?ない|しかた(?:が)?ない"], "need": 1,
     "answer": "あきらめる気持ちの「しょうがない」は It can't be helped. / Oh, well.、「起きてしまったことは気にしない」なら "
               "It is what it is. と言います。人をなぐさめるときは It's not your fault.(あなたのせいじゃない)もよく使います。",
     "ex": [("It can't be helped.", "しょうがないね。"), ("Oh, well. Maybe next time.", "まあいいか。また今度。"),
            ("It's not your fault.", "あなたのせいじゃないよ。")],
     "ph": [("Oh, well.", "まあ、しょうがない。")], "fu": ["「もったいない」は英語で?", "「大丈夫」は英語で?"]},
    {"q": "「懐かしい」は英語で?", "keys": [r"懐かし|なつかし"], "need": 1,
     "answer": "「懐かしい」にぴったりの形容詞はありません。This brings back memories.(思い出がよみがえる)、I miss those days."
               "(あのころが恋しい)のように、気持ちを文で言います。nostalgic という語もありますが、会話では文で言うほうが自然です。",
     "ex": [("This song brings back memories.", "この歌、懐かしいな。"), ("I miss those days.", "あのころが懐かしい。"),
            ("Wow, it's been so long!", "わあ、懐かしい(久しぶり)!")],
     "ph": [("This brings back memories.", "懐かしいな。")], "fu": ["「しょうがない」は英語で?", "「楽しみにしてる」は英語で?"]},
    {"q": "「微妙」は英語で?", "keys": [r"微妙|びみょう|ビミョー"], "need": 1,
     "answer": "よくないことを遠回しに言う「微妙」は It's not that great. / It's just okay. / I'm not sure about it. と言います。"
               "「どちらとも言えない」なら It's hard to say.、「わずかな違い」の意味なら a subtle difference です。",
     "ex": [("It's not that great.", "微妙だね(あまりよくない)。"), ("It was just okay.", "まあまあ(微妙)だった。"),
            ("It's hard to say.", "なんとも言えない。")],
     "ph": [("It's just okay.", "微妙(まあまあ)。")], "fu": ["「大丈夫」は英語で?", "相づちは何て言う?"]},
    {"q": "「いってらっしゃい」「ただいま」は英語で?",
     "keys": [r"いってらっしゃい|行ってらっしゃい|いってきます|行ってきます|ただいま|おかえり|お帰り"], "need": 1,
     "answer": "出かけるときや帰ったときの決まったあいさつは、英語にはありません。出かける人には Have a good day! / See you later!、"
               "出かける自分は I'm heading out!、帰ったときは I'm home!、むかえる人は Welcome back! / How was your day? と言います。",
     "ex": [("Have a good day!", "いってらっしゃい!"), ("I'm heading out!", "いってきます!"), ("I'm home!", "ただいま!"),
            ("Welcome back! How was your day?", "おかえり! 今日はどうだった?")],
     "ph": [("Have a good day!", "いってらっしゃい!")], "fu": ["「いただきます」は英語で?", "「お疲れさま」は英語で?"]},
    {"q": "「どうぞ」は英語で?", "keys": [r"どうぞ"], "need": 1,
     "answer": "「どうぞ」は場面で言い分けます。物を渡すときは Here you are. / Here you go.、先をゆずるときは After you.、"
               "「してもいいですよ」と許すときは Go ahead.、部屋に入ってもらうときは Please come in. です。",
     "ex": [("Here you are.", "(渡しながら)どうぞ。"), ("After you.", "(ドアなどで)お先にどうぞ。"),
            ("Go ahead.", "(してもいいですよ)どうぞ。"), ("Please come in.", "どうぞお入りください。")],
     "ph": [("Here you go.", "はい、どうぞ。")], "fu": ["「〜してもいい?」は英語で?", "「すみません」は英語で?"]},
]
_FAQ_RX = [([re.compile(k, re.I) for k in f["keys"]], [re.compile(k, re.I) for k in f.get("alt", [])]) for f in FAQ]
LESSON_ALIASES = {"be 動詞": "be-verb", "be動詞": "be-verb", "一般動詞": "be-verb", "三単現": "third-s", "三人称": "third-s",
                  "冠詞": "articles", "過去形": "past", "疑問文": "questions", "進行形": "progressive", "複数形": "plural",
                  "数えられ": "plural", "未来": "future", "現在完了": "perfect", "前置詞": "prepositions", "不定詞": "verbs-to",
                  "動名詞": "verbs-to", "気持ち": "feelings-ed", "比較": "comparison", "最上級": "comparison", "ていねい": "polite",
                  "丁寧": "polite", "関係代名詞": "relative", "仮定法": "conditional", "もし": "conditional", "受け身": "passive",
                  "受動態": "passive"}


def faq_match(question: str) -> Optional[Dict[str, Any]]:
    """いちばん合う「よくある質問」(なければ None)。"""
    best, best_score = None, 0
    for f, (keys, alts) in zip(FAQ, _FAQ_RX):
        hits = sum(1 for k in keys if k.search(question))
        alt = sum(1 for k in alts if k.search(question))
        if hits < f["need"] and not alt:
            continue
        score = hits + 2 * alt
        if score > best_score:
            best, best_score = f, score
    return best


def find_lessons(text: str) -> List[str]:
    """テーマに合う文法レッスンの ID(合う順)。"""
    low = str(text or "").lower()
    scored: List[Tuple[int, str]] = []
    def part_in(p: str) -> bool:
        if re.fullmatch(r"[ -~]+", p):           # 英語の部分: 単語として。the・on のようなありふれた語は数えない
            k = p.lower()
            return len(k) >= 3 and k not in _STOP and re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", low) is not None
        return p in text

    for lesson in ll.LESSONS:
        s = 0
        parts = [p.strip() for p in re.split(r"[()()・/]", lesson["title"]) if len(p.strip()) >= 2]
        if lesson["title"] in text or any(part_in(p) for p in parts):
            s += 5
        s += sum(2 for kw in lesson["match"] if len(kw) >= 3 and re.search(r"(?<![a-z])" + re.escape(kw) + r"(?![a-z])", low))
        s += sum(5 for k, lid in LESSON_ALIASES.items() if lid == lesson["id"] and k in text)
        if s:
            scored.append((s, lesson["id"]))
    return [lid for _, lid in sorted(scored, key=lambda x: -x[0])]


def _all_items() -> List[Tuple[str, str, str, str]]:
    return [(en, ja, note, d["id"]) for d in lc.DECKS for en, ja, note in lc.items(d)]


_CHECK_Q = re.compile(r"(合って|あって|正しい|ただしい|間違|まちが|おかしい|自然|変じゃない|へんじゃない|\bcorrect\b|"
                      r"\bright\?|\bok\?|\bokay\?|\bnatural\b)", re.I)
_JA_EN_Q = [re.compile(r"「(.+?)」\s*(?:って|は|を|と)?\s*(?:英語|えいご)"),
            re.compile(r"^(.+?)\s*(?:って|は|を)\s*(?:英語|えいご)で"),
            re.compile(r"(?:英語|えいご)で\s*「?(.+?)」?\s*(?:は|って)\s*(?:何|なん|どう)"),
            re.compile(r"how (?:do you|do i|can i|to|would you) say (.+?) in english", re.I)]
_MEAN_Q = [re.compile(r"[\"“「']?([A-Za-z][A-Za-z' -]{0,40}?)[\"”」']?\s*(?:って|は|の)\s*(?:どういう|どんな|なんて|何て)?\s*(?:意味|いみ)"),
           re.compile(r"what does [\"“']?(.+?)[\"”']? mean", re.I),
           re.compile(r"(?:meaning of|define) [\"“']?(.+?)[\"”']?\??$", re.I)]


def _english_part(text: str) -> str:
    """質問の中のいちばん長い英文(3 語以上)。"""
    runs = re.findall(r"[A-Za-z][A-Za-z0-9' ,.!?-]*[A-Za-z0-9.!?]", str(text or ""))
    runs = [r.strip() for r in runs if len(r.split()) >= 3]
    return max(runs, key=len) if runs else ""


def _ans(answer: str, examples: Sequence[Pair] = (), phrases: Sequence[Pair] = (), followups: Sequence[str] = ()) -> AskAnswer:
    return AskAnswer(answer=answer, examples=[AskExample(en=e, ja=j) for e, j in examples][:4],
                     phrases=[AskExample(en=e, ja=j) for e, j in phrases][:3], followups=list(followups)[:3])


def _check_answer(sentence: str) -> AskAnswer:
    found = grammar.check(sentence, limit=5)
    better = better_lines([sentence], limit=1)
    if found:
        fixed = grammar.fix(sentence)
        parts = [f"「{c['original']}」→「{c['corrected']}」({c['explanation']})" for c in found]
        answer = "ローカル版の決まりで見つかった直したいところ: " + " / ".join(parts)
        ex = [(fixed, "直した文")]
    else:
        answer = "ローカル版の決まりでは、間違いは見つかりませんでした(よくある間違いの形だけを確かめています)。"
        ex = [(sentence, lj.sentence_ja(sentence) or "あなたの文")]
    if better:
        o, b, why = better[0]
        answer += f" もっと自然な言い方: “{b}”({why})"
        ex.append((b, "もっと自然な言い方"))
    return _ans(answer, ex, followups=["ていねいなお願いの仕方は?", "過去形の作り方は?"])


def _ja_en_answer(x: str, context: str = "") -> Optional[AskAnswer]:
    x = x.strip().strip("「」『』\"' ")
    if not x:
        return None
    if not lj.has_japanese(x):
        hit = lj.romaji_to_en(x)
        if not hit:
            return None
        tok, en = hit
        return _ans(f"「{tok}」は英語で “{en}” と言えます。", [(en, tok)], [(en, tok)], ["「よろしくお願いします」は英語で?"])
    en = lj.ja_to_en(x)
    bare = x.strip("。!?!? ")
    examples = [(e, j) for e, j, _, _ in _all_items() if bare and bare in j][:3]
    if not en and examples:
        en = examples[0][0]
    if not en:
        return None
    if (en, x) not in examples:
        examples.insert(0, (en, x))
    return _ans(f"「{x}」は英語で “{en}” と言えます。場面によってほかの言い方もあるので、例文も見てみましょう。",
                examples, [(en, x)], ["「よろしくお願いします」は英語で?", "ていねいなお願いの仕方は?"])


def _reading_gloss(key: str) -> str:
    for r in READINGS:
        for w, m in r["glossary"]:
            if w.lower() == key:
                return m
    return ""


def meaning_of(x: str) -> Optional[Tuple[str, List[Pair], str]]:
    """英語の語句の (意味, 例文, メモ)。教材・よくある質問の例文・読み物の語注・単語の意味表から。わからなければ None。"""
    key = re.sub(r"[.?!]+$", "", x.strip().strip("\"'“”「」")).lower()
    if not key or lj.has_japanese(key):
        return None
    items = _all_items() + [(e, j, "", "faq") for f in FAQ for e, j in f["ex"] if len(e.split()) >= 2 and "/" not in e]
    for en, ja, note, _ in items:
        if re.sub(r"[.?!]+$", "", en.lower()) == key:
            ex = [(e, j) for e, j, _, _ in items if e != en and re.search(r"\b" + re.escape(key) + r"\b", e.lower())][:2]
            return ja, [(en, ja)] + ex, note
    ex = [(e, j) for e, j, _, _ in items if re.search(r"\b" + re.escape(key) + r"\b", e.lower())][:3]
    for lesson in ll.LESSONS:
        for e, j in lesson["examples"]:
            if len(ex) < 3 and re.search(r"\b" + re.escape(key) + r"\b", e.lower()):
                ex.append((e, j))
    meaning = _reading_gloss(key) or lw.MEANINGS.get(key, "") or (lt.gloss(key) if " " not in key else "")
    if not meaning and not ex:
        return None
    return meaning, ex, ""


def _meaning_answer(x: str, context: str = "") -> Optional[AskAnswer]:
    got = meaning_of(x)
    if not got:
        return None
    meaning, ex, note = got
    word = x.strip().strip("\"'“”「」")
    answer = f"「{word}」は「{meaning}」という意味です。" if meaning else f"「{word}」は、次のような文で使われます。"
    if note:
        answer += f"({note})"
    if context and word.lower() in context.lower():
        ja = lj.sentence_ja(context)
        if ja:
            answer += f" この文では: {context} →「{ja}」"
    return _ans(answer, ex, [(ex[0][0], ex[0][1])] if ex else [], ["聞き取れなかったときは何て言う?", "相づちは何て言う?"])


def _lesson_answer(lid: str) -> AskAnswer:
    lesson = ll.lesson_by_id(lid)
    answer = (lesson["summary"] + " ポイント: " + " / ".join(lesson["points"])
              + f"(学ぶ画面の文法レッスン「{lesson['title']}」で練習できます)")
    phrases = [(right, f"✕ {wrong} → ○ {right}") for wrong, right, _ in lesson.get("mistakes", [])[:2]]
    others = [x for x in ll.LESSONS if x["id"] != lid and x["level"] == lesson["level"]][:2]
    return _ans(answer, [(e, j) for e, j in lesson["examples"]], phrases, [f"「{x['title']}」について教えて" for x in others])


# 言葉の質問のうち、決まった説明より先に答えるもの(過去形・複数形・反対の言葉・似た言葉・発音)
_WORD_FIRST = (lw._PAST_Q, lw._PAST_Q_JA, lw._PLURAL_Q, lw._PLURAL_Q_JA, lw._OPP_Q, lw._OPP_Q_JA, lw._SYN_Q, lw._SYN_Q_JA,
               lw._PRON_Q, lw._PRON_Q_JA)
_WORD_FU = [((lw._PAST_Q, lw._PAST_Q_JA), ["過去形の作り方は?", "現在完了(have + 過去分詞)はいつ使う?"]),
            ((lw._PLURAL_Q, lw._PLURAL_Q_JA), ["much / many / a lot of の違いは?", "a と the の違いは?"]),
            ((lw._PRON_Q, lw._PRON_Q_JA), ["L と R の発音のコツは?", "聞き取れなかったときは何て言う?"]),
            ((lw._OPP_Q, lw._OPP_Q_JA, lw._SYN_Q, lw._SYN_Q_JA), ["fun と funny の違いは?", "interested と interesting の違いは?"])]


def _word_answer(q: str, first: bool) -> Optional[AskAnswer]:
    """言葉の質問(過去形・反対の言葉・例文・違い・勉強のしかた)への答え。first なら、決まった説明より先に答えるものだけ。"""
    if first and not any(rx.search(q) for rx in _WORD_FIRST):
        return None
    try:
        got = lw.answer(q)
    except Exception:  # noqa: BLE001 - 読めなくても、ほかの答え方を試す
        return None
    if not got:
        return None
    (en, ja), examples = got
    tips = lw.STUDY_TIPS + lw.VOCAB_TIPS + lw.EXAM_TIPS
    if (en, ja) in tips:                            # 勉強のしかた: コツをいくつか
        rest = [tuple(e) for e in examples if tuple(e) != (en, ja) and tuple(e) in tips]
        return _ans("".join(x[1] for x in [(en, ja)] + rest[:3]), [], [], ["単語の覚え方は?", "英語のメールの書き方は?"])
    fu = next((f for rxs, f in _WORD_FU if any(rx.search(q) for rx in rxs)),
              ["see / look / watch の違いは?", "say / tell / speak / talk の違いは?"])
    ex = [(e[0], e[1]) for e in examples]
    return _ans(re.sub(r"^いいよ!\s*", "", ja), ex, ex[:1], fu)


def ask(question: str, context: str = "") -> AskAnswer:
    """質問箱(用意した説明から答える。見つからなければ、使える聞き方を案内する)。"""
    q = _clean(question, 500)
    ctx = _clean(context, 800)
    if _CHECK_Q.search(q):
        sentence = _english_part(q) or _english_part(ctx)
        if sentence:
            return _check_answer(sentence)
    for rx in _MEAN_Q:
        m = rx.search(q)
        if m:
            got = _meaning_answer(m.group(1), ctx)
            if got:
                return got
    got = _word_answer(q, True)                     # 「go の過去形は?」「comfortable の発音は?」
    if got:
        return got
    f = faq_match(q)
    if f:
        return _ans(f["answer"], f["ex"], f["ph"], f["fu"])
    got = _word_answer(q, False)                    # 「make と do の違いは?」「英語が上達するには?」
    if got:
        return got
    for rx in _JA_EN_Q:
        m = rx.search(q)
        if m:
            got = _ja_en_answer(m.group(1), ctx)
            if got:
                return got
    lessons = find_lessons(q)
    if lessons:
        return _lesson_answer(lessons[0])
    if not lj.has_japanese(q) and 1 <= len(q.split()) <= 5:
        got = _meaning_answer(q, ctx)
        if got:
            return got
    if lj.has_japanese(q):
        got = _ja_en_answer(re.sub(r"[??]$", "", q), ctx)
        if got:
            return got
    return _ans(f"ローカル版の質問箱は、用意した説明(よくある質問 {len(FAQ)} 個・文法レッスン {len(ll.LESSONS)} 個・教材のフレーズ・"
                "単語の意味)から答えます。この質問にぴったりの説明は見つかりませんでした。「〇〇は英語で?」「〇〇ってどういう意味?」"
                "「この文は合ってる? 〜」のように聞くか、下の質問を試してみてください。",
                followups=["for と to の違いは?", "現在完了(have + 過去分詞)はいつ使う?", "「よろしくお願いします」は英語で?"])


def ask_from(text: str) -> AskAnswer:
    """Claude に渡すのと同じ材料から(learn_ai.ask_prompt)。"""
    m = re.search(r"^Question: (.*)$", str(text or ""), re.M)
    c = re.search(r"^Context: (.*)$", str(text or ""), re.M)
    return ask(m.group(1) if m else str(text or ""), c.group(1) if c else "")


# ---------------------------------------------------------------------------
# テーマのドリル
# ---------------------------------------------------------------------------
def _lesson_item(d: Dict[str, Any], lesson: Dict[str, Any]) -> DrillItem:
    why = d.get("why") or lesson["summary"].split("。")[0] + "。"
    t = d["type"]
    if t == "choice":
        return DrillItem(type="choice", ja=d.get("ja", ""), question=d["q"], options=list(d["options"]),
                         answer=d["options"][d["answer"]], alts=[], explanation=why)
    if t == "fix":
        return DrillItem(type="fix", ja=d.get("ja", ""), question=d["q"], options=[], answer=d["answer"],
                         alts=list(d.get("alts", [])), explanation=why)
    return DrillItem(type=t, ja=d.get("ja", ""), question="", options=[], answer=d["answer"],
                     alts=list(d.get("alts", [])), explanation=why)


def _word_items(f: Dict[str, Any], rng: random.Random) -> List[DrillItem]:
    """「よくある質問」の例文から: 違いを聞いた語を空欄にする選択問題と、日本語から言う問題。"""
    out: List[DrillItem] = []
    words = f.get("words", [])
    for en, ja in f["ex"]:
        toks = en.split()
        idx = [i for i, t in enumerate(toks) if re.sub(r"[^A-Za-z']", "", t).lower() in words]
        if idx and len(toks) >= 3:
            i = idx[0]
            w = re.sub(r"[^A-Za-z']", "", toks[i])
            q = " ".join(toks[:i] + [toks[i].replace(w, "___")] + toks[i + 1:])
            opts = list(dict.fromkeys([w.lower() if i else w] + [x if i else x.capitalize() for x in words if x != w.lower()]))
            out.append(DrillItem(type="choice", ja=ja, question=q, options=opts[:4], answer=opts[0], alts=[],
                                 explanation=f["answer"].split("。")[0] + "。"))
        if len(toks) >= 3:
            out.append(DrillItem(type="speak", ja=ja, question="", options=[], answer=en, alts=[], explanation=f["q"]))
    return out


def _deck_drills(did: str, rng: random.Random) -> List[DrillItem]:
    deck = lc.deck_by_id(did)
    pool = [(en, ja) for en, ja, _ in lc.items(deck)]
    out: List[DrillItem] = []
    why = f"教材「{deck.get('title', '')}」のフレーズ"
    for en, ja in pool:
        k, n = rng.random(), len(en.split())
        if k < 0.35 and 4 <= n <= 12:
            out.append(DrillItem(type="order", ja=ja, question="", options=[], answer=en, alts=[], explanation=why))
            continue
        if k < 0.7:
            c = lq._cloze(en, ja, pool, rng)
            if c and c["q"].count("___") == 1:
                out.append(DrillItem(type="choice", ja=ja, question=c["q"], options=list(c["options"]),
                                     answer=c["options"][c["answer"]], alts=[], explanation=why))
                continue
        out.append(DrillItem(type="speak", ja=ja, question="", options=[], answer=en, alts=[], explanation=why))
    return out


def find_decks(text: str) -> List[str]:
    """テーマに合う教材(題・説明・フレーズの言葉で)。"""
    text = str(text or "")
    words = _topic_words(text)
    scored = []
    for d in lc.DECKS:
        s = 0
        head = d["title"] + " " + d["desc"]
        if lj.has_japanese(text):
            s += sum(4 for part in re.split(r"[・、/\s]", text) if len(part) >= 2 and part in head)
        bag = _lemmas(_words(" ".join(en for en, _, _ in lc.items(d))))
        s += len(words & bag)
        if s >= 2:
            scored.append((s, d["id"]))
    return [did for _, did in sorted(scored, key=lambda x: -x[0])]


def drills(focus: str, n: int = 8, rng: Optional[random.Random] = None) -> DrillSet:
    """テーマのドリル(よくある質問の例文・レッスンの問題・教材のフレーズから)。"""
    rng = rng or random.Random()
    focus = _clean(focus, 200)
    items: List[DrillItem] = []
    title = ""
    f = faq_match(focus)
    if f and f.get("words"):
        items += _word_items(f, rng)
        title = focus
    lessons = find_lessons(focus)
    for lid in lessons[:2]:
        lesson = ll.lesson_by_id(lid)
        items += [_lesson_item(d, lesson) for d in lesson["drills"]]
        title = title or lesson["title"]
    if len(items) < n:
        for did in find_decks(focus)[:2]:
            items += _deck_drills(did, rng)
            title = title or lc.deck_by_id(did)["title"]
    if len(items) < 3:
        items += _deck_drills("talk", rng)
        title = title or "会話を続けるひとこと"
        title += "(テーマに合う教材がないので、よく使うひとことから)"
    rng.shuffle(items)
    return DrillSet(title=f"{title}(用意した教材から)" if "(" not in title else title, items=items[:max(n * 2, 12)])


def drills_from(system: str, text: str, rng: Optional[random.Random] = None) -> DrillSet:
    """Claude に渡すのと同じ指示から(learn_ai.drills_system / drills_prompt)。"""
    m = re.search(r"Write (\d+) NEW practice items", str(system or ""))
    f = re.search(r"^Focus: (.*)$", str(text or ""), re.M)
    return drills(f.group(1) if f else "", int(m.group(1)) if m else 8, rng)


def mistake_items(mistakes: Sequence[Any], limit: int = 3) -> List[Dict[str, Any]]:
    """自分の間違い(会話・英作文)を「直して言う」問題に。"""
    out: List[Dict[str, Any]] = []
    for m in mistakes:
        wrong = _clean(getattr(m, "wrong", "") or (m.get("wrong", "") if isinstance(m, dict) else ""), 200)
        right = _clean(getattr(m, "right", "") or (m.get("right", "") if isinstance(m, dict) else ""), 200)
        pattern = getattr(m, "pattern", "") or (m.get("pattern", "") if isinstance(m, dict) else "")
        if wrong and right and wrong.lower() != right.lower():
            out.append({"type": "fix", "q": wrong, "answer": right, "alts": [], "label": "あなたの間違いを直して言う・書く",
                        "why": f"会話で言った形です({pattern})" if pattern else "会話で言った形です"})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 会話のふり返り
# ---------------------------------------------------------------------------
TOPIC_DECKS: Dict[str, Tuple[str, ...]] = {
    "food": ("food",), "cooking": ("food",), "cafe": ("food",), "travel": ("travel",), "transport": ("travel",),
    "japan": ("travel",), "work": ("work", "phone"), "school": ("daily",), "english": ("talk",), "hobbies": ("hobby",),
    "music": ("hobby",), "movies": ("hobby",), "books": ("hobby",), "games": ("hobby",), "sports": ("hobby",),
    "nature": ("hobby",), "family": ("daily", "greet"), "today": ("daily", "feelings"), "weekend": ("daily", "hobby"),
    "routine": ("daily",), "health": ("health",), "shopping": ("shopping",), "fashion": ("shopping",),
    "seasons": ("daily",), "holidays": ("feelings",), "future": ("opinion",), "memories": ("daily",),
    "hometown": ("greet",), "animals": ("daily",), "tech": ("phone",),
}
GOAL_FOR = {
    "third-person -s": "he / she や「私の母」のあとの動詞に -s を付けて話してみましょう(She likes 〜 / He goes 〜)。",
    "base form": "did / can / will / to のあとは動詞の元の形で言ってみましょう(I didn't go / I can swim)。",
    "be + agree": "I agree. / I think 〜. のように、am を付けずに言ってみましょう。",
    "be + verb": "I live 〜 / I want 〜 のように、動詞の前の am / are を外して言ってみましょう。",
    "past tense": "昨日や週末のことを、過去形で 3 文話してみましょう(I went 〜 / I ate 〜 / I saw 〜)。",
    "go there": "go there / go home のように、there や home の前の to を外して言ってみましょう。",
    "an": "母音の音で始まる語の前は an(an apple / an hour)。次の会話で意識してみましょう。",
    "feeling -ed": "自分の気持ちは -ed の形で(I'm bored / I'm excited)言ってみましょう。",
    "interested in": "「〜に興味がある」は I'm interested in 〜。次の会話で 1 回使ってみましょう。",
    "to + verb": "want / need / would like のあとは to + 動詞(I want to go)。次の会話でやりたいことを 2 つ言ってみましょう。",
    "modal + base": "can / will / must のあとは動詞の元の形(I can swim / I'll go)。できることを 3 つ言ってみましょう。",
    "-ing": "enjoy / finish / How about のあとは -ing(I enjoy cooking)。好きなことを -ing で言ってみましょう。",
    "article": "仕事や立場は a / an を付けて(I'm a student)、国や町の名前には the を付けずに言ってみましょう。",
    "plural": "2 つ以上は複数形(two brothers / one of my friends)。家族や友だちの話で意識してみましょう。",
    "preposition": "時の前置詞(in the morning / at night / on Monday / in July)を意識して、1 日の予定を話してみましょう。",
    "comparative": "短い形容詞は -er / -est(easier / the cheapest)。2 つのものを比べて話してみましょう。",
    "word order": "文の中の疑問は Do you know where the station is? の順。道や時間をたずねる練習をしてみましょう。",
    "present perfect": "経験は I have been to 〜、過去の時を言うなら I went to 〜 last year。旅行の話で使い分けてみましょう。",
    "many / much": "数えられるものは many、数えられないものは much / a lot of。持ち物や時間の話で使ってみましょう。",
    "extra word": "explain / discuss / visit / contact は前置詞なしで(explain the rule / visit Kyoto)言ってみましょう。",
    "word choice": "lend と borrow、tell と say、take a photo のような言葉の組み合わせを、会話で 1 つ使ってみましょう。",
    "spelling": "まちがえやすいつづり(tomorrow / because / beautiful)を、英作文で 3 回書いてみましょう。",
}


def useful_for(lines: Sequence[str], limit: int = 5, rng: Optional[random.Random] = None) -> List[Pair]:
    """話した話題に合う、使えると便利な表現(まだ使っていないもの)。"""
    joined = " ".join(lines)
    low = joined.lower()
    rng = rng or random.Random(len(joined))
    topics: List[str] = []
    for ln in lines:
        t = lt.find_topic(ln)
        if t and t not in topics:
            topics.append(t)
    decks: List[str] = []
    for t in topics:
        decks += [d for d in TOPIC_DECKS.get(t, ()) if d not in decks]
    if "?" not in joined:
        decks.insert(0, "talk")
    decks = list(dict.fromkeys(decks or ["talk", "feelings"]))
    said = _lemmas(_content(joined))
    out: List[Pair] = []
    for did in decks:
        items = [(en, ja) for en, ja, _ in lc.items(lc.deck_by_id(did)) if en.lower().rstrip(".!?") not in low]
        items.sort(key=lambda p: (-len(_lemmas(_content(p[0])) & said), rng.random()))
        for p in items[:2]:
            if p not in out:
                out.append(p)
        if len(out) >= limit:
            break
    return out[:limit]


def debrief(text: str) -> DebriefResult:
    """会話のふり返り(決まりで直し、言い換え・話題に合う表現・次の目標・レベルの目安)。"""
    lines = learner_lines(text)
    found = check_lines(lines, 5)
    joined = " ".join(lines)
    words = sum(len(_words(ln)) for ln in lines)
    topics = list(dict.fromkeys(t for t in (lt.find_topic(ln) for ln in lines) if t))
    about = "・".join(lt.topic_ja(t) for t in topics[:3])
    summary = (f"今日は{about}について話しました" if about else "今日はいろいろなことを話しました") + \
        f"(あなたの発言 {len(lines)} 回・{words} 語。ローカル版は決まりで確かめています)。"
    strengths = [f"{len(lines)} 回、英語で話しました(合わせて {words} 語)。"] if lines else []
    strengths += good_points(joined, found, spoken=True)
    if lines and words / len(lines) >= 6:
        strengths.append("1 回の発言が長めで、よく話せています。")
    if found:
        top = found[0]
        goal = GOAL_FOR.get(top["pattern"], f"「{top['original']}」→「{top['corrected']}」の形に気をつけて、次の会話で使ってみましょう。")
    elif lines and words / len(lines) < 5:
        goal = "答えのあとに 1 文つけ足して話してみましょう(理由・いつ・だれと)。"
    elif "?" not in joined:
        goal = "ナビにも質問を 1 つ返してみましょう(What about you? / How was your day?)。"
    else:
        goal = "下の「使えると便利な表現」を 1 つ、次の会話で使ってみましょう。"
    ups = better_lines(lines, limit=5)
    return DebriefResult(summary=summary, strengths=list(dict.fromkeys(strengths))[:3], corrections=_fixes(found),
                         upgrades=[CoachTip(original=o, better=b, explanation=w) for o, b, w in ups],
                         useful=[AskExample(en=e, ja=j) for e, j in useful_for(lines)], next_goal=goal if lines else "",
                         level=estimate_level(joined, len(found)))


# ---------------------------------------------------------------------------
# 決まった文を翻訳の表に(読み物・質問箱の例文・よくある流れ)
# ---------------------------------------------------------------------------
lj.register([p for r in READINGS for p in r["lines"]])
lj.register([p for f in FAQ for p in f["ex"]])
lj.register([(st["navi"], st["ja"]) for s in GENERIC_SCENES.values() for st in s["steps"]])


def stats() -> Dict[str, int]:
    """ローカル版の学ぶ画面の材料の数(ドキュメント・自己診断用)。"""
    return {"readings": len(all_readings()), "written": len(READINGS), "faq": len(FAQ), "scenes": len(lc.SCENARIOS),
            "generic_scenes": len(GENERIC_SCENES), "free_map": len(FREE_MAP), "better": len(MORE_BETTER) + len(POLITE_BETTER)}
