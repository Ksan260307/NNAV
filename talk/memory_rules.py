"""ナビの記憶の決まり: 項目名の言い換え・値の整え方・似た値の見分け方・ミスの種類のまとめ方。

memory.py(覚える・忘れる)と navi.py(振り返り)から使う。決まりは小さな表で持ち、
振り返り(Claude)の言い方がぶれても、同じことを同じ項目に覚えられるようにする。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# 項目名
# ---------------------------------------------------------------------------
KEY_ALIASES: Dict[str, str] = {
    # 名前・呼び方
    "first_name": "name", "full_name": "name", "my_name": "name", "real_name": "name",
    "nick_name": "nickname", "nicknames": "nickname", "preferred_name": "nickname", "call_me": "nickname",
    # 出身・住まい
    "home_town": "hometown", "from": "hometown", "birthplace": "hometown", "born_in": "hometown",
    "origin": "hometown", "comes_from": "hometown", "is_from": "hometown", "home_country": "hometown",
    "lives": "lives_in", "live_in": "lives_in", "living_in": "lives_in", "city": "lives_in",
    "residence": "lives_in", "location": "lives_in", "current_city": "lives_in", "address": "lives_in",
    # 仕事・学校
    "occupation": "job", "work": "job", "profession": "job", "works_as": "job", "career": "job",
    "job_title": "job", "position": "job",
    "workplace": "company", "employer": "company", "works_at": "company", "company_name": "company",
    "university": "school", "college": "school", "high_school": "school", "school_name": "school",
    "field_of_study": "major", "college_major": "major",
    # 好み
    "like": "likes", "loves": "likes", "love": "likes", "favorite": "likes", "favorites": "likes",
    "favourite": "likes", "favourites": "likes", "enjoys": "likes", "enjoy": "likes", "preferences": "likes",
    "dislike": "dislikes", "hates": "dislikes", "hate": "dislikes", "does_not_like": "dislikes",
    "doesnt_like": "dislikes", "not_like": "dislikes",
    "hobby": "hobbies", "interests": "hobbies", "interest": "hobbies", "pastime": "hobbies", "pastimes": "hobbies",
    # 家族・ペット
    "pet": "pets", "has_pet": "pets", "animals": "pets",
    "family_member": "family", "family_members": "family", "siblings": "family", "children": "family",
    "kids": "family",
    # そのほか
    "birth_date": "birthday", "date_of_birth": "birthday", "bday": "birthday", "dob": "birthday",
    "born_on": "birthday", "birthdate": "birthday", "birth_day": "birthday", "years_old": "age",
    "goals": "goal", "dream": "goal", "english_goal": "goal", "learning_goal": "goal",
    "language": "languages", "speaks": "languages", "skill": "skills",
}
# 値が 1 つに決まる項目 / いくつもある項目(振り返りの判定がぶれても、この扱いに固定する)
SINGLE_KEYS: FrozenSet[str] = frozenset({
    "name", "nickname", "age", "birthday", "hometown", "lives_in", "job", "company", "school", "major",
    "goal", "gender", "nationality", "native_language", "english_level", "blood_type", "partner"})
MULTI_KEYS: FrozenSet[str] = frozenset({
    "likes", "dislikes", "hobbies", "pets", "family", "languages", "skills", "friends", "sports", "music",
    "plans", "visited"})
# 大事な項目: 記憶があふれても忘れず、会話の指示にいつも入れる(この順に並べる)
CORE_KEYS: Tuple[str, ...] = ("name", "nickname", "age", "birthday", "hometown", "lives_in", "job",
                              "company", "school", "major", "goal", "family", "pets")
OPPOSITE_KEYS: Dict[str, str] = {"likes": "dislikes", "dislikes": "likes"}
# 予定・今日のことなど、時間の決まった項目(項目名にこの印があれば TEMPORAL_DAYS 日で期限切れ)
TEMPORAL_MARKS: Tuple[str, ...] = ("plan", "today", "tonight", "tomorrow", "this_week", "next_week",
                                   "weekend", "schedule", "upcoming", "this_month", "next_month",
                                   "appointment")
TEMPORAL_DAYS = 14

KEY_LIMIT = 40
VALUE_LIMIT = 80


def canonical_key(key: str, subject: str = "user") -> str:
    """項目名を snake_case にして、言い換えをまとめる。"""
    k = re.sub(r"[^a-z0-9]+", "_", str(key or "").strip().lower()).strip("_")
    k = re.sub(r"^(user|operator|the_operator|my)_", "", k)
    if subject == "navi":
        k = re.sub(r"^(navi|your)_", "", k)
    return KEY_ALIASES.get(k, k)


def is_single(key: str, said: bool, existing: Optional[bool] = None) -> bool:
    """値が 1 つに決まる項目か。決まりにある項目は決まりどおり、ない項目は最初に覚えたときの扱い。"""
    if key in SINGLE_KEYS:
        return True
    if key in MULTI_KEYS:
        return False
    return existing if existing is not None else bool(said)


def is_temporal(key: str) -> bool:
    return any(mark in key for mark in TEMPORAL_MARKS)


# ---------------------------------------------------------------------------
# 値
# ---------------------------------------------------------------------------
JUNK_VALUES: FrozenSet[str] = frozenset({
    "it", "that", "this", "something", "anything", "nothing", "yes", "no", "none", "unknown", "n/a", "na",
    "null", "not sure", "unsure", "same", "etc", "true", "false", "nil", "?", "-"})
_STRIP = " \t\"'`“”‘’「」『』()[]{}<>.,;:!?。、・*_"


def clean_value(value: str, limit: int = VALUE_LIMIT) -> str:
    """1 行にし、前後の引用符・かっこ・句読点を落とす。長い値は語の切れ目で縮める(捨てない)。"""
    s = " ".join(str(value or "").split()).strip(_STRIP).lstrip("#").strip()
    if len(s) > limit:
        cut = s[:limit].rsplit(" ", 1)[0]
        s = (cut if len(cut) >= limit // 2 else s[:limit]).rstrip(" ,;:-")
    return s


def is_junk(value: str) -> bool:
    v = value.strip().lower()
    return not v or v in JUNK_VALUES or not re.search(r"\w", v)


def clean_paragraph(text: str, limit: int) -> str:
    """自己像・思い出: 見出し記号を外して 1 段落にし、文の切れ目で limit 文字までに縮める。"""
    lines = [re.sub(r"^\s*(#+|[-*•]|\d+[.)])\s*", "", ln) for ln in str(text or "").splitlines()]
    s = " ".join(" ".join(lines).split())
    if len(s) > limit:
        cut = s[:limit]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        s = cut[:end + 1] if end >= limit // 2 else cut.rsplit(" ", 1)[0]
    return s.strip()


# ---------------------------------------------------------------------------
# 似た値
# ---------------------------------------------------------------------------
STOPWORDS: FrozenSet[str] = frozenset(
    "a an the of to in on at for and or with my your his her their our its is are am was were be "
    "being been it this that these those very really so much many some any just also".split())


def stem(w: str) -> str:
    """ごく簡単な語幹(複数形・-ing・-ed をそろえる)。比べるときだけに使う。"""
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
        return w[:-1] if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "lsaeiou" else w
    if len(w) > 4 and w.endswith("ed") and not w.endswith("eed"):
        w = w[:-2]
        return w[:-1] if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "lsaeiou" else w
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", str(text or "").lower().replace("'", ""))


def tokens(text: str) -> Set[str]:
    """比べるための語の集まり(小文字・語幹・よくある語を除く)。"""
    return {stem(w) for w in words(text) if w not in STOPWORDS}


# 思い出・名場面を探すときに無視する語(「what did we talk about」のような、どの思い出にも当たる語。語幹で)
QUERY_COMMON: FrozenSet[str] = frozenset(
    "we i you he she they me us what when where who why how which did do doe done talk chat about remember tell "
    "told said say today yesterday week month time day last other thing lot good nice yes no not can could would "
    "will have has had get got go went know think operator navi".split())


def query_tokens(text: str) -> Set[str]:
    """思い出・名場面を探すための語(よくある語と、どの思い出にも当たる語を除く)。"""
    return tokens(text) - QUERY_COMMON


def norm_text(text: str) -> str:
    """大文字・句読点・冠詞の違いを無視した形。"""
    ws = words(text)
    while ws and ws[0] in ("a", "an", "the"):
        ws = ws[1:]
    return " ".join(ws)


def same_item(a: str, b: str) -> bool:
    """同じものを指しているか(「a dog」と「Dog」、「dogs」と「dog」)。"""
    if norm_text(a) == norm_text(b):
        return bool(norm_text(a)) or a.strip().lower() == b.strip().lower()
    ta, tb = tokens(a), tokens(b)
    return bool(ta) and ta == tb


def covers(a: str, b: str) -> bool:
    """片方がもう片方をくわしくしたものか(「soccer」と「playing soccer」)。"""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return False
    small, big = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return small <= big and len(small) / len(big) >= 0.5


def overlap(a: Set[str], b: Set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def contains_phrase(text: str, phrase: str) -> bool:
    """文の中に、その表現が語の切れ目どおりに入っているか(大文字・句読点は無視)。"""
    p = " ".join(words(phrase))
    return bool(p) and f" {p} " in f" {' '.join(words(text))} "


# ---------------------------------------------------------------------------
# ナビの個性
# ---------------------------------------------------------------------------
_POS = frozenset({"love", "like", "enjoy", "adore", "fond"})
_NEG = frozenset({"hate", "dislike", "detest", "not", "dont", "doesnt", "never", "cant", "cannot"})
_SENTI = _POS | _NEG | {"really", "kind", "bit", "little"}


def trait_polarity(trait: str) -> Tuple[int, FrozenSet[str]]:
    """好き(+1)・嫌い(-1)・どちらでもない(0)と、何についてか。"""
    ws = [w for w in words(trait)]
    stems = {stem(w) for w in ws}
    sign = -1 if stems & _NEG else (1 if stems & _POS else 0)
    core = frozenset(stem(w) for w in ws if w not in STOPWORDS and stem(w) not in _SENTI)
    return sign, core


def similar_trait(a: str, b: str) -> bool:
    if same_item(a, b):
        return True
    sa, ca = trait_polarity(a)
    sb, cb = trait_polarity(b)
    return sa == sb and bool(ca) and overlap(set(ca), set(cb)) >= 0.75


def opposite_traits(a: str, b: str) -> bool:
    """「loves rain」と「hates rain」のように、同じものについて好き嫌いが逆か。"""
    sa, ca = trait_polarity(a)
    sb, cb = trait_polarity(b)
    return sa * sb == -1 and bool(ca) and ca == cb


# 「AI なので好みはありません」「言語モデルです」のような決まり文句(個性・自己像・成長日記にしない)
_AI_RX = re.compile(
    r"\b(?:as an ai\b|i(?:'m| am) (?:just |only )?an? (?:ai|artificial intelligence|language model|chatbot)\b|"
    r"(?:large )?language model\b|"
    r"(?:do not|don't|does not|doesn't|can't|cannot) (?:really |actually )?(?:have|feel|experience) (?:any |real )?"
    r"(?:personal )?(?:preferences|feelings|emotions|opinions|likes|tastes)\b|"
    r"no (?:real |personal )?(?:preferences|feelings|emotions|opinions) of (?:my|its) own\b)", re.I)
_AI_ONLY_RX = re.compile(r"^(?:i am |i'm |is |am |being )?(?:just |only )?(?:an? )?(?:ai|assistant|robot|"
                         r"program|chatbot|navi|ai assistant|digital companion)$", re.I)


def is_ai_disclaimer(text: str) -> bool:
    """AI の決まり文句か(「as an AI I don't have preferences」「an AI」だけ、など)。"""
    s = " ".join(str(text or "").split()).strip(" .!")
    return bool(_AI_RX.search(s) or _AI_ONLY_RX.match(s))


# 個性の種類: 好き・苦手・口癖・考え・性格(成長画面の並びと、指示での書き方)
TRAIT_CATEGORIES: Tuple[str, ...] = ("like", "dislike", "habit", "opinion", "nature")
_HABIT_RX = re.compile(r"^(?:often |always |usually |sometimes |tends to )?(?:says?|uses?|likes to say|loves to say|"
                       r"keeps saying|calls)\b|[\"“”]|\bcatch ?phrase\b|\bhabit\b|\bquirk\b", re.I)
_OPINION_RX = re.compile(r"^(?:thinks?|believes?|feels? that|is (?:sure|convinced) that|finds? that)\b|"
                         r"\bopinion\b", re.I)
_DISLIKE_RX = re.compile(r"\b(?:afraid of|scared of|can't stand|cannot stand|not a fan|not into|bored by|"
                         r"tired of|annoyed by)\b", re.I)
_LIKE_RX = re.compile(r"\b(?:favou?rite|fan of|into|crazy about|excited about|interested in|curious about|"
                      r"fascinated by|prefers?)\b", re.I)


def trait_category(trait: str) -> str:
    """個性の種類(口癖 → 考え → 苦手 → 好き → 性格 の順に決まりで見る)。"""
    t = " ".join(str(trait or "").lower().split())
    if _HABIT_RX.search(t):
        return "habit"
    if _OPINION_RX.search(t):
        return "opinion"
    if _DISLIKE_RX.search(t):
        return "dislike"
    sign, _ = trait_polarity(t)
    if sign < 0:
        return "dislike"
    if sign > 0 or _LIKE_RX.search(t):
        return "like"
    return "nature"


def about_operator(trait: str, user_name: str = "") -> bool:
    """「the operator likes soccer」「Kei is …」など、あなたについての文(ナビの個性ではない)。"""
    low = " ".join(words(trait))
    if re.match(r"^(the )?(operator|user|my operator)\b", low):
        return True
    name = " ".join(words(user_name))
    return bool(name) and (low == name or low.startswith(name + " "))


# ---------------------------------------------------------------------------
# 英語のミスの種類(言い換えをまとめる。上から順に見る)
# ---------------------------------------------------------------------------
MISTAKE_RULES: Sequence[Tuple[Tuple[str, ...], str]] = (
    (("third", "3rd", "3sg", "he go", "she go", "he like", "she like"), "third-person -s"),
    (("subject-verb", "subject verb", "agreement"), "subject-verb agreement"),
    (("article", "a/an", "a/the", "the/a"), "articles (a/an/the)"),
    (("plural", "countable", "uncountable"), "plural / countable nouns"),
    (("present perfect",), "present perfect"),
    (("past", "irregular verb"), "past tense"),
    (("future", "going to"), "future (will / going to)"),
    (("preposition",), "prepositions"),
    (("word order",), "word order"),
    (("pronoun",), "pronouns"),
    (("be verb", "be-verb", "missing be", "am/is/are", "copula"), "be verbs (am/is/are)"),
    (("question", "interrogative", "do-support", "auxiliary"), "questions / do-support"),
    (("gerund", "infinitive", "to-infinitive"), "gerund / infinitive"),
    (("comparative", "superlative"), "comparatives"),
    (("word choice", "wrong word", "vocabulary", "collocation", "unnatural"), "word choice"),
    (("spelling",), "spelling"),
    (("japanese", "日本語"), "saying it in English"),
)


def canonical_pattern(label: str) -> str:
    low = " ".join(str(label or "").lower().split())
    for keys, name in MISTAKE_RULES:
        if any(k in low for k in keys):
            return name
    return " ".join(str(label or "").split())


# ---------------------------------------------------------------------------
# 発言
# ---------------------------------------------------------------------------
# 相づちだけの発言(Claude に振り返りを頼まない)。肯定的なものは気持ちを少し上げる
FILLERS_NEUTRAL: FrozenSet[str] = frozenset({
    "ok", "okay", "k", "hmm", "hm", "hmmm", "uh", "um", "umm", "mm", "mhm", "uh huh", "i see", "oh i see",
    "oh", "ah", "aha", "got it", "alright", "all right", "well"})
FILLERS_POSITIVE: FrozenSet[str] = frozenset({
    "lol", "haha", "hahaha", "wow", "cool", "nice", "great", "thanks", "thank you", "thx", "ty", "awesome"})


def filler_kind(text: str) -> str:
    """"neutral" / "positive" / ""(相づちではない)。"""
    t = " ".join(re.sub(r"[^a-z ]+", " ", str(text or "").lower()).split())
    if t in FILLERS_NEUTRAL:
        return "neutral"
    if t in FILLERS_POSITIVE:
        return "positive"
    return ""


def has_japanese(text: str) -> bool:
    return bool(re.search(r"[぀-ヿ㐀-鿿]", str(text or "")))


def english_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z][A-Za-z']*", str(text or "")))


_Q_START = re.compile(r"^(?:what|where|when|who|whom|whose|why|how|which|do|does|did|are|is|am|was|were|can|could|"
                      r"would|will|have|has|had|should|shall|may|might)\b", re.I)


def is_question(text: str) -> bool:
    """質問しているか(声の文字起こしには ? がないことが多いので、文の始まりの語も見る)。"""
    t = " ".join(str(text or "").split())
    if "?" in t:
        return True
    return any(_Q_START.match(s) for s in re.split(r"(?<=[.!])\s+", t) if s)


_YOU_RX = re.compile(r"\b(?:you|your|yours|yourself)\b", re.I)


def asks_about_navi(text: str) -> bool:
    """ナビ自身のことを聞いているか(「What do you like?」「How about you?」など)。"""
    return is_question(text) and bool(_YOU_RX.search(str(text or "")))


# ---------------------------------------------------------------------------
# 語彙(あなたが使った英単語を数える)
# ---------------------------------------------------------------------------
def vocab_pairs(text: str, exclude: Sequence[str] = ()) -> List[Tuple[str, str]]:
    """数えるための英単語の (語幹, 書いたままの形)。同じ語幹は 1 回。名前と 1 文字の語(a・I 以外)は数えない。
    it's・I'm は it・i に、don't・can't はそのまま 1 語に数える。"""
    skip = {stem(w) for name in exclude for w in words(name)}
    out: List[Tuple[str, str]] = []
    seen: Set[str] = set()
    low = str(text or "").lower().replace("’", "'")
    for w in re.findall(r"[a-z]+(?:'[a-z]+)*", low):
        if "'" in w and not w.endswith("n't"):
            w = w.split("'", 1)[0]
        if len(w) < 2 and w not in ("a", "i"):
            continue
        s = stem(w)
        if s in skip or s in seen:
            continue
        seen.add(s)
        out.append((s, w))
    return out


def vocab_words(text: str, exclude: Sequence[str] = ()) -> List[str]:
    """数えるための英単語(小文字・語幹。同じ語は 1 回)。"""
    return [s for s, _ in vocab_pairs(text, exclude)]


VOCAB_MILESTONES: Tuple[int, ...] = (100, 250, 500, 750, 1000, 1500, 2000, 3000, 4000, 5000)
STREAK_MILESTONES: Tuple[int, ...] = (3, 7, 14, 30, 50, 100, 200, 365)


def milestone(before: int, after: int, steps: Sequence[int]) -> int:
    """before → after で越えた節目(いちばん大きいもの。越えていなければ 0)。"""
    hit = [m for m in steps if before < m <= after]
    return hit[-1] if hit else 0


# ---------------------------------------------------------------------------
# 練習の機会(ミスの種類ごとに、その形を自然に使える質問のしかた)
# ---------------------------------------------------------------------------
PRACTICE_HINTS: Dict[str, str] = {
    "third-person -s": "ask about the habits or tastes of someone in their life (a family member, a friend, a coworker)",
    "subject-verb agreement": "ask them to describe people or groups they know",
    "articles (a/an/the)": "ask them to describe a thing or a place in some detail",
    "plural / countable nouns": "ask how many of something they have or do (pets, books, friends, cups of coffee)",
    "present perfect": "ask 'Have you ever ...?' questions about their experiences",
    "past tense": "ask what they did yesterday, last weekend or on a past trip",
    "future (will / going to)": "ask about their plans for tonight, the weekend or next year",
    "prepositions": "ask where and when they do things, or where things are",
    "word order": "ask open questions that need a full-sentence answer",
    "pronouns": "ask them to talk about other people in their life",
    "be verbs (am/is/are)": "ask them to describe people, places and how they feel",
    "questions / do-support": "invite them to ask you a question (for example, 'Ask me anything about my day!')",
    "gerund / infinitive": "ask what they enjoy doing, want to do or plan to do",
    "comparatives": "ask them to compare two things (two cities, two foods, two seasons)",
    "word choice": "talk about topics they know well, so they can try more precise words",
    "saying it in English": "when they use Japanese, ask them to try saying a short part of it in English",
}


def practice_hint(pattern: str) -> str:
    """そのミスの形を使う機会の作り方(決まりにない種類・つづりは "")。"""
    return PRACTICE_HINTS.get(canonical_pattern(pattern), "")


# ---------------------------------------------------------------------------
# 返事の特徴(👍 / 👎 から、あなたの好きな話し方を学ぶ)
# ---------------------------------------------------------------------------
TEACHING_RX = re.compile(r"[\"“”]|\b(?:phrase|expression|idiom|saying)s?\b", re.I)
_SELF_RX = re.compile(r"\bI (?:really |just |kind of )?(?:love|like|think|feel|enjoy|prefer|hate|wish|believe|guess|"
                      r"remember|find)\b|\bmy favou?rite\b", re.I)
STYLE_KEYS: Tuple[str, ...] = ("long", "short", "question", "teach", "self")


def style_features(reply: str) -> List[str]:
    """返事の特徴: long(4 文以上か 55 語以上)/ short(2 文以下で 25 語以下)/ question(質問で終わる)/
    teach(表現を教えている)/ self(ナビ自身の好みや考えを話している)。"""
    text = " ".join(str(reply or "").split())
    if not text:
        return []
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    n = english_words(text)
    out: List[str] = []
    if len(sents) >= 4 or n >= 55:
        out.append("long")
    elif len(sents) <= 2 and n <= 25:
        out.append("short")
    if text.endswith("?"):
        out.append("question")
    if TEACHING_RX.search(text):
        out.append("teach")
    if _SELF_RX.search(text):
        out.append("self")
    return out


# ---------------------------------------------------------------------------
# 日付(予定がいつか・「昨日」「先週」がいつか)
# ---------------------------------------------------------------------------
_MONTHS: Dict[str, int] = {m: i + 1 for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
# 月の名前(省略形も)。「decided」などの語を月と取り違えない
_MONTH_RX = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
             r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?")
_WEEKDAYS: Tuple[str, ...] = ("mon", "tues", "wednes", "thurs", "fri", "satur", "sun")


def end_of_day(d: date) -> float:
    return datetime(d.year, d.month, d.day, 23, 59, 59).timestamp()


def _make_date(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_due(text: str, base_ts: float) -> float:
    """予定の文から日付を読み取り、その日の終わりの時刻を返す(読み取れなければ 0)。
    2026-12-05・Dec 5・5 December・12/5・today・tonight・tomorrow・yesterday・on Friday・
    this weekend・next week・next month(base_ts = その予定を聞いた時刻)。"""
    s = " ".join(str(text or "").lower().split())
    base = datetime.fromtimestamp(base_ts).date()

    def near_year(m: int, d: int) -> Optional[date]:     # 年のない日付: 2 か月以上前なら来年のこと
        cand = _make_date(base.year, m, d)
        if cand and (base - cand).days > 60:
            cand = _make_date(base.year + 1, m, d)
        return cand

    found: Optional[date] = None
    m = re.search(r"\b(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})\b", s)
    if m:
        found = _make_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if found is None:
        m = re.search(r"\b" + _MONTH_RX + r" (\d{1,2})(?:st|nd|rd|th)?\b", s)
        if m:
            found = near_year(_MONTHS[m.group(1)[:3]], int(m.group(2)))
    if found is None:
        m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)? (?:of )?" + _MONTH_RX, s)
        if m:
            found = near_year(_MONTHS[m.group(2)[:3]], int(m.group(1)))
    if found is None:
        m = re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", s)
        if m and 1 <= int(m.group(1)) <= 12:
            found = near_year(int(m.group(1)), int(m.group(2)))
    if found is None:
        if re.search(r"\bday after tomorrow\b", s):
            found = base + timedelta(days=2)
        elif re.search(r"\btomorrow\b", s):
            found = base + timedelta(days=1)
        elif re.search(r"\byesterday\b", s):
            found = base - timedelta(days=1)
        elif re.search(r"\b(?:today|tonight|this (?:morning|afternoon|evening))\b", s):
            found = base
    if found is None:
        m = re.search(r"\b(mon|tues|wednes|thurs|fri|satur|sun)day\b", s)
        if m:
            delta = (_WEEKDAYS.index(m.group(1)) - base.weekday()) % 7
            found = base + timedelta(days=delta or 7)
    if found is None:
        if re.search(r"\bweekend\b", s):
            found = base + timedelta(days=(6 - base.weekday()) % 7)       # 次の日曜まで
        elif re.search(r"\bnext week\b", s):
            found = base + timedelta(days=7)
        elif re.search(r"\bnext month\b", s):
            found = base + timedelta(days=30)
    return end_of_day(found) if found else 0.0


_NUMBERS: Dict[str, int] = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def time_window(text: str, now: float) -> Optional[Tuple[float, float]]:
    """「昨日」「先週」「この前」など、いつのことかを言っていれば、その期間 (始め, 終わり) を返す。"""
    s = " ".join(str(text or "").lower().split())
    today = datetime.fromtimestamp(now).date()

    def days(a: int, b: int) -> Tuple[float, float]:     # a 日前の朝 〜 b 日前の夜
        start = today - timedelta(days=a)
        return datetime(start.year, start.month, start.day).timestamp(), end_of_day(today - timedelta(days=b))

    if re.search(r"day before yesterday|おととい|一昨日", s):
        return days(2, 2)
    if re.search(r"\byesterday\b|昨日|きのう", s):
        return days(1, 1)
    m = re.search(r"\b(\d{1,2}|two|three|four|five|six) days ago\b", s)
    if m:
        n = _NUMBERS.get(m.group(1)) or int(m.group(1))
        return days(n, n)
    if re.search(r"\blast week\b|先週", s):
        return days(10, 2)
    if re.search(r"\blast month\b|先月", s):
        return days(45, 20)
    if re.search(r"\b(?:last time|the other day)\b|この前|このあいだ|この間|前回", s):
        return days(30, 1)
    return None


def until(ts: float, now: float) -> str:
    """これからの日の言い方: 「today」「tomorrow」「in 3 days (Friday)」。"""
    days = (datetime.fromtimestamp(ts).date() - datetime.fromtimestamp(now).date()).days
    if days <= 0:
        return "today"
    if days == 1:
        return "tomorrow"
    return f"in {days} days ({datetime.fromtimestamp(ts).strftime('%A')})"


def parse_month_day(text: str) -> Optional[Tuple[int, int]]:
    """誕生日などの値から月と日を読む(1990-03-03・March 3・3rd of March・3/3・3月3日)。読めなければ None。"""
    s = " ".join(str(text or "").lower().split())

    def md(m: int, d: int) -> Optional[Tuple[int, int]]:
        return (m, d) if _make_date(2000, m, d) else None          # 2000 年はうるう年(2/29 も通す)

    m = re.search(r"\b(?:19|20)\d\d[-/.](\d{1,2})[-/.](\d{1,2})\b", s)
    if m:
        return md(int(m.group(1)), int(m.group(2)))
    m = re.search(r"(\d{1,2})月(\d{1,2})日", s)
    if m:
        return md(int(m.group(1)), int(m.group(2)))
    m = re.search(r"\b" + _MONTH_RX + r" (\d{1,2})(?:st|nd|rd|th)?\b", s)
    if m:
        return md(_MONTHS[m.group(1)[:3]], int(m.group(2)))
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)? (?:of )?" + _MONTH_RX, s)
    if m:
        return md(_MONTHS[m.group(2)[:3]], int(m.group(1)))
    m = re.search(r"(?<![\d/-])(\d{1,2})[/-](\d{1,2})(?![\d/-])", s)
    if m:
        return md(int(m.group(1)), int(m.group(2)))
    return None


def birthday_in(year: int, md: Tuple[int, int]) -> date:
    """その年の誕生日(2/29 は、うるう年でなければ 2/28)。"""
    return _make_date(year, md[0], md[1]) or date(year, md[0], md[1] - 1)


def time_of_day(hour: int) -> str:
    """朝(5〜11 時)・昼(11〜17 時)・夕方(17〜22 時)・夜。"""
    return ("morning" if 5 <= hour < 11 else "afternoon" if 11 <= hour < 17
            else "evening" if 17 <= hour < 22 else "night")


_FAREWELL = re.compile(
    r"\b(good ?night|nighty[- ]night|bye(?:[- ]bye)?|good ?bye|see (?:you|ya)|talk (?:to you )?(?:later|tomorrow|soon)|"
    r"ttyl|gotta go|got to go|have to go|i'?m (?:going|off) to (?:bed|sleep)|going to (?:bed|sleep)|"
    r"catch you later|sleep well|sweet dreams)\b", re.I)
_FAREWELL_JA = ("おやすみ", "またね", "じゃあね", "バイバイ", "ばいばい", "また明日", "またあした", "寝るね", "寝ます",
                "落ちます", "落ちるね", "さようなら")


def is_farewell(text: str) -> bool:
    """別れのあいさつ(おやすみ・またね・bye・good night…)で終わる発言か。発言の終わり(80 文字)だけを見る。"""
    t = " ".join(str(text or "").split())[-80:]
    if not t:
        return False
    return any(w in t for w in _FAREWELL_JA) or bool(_FAREWELL.search(t))


def mentions_name(text: str, name: str) -> bool:
    """文の中で名前を呼んでいるか(語の一部ではなく、大文字小文字は問わない)。"""
    name = str(name or "").strip()
    if not name:
        return False
    return re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", str(text or ""), re.I) is not None


def late_night(hour: int) -> bool:
    """夜遅い時間(23〜4 時)。"""
    return hour >= 23 or hour < 4


def parse_hours(spec: str) -> Optional[Tuple[int, int]]:
    """「23-7」のような時間帯(始まり, 終わり)。読めなければ None。"""
    m = re.fullmatch(r"\s*(\d{1,2})\s*-\s*(\d{1,2})\s*", str(spec or ""))
    if not m:
        return None
    a, b = int(m.group(1)) % 24, int(m.group(2)) % 24
    return (a, b) if a != b else None


def in_hours(hour: int, spec: str) -> bool:
    """その時刻(時)が時間帯に入るか(「23-7」のように日をまたいでもよい)。"""
    r = parse_hours(spec)
    if not r:
        return False
    a, b = r
    return a <= hour < b if a < b else (hour >= a or hour < b)
