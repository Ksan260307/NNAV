"""ローカル版の「言葉の知識」: 動詞の形・複数形・反対の言葉・似た言葉・発音・例文・言葉の違い・勉強のコツ。

会話(「What's the past tense of go?」)と質問箱(「go の過去形は?」)の両方から使う。
答えは (英語, 日本語) で返す。知らない言葉は None(ほかの答え方にまかせる)。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from . import local_talk as lt

Pair = Tuple[str, str]

# ---------------------------------------------------------------------------
# 不規則動詞(元の形 → 過去形, 過去分詞, 意味)
# ---------------------------------------------------------------------------
_VERBS_TEXT = (
    "be=was/were,been,〜である|become=became,become,〜になる|begin=began,begun,始める|bite=bit,bitten,かむ|"
    "blow=blew,blown,吹く|break=broke,broken,壊す|bring=brought,brought,持ってくる|build=built,built,建てる|"
    "buy=bought,bought,買う|catch=caught,caught,つかまえる|choose=chose,chosen,選ぶ|come=came,come,来る|"
    "cost=cost,cost,(費用が)かかる|cut=cut,cut,切る|dig=dug,dug,掘る|do=did,done,する|draw=drew,drawn,描く|"
    "dream=dreamed/dreamt,dreamed/dreamt,夢を見る|drink=drank,drunk,飲む|drive=drove,driven,運転する|eat=ate,eaten,食べる|"
    "fall=fell,fallen,落ちる|feed=fed,fed,えさをやる|feel=felt,felt,感じる|fight=fought,fought,けんかする|"
    "find=found,found,見つける|fly=flew,flown,飛ぶ|forget=forgot,forgotten,忘れる|forgive=forgave,forgiven,許す|"
    "freeze=froze,frozen,凍る|get=got,got/gotten,手に入れる|give=gave,given,あげる|go=went,gone,行く|grow=grew,grown,育つ|"
    "hang=hung,hung,かける|have=had,had,持っている|hear=heard,heard,聞こえる|hide=hid,hidden,隠れる|hit=hit,hit,打つ|"
    "hold=held,held,持つ|hurt=hurt,hurt,痛める|keep=kept,kept,保つ|know=knew,known,知っている|lay=laid,laid,置く|"
    "lead=led,led,導く|learn=learned/learnt,learned/learnt,学ぶ|leave=left,left,出発する・残す|lend=lent,lent,貸す|"
    "let=let,let,〜させる|lie=lay,lain,横になる|lose=lost,lost,なくす・負ける|make=made,made,作る|mean=meant,meant,意味する|"
    "meet=met,met,会う|pay=paid,paid,払う|put=put,put,置く|quit=quit,quit,やめる|read=read,read,読む|ride=rode,ridden,乗る|"
    "ring=rang,rung,鳴る|rise=rose,risen,のぼる|run=ran,run,走る|say=said,said,言う|see=saw,seen,見る|sell=sold,sold,売る|"
    "send=sent,sent,送る|set=set,set,置く・設定する|shake=shook,shaken,振る|shine=shone,shone,輝く|shoot=shot,shot,撃つ|"
    "show=showed,shown,見せる|shut=shut,shut,閉める|sing=sang,sung,歌う|sink=sank,sunk,沈む|sit=sat,sat,すわる|"
    "sleep=slept,slept,眠る|speak=spoke,spoken,話す|spend=spent,spent,過ごす・使う|stand=stood,stood,立つ|"
    "steal=stole,stolen,盗む|stick=stuck,stuck,くっつく|swim=swam,swum,泳ぐ|take=took,taken,取る|teach=taught,taught,教える|"
    "tear=tore,torn,破る|tell=told,told,伝える|think=thought,thought,思う|throw=threw,thrown,投げる|"
    "understand=understood,understood,わかる|wake=woke,woken,目を覚ます|wear=wore,worn,着ている|win=won,won,勝つ|"
    "write=wrote,written,書く|bend=bent,bent,曲げる|bet=bet,bet,賭ける|bleed=bled,bled,出血する|breed=bred,bred,育てる|"
    "burn=burned/burnt,burned/burnt,燃やす|deal=dealt,dealt,扱う|forbid=forbade,forbidden,禁じる|"
    "lean=leaned/leant,leaned/leant,もたれる|light=lit,lit,火をつける|prove=proved,proven,証明する|"
    "seek=sought,sought,さがす|sew=sewed,sewn,縫う|smell=smelled/smelt,smelled/smelt,におう|"
    "spell=spelled/spelt,spelled/spelt,つづる|spin=spun,spun,回る|split=split,split,分ける|spread=spread,spread,広げる|"
    "spring=sprang,sprung,跳ぶ|sting=stung,stung,刺す|strike=struck,struck,打つ|swear=swore,sworn,誓う|"
    "sweep=swept,swept,掃く|swing=swung,swung,揺れる|weep=wept,wept,泣く|wind=wound,wound,巻く|"
    "overcome=overcame,overcome,乗りこえる|withdraw=withdrew,withdrawn,引き出す|upset=upset,upset,動揺させる|"
    "feed=fed,fed,えさをやる|beat=beat,beaten,打ち負かす"
)
IRREGULAR_VERBS: Dict[str, Tuple[str, str, str]] = {}
for _item in _VERBS_TEXT.split("|"):
    _base, _rest = _item.split("=", 1)
    _past, _pp, _ja = _rest.split(",", 2)
    IRREGULAR_VERBS[_base] = (_past.replace("/", " / "), _pp.replace("/", " / "), _ja)
# 過去形・過去分詞 → 元の形
PAST_TO_BASE: Dict[str, str] = {}
for _b, (_p, _pp, _j) in IRREGULAR_VERBS.items():
    for _f in (_p.split(" / ") + _pp.split(" / ")):
        PAST_TO_BASE.setdefault(_f.strip(), _b)

_VOWEL = "aeiou"
# 最後の子音字を重ねる短い動詞(stop → stopped)
_DOUBLE = {"stop", "plan", "shop", "drop", "hug", "jog", "chat", "skip", "step", "rob", "beg", "nod", "ship", "trip",
           "clap", "grab", "hop", "jam", "nap", "pat", "rub", "slip", "tap", "wrap", "admit", "prefer", "refer", "regret",
           "commit", "control", "occur", "permit"}


PAST_EXAMPLES: Dict[str, List[Pair]] = {
    "go": [("I went to Kyoto last week.", "先週、京都に行きました。")],
    "eat": [("I ate ramen for lunch.", "お昼にラーメンを食べました。")],
    "see": [("I saw a movie yesterday.", "きのう映画を見ました。")],
    "buy": [("I bought new shoes.", "新しい靴を買いました。")],
    "have": [("I had a great time.", "とても楽しく過ごしました。")],
    "make": [("I made curry last night.", "ゆうべカレーを作りました。")],
    "take": [("I took a lot of photos.", "写真をたくさん撮りました。")],
    "get": [("I got up at seven.", "7 時に起きました。")],
    "come": [("My friend came to my house.", "友だちが家に来ました。")],
    "drink": [("I drank too much coffee.", "コーヒーを飲みすぎました。")],
    "write": [("I wrote a letter to my friend.", "友だちに手紙を書きました。")],
    "read": [("I read a good book.", "いい本を読みました。")],
    "sleep": [("I slept well last night.", "ゆうべはよく眠れました。")],
    "meet": [("I met an old friend.", "昔の友だちに会いました。")],
    "think": [("I thought about it a lot.", "それについてたくさん考えました。")],
    "play": [("I played tennis with my friend.", "友だちとテニスをしました。")],
    "study": [("I studied English for an hour.", "1 時間英語を勉強しました。")],
    "watch": [("I watched TV after dinner.", "夕食のあとテレビを見ました。")],
}


def regular_past(verb: str) -> str:
    v = verb.lower()
    if v.endswith("e"):
        return v + "d"
    if v.endswith("y") and len(v) > 1 and v[-2] not in _VOWEL:
        return v[:-1] + "ied"
    if v in _DOUBLE:
        return v + v[-1] + "ed"
    return v + "ed"


def verb_forms(verb: str) -> Optional[Tuple[str, str, str, bool]]:
    """(元の形, 過去形, 過去分詞, 不規則か)。英語の動詞らしくなければ None。"""
    v = str(verb or "").lower().strip(" '\"?.!")
    if v.startswith("to "):
        v = v[3:]
    if not re.fullmatch(r"[a-z]{2,15}", v):
        return None
    if v in PAST_TO_BASE and v not in IRREGULAR_VERBS:
        v = PAST_TO_BASE[v]
    if v in IRREGULAR_VERBS:
        p, pp, _ja = IRREGULAR_VERBS[v]
        return v, p, pp, True
    if v not in lt.GLOSSARY and v not in EXAMPLES and v not in PAST_EXAMPLES:
        return None                       # 知らない言葉(つづりの間違いかも)は答えない
    p = regular_past(v)
    return v, p, p, False


def ing_form(verb: str) -> str:
    v = verb.lower()
    if v.endswith("ie"):
        return v[:-2] + "ying"
    if v.endswith("e") and not v.endswith(("ee", "ye", "oe")) and v not in ("be",):
        return v[:-1] + "ing"
    if v in _DOUBLE or v in ("run", "swim", "sit", "get", "put", "cut", "begin", "win", "hit", "set", "shut", "dig", "forget"):
        return v + v[-1] + "ing"
    return v + "ing"


def third_person(verb: str) -> str:
    v = verb.lower()
    special = {"have": "has", "be": "is", "do": "does", "go": "goes"}
    if v in special:
        return special[v]
    if v.endswith(("s", "sh", "ch", "x", "z", "o")):
        return v + "es"
    if v.endswith("y") and len(v) > 1 and v[-2] not in _VOWEL:
        return v[:-1] + "ies"
    return v + "s"


# ---------------------------------------------------------------------------
# 複数形
# ---------------------------------------------------------------------------
IRREGULAR_PLURALS: Dict[str, Tuple[str, str]] = {
    "child": ("children", "子ども"), "man": ("men", "男の人"), "woman": ("women", "女の人"), "person": ("people", "人"),
    "foot": ("feet", "足"), "tooth": ("teeth", "歯"), "mouse": ("mice", "ネズミ"), "goose": ("geese", "ガチョウ"),
    "ox": ("oxen", "雄牛"), "fish": ("fish", "魚"), "sheep": ("sheep", "羊"), "deer": ("deer", "シカ"),
    "salmon": ("salmon", "サケ"), "series": ("series", "シリーズ"), "species": ("species", "種"),
    "knife": ("knives", "ナイフ"), "leaf": ("leaves", "葉"), "life": ("lives", "命・生活"), "wife": ("wives", "妻"),
    "wolf": ("wolves", "オオカミ"), "half": ("halves", "半分"), "shelf": ("shelves", "棚"), "thief": ("thieves", "どろぼう"),
    "potato": ("potatoes", "じゃがいも"), "tomato": ("tomatoes", "トマト"), "hero": ("heroes", "ヒーロー"),
    "photo": ("photos", "写真"), "piano": ("pianos", "ピアノ"), "radio": ("radios", "ラジオ"),
    "cactus": ("cacti / cactuses", "サボテン"), "analysis": ("analyses", "分析"), "crisis": ("crises", "危機"),
    "phenomenon": ("phenomena", "現象"), "datum": ("data", "データ"), "roof": ("roofs", "屋根"),
    "belief": ("beliefs", "信念"), "chief": ("chiefs", "長"),
}
UNCOUNTABLE = {"information": "情報", "advice": "助言", "homework": "宿題", "furniture": "家具", "money": "お金",
               "water": "水", "music": "音楽", "news": "ニュース", "luggage": "荷物", "baggage": "荷物",
               "equipment": "道具", "knowledge": "知識", "weather": "天気", "traffic": "交通", "work": "仕事",
               "fun": "楽しさ", "bread": "パン", "rice": "ごはん", "milk": "牛乳", "evidence": "証拠", "research": "研究",
               "progress": "進歩", "scenery": "景色", "jewelry": "宝石類", "software": "ソフトウェア", "staff": "スタッフ",
               "feedback": "感想"}


def plural_of(noun: str) -> Optional[Tuple[str, str]]:
    """(複数形, ひとこと説明(日本語))。"""
    n = str(noun or "").lower().strip(" '\"?.!")
    if not re.fullmatch(r"[a-z]{2,20}", n):
        return None
    if n in UNCOUNTABLE:
        return n, f"{n}({UNCOUNTABLE[n]})は数えられない名詞なので、ふつう複数形にしません。数えるときは a piece of {n} などと言います。"
    if n in IRREGULAR_PLURALS:
        p, ja = IRREGULAR_PLURALS[n]
        if p == n:
            return p, f"{n}({ja})は単数も複数も同じ形です。"
        return p, f"{n}({ja})の複数形は不規則で {p} です。"
    if n.endswith(("s", "sh", "ch", "x", "z")):
        return n + "es", "s / sh / ch / x で終わる語は -es をつけます。"
    if n.endswith("y") and n[-2] not in _VOWEL:
        return n[:-1] + "ies", "子音字 + y で終わる語は、y を i にかえて -es をつけます。"
    if n.endswith("fe"):
        return n[:-2] + "ves", "-fe で終わる語の多くは -ves になります。"
    if n.endswith("f") and not n.endswith("ff"):
        return n[:-1] + "ves", "-f で終わる語の多くは -ves になります(roof → roofs のような例外もあります)。"
    return n + "s", "ふつうは -s をつけます。"


# ---------------------------------------------------------------------------
# 反対の言葉・似た言葉
# ---------------------------------------------------------------------------
_ANTONYMS_TEXT = (
    "hot/cold|big/small|large/small|tall/short|long/short|old/new|young/old|happy/sad|good/bad|easy/difficult|"
    "easy/hard|fast/slow|quick/slow|early/late|cheap/expensive|rich/poor|strong/weak|heavy/light|dark/light|"
    "open/close|start/finish|begin/end|first/last|right/left|right/wrong|true/false|yes/no|up/down|in/out|"
    "inside/outside|top/bottom|front/back|before/after|near/far|high/low|wide/narrow|thick/thin|full/empty|"
    "clean/dirty|wet/dry|safe/dangerous|quiet/noisy|quiet/loud|soft/hard|sweet/bitter|warm/cool|smart/stupid|"
    "kind/mean|polite/rude|busy/free|awake/asleep|alive/dead|sick/healthy|tired/energetic|interesting/boring|"
    "beautiful/ugly|win/lose|buy/sell|give/take|push/pull|come/go|arrive/leave|remember/forget|love/hate|"
    "like/dislike|agree/disagree|accept/refuse|ask/answer|teach/learn|lend/borrow|open/shut|laugh/cry|"
    "sit/stand|wake/sleep|always/never|often/rarely|everything/nothing|everyone/no one|all/none|more/less|"
    "most/least|many/few|much/little|better/worse|best/worst|increase/decrease|success/failure|"
    "possible/impossible|important/unimportant|correct/incorrect|common/rare|simple/complicated|"
    "public/private|real/fake|positive/negative|morning/evening|day/night|summer/winter|spring/fall|"
    "north/south|east/west|man/woman|boy/girl|husband/wife|father/mother|son/daughter|brother/sister|"
    "king/queen|friend/enemy|question/answer|enter/exit|import/export|together/alone|same/different|"
    "deep/shallow|sharp/dull|tight/loose|rough/smooth|brave/afraid|calm/nervous|lucky/unlucky|"
    "relaxed/stressed|full/hungry|famous/unknown|modern/traditional|future/past|above/below|over/under|"
    "on/off|single/married|send/receive|save/spend|lift/drop|cheerful/gloomy|light/heavy|asleep/awake"
)
ANTONYMS: Dict[str, List[str]] = {}
for _pair in _ANTONYMS_TEXT.split("|"):
    _a, _b = _pair.split("/")
    ANTONYMS.setdefault(_a, []).append(_b)
    ANTONYMS.setdefault(_b, []).append(_a)
for _k in ANTONYMS:
    ANTONYMS[_k] = list(dict.fromkeys(ANTONYMS[_k]))

SYNONYMS: Dict[str, List[str]] = {
    "happy": ["glad", "pleased", "cheerful", "delighted"], "sad": ["unhappy", "down", "upset", "blue"],
    "good": ["nice", "great", "fine", "excellent"], "bad": ["terrible", "awful", "poor"],
    "big": ["large", "huge", "giant"], "small": ["little", "tiny"], "fast": ["quick", "rapid", "speedy"],
    "beautiful": ["pretty", "lovely", "gorgeous"], "smart": ["clever", "bright", "intelligent"],
    "tired": ["exhausted", "sleepy", "worn out"], "angry": ["mad", "upset", "annoyed"],
    "scared": ["afraid", "frightened", "terrified"], "funny": ["humorous", "hilarious"],
    "interesting": ["fascinating", "exciting"], "boring": ["dull", "uninteresting"], "easy": ["simple", "effortless"],
    "difficult": ["hard", "tough", "challenging"], "important": ["essential", "key", "significant"],
    "delicious": ["tasty", "yummy"], "cold": ["chilly", "freezing"], "hot": ["warm", "boiling"],
    "rich": ["wealthy"], "begin": ["start"], "end": ["finish", "stop"], "buy": ["purchase", "get"],
    "say": ["tell", "speak", "mention"], "look": ["see", "watch", "glance"], "think": ["believe", "guess", "suppose"],
    "help": ["support", "assist"], "make": ["create", "build"], "get": ["receive", "obtain"], "try": ["attempt"],
    "choose": ["pick", "select"], "maybe": ["perhaps", "possibly"], "very": ["really", "so", "extremely"],
    "often": ["frequently", "a lot"], "sometimes": ["occasionally", "now and then"], "quiet": ["calm", "silent"],
    "kind": ["nice", "friendly", "gentle"], "strange": ["weird", "odd", "unusual"], "great": ["wonderful", "awesome", "amazing"],
    "amazing": ["incredible", "wonderful", "awesome"], "excited": ["thrilled", "eager"], "nervous": ["anxious", "worried"],
    "busy": ["occupied", "swamped"], "cheap": ["inexpensive", "affordable"], "expensive": ["pricey", "costly"],
    "job": ["work", "occupation"], "friend": ["buddy", "pal"], "house": ["home"], "trip": ["journey", "travel"],
    "problem": ["issue", "trouble"], "answer": ["reply", "response"], "idea": ["thought", "plan"],
    "like": ["enjoy", "love", "be into"], "want": ["wish", "hope", "would like"], "need": ["require"],
    "understand": ["get", "see"], "fix": ["repair"], "finish": ["complete", "end"], "large": ["big", "huge"],
    "little": ["small", "tiny"], "quick": ["fast", "rapid"], "glad": ["happy", "pleased"], "nice": ["kind", "pleasant", "lovely"],
}

# ---------------------------------------------------------------------------
# 発音(カタカナで近い音 + コツ)
# ---------------------------------------------------------------------------
PRONOUNCE: Dict[str, Pair] = {
    "comfortable": ("KUMF-ter-bul", "カンフタブル。3 音節で、まん中の or はほとんど言いません。最初を強く。"),
    "vegetable": ("VEJ-tuh-bul", "ヴェジタブル。3 音節で、最初を強く。"),
    "chocolate": ("CHOK-lit", "チョコレットではなく「チャクリット」に近く、2 音節で読みます。"),
    "wednesday": ("WENZ-day", "ウェンズデイ。最初の d は読みません。"),
    "february": ("FEB-roo-air-ee", "フェブルエリ。最初を強く。"),
    "interesting": ("IN-tris-ting", "イントゥレスティング。最初の in を強く読みます。"),
    "every": ("EV-ree", "エヴリ。2 音節です。"),
    "family": ("FAM-lee", "ファムリ。真ん中は軽く。"),
    "different": ("DIF-rent", "ディフレント。最初を強く。"),
    "restaurant": ("RES-tuh-rahnt", "レストラント。最初を強く。"),
    "temperature": ("TEM-pruh-cher", "テンプラチャー。最初を強く。"),
    "clothes": ("klohz", "クロウズ。th はほとんど聞こえません。"),
    "island": ("EYE-lund", "アイランド。s は読みません。"),
    "listen": ("LIS-un", "リッスン。t は読みません。"),
    "often": ("OF-un", "オーフン。t を読む人もいますが、読まないのがふつうです。"),
    "castle": ("KAS-ul", "キャッスル。t は読みません。"),
    "knife": ("nife", "ナイフ。k は読みません。"),
    "know": ("noh", "ノウ。k は読みません。"),
    "knee": ("nee", "ニー。k は読みません。"),
    "write": ("rite", "ライト。w は読みません。"),
    "hour": ("OW-er", "アワー。h は読みません。だから an hour。"),
    "honest": ("ON-ist", "オネスト。h は読みません。だから an honest person。"),
    "receipt": ("ri-SEET", "リシート。p は読みません。"),
    "salmon": ("SAM-un", "サモン。l は読みません。"),
    "walk": ("wawk", "ウォーク。l は読みません。work(ワーク)と区別しましょう。"),
    "work": ("wurk", "ワーク。口をあまり開けずに「アー」。walk(ウォーク)と区別しましょう。"),
    "talk": ("tawk", "トーク。l は読みません。"),
    "could": ("kood", "クッド。l は読みません。"),
    "would": ("wood", "ウッド。l は読みません。"),
    "should": ("shood", "シュッド。l は読みません。"),
    "debt": ("det", "デット。b は読みません。"),
    "doubt": ("dowt", "ダウト。b は読みません。"),
    "climb": ("klime", "クライム。最後の b は読みません。"),
    "thumb": ("thum", "サム。最後の b は読みません。"),
    "lamb": ("lam", "ラム。最後の b は読みません。"),
    "colonel": ("KUR-nul", "カーネル。つづりと音がまったくちがう語です。"),
    "queue": ("kyoo", "キュー。最後の ueue は読みません。"),
    "women": ("WIM-in", "ウィミン。woman(ウマン)と音がちがいます。"),
    "busy": ("BIZ-ee", "ビズィ。u を「イ」と読みます。"),
    "business": ("BIZ-nis", "ビズネス。2 音節です。"),
    "lettuce": ("LET-is", "レタス。最後は「ス」より「イス」に近い音です。"),
    "recipe": ("RES-uh-pee", "レシピ。3 音節です。"),
    "pizza": ("PEET-suh", "ピーツァ。zz は「ツ」に近い音です。"),
    "coffee": ("KAW-fee", "カーフィー。最初を強く。"),
    "water": ("WAW-ter", "ウォーター。アメリカでは t が「ラ」に近く、ワラーと聞こえることもあります。"),
    "girl": ("gurl", "ガール。r の音で舌を巻きます。"),
    "world": ("wurld", "ワールド。r と l が続く、難しい音です。"),
    "word": ("wurd", "ワード。口をあまり開けずに。"),
    "light": ("lite", "ライト。舌先を上の歯の裏につけて l。"),
    "right": ("rite", "ライト。舌先をどこにもつけずに r。"),
    "rice": ("rise", "ライス。r で始めます。lice(シラミ)にならないように!"),
    "think": ("think", "シンク。th は舌先を歯で軽くはさんで息を出します。sink(しずむ)と区別。"),
    "three": ("three", "スリー。th は舌先を歯ではさみます。tree(木)と区別。"),
    "thank": ("thank", "サンク。th は舌先を歯ではさみます。"),
    "very": ("VAIR-ee", "ヴェリ。v は下くちびるを上の歯に当てます。berry と区別。"),
    "photo": ("FOH-toh", "フォウトウ。最初を強く。"),
    "hotel": ("hoh-TEL", "ホウテル。後ろを強く読みます。"),
    "event": ("ih-VENT", "イヴェント。後ろを強く。"),
    "career": ("kuh-REER", "カリア。後ろを強く。"),
    "energy": ("EN-er-jee", "エナジー。ドイツ語のエネルギーとちがいます。"),
    "allergy": ("AL-er-jee", "アラジー。"),
    "theme": ("theem", "スィーム。テーマではありません。"),
    "label": ("LAY-bul", "レイブル。ラベルではありません。"),
    "virus": ("VY-rus", "ヴァイラス。ウイルスではありません。"),
    "studio": ("STOO-dee-oh", "ストゥーディオウ。"),
    "image": ("IM-ij", "イミッジ。イメージではありません。"),
    "data": ("DAY-tuh", "デイタ(ダタとも)。"),
    "schedule": ("SKEJ-ool", "スケジュール(イギリスではシェジュール)。"),
    "although": ("awl-THOH", "オールゾウ。後ろを強く。"),
    "through": ("throo", "スルー。gh は読みません。"),
    "thought": ("thawt", "ソート。gh は読みません。"),
    "enough": ("ih-NUF", "イナフ。gh を f と読みます。"),
    "laugh": ("laf", "ラフ。gh を f と読みます。"),
    "daughter": ("DAW-ter", "ドーター。gh は読みません。"),
    "foreign": ("FOR-in", "フォーリン。g は読みません。"),
    "sign": ("sine", "サイン。g は読みません。"),
    "subtle": ("SUT-ul", "サトル。b は読みません。"),
    "anime": ("AN-uh-may", "アニメイ。"),
    "karaoke": ("kair-ee-OH-kee", "キャリオウキー。英語ではこう聞こえます。"),
    "tokyo": ("TOH-kee-oh", "トウキーオウ。英語ではこう聞こえます。"),
    "english": ("ING-glish", "イングリッシュ。最初を強く。"),
    "japanese": ("jap-uh-NEEZ", "ジャパニーズ。後ろを強く。"),
    "pronunciation": ("pruh-nun-see-AY-shun", "プロナンシエイション。pronounce(プロナウンス)とつづりも音もちがいます。"),
}

# ---------------------------------------------------------------------------
# 例文(言葉 → 例文)
# ---------------------------------------------------------------------------
EXAMPLES: Dict[str, List[Pair]] = {
    "although": [("Although it was raining, we went to the park.", "雨が降っていたけれど、公園に行きました。"),
                 ("I like coffee, although I don't drink it every day.", "毎日は飲まないけれど、コーヒーは好きです。")],
    "though": [("It was hard. I enjoyed it, though.", "大変だった。でも楽しかったよ。")],
    "however": [("I wanted to go. However, I was too busy.", "行きたかった。でも忙しすぎた。")],
    "because": [("I stayed home because I was sick.", "具合が悪かったので家にいました。")],
    "so": [("It was cold, so I wore a coat.", "寒かったので、コートを着ました。")],
    "but": [("I like dogs, but I don't have one.", "犬は好きだけど、飼ってはいません。")],
    "if": [("If it rains tomorrow, I'll stay home.", "明日雨なら、家にいます。")],
    "when": [("When I was a child, I lived in Osaka.", "子どものころ、大阪に住んでいました。")],
    "while": [("I listen to music while I cook.", "料理をしながら音楽を聞きます。")],
    "until": [("Let's wait until it stops raining.", "雨がやむまで待とう。")],
    "unless": [("I'll go unless it rains.", "雨が降らない限り行きます。")],
    "since": [("I've lived here since 2020.", "2020 年からここに住んでいます。")],
    "already": [("I've already eaten lunch.", "もうお昼は食べました。")],
    "yet": [("I haven't finished my homework yet.", "まだ宿題が終わっていません。")],
    "still": [("I still remember that day.", "いまでもあの日のことを覚えています。")],
    "just": [("I just got home.", "ちょうど家に着いたところです。")],
    "ever": [("Have you ever been to Okinawa?", "沖縄に行ったことはある?")],
    "never": [("I've never seen snow.", "雪を見たことがありません。")],
    "used to": [("I used to play soccer when I was young.", "若いころはサッカーをしていました。")],
    "get used to": [("I'm getting used to my new job.", "新しい仕事に慣れてきました。")],
    "look forward to": [("I'm looking forward to seeing you.", "会えるのを楽しみにしています。")],
    "be good at": [("She's good at cooking.", "彼女は料理が得意です。")],
    "be interested in": [("I'm interested in history.", "歴史に興味があります。")],
    "depend": [("It depends on the weather.", "天気しだいです。")],
    "enjoy": [("I enjoy reading on weekends.", "週末は読書を楽しみます。")],
    "remember": [("Remember to bring your umbrella.", "かさを持ってくるのを忘れないでね。")],
    "forget": [("Don't forget to call me.", "電話するのを忘れないでね。")],
    "try": [("I'll try my best.", "ベストをつくします。"), ("Try this cake. It's good!", "このケーキ食べてみて。おいしいよ!")],
    "decide": [("I decided to study abroad.", "留学することに決めました。")],
    "hope": [("I hope you feel better soon.", "早くよくなるといいね。")],
    "wish": [("I wish I could fly.", "空を飛べたらいいのに。")],
    "should": [("You should get some rest.", "少し休んだほうがいいよ。")],
    "must": [("I must finish this today.", "今日これを終えなければなりません。")],
    "have to": [("I have to work tomorrow.", "明日は仕事をしないといけません。")],
    "might": [("It might rain later.", "あとで雨が降るかもしれません。")],
    "could": [("Could you help me?", "手伝ってもらえますか?")],
    "would": [("Would you like some tea?", "お茶はいかがですか?")],
    "probably": [("I'll probably stay home tonight.", "今夜はたぶん家にいます。")],
    "actually": [("Actually, I've never been there.", "実は、そこには行ったことがないんです。")],
    "especially": [("I love fruit, especially strawberries.", "果物が大好き、特にいちごが。")],
    "usually": [("I usually get up at seven.", "たいてい 7 時に起きます。")],
    "sometimes": [("I sometimes eat out on Fridays.", "金曜日はときどき外食します。")],
    "recently": [("I recently started yoga.", "最近ヨガを始めました。")],
    "finally": [("I finally finished the book.", "やっとその本を読み終えました。")],
    "instead": [("Let's have tea instead of coffee.", "コーヒーの代わりにお茶にしよう。")],
    "even": [("Even my grandma uses a smartphone.", "おばあちゃんでさえスマホを使っています。")],
    "enough": [("I didn't have enough time.", "時間が足りませんでした。")],
    "too": [("This coffee is too hot.", "このコーヒーは熱すぎる。")],
    "either": [("I don't like it either.", "わたしも好きじゃないです。")],
    "both": [("I like both cats and dogs.", "猫も犬も両方好きです。")],
    "each": [("Each student has a book.", "生徒はそれぞれ本を持っています。")],
    "anyway": [("Anyway, let's get started.", "とにかく、始めよう。")],
    "worth": [("This movie is worth watching.", "この映画は見る価値があります。")],
    "afford": [("I can't afford a new car.", "新しい車を買う余裕はありません。")],
    "borrow": [("Can I borrow your pen?", "ペンを借りてもいい?")],
    "lend": [("Can you lend me your pen?", "ペンを貸してくれる?")],
    "spend": [("I spent the weekend at home.", "週末は家で過ごしました。")],
    "take": [("It takes 30 minutes to get there.", "そこまで 30 分かかります。")],
    "make": [("This song makes me happy.", "この歌を聞くと幸せになります。")],
    "let": [("Let me help you.", "手伝わせて。")],
    "seem": [("You seem tired today.", "今日は疲れているみたいだね。")],
    "awkward": [("It was an awkward silence.", "気まずい沈黙でした。")],
    "cozy": [("This cafe is so cozy.", "このカフェはとても居心地がいい。")],
    "convenient": [("This store is very convenient.", "この店はとても便利です。")],
    "comfortable": [("These shoes are really comfortable.", "この靴はとてもはき心地がいい。")],
    "excited": [("I'm excited about the trip.", "旅行が楽しみです。")],
    "exciting": [("The game was really exciting.", "試合はとてもわくわくしました。")],
    "interested": [("I'm interested in art.", "芸術に興味があります。")],
    "bored": [("I'm bored. Let's go out.", "退屈だな。出かけよう。")],
    "boring": [("The movie was boring.", "その映画は退屈でした。")],
    "tired": [("I'm tired after work.", "仕事のあとで疲れています。")],
    "nervous": [("I get nervous before tests.", "テストの前は緊張します。")],
    "happen": [("What happened yesterday?", "きのう何があったの?")],
    "improve": [("I want to improve my English.", "英語を上達させたいです。")],
    "practice": [("I practice English every day.", "毎日英語を練習しています。")],
    "favorite": [("What's your favorite food?", "好きな食べ物は何?")],
    "busy": [("I've been busy this week.", "今週はずっと忙しいです。")],
    "free": [("Are you free this weekend?", "今週末はひま?")],
    "hang out": [("Let's hang out this weekend.", "今週末遊ぼうよ。")],
    "catch up": [("Let's catch up over coffee.", "コーヒーでも飲みながら近況を話そう。")],
    "figure out": [("I can't figure out this problem.", "この問題がわかりません。")],
    "give up": [("Don't give up!", "あきらめないで!")],
    "run out of": [("We ran out of milk.", "牛乳を切らしてしまった。")],
    "look for": [("I'm looking for my keys.", "かぎをさがしています。")],
    "look after": [("Can you look after my cat?", "猫の世話をしてくれる?")],
    "take care": [("Take care of yourself.", "体に気をつけてね。")],
}

# ---------------------------------------------------------------------------
# 言葉の違い((a, b) → 英語の説明, 日本語の説明, 例文)
# ---------------------------------------------------------------------------
DIFFERENCES: List[Tuple[Tuple[str, str], Pair, List[Pair]]] = [
    (("see", "watch"), ("\"See\" means something comes into your eyes. \"Watch\" means you look at something moving for a while, "
                        "like TV or a game.",
                        "see は「自然に目に入る」、watch は「動くものをしばらく見る」(テレビ・試合など)。"),
     [("I saw a cat on the street.", "道で猫を見かけた。"), ("I watched a soccer game.", "サッカーの試合を見た。")]),
    (("look", "see"), ("\"Look\" means you turn your eyes to something on purpose. \"See\" means it comes into your eyes.",
                       "look は「目を向ける」、see は「目に入る・見える」。"),
     [("Look at this picture!", "この写真を見て!"), ("Can you see the mountain?", "山が見える?")]),
    (("hear", "listen"), ("\"Hear\" means a sound comes to your ears. \"Listen\" means you try to hear something.",
                          "hear は「聞こえる」、listen は「耳をかたむける」。"),
     [("I heard a strange noise.", "変な音が聞こえた。"), ("I listen to music every day.", "毎日音楽を聞きます。")]),
    (("say", "tell"), ("\"Say\" is about the words. \"Tell\" needs a person: tell someone something.",
                       "say は言葉そのもの、tell は「人に伝える」(tell + 人)。"),
     [("She said, \"Hello.\"", "彼女は「こんにちは」と言った。"), ("Tell me your name.", "名前を教えて。")]),
    (("speak", "talk"), ("\"Speak\" is often about languages or giving a speech. \"Talk\" is about chatting with someone.",
                         "speak は言語を話す・人前で話す、talk は誰かとおしゃべりする。"),
     [("I speak Japanese.", "日本語を話します。"), ("Let's talk about our trip.", "旅行の話をしよう。")]),
    (("make", "do"), ("\"Make\" is for creating something, like a cake or a mistake. \"Do\" is for tasks and activities, like "
                      "homework or the dishes.",
                      "make は何かを作り出す(ケーキ・間違い)、do は作業や活動をする(宿題・皿洗い)。"),
     [("I made a cake.", "ケーキを作った。"), ("I did my homework.", "宿題をした。")]),
    (("borrow", "lend"), ("You borrow something from someone. You lend something to someone.",
                          "borrow は「借りる」、lend は「貸す」。"),
     [("Can I borrow your pen?", "ペンを借りてもいい?"), ("Can you lend me your pen?", "ペンを貸してくれる?")]),
    (("bring", "take"), ("\"Bring\" means to carry something here. \"Take\" means to carry something there.",
                         "bring は「(こちらへ)持ってくる」、take は「(あちらへ)持っていく」。"),
     [("Bring your lunch tomorrow.", "明日はお弁当を持ってきて。"), ("Take an umbrella with you.", "かさを持っていって。")]),
    (("come", "go"), ("\"Come\" means moving toward the speaker or listener. \"Go\" means moving away.",
                      "come は話し手・聞き手のほうへ行く、go は離れていく。"),
     [("I'm coming!", "いま行くよ!(相手のほうへ)"), ("I'm going to the store.", "お店に行ってくる。")]),
    (("much", "many"), ("Use \"many\" with things you can count, and \"much\" with things you can't count.",
                        "many は数えられる名詞、much は数えられない名詞に使います。"),
     [("How many books do you have?", "本を何冊持ってる?"), ("How much water do you drink?", "水をどれくらい飲む?")]),
    (("few", "little"), ("\"Few\" is for countable things, and \"little\" is for uncountable things. "
                         "\"A few\" and \"a little\" sound more positive.",
                         "few は数えられる名詞、little は数えられない名詞。a がつくと「少しある」、ないと「ほとんどない」。"),
     [("I have a few friends here.", "ここには友だちが少しいます。"), ("I have a little time.", "少し時間があります。")]),
    (("since", "for"), ("Use \"for\" with a length of time, and \"since\" with a starting point.",
                        "for は期間(3 年間)、since は始まった時点(2020 年から)。"),
     [("I've lived here for three years.", "ここに 3 年住んでいます。"), ("I've lived here since 2020.", "2020 年からここに住んでいます。")]),
    (("will", "going to"), ("\"Going to\" is for plans you already made. \"Will\" is for things you decide now or predictions.",
                            "going to はもう決めている予定、will はその場で決めたこと・予想。"),
     [("I'm going to visit Kyoto next week.", "来週京都に行く予定です。"), ("I'll help you!", "手伝うよ!(いま決めた)")]),
    (("good", "well"), ("\"Good\" describes a thing or person. \"Well\" describes how you do something.",
                        "good は「よい」(名詞を説明)、well は「上手に」(動詞を説明)。"),
     [("She's a good singer.", "彼女は歌がうまい。"), ("She sings well.", "彼女は上手に歌う。")]),
    (("already", "yet"), ("Use \"already\" in positive sentences. Use \"yet\" in questions and negative sentences.",
                          "already は肯定文で「もう」、yet は疑問文で「もう」・否定文で「まだ」。"),
     [("I've already finished.", "もう終わりました。"), ("Have you finished yet?", "もう終わった?")]),
    (("a", "the"), ("Use \"a\" for something new or any one thing. Use \"the\" for something both people know.",
                    "a は初めて話すもの・どれか 1 つ、the はおたがいにわかっている特定のもの。"),
     [("I saw a dog.", "犬を見た。"), ("The dog was very cute.", "その犬はとてもかわいかった。")]),
    (("in", "on"), ("Use \"in\" for months, years, and inside things. Use \"on\" for days, dates, and surfaces.",
                    "in は月・年・中に、on は曜日・日付・表面に。"),
     [("My birthday is in May.", "誕生日は 5 月です。"), ("My birthday is on May 5th.", "誕生日は 5 月 5 日です。")]),
    (("at", "in"), ("Use \"at\" for exact times and points. Use \"in\" for longer periods and spaces.",
                    "at は時刻・地点、in は長めの期間・空間の中。"),
     [("I get up at seven.", "7 時に起きます。"), ("I live in Tokyo.", "東京に住んでいます。")]),
    (("tired", "tiring"), ("\"Tired\" is how you feel. \"Tiring\" is what makes you feel that way.",
                           "tired は「(人が)疲れた」、tiring は「(物事が)疲れさせる」。"),
     [("I'm tired.", "疲れた。"), ("The job is tiring.", "その仕事は疲れる。")]),
    (("bored", "boring"), ("\"Bored\" is how you feel. \"Boring\" is what makes you feel that way.",
                           "bored は「(人が)退屈している」、boring は「(物事が)退屈な」。"),
     [("I'm bored.", "退屈だな。"), ("The movie was boring.", "その映画は退屈だった。")]),
    (("excited", "exciting"), ("\"Excited\" is how you feel. \"Exciting\" is what makes you feel that way.",
                               "excited は「(人が)わくわくしている」、exciting は「(物事が)わくわくさせる」。"),
     [("I'm excited!", "わくわくする!"), ("The game was exciting.", "試合はわくわくした。")]),
    (("interested", "interesting"), ("\"Interested\" is how you feel. \"Interesting\" is what makes you feel that way.",
                                     "interested は「(人が)興味がある」、interesting は「(物事が)おもしろい」。"),
     [("I'm interested in music.", "音楽に興味があります。"), ("This book is interesting.", "この本はおもしろい。")]),
    (("used to", "be used to"), ("\"Used to + verb\" is about the past. \"Be used to + noun or -ing\" means something feels "
                                 "normal to you.",
                                 "used to + 動詞は「以前は〜した」、be used to + 名詞・-ing は「〜に慣れている」。"),
     [("I used to live in Osaka.", "以前は大阪に住んでいた。"), ("I'm used to getting up early.", "早起きには慣れている。")]),
    (("other", "another"), ("\"Another\" means one more. \"Other\" goes with plural nouns or \"the\".",
                            "another は「もう 1 つの」、other は複数名詞や the と一緒に。"),
     [("Can I have another cookie?", "クッキーをもう 1 つもらえる?"), ("I have other plans.", "ほかの予定があります。")]),
    (("maybe", "probably"), ("\"Probably\" is more sure than \"maybe.\"", "probably(たぶん、8 割くらい)は maybe(もしかしたら)より確かです。"),
     [("I'll probably come.", "たぶん行きます。"), ("Maybe I'll come.", "行くかもしれない。")]),
    (("job", "work"), ("\"Job\" is countable: a job. \"Work\" is usually uncountable: I have a lot of work.",
                       "job は数えられる(a job)、work はふつう数えられない(a lot of work)。"),
     [("I got a new job.", "新しい仕事が決まった。"), ("I have a lot of work today.", "今日は仕事がたくさんある。")]),
    (("trip", "travel"), ("\"Trip\" is one journey, a noun. \"Travel\" is usually a verb or travel in general.",
                          "trip は 1 回の旅行(名詞)、travel はふつう「旅行する」(動詞)や旅行全般。"),
     [("How was your trip?", "旅行はどうだった?"), ("I love to travel.", "旅行するのが大好き。")]),
    (("house", "home"), ("\"House\" is the building. \"Home\" is the place where you live and feel you belong.",
                         "house は建物、home は自分が暮らす・帰る場所。"),
     [("They bought a new house.", "彼らは新しい家を買った。"), ("I'm going home.", "家に帰ります。")]),
    (("wear", "put on"), ("\"Put on\" is the action of dressing. \"Wear\" means you have it on your body.",
                          "put on は「身につける動作」、wear は「身につけている状態」。"),
     [("Put on your coat.", "コートを着て。"), ("She's wearing a red dress.", "彼女は赤いドレスを着ている。")]),
    (("remember", "remind"), ("You remember something yourself. Something or someone reminds you of it.",
                              "remember は「(自分が)覚えている・思い出す」、remind は「(人に)思い出させる」。"),
     [("I remember your name.", "名前を覚えています。"), ("Please remind me tomorrow.", "明日教えてね(思い出させてね)。")]),
    (("learn", "study"), ("\"Study\" is the effort. \"Learn\" is getting the knowledge or skill.",
                          "study は「勉強する(努力)」、learn は「身につける・覚える(結果)」。"),
     [("I study English every day.", "毎日英語を勉強しています。"), ("I learned a new word today.", "今日新しい単語を覚えた。")]),
    (("wish", "hope"), ("\"Hope\" is for things that can happen. \"Wish\" is often for things that are not true or not likely.",
                        "hope は実現しそうなこと、wish は事実とちがうこと・ありえなさそうなこと。"),
     [("I hope it's sunny tomorrow.", "明日晴れるといいな。"), ("I wish I could fly.", "空を飛べたらいいのに。")]),
    (("between", "among"), ("Use \"between\" for two things and \"among\" for three or more.",
                            "between は 2 つの間、among は 3 つ以上の間。"),
     [("The cafe is between the bank and the station.", "カフェは銀行と駅の間です。"),
      ("She is popular among students.", "彼女は学生の間で人気です。")]),
    (("by", "until"), ("\"By\" is a deadline. \"Until\" means something continues up to that time.",
                       "by は「〜までに(期限)」、until は「〜までずっと(継続)」。"),
     [("Finish it by Friday.", "金曜日までに終えて。"), ("I'll wait until Friday.", "金曜日まで待つよ。")]),
]

STUDY_TIPS: List[Pair] = [
    ("Talk a little every day. Five minutes every day is better than one hour once a week.",
     "毎日少しずつ話しましょう。週に 1 回 1 時間より、毎日 5 分のほうが身につきます。"),
    ("Say your day in English: \"I got up at seven. I had toast.\" Small sentences are fine!",
     "1 日のことを英語で言ってみましょう:「I got up at seven. I had toast.」短い文で大丈夫!"),
    ("Learn phrases, not just words. \"How about...?\" is more useful than \"how\" alone.",
     "単語だけでなくフレーズで覚えましょう。how だけより「How about...?」のほうが使えます。"),
    ("Read your favorite things in English: manga, recipes, song lyrics. Fun makes you remember.",
     "好きなもの(マンガ・レシピ・歌詞)を英語で読みましょう。楽しいと覚えられます。"),
    ("Shadowing helps a lot: listen to a short sentence and say it right after it.",
     "シャドーイングがおすすめ: 短い文を聞いて、すぐあとに同じように言います。"),
    ("Don't be afraid of mistakes. Mistakes show you what to learn next.",
     "間違いをこわがらないで。間違いは、次に学ぶことを教えてくれます。"),
    ("Use new words three times in a day. Then they stay in your head.",
     "新しい言葉は 1 日に 3 回使ってみましょう。そうすると頭に残ります。"),
    ("Watch videos with English subtitles. You hear and see the words at the same time.",
     "英語の字幕つきで動画を見ましょう。音と文字が同時に入ってきます。"),
    ("Keep a tiny English diary. One or two sentences a day is enough.",
     "英語でミニ日記をつけましょう。1 日 1〜2 文で十分です。"),
    ("Review what you learned the next day, and again a week later.",
     "覚えたことは、次の日と 1 週間後にもう一度見直しましょう。"),
]
VOCAB_TIPS: List[Pair] = [
    ("Learn words in example sentences, not alone. \"Cozy\" is easier to remember in \"This cafe is cozy.\"",
     "単語は例文で覚えましょう。cozy だけより「This cafe is cozy.」のほうが覚えやすい。"),
    ("Review words the next day, three days later, and one week later. Spacing helps memory.",
     "次の日・3 日後・1 週間後に見直しましょう。間をあけると記憶に残ります。"),
    ("Say the word out loud and use it in a sentence about yourself.", "声に出して、自分のことの文で使ってみましょう。"),
    ("Group words by topic: kitchen words, travel words, feeling words.", "話題ごとにまとめて覚えましょう(台所・旅行・気持ちの言葉など)。"),
]
EXAM_TIPS: List[Pair] = [
    ("For TOEIC, listen every day and practice reading fast. Learn common business words.",
     "TOEIC は毎日の聞き取りと、速く読む練習が大事。ビジネスでよく使う言葉を覚えましょう。"),
    ("Solve past questions with a timer. Then check every mistake.", "時間を計って過去問を解き、間違いを全部見直しましょう。"),
    ("For speaking tests, practice answering in two or three sentences: answer, reason, example.",
     "スピーキングのテストは「答え・理由・例」の 2〜3 文で答える練習を。"),
]


# ---------------------------------------------------------------------------
# 質問を読む
# ---------------------------------------------------------------------------
# 会話でよく聞く言いまわし・くだけた言葉の意味(翻訳の表にないもの。チャットの「What does X mean?」と質問箱で使う)
MEANINGS: Dict[str, str] = {
    "awkward": "気まずい・ぎこちない", "chill": "のんびりする・落ち着いた(くだけた言い方)", "vibe": "雰囲気・ノリ",
    "literally": "文字どおり(会話では「ほんとに」の強調にも)", "basically": "基本的に・要するに",
    "cringe": "(見ていて)恥ずかしくなる・いたたまれない", "random": "適当な・脈絡のない・突然の", "weird": "変な・奇妙な",
    "legit": "本物の・ちゃんとした(くだけた言い方)", "procrastinate": "(やるべきことを)先延ばしにする",
    "hang out": "(友だちと)遊ぶ・ぶらぶらする", "come up with": "(考えを)思いつく", "run into": "〜にばったり会う",
    "give up": "あきらめる・やめる", "my bad": "ごめん、わたしのせい(くだけた言い方)", "what's up": "元気?・どうしたの?",
    "i guess": "たぶん・〜かな", "make sense": "筋が通る・なるほどと思える", "makes sense": "なるほど・筋が通っている",
    "fomo": "取り残される不安(fear of missing out の略)", "touch base": "(ちょっと)連絡を取る",
    "heads up": "前もっての知らせ・注意", "for real": "本当に?・マジで", "go for it": "やってみなよ・がんばって",
    "count me in": "わたしも入れて・参加する", "take your time": "ゆっくりでいいよ",
    "cheers": "乾杯・(イギリス英語で)ありがとう", "grab a bite": "軽く食べる", "catch up": "近況を話す・追いつく",
    "work out": "運動する・うまくいく", "stressed out": "ストレスでまいっている", "burned out": "燃え尽きた・疲れ果てた",
    "binge-watch": "(ドラマなどを)一気見する", "no big deal": "たいしたことない", "it's up to you": "あなたしだい",
    "i'm in": "やる!・参加する", "call it a day": "今日はここまでにする", "on the same page": "同じ考えでいる",
    "break the ice": "(はじめの)緊張をほぐす", "hit the books": "(しっかり)勉強する", "sleep on it": "一晩考える",
    "over the moon": "とても喜んで", "spill the beans": "秘密をもらす", "piece of cake": "朝飯前・とても簡単",
    "under the weather": "体調がすぐれない", "figure out": "(考えて)わかる・解決する", "get along": "仲よくやる",
    "look forward to": "〜を楽しみにする", "by the way": "ところで", "kind of": "ちょっと・なんとなく",
    "anyway": "とにかく・それはさておき", "no worries": "大丈夫・気にしないで", "awesome": "すごくいい・最高",
}


def _w(s: str) -> str:
    return str(s or "").strip().strip("\"'“”‘’「」『』?.!? ").lower()


_PAST_Q = re.compile(r"\bpast (?:tense|form)(?: form)? of [\"'“]?([a-z]+)|\bwhat(?:'s| is) the past of [\"'“]?([a-z]+)|"
                     r"\b(?:past participle|third form|v3) of [\"'“]?([a-z]+)", re.I)
_PAST_Q_JA = re.compile(r"([A-Za-z]+)\s*の\s*(?:過去形|過去分詞|活用|変化)")
_PLURAL_Q = re.compile(r"\bplural (?:form )?of [\"'“]?([a-z]+)|\bwhat(?:'s| is) the plural (?:for|of) [\"'“]?([a-z]+)", re.I)
_PLURAL_Q_JA = re.compile(r"([A-Za-z]+)\s*の\s*複数(?:形)?")
_OPP_Q = re.compile(r"\b(?:opposite|antonym) (?:of|for) [\"'“]?([a-z]+)", re.I)
_OPP_Q_JA = re.compile(r"([A-Za-z]+)\s*の\s*(?:反対|反意語|対義語|逆)")
_SYN_Q = re.compile(r"\b(?:synonyms?|another word|other words?|similar words?) (?:of|for) [\"'“]?([a-z]+)|"
                    r"\banother way to say [\"'“]?([a-z]+)", re.I)
_SYN_Q_JA = re.compile(r"([A-Za-z]+)\s*の\s*(?:類義語|同義語|言いかえ|言い換え|似た(?:言葉|意味))")
_EX_Q = re.compile(r"\bexamples? (?:sentences? )?(?:with|for|of|using) [\"'“]?([a-z][a-z ]{1,20}?)[\"'”]?(?:\?|$|\.)|"
                   r"\buse [\"'“]?([a-z][a-z ]{1,20}?)[\"'”]? in a sentence", re.I)
_EX_Q_JA = re.compile(r"([A-Za-z][A-Za-z ]{0,20}?)\s*の\s*(?:例文|使い方|使いかた|例)")
_PRON_Q = re.compile(r"\bhow (?:do|can|should) (?:you|i|we) (?:pronounce|say) [\"'“]?([a-z]+)[\"'”]?\s*\??$|"
                     r"\bpronunciation of [\"'“]?([a-z]+)", re.I)
_PRON_Q_JA = re.compile(r"([A-Za-z]+)\s*の\s*(?:発音|読み方|よみかた|読みかた)")
_DIFF_Q = re.compile(r"\bdifference between [\"'“]?([a-z][a-z ]{0,15}?)[\"'”]? and [\"'“]?([a-z][a-z ]{0,15}?)[\"'”]?\s*\??$|"
                     r"\b([a-z]+)[\"'”]? (?:vs\.?|versus|or) [\"'“]?([a-z]+)[\"'”]?\s*[,:]? ?what'?s the difference", re.I)
_PAIR_ONLY = re.compile(r"^\s*([A-Za-z][A-Za-z ]{0,15}?)\s*(?:と|、|/|・|\bvs\.?|\bor\b)\s*([A-Za-z][A-Za-z ]{0,15}?)"
                        r"\s*(?:の(?:違い|ちがい)?)?\s*[??]?\s*$", re.I)
_DIFF_Q_JA = re.compile(r"([A-Za-z][A-Za-z ]{0,15}?)\s*(?:と|、|/|・)\s*([A-Za-z][A-Za-z ]{0,15}?)\s*(?:の)?\s*(?:違い|ちがい|区別|使い分け)")
_IMPROVE_Q = re.compile(r"\bhow (?:can|do|should) i (?:improve|get better at|learn|study|practice) (?:my )?english\b|"
                        r"\b(?:tips|advice) (?:for|on) (?:learning |studying )?english\b|\bhow to (?:improve|learn) english\b", re.I)
_IMPROVE_Q_JA = re.compile(r"英語(?:が|を)?(?:上達|うまく|上手に|話せるように)|勉強(?:法|の仕方|のしかた|方法)|上達のコツ|"
                           r"英語の勉強|どうやって勉強")
_VOCAB_Q = re.compile(r"\bhow (?:can|do|should) i (?:remember|memorize|learn) (?:new )?(?:english )?words\b", re.I)
_VOCAB_Q_JA = re.compile(r"単語(?:の)?(?:覚え方|おぼえかた|暗記)|単語を覚え")
_EXAM_Q = re.compile(r"\b(?:toeic|toefl|ielts|eiken)\b", re.I)
_EXAM_Q_JA = re.compile(r"TOEIC|TOEFL|IELTS|英検|トーイック", re.I)


def past_tense_answer(word: str) -> Optional[Pair]:
    f = verb_forms(word)
    if not f:
        return None
    base, p, pp, irr = f
    ja = IRREGULAR_VERBS.get(base, ("", "", ""))[2]
    mean = f"({ja})" if ja else ""
    if irr:
        return (f"The past tense of \"{base}\" is \"{p}\", and the past participle is \"{pp}\". It's an irregular verb.",
                f"{base}{mean} の過去形は {p}、過去分詞は {pp} です。不規則動詞なので、そのまま覚えましょう。")
    return (f"The past tense of \"{base}\" is \"{p}\". It's a regular verb, so we add -ed.",
            f"{base} の過去形・過去分詞は {p} です。規則動詞なので -ed(-d / -ied)をつけます。")


def plural_answer(word: str) -> Optional[Pair]:
    w = _w(word)
    pl = plural_of(w)
    if not pl:
        return None
    p, why = pl
    if w in UNCOUNTABLE:
        return (f"\"{w}\" is usually uncountable, so we don't add -s. You can say \"a piece of {w}\".", why)
    if p == w:
        return (f"The plural of \"{w}\" is also \"{p}\". It doesn't change!", why)
    return (f"The plural of \"{w}\" is \"{p}\".", f"{w} の複数形は {p} です。{why}")


def opposite_answer(word: str) -> Optional[Pair]:
    w = _w(word)
    opp = ANTONYMS.get(w)
    if not opp:
        return None
    if len(opp) == 1:
        return (f"The opposite of \"{w}\" is \"{opp[0]}\".", f"{w} の反対は {opp[0]} です。")
    return (f"The opposite of \"{w}\" is \"{opp[0]}\" or \"{opp[1]}\", depending on the meaning.",
            f"{w} の反対は、意味によって {opp[0]} か {opp[1]} です。")


def synonym_answer(word: str) -> Optional[Pair]:
    w = _w(word)
    syn = SYNONYMS.get(w)
    if not syn:
        return None
    words = ", ".join(f"\"{s}\"" for s in syn[:3])
    return (f"Some words similar to \"{w}\" are {words}.", f"{w} に似た言葉は {'、'.join(syn[:3])} などです。")


def pronounce_answer(word: str) -> Optional[Pair]:
    w = _w(word)
    p = PRONOUNCE.get(w)
    if not p:
        return None
    return (f"\"{w}\" sounds like \"{p[0]}\". The capital letters show the strong part.",
            f"{w} は「{p[0]}」のように読みます(大文字のところを強く)。{p[1]}")


def example_answer(word: str) -> Optional[Tuple[Pair, List[Pair]]]:
    w = " ".join(_w(word).split())
    ex = EXAMPLES.get(w)
    if not ex:
        return None
    en, ja = ex[0]
    return (f"Sure! Here's an example: \"{en}\"", f"いいよ! 例文:「{en}」({ja})"), ex


def difference_answer(a: str, b: str) -> Optional[Tuple[Pair, List[Pair]]]:
    x, y = " ".join(_w(a).split()), " ".join(_w(b).split())
    for (p, q), expl, ex in DIFFERENCES:
        if {x, y} == {p, q}:
            return expl, ex
    return None


def study_tip(rng: object = None, i: int = 0) -> Pair:
    return STUDY_TIPS[i % len(STUDY_TIPS)]


def answer(text: str, i: int = 0) -> Optional[Tuple[Pair, List[Pair]]]:
    """言葉についての質問(英語でも日本語でも)への答え (説明, 例文)。知らなければ None。"""
    t = " ".join(str(text or "").replace("’", "'").split())
    for rx in (_DIFF_Q, _DIFF_Q_JA, _PAIR_ONLY):
        m = rx.search(t)
        if m:
            g = [x for x in m.groups() if x]
            if len(g) >= 2:
                hit = difference_answer(g[0], g[1])
                if hit:
                    return hit
    for rx in (_PAST_Q, _PAST_Q_JA):
        m = rx.search(t)
        if m:
            w = next(x for x in m.groups() if x)
            a = past_tense_answer(w)
            if a:
                f = verb_forms(w)
                return a, (PAST_EXAMPLES.get(f[0], []) if f else [])
    for rx in (_PLURAL_Q, _PLURAL_Q_JA):
        m = rx.search(t)
        if m:
            a = plural_answer(next(x for x in m.groups() if x))
            if a:
                return a, []
    for rx in (_OPP_Q, _OPP_Q_JA):
        m = rx.search(t)
        if m:
            a = opposite_answer(next(x for x in m.groups() if x))
            if a:
                return a, []
    for rx in (_SYN_Q, _SYN_Q_JA):
        m = rx.search(t)
        if m:
            a = synonym_answer(next(x for x in m.groups() if x))
            if a:
                return a, []
    for rx in (_PRON_Q, _PRON_Q_JA):
        m = rx.search(t)
        if m:
            a = pronounce_answer(next(x for x in m.groups() if x))
            if a:
                return a, []
    for rx in (_EX_Q, _EX_Q_JA):
        m = rx.search(t)
        if m:
            hit = example_answer(next(x for x in m.groups() if x))
            if hit:
                return hit
    if _VOCAB_Q.search(t) or _VOCAB_Q_JA.search(t):
        return VOCAB_TIPS[i % len(VOCAB_TIPS)], VOCAB_TIPS[:3]
    if (_EXAM_Q.search(t) or _EXAM_Q_JA.search(t)) and re.search(r"勉強|対策|study|prepare|tips|コツ|how", t, re.I):
        tips = EXAM_TIPS if re.search(r"toeic|トーイック", t, re.I) else EXAM_TIPS[1:]   # 英検・TOEFL に TOEIC のこつを言わない
        return tips[i % len(tips)], tips
    if _IMPROVE_Q.search(t) or _IMPROVE_Q_JA.search(t):
        return STUDY_TIPS[i % len(STUDY_TIPS)], STUDY_TIPS[:4]
    return None


def is_word_question(text: str) -> bool:
    return answer(text) is not None


def sentences_with_ja() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for pool in list(EXAMPLES.values()) + [ex for _, _, ex in DIFFERENCES] + list(PAST_EXAMPLES.values()):
        for en, ja in pool:
            out.setdefault(en, ja)
    for _, expl, _ in DIFFERENCES:
        out.setdefault(*expl)
    for en, ja in STUDY_TIPS + VOCAB_TIPS + EXAM_TIPS:
        out.setdefault(en, ja)
    return out


def templates_with_ja() -> List[Pair]:
    return [
        ("The past tense of \"{w}\" is \"{x}\", and the past participle is \"{o}\". It's an irregular verb.",
         "{w} の過去形は {x}、過去分詞は {o} です。不規則動詞なので、そのまま覚えましょう。"),
        ("The past tense of \"{w}\" is \"{x}\". It's a regular verb, so we add -ed.",
         "{w} の過去形・過去分詞は {x} です。規則動詞なので -ed をつけます。"),
        ("The plural of \"{w}\" is \"{x}\".", "{w} の複数形は {x} です。"),
        ("\"{w}\" is usually uncountable, so we don't add -s. You can say \"a piece of {w}\".",
         "{w} はふつう数えない名詞なので、-s をつけません。「a piece of {w}」と言えます。"),
        ("The plural of \"{w}\" is also \"{x}\". It doesn't change!", "{w} の複数形も {x} です。形が変わりません!"),
        ("The opposite of \"{w}\" is \"{x}\".", "{w} の反対は {x} です。"),
        ("The opposite of \"{w}\" is \"{x}\" or \"{o}\", depending on the meaning.", "{w} の反対は、意味によって {x} か {o} です。"),
        ("Some words similar to \"{w}\" are {x}.", "{w} に似た言葉は {x} などです。"),
        ("\"{w}\" sounds like \"{x}\". The capital letters show the strong part.", "{w} は「{x}」のように読みます(大文字のところを強く)。"),
        ("Sure! Here's an example: \"{x}\"", "いいよ! 例文:「{x}」"),
    ]


def english_lines() -> List[str]:
    """自己診断で文法の決まりに当てる英文。"""
    out = list(sentences_with_ja())
    for w in list(EXAMPLES)[:5]:
        a = example_answer(w)
        if a:
            out.append(a[0][0])
    for w in ("go", "play", "study", "stop"):
        a = past_tense_answer(w)
        if a:
            out.append(a[0])
    for w in ("child", "fish", "box", "city", "advice"):
        a = plural_answer(w)
        if a:
            out.append(a[0])
    return out
