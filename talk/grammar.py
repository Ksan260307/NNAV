"""日本語を話す人がよくする英語の間違いを、決まりで見つける(LLM を使わない添削)。

ローカル版の振り返り(local_llm.py)と、ロールプレイの答え(learn.py)で使う。
正しい英語を間違いと言わないよう、はっきり間違いと言える形だけを見る(迷う形は見逃す)。

  check("I am agree with you.")
  → [{"original": "I am agree", "corrected": "I agree", "pattern": "be + agree", "explanation": "..."}]
"""

from __future__ import annotations

import re
from typing import Callable, Dict, Iterable, List, Optional, Tuple, Union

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
                    r"snowboarding|surfing|sightseeing)\b(?!\s+(?:lessons?|class(?:es)?|school|practice|pool|club|"
                    r"team|trips?|tours?|events?|areas?|spots?|competitions?|meets?|centers?|malls?)\b)",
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
# ---------------------------------------------------------------------------
# 追加の決まり(ローカル版の充実)。迷う形は、前後の言葉を確かめてから直す
# ---------------------------------------------------------------------------
def _alt(words: Iterable[str]) -> str:
    return "|".join(sorted({re.escape(w) for w in words}, key=len, reverse=True))


def _prev(text: str, m: "re.Match[str]", n: int = 1) -> List[str]:
    """直前の n 語(小文字)。"""
    return [w.lower().strip(",;:\"") for w in text[:m.start()].split()[-n:]]


def _prev_not(*words: str) -> Callable[[str, "re.Match[str]"], bool]:
    bad = set(words)
    return lambda text, m: not (set(_prev(text, m)) & bad)


def _prev_in(*words: str) -> Callable[[str, "re.Match[str]"], bool]:
    ok = set(words)
    return lambda text, m: bool(set(_prev(text, m)) & ok)


def _sentence_start(text: str, m: "re.Match[str]") -> bool:
    before = text[:m.start()].rstrip()
    return not before or before[-1] in ".!?"


_DET = {"a", "an", "the", "my", "your", "his", "her", "our", "their", "this", "that", "these", "those", "bus", "first",
        "last", "next", "one", "no", "every", "each"}


def _like_ing(text: str, m: "re.Match[str]") -> bool:
    """would like 〜 / I'd like 〜 は to のほう(like going にしない)。冠詞のあとは名詞(a stop watch)。"""
    prev = _prev(text, m, 3)
    if any(w == "would" or w.endswith("'d") for w in prev):
        return False
    return not prev or prev[-1] not in _DET


def _no_future(text: str, m: "re.Match[str]") -> bool:
    """before two days は、未来の話なら ago にしない(I'll finish it before two days)。"""
    sent = re.split(r"[.!?]", text[:m.start()])[-1].lower()
    return not re.search(r"\b(will|won't|going to|have to|need to|must|should)\b|'ll\b", sent)


_DOUBLE = {"run", "swim", "get", "stop", "sit", "put", "shop", "plan", "begin", "jog", "chat", "win", "hit", "cut", "let",
           "set", "skip"}


def _ing(v: str) -> str:
    v = v.lower()
    if v in _ING:
        return _ING[v]
    if v in _DOUBLE:
        return v + v[-1] + "ing"
    if v.endswith("ie"):
        return v[:-2] + "ying"
    if v.endswith("e") and v not in ("be", "see") and not v.endswith(("ee", "ye", "oe")):
        return v[:-1] + "ing"
    return v + "ing"


_PAST_REG = {"wanted": "want", "liked": "like", "played": "play", "watched": "watch", "studied": "study",
             "worked": "work", "lived": "live", "talked": "talk", "walked": "walk", "visited": "visit", "cooked": "cook",
             "cleaned": "clean", "finished": "finish", "started": "start", "stayed": "stay", "enjoyed": "enjoy",
             "tried": "try", "called": "call", "helped": "help", "needed": "need", "asked": "ask", "loved": "love",
             "looked": "look", "listened": "listen", "waited": "wait", "traveled": "travel", "travelled": "travel",
             "danced": "dance", "stopped": "stop", "planned": "plan", "decided": "decide", "arrived": "arrive",
             "invited": "invite", "joined": "join", "washed": "wash", "learned": "learn", "showed": "show",
             "changed": "change", "moved": "move", "missed": "miss", "opened": "open", "used": "use"}
_PAST_IRR = {k: v for k, v in _BASE.items() if not k.endswith("ing") and k not in ("goes", "was", "were")}
_PAST_IRR.update({"began": "begin", "swam": "swim", "sang": "sing", "spoke": "speak", "drove": "drive", "rode": "ride",
                  "sat": "sit", "stood": "stand", "understood": "understand", "forgot": "forget", "taught": "teach",
                  "brought": "bring", "caught": "catch", "sent": "send", "spent": "spend", "lost": "lose",
                  "paid": "pay", "heard": "hear", "chose": "choose", "wore": "wear", "became": "become", "flew": "fly",
                  "threw": "throw", "woke": "wake"})
_PAST_ALL = dict(_PAST_IRR, **_PAST_REG)
# saw(のこぎりで切る)・found(創立する)・fell(切り倒す)は元の形でもある。had は「had I known」の倒置がある
_MODAL_PAST = {k: v for k, v in _PAST_ALL.items() if k not in ("saw", "found", "fell", "had")}
_Q_PAST = {k: v for k, v in _PAST_ALL.items() if k not in ("saw", "found", "fell")}
_THIRD_BASE = {v: k for k, v in _THIRD.items()}
_ING_BASE = {v: k for k, v in _ING.items()}
_ING_BASE.update({"coming": "come", "driving": "drive", "buying": "buy", "sleeping": "sleep", "helping": "help",
                  "speaking": "speak", "living": "live", "shopping": "shop", "trying": "try", "waiting": "wait",
                  "staying": "stay", "cleaning": "clean", "drinking": "drink", "saying": "say", "telling": "tell",
                  "using": "use", "leaving": "leave", "drawing": "draw", "riding": "ride", "skiing": "ski"})
_ED = {"worry": "worried", "surprise": "surprised", "excite": "excited", "bore": "bored", "tire": "tired",
       "interest": "interested", "disappoint": "disappointed", "confuse": "confused", "satisfy": "satisfied",
       "embarrass": "embarrassed", "relax": "relaxed", "scare": "scared", "shock": "shocked", "exhaust": "exhausted"}
_COMP = {"easy": ("easier", "easiest"), "happy": ("happier", "happiest"), "busy": ("busier", "busiest"),
         "big": ("bigger", "biggest"), "small": ("smaller", "smallest"), "cheap": ("cheaper", "cheapest"),
         "tall": ("taller", "tallest"), "old": ("older", "oldest"), "young": ("younger", "youngest"),
         "fast": ("faster", "fastest"), "slow": ("slower", "slowest"), "hot": ("hotter", "hottest"),
         "cold": ("colder", "coldest"), "warm": ("warmer", "warmest"), "nice": ("nicer", "nicest"),
         "long": ("longer", "longest"), "short": ("shorter", "shortest"), "high": ("higher", "highest"),
         "low": ("lower", "lowest"), "large": ("larger", "largest"), "strong": ("stronger", "strongest"),
         "hard": ("harder", "hardest"), "early": ("earlier", "earliest"), "heavy": ("heavier", "heaviest"),
         "funny": ("funnier", "funniest"), "lucky": ("luckier", "luckiest"), "safe": ("safer", "safest"),
         "new": ("newer", "newest"), "clean": ("cleaner", "cleanest"), "late": ("later", "latest"),
         "near": ("nearer", "nearest"), "cool": ("cooler", "coolest"), "dark": ("darker", "darkest"),
         "close": ("closer", "closest")}
_IRR_PLURAL = {"childrens": "children", "childs": "children", "foots": "feet", "feets": "feet", "tooths": "teeth",
               "teeths": "teeth", "sheeps": "sheep", "deers": "deer", "gooses": "geese", "fishs": "fish",
               "lifes": "lives", "knifes": "knives", "wifes": "wives", "tomatos": "tomatoes", "potatos": "potatoes",
               "datas": "data"}
_OVER_PAST = {"teached": "taught", "buyed": "bought", "eated": "ate", "goed": "went", "runned": "ran",
              "swimmed": "swam", "speaked": "spoke", "writed": "wrote", "drinked": "drank", "maked": "made",
              "taked": "took", "sleeped": "slept", "thinked": "thought", "catched": "caught", "bringed": "brought",
              "feeled": "felt", "meeted": "met", "comed": "came", "knowed": "knew",
              "telled": "told", "sayed": "said", "losed": "lost", "sended": "sent", "spended": "spent",
              "builded": "built", "choosed": "chose", "weared": "wore", "becomed": "became", "falled": "fell",
              "throwed": "threw", "growed": "grew", "breaked": "broke", "drived": "drove",
              "gived": "gave", "getted": "got", "finded": "found", "standed": "stood", "understanded": "understood",
              "forgetted": "forgot", "hurted": "hurt", "cutted": "cut"}
_SPELL = {"beautifull": "beautiful", "untill": "until", "tommorow": "tomorrow", "tomorow": "tomorrow",
          "tommorrow": "tomorrow", "becuase": "because", "beacuse": "because", "becase": "because", "freind": "friend",
          "freinds": "friends", "recieve": "receive", "recieved": "received", "wich": "which", "thier": "their",
          "begining": "beginning", "definately": "definitely", "seperate": "separate", "goverment": "government",
          "wierd": "weird", "beleive": "believe", "excercise": "exercise", "restaurent": "restaurant",
          "resturant": "restaurant", "intresting": "interesting", "diffrent": "different", "realy": "really",
          "finaly": "finally", "usualy": "usually", "alot": "a lot", "febuary": "February", "wensday": "Wednesday",
          "wendesday": "Wednesday", "studing": "studying", "comming": "coming", "writting": "writing",
          "happyness": "happiness", "familly": "family", "accomodation": "accommodation", "occured": "occurred",
          "truely": "truly", "grammer": "grammar", "neccessary": "necessary", "necesary": "necessary",
          "sucess": "success", "succesful": "successful", "enviroment": "environment", "temperture": "temperature",
          "favorit": "favorite", "hobbys": "hobbies", "countrys": "countries", "citys": "cities",
          "familys": "families", "studys": "studies", "babys": "babies", "partys": "parties", "storys": "stories",
          "dictionnary": "dictionary", "adress": "address", "apartement": "apartment", "bycycle": "bicycle",
          "sience": "science", "shcool": "school", "scool": "school", "vacuation": "vacation",
          "breakfirst": "breakfast", "chocolete": "chocolate", "delicous": "delicious", "delicius": "delicious",
          "sandwitch": "sandwich"}
_PLURAL = {"child": "children", "country": "countries", "city": "cities", "class": "classes", "hobby": "hobbies",
           "memory": "memories", "person": "people", "family": "families", "party": "parties", "story": "stories"}
_PP = {"know": "known", "live": "lived", "work": "worked", "study": "studied", "teach": "taught", "learn": "learned"}
_PERFECT_PAST = {"gone": "went", "visited": "visited", "seen": "saw", "eaten": "ate", "met": "met", "done": "did",
                 "had": "had", "bought": "bought", "lost": "lost"}
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_AFTER_VERB = (r"(?=\s*[.,!?]|\s*$|\s+(?:the|a|an|my|your|his|her|our|their|this|that|these|those|it|them|him|me|us|"
               r"with|to|in|at|on|outside|alone|together|every|very|English|Japanese|music|books?|tennis|soccer|"
               r"baseball|basketball|games?|movies?|TV|songs?|anime|manga|and|but|so|because|when|for|around|by|"
               r"there|here|home|shopping|fishing|swimming|camping|hiking|skiing)\b)")
_END_OR_FUNC = (r"(?=\s*[.,!?]|\s*$|\s+(?:I|we|he|she|they|you|my|and|but|so|because|every|too|on|in|at|for|to|"
                r"with|from|is|was|this|today|yesterday|tomorrow|last|next)\b)")


def _plural(w: str) -> str:
    low = w.lower()
    return _keep_case(w, _PLURAL.get(low) or (low + "s"))


def _a_an(w: str) -> str:
    return "an" if w[:1].lower() in "aeio" or w.lower().startswith(("hour", "honest")) else "a"


def _arrive(m: "re.Match[str]") -> str:
    nxt = m.group(2)
    low = nxt.lower()
    if low in ("home", "here", "there"):
        return f"{m.group(1)} {nxt}"
    if nxt[:1].isupper() and low not in ("the", "my", "our", "his", "her", "their", "your", "a", "an"):
        return f"{m.group(1)} in {nxt}"
    return f"{m.group(1)} at {nxt}"


def _perfect_past(m: "re.Match[str]") -> str:
    subj = m.group(1) or m.group(2)
    verb = m.group(3).lower()
    middle = m.group(4) or ""
    if verb == "been":
        past = "went" if middle.lower().lstrip().startswith(("to ", "there", "here", "abroad")) else (
            "was" if subj.lower() in ("i", "he", "she") else "were")
    else:
        past = _PERFECT_PAST[verb]
    return f"{subj} {past}{middle} {m.group(5)}"


def _since(m: "re.Match[str]") -> str:
    subj = m.group(1).lower()
    have = {"i": "I've", "we": "we've", "i'm": "I've", "i am": "I have", "we're": "we've", "we are": "we have"}[subj]
    middle = m.group(3) or ""
    verb = m.group(2).lower()
    if verb.endswith("ing"):
        return f"{have} been {verb} {middle}since"
    return f"{have} {_PP[verb]} {middle}since"


def _many(m: "re.Match[str]") -> str:
    head = m.group(1) or ""
    return f"{head}much {m.group(2)}" if head else f"a lot of {m.group(2)}"


_BE_ED = (r"I'm|I am|I was|we're|we are|we were|they're|they are|they were|you're|you are|you were|he's|she's|he is|"
          r"she is|he was|she was")
_VERB_AFTER_CAN = (r"(?=\s+(?:go|come|swim|speak|sleep|eat|do|see|find|understand|hear|say|get|make|play|use|read|write|"
                   r"answer|stop|help|believe|wait|attend|join|meet|buy|finish|remember|move|catch|take|drive|run|"
                   r"cook|sing|dance|call|visit)\b)")
# want / need のあとに to なしで続くと間違いの動詞(名詞・形容詞にもなる live・close・open・study・sleep・rest・work・
# help・change などは入れない)。pay は名詞(pay raise・equal pay)にもなるので、払い方・払う物が続くときだけ
_TO_MORE = ("stay", "start", "relax", "sing", "listen", "send", "bring", "sell", "improve", "explain", "understand",
            "remember", "forget", "give", "join", "hear", "sit", "spend", "save", "climb", "finish", "lose", "win",
            "cook", "move", "walk", "fix", "pick")
_PAY_VERB = r"|pay(?=\s+(?:by|with|in cash|now|later|cash|the bill|it|this|that|you|him|her|them|me|us|online|back)\b)"

RULES += [
    # --- to + 動詞 / 元の形 ---
    ("to + verb", r"\b(want|wants|wanted|hope|hopes|hoped|decide|decides|decided|would like|'d like|"
                  r"would (?:you|they|he|she|we) like)\s+(" + _alt(("go", "eat", "see", "buy", "watch", "visit", "meet",
                  "make", "learn", "be", "have", "do", "try", "get", "take", "come", "ask", "say", "tell", "know", "find",
                  "become", "keep", "use", "speak", "talk", "read", "write", "play") + _TO_MORE) + _PAY_VERB
                  + r")\b(?!-)",
     lambda m: f"{m.group(1)} to {m.group(2)}",
     "want / hope / would like のあとに動詞を続けるときは to を付けます(want to go)。", None),
    ("to + verb", r"\b(need|needs|needed)\s+(" + _alt(("go", "buy", "eat", "see", "do", "make", "get", "take", "come",
                  "ask", "say", "tell", "know", "find", "become", "speak", "try", "learn", "meet", "visit") + _TO_MORE)
                  + _PAY_VERB + r")\b(?!-)",
     lambda m: f"{m.group(1)} to {m.group(2)}", "need のあとに動詞を続けるときは to を付けます(need to go)。",
     _prev_not("nobody", "one", "none", "never", "hardly")),
    ("to + verb", r"\b(want|wants|wanted|would like|'d like)\s+(you|him|her|them|us|me)\s+(" + _alt(("go", "come", "eat",
                  "see", "try", "stay", "meet", "know", "listen", "read", "call", "wait", "tell", "teach", "study", "play",
                  "join", "be", "do", "make", "help", "speak", "think", "understand", "remember")) + r")\b(?!-)",
     lambda m: f"{m.group(1)} {m.group(2)} to {m.group(3)}",
     "「人に〜してほしい」は want you to go のように to が要ります。", None),
    ("modal + base", r"\b(I|you|he|she|it|we|they)\s+(must|should|can|could|will|would|may|might|can't|cannot|"
                     r"couldn't|shouldn't|won't|wouldn't)\s+to\s+([a-z]+)\b",
     lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)}",
     "can / must / should などのあとは、to を付けずに動詞の元の形です(I must go)。",
     lambda text, m: m.group(3).lower() not in _DET | {"some", "me", "him", "us", "them", "you", "it", "what", "which",
                                                       "where", "there", "here", "and", "or", "certain"}),
    ("modal + base", r"\b(I|you|he|she|we|they)\s+(can|can't|cannot|will|won't|should|must|could|couldn't|would|might|"
                     r"may)\s+(" + _alt(_ING_BASE) + r")\b",
     lambda m: f"{m.group(1)} {m.group(2)} {_ING_BASE[m.group(3).lower()]}",
     "can / will / must などのあとは -ing ではなく動詞の元の形です(I can swim)。", None),
    ("modal + base", r"\b(I'll|you'll|he'll|she'll|we'll|they'll|I'd|you'd|we'd|they'd)\s+(" + _alt(_ING_BASE) + r")\b",
     lambda m: f"{m.group(1)} {_ING_BASE[m.group(2).lower()]}",
     "'ll(will)/ 'd(would)のあとは -ing ではなく動詞の元の形です(I'll go)。", None),
    ("modal + base", r"\b(didn't|did not|don't|do not|doesn't|does not)\s+can\b" + _VERB_AFTER_CAN,
     lambda m: {"didn't": "couldn't", "did not": "could not"}.get(m.group(1).lower(), "can't"),
     "「〜できなかった」は couldn't、「〜できない」は can't です(didn't can とは言いません)。", None),
    ("modal + base", r"\b(will|won't|'ll)\s+can\b" + _VERB_AFTER_CAN,
     lambda m: f"{m.group(1)} be able to",
     "will と can は並べられません。「〜できるだろう」は will be able to です。", None),
    ("modal + base", r"\b(can't|cannot|can)\s+be able to\b", lambda m: m.group(1),
     "can と be able to は同じ意味なので、どちらか 1 つにします(I can't go)。", None),
    ("base form", r"\b(didn't|did not|doesn't|does not|don't|do not|can't|cannot|won't|will not|couldn't|shouldn't|"
                  r"wouldn't)\s+(" + _alt(_PAST_REG) + r")\b(?!-)",
     lambda m: f"{m.group(1)} {_PAST_REG[m.group(2).lower()]}",
     "didn't / can't / won't のあとは動詞の元の形です(didn't want)。", None),
    ("base form", r"\b(I|you|he|she|it|we|they)\s+(can|could|will|would|should|must|may|might)\s+(" + _alt(_MODAL_PAST)
                  + r")\b(?!-)",
     lambda m: f"{m.group(1)} {m.group(2)} {_MODAL_PAST[m.group(3).lower()]}",
     "can / will / should などのあとは動詞の元の形です(I can go)。", None),
    ("base form", r"\b(want|wants|wanted|need|needs|needed|have|has|had|would like|'d like|try|tries|tried|decided|"
                  r"hope|hoped)\s+to\s+(" + _alt(_PAST_REG) + r")\b(?!-)",
     lambda m: f"{m.group(1)} to {_PAST_REG[m.group(2).lower()]}", "to のあとは動詞の元の形です(want to visit)。", None),
    ("base form", r"\b(did|do|does|can|could|will|would|should)\s+(you|he|she|they|we|I|it)\s+(" + _alt(_Q_PAST)
                  + r")\b(?!-)",
     lambda m: f"{m.group(1)} {m.group(2)} {_Q_PAST[m.group(3).lower()]}",
     "Did you 〜? / Can you 〜? の動詞は元の形です(Did you go?)。", None),
    ("base form", r"\b(don't|doesn't|didn't|can't|cannot|won't|couldn't|shouldn't|wouldn't|do not|does not|did not)\s+("
                  + _alt(_THIRD_BASE) + r")\b",
     lambda m: f"{m.group(1)} {_THIRD_BASE[m.group(2).lower()]}",
     "doesn't / can't などのあとは -s を付けない元の形です(She doesn't like it)。", None),
    ("base form", r"\b(I|you|he|she|it|we|they)\s+(can|could|will|would|should|must|may|might)\s+("
                  + _alt(_THIRD_BASE) + r")\b",
     lambda m: f"{m.group(1)} {m.group(2)} {_THIRD_BASE[m.group(3).lower()]}",
     "can / will などのあとは -s を付けない元の形です(He can speak English)。", None),
    ("base form", r"\b(does|did|do|can|could|will|would|should)\s+(he|she|it|you|they|we|I)\s+("
                  + _alt(_THIRD_BASE) + r")\b",
     lambda m: f"{m.group(1)} {m.group(2)} {_THIRD_BASE[m.group(3).lower()]}",
     "Does he 〜? の動詞は -s を付けない元の形です(Does he like it?)。", None),
    ("base form", r"\b(want to|wants to|wanted to|need to|needs to|have to|has to|had to|would like to|'d like to|"
                  r"try to|tried to|hope to|plan to|decided to|forgot to|remember to)\s+(" + _alt(_ING_BASE) + r")\b",
     lambda m: f"{m.group(1)} {_ING_BASE[m.group(2).lower()]}", "want to のような to のあとは動詞の元の形です(want to go)。",
     None),
    ("base form", r"\b(used to)\s+(" + _alt(_ING_BASE) + r")\b", lambda m: f"{m.group(1)} {_ING_BASE[m.group(2).lower()]}",
     "「前はよく〜した」は used to のあとに動詞の元の形です(I used to go)。",
     _prev_in("i", "you", "he", "she", "we", "they", "never", "also", "usually", "often", "always")),
    ("past tense", r"\b(" + _alt(_OVER_PAST) + r")\b", lambda m: _OVER_PAST[m.group(1).lower()],
     "不規則に変わる動詞です(teach → taught, buy → bought)。", None),
    ("past tense", r"\b(I|he|she|we|they|you)\s+(was|were)\s+(went|ate|saw|took|gave|wrote|drank|ran|knew|came|began|"
                   r"swam|sang|spoke|drove|rode|flew|chose|wore|threw|grew)\b",
     lambda m: f"{m.group(1)} {m.group(3)}", "過去のことは went / ate だけで言えます(was はいりません)。", None),
    # --- -ing ---
    ("-ing", r"\b(before|after|without|instead of)\s+(go|eat|say|ask|come|watch|finish|tell|think|take|buy|see)\b(?!-)",
     lambda m: f"{m.group(1)} {_ing(m.group(2))}", "before / after / without のあとに動詞を続けるときは -ing です(before going)。",
     None),
    ("-ing", r"\b(how about|what about)\s+(go|eat|watch|play|meet|try|have|get|take|make|visit|see|do|come|join|buy|"
             r"cook)\b(?!-)",
     lambda m: f"{m.group(1)} {_ing(m.group(2))}", "How about のあとの動詞は -ing です(How about going?)。", None),
    ("-ing", r"\b(thank you|thanks)\s+for\s+(come|invite|teach|listen|wait|tell|share|explain|join|visit|ask|call|"
             r"answer|cook|drive|show|let|give|send|bring)\b(?!-)",
     lambda m: f"{m.group(1)} for {_ing(m.group(2))}", "Thank you for のあとの動詞は -ing です(Thank you for coming)。",
     None),
    ("-ing", r"\b(finish(?:ed|es)?|avoid(?:ed|s)?|mind|keep|keeps|kept|consider(?:ed|s)?|suggest(?:ed|s)?|"
             r"recommend(?:ed|s)?)\s+to\s+(" + _alt(("read", "write", "eat", "study", "clean", "cook", "watch", "work",
             "do", "make", "go", "buy", "visit", "play", "speak", "use", "try", "talk", "learn", "smoke", "drink", "run",
             "swim", "sing", "take", "see", "open", "close", "wait", "call", "meet", "ask", "live", "stay", "travel"))
     + r")\b(?!-)",
     lambda m: f"{m.group(1)} {_ing(m.group(2))}",
     "finish / avoid / mind / suggest のあとは to ではなく -ing です(finish reading)。", None),
    ("-ing", r"\b(like|likes|liked|love|loves|loved|hate|hates|hated|enjoy|enjoys|enjoyed|start|starts|started|began|"
             r"begin|stop|stops|stopped|finish|finishes|finished)\s+(play|watch|eat|read|cook|swim|run|go|sing|walk|"
             r"listen|learn|write|draw|talk|speak|teach|bake)\b(?!-)" + _AFTER_VERB,
     lambda m: f"{m.group(1)} {_ing(m.group(2))}",
     "like / enjoy / start のあとに動詞を続けるときは -ing(または to)です(I like playing tennis)。", _like_ing),
    ("-ing", r"\b(good|bad|great|better|best|poor|terrible)\s+at\s+(?:to\s+)?(swim|cook|sing|dance|speak|draw|run|"
             r"write|teach|ski|skate|drive)\b(?!-)(?!\s+time\b)",
     lambda m: f"{m.group(1)} at {_ing(m.group(2))}", "good at のあとの動詞は -ing です(good at swimming)。", None),
    ("-ing", r"\binterested in\s+(?:to\s+(learn|cook|live|visit|teach|read|write|work|make|study|travel|go|play|watch|"
             r"speak)|(learn|cook|visit|teach|read|write|speak))\b(?!-)",
     lambda m: f"interested in {_ing(m.group(1) or m.group(2))}",
     "interested in のあとの動詞は -ing です(interested in learning)。", None),
    ("-ing", r"\b(" + _BE_ED + r"|I got|I get)\s+((?:not\s+|getting\s+|already\s+|still\s+|so\s+)?used to)\s+(eat|live|"
             r"speak|drive|wake|get|go|work|cook|sleep|walk|use|do|have|study|talk|take|see|hear|stay|wear|ride|write|"
             r"read)\b(?!-)",
     lambda m: f"{m.group(1)} {m.group(2)} {_ing(m.group(3))}",
     "「〜に慣れている」は be used to のあとに -ing です(I'm used to getting up early)。", None),
    # --- 疑問文・語順 ---
    ("question word", r"\bhow\s+do\s+you\s+think\b(?=\s*\?|\s*$|\s+about\b|\s+of\b)", "what do you think",
     "「どう思う?」は How ではなく What do you think? です。", None),
    ("question word", r"\bwhat\s+means\s+(\"[^\"]+\"|'[^']+'|[a-z][a-z'-]*)\s*\?",
     lambda m: f"what does {m.group(1)} mean?", "「〜はどういう意味?」は What does 〜 mean? です。", None),
    ("word order", r"\b(tell me|know|ask|wonder|show me|remember)\s+where\s+(is|are)\s+((?:the|my|your|a|an)\s+[a-z]+"
                   r"(?:\s+[a-z]+)?)(?=\s*[?.!]|\s*$)",
     lambda m: f"{m.group(1)} where {m.group(3)} {m.group(2)}",
     "文の中の「どこに〜があるか」は where the station is の順です(Do you know where the station is?)。", None),
    ("word order", r"\b(tell me|know|ask|wonder)\s+what time is it\b", lambda m: f"{m.group(1)} what time it is",
     "文の中では what time it is の順です(Do you know what time it is?)。", None),
    ("word order", r"\b(know|sure|wonder|wondering|decide|decided|tell me|understand|idea)\s+(what|where|how|when|which)"
                   r"\s+(should|can|could|will|would|shall)\s+(I|we)\s+(do|go|say|buy|eat|choose|start|ask|write|use|"
                   r"take|wear|bring|get|make)\b",
     lambda m: f"{m.group(1)} {m.group(2)} {m.group(4)} {m.group(3)} {m.group(5)}",
     "文の中の疑問は what I should do の順です(I don't know what I should do)。", None),
    ("word order", r"\b(I|we|you|they)\s+(like|love|enjoy|liked|loved|enjoyed)\s+very much\s+([a-z]+(?:\s+[a-z]+)?)"
                   r"(?=\s*[.!?]|\s*$)",
     lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)} very much",
     "very much は最後に置きます(I like sushi very much)。", None),
    ("word order", r"\b(very)\s+(looking forward)\b", lambda m: f"really {m.group(2)}",
     "very は looking forward の前に置けません。really looking forward です。", None),
    # --- 時制 ---
    ("present perfect", r"\b(I|we|they)(\s+have|'ve)\s+ever\s+(been|seen|eaten|visited|tried|met|had|done|heard|read|"
                        r"played|watched|climbed)\b",
     lambda m: f"{m.group(1)}{m.group(2)} {m.group(3)}",
     "「〜したことがある」は I have been to 〜 で、ever は付けません(ever は Have you ever 〜? の形で使います)。",
     _sentence_start),
    ("present perfect", r"\b(I'm|I am|we're|we are)\s+(living|working|studying|learning|teaching)\s+((?:(?:in|at|for)\s+"
                        r"(?:the\s+)?[a-z]+|here|there|English|Japanese)\s+)?since\b(?=\s+(?:\d+|last|I was|we were|"
                        r"childhood|then|high school|college|university|elementary school|junior high|kindergarten|"
                        r"a long time|long ago|yesterday|(?-i:" + _MONTHS + r"))\b)",
     _since, "「(前から今まで)ずっと〜している」は I've been living のように現在完了です。", None),
    ("present perfect", r"\b(I|we)\s+(know|live|work|study|teach|learn)\s+((?:him|her|them|you|it|here|there|English|"
                        r"Japanese|(?:in|at|for)\s+(?:the\s+)?[a-z]+)\s+)?since\b(?=\s+(?:\d+|last|I was|we were|"
                        r"childhood|then|high school|college|university|elementary school|junior high|kindergarten|"
                        r"a long time|long ago|yesterday|(?-i:" + _MONTHS + r"))\b)",
     _since, "「(前から今まで)ずっと〜」は I've known him since 〜 のように現在完了です。", None),
    ("past tense", r"\b(?:(I|we|you|they)(?:\s+have|'ve)|(he|she)\s+has)\s+(been|gone|visited|seen|eaten|met|done|had|"
                   r"bought|lost)((?:\s+(?!(?:and|but|because|since|when|so|that|who|which|for|until|before|after)\b)"
                   r"[\w']+){0,4}?)\s+(yesterday|last\s+(?:year|week|month|night|weekend|summer|winter|spring|fall|"
                   r"Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday)|(?:\d+|two|three|four|five|a few|"
                   r"several)\s+(?:years?|months?|weeks?|days?)\s+ago|in\s+(?:19|20)\d\d)\b",
     _perfect_past, "yesterday / last year / 〜 ago のような過去の時を言うときは、過去形です(I went to Kyoto last year)。",
     None),
    ("ago", r"\bbefore\s+((?:\d+|a|one|two|three|four|five|six|seven|eight|nine|ten|a few|several)\s+(?:years?|months?|"
            r"weeks?|days?))\b(?=\s*[.,!?]|\s*$)",
     lambda m: f"{m.group(1)} ago", "「(今から)〜前」は 〜 ago です(two years ago)。", _no_future),
    # --- 冠詞 ---
    ("article", r"\bthe\s+(Japan|America|China|Korea|France|Canada|Australia|England|Italy|Germany|Spain|Tokyo|Osaka|"
                r"Kyoto|Hokkaido|Okinawa|Hawaii|Paris|London|New York)\b(?=\s*[.,!?]|\s*$|\s+(?:is|was|and|or|but|"
                r"because|last|next|this|every|in|on|at|for|with|again|too|someday|by|from|before|after|when|if|so|soon|"
                r"now|yesterday|tomorrow)\b)",
     lambda m: m.group(1), "国や町の名前には the を付けません(go to Japan)。", None),
    ("article", r"\b(a|an)\s+(information|homework|advice|furniture|luggage|baggage|news|equipment)\b(?=\s*[.,!?]|\s*$|"
                r"\s+(?:about|on|for|from|to|in|of|is|was|and|but|with|that|at|today|yesterday|every)\b)",
     lambda m: f"some {m.group(2)}", "homework / advice / news は数えられない名詞なので a / an を付けません(some advice)。",
     None),
    ("article", r"\b(I'm|I am|he's|she's|he is|she is|I was|he was|she was|my (?:mother|father|mom|dad|brother|sister|"
                r"wife|husband|son|daughter|friend) is)\s+(university student|high school student|college student|"
                r"student|teacher|doctor|nurse|engineer|office worker|housewife|programmer|designer|cook|chef|farmer|"
                r"lawyer|pilot|singer|actor|artist|writer|salesperson|police officer)\b(?=\s*[.,!?]|\s*$|\s+(?:at|in|"
                r"from|and|so|but|now|too|here|there)\b)",
     lambda m: f"{m.group(1)} {_a_an(m.group(2))} {m.group(2)}", "仕事や立場を言うときは a / an を付けます(I'm a student)。",
     None),
    ("article", r"\b(I'm|I am|he's|she's|he is|she is)\s+a\s+(Japanese|Chinese)\b(?=\s*[.,!?]|\s*$)",
     lambda m: f"{m.group(1)} {m.group(2)}", "国籍は I'm Japanese.(a を付けない形容詞)で言うのが自然です。", None),
    ("article", r"\b(a|an|the)\s+(my|your|his|our|their)\b(?!-)", lambda m: m.group(2),
     "my / your などと a / the は一緒に使いません(my friend)。", None),
    ("article", r"\bhave\s+a\s+time\b(?=\s*\?|\s+(?:to|now|today|tomorrow|this)\b)", "have time",
     "「時間がある」は have time です(a を付けると「楽しい時を過ごす」の意味になります)。", None),
    ("an", r"\ban\s+(university|universities|uniform|unique|unit|united|useful|usual|use|European|euro|one|once|user|"
           r"union|UK|USB|US)\b",
     lambda m: f"a {m.group(1)}", "university や one は子音の音(ユ・ワ)で始まるので a です(a university)。", None),
    ("an", r"\ba\s+(American|Italian|Indian|Australian|eight|eleven|eighteen|eighty|ear|eye|art|airport|arm|animal|ant|"
           r"ice|ice cream|iPhone|iPad|owner|ocean|opinion|oven|issue|item|event|exam|exercise|error|adult|apartment|"
           r"area|account|address|accident|interview|invitation|airplane|alarm|ambulance|insect|onion)\b",
     lambda m: f"an {m.group(1)}", "母音の音で始まる語の前は an です(an American, an eye)。", None),
    ("an", r"\ban\s+(book|car|dog|cat|pen|house|big|small|good|new|nice|great|bag|friend|job|question|problem|"
           r"restaurant|student|teacher|cup|day|lot|little|few|man|woman|person|place|train|bus|movie|song|game|room|"
           r"table|very|really|beautiful|delicious|lovely|bad|long|short|cheap|famous|popular|busy|hard|funny|kind|"
           r"story|trip|year|week|month)\b",
     lambda m: f"a {m.group(1)}", "子音の音で始まる語の前は a です(a book, a good idea)。", None),
    # --- 数・単数と複数 ---
    ("plural", r"\b(" + _alt(_IRR_PLURAL) + r")\b", lambda m: _IRR_PLURAL[m.group(1).lower()],
     "不規則に変わる複数形です(child → children, foot → feet)。", None),
    ("plural", r"\bone of (my|the|our|his|her|your|their)\s+(friend|brother|sister|hobby|colleague|coworker|classmate|"
               r"teacher|student|cousin|child|kid|son|daughter|dream|goal|place|city|country|song|movie|book|"
               r"restaurant|problem|reason|memory|favorite thing)\b(?!')(?=\s*[.,!?]|\s*$|\s+(?:is|was|has|had|lives|"
               r"works|said|told|gave|that|and|from|in|at|likes|loves|went|came|will|can|does|did|got|became|made|says|"
               r"wants|teaches|plays|studies|who)\b)",
     lambda m: f"one of {m.group(1)} {_plural(m.group(2))}", "one of のあとは複数形です(one of my friends)。", None),
    ("plural", r"\bevery\s+(days|weeks|months|years|mornings|nights|evenings|weekends|times|sundays|mondays|tuesdays|"
               r"wednesdays|thursdays|fridays|saturdays|students|classes)\b(?!')",
     lambda m: "every " + (m.group(1)[:-2] if m.group(1).lower().endswith("sses") else m.group(1)[:-1]),
     "every のあとは単数形です(every day)。", None),
    ("plural", r"\b(two|three|four|five|six|seven|eight|nine|ten|many|several|a few|a lot of|lots of|both|these|those|"
               r"\d+)\s+(brother|sister|friend|child|cat|dog|book|year|month|week|day|hour|minute|kid|son|daughter|"
               r"student|teacher|country|city|movie|song|game|class|thing|place)\b(?!['-])(?=\s*[.,!?]|\s*$|\s+(?:and|"
               r"ago|in|at|from|who|that|but|so|because|later|before|after|with|of|to|for|every|this|last|next)\b)",
     lambda m: f"{m.group(1)} {_plural(m.group(2))}", "2 つ以上のものは複数形です(two brothers, many friends)。", None),
    ("plural", r"\bthis\s+(books|shoes|pants|glasses|people|days|things|ones|photos|pictures|cookies|flowers|students|"
               r"kinds|guys|words)\b(?!')",
     lambda m: f"these {m.group(1)}", "複数のものには this ではなく these を使います(these days)。", None),
    ("many / much", r"\b(how\s+|too\s+|so\s+|as\s+)?many\s+(money|time|water|homework|information|advice|furniture|"
                    r"luggage|snow|rain|traffic|stress|noise|coffee|milk|rice|bread|news)\b(?=\s*[.,!?]|\s*$|\s+(?:in|"
                    r"at|for|to|and|but|so|because|from|on|is|was|this|that|today|yesterday|last|every|do|does|did|are|"
                    r"were|I|you|we|they)\b)",
     _many, "数えられないもの(money, time など)には many ではなく much / a lot of を使います。", None),
    ("many / much", r"\bmost of\s+(people|students|children|Japanese|kids|teachers|workers|women|men|companies|"
                    r"families)\b(?!')",
     lambda m: f"most {m.group(1)}", "「ほとんどの人」は most people です(most of のあとは the / my などが要ります)。",
     None),
    ("many / much", r"\b(almost)\s+(people|students|children|Japanese)\b", lambda m: f"most {m.group(2)}",
     "almost は「ほとんど」という副詞なので、名詞の前は most です(Most people 〜 / Almost all people 〜)。",
     _sentence_start),
    ("many / much", r"\bthe\s+most\s+of\b", "most of", "「〜のほとんど」は most of 〜 です(the は付けません)。",
     _prev_not("make", "makes", "made", "making")),
    ("many / much", r"\ba\s+lots\s+of\b", "a lot of", "a lot of か lots of のどちらかです。", None),
    ("there are", r"\b(there)\s+(is|was)\s+(many|two|three|four|five|six|seven|eight|nine|ten|several|a few|few)\b(?!-)",
     lambda m: f"{m.group(1)} {'are' if m.group(2).lower() == 'is' else 'were'} {m.group(3)}",
     "複数のものがあるときは there are / there were です。", None),
    ("is / are", r"\b(news|information|homework|advice|furniture|luggage|money)\s+(are|were)\b(?!\s+(?:you|they|we|I|"
                 r"he|she|there|these|those|your|their|my)\b)",
     lambda m: f"{m.group(1)} {'is' if m.group(2).lower() == 'are' else 'was'}",
     "news / information は数えられない名詞なので is / was です。", None),
    # --- 比べる ---
    ("comparative", r"\bmore\s+(" + _alt(_COMP) + r")\b(?=\s+than\b|\s*[.,!?]|\s*$)",
     lambda m: _COMP[m.group(1).lower()][0], "短い形容詞は -er の形で比べます(more easy → easier)。", None),
    ("comparative", r"\bthe\s+most\s+(" + _alt(_COMP) + r")\b(?!-)",
     lambda m: "the " + _COMP[m.group(1).lower()][1], "短い形容詞は -est の形です(the most easy → the easiest)。", None),
    ("comparative", r"\b(more|less|better|worse|bigger|smaller|older|younger|faster|easier|harder|taller|cheaper|"
                    r"longer|shorter|happier|rather|other)\s+then\b(?=\s+(?:me|you|him|her|us|them|before|ever|usual|"
                    r"my|your|his|our|their|the|a|an|that|this|yesterday|last|\d))",
     lambda m: f"{m.group(1)} than", "比べるときは then ではなく than です(bigger than)。", None),
    # --- 前置詞・要らない語 ---
    ("preposition", r"\b(arrive|arrived|arrives|arriving)\s+to\s+(the|my|our|his|her|their|your|a|an|Tokyo|Osaka|"
                    r"Kyoto|Japan|school|home|here|there)\b",
     _arrive, "「〜に着く」は arrive at(場所)/ arrive in(町・国)です。", None),
    ("preposition", r"\bby\s+walk\b", "on foot", "「歩いて」は on foot です(by walk とは言いません)。", None),
    ("preposition", r"\bat\s+the\s+(morning|afternoon|evening)\b" + _END_OR_FUNC, lambda m: f"in the {m.group(1)}",
     "朝・午後・夕方は in the morning のように in です。", None),
    ("preposition", r"\bin\s+night\b" + _END_OR_FUNC, "at night", "「夜に」は at night です。", None),
    ("preposition", r"\bin\s+(?:the\s+)?(weekends?)\b" + _END_OR_FUNC,
     lambda m: "on weekends" if m.group(1).lower().endswith("s") else "on the weekend",
     "週末は on the weekend / on weekends です(イギリスでは at the weekend)。", None),
    ("preposition", r"\bin\s+((?-i:" + _MONTHS + r")\s+\d{1,2}(?:st|nd|rd|th)?)\b", lambda m: f"on {m.group(1)}",
     "日付の前は on です(on July 4th)。", None),
    ("preposition", r"\bon\s+((?-i:January|February|March|July|September|October|November|December))\b(?!\s*\d)(?!')",
     lambda m: f"in {m.group(1)}", "月の前は in です(in July)。日付まで言うときは on(on July 4th)。", None),
    ("preposition", r"\b(born|graduated|married|retired)\s+at\s+(\d{4})\b", lambda m: f"{m.group(1)} in {m.group(2)}",
     "年の前は in です(born in 1990)。", None),
    ("preposition", r"\b(good|bad|great|poor)\s+in\s+(cooking|singing|drawing|swimming|dancing)\b",
     lambda m: f"{m.group(1)} at {m.group(2)}", "「〜が得意」は good at 〜 です。", None),
    ("preposition", r"\bsorry\s+for\s+late\b(?=\s*[.,!?]|\s*$)", "sorry for being late",
     "「遅れてごめんなさい」は Sorry I'm late. / Sorry for being late. です。", None),
    ("preposition", r"\bnear\s+from\b", "near", "near は「〜の近くに」なので from はいりません(near the station)。", None),
    ("preposition", r"\bclose\s+from\s+(here|there|the|my|your|our)\b", lambda m: f"close to {m.group(1)}",
     "「〜に近い」は close to 〜 です。", None),
    ("preposition", r"\bagree(s|d)?\s+(you|him|her|them|me|us)\b(?=\s*[.!?]|\s*$)",
     lambda m: f"agree{m.group(1) or ''} with {m.group(2)}", "「人に賛成する」は agree with you です。", None),
    ("preposition", r"\bwith\s+you\s+(opinion|idea|plan|point)\b", lambda m: f"with your {m.group(1)}",
     "「あなたの意見」は your opinion です(you ではなく your)。", None),
    ("while / during", r"\bduring\s+(I|we|he|she|they|you)\s+(was|were|am|is|are|stayed|lived|studied|worked|"
                       r"traveled|travelled)\b",
     lambda m: f"while {m.group(1)} {m.group(2)}", "during のあとは名詞、主語と動詞が続くときは while です。", None),
    ("while / during", r"\bwhile\s+((?:the|my|our|summer|winter|spring)\s+(?:summer\s+|winter\s+|spring\s+)?(?:vacation|"
                       r"holiday|holidays|break|trip|stay|lunch|meeting|class|lesson|weekend))\b(?=\s*[,.!?]|\s*$|"
                       r"\s+(?:I|we|he|she|they|you)\b)",
     lambda m: f"during {m.group(1)}", "while のあとは主語と動詞、名詞が続くときは during です(during the vacation)。",
     None),
    ("extra word", r"\b(explain(?:ed|s|ing)?)\s+about\b", lambda m: m.group(1),
     "explain は「〜を説明する」なので about はいりません(explain the rule)。", None),
    ("extra word", r"\b(mention(?:ed|s|ing)?|consider(?:ed|s|ing)?)\s+about\b", lambda m: m.group(1),
     "mention / consider のあとに about はいりません(mention it)。",
     _prev_not("no", "a", "the", "any", "brief", "special", "passing")),
    ("extra word", r"\b(emphasi[sz](?:e|ed|es|ing))\s+on\b", lambda m: m.group(1),
     "emphasize のあとに on はいりません(emphasize the point)。", None),
    ("extra word", r"\b(contacted|(?:to|will|can|please|I|we|they|should|must|could|didn't|don't|I'll|we'll)\s+contact)"
                   r"\s+with\b",
     lambda m: m.group(1), "contact は「〜に連絡する」なので with はいりません(contact me)。", None),
    ("extra word", r"\b(marry|marries)\s+with\b", lambda m: m.group(1), "「〜と結婚する」は marry 〜 です(with はいりません)。",
     None),
    ("extra word", r"\b(return(?:ed|s|ing)?)\s+back\b", lambda m: m.group(1),
     "return は「戻る」なので back はいりません(return home / go back home)。", None),
    ("extra word", r"\b(been)\s+to\s+(there|here|abroad|overseas|home)\b", lambda m: f"{m.group(1)} {m.group(2)}",
     "there / here / abroad の前に to は付けません(I've been there)。", None),
    ("extra word", r"\bback\s+to\s+home\b(?!\s*(?:page|screen|base|plate)\b)", "back home",
     "home の前に to は付けません(come back home)。", None),
    ("extra word", r"\b(I|we|you|they|he|she|to|will|can|didn't|don't|I'll|we'll)\s+(visit|visited|visits)\s+to\b"
                   r"(?=\s+(?:the|my|his|her|our|their|your|a|an|(?-i:[A-Z][a-z]+))\b)",
     lambda m: f"{m.group(1)} {m.group(2)}", "visit は「〜を訪ねる」なので to はいりません(visit Kyoto)。", None),
    ("extra word", r"\b(attend(?:ed|s|ing)?)\s+to\s+(the|a|my|our|his|her|their)\s+(meeting|class|lesson|party|wedding|"
                   r"ceremony|conference|seminar|event|lecture)\b(?!')" + _END_OR_FUNC,
     lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)}", "「〜に出席する」は attend 〜 です(to はいりません)。", None),
    ("extra word", r"\b(enter(?:ed|s|ing)?)\s+(?:in|into)\s+(the|a|my|our|his|her|their)\s+(room|house|building|school|"
                   r"classroom|office|shop|store|restaurant|station|park|hall|kitchen)\b(?!')" + _END_OR_FUNC,
     lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)}", "「〜に入る」は enter 〜 です(in / into はいりません)。", None),
    ("extra word", r"\b(join(?:ed|s|ing)?)\s+to\s+(the|our|a|my|your)\s+(club|team|party|meeting|class|group|company|"
                   r"event)\b(?!')" + _END_OR_FUNC,
     lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)}", "「〜に入る・加わる」は join 〜 です(to はいりません)。", None),
    ("extra word", r"\b(approach(?:ed|es|ing)?)\s+to\s+(me|him|her|us|them)\b", lambda m: f"{m.group(1)} {m.group(2)}",
     "approach は「〜に近づく」なので to はいりません。",
     _prev_not("the", "a", "an", "my", "your", "his", "her", "our", "their", "this", "that", "new", "different")),
    ("extra word", r"\b(resemble[sd]?|resembling)\s+to\b", lambda m: m.group(1), "resemble のあとに to はいりません。", None),
    ("extra word", r"\b(I|we|you|they|he|she|it)\s+(lack|lacks|lacked)\s+of\b", lambda m: f"{m.group(1)} {m.group(2)}",
     "動詞の lack は「〜が足りない」なので of はいりません(We lack time)。", None),
    ("extra word", r"\b(ask|asked|asks)\s+to\s+(me|him|her|us|them)\b", lambda m: f"{m.group(1)} {m.group(2)}",
     "「人にたずねる」は ask him のように to はいりません。",
     _prev_not("was", "were", "is", "are", "been", "be", "being")),
    ("extra word", r"\b(tell|tells|told)\s+to\s+(me|him|her|us|them)\b", lambda m: f"{m.group(1)} {m.group(2)}",
     "「人に話す・伝える」は tell me のように to はいりません。",
     _prev_not("was", "were", "is", "are", "been", "be", "being")),
    ("extra word", r"\b(let's|let me|let us|let him|let her|let them|make me|makes me|made me|make us|made us|make him|"
                   r"made him|make her|made her|make them|made them)\s+to\s+(" + _alt(("go", "eat", "play", "watch",
                   "try", "start", "do", "have", "meet", "take", "see", "talk", "sing", "dance", "study", "feel", "cry",
                   "laugh", "think", "want", "work", "wait", "smile", "know", "help", "explain")) + r")\b",
     lambda m: f"{m.group(1)} {m.group(2)}", "let's / let me / make me のあとは to を付けずに動詞の元の形です。", None),
    ("years old", r"\b(I|we|they|you)\s+(?:have|has)\s+(\d{1,3})\s+(years?)\s+old\b",
     lambda m: f"{ {'i': 'I am', 'we': 'we are', 'they': 'they are', 'you': 'you are'}[m.group(1).lower()] } "
               f"{m.group(2)} {m.group(3)} old",
     "年齢は be 動詞で言います(I'm 20 years old)。", None),
    ("years old", r"\b(he|she)\s+has\s+(\d{1,3})\s+(years?)\s+old\b", lambda m: f"{m.group(1)} is {m.group(2)} "
                                                                             f"{m.group(3)} old",
     "年齢は be 動詞で言います(She's 20 years old)。", None),
    ("years old", r"\b(I'm|I am|he's|she's|he is|she is|I was|he was|she was)\s+(\d{1,2}|ten|eleven|twelve|thirteen|"
                  r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
                  r"eighty|ninety)\s+(years?)\b(?=\s*[.,!?]|\s*$)",
     lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)} old", "年齢は 20 years old か、数だけ(I'm 20)で言います。", None),
    # --- 言葉の選び方・つづり ---
    ("word choice", r"\b(borrow|borrowed|borrows)\s+(me|us)\b",
     lambda m: f"{ {'borrow': 'lend', 'borrowed': 'lent', 'borrows': 'lends'}[m.group(1).lower()] } {m.group(2)}",
     "「(人に)貸す」は lend です(borrow は「借りる」)。Can you lend me 〜?", None),
    ("word choice", r"\b(say|says|said)\s+(me|us)\b",
     lambda m: f"{ {'say': 'tell', 'says': 'tells', 'said': 'told'}[m.group(1).lower()] } {m.group(2)}",
     "「人に言う」は tell me です(say は say to me)。", None),
    ("word choice", r"\b(teach|taught|teaches)\s+me\s+(your (?:name|email|e-mail|address|phone number|number|line id|"
                    r"contact information)|the way to|how to get to)\b",
     lambda m: f"{ {'teach': 'tell', 'taught': 'told', 'teaches': 'tells'}[m.group(1).lower()] } me {m.group(2)}",
     "名前や道を「教える」は tell です(teach は勉強や技を教えるとき)。", None),
    ("word choice", r"\b(make|made|makes|making)\s+(a\s+photo|photos)\b",
     lambda m: f"{ {'make': 'take', 'made': 'took', 'makes': 'takes', 'making': 'taking'}[m.group(1).lower()] } "
               f"{m.group(2)}",
     "「写真を撮る」は take a photo です。", None),
    ("word choice", r"\b(do|did|does|doing|done)\s+(a|many|some|lots of|a lot of|the same)\s+(mistakes?)\b",
     lambda m: f"{ {'do': 'make', 'did': 'made', 'does': 'makes', 'doing': 'making', 'done': 'made'}[m.group(1).lower()] }"
               f" {m.group(2)} {m.group(3)}",
     "「間違える」は make a mistake です。", None),
    ("word choice", r"\b(make|made|makes|making)\s+((?:my|your|his|her|our|their|the)\s+)?homework\b",
     lambda m: f"{ {'make': 'do', 'made': 'did', 'makes': 'does', 'making': 'doing'}[m.group(1).lower()] } "
               f"{m.group(2) or ''}homework",
     "「宿題をする」は do my homework です。", None),
    ("word choice", r"\b(do|did|does|doing)\s+a\s+party\b",
     lambda m: f"{ {'do': 'have', 'did': 'had', 'does': 'has', 'doing': 'having'}[m.group(1).lower()] } a party",
     "「パーティーをする」は have a party です。", None),
    ("word choice", r"\b(open|opened|opens|opening|close|closed|closes|closing)\s+(the|my)\s+(TV|television|light|lights|"
                    r"radio|air conditioner|heater)\b(?=\s*[.,!?]|\s*$|\s+(?:and|but|so|because|please|now|for|when|"
                    r"before|after)\b)",
     lambda m: f"{ {'open': 'turn on', 'opened': 'turned on', 'opens': 'turns on', 'opening': 'turning on', 'close': 'turn off', 'closed': 'turned off', 'closes': 'turns off', 'closing': 'turning off'}[m.group(1).lower()] } "
               f"{m.group(2)} {m.group(3)}",
     "テレビや電気は turn on / turn off です(open は「開ける」)。", None),
    ("word choice", r"\b(I|you|we|they|to|will|don't|didn't|can't|won't)\s+loose\b", lambda m: f"{m.group(1)} lose",
     "「失う・負ける」は lose です(loose は「ゆるい」)。", None),
    ("word choice", r"\byour\s+welcome\b(?=\s*[.!?,]|\s*$)", "you're welcome", "「どういたしまして」は You're welcome. です。",
     None),
    ("word choice", r"\b(should|could|would|must|might)\s+of\b(?!\s+course\b)", lambda m: f"{m.group(1)} have",
     "should have(should've)です。of と聞こえても have です。", None),
    ("word choice", r"\bthanks god\b", "thank God", "Thank God. です(thanks ではありません)。", None),
    ("word choice", r"\beveryday\b(?=\s*[.!?]|\s*$|\s+(?:I|we|he|she|they|you|my|our)\b)", "every day",
     "「毎日」は 2 語の every day です(everyday は「毎日の」: everyday life)。", None),
    ("feeling -ed", r"\b(I'm|I am|I was|I feel|I felt|I got)\s+(so|very|really|a little|a bit|kind of|too|super|pretty)"
                    r"\s+(boring|exciting|tiring|surprising|confusing|disappointing)\b",
     lambda m: f"{m.group(1)} {m.group(2)} {_FEEL[m.group(3).lower()]}",
     "自分の気持ちは -ed の形で言います(I'm so bored)。", None),
    ("feeling -ed", r"\b(" + _BE_ED + r")((?:\s+(?:so|very|really|a little|a bit|too))?)\s+(" + _alt(_ED) + r")\b(?!-)"
                    r"(?=\s*[.,!?]|\s*$|\s+(?:about|with|by|at|in|of|to|that|because|and|but|so|now|today|too)\b)",
     lambda m: f"{m.group(1)}{m.group(2)} {_ED[m.group(3).lower()]}",
     "気持ちは worried / surprised のように -ed の形で言います(I'm worried about 〜)。", None),
    ("be + verb", r"\b(I'm|I am|we're|we are|they're|they are|you're|you are)\s+(have|feel|enjoy|understand|remember|"
                  r"forget|believe|prefer|hate|eat|play|watch|speak|hope|wish)\b(?!-)",
     lambda m: f"{_SUBJ_BASE[m.group(1).lower()]} {m.group(2)}",
     "have / feel / enjoy は動詞なので、am / are はいりません(I feel 〜)。", None),
    ("be + agree", r"\b(I'm|I am|we're|we are|they're|they are|you're|you are)\s+(not\s+agree|disagree)\b",
     lambda m: _SUBJ_BASE[m.group(1).lower()] + (" disagree" if m.group(2).lower() == "disagree" else " don't agree"),
     "agree は動詞なので、「賛成しない」は I don't agree. です。", None),
    ("spelling", r"\b(" + _alt(_SPELL) + r")\b", lambda m: _keep_case(m.group(1), _SPELL[m.group(1).lower()]),
     "つづりを確かめましょう。", None),
]

# 過去の時(yesterday / last week / 〜 ago)と一緒の「いまの形」は過去形に(He go → He goes より先に見る)
_NOW_PAST = {"go": "went", "goes": "went", "eat": "ate", "eats": "ate", "buy": "bought", "buys": "bought",
             "visit": "visited", "visits": "visited", "play": "played", "plays": "played", "watch": "watched",
             "watches": "watched", "take": "took", "takes": "took", "meet": "met", "meets": "met", "stay": "stayed",
             "stays": "stayed", "cook": "cooked", "cooks": "cooked", "travel": "traveled", "travels": "traveled",
             "drink": "drank", "drinks": "drank", "come": "came", "comes": "came", "get": "got", "gets": "got",
             "make": "made", "makes": "made", "study": "studied", "studies": "studied", "enjoy": "enjoyed",
             "enjoys": "enjoyed", "walk": "walked", "walks": "walked"}
_PAST_TIME = (r"yesterday|last\s+(?:night|week|weekend|month|year|summer|winter|spring|fall|Sunday|Monday|Tuesday|"
              r"Wednesday|Thursday|Friday|Saturday)|(?:\d+|two|three|four|five|a few|several)\s+(?:days?|weeks?|"
              r"months?|years?)\s+ago")


def _now_past_ok(text: str, m: "re.Match[str]") -> bool:
    """Do you go 〜 yesterday? のような疑問文・否定文、I see you came yesterday のような文の中の文は直さない。"""
    if _prev(text, m) and _prev(text, m)[0] in ("do", "does", "did", "will", "can", "to", "would", "could", "should",
                                                "must", "might", "may", "don't", "doesn't", "didn't", "won't",
                                                "can't", "let's", "i'll", "we'll"):
        return False
    middle = m.group(3) or ""
    words = [w.lower() for w in middle.split()]
    return not any(w in ("i", "you", "he", "she", "we", "they") or w.endswith("ed") or w in _PAST_ALL for w in words)


RULES.insert(0, ("past tense", r"\b(I|we|they|you|he|she|my (?:mother|father|mom|dad|brother|sister|wife|husband|son|"
                               r"daughter|friend|boss))\s+(" + _alt(_NOW_PAST) + r")\b((?:\s+(?!(?:and|but|because|"
                               r"when|if|so|that|who|which|where|every|usually|often|always|sometimes|will|since|"
                               r"for|until)\b)"
                               r"[\w']+){0,5}?)\s+(" + _PAST_TIME + r")\b",
                 lambda m: f"{m.group(1)} {_NOW_PAST[m.group(2).lower()]}{m.group(3) or ''} {m.group(4)}",
                 "yesterday / last week / 〜 ago のような過去の話は過去形です(I went to Kyoto last week)。", _now_past_ok))

# ---------------------------------------------------------------------------
# 第 2 弾の決まり(ローカル版の充実 第 2 弾): be 動詞の形・過去の時が前にある文・its と it's など
# ---------------------------------------------------------------------------
_PREPS = ("near", "with", "to", "for", "about", "like", "than", "from", "of", "at", "by", "behind", "beside", "and",
          "around", "without", "after", "before", "between", "among", "against", "toward", "towards")
_PAST_TIME_HEAD = (r"Yesterday|Last\s+(?:night|week|weekend|month|year|summer|winter|spring|fall|Sunday|Monday|Tuesday|"
                   r"Wednesday|Thursday|Friday|Saturday)|(?:\d+|two|three|four|five|a few|several)\s+(?:days?|weeks?|"
                   r"months?|years?)\s+ago")
_PP_PAST = dict(_PERFECT_PAST, taken="took", written="wrote", made="made", come="came", got="got", gotten="got",
                read="read", heard="heard", tried="tried", watched="watched", played="played", finished="finished",
                started="started", cooked="cooked", traveled="traveled", studied="studied", worked="worked",
                stayed="stayed", enjoyed="enjoyed", called="called", climbed="climbed", given="gave", left="left",
                slept="slept", spent="spent", won="won", told="told")
_ITS_ADJ = ("difficult", "hard", "easy", "fun", "good", "great", "nice", "bad", "hot", "cold", "warm", "cool", "late",
            "early", "true", "ok", "okay", "fine", "interesting", "boring", "expensive", "cheap", "beautiful",
            "delicious", "important", "possible", "impossible", "necessary", "different", "time", "sunny", "cloudy",
            "rainy", "windy", "amazing", "crowded", "busy", "far", "free", "closed", "raining", "snowing", "getting",
            "my turn", "your turn", "a pity", "a shame", "a good idea", "a great idea")
_ITS_NOUN = ("own", "tail", "name", "color", "colour", "size", "eyes", "ears", "nose", "legs", "wings", "body",
             "shape", "price", "owner", "leaves", "roof", "population", "capital city", "fur", "paws", "babies")


def _were_ok(text: str, m: "re.Match[str]") -> bool:
    """If I were you / I wish I were / as it were は正しい。前置詞のあと(about it were …)も見ない。"""
    clause = re.split(r"[.!?;,]", text[:m.start()].lower())[-1]
    if re.search(r"\b(?:if|wish|wished|as|though|suppose|imagine|rather|whether)\b", clause):
        return False
    return not (set(_prev(text, m)) & set(_PREPS))


def _subject_ok(text: str, m: "re.Match[str]") -> bool:
    """the man behind you is … / one of you is … のように、前置詞のあとの you / it は主語ではない。"""
    return not (set(_prev(text, m)) & set(_PREPS + ("make", "let", "help", "see", "watch", "hear", "thank")))


def _time_first_past(m: "re.Match[str]") -> str:
    return f"{m.group(1)}{m.group(2)}{m.group(3)} {_NOW_PAST[m.group(4).lower()]}"


def _time_first_perfect(m: "re.Match[str]") -> str:
    subj, verb = m.group(3), m.group(4).lower()
    if verb == "been to":
        past = "went to"
    elif verb == "been":
        past = "was" if subj.lower() in ("i", "he", "she") else "were"
    else:
        past = _PP_PAST[verb]
    return f"{m.group(1)}{m.group(2)}{subj} {past}"


RULES += [
    ("was / were", r"\b(we|they|you)\s+was\b", lambda m: f"{m.group(1)} were",
     "we / they / you のあとは were です(We were tired)。", _subject_ok),
    ("was / were", r"\b(I|he|she|it)\s+were\b", lambda m: f"{m.group(1)} was",
     "I / he / she / it のあとは was です(I was busy)。If I were you のような「もしも」の文は were のままです。", _were_ok),
    ("have / has", r"\b(I|you|we|they)\s+has\b", lambda m: f"{m.group(1)} have",
     "I / you / we / they のあとは have です(I have a dog)。", _subject_ok),
    ("be verb", r"\b(I)\s+(is|are)\b", lambda m: "I am", "I のあとは am です(I am happy)。",
     _prev_not("section", "chapter", "part", "war", "type", "level", "phase", "volume", "grade")),
    ("be verb", r"\b(he|she|it)\s+are\b", lambda m: f"{m.group(1)} is", "he / she / it のあとは is です(She is kind)。",
     _subject_ok),
    ("be verb", r"\b(we|they)\s+is\b", lambda m: f"{m.group(1)} are", "we / they のあとは are です(They are busy)。",
     _subject_ok),
    ("be verb", r"\b(you)\s+is\b(?!\s+(?:not\s+)?(?:a|an|the|my|your)\s+(?:word|pronoun)\b)", lambda m: "you are",
     "you のあとは are です(You are kind)。", _subject_ok),
    ("past tense", r"\b(" + _PAST_TIME_HEAD + r")(,?\s+)(I|we|they|you|he|she|my (?:mother|father|mom|dad|brother|sister|"
                   r"wife|husband|son|daughter|friend|boss))\s+(" + _alt(_NOW_PAST) + r")\b",
     _time_first_past, "yesterday / last week / 〜 ago の話は過去形です(Yesterday I went to the park)。", None),
    ("past tense", r"\b(" + _PAST_TIME_HEAD + r")(,?\s+)(I|we|they|you|he|she)(?:\s+(?:have|has)|'ve)\s+(been to|been|"
                   + _alt(_PP_PAST) + r")\b",
     _time_first_perfect, "yesterday / last week のような過去の時と一緒なら、現在完了ではなく過去形です(Yesterday I went to Tokyo)。",
     None),
    ("its / it's", r"\bits\s+((?:so|very|really|too|a little|kind of|pretty|quite|super|been|going to)\s|(?:"
                   + _alt(_ITS_ADJ) + r")\b(?=\s*[.,!?]|\s*$|\s+(?:to|for|because|and|but|when|that|today|now|here|"
                   r"there|outside|in|so|very|again)\b))",
     lambda m: f"it's {m.group(1)}".rstrip() + (" " if m.group(1).endswith(" ") else ""),
     "「それは〜だ」は it's(it is)です。its は「その〜」(its name)。", None),
    ("its / it's", r"\bit's\s+(" + _alt(_ITS_NOUN) + r")\b", lambda m: f"its {m.group(1)}",
     "「その〜」は its です(its name / its own)。it's は it is のことです。", None),
    ("crowded", r"\b(is|was|are|were|so|very|really|too|be|been|it's|that's|always|getting|got)\s+crowd\b(?!s)",
     lambda m: f"{m.group(1)} crowded", "「混んでいる」は crowded です(crowd は「人ごみ」)。", None),
    ("was born", r"\b(I|he|she|we|they|you)\s+(?:am\s+|is\s+|are\s+)?born\b(?!\s+(?:to be|again)\b)",
     lambda m: f"{m.group(1)} {'was' if m.group(1).lower() in ('i', 'he', 'she') else 'were'} born",
     "「生まれた」は I was born です(born だけでは言いません)。",
     _prev_not("was", "were", "wasn't", "weren't", "is", "are", "am", "be", "been", "being")),
    ("can", r"\b(do|does)\s+(you|he|she|they|we|I)\s+can\b", lambda m: f"can {m.group(2)}",
     "「〜できますか」は Can you 〜? です(Do you can 〜? とは言いません)。", None),
    ("ask a question", r"\b(can|could|may)\s+I\s+have\s+(a|one|another|some)\s+(questions?)\b",
     lambda m: f"{m.group(1)} I ask {m.group(2)} {m.group(3)}", "「質問してもいいですか」は Can I ask a question? です。", None),
    ("not any", r"\b(don't|doesn't|didn't|do not|does not|did not|can't|cannot|won't)\s+(have|need|want|know|see|eat|get|"
                r"find|hear|buy)\s+no\b(?!\s*,)",
     lambda m: f"{m.group(1)} {m.group(2)} any", "否定の文では no ではなく any を使います(I don't have any money)。", None),
    ("for + period", r"\bduring\s+((?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|a few|several|many)\s+"
                     r"(?:minutes?|hours?|days?|weeks?|months?|years?))\b",
     lambda m: f"for {m.group(1)}", "「〜の間(長さ)」は for です(for two weeks)。during は during the summer のように使います。",
     None),
    ("look forward to", r"\b(I'm|I am|we're|we are)\s+look\s+forward\b", lambda m: f"{m.group(1)} looking forward",
     "「楽しみにしている」は I'm looking forward to 〜 です。", None),
]

# 大文字の決まり(英作文の添削・「合ってる?」と聞かれたときだけ。会話の言い直しには使わない)
_LANGS = ("english", "japanese", "chinese", "korean", "french", "spanish", "german", "italian", "thai", "vietnamese")
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS_LOW = ("january", "february", "april", "june", "july", "august", "september", "october", "november", "december")


def _i_ok(text: str, m: "re.Match[str]") -> bool:
    """i.e. やリストの (i) は見ない。"""
    return not re.match(r"\.\w|\)", text[m.end():m.end() + 2])


_ABBR = ("e.g.", "i.e.", "etc.", "mr.", "mrs.", "ms.", "dr.", "st.", "vs.", "a.m.", "p.m.", "no.")


def _start_ok(text: str, m: "re.Match[str]") -> bool:
    """文の始め(Mr. や a.m. のあとは文の始めではない)。"""
    before = text[:m.start()].rstrip()
    return not before or before.split()[-1].lower() not in _ABBR


CASE_RULES: List[Tuple[str, str, Replace, str, Optional[Callable[[str, "re.Match[str]"], bool]]]] = [
    ("capital I", r"(?<![\w'-])i(?![\w-])", "I", "「わたし」の I は、文のどこでも大文字で書きます。", _i_ok),
    ("capital letters", r"\b(" + "|".join(_LANGS) + r")\b", lambda m: m.group(1).capitalize(),
     "言語の名前は大文字で始めます(English / Japanese)。", None),
    ("capital letters", r"\b(" + "|".join(_DAYS) + r")(s?)\b", lambda m: m.group(1).capitalize() + m.group(2),
     "曜日の名前は大文字で始めます(Monday)。", None),
    ("capital letters", r"\b(" + "|".join(_MONTHS_LOW) + r")\b", lambda m: m.group(1).capitalize(),
     "月の名前は大文字で始めます(April)。", None),
    ("capital letters", r"(?:^|(?<=[.!?] ))([a-z][a-z']*)\b", lambda m: m.group(1)[0].upper() + m.group(1)[1:],
     "文の始めは大文字で書きます(But it's difficult.)。", _start_ok),
]
_COMPILED = [(lab, re.compile(rx, re.I), rep, why, guard) for lab, rx, rep, why, guard in RULES]
_CASE_COMPILED = [(lab, re.compile(rx), rep, why, guard) for lab, rx, rep, why, guard in CASE_RULES]


def _find(text: str, limit: int, case: bool) -> List[Tuple[int, int, Dict[str, str]]]:
    out: List[Tuple[int, int, Dict[str, str]]] = []
    for lab, rx, rep, why, guard in _COMPILED + (_CASE_COMPILED if case else []):
        is_case = lab in ("capital I", "capital letters")
        for m in rx.finditer(text):
            if guard is not None and not guard(text, m):
                continue
            if any(m.start() < b and a < m.end() for a, b, _ in out):
                continue
            fixed = rep(m) if callable(rep) else m.expand(rep)
            if not is_case:
                fixed = _keep_case(m.group(0), fixed)
            if fixed == m.group(0) or (not is_case and fixed.lower() == m.group(0).lower()):
                continue
            out.append((m.start(), m.end(), {"original": m.group(0), "corrected": fixed, "pattern": lab,
                                             "explanation": why}))
            if len(out) >= limit:
                return out
    return out


def check(text: str, limit: int = 3, case: bool = False) -> List[Dict[str, str]]:
    """見つけた間違い(多くて limit 個)。重なる場所は最初の決まりだけ使う。

    case=True なら大文字の決まり(i → I・english → English・monday → Monday)も見る。"""
    text = " ".join(str(text or "").replace("’", "'").split())
    return [c for _a, _b, c in _find(text, limit, case)]


def fix(text: str, case: bool = False) -> str:
    """見つけた間違いを直した文(ローカル版の言い直しに使う)。直したあとに見つかる間違いも直す(3 回まで)。

    直すところがなければ、渡された文をそのまま返す。"""
    orig = text
    text = " ".join(str(text or "").replace("’", "'").split())
    changed = False
    for _ in range(3):
        found = _find(text, 10, case)
        if not found:
            break
        before = text
        for a, b, c in sorted(found, key=lambda x: -x[0]):      # 後ろから直す(位置がずれないように)
            text = text[:a] + c["corrected"] + text[b:]
        if text == before:
            break
        changed = True
    return text if changed else orig
