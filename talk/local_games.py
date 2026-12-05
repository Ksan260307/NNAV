"""ローカル版のことばのゲーム: なぞなぞ・20 の質問・早口言葉・ならべかえ・クイズの種類。

ゲームの進み方(どのゲームの何問目か・点数)は local_llm の self.game / self.scores に入れる。
ここには材料と、答え合わせの関数だけを置く。文にはすべて日本語訳をつける。
"""

from __future__ import annotations

import difflib
import random
import re
from typing import Dict, List, Sequence, Tuple

from . import local_talk as lt
from . import local_words as lw

Pair = Tuple[str, str]

# ---------------------------------------------------------------------------
# ゲームを選ぶ
# ---------------------------------------------------------------------------
GAMES: List[Tuple[str, str, Pair]] = [
    # (種類, 選ぶ言葉, 名前)
    ("chain", r"\b(?:word chain|shiritori|chain)\b|しりとり", ("word chain", "しりとり")),
    ("quiz", r"\b(?:quiz|vocabulary|words? quiz)\b|クイズ", ("word quiz", "単語クイズ")),
    ("twenty", r"\b(?:20|twenty) questions?\b|\b(?:20|twenty)\b|20 の質問|二十の扉", ("20 questions", "20 の質問")),
    ("riddle", r"\briddles?\b|なぞなぞ", ("riddles", "なぞなぞ")),
    ("twister", r"\btongue[- ]?twisters?\b|\btwisters?\b|早口言葉", ("tongue twisters", "早口言葉")),
    ("anagram", r"\banagrams?\b|\bunscramble\b|\bscrambled?\b|ならべかえ|並べ替え|並び替え", ("unscramble", "ならべかえ")),
]
MENU: Pair = ("Sure! Which game? Word chain, a word quiz, 20 questions, riddles, tongue twisters, or unscramble?",
              "いいよ! どのゲームにする? しりとり・単語クイズ・20 の質問・なぞなぞ・早口言葉・ならべかえ?")
ANY_GAME = re.compile(r"\b(?:you (?:choose|pick|decide)|anything|any(?: one)?|random|whatever|surprise me|i don'?t mind)\b|"
                      r"なんでも|何でも|おまかせ", re.I)


def pick_game(text: str) -> str:
    """ゲームの名前を言った(なければ "")。"""
    for kind, rx, _name in GAMES:
        if re.search(rx, text, re.I):
            return kind
    return ""


# ---------------------------------------------------------------------------
# なぞなぞ
# ---------------------------------------------------------------------------
RIDDLES: List[Dict[str, object]] = [
    {"q": ("What has hands but can't clap?", "手があるのに拍手できないものは?"), "a": ("A clock!", "時計!"),
     "ok": ["clock", "watch", "clocks"], "hint": ("It tells you the time.", "時間を教えてくれるよ。")},
    {"q": ("What has to be broken before you can use it?", "使う前に割らないといけないものは?"), "a": ("An egg!", "卵!"),
     "ok": ["egg", "eggs"], "hint": ("You can find it in the kitchen. Chickens make it.", "台所にあるよ。ニワトリが産むもの。")},
    {"q": ("What gets wetter the more it dries?", "乾かせば乾かすほど、ぬれていくものは?"), "a": ("A towel!", "タオル!"),
     "ok": ["towel", "towels"], "hint": ("You use it after a bath.", "おふろのあとに使うよ。")},
    {"q": ("What goes up but never comes down?", "上がるけれど、決して下がらないものは?"), "a": ("Your age!", "年齢!"),
     "ok": ["age", "my age", "your age"], "hint": ("It changes on your birthday.", "誕生日に変わるよ。")},
    {"q": ("What can you catch but not throw?", "つかまえられる(catch)けど、投げられないものは?"), "a": ("A cold!", "風邪!(catch a cold = 風邪をひく)"),
     "ok": ["cold", "a cold"], "hint": ("It makes you sneeze.", "くしゃみが出るよ。")},
    {"q": ("What has a neck but no head?", "首(neck)はあるのに頭がないものは?"), "a": ("A bottle!", "びん!(びんの首)"),
     "ok": ["bottle", "bottles"], "hint": ("You can put water in it.", "水を入れられるよ。")},
    {"q": ("What has an eye but cannot see?", "目(eye)があるのに見えないものは?"), "a": ("A needle!", "針!(針の穴 = eye)"),
     "ok": ["needle", "needles"], "hint": ("You use it with thread.", "糸と一緒に使うよ。")},
    {"q": ("What is full of holes but still holds water?", "穴だらけなのに水をためられるものは?"), "a": ("A sponge!", "スポンジ!"),
     "ok": ["sponge", "sponges"], "hint": ("You use it to wash dishes.", "お皿を洗うときに使うよ。")},
    {"q": ("What runs but never walks?", "走る(run)けれど、決して歩かないものは?"), "a": ("Water!", "水!(水が流れる = water runs)"),
     "ok": ["water", "river", "a river", "rivers", "nose", "a tap"], "hint": ("You drink it every day.", "毎日飲むものだよ。")},
    {"q": ("What has legs but doesn't walk?", "脚があるのに歩かないものは?"), "a": ("A table!", "テーブル!"),
     "ok": ["table", "chair", "desk", "tables", "chairs", "bed"], "hint": ("You eat dinner on it.", "その上で夕ごはんを食べるよ。")},
    {"q": ("What can travel around the world while staying in a corner?", "すみっこにいたまま世界を旅できるものは?"),
     "a": ("A stamp!", "切手!"), "ok": ["stamp", "stamps"], "hint": ("You put it on a letter.", "手紙にはるよ。")},
    {"q": ("The more you take, the more you leave behind. What are they?", "とればとるほど、あとに残していくものは?"),
     "a": ("Footsteps!", "足あと!(take steps = 歩く)"), "ok": ["footsteps", "steps", "footprints", "footstep"],
     "hint": ("You make them when you walk.", "歩くとできるよ。")},
    {"q": ("What has words but never speaks?", "言葉があるのに、決して話さないものは?"), "a": ("A book!", "本!"),
     "ok": ["book", "books", "dictionary", "newspaper", "letter"], "hint": ("You can find it in a library.", "図書館にあるよ。")},
    {"q": ("What month has 28 days?", "28 日がある月は?"), "a": ("All of them!", "全部!(どの月にも 28 日はある)"),
     "ok": ["all", "all of them", "every month", "all months", "every one"], "hint": ("Think about it carefully. Not just February!",
                                                                                  "よく考えて。2 月だけじゃないよ!")},
    {"q": ("What has a head and a tail but no body?", "頭(表)としっぽ(裏)があるのに体がないものは?"), "a": ("A coin!", "コイン!"),
     "ok": ["coin", "coins", "a coin"], "hint": ("You use it to pay.", "お金を払うときに使うよ。")},
    {"q": ("What can you hold without touching it?", "さわらずに持てる(hold)ものは?"), "a": ("Your breath!", "息!(hold your breath = 息を止める)"),
     "ok": ["breath", "your breath", "my breath", "a conversation", "a party", "a meeting"],
     "hint": ("You do it under water.", "水の中でするよ。")},
    {"q": ("What building has the most stories?", "いちばん多く story(階・物語)があるたてものは?"), "a": ("A library!", "図書館!(story = 物語・階)"),
     "ok": ["library", "libraries", "a library"], "hint": ("You can borrow books there.", "そこで本を借りられるよ。")},
    {"q": ("I'm tall when I'm young and short when I'm old. What am I?", "若いときは背が高くて、年をとると低くなるものは?"),
     "a": ("A candle!", "ろうそく!"), "ok": ["candle", "candles", "a candle", "pencil"], "hint": ("It gives light.", "明かりになるよ。")},
    {"q": ("What belongs to you, but other people use it more than you?", "あなたのものなのに、ほかの人のほうがよく使うものは?"),
     "a": ("Your name!", "あなたの名前!"), "ok": ["name", "my name", "your name"], "hint": ("People call you with it.", "みんながあなたを呼ぶときに使うよ。")},
    {"q": ("What goes up and down but doesn't move?", "上がったり下がったりするのに、動かないものは?"), "a": ("Stairs!", "階段!"),
     "ok": ["stairs", "staircase", "steps", "a staircase"], "hint": ("You find them in a house with two floors.", "2 階建ての家にあるよ。")},
    {"q": ("Where does today come before yesterday?", "today が yesterday より前に来るのはどこ?"), "a": ("In the dictionary!", "辞書の中!(t は y より前)"),
     "ok": ["dictionary", "the dictionary", "in the dictionary", "a dictionary"], "hint": ("Think about the ABCs.", "アルファベット順で考えてみて。")},
    {"q": ("What kind of band never plays music?", "音楽を演奏しないバンドは?"), "a": ("A rubber band!", "輪ゴム!(rubber band)"),
     "ok": ["rubber band", "rubber bands", "a rubber band", "hair band"], "hint": ("It's small and stretchy.", "小さくて、よくのびるよ。")},
]


def riddle_ok(i: int, text: str) -> bool:
    ok = RIDDLES[i % len(RIDDLES)]["ok"]  # type: ignore[index]
    low = " " + " ".join(re.findall(r"[a-z]+", text.lower())) + " "
    return any(f" {a} " in low for a in ok)  # type: ignore[union-attr]


# ---------------------------------------------------------------------------
# 早口言葉
# ---------------------------------------------------------------------------
TWISTERS: List[Pair] = [
    ("She sells seashells by the seashore.", "s と sh の音を言い分けよう。"),
    ("Peter Piper picked a peck of pickled peppers.", "p の音で、くちびるをはじくように。"),
    ("Red lorry, yellow lorry.", "r と l の練習。lorry はトラックのこと。"),
    ("Unique New York, unique New York.", "ユニーク・ニューヨークを速く 3 回!"),
    ("Toy boat, toy boat, toy boat.", "かんたんそうで、速く言うと難しい!"),
    ("Fresh fried fish, fresh fried fish.", "f と fr の音。下くちびるを上の歯に当てて。"),
    ("I scream, you scream, we all scream for ice cream.", "I scream と ice cream は同じように聞こえるね。"),
    ("A big black bug bit a big black bear.", "b の音の練習。"),
    ("Three free throws.", "th(舌を歯ではさむ)と fr の区別。"),
    ("Red leather, yellow leather.", "r と l、th の練習。"),
    ("Thin sticks, thick bricks.", "th と s の区別。"),
    ("Six slippery snails slid slowly seaward.", "s と sl の音。"),
    ("Truly rural, truly rural.", "r と l が続く、とても難しい早口言葉!"),
    ("Green glass globes glow greenly.", "gr と gl の区別。"),
    ("Can you can a can as a canner can can a can?", "can(できる)と can(缶づめにする)の言葉あそび。"),
    ("Willy's real rear wheel.", "w・r・l がまざった難しい言葉。"),
]


def twister_score(target: str, said: str) -> float:
    a = re.findall(r"[a-z']+", target.lower())
    b = re.findall(r"[a-z']+", said.lower())
    if not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


# ---------------------------------------------------------------------------
# ならべかえ
# ---------------------------------------------------------------------------
def anagram_words() -> List[Tuple[str, str]]:
    out = []
    for en, ja in lt.GLOSSARY.items():
        if re.fullmatch(r"[a-z]{4,7}", en) and not re.search(r"[・、〜(]", ja) and len(ja) <= 7:
            out.append((en, ja))
    return out


def scramble(word: str, rng: random.Random) -> str:
    letters = list(word)
    for _ in range(12):
        rng.shuffle(letters)
        s = "".join(letters)
        if s != word and s not in lt.GLOSSARY:
            return s
    return word[::-1] if word[::-1] != word else word


# ---------------------------------------------------------------------------
# 20 の質問(ナビが思いうかべたものを、はい・いいえの質問で当てる)
# ---------------------------------------------------------------------------
# (名前(別名), 日本語, 特徴, ヒント)
THINGS: List[Tuple[str, str, str, List[Pair]]] = [
    ("cat|kitten", "猫", "animal pet four_legs legs fur small tail home jump climb night cute",
     [("It's an animal.", "動物だよ。"), ("Many people keep it as a pet.", "ペットとして飼う人が多いよ。"), ("It says \"meow.\"", "「ニャー」と鳴くよ。")]),
    ("dog|puppy", "犬", "animal pet four_legs legs fur tail home cute run fast",
     [("It's an animal.", "動物だよ。"), ("Many people keep it as a pet.", "ペットとして飼う人が多いよ。"), ("It says \"woof.\"", "「ワン」と鳴くよ。")]),
    ("rabbit|bunny", "うさぎ", "animal pet four_legs legs fur small jump white soft cute",
     [("It's an animal.", "動物だよ。"), ("It has long ears.", "耳が長いよ。"), ("It likes carrots.", "にんじんが好きだよ。")]),
    ("elephant", "ゾウ", "animal big four_legs legs zoo gray heavy",
     [("It's an animal.", "動物だよ。"), ("It's very big.", "とても大きいよ。"), ("It has a long nose.", "鼻が長いよ。")]),
    ("giraffe", "キリン", "animal big tall four_legs legs zoo yellow brown long_neck",
     [("It's an animal.", "動物だよ。"), ("You can see it at the zoo.", "動物園で見られるよ。"), ("It has a very long neck.", "首がとても長いよ。")]),
    ("penguin", "ペンギン", "animal bird legs swim water cold zoo black white cute",
     [("It's an animal.", "動物だよ。"), ("It's a bird, but it can't fly.", "鳥だけど飛べないよ。"), ("It lives in cold places.", "寒いところにいるよ。")]),
    ("panda", "パンダ", "animal big four_legs legs fur zoo black white cute",
     [("It's an animal.", "動物だよ。"), ("It's black and white.", "白と黒だよ。"), ("It eats bamboo.", "竹を食べるよ。")]),
    ("lion", "ライオン", "animal big four_legs legs fur zoo tail dangerous yellow brown fast",
     [("It's an animal.", "動物だよ。"), ("It's dangerous.", "危ないよ。"), ("It's called the king of animals.", "動物の王さまと呼ばれるよ。")]),
    ("dolphin", "イルカ", "animal swim water sea big gray smart fast",
     [("It's an animal.", "動物だよ。"), ("It lives in the sea.", "海にすんでいるよ。"), ("It's very smart.", "とても頭がいいよ。")]),
    ("owl", "フクロウ", "animal bird fly legs night small brown",
     [("It's an animal.", "動物だよ。"), ("It can fly.", "飛べるよ。"), ("It's awake at night.", "夜に起きているよ。")]),
    ("frog", "カエル", "animal small jump water swim green legs four_legs",
     [("It's an animal.", "動物だよ。"), ("It's green.", "緑色だよ。"), ("It can jump very well.", "ジャンプが得意だよ。")]),
    ("horse", "馬", "animal big four_legs legs fur farm tail fast brown ride",
     [("It's an animal.", "動物だよ。"), ("People can ride it.", "人が乗れるよ。"), ("It runs very fast.", "とても速く走るよ。")]),
    ("shark", "サメ", "animal fish swim water sea big gray dangerous fast",
     [("It's an animal.", "動物だよ。"), ("It lives in the sea.", "海にすんでいるよ。"), ("It has many sharp teeth.", "するどい歯がたくさんあるよ。")]),
    ("banana", "バナナ", "food fruit sweet yellow long plant",
     [("It's a food.", "食べ物だよ。"), ("It's a fruit.", "果物だよ。"), ("It's yellow and long.", "黄色くて長いよ。")]),
    ("apple", "りんご", "food fruit sweet red round plant",
     [("It's a food.", "食べ物だよ。"), ("It's a fruit.", "果物だよ。"), ("It's red and round.", "赤くて丸いよ。")]),
    ("strawberry|strawberries", "いちご", "food fruit sweet red small plant",
     [("It's a food.", "食べ物だよ。"), ("It's a small red fruit.", "小さくて赤い果物だよ。"), ("It's often on a cake.", "よくケーキにのっているよ。")]),
    ("watermelon", "すいか", "food fruit sweet big round green red summer plant heavy",
     [("It's a food.", "食べ物だよ。"), ("It's a big fruit.", "大きな果物だよ。"), ("People eat it in summer.", "夏に食べるよ。")]),
    ("sushi", "おすし", "food japanese fish rice",
     [("It's a food.", "食べ物だよ。"), ("It's Japanese food.", "日本の食べ物だよ。"), ("It's rice with fish.", "ごはんと魚だよ。")]),
    ("ramen", "ラーメン", "food japanese noodles hot soup cooked",
     [("It's a food.", "食べ物だよ。"), ("It's hot.", "熱いよ。"), ("It's a noodle soup.", "めんのスープだよ。")]),
    ("ice cream", "アイスクリーム", "food sweet cold summer white soft",
     [("It's a food.", "食べ物だよ。"), ("It's cold and sweet.", "冷たくて甘いよ。"), ("People love it in summer.", "夏に人気だよ。")]),
    ("pizza", "ピザ", "food hot round cooked cheese",
     [("It's a food.", "食べ物だよ。"), ("It's round.", "丸いよ。"), ("It has cheese on it.", "チーズがのっているよ。")]),
    ("egg|eggs", "卵", "food white round small cooked",
     [("It's a food.", "食べ物だよ。"), ("It's white.", "白いよ。"), ("Chickens make it.", "ニワトリが産むよ。")]),
    ("carrot|carrots", "にんじん", "food vegetable orange long plant",
     [("It's a food.", "食べ物だよ。"), ("It's a vegetable.", "野菜だよ。"), ("It's orange. Rabbits like it.", "オレンジ色で、うさぎが好きだよ。")]),
    ("chocolate", "チョコレート", "food sweet brown",
     [("It's a food.", "食べ物だよ。"), ("It's sweet.", "甘いよ。"), ("It's brown.", "茶色いよ。")]),
    ("smartphone|phone|cell phone|mobile phone", "スマホ", "thing machine electric small carry daily black",
     [("It's a thing.", "ものだよ。"), ("You use it every day.", "毎日使うよ。"), ("You can call people with it.", "電話をかけられるよ。")]),
    ("umbrella", "かさ", "thing carry long rain",
     [("It's a thing.", "ものだよ。"), ("You use it outside.", "外で使うよ。"), ("You use it on rainy days.", "雨の日に使うよ。")]),
    ("bicycle|bike", "自転車", "thing vehicle wheels ride",
     [("It's a thing.", "ものだよ。"), ("You can ride it.", "乗れるよ。"), ("It has two wheels.", "車輪が 2 つあるよ。")]),
    ("car", "車", "thing vehicle wheels ride big machine fast heavy",
     [("It's a thing.", "ものだよ。"), ("You can ride in it.", "乗れるよ。"), ("It has four wheels.", "車輪が 4 つあるよ。")]),
    ("piano", "ピアノ", "thing music big heavy black white home",
     [("It's a thing.", "ものだよ。"), ("It makes music.", "音楽を奏でるよ。"), ("It has black and white keys.", "白と黒の鍵盤があるよ。")]),
    ("book", "本", "thing paper carry school write",
     [("It's a thing.", "ものだよ。"), ("It's made of paper.", "紙でできているよ。"), ("You read it.", "読むものだよ。")]),
    ("pencil", "えんぴつ", "thing write small carry school long",
     [("It's a thing.", "ものだよ。"), ("You use it at school.", "学校で使うよ。"), ("You write with it.", "それで書くよ。")]),
    ("television|tv", "テレビ", "thing machine electric home big black",
     [("It's a thing.", "ものだよ。"), ("It's in many homes.", "多くの家にあるよ。"), ("You watch shows on it.", "番組を見るものだよ。")]),
]

# 質問の言葉 → 特徴(はじめに合ったもの)
FEATURES: List[Tuple[str, str]] = [
    (r"\banimals?\b|\bliving\b|\balive\b", "animal"), (r"\bfoods?\b|\beat (?:it|them)\b|\bedible\b|\bcan (?:you|i|we) eat\b", "food"),
    (r"\bfruits?\b", "fruit"), (r"\bvegetables?\b", "vegetable"), (r"\bjapanese\b|\bfrom japan\b", "japanese"),
    (r"\bfly\b|\bwings?\b", "fly"), (r"\bbirds?\b", "bird"), (r"\bfish\b", "fish"),
    (r"\bswim\b|\bin (?:the )?water\b|\bunder ?water\b", "swim"), (r"\b(?:sea|ocean)\b", "sea"),
    (r"\bpets?\b", "pet"), (r"\bfour legs\b", "four_legs"), (r"\blegs?\b", "legs"), (r"\bfur\b|\bfluffy\b|\bhairy\b", "fur"),
    (r"\btails?\b", "tail"), (r"\bjump\b", "jump"), (r"\bclimb\b", "climb"), (r"\bat night\b|\bnocturnal\b", "night"),
    (r"\bzoo\b", "zoo"), (r"\bfarm\b", "farm"), (r"\bdangerous\b|\bscary\b|\bbite\b", "dangerous"), (r"\bsmart\b|\bclever\b", "smart"),
    (r"\blong neck\b|\bneck\b", "long_neck"), (r"\btall\b", "tall"), (r"\bcute\b", "cute"),
    (r"\bbig\b|\blarge\b|\bhuge\b|\bbigger than\b", "big"), (r"\bsmall\b|\blittle\b|\btiny\b|\bsmaller than\b", "small"),
    (r"\bheavy\b", "heavy"), (r"\bsweet\b", "sweet"), (r"\bhot\b|\bwarm\b", "hot"), (r"\bcold\b|\bcool\b|\bfrozen\b", "cold"),
    (r"\bnoodles?\b", "noodles"), (r"\bsoup\b", "soup"), (r"\bcheese\b", "cheese"), (r"\brice\b", "rice"),
    (r"\bcook(?:ed)?\b|\bbake[d]?\b|\bfry\b|\bfried\b", "cooked"), (r"\bsoft\b", "soft"),
    (r"\bred\b", "red"), (r"\byellow\b", "yellow"), (r"\bgreen\b", "green"), (r"\bwhite\b", "white"), (r"\bblack\b", "black"),
    (r"\bbrown\b", "brown"), (r"\borange\b", "orange"), (r"\bgr[ae]y\b", "gray"), (r"\bround\b|\bcircle\b", "round"),
    (r"\blong\b", "long"), (r"\bsummer\b", "summer"), (r"\brain\b|\brainy\b", "rain"), (r"\bplants?\b|\bgrow\b|\btrees?\b", "plant"),
    (r"\bthings?\b|\bobjects?\b|\bitem\b|\bman-?made\b", "thing"), (r"\bmachines?\b|\belectric\b|\bbattery\b|\bplug\b", "machine"),
    (r"\belectronic\b|\bscreen\b", "electric"), (r"\bvehicle\b|\btransport\b|\bride\b|\bdrive\b|\bget on\b", "ride"),
    (r"\bwheels?\b", "wheels"), (r"\bcarry\b|\bpocket\b|\bbag\b|\bhold it\b", "carry"),
    (r"\bevery ?day\b|\bdaily\b", "daily"), (r"\bmusic\b|\bsounds?\b|\bplay music\b", "music"),
    (r"\bpaper\b|\bread it\b", "paper"), (r"\bwrite\b|\bdraw\b", "write"), (r"\bschool\b|\bclass(?:room)?\b|\bstudents?\b", "school"),
    (r"\bat home\b|\bin (?:the|my|your) house\b|\bhome\b|\binside\b", "home"), (r"\bfast\b|\bquick\b", "fast"),
]
TWENTY_HELP: Pair = ("Ask me yes-or-no questions, like \"Is it an animal?\" or \"Can it fly?\"",
                     "「Is it an animal?」「Can it fly?」のような、はい・いいえで答えられる質問をしてね。")


def thing_names(i: int) -> List[str]:
    return THINGS[i % len(THINGS)][0].split("|")


def guess_of(text: str) -> str:
    """名前を言って当てようとした(Is it a cat? / cat? / A cat!)。用意したものの名前ならその名前。"""
    low = " " + " ".join(re.findall(r"[a-z]+", text.lower())) + " "
    best = ""
    for names, _ja, _f, _h in THINGS:
        for n in names.split("|"):
            if f" {n} " in low and len(n) > len(best):
                best = n
    return best


def feature_of(text: str) -> str:
    low = text.lower()
    for rx, f in FEATURES:
        if re.search(rx, low):
            return f
    return ""


def twenty_answer(i: int, text: str) -> Tuple[str, str]:
    """(結果, 名前)。結果は right(当たり) / wrong(はずれの名前) / yes / no / unknown。"""
    names, _ja, feats, _h = THINGS[i % len(THINGS)]
    g = guess_of(text)
    if g:
        return ("right" if g in names.split("|") else "wrong"), g
    f = feature_of(text)
    if not f:
        return "unknown", ""
    have = set(feats.split())
    if f == "four_legs" and "legs" in have and "four_legs" not in have and "bird" in have:
        return "no", f
    return ("yes" if f in have else "no"), f


# ---------------------------------------------------------------------------
# クイズの種類
# ---------------------------------------------------------------------------
QUIZ_KINDS: List[Tuple[str, str, Pair]] = [
    ("past", r"\b(?:irregular verbs?|past tense|past forms?|verbs?)\b|過去形|不規則動詞|動詞", ("past tense", "過去形")),
    ("opposite", r"\b(?:opposites?|antonyms?)\b|反対|反意語|対義語", ("opposites", "反対の言葉")),
    ("plural", r"\bplurals?\b|複数形", ("plurals", "複数形")),
    ("vocab", r"\b(?:vocabulary|words?|meaning)\b|単語|意味", ("words", "単語")),
]


def quiz_kind(text: str) -> str:
    for kind, rx, _n in QUIZ_KINDS:
        if re.search(rx, text, re.I):
            return kind
    return ""


def quiz_item(kind: str, rng: random.Random, avoid: Sequence[str] = ()) -> Dict[str, object]:
    """クイズ 1 問 {kind, q(英語, 日本語), answers, show}。"""
    if kind == "past":
        verbs = [v for v in lw.IRREGULAR_VERBS if v not in avoid and v not in ("be",)]
        v = rng.choice(verbs)
        past, pp, ja = lw.IRREGULAR_VERBS[v]
        answers = [x.strip() for x in past.split("/")]
        return {"kind": kind, "q": (f"What's the past tense of \"{v}\"?", f"「{v}」({ja})の過去形は?"), "answers": answers,
                "show": past, "word": v}
    if kind == "opposite":
        pool = [w for w in lw.ANTONYMS if w in lt.GLOSSARY and w not in avoid and len(w) >= 3]
        w = rng.choice(pool)
        return {"kind": kind, "q": (f"What's the opposite of \"{w}\"?", f"「{w}」の反対の言葉は?"), "answers": lw.ANTONYMS[w],
                "show": lw.ANTONYMS[w][0], "word": w}
    if kind == "plural":
        pool = [n for n, (p, _j) in lw.IRREGULAR_PLURALS.items() if n not in avoid and "/" not in p]
        n = rng.choice(pool)
        p, ja = lw.IRREGULAR_PLURALS[n]
        return {"kind": kind, "q": (f"What's the plural of \"{n}\"?", f"「{n}」({ja})の複数形は?"), "answers": [p], "show": p,
                "word": n}
    pool = [(en, ja) for en, ja in lt.GLOSSARY.items() if re.fullmatch(r"[a-z]{3,8}", en)
            and not re.search(r"[・、〜(]", ja) and len(ja) <= 6 and en not in avoid]
    en, ja = rng.choice(pool)
    return {"kind": "vocab", "q": (f"Quiz time! What's \"{ja}\" in English?", f"クイズ!「{ja}」は英語で何て言う?"), "answers": [en],
            "show": en, "word": en, "ja": ja}


def quiz_ok(item: Dict[str, object], text: str) -> bool:
    toks = re.findall(r"[a-zA-Z]+", text.lower())
    answers = [str(a).lower() for a in item.get("answers", [])]  # type: ignore[union-attr]
    if item.get("kind") == "vocab":
        cands = [c for t in toks for c in lt.lemma_candidates(t)]
        return any(a in cands for a in answers)
    return any(a in toks for a in answers)


# ---------------------------------------------------------------------------
# 決まった文(翻訳ボタン・自己診断)
# ---------------------------------------------------------------------------
GAME_TEXT: Dict[str, Pair] = {
    "menu_left": ("Okay! Let's just chat, then.", "わかった! じゃあ、おしゃべりしよう。"),
    "left": ("Okay, let's take a break from the game.", "わかった、ゲームはひと休みしよう。"),
    "again": ("Want to play again?", "もう一回やる?"),
    "next": ("Want another one?", "もう 1 問やる?"),
    "riddle_start": ("Here's a riddle for you!", "なぞなぞだよ!"),
    "riddle_right": ("That's right! Great thinking!", "正解! よく考えたね!"),
    "riddle_wrong": ("Good guess, but that's not it. Try again, or say \"hint\"!", "いい線だけど、ちがうよ。もう一度か、「hint」と言ってね!"),
    "riddle_more": ("Want another riddle?", "もう 1 つなぞなぞやる?"),
    "twenty_start": ("Let's play 20 questions! I'm thinking of something. It's an animal, a food, or a thing.",
                     "20 の質問をしよう! あるものを思いうかべたよ。動物か、食べ物か、ものだよ。"),
    "twenty_yes": ("Yes!", "うん、そう!"),
    "twenty_no": ("No.", "ちがうよ。"),
    "twenty_unknown": ("Hmm, I can't answer that one.", "うーん、それには答えられないな。"),
    "twister_start": ("Here's a tongue twister! Try typing or saying it fast:", "早口言葉だよ! 速く打つか、言ってみて:"),
    "twister_perfect": ("Perfect! You said it all!", "完璧! 全部言えたね!"),
    "twister_close": ("Almost! Try it once more, a little slower.", "おしい! もう一度、少しゆっくり言ってみて。"),
    "twister_try": ("Nice try! Say it slowly first, then faster.", "いい挑戦! まずゆっくり、それから速く言ってみて。"),
    "twister_more": ("Want another one?", "もう 1 つやる?"),
    # 遊び方を聞かれたとき(What should I say? / How do I play?)
    "help_chain": ("Say an English word that starts with the last letter of my word!",
                   "わたしの言葉の最後の文字で始まる英単語を言ってね!"),
    "help_quiz": ("Just tell me the answer in English! You can say \"hint\" or \"I give up\", too.",
                  "英語で答えてね!「hint」や「I give up」も言えるよ。"),
    "help_riddle": ("Guess the answer to my riddle! You can say \"hint\" or \"I give up\", too.",
                    "なぞなぞの答えを考えてね!「hint」や「I give up」も言えるよ。"),
    "help_twister": ("Try saying the tongue twister fast! Say \"next\" for another one.",
                     "早口言葉を速く言ってみて!「next」で別の早口言葉になるよ。"),
    "help_anagram": ("Put the letters in the right order to make a word! You can say \"hint\" or \"I give up\", too.",
                     "文字をならべかえて、単語を作ってね!「hint」や「I give up」も言えるよ。"),
    "twister_other": ("Ha, that's a different tongue twister! You know it well. Now try this one:",
                      "あはは、それは別の早口言葉だね! よく知ってるね。じゃあ、こっちを言ってみて:"),
    "anagram_right": ("Correct! Nice job!", "正解! すごいね!"),
    "anagram_wrong": ("Not quite. Try again!", "ちょっとちがうよ。もう一度!"),
    "give_up": ("No problem!", "大丈夫!"),
    "quiz_wrong": ("Not quite!", "ちょっとちがうよ!"),
}
JOKES_DONE: Pair = ("That's all my jokes for now! Want to hear them again from the start?", "ジョークはこれで全部! 最初からもう一度聞く?")


def sentences_with_ja() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for r in RIDDLES:
        for k in ("q", "a", "hint"):
            en, ja = r[k]  # type: ignore[misc]
            out.setdefault(en, ja)
    for en, ja in TWISTERS:
        out.setdefault(en, ja)
    for _n, _j, _f, hints in THINGS:
        for en, ja in hints:
            out.setdefault(en, ja)
    for en, ja in list(GAME_TEXT.values()) + [MENU, TWENTY_HELP, JOKES_DONE]:
        out.setdefault(en, ja)
    return out


def templates_with_ja() -> List[Pair]:
    return [
        ("Hint: {x}", "ヒント: {x}"),
        ("It was {x}! I was thinking of {o}.", "答えは {x}! わたしが思いうかべていたのは {o} だよ。"),
        ("You got it! It's {x}! You needed {n} questions.", "当たり! 答えは {x}! {n} 問で当てたね。"),
        ("No, it's not {x}. That's question {n}.", "ちがうよ、{x} じゃない。これで {n} 問目。"),
        ("Yes! That's question {n}.", "うん、そう! これで {n} 問目。"),
        ("No. That's question {n}.", "ちがうよ。これで {n} 問目。"),
        ("Unscramble these letters: \"{x}\"", "文字をならべかえて単語にしてね:「{x}」"),
        ("Hint: it means \"{x}\" in Japanese.", "ヒント: 日本語で「{x}」という意味だよ。"),
        ("Hint: it starts with \"{x}\".", "ヒント:「{x}」で始まるよ。"),
        ("The answer was \"{x}\".", "答えは「{x}」だよ。"),
        ("The answer is \"{x}\".", "答えは「{x}」だよ。"),
        ("Correct! \"{x}\" is right!", "正解!「{x}」で合ってるよ!"),
        ("Score: {x} out of {n}.", "点数: {n} 問中 {x} 問正解。"),
        ("Sure! Let's play {x}!", "いいよ! {x} をしよう!"),
        ("What's the past tense of \"{x}\"?", "「{x}」の過去形は?"),
        ("What's the opposite of \"{x}\"?", "「{x}」の反対の言葉は?"),
        ("What's the plural of \"{x}\"?", "「{x}」の複数形は?"),
    ]


def english_lines() -> List[str]:
    return [en for en in sentences_with_ja()]
