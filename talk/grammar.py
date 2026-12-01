"""日本語を話す人がよくする英語の間違いを、決まりで見つける(LLM を使わない添削)。

ローカル版の振り返り(local_llm.py)と、ロールプレイの答え(learn.py)で使う。
正しい英語を間違いと言わないよう、はっきり間違いと言える形だけを見る(迷う形は見逃す)。

  check("I am agree with you.")
  → [{"original": "I am agree", "corrected": "I agree", "pattern": "be + agree", "explanation": "..."}]
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Tuple, Union

_BASE = {"went": "go", "ate": "eat", "saw": "see", "came": "come", "bought": "buy", "had": "have", "made": "make",
         "took": "take", "got": "get", "was": "be", "were": "be", "gave": "give", "wrote": "write", "drank": "drink",
         "met": "meet", "ran": "run", "said": "say", "told": "tell", "thought": "think", "felt": "feel", "left": "leave",
         "found": "find", "knew": "know", "slept": "sleep", "goes": "go", "going": "go", "playing": "play",
         "eating": "eat", "watching": "watch", "doing": "do", "talking": "talk", "having": "have", "making": "make",
         "taking": "take", "meeting": "meet", "studying": "study", "singing": "sing", "dancing": "dance",
         "swimming": "swim", "running": "run", "shopping": "shop"}
_ING = {"see": "seeing", "meet": "meeting", "hear": "hearing", "talk": "talking", "go": "going", "work": "working",
        "cook": "cooking", "play": "playing", "watch": "watching", "read": "reading", "travel": "traveling",
        "swim": "swimming", "run": "running", "eat": "eating", "study": "studying", "sing": "singing",
        "dance": "dancing", "walk": "walking", "listen": "listening", "learn": "learning", "visit": "visiting",
        "get": "getting", "do": "doing", "have": "having", "make": "making", "take": "taking", "write": "writing"}
_THIRD = {"go": "goes", "have": "has", "do": "does", "watch": "watches", "study": "studies", "like": "likes",
          "want": "wants", "live": "lives", "work": "works", "play": "plays", "eat": "eats", "come": "comes",
          "know": "knows", "need": "needs", "think": "thinks", "love": "loves", "say": "says", "get": "gets",
          "make": "makes", "take": "takes", "teach": "teaches", "read": "reads", "speak": "speaks"}
_FEEL = {"boring": "bored", "exciting": "excited", "tiring": "tired", "surprising": "surprised",
         "confusing": "confused", "interesting": "interested", "disappointing": "disappointed"}
_SUBJ_BASE = {"i'm": "I", "i am": "I", "we're": "we", "we are": "we", "they're": "they", "they are": "they",
              "you're": "you", "you are": "you"}
_NO_S_BEFORE = {"does", "did", "doesn't", "didn't", "will", "won't", "can", "can't", "cannot", "could", "couldn't",
                "should", "shouldn't", "would", "wouldn't", "may", "might", "must", "to", "let", "make", "made",
                "help", "helped", "saw", "see", "watch", "heard", "hear", "have", "had", "let's", "do", "don't"}

Replace = Union[str, Callable[["re.Match[str]"], str]]


def _keep_case(src: str, out: str) -> str:
    return out[:1].upper() + out[1:] if src[:1].isupper() and out[:1].islower() else out


def _third(m: "re.Match[str]") -> str:
    return f"{m.group(1)} {_THIRD[m.group(2).lower()]}"


def _before_ok(text: str, m: "re.Match[str]") -> bool:
    """三人称の -s: 直前が does / can / to などなら、元の形で正しい(Does he like it?)。"""
    prev = text[:m.start()].split()
    return not prev or prev[-1].lower().strip(",") not in _NO_S_BEFORE


def _base_ok(text: str, m: "re.Match[str]") -> bool:
    """to のあとの left / found は、元の形のこともある(from right to left / to found a company)。"""
    return not (m.group(1).lower() == "to" and m.group(2).lower() in ("left", "found", "felt"))


def _count_ok(text: str, m: "re.Match[str]") -> bool:
    """The number of people is ... は正しい(主語は number)。"""
    return not re.search(r"\bnumber of\s+(?:the\s+)?$", text[:m.start()], re.I)


# (ラベル, 正規表現, 直し方, 説明, 使ってよいか)
RULES: List[Tuple[str, str, Replace, str, Optional[Callable[[str, "re.Match[str]"], bool]]]] = [
    ("be + agree", r"\b(I'm|I am|we're|we are|they're|they are|you're|you are)\s+agree\b",
     lambda m: f"{_SUBJ_BASE[m.group(1).lower()]} agree",
     "agree は「賛成する」という動詞なので、am / are はいりません(I agree)。", None),
    ("third-person -s", r"\b(he|she)\s+(don't)\b", lambda m: f"{m.group(1)} doesn't",
     "主語が he / she のときは don't ではなく doesn't を使います。", None),
    ("third-person -s", r"\b(he|she|my (?:mother|father|mom|dad|brother|sister|wife|husband|son|daughter|friend|boss))\s+"
                        r"(go|have|do|watch|study|like|want|live|work|play|eat|come|know|need|love|teach|speak)\b",
     _third, "主語が he / she や「私の母」などのときは、いまのことを言う動詞に -s を付けます(go → goes)。",
     _before_ok),
    ("double comparative", r"\bmore\s+(taller|bigger|smaller|older|younger|faster|slower|easier|harder|happier|better|"
                           r"worse|cheaper|longer|shorter|higher|lower|larger|stronger|warmer|colder|hotter|busier|"
                           r"nicer|closer|earlier|later)\b",
     lambda m: m.group(1), "taller のように -er が付いた形に more は重ねません。", None),
    # 主語が I / we / you のときだけ(This book is interesting in many ways は正しい)
    ("interested in", r"\b(I'm|I am|I was|we're|we are|we were|you're|you are|you were)\s+interesting\s+in\b",
     lambda m: f"{m.group(1)} interested in", "「〜に興味がある」は interested in です(interesting は「おもしろい」)。", None),
    ("feeling -ed", r"\b(I'm|I am|I was|I feel|I felt|I got)\s+(boring|exciting|tiring|surprising|confusing|disappointing)\b",
     lambda m: f"{m.group(1)} {_FEEL[m.group(2).lower()]}",
     "自分の気持ちは -ed の形で言います(I'm bored = 退屈している。I'm boring だと「私は退屈な人」)。", None),
    ("discuss", r"\b(discuss(?:ed|es|ing)?)\s+about\b", lambda m: m.group(1),
     "discuss は「〜について話し合う」という意味なので about はいりません。", None),
    ("explain to", r"\b(explain(?:ed|s|ing)?)\s+(me|us)\b", lambda m: f"{m.group(1)} to {m.group(2)}",
     "「人に説明する」は explain to me のように to が要ります。", None),
    ("go there", r"\b(go|goes|went|going|come|comes|came|coming|get|got)\s+to\s+(there|here|home|abroad|overseas)\b",
     lambda m: f"{m.group(1)} {m.group(2)}", "there / here / home / abroad の前に to は付けません(go there)。", None),
    ("go shopping", r"\b(go|goes|went|going)\s+to\s+(shopping|swimming|skiing|camping|fishing|hiking|jogging|"
                    r"snowboarding|surfing|sightseeing)\b",
     lambda m: f"{m.group(1)} {m.group(2)}", "「〜しに行く」は go shopping のように to を付けません。", None),
    ("base form", r"\b(didn't|did not|doesn't|does not|don't|do not|can't|cannot|can|will|won't|to|did)\s+"
                  r"(went|ate|saw|came|bought|had|made|took|got|was|were|gave|wrote|drank|met|ran|said|told|thought|"
                  r"felt|left|found|knew|slept|goes)\b",
     lambda m: f"{m.group(1)} {_BASE[m.group(2).lower()]}",
     "did / didn't / can / will / to のあとは動詞の元の形です(didn't went → didn't go)。", _base_ok),
    ("be + verb", r"\b(I'm|I am|we're|we are|they're|they are|you're|you are)\s+(live|work|want|know|study|need|think)\b",
     lambda m: f"{_SUBJ_BASE[m.group(1).lower()]} {m.group(2)}",
     "live や want は動詞なので、am / are はいりません(I live in ...)。", None),
    ("for + period", r"\bsince\s+((?:\d+|a|one|two|three|four|five|six|seven|eight|nine|ten|a few|several)\s+"
                     r"(?:years?|months?|weeks?|days?|hours?))\b(?!\s+ago\b)",
     lambda m: f"for {m.group(1)}", "「〜の間」は for です(since は「〜から」: since 2020)。", None),
    ("born in", r"\bborn\s+on\s+(\d{4})\b", lambda m: f"born in {m.group(1)}", "年には in を使います(born in 1990)。", None),
    ("on + day", r"\b(in|at)\s+((?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?)\b(?!')",
     lambda m: f"on {m.group(2)}", "曜日の前は on です(on Monday)。", None),
    ("listen to", r"\b(listen(?:s|ed|ing)?)\s+(music|the radio|songs?|podcasts?|jazz|k-pop)\b",
     lambda m: f"{m.group(1)} to {m.group(2)}", "聞くものを続けるときは listen to です(listen to music)。", None),
    ("wait for", r"\b(wait(?:s|ed|ing)?)\s+(you|him|me|us|them)\b(?!\s+out\b)", lambda m: f"{m.group(1)} for {m.group(2)}",
     "「〜を待つ」は wait for 〜 です。", None),
    ("many", r"\bmuch\s+(people|friends|students|books|cars|things|countries|times|places|questions|children)\b",
     lambda m: f"many {m.group(1)}", "数えられるもの(people, friends など)には many を使います。", None),
    ("uncountable", r"\b(homeworks|informations|advices|furnitures|luggages|baggages|equipments|knowledges)\b",
     lambda m: m.group(1)[:-1], "homework や information は数えられない名詞なので -s を付けません。", None),
    ("people are", r"\b(people|children)\s+(is|was)\b",
     lambda m: f"{m.group(1)} {'are' if m.group(2).lower() == 'is' else 'were'}", "people / children は複数なので are / were です。",
     _count_ok),
    ("everyone is", r"\b(everyone|everybody|someone|somebody|anyone|nobody)\s+(are|were)\b",
     lambda m: f"{m.group(1)} {'is' if m.group(2).lower() == 'are' else 'was'}", "everyone は 1 人として扱うので is です。", None),
    ("it depends", r"\bit\s+(?:is|'s)\s+depends?\b", lambda m: "it depends", "「場合による」は It depends. です。", None),
    ("let's + verb", r"\b(let's)\s+(going|went|goes|playing|eating|watching|doing|talking|having|making|taking|meeting|"
                     r"studying|singing|dancing|swimming|running|shopping)\b",
     lambda m: f"{m.group(1)} {_BASE[m.group(2).lower()]}", "let's のあとは動詞の元の形です(let's go)。", None),
    ("really like", r"\bI\s+very\s+(like|love|enjoy|want)\b", lambda m: f"I really {m.group(1)}",
     "「とても好き」は I really like 〜 か I like 〜 very much です(very は動詞の前に置けません)。", None),
    ("in my opinion", r"\baccording to me\b", lambda m: "in my opinion",
     "自分の意見は in my opinion か I think を使います(according to は人や資料の話)。", None),
    # married with two kids(子どもが 2 人いる既婚者)は正しい
    ("married to", r"\b(married)\s+with\b(?!\s+(?:two|three|four|five|\d+|kids|children|a (?:son|daughter|child|kid|baby))\b)",
     lambda m: "married to", "「〜と結婚している」は married to 〜 です。", None),
    ("look forward to -ing", r"\b(look(?:ing)? forward to)\s+(see|meet|hear|talk|go|work|visit)\b",
     lambda m: f"{m.group(1)} {_ING[m.group(2).lower()]}", "look forward to のあとは -ing です(look forward to seeing you)。", None),
    ("enjoy -ing", r"\b(enjoy(?:ed|s)?)\s+to\s+(cook|play|watch|read|go|talk|travel|swim|run|eat|study|sing|dance|walk|"
                   r"listen|learn|visit|write)\b",
     lambda m: f"{m.group(1)} {_ING[m.group(2).lower()]}", "enjoy のあとは -ing です(enjoy cooking)。", None),
    ("an", r"\ba\s+(apple|orange|egg|hour|idea|umbrella|old|English|engineer|elephant|easy|important|honest|island|"
           r"answer|example|interesting|email|office|actor|artist|uncle|aunt)\b",
     lambda m: f"an {m.group(1)}", "母音の音で始まる語の前は an です(an apple, an hour)。", None),
    ("question for", r"\ba question to (you|him|her|them)\b", lambda m: f"a question for {m.group(1)}",
     "「あなたに質問がある」は a question for you です。", None),
]
_COMPILED = [(lab, re.compile(rx, re.I), rep, why, guard) for lab, rx, rep, why, guard in RULES]


def check(text: str, limit: int = 3) -> List[Dict[str, str]]:
    """見つけた間違い(多くて limit 個)。重なる場所は最初の決まりだけ使う。"""
    text = " ".join(str(text or "").replace("’", "'").split())
    out: List[Dict[str, str]] = []
    used: List[Tuple[int, int]] = []
    for lab, rx, rep, why, guard in _COMPILED:
        for m in rx.finditer(text):
            if guard is not None and not guard(text, m):
                continue
            if any(m.start() < b and a < m.end() for a, b in used):
                continue
            fixed = rep(m) if callable(rep) else m.expand(rep)
            fixed = _keep_case(m.group(0), fixed)
            if fixed.lower() == m.group(0).lower():
                continue
            out.append({"original": m.group(0), "corrected": fixed, "pattern": lab, "explanation": why})
            used.append((m.start(), m.end()))
            if len(out) >= limit:
                return out
    return out


def fix(text: str) -> str:
    """見つけた間違いを直した文(ローカル版の言い直しに使う)。"""
    for c in check(text, limit=10):
        text = text.replace(c["original"], c["corrected"], 1)
    return text
