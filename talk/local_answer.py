"""ナビの質問への答えを読む(ローカル版)。

  slot_of(質問)       質問の「答えの形」(食べ物・場所・時刻・回数・どっち…)
  value_of(答え)      答えの中身(「I like sushi.」→ sushi、「At 7.」→ 7)
  react(質問, 答え)    答えへの具体的な反応と、1 段だけの深掘りの質問
  covered_keys(発言)  発言で話してくれたこと(あとで同じことを聞かないため)。QUESTION_KEYS は質問 → その印

local_know の表(食べ物・場所・季節・動物…)を引いて、「Oh, sushi! Fresh sushi is the best!」のように返す。
自信がなければ None(ふつうの反応にまかせる)。
"""

from __future__ import annotations

import random
import re
from typing import Dict, List, Optional, Tuple

from . import local_know as lk
from . import local_talk as lt

Pair = Tuple[str, str]

# ---------------------------------------------------------------------------
# 質問の形
# ---------------------------------------------------------------------------
SLOTS: List[Tuple[str, str]] = [
    ("rather", r"\bwould you rather\b"),
    ("opinion", r"\bwhat do you think\b|\bwhat do you like about\b|\bhardest part\b|\bwhat'?s something you love\b"),
    ("transport", r"\bhow do you get to\b|\bhow did you get there\b|\bhow do you go to\b"),
    ("job", r"\bworking or studying\b|\bwhat do you do for (?:a living|work)\b|\bwhat'?s your job\b"),
    ("age", r"\bhow old are you\b"),
    ("birthday", r"\bwhen(?:'s| is) your birthday\b"),
    ("pets", r"\bdo you have (?:any )?pets?\b"),
    ("dislike", r"\b(?:food|anything|something|things?) you don'?t like\b|\bdon'?t like\b.*\?$|\bhate\b"),
    ("choice", r"\bwhich do you (?:prefer|like better)\b|\bdo you prefer\b|\bor (?:a |an |the )?[\w' -]+\?$"),
    ("famous", r"\bfamous for\b"),
    ("food", r"\b(?:food|dish|snack)\b|\bwhat did you (?:eat|have) for\b|\bwhat do you (?:usually )?eat\b|"
             r"\bwhat can you cook\b|\bwhat did you have for (?:dinner|lunch|breakfast)\b|\bfor (?:dinner|lunch|breakfast)\b|"
             r"\bwhat do you usually order\b|\bwhat did you eat\b"),
    ("drink", r"\bwhat do you (?:usually )?drink\b|\bfavou?rite drink\b"),
    ("season", r"\bseason\b"),
    ("time", r"\bwhat time\b|\bwhen do you (?:usually )?(?:get up|wake up|go to bed|go to sleep|start|leave)\b"),
    ("sleep", r"\bhow many hours do you sleep\b|\bhow long do you sleep\b"),
    ("phone_hours", r"\bhours do you use your phone\b"),
    ("duration", r"\bhow long\b"),
    ("frequency", r"\bhow often\b"),
    ("cups", r"\bhow many cups\b"),
    ("family_count", r"\bhow many people (?:are )?in your family\b"),
    ("count", r"\bhow many\b"),
    ("person", r"\bwho(?:'s| is) your favou?rite\b|\bfavou?rite (?:singer|actor|actress|band|artist|player|athlete|youtuber)\b|"
               r"\bfunniest person\b"),
    ("people", r"\bwho do you (?:usually )?(?:hang out|go|spend|live|travel)\b|\bwho did you (?:go|meet|see)\b|"
               r"\bwho cooks\b|\bwho do you\b"),
    ("music", r"\bmusic\b|\bsongs?\b"),
    ("movie", r"\bmovies?\b|\bfilms?\b|\btv shows?\b|\bdramas?\b|\banime\b"),
    ("book", r"\bbooks?\b|\bmanga\b|\breading\b"),
    ("game", r"\bgames?\b"),
    ("instrument", r"\binstruments?\b"),
    ("sport", r"\bsports?\b"),
    ("animal", r"\banimals?\b|\bpets?\b"),
    ("color", r"\bcolou?rs?\b"),
    ("weather", r"\bweather\b"),
    ("future_job", r"\bif you could have any job\b|\bwhat did you want to be\b|\bwhat do you want to be\b"),
    ("study", r"\bwhat are you studying\b|\bfavou?rite subject\b|\bwhat do you study\b"),
    ("reason", r"^why\b"),
    ("place", r"\bwhere\b|\bbest trip\b|\bplace to visit\b|\btravel\b"),
    ("hobby", r"\bfree time\b|\bfor fun\b|\bhobb(?:y|ies)\b|\bto relax\b|\bin that season\b|\bwith your friends\b|"
              r"\bas a child\b|\bin the evening\b|\bin the morning\b|\bon weekends\b"),
    ("dream", r"\bdream\b|\bgoal\b"),
    ("buy", r"\bwhat did you buy\b|\blast thing you bought\b|\bwant to buy\b"),
    ("plan", r"\bplans?\b|\bwhat are you doing (?:this|next|tomorrow|tonight)\b|\bwhat will you do\b"),
    ("did", r"^what did you do\b|\banything interesting happen\b"),
    ("feeling", r"\bhow (?:was|is) your (?:day|weekend|week)\b|\bhow are you\b|\bhow do you feel\b|\bbusy this week\b|"
                r"\bbest part of your day\b"),
    ("yesno", r"^(?:do|does|did|are|is|have|has|can|could|was|were|will|would)\b"),
]
_SLOT_RX = [(s, re.compile(rx, re.I)) for s, rx in SLOTS]


def slot_of(question: str) -> str:
    q = " ".join(str(question or "").replace("’", "'").split())
    if not q.endswith("?"):
        return ""
    for slot, rx in _SLOT_RX:
        if rx.search(q):
            return slot
    return ""


# ---------------------------------------------------------------------------
# 答えの中身
# ---------------------------------------------------------------------------
_LEAD = re.compile(r"^(?:(?:um+|uh+|well|hmm+|oh|ah|so|yes|yeah|yep|no|nope|maybe|probably|i think|i guess|perhaps|"
                   r"definitely|of course|sure|actually|honestly|mostly|usually|hmm+)\b[,.!]?\s*)+", re.I)
_FRAME = re.compile(r"^(?:my favou?rite(?: [a-z]+)? (?:is|are|was)|it'?s|it is|it was|that'?s|they'?re|i'?d say|i would say|"
                    r"i(?:'d| would) (?:rather|choose|pick)|"
                    r"i (?:really |usually |often |sometimes |always |mostly |mainly |just |also )?(?:like|love|enjoy|prefer|"
                    r"had|ate|have|eat|drink|drank|play|played|watch|watched|read|listen to|listened to|went to|go to|"
                    r"visited|want to (?:go to|visit|travel to|be|become|try|buy)|would like to (?:go to|visit|travel to|be|try)|"
                    r"'?d like to (?:go to|visit|travel to|be|try)|'?m from|am from|live in|study|'?m studying|am studying|"
                    r"take|use|ride|bought|got|get up at|wake up at|go to bed at)|i'?m (?:a|an)(?= )|i am (?:a|an)(?= )|"
                    r"(?:at|about|around|in|on|by|with|for|to|from)\b)\s*", re.I)
_ART = re.compile(r"^(?:a|an|the|some|my|our)\s+", re.I)
NOTHING = re.compile(r"^(?:nothing(?: special| much| really)?|not much|none|no one|nobody|nowhere|nothing in particular|"
                     r"i don'?t have (?:one|any)|not really anything|no plans?|i have no plans?)\b", re.I)
BOTH = re.compile(r"^(?:both|both of them|i like both|i love both|i like them both|either|either is fine|"
                  r"either one|i can'?t choose|i can'?t decide|it depends)\b", re.I)
NEITHER = re.compile(r"^(?:neither|neither of them|none of them)\b", re.I)


def value_of(answer: str) -> str:
    """答えの中身(短い言葉。長い文や読めないときは "")。"""
    v = " ".join(str(answer or "").replace("’", "'").split()).strip()
    v = re.sub(r"[.!?…]+$", "", v).strip()
    for _ in range(3):
        before = v
        v = _LEAD.sub("", v)
        v = _FRAME.sub("", v)
        v = _ART.sub("", v)
        if v == before:
            break
    v = re.split(r"\s*(?:,|\bbecause\b|\bbut\b|\band you\b|\bhow about you\b|\bwhat about you\b)", v, maxsplit=1)[0]
    v = re.sub(r"\s+(?:too|also|a lot|very much|so much)$", "", v, flags=re.I).strip(" ,.")
    # 「I work from home」のような文は、短い答え(Oh, 〜!)にしない
    if re.match(r"(?:i|i'm|i've|i'd|i'll|we|we're|you|he|she|they)\b", v, re.I) and not re.fullmatch(r"i do|i am|i did", v, re.I):
        return ""
    return v if v and len(v.split()) <= 5 else ""


_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
        "ten": 10, "eleven": 11, "twelve": 12, "a": 1, "an": 1, "half": 0.5, "twenty": 20, "thirty": 30, "forty": 40,
        "fifty": 50, "sixty": 60, "fifteen": 15}


def number_in(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1))
    for w in re.findall(r"[a-z]+", text.lower()):
        if w in _NUM and w not in ("a", "an", "half"):
            return float(_NUM[w])
    return None


def hour_in(text: str) -> Optional[int]:
    """「At 7.」「6:30 am」「around 11 pm」の時(0〜23)。"""
    low = text.lower()
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?|o'?clock)?", low)
    if m:
        h = int(m.group(1))
    else:
        n = number_in(low)
        if n is None or n != int(n):
            return None
        h = int(n)
    if h > 24:
        return None
    if re.search(r"\bp\.?m\.?\b|\bat night\b|\bin the evening\b|\bin the afternoon\b", low) and h < 12:
        h += 12
    return h % 24


def hours_in(text: str) -> Optional[float]:
    """「About 6 hours」「30 minutes」「half an hour」→ 時間。"""
    low = text.lower()
    if re.search(r"\bhalf an hour\b", low):
        return 0.5
    if re.search(r"\b(?:an|one) hour and a half\b", low):
        return 1.5
    n = number_in(low)
    if re.search(r"\b(?:an|one) hour\b", low) and n is None:
        return 1.0
    if n is None:
        return None
    if re.search(r"\bmin(?:ute)?s?\b", low):
        return n / 60
    if re.search(r"\bhours?\b|\bhrs?\b", low) or n <= 24:
        return n
    return None


def options_of(question: str) -> Tuple[str, str]:
    q = " ".join(str(question or "").rstrip("?").split())
    m = (re.search(r"\bwhich do you (?:prefer|like better)[, ]+(?:a |an |the )?([\w' -]+?) or (?:a |an |the )?([\w' -]+)$", q, re.I)
         or re.search(r"\b(?:like|prefer|rather|are you|is it|do you)\s+(?:a |an |the )?([\w' -]+?) or (?:a |an |the )?([\w' -]+)$",
                      q, re.I)
         or re.search(r"\b([\w'-]+(?: [\w'-]+)?) or ([\w'-]+(?: [\w'-]+)?)$", q, re.I))
    return (m.group(1).strip(), m.group(2).strip()) if m else ("", "")


def _content(text: str) -> set:
    return {w for w in re.findall(r"[a-z']+", text.lower()) if w not in ("a", "an", "the", "person", "or", "to", "do", "you",
                                                                         "like", "i", "in", "with")}


def chosen_option(question: str, answer: str) -> str:
    a, b = options_of(question)
    if not a:
        return ""
    words = _content(answer)
    stems = {w.rstrip("s") for w in words}
    hit_a = bool(_content(a) & words) or bool({w.rstrip("s") for w in _content(a)} & stems)
    hit_b = bool(_content(b) & words) or bool({w.rstrip("s") for w in _content(b)} & stems)
    if hit_a and not hit_b:
        return a
    if hit_b and not hit_a:
        return b
    return ""


# ---------------------------------------------------------------------------
# 反応
# ---------------------------------------------------------------------------
T: Dict[str, Pair] = {
    "oh_x": ("Oh, {x}!", "{x}!"),
    "from_x": ("Oh, you're from {x}!", "{x} 出身なんだね!"),
    "go_x": ("Oh, {x}! That sounds like a great place to visit.", "{x}! 行ってみたくなる場所だね。"),
    "dislike_ok": ("Oh, {x}? Lots of people feel the same. That's okay!", "{x}? 苦手な人は多いよね。大丈夫!"),
    "nothing": ("That's okay!", "大丈夫だよ!"),
    "nothing_plan": ("A free day sounds relaxing!", "予定のない日も、のんびりできていいね!"),
    "nothing_did": ("That's okay! Resting is important, too.", "大丈夫! 休むのも大切だよ。"),
    "nothing_buy": ("Saving money is smart!", "節約するのはかしこいね!"),
    "both": ("Both! Good answer.", "両方! いい答えだね。"),
    "neither": ("Neither? That's okay!", "どっちでもないんだね? 大丈夫!"),
    "choice": ("{x}! Good choice.", "{x}! いいね。"),
    "rather": ("Good choice!", "いいね!"),          # 理由は次の質問(Why's that?)で聞く
    "early": ("Wow, that's early! You must be a morning person.", "わあ、早いね! 朝型なんだね。"),
    "good_time": ("That's a good time to get up.", "ちょうどいい時間だね。"),
    "late_up": ("Oh, you can sleep in a little! Nice.", "少しゆっくり寝られるんだね! いいね。"),
    "bed_early": ("That's early! Good for you.", "早いね! えらい。"),
    "bed_ok": ("That's a good time to go to bed.", "ちょうどいい時間だね。"),
    "bed_late": ("That's late! Make sure you get enough sleep.", "遅いね! ちゃんと寝てね。"),
    "time_ok": ("I see. Thanks for telling me!", "なるほど。教えてくれてありがとう!"),
    "sleep_short": ("That's not much sleep! Try to rest a little more.", "少し短いね! もう少し休めるといいね。"),
    "sleep_ok": ("That's a healthy amount of sleep.", "ちょうどいい睡眠時間だね。"),
    "sleep_long": ("Wow, you sleep well! That's great.", "わあ、よく寝てるね! いいことだよ。"),
    "near": ("That's close! Lucky you.", "近いね! いいなあ。"),
    "medium": ("That's not too bad.", "まあまあだね。"),
    "far": ("That's a long way! You must be tired.", "遠いね! 疲れるでしょう。"),
    "phone_lot": ("That's a lot! Don't forget to rest your eyes.", "けっこう長いね! 目を休めるのを忘れないでね。"),
    "phone_ok": ("That's not too much. Nice!", "それほど長くないね。いいね!"),
    "every_day": ("Every day? Wow, that's great!", "毎日? わあ、すごいね!"),
    "often": ("That's a good habit!", "いい習慣だね!"),
    "sometimes": ("Sometimes is good, too.", "ときどきもいいよね。"),
    "never": ("Never? That's okay!", "一度も? 大丈夫だよ!"),
    "coffee_lot": ("That's a lot of coffee! You must love it.", "コーヒーをたくさん飲むんだね! 大好きなんだね。"),
    "coffee_ok": ("That sounds just right.", "ちょうどいいね。"),
    "coffee_none": ("No coffee? Maybe you're a tea person!", "コーヒーは飲まないんだ? 紅茶派かな!"),
    "family_small": ("A small family can be very close.", "少人数の家族は、仲がいいことが多いよね。"),
    "family_big": ("Wow, a big family! It must be lively.", "わあ、大家族! にぎやかだろうね。"),
    "family_ok": ("That's a nice family size.", "いい人数の家族だね。"),
    "count_ok": ("Oh, {x}! I see.", "{x} なんだね! なるほど。"),
    "person_x": ("Oh, {x}! I'd like to hear more about them.", "{x}! もっと教えてほしいな。"),
    "music_x": ("Oh, {x}! That sounds nice.", "{x}! いいね。"),
    "thing_x": ("Oh, {x}! That sounds fun.", "{x}! 楽しそうだね。"),
    "study_x": ("Oh, {x}! That sounds interesting.", "{x}! おもしろそうだね。"),
    "reason_ok": ("That's a great reason!", "すてきな理由だね!"),
    "dream_ok": ("That's a wonderful dream! I'm sure you can do it.", "すてきな夢だね! きっとかなうよ。"),
    "job_x": ("Oh, you'd like to be a {x}! That's a great dream.", "{x} になりたいんだね! すてきな夢だね。"),
    "famous_x": ("Oh, {x}! I'd love to try it someday.", "{x}! いつか味わってみたいな。"),
    "maybe": ("Maybe? That's okay!", "たぶん? それで大丈夫!"),
    "kind_of": ("I see, a little bit!", "なるほど、ちょっとだけね!"),
    "depends": ("That makes sense. It depends on the day, right?", "なるほど。その日によるよね?"),
    "same_navi": ("Me too!", "わたしも!"),
    "pet_x": ("Oh, you have a {x}!", "{x}を飼ってるんだね!"),
    "age_x": ("Oh, {x}! Thanks for telling me.", "{x} 歳なんだね! 教えてくれてありがとう。"),
    "bday_x": ("Oh, your birthday is {x}! I'll remember that.", "誕生日は {x} なんだね! 覚えておくね。"),
    "buy": ("Ooh, nice! Shopping is fun.", "いいね! 買い物は楽しいよね。"),
    "choice_ja": ("{x}! Good choice.", "{x}! いいね。"),
}
FOLLOW: Dict[str, Pair] = {
    "place_go": ("What would you like to do there?", "そこで何をしたい?"),
    "food_fav": ("How often do you eat it?", "どれくらいよく食べるの?"),
    "food_eat": ("Did you make it yourself?", "自分で作ったの?"),
    "hobby": ("How often do you do that?", "どれくらいの頻度でするの?"),
    "sport_watch": ("Do you have a favorite team?", "好きなチームはある?"),
    "animal": ("Have you ever seen one up close?", "近くで見たことはある?"),
    "movie": ("How many times have you seen it?", "何回見たの?"),
    "book": ("What's it about?", "どんな話なの?"),
    "game": ("How long have you played it?", "どれくらい遊んでるの?"),
    "person": ("What's your favorite song by them?", "その人のいちばん好きな曲は?"),
    "color": ("Do you have a lot of things in that color?", "その色のものをたくさん持ってる?"),
    "dream": ("What's the first step?", "最初の一歩は何?"),
    "famous": ("Do you like it too?", "あなたも好き?"),
    "wake": ("What do you do first in the morning?", "朝いちばんに何をする?"),
    "why": ("Why's that?", "どうして?"),
    "future_job": ("What made you want to do that?", "どうしてそれをしたいと思ったの?"),
    "pet_name": ("What's its name?", "名前は何ていうの?"),
    "buy": ("Where did you buy it?", "どこで買ったの?"),
}
SLOT_TOPIC_FOLLOW = {"travel": "place_go"}


def _disp(kind: str, alias: str, raw_value: str) -> str:
    """表示する名前(場所や作品は大文字で、それ以外は小文字)。"""
    if kind in ("place", "movie", "book", "game") or (raw_value[:1].isupper() and kind in ("person", "music")):
        return " ".join(w if w.isupper() else w[:1].upper() + w[1:] for w in alias.split())
    return alias


def _plain(v: str) -> str:
    """文の始めの大文字だけを小文字に(Food → food・Reading → reading。Osaka・Harry Potter・TV はそのまま)。"""
    words = v.split()
    if words and words[0][:1].isupper() and not words[0].isupper() and words[0].lower() in lt.GLOSSARY \
            and not any(w[:1].isupper() for w in words[1:]):
        return v[:1].lower() + v[1:]
    return v


def _fill(pair: Pair, **kw: str) -> Pair:
    en, ja = pair
    for k, v in kw.items():
        en = en.replace("{" + k + "}", v)
        ja = ja.replace("{" + k + "}", v)
    return en, ja


def _known(kind: str, answer: str) -> Optional[Tuple[str, lk.Item]]:
    """答えの中で知っているもの (見つかった名前, 表の項目)。"""
    it = lk.lookup(kind, answer)
    if not it:
        return None
    return lk.found_name(kind, answer) or it[0].split("|")[0], it


def _known_reply(kind: str, answer: str, value: str, lead: Optional[Pair] = None) -> Optional[List[Pair]]:
    """[「Oh, sushi!」, ひとこと]。人の答え(my friends)は your friends にする。"""
    hit = _known(kind, answer)
    if not hit:
        return None
    alias, (_names, ja, en_c, ja_c) = hit
    name = _disp(kind, alias, value or alias)
    if name.lower().startswith("my "):
        name = "your " + name[3:]
    en_head = (lead or T["oh_x"])[0].replace("{x}", name)
    ja_head = (lead or T["oh_x"])[1].replace("{x}", ja)
    return [(en_head, ja_head), (en_c, ja_c)]


def react(question: str, answer: str, month: Optional[int] = None,
          rng: Optional[random.Random] = None) -> Optional[Dict[str, object]]:
    """答えへの反応 {react: [(en, ja)…], q: (en, ja) か None, slot, known}。わからなければ None。"""
    rng = rng or random.Random(0)
    slot = slot_of(question)
    a = " ".join(str(answer or "").replace("’", "'").split())
    if not slot or not a or "?" in a and len(a.split()) > 2:
        return None
    low = a.lower().strip(" .!")
    value = value_of(a)
    if re.fullmatch(r"[\d:.,]+", value) and slot not in ("age", "time", "sleep", "duration", "phone_hours", "frequency",
                                                           "number", "count", "birthday", "price", "year"):
        value = ""                                  # 「6」は食べ物や場所の答えにならない
    short = len(a.split()) <= 6
    out: Dict[str, object] = {"react": [], "q": None, "slot": slot, "known": False}

    def done(reacts: List[Pair], q: Optional[Pair] = None, known: bool = False) -> Dict[str, object]:
        out["react"], out["q"], out["known"] = reacts, q, known
        return out

    # どの形の質問にも: なし・両方・たぶん
    if NOTHING.match(low):
        key = {"plan": "nothing_plan", "did": "nothing_did", "buy": "nothing_buy"}.get(slot, "nothing")
        return done([T[key]])
    if slot in ("choice", "rather", "yesno") and BOTH.match(low):
        return done([T["depends"] if "depend" in low else T["both"]])
    if slot in ("choice", "rather") and NEITHER.match(low):
        return done([T["neither"]])
    if re.fullmatch(r"(?:maybe|perhaps|possibly|i guess so|probably)[.!]*", low):
        return done([T["maybe"]])
    if re.fullmatch(r"(?:kind of|sort of|a little|a bit|a little bit)[.!]*", low):
        return done([T["kind_of"]])
    if re.fullmatch(r"it depends[.!]*", low):
        return done([T["depends"]])

    if slot == "rather":
        return done([T["rather"]], FOLLOW["why"] if "because" not in low else None) if short else None
    if slot == "choice":
        pick = chosen_option(question, a)
        if not pick:
            return None
        shown = value or pick
        hit = lk.lookup_any(a) or lk.lookup_any(pick)
        en_x = shown[:1].upper() + shown[1:]
        reacts = [(T["choice"][0].replace("{x}", en_x), T["choice"][1].replace("{x}", hit[1][1] if hit else f"「{en_x}」"))]
        if hit:
            reacts.append((hit[1][2], hit[1][3]))
        return done(reacts, None if "because" in low else FOLLOW["why"], known=bool(hit))
    if slot == "pets":
        hit = _known("animal", a)
        if hit and not re.match(r"^(?:no|nope|i don'?t)\b", low):
            alias, it = hit
            noun = re.sub(r"s$", "", alias) if alias.endswith("s") and alias not in ("bus",) else alias
            return done([(T["pet_x"][0].replace("{x}", noun), T["pet_x"][1].replace("{x}", it[1])), (it[2], it[3])],
                        FOLLOW["pet_name"], known=True)
        return None
    if slot == "age":
        n = number_in(low)
        return done([_fill(T["age_x"], x=str(int(n)))]) if n and 3 <= n <= 110 else None
    if slot == "birthday":
        m = re.search(r"\b((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}(?:st|nd|rd|th)?|"
                      r"\d{1,2}(?:st|nd|rd|th)? (?:of )?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)\b", a, re.I)
        return done([_fill(T["bday_x"], x=m.group(1))]) if m else None
    if slot == "buy":
        return done([T["buy"]], FOLLOW["buy"]) if value and short else None
    if slot == "dislike":
        if not value:
            return None
        hit = _known("food", a)
        x = hit[0] if hit else value
        en = _fill(T["dislike_ok"], x=x)[0]
        ja = _fill(T["dislike_ok"], x=hit[1][1] if hit else (lk.lookup_ja(x) or x))[1]   # 日本語は日本語の名前で(納豆?)
        return done([(en, ja)], known=bool(hit))
    if slot in ("food", "drink", "famous"):
        kr = _known_reply("food", a, value)
        if kr:
            if slot == "famous":
                return done(kr[:1] + [kr[1]], FOLLOW["famous"], known=True)
            fq = FOLLOW["food_fav"] if re.search(r"favou?rite", question, re.I) else None
            return done(kr, fq, known=True)
        if value and short:
            return done([_fill(T["famous_x"] if slot == "famous" else T["oh_x"], x=value)])
        return None
    if slot == "place":
        hit = _known("place", a)
        if hit:
            alias, it = hit
            name = _disp("place", alias, alias)
            if re.search(r"\bwhere are you from\b|\bhometown\b", question, re.I):
                head = (f"Oh, you're from {name}!", f"{it[1]}出身なんだね!")
                return done([head, (it[2], it[3])], known=True)
            q = FOLLOW["place_go"] if re.search(r"\b(?:like to|want to) (?:travel|go|visit)\b|\bsomeday\b", question, re.I) else None
            return done([(f"Oh, {name}!", f"{it[1]}!"), (it[2], it[3])], q, known=True)
        if value and short and value[:1].isupper():
            return done([_fill(T["go_x"], x=value)])
        return None
    if slot in ("season", "color", "animal", "music", "movie", "book", "game", "sport", "instrument", "transport", "people",
                "hobby"):
        kind = {"season": "season", "color": "color", "animal": "animal", "music": "music", "movie": "movie", "book": "book",
                "game": "game", "sport": "sport", "instrument": "instrument", "transport": "transport",
                "people": "people", "hobby": "hobby"}[slot]
        kr = _known_reply(kind, a, value)
        if not kr and kind in ("hobby", "movie", "book", "game"):
            for k2 in ("hobby", "sport", "game", "book", "movie", "music", "food", "instrument"):
                kr = _known_reply(k2, a, value)
                if kr:
                    break
        fq = {"animal": FOLLOW["animal"], "movie": FOLLOW["movie"], "book": FOLLOW["book"], "game": FOLLOW["game"],
              "color": FOLLOW["color"], "hobby": FOLLOW["hobby"]}.get(kind)
        if slot == "sport" and re.search(r"\bwatch\b", question, re.I):
            fq = FOLLOW["sport_watch"]
        if slot in ("season", "transport", "people"):
            fq = None
        if kr:
            return done(kr, fq, known=True)
        if value and short and slot not in ("people", "transport"):
            tpl = T["music_x"] if slot == "music" else T["thing_x"]
            return done([_fill(tpl, x=value if slot in ("music", "movie", "book", "game") else _plain(value))],
                        fq if slot in ("movie", "book", "game") else None)
        return None
    if slot == "person":
        if value and short:
            name = value if value[:1].isupper() else value.title()
            return done([_fill(T["person_x"], x=name)], FOLLOW["person"] if re.search(r"singer|band|artist", question, re.I)
                        else None)
        return None
    if slot == "time":
        h = hour_in(a)
        if h is None:
            return None
        if re.search(r"\b(?:bed|sleep)\b", question, re.I):
            if 7 <= h <= 12 and not re.search(r"\ba\.?m\.?\b|\bin the morning\b", low):
                h = (h + 12) % 24
            key = ("bed_late" if h < 5 else "bed_ok" if h >= 22 else "bed_early" if h >= 18 else "time_ok")
            return done([T[key]])
        if re.search(r"\b(?:get up|wake up)\b", question, re.I):
            key = "early" if 3 <= h <= 5 else "good_time" if 6 <= h <= 8 else "late_up"
            return done([T[key]], FOLLOW["wake"])
        return done([T["time_ok"]])
    if slot in ("sleep", "duration", "phone_hours"):
        hrs = hours_in(a)
        if hrs is None:
            return None
        if slot == "sleep":
            return done([T["sleep_short" if hrs < 6 else "sleep_ok" if hrs <= 8.5 else "sleep_long"]])
        if slot == "phone_hours":
            return done([T["phone_lot" if hrs >= 5 else "phone_ok"]])
        return done([T["near" if hrs <= 0.34 else "medium" if hrs <= 1 else "far"]])
    if slot == "frequency":
        if re.search(r"\bevery ?day\b|\bdaily\b|\bevery morning\b|\bevery night\b|\balways\b", low):
            return done([T["every_day"]])
        if re.search(r"\bnever\b|\bnot at all\b|\bdon'?t\b", low):
            return done([T["never"]])
        if re.search(r"\bsometimes\b|\bonce\b|\bnot (?:so |very )?often\b|\brarely\b|\bonce in a while\b|\ba month\b", low):
            return done([T["sometimes"]])
        if re.search(r"\b(?:twice|three times|four times|\d+ times|often|a lot|on weekends|every week|a week)\b", low):
            return done([T["often"]])
        return None
    if slot in ("cups", "family_count", "count"):
        n = number_in(low)
        if n is None:
            if slot == "cups" and re.search(r"\bnone\b|\bno\b|\bdon'?t\b|\bzero\b", low):
                return done([T["coffee_none"]])
            return None
        if slot == "cups":
            return done([T["coffee_none" if n == 0 else "coffee_lot" if n >= 4 else "coffee_ok"]])
        if slot == "family_count":
            return done([T["family_small" if n <= 2 else "family_big" if n >= 6 else "family_ok"]])
        return done([_fill(T["count_ok"], x=value or str(int(n)))])
    if slot == "reason":
        kr = _known_reply("reason", a, value)
        if kr:
            return done(kr[1:], known=True)
        return done([T["reason_ok"]]) if len(a.split()) >= 2 else None
    if slot == "future_job":
        hit = _known("future_job", a)
        if hit:
            alias, it = hit
            return done([_fill(T["job_x"], x=alias), (it[2], it[3])], FOLLOW["future_job"], known=True)
        return None
    if slot == "study":
        if value and short:
            x = value if re.match(r"^(?:English|Japanese|Chinese|Korean|French|Spanish|German|Italian)\b", value) \
                else value.lower()
            return done([_fill(T["study_x"], x=x)])
        return None
    if slot == "dream":
        if len(a.split()) >= 2:
            return done([T["dream_ok"]], FOLLOW["dream"])
        return None
    if slot == "weather":
        for w in ("sunny", "rainy", "raining", "cloudy", "snowy", "snowing", "windy", "hot", "cold", "humid"):
            if re.search(r"\b" + w + r"\b", low):
                return done([lt.WEATHER[w]])
        return None
    if slot == "feeling":
        word = re.sub(r"^(?:very|so|really|pretty|quite|a little|a bit|kind of)\s+", "", low)
        if re.fullmatch(r"(?:not (?:so |very |too |that )?(?:good|great|well)|bad|terrible|awful|tough|hard)[.!]*", word):
            return done([lt.NOT_FEELING_GOOD])
        word = word.strip(".! ")
        if word in lt.FEELINGS_PAIRS and len(low.split()) <= 3:
            return done([lt.FEELINGS_PAIRS[word]])
        if word in lk.ADJ and len(low.split()) <= 3:
            return done([lk.ADJ[word][1]])
        return None
    if slot == "opinion":
        m = re.search(r"\b(?:it'?s|it is|they'?re|they are|it was)\s+(?:so |very |really |pretty |quite )?([a-z]+)\b", low)
        if m and m.group(1) in lk.ADJ:
            return done([lk.ADJ[m.group(1)][1]])
        return None
    return None


# ---------------------------------------------------------------------------
# 話してくれたこと(同じことを聞かない)
# ---------------------------------------------------------------------------
# (印, 発言の形, その日だけ)
COVER_RULES: List[Tuple[str, str, bool]] = [
    ("wake_time", r"\b(?:get|got|wake|woke) up (?:at|around|about|before|after)\b|\bget up early\b|\bwake up early\b", False),
    ("bed_time", r"\bgo to (?:bed|sleep) (?:at|around|about|before|after)\b", False),
    ("morning_person", r"\bmorning person\b|\bnight (?:person|owl)\b|\bearly bird\b", False),
    ("morning", r"\bin the morning\b|\bevery morning\b", False),
    ("evening", r"\bin the evening\b|\bevery evening\b|\bafter (?:work|dinner)\b", False),
    ("work_or_study", r"\bi(?:'m| am) (?:a |an )[\w -]*?\b(?:" + "|".join(lt.JOBS) + r")\b|\bi work\b|\bi(?:'m| am) "
                      r"(?:retired|a student)\b|\bmy job\b|\bi study\b|\bmy company\b|\bat work\b|\b(?:after|before) work\b|"
                      r"\bmy (?:boss|manager|coworkers?|co-workers?|colleagues?|office|workplace)\b|"
                      r"\b(?:go|goes|went|going|get|got|come|came|drive|drove|walk|walked) (?:home )?(?:to|from) work\b|"
                      r"\bat school\b|\bmy (?:classmates?|university|college)\b", False),
    ("work_start", r"\b(?:start|begin) work(?:ing)? at\b", False),
    ("commute", r"\b(?:go|get|commute) to (?:work|school|the office) by\b|\bby (?:train|bus|car|bike|bicycle|subway)\b|"
                r"\bwork from home\b|\bi (?:walk|drive|bike) to (?:work|school)\b", False),
    ("exercise", r"\b(?:jogging|go jogging|go running|i run|work out|working out|go to the gym|do yoga|exercise)\b", False),
    ("sleep_hours", r"\bsleep (?:for )?(?:about |around )?\d+ hours\b", False),
    ("reading", r"\bi(?:'m| am) reading\b|\bi (?:like|love|enjoy) reading\b|\bi read (?:a lot|every|books)\b", False),
    ("manga", r"\bmanga\b", False),
    ("cooking", r"\bi (?:cook|like cooking|love cooking|enjoy cooking)\b|\blearning to cook\b|\bi can cook\b", False),
    ("pets", r"\bmy (?:dog|cat|rabbit|hamster|bird|parrot|pet)s?\b|\bi have (?:a |an |two |three |\d+ )?(?:dogs?|cats?|rabbits?|"
             r"hamsters?|birds?|pets?|fish)\b|\bno pets\b", False),
    ("siblings", r"\bmy (?:older |younger |little |big )?(?:brother|sister)s?\b|\bi have (?:a |an |one |two |three |\d+ )?"
                 r"(?:older |younger |little |big )?(?:brothers?|sisters?)\b|\bonly child\b", False),
    ("hometown", r"\bi(?:'m| am) from\b|\bi grew up in\b|\bmy hometown\b", False),
    ("lives_in", r"\bi live in\b", False),
    ("music", r"\bi (?:like|love|enjoy|listen to|often listen to)[\w ]*\b(?:music|songs|j-pop|k-pop|rock|jazz|pop|classical)\b|"
              r"\bmy favou?rite (?:singer|band|song|artist)\b", False),
    ("singer", r"\bmy favou?rite (?:singer|band|artist)\b", False),
    ("instrument", r"\bi (?:can |also |often |usually )?play (?:the )?(?:piano|guitar|drums|violin|bass|flute|ukulele|trumpet|"
                   r"saxophone|sax)\b", False),
    ("sports", r"\bi (?:can |also |often |usually )?play (?:soccer|baseball|tennis|basketball|volleyball|golf|badminton|rugby|"
               r"table tennis|ping pong)\b", False),
    ("games", r"\b(?:video games?|play games|gaming|minecraft|pokemon|mario|zelda|splatoon|fortnite)\b", False),
    ("travel_wish", r"\b(?:want to|would like to|'d like to|hope to|dream is to) (?:go|travel|visit)\b", False),
    ("weekend_plan", r"\bthis weekend\b", True),
    ("today_plan", r"\btoday i(?:'m| am) going to\b|\bi(?:'m| am) going to [\w ]+ today\b", True),
    ("day", r"\b(?:my day|today) (?:was|has been)\b|\bi had a (?:good|great|bad|long|busy|tough|nice|fun|hard) day\b", True),
    ("weather", r"\bit(?:'s| is) (?:so |very |really )?(?:raining|snowing|sunny|cloudy|hot|cold|windy|humid)\b", True),
    ("dinner", r"\bfor dinner\b", True),
    ("coffee", r"\b(?:coffee|tea)\b", False),
    ("cafe", r"\bcafe\b|\bcoffee shop\b", False),
    ("english_reason", r"\b(?:learn|study|learning|studying) english (?:for|because)\b|\bi need english\b|"
                       r"\benglish for (?:my )?(?:job|work|travel)\b", False),
    ("english_practice", r"\bi practice english\b|\bi (?:study|learn) english (?:by|with)\b", False),
    ("free_time", r"\bin my free time\b|\bmy hobb(?:y|ies)\b", False),
    ("favorite_food", r"\bmy favou?rite food\b", False),
    ("sweets", r"\b(?:sweets|chocolate|cake|ice cream|dessert)\b", False),
    ("anime", r"\banime\b", False),
    ("shopping", r"\b(?:went shopping|go shopping|i like shopping|i love shopping)\b", False),
    ("karaoke", r"\bkaraoke\b", False),
    ("walking", r"\bi (?:like|love|enjoy) walking\b|\bi walk (?:a lot|every)\b|\bgo for (?:a )?walks?\b", False),
    ("camping", r"\bcamping\b", False),
    ("hot_spring", r"\bhot springs?\b|\bonsen\b", False),
    ("olympics", r"\bolympics\b", False),
    ("drive", r"\bi (?:can|can't|cannot) drive\b|\bi drive\b|\bmy car\b|\bdriver'?s license\b", False),
]
_COVER_RX = [(k, re.compile(rx, re.I), daily) for k, rx, daily in COVER_RULES]
QUESTION_KEYS: Dict[str, str] = {
    "What time do you usually get up?": "wake_time", "Are you a morning person or a night person?": "morning_person",
    "What do you do in the morning?": "morning", "What do you usually do in the evening?": "evening",
    "Are you working or studying now?": "work_or_study", "What time do you usually start work?": "work_start",
    "How do you get to work or school?": "commute", "How long does it take?": "commute", "Do you exercise?": "exercise",
    "How many hours do you sleep?": "sleep_hours", "Do you like reading?": "reading", "Do you read manga?": "manga",
    "Do you like cooking?": "cooking", "Do you have any pets?": "pets", "Do you have any brothers or sisters?": "siblings",
    "Where are you from?": "hometown", "What kind of music do you listen to?": "music", "Who's your favorite singer?": "singer",
    "Do you play any instruments?": "instrument", "Do you play any sports?": "sports", "Do you play video games?": "games",
    "Where would you like to travel someday?": "travel_wish", "What are you doing this weekend?": "weekend_plan",
    "What are your plans for today?": "today_plan", "How was your day?": "day", "How's the weather today?": "weather",
    "What did you have for dinner yesterday?": "dinner", "Do you like coffee or tea?": "coffee",
    "How many cups of coffee do you drink a day?": "coffee", "Do you have a favorite cafe?": "cafe",
    "Why are you learning English?": "english_reason", "How do you practice English?": "english_practice",
    "What do you like to do in your free time?": "free_time", "What's your favorite food?": "favorite_food",
    "Do you like sweets?": "sweets", "Do you like shopping?": "shopping", "Do you like karaoke?": "karaoke",
    "Do you like walking?": "walking", "Have you ever gone camping?": "camping", "Have you ever been to a hot spring?": "hot_spring",
    "Do you like the Olympics?": "olympics", "Can you drive?": "drive", "Do you like living there?": "lives_in",
}


def covered_keys(text: str) -> List[Tuple[str, bool]]:
    """発言で話してくれたことの印 [(印, その日だけ)]。"""
    t = " ".join(str(text or "").replace("’", "'").split())
    return [(k, daily) for k, rx, daily in _COVER_RX if rx.search(t)]


def sentences_with_ja() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for en, ja in list(T.values()) + list(FOLLOW.values()):
        if "{" not in en:
            out.setdefault(en, ja)
    return out


def templates_with_ja() -> List[Pair]:
    return [p for p in T.values() if "{" in p[0]] + [("Oh, you're from {x}!", "{x} 出身なんだね!")]


def english_lines() -> List[str]:
    out = [en for en, _ in list(T.values()) + list(FOLLOW.values())]
    return [en.replace("{x}", "sushi") for en in out]
