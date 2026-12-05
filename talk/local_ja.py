"""ローカル版の翻訳(LLM を使わない)。

英語 → 日本語(会話の「翻訳」ボタン・読み物)
  1. 返事のキャッシュ  ナビ(ローカル版)が返事を作るとき、文ごとの日本語訳を覚えておく(remember)
  2. 決まった文        会話の材料(local_talk)・フレーズ集・ロールプレイの台本・文法レッスンの例文・読み物
  3. 枠つきの文        {x} の入る文("Oh, you like {x}!" → 「へえ、{x} が好きなんだね!」)。{x} は単語なら意味に
  4. 訳せない文        知っている単語の意味だけを並べる(ローカル版では文として訳せないと伝える)
日本語 → 英語(会話で日本語を使ったとき・「〜は英語で何て言うの?」)
  ja_to_en      よく使う言い方(JA_EN)・フレーズ集の日本語・単語
  word_to_en    単語(GLOSSARY を逆に引く。「猫」→ cat)
  romaji_to_en  ローマ字の日本語(arigatou → Thank you!)
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Pattern, Tuple

from . import learn_content as lc
from . import learn_lessons as ll
from . import local_talk as lt

CACHE_MAX = 800                       # 返事のキャッシュに覚えておく文の数
_SLOT = re.compile(r"\{(\w+)\}")
_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(¡¿0-9])")
_JA = re.compile(r"[぀-ヿ一-鿿々ー]")
_STOP = {"a", "an", "the", "i", "you", "he", "she", "it", "we", "they", "me", "him", "her", "us", "them", "my",
         "your", "his", "its", "our", "their", "is", "am", "are", "was", "were", "be", "been", "do", "does", "did",
         "to", "of", "in", "on", "at", "for", "and", "or", "but", "so", "that", "this", "with", "as", "by", "from",
         "not", "no", "yes", "oh", "ah", "um", "what", "how", "why", "when", "where", "who", "which", "s", "t", "ll",
         "re", "ve", "d", "m", "can", "will", "would", "could", "should", "have", "has", "had", "if", "just", "very"}

_TABLE: Optional[Dict[str, str]] = None
_EXTRA: List[Tuple[str, str]] = []                  # ほかのモジュールが足した文(読み物など)
_TPL: Optional[List[Tuple[Pattern[str], str, str]]] = None
_REV: Optional[Dict[str, List[str]]] = None


def _norm(s: str) -> str:
    return " ".join(str(s or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').split())


def _key(s: str) -> str:
    return _norm(s).lower()


def has_japanese(text: str) -> bool:
    return bool(_JA.search(str(text or "")))


# ---------------------------------------------------------------------------
# 決まった文の表
# ---------------------------------------------------------------------------
def _more() -> list:
    """第 2 弾の材料(知っていること・言葉・ゲーム・答えへの反応)。"""
    from . import local_answer, local_games, local_know, local_words
    return [local_know, local_words, local_games, local_answer]


def table() -> Dict[str, str]:
    """英語の決まった文(小文字) → 日本語訳。"""
    global _TABLE
    if _TABLE is None:
        t: Dict[str, str] = {}
        for en, ja in lt.sentences_with_ja().items():
            t.setdefault(_key(en), ja)
        for d in lc.DECKS:
            for en, ja, _ in lc.items(d):
                t.setdefault(_key(en), ja)
        for s in lc.SCENARIOS:
            for st in s["steps"]:
                t.setdefault(_key(st["navi"]), st["ja"])
        for lesson in ll.LESSONS:
            for ex in lesson.get("examples", []):
                t.setdefault(_key(ex[0]), ex[1])
        for mod in _more():
            for en, ja in mod.sentences_with_ja().items():
                t.setdefault(_key(en), ja)
        for en, ja in _EXTRA:
            t.setdefault(_key(en), ja)
        _TABLE = t
    return _TABLE


def register(pairs: Iterable[Tuple[str, str]]) -> None:
    """決まった文を足す(読み物の文など)。"""
    for en, ja in pairs:
        if en and ja:
            _EXTRA.append((en, ja))
            if _TABLE is not None:
                _TABLE.setdefault(_key(en), ja)


def register_templates(pairs: Iterable[Tuple[str, str]]) -> None:
    """{x} の入る文を足す(会話エンジンの言い回し)。"""
    global _TPL
    for en, ja in pairs:
        if en and ja and (en, ja) not in EXTRA_TEMPLATES:
            EXTRA_TEMPLATES.append((en, ja))
    _TPL = None


def _compile(en: str) -> Pattern[str]:
    """枠の文を正規表現に。引用符の中の枠は引用符まで、ほかの枠は文の切れ目をまたがない。"""
    rx, seen = "", set()
    parts = _SLOT.split(_norm(en))
    for i, part in enumerate(parts):
        if i % 2 == 0:
            rx += re.escape(part)
        elif part in seen:
            rx += f"(?P={part})"
        else:
            seen.add(part)
            quoted = parts[i - 1].endswith('"') and parts[i + 1].startswith('"')
            if part == "v":                  # 過去の動詞の枠は、知っている過去形だけ
                rx += f"(?P<v>{lt.PAST_RX})"
            elif quoted:
                rx += f"(?P<{part}>[^\"]+?)"
            else:
                rx += f"(?P<{part}>(?:(?![.!?]\\s).)+?)"
    return re.compile("^" + rx + "$", re.I | re.S)


def templates() -> List[Tuple[Pattern[str], str, str]]:
    """{x} の入る文 (正規表現, 英語, 日本語)。決まった文字の多い枠から試す。"""
    global _TPL
    if _TPL is None:
        pairs = lt.templates_with_ja() + EXTRA_TEMPLATES
        for mod in _more():
            if hasattr(mod, "templates_with_ja"):
                pairs += mod.templates_with_ja()
        out = [(_compile(en), en, ja) for en, ja in pairs]
        out.sort(key=lambda t: -len(_SLOT.sub("", t[1])))
        _TPL = out
    return _TPL


# エンジンの決まった言い回しのうち、名前や数の入るもの(local_llm が使う)
EXTRA_TEMPLATES: List[Tuple[str, str]] = [
    ("Nice to meet you, {n}! I'm {m}.", "はじめまして、{n}! わたしは {m} だよ。"),
    ("Hi, {n}!", "こんにちは、{n}!"), ("Hi, {n}! How are you today?", "こんにちは、{n}! 今日の調子はどう?"),
    ("Good morning, {n}!", "おはよう、{n}!"), ("Good afternoon, {n}!", "こんにちは、{n}!"),
    ("Good evening, {n}!", "こんばんは、{n}!"), ("Hey, {n}!", "やあ、{n}!"),
    ("Bye, {n}! It was fun talking with you. See you next time!", "またね、{n}! 話せて楽しかったよ。また今度!"),
    ("Good night, {n}! Sleep well.", "おやすみ、{n}! ぐっすり眠ってね。"),
    ("Welcome back, {n}!", "おかえり、{n}!"), ("Long time no see, {n}!", "久しぶり、{n}!"),
    ("It's been {n} days! I missed you.", "{n} 日ぶりだね! 会いたかったよ。"),
    ("It's been {n} days. Good to see you!", "{n} 日ぶりだね。会えてうれしい!"),
    ("Happy birthday, {n}!", "お誕生日おめでとう、{n}!"),
    ("Happy belated birthday, {n}!", "遅くなったけど、お誕生日おめでとう、{n}!"),
    ("By the way, here's a useful phrase: \"{x}\"", "ところで、便利なフレーズを 1 つ:「{x}」"),
    ("Here's a useful phrase for you: \"{x}\"", "便利なフレーズを 1 つ:「{x}」"),
    ("Here's a little challenge: try using \"{x}\" in our chat!", "ちょっとした挑戦: 会話で「{x}」を使ってみて!"),
    ("Remember this one? \"{x}\"", "これ、覚えてる?「{x}」"),
    ("Nice! You used \"{x}\"!", "いいね!「{x}」を使えたね!"),
    ("You told me, \"{x}\" How did it go?", "「{x}」って話してくれたよね。どうだった?"),
    ("You told me, \"{x}\" Good luck!", "「{x}」って話してくれたよね。がんばってね!"),
    ("You told me, \"{x}\" How is it going?", "「{x}」って話してくれたよね。その後どう?"),
    ("Last time, we talked about {x}.", "前回は {x} の話をしたね。"),
    ("Do you remember? {x}", "覚えてる? {x}"),
    ("I had a dream while you were away: {x}", "あなたがいない間に夢を見たよ: {x}"),
    ("You can say it like this: \"{x}\"", "こう言えるよ:「{x}」"),
    ("Tip: we say \"{x}\"", "ヒント:「{x}」と言います"),
    ("In English, \"{w}\" is \"{x}\".", "「{w}」は英語で「{x}」だよ。"),
    ("\"{w}\" means \"{x}\" in Japanese.", "「{w}」は日本語で「{x}」という意味だよ。"),
    ("It's spelled {x}.", "つづりは {x} だよ。"),
    ("Your word starts with \"{x}\".", "あなたの番だよ。「{x}」で始まる言葉を言ってね。"),
    ("My word is \"{w}\". Your turn: a word that starts with \"{x}\"!", "わたしの言葉は「{w}」。次は「{x}」で始まる言葉を!"),
    ("Quiz time! What's \"{w}\" in English?", "クイズ!「{w}」は英語で何て言う?"),
    ("Close! The answer is \"{x}\".", "おしい! 答えは「{x}」だよ。"),
    ("Correct! \"{x}\" is right!", "正解!「{x}」で合ってるよ!"),
    ("Let's talk about {x}!", "{x} の話をしよう!"),
    ("I'm {n}!", "わたしは {n}!"),
    ("We've talked about {n} times now. Thank you!", "これでもう {n} 回くらい話したね。ありがとう!"),
    ("We've talked more than {n} times now. Thank you!", "もう {n} 回以上話したね。ありがとう!"),
    ("You've come to talk with me on {n} different days. Thank you!", "{n} 日も話しに来てくれたね。ありがとう!"),
    ("It's been {x} since we first talked. Thank you for all our chats!",
     "初めて話してから {x} になるね。いつも話してくれてありがとう!"),
    ("You've used more than {n} different English words with me!", "これまでに {n} 語以上の英単語を使って話してくれたよ!"),
    ("We've talked {n} days in a row!", "{n} 日続けて話してるね!"),
    ("Your messages are getting longer, about {x} words now!", "あなたの発言が長くなってきたね。いまは {x} 語くらい!"),
    ("You've really got the hang of \"{x}\"!", "「{x}」がすっかり身についたね!"),
    ("I like {x} too!", "わたしも {x} が好き!"),
    ("Do you mean {x}?", "{x} のこと?"),
]


def _first_meaning(g: str) -> str:
    return re.split(r"[・、/,(;]", g)[0].strip()


def word_ja(phrase: str) -> str:
    """{x} に入った言葉の日本語(1 語で意味がわかれば意味、ほかはそのまま)。"""
    p = phrase.strip().strip(".,!?")
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", p)
    core = [w for w in words if w.lower() not in ("a", "an", "the", "some", "my", "your", "to")]
    if len(core) == 1 and len(words) <= 3 and core[0][:1].isupper() and core[0].lower() not in lt.GLOSSARY:
        place = lt.glossary_extra().get(" ".join(w.lower() for w in core))
        if place:                           # 地名・作品名(Kyoto → 京都)
            return place
    if len(core) >= 2 and len(words) <= 4:
        name = lt.glossary_extra().get(" ".join(w.lower() for w in core))
        if name:                            # New York → ニューヨーク
            return name
    if len(core) == 1 and len(words) <= 3 and not core[0][:1].isupper():
        g = lt.gloss(core[0])
        if g:
            mean = _first_meaning(g)
            if core[0].lower().endswith("ing") and core[0].lower() not in lt.GLOSSARY:
                # cooking → 料理(する)、swimming → 泳ぐこと
                mean = mean[:-2] if mean.endswith("する") else mean + "こと" if re.search(r"[うくぐすつぬぶむる]$", mean) else mean
            if words and words[0].lower() == "your":
                return "あなたの" + mean
            return mean
    return p


def _fill(ja: str, slots: Dict[str, str]) -> str:
    v = (slots.get("v") or "").lower()
    kind = lt.PAST_KIND.get(v, ("", ""))[1]
    vals = dict(slots)
    vals["vj"] = lt.VERB_JA.get(v, v)
    vals["p"] = lt.PAST_PARTICLE.get(kind, "を")

    def rep(m: "re.Match[str]") -> str:
        name = m.group(1)
        val = vals.get(name, "")
        if name == "o":                     # 日本語では前置詞はいらない(to Kyoto → Kyoto に)
            val = re.sub(r"^(?:to|at|in|on|into|for|with|from)\s+", "", val, flags=re.I)
        if name in ("x", "o") and "「{" + name + "}」" not in ja:
            return word_ja(val)
        return val
    out = _SLOT.sub(rep, ja)
    out = re.sub(r"(?<=[぀-ヿ一-鿿ー]) (?=[぀-ヿ一-鿿])", "", out)      # 日本語どうしの間の空白
    return out


def sentence_ja(s: str, cache: Optional[Dict[str, str]] = None) -> str:
    """1 文(または返事のひとまとまり)の訳。わからなければ ""。"""
    k = _key(s)
    if not k:
        return ""
    if cache and k in cache:
        return cache[k]
    t = table()
    for cand in (k, k.rstrip(".!") + "!", k.rstrip(".!") + "."):
        if cand in t:
            return t[cand]
    text = _norm(s)
    for rx, _en, ja in templates():
        m = rx.match(text)
        if m:
            return _fill(ja, {a: b for a, b in m.groupdict().items() if b is not None})
    return ""


def _join(parts: List[str]) -> str:
    out = ""
    for p in parts:
        if out and not re.search(r"[。」)]$", out):
            out += " "
        out += p
    return out


def word_notes(text: str, limit: int = 8) -> List[str]:
    """文の中の知っている単語の意味(「cozy = 居心地がいい」)。"""
    out, seen = [], set()
    for w in re.findall(r"[A-Za-z][A-Za-z'-]*", text):
        low = w.lower()
        if low in seen or low in _STOP or len(low) < 3:
            continue
        seen.add(low)
        g = lt.gloss(low)
        if g:
            out.append(f"{w} = {g}")
        if len(out) >= limit:
            break
    return out


def translate(text: str, cache: Optional[Dict[str, str]] = None) -> str:
    """英語の発言の日本語訳。文ごとに訳し、訳せない文があれば単語の意味だけを添える。"""
    whole = sentence_ja(text, cache)
    if whole:
        return whole
    sents = [x for x in _SPLIT.split(_norm(text)) if x]
    out: List[str] = []
    unknown: List[str] = []
    i = 0
    while i < len(sents):
        for j in range(min(len(sents), i + 4), i, -1):
            ja = sentence_ja(" ".join(sents[i:j]), cache)
            if ja:
                out.append(ja)
                i = j
                break
        else:
            unknown.append(sents[i])
            i += 1
    if not unknown:
        return _join(out)
    notes = word_notes(" ".join(unknown))
    note = ("(ローカル版では、決まった文のほかは文として訳せません。"
            + ("わかる単語: " + "、".join(notes) + ")" if notes else "学習画面のフレーズには日本語訳があります)"))
    return (_join(out) + "\n" + note) if out else note


def remember(cache: Dict[str, str], en: str, ja: str) -> None:
    """返事の訳を覚える(古いものから忘れる)。"""
    k = _key(en)
    if not k or not ja or table().get(k) == ja:
        return
    cache.pop(k, None)
    cache[k] = ja
    while len(cache) > CACHE_MAX:
        cache.pop(next(iter(cache)))


# ---------------------------------------------------------------------------
# 日本語 → 英語
# ---------------------------------------------------------------------------
def _reverse() -> Dict[str, List[str]]:
    global _REV
    if _REV is None:
        rev: Dict[str, List[str]] = {}
        for en, ja in lt.GLOSSARY.items():
            for seg in re.split(r"[・、/,;]", ja):
                seg = re.sub(r"[((].*?[))]", "", seg).strip()
                if seg:
                    rev.setdefault(seg, []).append(en)
        _REV = rev
    return _REV


def word_to_en(word: str) -> str:
    """日本語の単語の英語(わからなければ "")。"""
    w = str(word or "").strip().strip("「」『』\"'。、!?!? ")
    if not w:
        return ""
    rev = _reverse()
    for cand in (w, re.sub(r"(する|した|です|だ|って|は|が|を|に)$", "", w)):
        if cand in rev:
            return sorted(rev[cand], key=len)[0]
    return ""


def ja_to_en(text: str) -> str:
    """日本語の文の英語の言い方(わからなければ "")。"""
    t = str(text or "").strip()
    bare = t.strip("。!?!? 「」")
    if not bare:
        return ""
    for d in lc.DECKS:
        for en, ja, _ in lc.items(d):
            if ja.strip("。!?!? ") == bare:
                return en
    for rx, en in lt.JA_EN:
        if re.search(rx, t):
            return en
    return word_to_en(bare)


def romaji_to_en(text: str) -> Optional[Tuple[str, str]]:
    """ローマ字の日本語 (その語, 英語の言い方)。なければ None。"""
    for tok in re.findall(r"[a-z]+", str(text or "").lower()):
        if tok in lt.ROMAJI:
            return tok, lt.ROMAJI[tok]
    return None
