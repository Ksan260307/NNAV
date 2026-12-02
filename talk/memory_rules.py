"""ナビの記憶の決まり: 項目名の言い換え・値の整え方・似た値の見分け方・ミスの種類のまとめ方。

memory.py(覚える・忘れる)と navi.py(振り返り)から使う。決まりは小さな表で持ち、
振り返り(Claude)の言い方がぶれても、同じことを同じ項目に覚えられるようにする。
"""

from __future__ import annotations

import re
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
    "birth_date": "birthday", "date_of_birth": "birthday", "bday": "birthday", "years_old": "age",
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
