"""長期記憶。

旧エンジンの事実ストア (navi/facts.py) の設計を引き継ぐ。

  * 一度で覚える       … 統計ではなく記憶。1 回言われれば次のターンから使う
  * 訂正が通る         … 値が 1 つに定まる関係(名前・出身…)は言い直しが勝つ
  * 矛盾は消さない     … 古い値は previous に残し「前はこうだった」と言える
  * 確信度             … 言われた回数 x 新しさ(声から 1 回聞いただけの値は低め)

旧エンジンは格助詞から事実を取り出していたが、ここでは会話の振り返りで
Claude が抽出した (subject, key, value) を受け取る。項目名の言い換え・似た値は
memory_rules.py の決まりでまとめる(「job」と「occupation」、「dog」と「a dog」)。

ほかに、英会話アプリとしての記憶を持つ。

  english   … ユーザーの英語: 推定レベル(多数決)、繰り返すミスと、正しく使えた回数(続けて 3 回で克服)、
              練習の的、上手に使えた表現、教わった表現の復習の予定(間隔をあけて使い直す)、
              使った英単語(語彙)、1 日ごとの記録(連続日数)、発話の長さ・日本語の割合・質問する割合
  self      … ナビ自身: 会話の中で育った好み・苦手・口癖・考え・性格(話した量に応じて薄れる。あなたが固定・
              追加もできる)と自己像(段階つきの前の自己像)・成長日記・見た夢
  episodes  … 睡眠中に要約された「一緒に話したこと」の思い出(1 日 1 つ。日付・話題つき)と、ふたりの名場面
  hours     … あなたがよく話す時間帯(1 時間ごとの発言数。少しずつ薄れる)
  followups … あなたが話した予定やできごと(日付つき)。前は応援し、過ぎたら「どうだった?」と聞く
  topics    … 話題ごとの乗り方(回数・発話の長さ・気持ち)
  style     … 👍 / 👎 から学んだ、あなたの好きな話し方
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import memory_rules as rules

SUBJECTS = ("user", "navi")
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
MEMORY_VERSION = 3
DAY = 86400.0
REVIEW_DAYS = (1, 3, 7, 14, 30)    # 教わった表現を使い直す間隔(日)。5 回使い直したら卒業
STYLE_TEXT = {                      # 話し方の好み(指示に入れる言い方)
    "long": ("longer, richer replies", "long replies (keep them short)"),
    "short": ("short, snappy replies", "replies that are too short (say a bit more)"),
    "question": ("being asked a question at the end", "too many questions (share your own thoughts more)"),
    "teach": ("learning new phrases from you", "phrase teaching (do it less)"),
    "self": ("hearing your own opinions and feelings", "too much talk about yourself"),
}


def _day_key(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _norm(s: str) -> str:
    return " ".join(str(s).strip().split())


def _k(s: str) -> str:
    return _norm(s).lower().replace(" ", "_")


def _f(v: Any, default: float = 0.0) -> float:
    """読み込んだ値を数に(読めない・無限大なら default)。"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


@dataclass
class Fact:
    subject: str           # "user" / "navi"
    key: str               # "name", "job", "likes", "hometown" ...
    value: str
    functional: bool       # 値が 1 つに定まる関係か(名前は 1 つ、好物は複数)
    turn: int = 0
    ts: float = field(default_factory=time.time)
    count: float = 1.0
    previous: List[str] = field(default_factory=list)
    source: str = "text"   # "text" / "voice"(聞き取り)/ "you"(成長画面で直した)/ "settings"
    first_ts: float = 0.0  # 最初に覚えた時刻
    expires: float = 0.0   # 予定など時間の決まったことの期限(0 = なし)
    confirmed: bool = False  # あなたが直した・決めた値(声からの振り返りでは上書きしない)
    sensitive: bool = False  # デリケートな話(ナビからは持ち出さない)
    changed_ts: float = 0.0  # 言い直されて値が変わった時刻(最近の変化として聞ける)

    def unsure(self) -> bool:
        """声から 1 回聞いただけ(聞き間違いかもしれない)。"""
        return self.source == "voice" and self.count < 2 and not self.confirmed

    def confidence(self, now_turn: int) -> float:
        recency = 1.0 / (1.0 + max(0, now_turn - self.turn) / 80.0)
        c = (1.0 + math.log1p(self.count)) * (0.35 + 0.65 * recency)
        if self.unsure():
            c *= 0.75                     # 声から 1 回聞いただけ(聞き間違いかもしれない)
        return c + (2.0 if self.confirmed else 0.0)

    def expired(self, now: Optional[float] = None) -> bool:
        return bool(self.expires) and (now or time.time()) > self.expires

    def text(self) -> str:
        who = "User" if self.subject == "user" else "You (Navi)"
        s = f"{who} — {self.key.replace('_', ' ')}: {self.value}"
        if self.previous:
            s += f" (previously: {', '.join(self.previous[-2:])})"
        return s


FACT_FIELDS = {f.name for f in fields(Fact)}


@dataclass
class Mistake:
    pattern: str           # 例 "third-person -s", "articles (a/an/the)"
    wrong: str             # いちばん新しい例
    right: str
    count: float = 1.0
    last_turn: int = 0
    examples: List[List[str]] = field(default_factory=list)   # [wrong, right] 新しい順に最大 3
    first_turn: int = 0
    last_ts: float = 0.0
    ok: int = 0            # 正しく使えた回数
    streak: int = 0        # 最後のミスのあと、続けて正しく使えた回数
    good: str = ""         # 正しく言えた、いちばん新しい文
    last_ok_ts: float = 0.0


MISTAKE_FIELDS = {f.name for f in fields(Mistake)}


def ago(ts: float, now: Optional[float] = None) -> str:
    """「today」「yesterday」「3 days ago」(指示の中で、いつのことかを伝える)。"""
    if not ts:
        return ""
    now = now or time.time()
    days = (datetime.fromtimestamp(now).date() - datetime.fromtimestamp(ts).date()).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 14:
        return f"{days} days ago"
    if days < 60:
        return f"{days // 7} weeks ago"
    return f"{days // 30} months ago"


class Memory:
    MAX_FACTS = 400
    MAX_MISTAKES = 60
    MAX_EXPRESSIONS = 80
    MAX_EPISODES = 60               # 思い出は 1 日 1 つなので、約 2 か月分
    MAX_TRAITS = 30
    MAX_PINS = 10                   # 固定できる個性
    TRAIT_CAP = 10.0                # 個性の強さの上限(1 つだけ強くなりすぎない)
    TRAIT_SPROUT = 1.5              # これ未満は「芽生え」
    TRAIT_CORE = 3.0                # これ以上は「しっかり」(薄れにくい)
    TRAIT_DECAY_TURNS = 30          # この往復数ごとに個性・話題・話し方の好みが薄れる(眠った回数によらない)
    MAX_DREAMS = 10
    MAX_GROWTH_NOTES = 30
    MAX_FOLLOWUPS = 12
    FOLLOWUP_DAYS = 10
    FOLLOWUP_ASKS = 2
    LEVEL_VOTES = 9
    MISTAKE_QUIET_TURNS = 30        # この往復数のあいだ出なかったミスは、眠るたびに薄れる
    MASTERY_STREAK = 3              # 続けてこの回数正しく使えたら、そのミスは克服
    FOLLOWUP_BEFORE_DAYS = 3        # 予定の何日前から「がんばって」と言えるか
    FOLLOWUP_AFTER_DAYS = 3         # 予定が過ぎて何日まで「どうだった?」と聞くか
    MAX_TOPICS = 40
    MAX_MOMENTS = 20
    VOCAB_MAX = 5000
    DAILY_DAYS = 400
    STYLE_MIN_RATINGS = 3           # 話し方の好みは、この回数 👍/👎 されてから使う
    PRAISE_GAP_SEC = 1800.0         # 伸びをほめる指示は、この間をあけて 1 つずつ

    def __init__(self) -> None:
        self.facts: Dict[Tuple[str, str], List[Fact]] = {}
        self.level: str = "unknown"          # CEFR 推定 (A1..C2)
        self.level_history: List[Tuple[int, str]] = []
        self.level_votes: List[str] = []     # 直近の判定(中央値でレベルを決める)
        self.mistakes: Dict[str, Mistake] = {}
        self.resolved: List[Dict[str, Any]] = []   # 直ってきたミス
        self.expressions: List[str] = []     # ユーザーが上手に使えた表現
        self.taught: List[str] = []          # ナビが教えた表現
        self.adopted: List[Dict[str, Any]] = []    # 教わって、自分で使えた表現
        self.learner: Dict[str, float] = {"messages": 0, "words": 0.0, "ja": 0.0, "q": 0.0}
        self.traits: Dict[str, float] = {}   # ナビの性格・好み・口癖 -> 強さ
        self.trait_ts: Dict[str, float] = {}  # 個性が最後に育った時刻
        # 個性の詳しい記録: first(はじめて出た時刻)・n(出た回数)・pin(固定)・src(会話 / 睡眠 / あなた)・core
        self.trait_meta: Dict[str, Dict[str, Any]] = {}
        self._new_core: List[str] = []       # はじめて「しっかり」になった個性(ふたりの歩みに残す)
        self.self_description: str = ""     # 睡眠中に書き直される自己像
        self.self_history: List[Dict[str, Any]] = []   # 前の自己像 {ts, text, level}(古い順)
        self.self_level: int = 0             # いまの自己像を書いた段階
        self.growth_notes: List[Dict[str, Any]] = []   # 成長日記 {ts, text, level}(睡眠のたびに 1 文)
        self.dreams: List[Dict[str, Any]] = []         # 見た夢 {id, ts, text, told}
        self.hours: List[float] = [0.0] * 24           # あなたが話した時間帯(1 時間ごと。少しずつ薄れる)
        self.hours_day = ""
        self.decay_turn = -1                 # 前に個性などを薄めたときの会話の回数(-1 = まだ。navi が決める)
        self.episodes: List[Dict[str, Any]] = []
        self.followups: List[Dict[str, Any]] = []
        # 第 2 弾: 克服・練習の的・復習・語彙・1 日ごとの記録・話題・話し方・名場面・ほめたこと
        self.focus: str = ""                 # 練習の的(ミスの種類の key)
        self.review: Dict[str, Dict[str, Any]] = {}   # 教わった表現の復習の予定(norm_text → 予定)
        self.vocab: Dict[str, int] = {}      # 使った英単語(語幹)→ 初めて使った日(toordinal)
        self.vocab_recent: List[List[Any]] = []        # 最近初めて使った語 [語, 時刻](20 まで)
        self.daily: Dict[str, Dict[str, int]] = {}     # "YYYY-MM-DD" → 発言・英単語・新しい語・ミス・正しく使えた数
        self.topics: Dict[str, Dict[str, float]] = {}  # 話題 → n(回数)・w(発話の長さ)・s(気持ち)・ts
        self.style: Dict[str, float] = {}    # 返事の特徴 → 👍(+)/👎(-) の合計
        self.style_n = 0                     # 話し方の好みに数えた 👍/👎 の数
        self.moments: List[Dict[str, Any]] = []        # ふたりの名場面
        self.praised: List[str] = []         # もうほめた伸び(同じことを 2 度ほめない)
        self.praise_ts = 0.0

    # ------------------------------------------------------------------
    # 事実
    # ------------------------------------------------------------------
    def learn(self, subject: str, key: str, value: str, functional: bool, turn: int,
              source: str = "text", ts: Optional[float] = None,
              sensitive: bool = False) -> Tuple[str, Optional[str]]:
        """覚える。(状態, 説明) を返す。

        状態: "new"(新しく覚えた)/ "changed"(覚え直した)/ "same"(知っていた)/
              "kept"(新しい情報やあなたが直した値を守った)/ "ignored"(覚えない値)
        説明: 覚え直したときの「key: 前 → 今」(画面に出す)
        """
        subject = subject if subject in SUBJECTS else "user"
        key = rules.canonical_key(key, subject)
        value = rules.clean_value(value)
        if not key or len(key) > rules.KEY_LIMIT or rules.is_junk(value):
            return "ignored", None
        now = time.time()
        when = ts or now
        bucket = self.facts.get((subject, key), [])
        functional = rules.is_single(key, functional, bucket[0].functional if bucket else None)
        expires = when + rules.TEMPORAL_DAYS * DAY if rules.is_temporal(key) else 0.0
        mine = source in ("you", "settings")          # あなたが決めた値(成長画面・設定画面)

        def touch(f: Fact) -> None:
            f.count += 1.0
            f.turn = max(f.turn, turn)
            f.ts = max(f.ts, when)
            if expires:
                f.expires = max(f.expires, expires)
            if mine:
                f.confirmed, f.source = True, source
            if sensitive:
                f.sensitive = True

        for f in bucket:
            if rules.same_item(f.value, value):
                touch(f)
                return "same", None
            if rules.covers(f.value, value):          # くわしい言い方になった(soccer → playing soccer)
                if len(rules.tokens(value)) > len(rules.tokens(f.value)) and not (f.confirmed and not mine):
                    f.value = value
                touch(f)
                return "same", None
        if functional and bucket:
            cur = bucket[0]
            if cur.ts > when and not mine:            # 遅れて届いた振り返り: その後に覚えた値を上書きしない
                if not any(rules.same_item(p, value) for p in cur.previous):
                    cur.previous.insert(0, value)
                    del cur.previous[:-5]
                return "kept", None
            if cur.confirmed and source == "voice":    # あなたが直した値は、聞き取りでは変えない
                return "kept", None
            old = cur.value
            cur.previous = [p for p in cur.previous
                            if not rules.same_item(p, old) and not rules.same_item(p, value)] + [old]
            del cur.previous[:-5]
            cur.value, cur.turn, cur.ts, cur.count = value, turn, when, 1.0
            cur.source, cur.confirmed, cur.expires = source, mine, expires
            cur.sensitive = sensitive
            cur.changed_ts = 0.0 if mine else when     # 成長画面で直したのは、暮らしの変化ではない
            return "changed", f"{key}: {old} → {value}"
        note = None
        opp = rules.OPPOSITE_KEYS.get(key)
        if opp:                                       # 好き ↔ 嫌い が変わった
            other = self.facts.get((subject, opp), [])
            gone = [f for f in other if rules.same_item(f.value, value) or rules.covers(f.value, value)]
            if gone:
                other[:] = [f for f in other if f not in gone]
                if not other:
                    del self.facts[(subject, opp)]
                note = f"{opp} → {key}: {value}"
        self.facts.setdefault((subject, key), []).append(
            Fact(subject, key, value, functional, turn, when, 1.0, [], source, when, expires, mine, sensitive))
        self._prune_facts(turn)
        return ("changed" if note else "new"), note

    def learn_fact(self, subject: str, key: str, value: str, functional: bool,
                   turn: int, source: str = "text", ts: Optional[float] = None) -> Optional[str]:
        """覚える。訂正・矛盾があれば説明文を返す(UI に出す)。"""
        return self.learn(subject, key, value, functional, turn, source, ts)[1]

    def _find(self, subject: str, key: str, value: Optional[str]) -> List[Tuple[Tuple[str, str], Fact]]:
        """忘れる対象を探す。項目名が合わなくても、同じ値ならほかの項目からも探す。"""
        subject = subject if subject in SUBJECTS else "user"
        ck = rules.canonical_key(key, subject)
        hits: List[Tuple[Tuple[str, str], Fact]] = []
        bucket = self.facts.get((subject, ck), [])
        if value is None:
            return [((subject, ck), f) for f in bucket]
        for f in bucket:
            if rules.same_item(f.value, value) or rules.covers(f.value, value):
                hits.append(((subject, ck), f))
        if not hits:
            for k2, b in self.facts.items():
                if k2[0] == subject:
                    hits.extend((k2, f) for f in b if rules.same_item(f.value, value))
        return hits

    def forget_fact(self, subject: str, key: str, value: Optional[str] = None) -> bool:
        """忘れる(value を省くと、その項目をまるごと)。"""
        hits = self._find(subject, key, value)
        for k2, f in hits:
            b = self.facts.get(k2, [])
            if f in b:
                b.remove(f)
            if not b:
                self.facts.pop(k2, None)
        return bool(hits)

    def retract(self, subject: str, key: str, value: Optional[str] = None,
                keep_confirmed: bool = False) -> Optional[str]:
        """「もう〜ではない」「間違いだった」「忘れて」。消した「key: 値」を返す(なければ None)。
        value を省くと、その項目をまるごと。keep_confirmed なら、あなたが決めた値は消さない
        (声からの振り返りは聞き間違いかもしれないので)。"""
        hits = [(k2, f) for k2, f in self._find(subject, key, value or None)
                if not (keep_confirmed and f.confirmed)]
        if not hits:
            return None
        for k2, f in hits:
            b = self.facts.get(k2, [])
            if f in b:
                b.remove(f)
            if not b:
                self.facts.pop(k2, None)
        return f"{hits[0][0][1]}: {', '.join(f.value for _, f in hits)}"

    def unlearn(self, subject: str, key: str, value: str) -> bool:
        """聞き間違いから覚えた値を取り消す。覚え直した値なら前の値に戻す。"""
        bucket = self.facts.get((subject, rules.canonical_key(key, subject)), [])
        for f in bucket:
            if not rules.same_item(f.value, value):
                continue
            if f.functional and f.previous and f.count <= 1:
                f.value = f.previous.pop()
                return True
            if f.count <= 1:
                bucket.remove(f)
                if not bucket:
                    self.facts.pop((subject, f.key), None)
            else:
                f.count -= 1.0
            return True
        return False

    def correct(self, subject: str, key: str, value: str, old: Optional[str], turn: int) -> str:
        """成長画面であなたが直す。直した値は確かなものとして守る。"""
        value = rules.clean_value(value)
        if rules.is_junk(value):
            raise ValueError("value")
        subject = subject if subject in SUBJECTS else "user"
        ck = rules.canonical_key(key, subject)
        if old and not rules.same_item(old, value):
            bucket = self.facts.get((subject, ck), [])
            single = bool(bucket) and bucket[0].functional
            if not single:
                self.forget_fact(subject, ck, old)
        status, _ = self.learn(subject, ck, value, ck in rules.SINGLE_KEYS, turn, source="you")
        return status

    def all_facts(self) -> List[Fact]:
        return [f for b in self.facts.values() for f in b]

    def active_facts(self, now: Optional[float] = None) -> List[Fact]:
        now = now or time.time()
        return [f for f in self.all_facts() if not f.expired(now)]

    def top_facts(self, turn: int, n: int = 40) -> List[Fact]:
        facts = self.active_facts()
        facts.sort(key=lambda f: -f.confidence(turn))
        return facts[:n]

    def get(self, subject: str, key: str) -> Optional[str]:
        b = self.facts.get((subject, rules.canonical_key(key, subject)))
        return b[0].value if b else None

    def _protected(self, f: Fact) -> bool:
        return (f.confirmed or (f.subject == "navi" and f.key == "name")
                or (f.subject == "user" and f.key in rules.CORE_KEYS))

    def _prune_facts(self, turn: int) -> None:
        """あふれたら: 期限切れ → 一度しか聞いていない古い値 → 確信度の低い値 の順に忘れる。
        大事な項目(名前・仕事など)とあなたが直した値は忘れない。"""
        facts = self.all_facts()
        over = len(facts) - self.MAX_FACTS
        if over <= 0:
            return
        now = time.time()
        cands = [f for f in facts if not self._protected(f)]
        cands.sort(key=lambda f: (not f.expired(now), f.count > 1, f.confidence(turn), f.ts))
        for f in cands[:over]:
            b = self.facts.get((f.subject, f.key), [])
            if f in b:
                b.remove(f)
            if not b:
                self.facts.pop((f.subject, f.key), None)

    def facts_for_prompt(self, turn: int, query: str = "", limit: int = 45
                         ) -> Tuple[List[Tuple[str, List[Fact]]], List[Tuple[str, List[Fact]]]]:
        """指示に入れる事実: 大事な項目はいつも、ほかは確信度の順と、いまの発言に関係するもの。
        (あなたについて, ナビについて) を、項目ごとにまとめて返す。"""
        now = time.time()
        active = self.active_facts(now)
        chosen: List[Fact] = [f for f in active if f.subject == "user" and f.key in rules.CORE_KEYS]
        q = rules.tokens(query)
        if q:
            rel = [f for f in active if f not in chosen
                   and q & rules.tokens(f.value + " " + f.key.replace("_", " "))]
            rel.sort(key=lambda f: -f.confidence(turn))
            chosen += rel[:8]
        rest = sorted((f for f in active if f not in chosen), key=lambda f: -f.confidence(turn))
        chosen += rest[:max(0, limit - len(chosen))]

        def group(subject: str) -> List[Tuple[str, List[Fact]]]:
            out: Dict[str, List[Fact]] = {}
            for f in chosen:
                if f.subject == subject:
                    out.setdefault(f.key, []).append(f)
            order = {k: i for i, k in enumerate(rules.CORE_KEYS)}
            keys = sorted(out, key=lambda k: (order.get(k, len(order)),
                                              -max(f.confidence(turn) for f in out[k])))
            return [(k, sorted(out[k], key=lambda f: -f.confidence(turn))) for k in keys]

        return group("user"), group("navi")

    def known_lines(self, turn: int, n: int = 60) -> List[str]:
        """振り返りに渡す「もう知っていること」(項目ごとにまとめる)。"""
        lines: Dict[Tuple[str, str], List[str]] = {}
        for f in self.top_facts(turn, n):
            lines.setdefault((f.subject, f.key), []).append(f.value)
        return [f"{'User' if s == 'user' else 'You (Navi)'} — {k.replace('_', ' ')}: {'; '.join(v)}"
                for (s, k), v in lines.items()]

    # ------------------------------------------------------------------
    # 英語
    # ------------------------------------------------------------------
    def set_level(self, level: str, turn: int) -> None:
        level = _norm(level).upper()
        if level not in LEVELS:
            return
        if level != self.level:
            self.level = level
            self.level_history.append((turn, level))
            del self.level_history[:-30]

    def vote_level(self, level: str, turn: int) -> bool:
        """1 回の判定を票として加え、直近の票の中央値(低いほう)をレベルにする。変わったら True。"""
        level = _norm(level).upper()
        if level not in LEVELS:
            return False
        self.level_votes.append(level)
        del self.level_votes[:-self.LEVEL_VOTES]
        ordered = sorted(LEVELS.index(v) for v in self.level_votes)
        med = LEVELS[ordered[(len(ordered) - 1) // 2]]
        before = self.level
        self.set_level(med, turn)
        return self.level != before

    def add_mistake(self, pattern: str, wrong: str, right: str, turn: int) -> str:
        """ミスを数える(種類の言い換えはまとめる)。"new" / "again" / "back"(直ってきたミスがまた出た)。"""
        label = rules.canonical_pattern(pattern)
        key = _k(label)
        if not key:
            return ""
        wrong, right = _norm(wrong)[:120], _norm(right)[:120]
        status = "again"
        m = self.mistakes.get(key)
        self._today()["errors"] += 1
        if m:
            m.count += 1.0
            m.wrong, m.right, m.last_turn, m.last_ts = wrong, right, turn, time.time()
            m.streak = 0                               # 続けて正しく使えた回数は数え直し
        else:
            back = [r for r in self.resolved if _k(r.get("pattern", "")) == key]
            status = "back" if back else "new"
            self.resolved = [r for r in self.resolved if r not in back]
            m = Mistake(label, wrong, right, 1.0, turn, [], turn, time.time())
            self.mistakes[key] = m
        if wrong and not any(e[0].lower() == wrong.lower() for e in m.examples):
            m.examples.insert(0, [wrong, right])
            del m.examples[3:]
        if len(self.mistakes) > self.MAX_MISTAKES:
            worst = sorted(self.mistakes.items(), key=lambda kv: (kv[1].count, kv[1].last_turn))
            for k, _ in worst[: len(self.mistakes) - self.MAX_MISTAKES]:
                del self.mistakes[k]
        return status

    def recurring_mistakes(self, n: int = 6, turn: Optional[int] = None) -> List[Mistake]:
        """よくあるミス: 回数 × 新しさ(最近のミスを重く)。"""
        if turn is None:
            turn = max((m.last_turn for m in self.mistakes.values()), default=0)
        ms = sorted(self.mistakes.values(),
                    key=lambda m: (-(m.count * (0.5 + 0.5 / (1.0 + max(0, turn - m.last_turn) / 60.0))),
                                   -m.last_turn))
        return ms[:n]

    def decay_mistakes(self, turn: int) -> List[str]:
        """しばらく出ていないミスを薄め、十分に薄れたら「直ってきたミス」へ。移した種類を返す。"""
        moved = []
        for k, m in list(self.mistakes.items()):
            if m.last_turn > turn - self.MISTAKE_QUIET_TURNS:
                continue
            m.count *= 0.75
            if m.count < 0.6:
                del self.mistakes[k]
                self._resolve(m, turn, "faded")
                moved.append(m.pattern)
        del self.resolved[:-30]
        return moved

    def _resolve(self, m: Mistake, turn: int, how: str) -> None:
        """「直ってきたミス」へ移す。how = "mastered"(続けて正しく使えた)/ "faded"(しばらく出ていない)。"""
        self.resolved.append({"pattern": m.pattern, "wrong": m.wrong, "right": m.right, "ts": time.time(),
                              "turn": turn, "how": how, "ok": m.ok, "good": m.good})
        del self.resolved[:-30]
        if self.focus == _k(m.pattern):
            self.focus = ""

    def watch_patterns(self, turn: Optional[int] = None) -> List[str]:
        """振り返りで「正しく使えたか」を見てもらうミスの種類: よくあるミス 5 つと、最近直ったミス 2 つ。"""
        out = [m.pattern for m in self.recurring_mistakes(5, turn)]
        for r in reversed(self.resolved):
            if len(out) >= 7:
                break
            if r.get("pattern") and r["pattern"] not in out:
                out.append(r["pattern"])
        return out

    def note_correct(self, pattern: str, text: str, turn: int) -> Optional[Dict[str, Any]]:
        """そのミスの形を正しく使えた。続けて MASTERY_STREAK 回で克服(「直ってきたミス」へ)。
        {"pattern", "streak", "need", "mastered"} を返す。直ったミスをまた正しく使えたときは "kept"。"""
        key = _k(rules.canonical_pattern(pattern))
        m = self.mistakes.get(key)
        now = time.time()
        if m is None:
            for r in reversed(self.resolved):
                if _k(r.get("pattern", "")) == key:
                    r["ok"] = int(r.get("ok", 0)) + 1
                    return {"pattern": r["pattern"], "kept": True}
            return None
        m.ok += 1
        m.streak += 1
        m.last_ok_ts = now
        m.good = _norm(text)[:120]
        m.count = max(0.5, m.count * 0.85)             # 正しく使えるほど、よくあるミスの順位が下がる
        self._today()["ok"] += 1
        res: Dict[str, Any] = {"pattern": m.pattern, "streak": m.streak, "need": self.MASTERY_STREAK,
                               "mastered": m.streak >= self.MASTERY_STREAK}
        if res["mastered"]:
            del self.mistakes[key]
            self._resolve(m, turn, "mastered")
        return res

    def practice_focus(self, turn: Optional[int] = None) -> Optional[Mistake]:
        """練習の的: 2 回以上出たミスのうち優先度の高いもの(練習の機会を作れる種類だけ)。
        克服するか一覧から外れるまで同じ的を続ける。"""
        cur = self.mistakes.get(self.focus) if self.focus else None
        if cur is not None and rules.practice_hint(cur.pattern):
            return cur
        self.focus = ""
        for m in self.recurring_mistakes(8, turn):
            if m.count >= 2 and rules.practice_hint(m.pattern):
                self.focus = _k(m.pattern)
                return m
        return None

    def forget_mistake(self, pattern: str) -> bool:
        key = _k(rules.canonical_pattern(pattern))
        hit = self.mistakes.pop(key, None) or self.mistakes.pop(_k(pattern), None)
        return hit is not None

    def add_expression(self, expr: str) -> None:
        self._push_unique(self.expressions, _norm(expr), self.MAX_EXPRESSIONS)

    def add_taught(self, expr: str, now: Optional[float] = None) -> None:
        """教えた表現を覚え、使い直す予定を立てる(1 日後 → 3 日後 → 7 日後 → 14 日後 → 30 日後)。"""
        expr = _norm(expr)
        self._push_unique(self.taught, expr, self.MAX_EXPRESSIONS)
        k = rules.norm_text(expr)
        if not k or len(expr) > 120 or k in self.review or k in {rules.norm_text(a["text"]) for a in self.adopted}:
            return
        now = now or time.time()
        self.review[k] = {"text": expr, "step": 0, "due": now + REVIEW_DAYS[0] * DAY, "seen": 0, "ts": now}
        if len(self.review) > self.MAX_EXPRESSIONS:
            for old in sorted(self.review, key=lambda x: self.review[x]["ts"])[:len(self.review) - self.MAX_EXPRESSIONS]:
                del self.review[old]

    def due_reviews(self, now: Optional[float] = None, n: int = 3) -> List[Dict[str, Any]]:
        """いま使い直す時期の表現(時期の古い順)。"""
        now = now or time.time()
        return sorted((r for r in self.review.values() if r["due"] <= now), key=lambda r: r["due"])[:n]

    def note_navi_said(self, reply: str, now: Optional[float] = None) -> List[str]:
        """ナビの返事に、使い直す時期の表現が出たか。出たら 1 回と数えて次の時期を延ばす
        (時期の前に使っても進めない)。5 回使い直したら卒業。使い直した表現を返す。"""
        now = now or time.time()
        done = []
        for k, r in list(self.review.items()):
            if r["due"] > now or not rules.contains_phrase(reply, r["text"]):
                continue
            r["seen"] = int(r.get("seen", 0)) + 1
            r["step"] = int(r.get("step", 0)) + 1
            if r["step"] >= len(REVIEW_DAYS):
                del self.review[k]
            else:
                r["due"] = now + REVIEW_DAYS[r["step"]] * DAY
            done.append(r["text"])
        return done

    def forget_review(self, expr: str) -> bool:
        """教わった表現を使い直すのをやめる(一覧からも外す)。"""
        k = rules.norm_text(expr)
        hit = self.review.pop(k, None) is not None
        before = len(self.taught)
        self.taught = [t for t in self.taught if rules.norm_text(t) != k]
        return hit or len(self.taught) != before

    def check_adopted(self, text: str, turn: int) -> List[str]:
        """教わった表現(2 語以上)を自分で使えたか。使えたものを「使えるようになった表現」へ(復習は卒業)。"""
        done = {rules.norm_text(a["text"]) for a in self.adopted}
        out = []
        for t in self.taught:
            if len(rules.words(t)) < 2 or rules.norm_text(t) in done:
                continue
            if rules.contains_phrase(text, t):
                self.adopted.append({"text": t, "ts": time.time(), "turn": turn})
                self.add_expression(t)
                self.review.pop(rules.norm_text(t), None)
                out.append(t)
        del self.adopted[:-40]
        return out

    def taught_to_practice(self, n: int = 5) -> List[str]:
        """まだ使えていない、最近教えた表現。"""
        done = {rules.norm_text(a["text"]) for a in self.adopted}
        return [t for t in self.taught if rules.norm_text(t) not in done][-n:]

    def note_message(self, text: str, now: Optional[float] = None, exclude: Sequence[str] = (),
                     vocab: bool = True) -> List[str]:
        """発話の長さ(英単語の数)・日本語で書く割合・質問する割合をならして記録し、1 日ごとの記録と
        使った英単語(語彙)を数える。初めて使った語を返す(vocab=False なら語彙は数えない)。"""
        now = now or time.time()
        n = int(self.learner.get("messages", 0))
        alpha = 0.15 if n >= 6 else 1.0 / (n + 1)
        ja = 1.0 if rules.has_japanese(text) else 0.0
        q = 1.0 if rules.is_question(text) else 0.0
        self.learner["words"] = round((1 - alpha) * float(self.learner.get("words", 0.0))
                                      + alpha * rules.english_words(text), 3)
        self.learner["ja"] = round((1 - alpha) * float(self.learner.get("ja", 0.0)) + alpha * ja, 3)
        self.learner["q"] = round((1 - alpha) * float(self.learner.get("q", 0.0)) + alpha * q, 3)
        self.learner["messages"] = n + 1
        self.note_hour(now)
        day = self._today(now)
        day["msgs"] += 1
        day["words"] += rules.english_words(text)
        new: List[str] = []
        if vocab:
            today = datetime.fromtimestamp(now).date().toordinal()
            shown: List[str] = []
            for s, w in rules.vocab_pairs(text, exclude):
                if s in self.vocab or len(self.vocab) >= self.VOCAB_MAX:
                    continue
                self.vocab[s] = today
                new.append(s)
                shown.append(w)
            day["new"] += len(new)
            if len(self.vocab) > 150:                  # 基本の語がそろってからの「新しい語」を、書いたままの形で残す
                self.vocab_recent.extend([w, now] for w in shown)
                del self.vocab_recent[:-20]
        return new

    def note_hour(self, now: Optional[float] = None) -> None:
        """あなたが話した時間帯を数える。日が変わるたびに 0.99 倍して、いまの暮らし方に少しずつ合わせる。"""
        now = time.time() if now is None else now
        dt = datetime.fromtimestamp(now)
        day = dt.strftime("%Y-%m-%d")
        if self.hours_day and day != self.hours_day:
            try:
                gap = (dt.date() - datetime.strptime(self.hours_day, "%Y-%m-%d").date()).days
            except ValueError:
                gap = 1
            f = 0.99 ** min(max(1, gap), 400)
            self.hours = [round(h * f, 3) for h in self.hours]
        self.hours_day = day
        self.hours[dt.hour] = round(self.hours[dt.hour] + 1.0, 3)

    def usual_hours(self, n: int = 3) -> List[int]:
        """よく話す時間帯(多い順。話した回数がまだ少ないうちは空)。"""
        total = sum(self.hours)
        if total < 10:
            return []
        ranked = sorted(range(24), key=lambda h: (-self.hours[h], h))
        return [h for h in ranked[:n] if self.hours[h] >= 0.12 * total]

    def hour_share(self, hour: int) -> float:
        """その時間帯(前後 1 時間を含む)に話す割合。"""
        total = sum(self.hours)
        if total <= 0:
            return 0.0
        return sum(self.hours[(hour + d) % 24] for d in (-1, 0, 1)) / total

    def _today(self, now: Optional[float] = None) -> Dict[str, int]:
        key = _day_key(now or time.time())
        d = self.daily.get(key)
        if d is None:
            d = self.daily[key] = {"msgs": 0, "words": 0, "new": 0, "errors": 0, "ok": 0}
            if len(self.daily) > self.DAILY_DAYS:
                for old in sorted(self.daily)[:len(self.daily) - self.DAILY_DAYS]:
                    del self.daily[old]
        return d

    def streak(self, now: Optional[float] = None) -> int:
        """続けて話した日数(今日まだ話していなければ、昨日まで)。"""
        day = datetime.fromtimestamp(now or time.time()).date()

        def talked(d: Any) -> bool:
            return int(self.daily.get(d.strftime("%Y-%m-%d"), {}).get("msgs", 0)) > 0

        if not talked(day):
            day -= timedelta(days=1)
        n = 0
        while talked(day):
            n += 1
            day -= timedelta(days=1)
        return n

    def week_words(self, now: float, start: int) -> Optional[float]:
        """start 日前から 7 日間の、1 回の発言の平均の英単語数(発言が 3 回未満なら None)。"""
        today = datetime.fromtimestamp(now).date()
        msgs = words = 0
        for i in range(start, start + 7):
            d = self.daily.get((today - timedelta(days=i)).strftime("%Y-%m-%d"), {})
            msgs += int(d.get("msgs", 0))
            words += int(d.get("words", 0))
        return round(words / msgs, 1) if msgs >= 3 else None

    def english_stats(self, now: Optional[float] = None, days: int = 14) -> Dict[str, Any]:
        """成長画面と指示に使う、あなたの英語の伸び。"""
        now = now or time.time()
        today = datetime.fromtimestamp(now).date()
        td = today.toordinal()
        rows = []
        for i in range(days - 1, -1, -1):
            key = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            d = self.daily.get(key, {})
            rows.append({"date": key, **{k: int(d.get(k, 0)) for k in ("msgs", "words", "new", "errors", "ok")}})
        return {"vocab": len(self.vocab), "vocab_week": sum(1 for v in self.vocab.values() if td - v < 7),
                "vocab_today": sum(1 for v in self.vocab.values() if v == td),
                "recent_words": [w for w, _ in self.vocab_recent[-12:]][::-1],
                "streak": self.streak(now), "q": round(float(self.learner.get("q", 0.0)), 3),
                "week_words": self.week_words(now, 0), "prev_week_words": self.week_words(now, 7),
                "days": rows}

    @staticmethod
    def _push_unique(lst: List[str], item: str, cap: int) -> None:
        if not item or len(item) > 120:
            return
        low = rules.norm_text(item) or item.lower()
        lst[:] = [x for x in lst if (rules.norm_text(x) or x.lower()) != low]
        lst.append(item)
        del lst[:-cap]

    # ------------------------------------------------------------------
    # ナビ自身
    # ------------------------------------------------------------------
    def trait_level(self, v: float) -> str:
        """個性の育ち具合: 芽生え・育ってきた・しっかり。"""
        return "sprout" if v < self.TRAIT_SPROUT else "core" if v >= self.TRAIT_CORE else "growing"

    def _meta(self, k: str) -> Dict[str, Any]:
        m = self.trait_meta.get(k)
        if m is None:
            m = self.trait_meta[k] = {"first": self.trait_ts.get(k, time.time()), "n": 1, "pin": False, "src": "talk"}
        return m

    def _drop_trait(self, k: str) -> None:
        self.traits.pop(k, None)
        self.trait_ts.pop(k, None)
        self.trait_meta.pop(k, None)

    def _set_strength(self, k: str, v: float) -> None:
        """強さを決める(上限 TRAIT_CAP)。はじめて「しっかり」になったら覚えておく(歩みに残す)。"""
        v = min(self.TRAIT_CAP, v)
        self.traits[k] = round(v, 4)
        m = self._meta(k)
        if v >= self.TRAIT_CORE and not m.get("core"):
            m["core"] = time.time()
            self._new_core.append(k)

    def pop_new_core(self) -> List[str]:
        out, self._new_core = self._new_core, []
        return [k for k in out if k in self.traits]

    def grow_trait(self, trait: str, amount: float = 1.0, user_name: str = "", src: str = "talk") -> Optional[str]:
        """個性を育てる(amount が負なら弱める)。言い換えはまとめ、逆の好みは新しいほうに
        (固定した個性は置き換えない)。AI の決まり文句・あなたについての文は個性にしない。
        育った(弱まった)個性の名前を返す。"""
        trait = rules.clean_value(trait, 60)
        if rules.is_junk(trait) or rules.about_operator(trait, user_name) or rules.is_ai_disclaimer(trait):
            return None
        now = time.time()
        for k in list(self.traits):
            if rules.similar_trait(k, trait):
                m = self._meta(k)
                v = self.traits[k] + amount
                if m.get("pin"):
                    v = max(v, 1.0)              # 固定した個性は 👎 でも消えない
                if v <= 0:
                    self._drop_trait(k)
                    return k
                self._set_strength(k, v)
                self.trait_ts[k] = now
                if amount > 0:
                    m["n"] = int(m.get("n", 1)) + 1
                return k
        if amount <= 0:
            return None
        opposite = [k for k in self.traits if rules.opposite_traits(k, trait)]
        if any(self._meta(k).get("pin") for k in opposite):
            return None                          # 固定した好みは、逆の好みに置き換えない
        for k in opposite:
            self._drop_trait(k)
        self.trait_ts[trait] = now
        self.trait_meta[trait] = {"first": now, "n": 1, "pin": False, "src": src}
        self._set_strength(trait, amount)
        if len(self.traits) > self.MAX_TRAITS:   # あふれたら、弱くて古いものから(固定した個性は残す)
            loose = [(k, v) for k, v in self.traits.items() if not self._meta(k).get("pin")]
            weakest = sorted(loose, key=lambda kv: (kv[1], self.trait_ts.get(kv[0], 0)))
            for k, _ in weakest[: len(self.traits) - self.MAX_TRAITS]:
                self._drop_trait(k)
        return trait if trait in self.traits else None

    def _find_trait(self, trait: str) -> Optional[str]:
        for k in self.traits:
            if k.lower() == _norm(trait).lower() or rules.same_item(k, trait):
                return k
        return None

    def forget_trait(self, trait: str) -> Optional[str]:
        """個性を忘れる。忘れた個性の名前を返す(見つからなければ None)。"""
        k = self._find_trait(trait)
        if k is None:
            return None
        self._drop_trait(k)
        return k

    def pin_trait(self, trait: str, pinned: bool = True) -> Optional[str]:
        """個性を固定する・外す。見つからなければ None、固定が多すぎれば ValueError。"""
        k = self._find_trait(trait)
        if k is None:
            return None
        m = self._meta(k)
        if pinned and not m.get("pin") and len(self.pinned_traits()) >= self.MAX_PINS:
            raise ValueError("pins")
        m["pin"] = bool(pinned)
        if pinned:
            self._set_strength(k, max(self.traits[k], 1.0))
        return k

    def pinned_traits(self) -> List[str]:
        return [k for k in self.traits if self.trait_meta.get(k, {}).get("pin")]

    def decay_traits(self, factor: float = 0.95, floor: float = 0.3, steps: float = 1.0,
                     core_factor: float = 0.98) -> List[str]:
        """言わなくなった個性を薄める(steps = 何回ぶん)。しっかりした個性は薄れにくく、
        固定した個性は薄れない。floor を下回った個性は消える(性格がゆっくり変わる)。"""
        gone = []
        for k in list(self.traits):
            if self.trait_meta.get(k, {}).get("pin"):
                continue
            v = self.traits[k]
            v *= (core_factor if v >= self.TRAIT_CORE else factor) ** max(0.0, steps)
            if v < floor:
                self._drop_trait(k)
                gone.append(k)
            else:
                self.traits[k] = round(v, 4)
        return gone

    def top_traits(self, n: int = 10) -> List[str]:
        """固定した個性 → 強い順 + 最近育った 2 つ(新しい個性が埋もれない)。"""
        pins = sorted(self.pinned_traits(), key=lambda k: -self.traits[k])[:n]
        strong = [k for k, _ in sorted(self.traits.items(), key=lambda kv: -kv[1]) if k not in pins]
        room = n - len(pins)
        if len(strong) <= room:
            return pins + strong
        head = strong[:max(0, room - 2)] if room > 2 else strong[:max(0, room - 1)]
        recent = sorted((k for k in strong if k not in head), key=lambda k: -self.trait_ts.get(k, 0))
        return pins + head + recent[:room - len(head)]

    def group_traits(self, traits: Sequence[str]) -> List[Tuple[str, List[str]]]:
        """個性を種類ごとに(好き・苦手・口癖・考え・性格の順)。"""
        groups: Dict[str, List[str]] = {}
        for t in traits:
            groups.setdefault(rules.trait_category(t), []).append(t)
        return [(c, groups[c]) for c in rules.TRAIT_CATEGORIES if c in groups]

    def traits_info(self) -> List[Dict[str, Any]]:
        """成長画面用: 個性の種類・強さ・育ち具合・固定・はじめて出た時刻・出た回数・どこから来たか。"""
        out = []
        for k in self.top_traits(len(self.traits)):
            v = self.traits[k]
            m = self.trait_meta.get(k, {})
            out.append({"text": k, "cat": rules.trait_category(k), "v": round(v, 2), "grade": self.trait_level(v),
                        "pin": bool(m.get("pin")), "src": m.get("src", "talk"), "first": float(m.get("first", 0) or 0),
                        "n": int(m.get("n", 1) or 1)})
        return out

    def set_self_description(self, text: str, level: Optional[int] = None, now: Optional[float] = None) -> bool:
        """自己像を書き直す。短すぎる・空・AI の決まり文句の自己像では上書きしない。
        前の自己像は、そのときの段階とともに 5 つまで残す(ほとんど同じ文への書き直しでは増やさない)。"""
        text = rules.clean_paragraph(text, 600)
        if len(text) < 20 or rules.is_ai_disclaimer(text):
            return False
        old = self.self_description
        if old and text != old:
            if rules.overlap(rules.tokens(old), rules.tokens(text)) < 0.85:
                self.self_history.append({"ts": time.time() if now is None else now, "text": old,
                                          "level": self.self_level})
                del self.self_history[:-5]
        self.self_description = text
        if level is not None:
            self.self_level = level
        return True

    # ------------------------------------------------------------------
    # 成長日記・夢
    # ------------------------------------------------------------------
    def add_growth_note(self, text: str, level: int, now: Optional[float] = None) -> str:
        """成長日記に 1 文(ナビ自身がその日どう変わったか)。短すぎる・意味のない文は残さない。"""
        text = rules.clean_paragraph(text, 220)
        if len(text) < 12 or rules.is_junk(text) or rules.is_ai_disclaimer(text):
            return ""
        if any(rules.same_item(n["text"], text) for n in self.growth_notes[-5:]):
            return ""
        self.growth_notes.append({"ts": time.time() if now is None else now, "text": text, "level": level})
        del self.growth_notes[:-self.MAX_GROWTH_NOTES]
        return text

    def add_dream(self, text: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """見た夢を覚える(10 個まで)。短すぎる・意味のない夢・同じ夢は残さない。"""
        text = rules.clean_paragraph(text, 240)
        if len(text) < 15 or rules.is_junk(text) or rules.is_ai_disclaimer(text):
            return None
        if any(rules.same_item(d["text"], text) for d in self.dreams):
            return None
        d = {"id": "d" + uuid.uuid4().hex[:8], "ts": time.time() if now is None else now, "text": text, "told": False}
        self.dreams.append(d)
        del self.dreams[:-self.MAX_DREAMS]
        return d

    def untold_dream(self, now: Optional[float] = None, days: float = 3.0) -> Optional[Dict[str, Any]]:
        """まだ話していない最近(days 日以内)の夢。"""
        now = time.time() if now is None else now
        for d in reversed(self.dreams):
            if not d.get("told") and 0 <= now - float(d.get("ts", 0)) <= days * DAY:
                return d
        return None

    def mark_dream_told(self, did: str) -> None:
        for d in self.dreams:
            if d["id"] == did:
                d["told"] = True

    # ------------------------------------------------------------------
    # 話題の好み・話し方の好み
    # ------------------------------------------------------------------
    def note_topic(self, topic: str, n_words: int, sentiment: float, now: Optional[float] = None) -> Optional[str]:
        """その往復の話題と、あなたの乗り方(発話の長さ・気持ち)を記録する。似た話題はまとめる。"""
        t = rules.clean_value(topic, 30).lower()
        if rules.is_junk(t) or len(rules.words(t)) > 4:
            return None
        now = now or time.time()
        key = next((k for k in self.topics if rules.same_item(k, t) or rules.covers(k, t)), t)
        d = self.topics.get(key) or {"n": 0.0, "w": float(n_words), "s": float(sentiment), "ts": now}
        a = 0.3 if d["n"] >= 1 else 1.0
        d["n"] = round(float(d["n"]) + 1.0, 3)
        d["w"] = round((1 - a) * float(d["w"]) + a * n_words, 2)
        d["s"] = round((1 - a) * float(d["s"]) + a * max(-1.0, min(1.0, sentiment)), 3)
        d["ts"] = now
        self.topics[key] = d
        if len(self.topics) > self.MAX_TOPICS:
            for k, _ in sorted(self.topics.items(), key=lambda kv: (kv[1]["n"], kv[1]["ts"]))[:len(self.topics) - self.MAX_TOPICS]:
                del self.topics[k]
        return key

    def _avg_words(self) -> float:
        return max(3.0, float(self.learner.get("words", 0.0)))

    def topic_score(self, d: Dict[str, float]) -> float:
        """乗り方: 回数(対数)× ふだんより長く話したか × 気持ち。"""
        return math.log1p(float(d["n"])) * min(2.0, float(d["w"]) / self._avg_words()) * (1.0 + 0.5 * float(d["s"]))

    def favorite_topics(self, n: int = 4) -> List[str]:
        """よく乗ってくる話題(2 回以上話して、気持ちが沈んでいないもの)。"""
        cands = [(self.topic_score(d), k) for k, d in self.topics.items() if d["n"] >= 2 and d["s"] > -0.2
                 and d["w"] >= 0.8 * self._avg_words()]
        return [k for _, k in sorted(cands, reverse=True)[:n]]

    def dull_topics(self, n: int = 3) -> List[str]:
        """短い返事が続いた話題(または気持ちが沈んだ話題)。新しい順。"""
        cands = [(d["ts"], k) for k, d in self.topics.items()
                 if d["n"] >= 2 and (d["w"] < 0.6 * self._avg_words() or d["s"] <= -0.3)]
        return [k for _, k in sorted(cands, reverse=True)[:n]]

    def forget_topic(self, topic: str) -> bool:
        t = _norm(topic).lower()
        for k in list(self.topics):
            if k == t or rules.same_item(k, t):
                del self.topics[k]
                return True
        return False

    def rate_style(self, features: Sequence[str], delta: float, new: bool = True) -> None:
        """👍(+1)/👎(-1) された返事の特徴を数える。押し直しは、前の評価を差し引いてから(new=False)。"""
        for f in features:
            if f in STYLE_TEXT:
                self.style[f] = round(self.style.get(f, 0.0) + delta, 3)
        if new:
            self.style_n += 1

    def style_prefs(self) -> Tuple[List[str], List[str]]:
        """はっきりした話し方の好み (好き, 苦手)。👍/👎 が STYLE_MIN_RATINGS 回たまり、差が 2 以上のものだけ。"""
        if self.style_n < self.STYLE_MIN_RATINGS:
            return [], []
        likes = [k for k in rules.STYLE_KEYS if self.style.get(k, 0.0) >= 2]
        dislikes = [k for k in rules.STYLE_KEYS if self.style.get(k, 0.0) <= -2]
        return likes, dislikes

    # ------------------------------------------------------------------
    # 名場面・伸びをほめる
    # ------------------------------------------------------------------
    def add_moment(self, text: str, now: Optional[float] = None) -> Optional[str]:
        """ふたりの名場面(内輪ネタ・約束・大きな知らせ)を覚える。同じものは重ねない。"""
        text = rules.clean_value(text, 160)
        if rules.is_junk(text) or len(rules.words(text)) < 3:
            return None
        if any(rules.same_item(m["text"], text) or rules.overlap(rules.tokens(m["text"]), rules.tokens(text)) >= 0.6
               for m in self.moments):
            return None
        mid = "s" + uuid.uuid4().hex[:8]
        self.moments.append({"id": mid, "ts": now or time.time(), "text": text})
        del self.moments[:-self.MAX_MOMENTS]
        return mid

    def moments_for_prompt(self, query: str = "", n: int = 3) -> List[Dict[str, Any]]:
        """いまの話題に関係する名場面と、新しい名場面。"""
        q = rules.query_tokens(query)
        rel = [m for m in self.moments if q and q & rules.tokens(m["text"])]
        picks = rel[-1:] + [m for m in reversed(self.moments) if m not in rel[-1:]]
        return sorted(picks[:n], key=lambda m: m["ts"])

    def forget_moment(self, mid: str) -> bool:
        before = len(self.moments)
        self.moments = [m for m in self.moments if m["id"] != mid]
        return len(self.moments) != before

    def progress_notes(self, now: Optional[float] = None) -> List[Tuple[str, str]]:
        """ほめられる伸び (key, 指示の文): 克服したミス・語彙と連続日数の節目・発話の伸び。
        もうほめたものは除く(使えるようになった表現は、その場で気づいて喜ぶので入れない)。"""
        now = now or time.time()
        done = set(self.praised)
        out: List[Tuple[str, str]] = []
        for r in reversed(self.resolved):
            if r.get("how") == "mastered" and now - float(r.get("ts", 0)) < 7 * DAY:
                key = "mastered:" + _k(r["pattern"])
                good = f" (for example: '{r['good']}')" if r.get("good") else ""
                out.append((key, f"They have mastered {r['pattern']}: they used it correctly "
                                 f"{self.MASTERY_STREAK} times in a row{good}."))
        v = rules.milestone(0, len(self.vocab), rules.VOCAB_MILESTONES)
        if v:
            out.append((f"vocab:{v}", f"They have now used more than {v} different English words with you."))
        s = self.streak(now)
        sm = rules.milestone(0, s, rules.STREAK_MILESTONES)
        if sm:
            start = _day_key(now - (s - 1) * DAY)
            out.append((f"streak:{sm}:{start}", f"You have talked together {s} days in a row."))
        this_w, last_w = self.week_words(now, 0), self.week_words(now, 7)
        if this_w and last_w and this_w >= last_w * 1.2 and this_w - last_w >= 1.5:
            out.append(("longer:" + datetime.fromtimestamp(now).strftime("%G-%V"),
                        f"Their messages are getting longer: about {last_w:.0f} words last week, {this_w:.0f} this week."))
        return [(k, t) for k, t in out if k not in done]

    def praise_due(self, now: Optional[float] = None) -> List[Tuple[str, str]]:
        """いま指示に入れる「ほめられる伸び」(1 つ。前にほめてから PRAISE_GAP_SEC はあける)。"""
        now = now or time.time()
        if now - self.praise_ts < self.PRAISE_GAP_SEC:
            return []
        return self.progress_notes(now)[:1]

    def mark_praised(self, keys: Sequence[str], now: Optional[float] = None) -> None:
        for k in keys:
            if k not in self.praised:
                self.praised.append(k)
        del self.praised[:-200]
        if keys:
            self.praise_ts = now or time.time()

    # ------------------------------------------------------------------
    # 思い出・気にかけていること
    # ------------------------------------------------------------------
    def add_episode(self, summary: str, turn: int, topics: Optional[List[str]] = None,
                    now: Optional[float] = None, merge_day: bool = False) -> Optional[Dict[str, Any]]:
        """思い出を足す。merge_day なら同じ日の思い出に書き足す(1 日 1 つ。眠り直しても増えない)。"""
        summary = rules.clean_paragraph(summary, 500)
        if not summary or rules.is_ai_disclaimer(summary):
            return None
        tops: List[str] = []
        for t in topics or []:
            t = rules.clean_value(t, 30)
            if not rules.is_junk(t) and t.lower() not in (x.lower() for x in tops):
                tops.append(t)
        now = time.time() if now is None else now
        date = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        last = self.episodes[-1] if self.episodes else None
        if merge_day and last is not None and last.get("date") == date:
            old = str(last.get("summary", ""))
            if not (rules.same_item(old, summary) or summary in old):
                room = 800 - len(summary) - 1
                if len(old) > room:                    # 長くなったら、前の分を文の切れ目で短く
                    old = old[:max(0, room)]
                    cut = old.rfind(". ")
                    old = old[:cut + 1] if cut > 0 else ""
                last["summary"] = (old + " " + summary).strip()
            seen = {x.lower() for x in last.get("topics", [])}
            last["topics"] = (list(last.get("topics", [])) + [t for t in tops if t.lower() not in seen])[:6]
            last["ts"], last["turn"] = now, turn
            last["parts"] = int(last.get("parts", 1) or 1) + 1
            return last
        e = {"ts": now, "turn": turn, "summary": summary, "date": date, "topics": tops[:4]}
        self.episodes.append(e)
        del self.episodes[:-self.MAX_EPISODES]
        return e

    def episodes_for_prompt(self, query: str = "", recent: int = 3, related: int = 2,
                            now: Optional[float] = None) -> List[Dict[str, Any]]:
        """最近の思い出 + いまの話題に関係する古い思い出 + 「昨日」「先週」と言われたら、そのころの思い出。"""
        recent, related = max(1, recent), max(0, related)
        last = self.episodes[-recent:]
        older = self.episodes[:-recent] if len(self.episodes) > recent and related else []
        q = rules.query_tokens(query)
        picks: List[Dict[str, Any]] = []
        win = rules.time_window(query, now or time.time()) if query else None
        if win and older:
            picks = [e for e in older if win[0] <= float(e.get("ts", 0) or 0) <= win[1]][-related:]
        if q and older:
            scored = []
            for i, e in enumerate(older):
                if e in picks:
                    continue
                words = rules.tokens(str(e.get("summary", "")) + " " + " ".join(e.get("topics", [])))
                hit = len(q & words)
                if hit:
                    scored.append((hit, i))
            picks += [older[i] for _, i in sorted(scored, reverse=True)[:related]]
        return sorted(picks, key=lambda e: e.get("ts", 0)) + last

    def add_followup(self, text: str, now: Optional[float] = None) -> Optional[str]:
        """気にかけていること(予定・できごと)を足す。文から日付を読み取る(due。読めなければ 0)。
        同じことなら時刻だけ新しく(日付がわかれば足す)。"""
        now = now or time.time()
        text = rules.clean_value(text, 120)
        if rules.is_junk(text):
            return None
        due = rules.parse_due(text, now)
        for f in self.followups:
            if not f.get("done") and (rules.same_item(f["text"], text) or rules.covers(f["text"], text)):
                f["ts"] = now
                if due and not f.get("due"):
                    f["due"] = due
                return None
        fid = "f" + uuid.uuid4().hex[:8]
        self.followups.append({"id": fid, "text": text, "ts": now, "asked": 0, "done": False,
                               "due": due, "wished": False})
        self.followups = [f for f in self.followups if not f.get("done")][-self.MAX_FOLLOWUPS:]
        return fid

    def _followup_alive(self, f: Dict[str, Any], now: float) -> bool:
        """まだ覚えておく予定か: 日付があれば過ぎて 3 日まで、なければ聞いてから 10 日まで。"""
        if f.get("done"):
            return False
        due = float(f.get("due") or 0)
        if due:
            return now - due <= self.FOLLOWUP_AFTER_DAYS * DAY
        return now - float(f.get("ts", 0)) < self.FOLLOWUP_DAYS * DAY

    def followup_phase(self, f: Dict[str, Any], now: Optional[float] = None) -> str:
        """"before"(予定の前)/ "after"(過ぎた)/ ""(日付がわからない)。"""
        due = float(f.get("due") or 0)
        if not due:
            return ""
        return "before" if (now or time.time()) <= due else "after"

    def open_followups(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """いま聞いてよいこと: 予定の前は 3 日前から 1 回(応援する)、過ぎたら 2 回まで(どうだった?)。"""
        now = now or time.time()
        out = []
        for f in self.followups:
            if not self._followup_alive(f, now):
                continue
            phase = self.followup_phase(f, now)
            if phase == "before":
                if f.get("wished") or float(f["due"]) - now > self.FOLLOWUP_BEFORE_DAYS * DAY:
                    continue
            elif int(f.get("asked", 0)) >= self.FOLLOWUP_ASKS:
                continue
            out.append(f)
        return out

    def pending_followups(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """覚えている予定すべて(成長画面に出す。先の予定も)。いつのことか(phase)つき。"""
        now = now or time.time()
        return [{**f, "phase": self.followup_phase(f, now)} for f in self.followups if self._followup_alive(f, now)]

    def mark_asked(self, ids: List[str], now: Optional[float] = None) -> None:
        """聞いた(予定の前なら「応援した」、過ぎていれば聞いた回数を 1 つ足す)。"""
        now = now or time.time()
        for f in self.followups:
            if f["id"] in ids:
                if self.followup_phase(f, now) == "before":
                    f["wished"] = True
                else:
                    f["asked"] = int(f.get("asked", 0)) + 1

    def close_followup(self, fid: str) -> bool:
        for f in self.followups:
            if f["id"] == fid and not f.get("done"):
                f["done"] = True
                return True
        return False

    def close_followups_matching(self, texts: Sequence[str], now: Optional[float] = None) -> List[str]:
        """結果をもう聞けた予定を終える(振り返りが返した文と、似た予定)。終えた予定の文を返す。"""
        now = now or time.time()
        closed = []
        for t in texts:
            tt = rules.tokens(t)
            for f in self.followups:
                if f.get("done") or not self._followup_alive(f, now):
                    continue
                if (rules.same_item(f["text"], t) or rules.covers(f["text"], t)
                        or rules.overlap(rules.tokens(f["text"]), tt) >= 0.5):
                    f["done"] = True
                    closed.append(f["text"])
                    break
        return closed

    # ------------------------------------------------------------------
    # 整理(眠るとき)
    # ------------------------------------------------------------------
    def consolidate(self, turn: int, now: Optional[float] = None) -> Dict[str, Any]:
        """似た値をまとめ、期限切れの予定を忘れ、ミスと個性を薄める。何をしたかを返す。"""
        now = now or time.time()
        report: Dict[str, Any] = {"merged": 0, "expired": 0, "resolved": [], "faded": []}
        for k2, bucket in list(self.facts.items()):
            keep: List[Fact] = []
            for f in sorted(bucket, key=lambda f: f.first_ts or f.ts):
                if f.expired(now):
                    report["expired"] += 1
                    continue
                twin = next((g for g in keep if not f.functional
                             and (rules.same_item(g.value, f.value) or rules.covers(g.value, f.value))), None)
                if twin is None:
                    keep.append(f)
                    continue
                report["merged"] += 1
                twin.count += f.count
                twin.turn, twin.ts = max(twin.turn, f.turn), max(twin.ts, f.ts)
                twin.confirmed = twin.confirmed or f.confirmed
                if len(rules.tokens(f.value)) > len(rules.tokens(twin.value)):
                    twin.value = f.value
            if keep:
                self.facts[k2] = keep
            else:
                del self.facts[k2]
        report["resolved"] = self.decay_mistakes(turn)
        steps = self.decay_steps(turn)
        report["steps"] = steps
        report["faded"] = self.decay_traits(steps=steps) if steps > 0 else []
        self.followups = [f for f in self.followups if self._followup_alive(f, now)]
        if steps > 0:
            for k in list(self.topics):                # 話題の好みも少しずつ薄れる(興味は移り変わる)
                self.topics[k]["n"] = round(float(self.topics[k]["n"]) * 0.97 ** steps, 3)
                if self.topics[k]["n"] < 0.5:
                    del self.topics[k]
            for k in list(self.style):                 # 話し方の好みも(好みの変化についていく)
                self.style[k] = round(self.style[k] * 0.9 ** steps, 3)
                if abs(self.style[k]) < 0.2:
                    del self.style[k]
        return report

    def decay_steps(self, turn: int) -> float:
        """前に薄めてから話した量(TRAIT_DECAY_TURNS 往復で 1 回分。3 回分まで)。何度眠り直しても、
        話していなければ薄れない。はじめては、それまでに話した量で(1 回分まで)。"""
        turn = max(0, int(turn))
        if self.decay_turn < 0 or turn < self.decay_turn:
            steps = min(1.0, turn / self.TRAIT_DECAY_TURNS)
        else:
            steps = min(3.0, (turn - self.decay_turn) / self.TRAIT_DECAY_TURNS)
        self.decay_turn = turn
        return round(steps, 4)

    def learned_on(self, now: Optional[float] = None) -> Dict[str, Any]:
        """その日の学び(睡眠の材料に入れる): 新しい語・克服したミス・使えるようになった表現。"""
        now = now or time.time()
        today = datetime.fromtimestamp(now).date().toordinal()
        start = datetime.combine(datetime.fromtimestamp(now).date(), datetime.min.time()).timestamp()
        new = [w for w, t in self.vocab_recent if float(t) >= start]
        return {"new_words": sum(1 for v in self.vocab.values() if v == today), "examples": new[-5:],
                "mastered": [r["pattern"] for r in self.resolved
                             if r.get("how") == "mastered" and float(r.get("ts", 0)) >= start],
                "adopted": [a["text"] for a in self.adopted if float(a.get("ts", 0)) >= start]}

    # ------------------------------------------------------------------
    def size_parts(self) -> Dict[str, int]:
        """「覚えたこと」の内訳(成長の指標。期限切れの予定は数えない。個性は 20 まで、思い出は 1 日 1 つ)。"""
        return {"facts": len(self.active_facts()), "episodes": len(self.episodes),
                "traits": min(len(self.traits), 20), "mistakes": len(self.mistakes) // 2,
                "expressions": len(self.expressions) // 3, "moments": len(self.moments)}

    @property
    def size(self) -> int:
        """成長の指標に使う「覚えていることの量」。"""
        return sum(self.size_parts().values())

    def birthday(self) -> Optional[Tuple[int, int]]:
        """あなたの誕生日 (月, 日)。覚えていない・読めなければ None。"""
        v = self.get("user", "birthday")
        return rules.parse_month_day(v) if v else None

    def to_dict(self) -> dict:
        return {
            "version": MEMORY_VERSION,
            "facts": [asdict(f) for f in self.all_facts()],
            "level": self.level,
            "level_history": self.level_history,
            "level_votes": self.level_votes,
            "mistakes": [asdict(m) for m in self.mistakes.values()],
            "resolved": self.resolved,
            "expressions": self.expressions,
            "taught": self.taught,
            "adopted": self.adopted,
            "learner": self.learner,
            "traits": self.traits,
            "trait_ts": self.trait_ts,
            "self_description": self.self_description,
            "self_history": self.self_history,
            "self_level": self.self_level,
            "trait_meta": self.trait_meta,
            "growth_notes": self.growth_notes,
            "dreams": self.dreams,
            "hours": self.hours,
            "hours_day": self.hours_day,
            "decay_turn": self.decay_turn,
            "episodes": self.episodes,
            "followups": self.followups,
            "focus": self.focus,
            "review": self.review,
            "vocab": self.vocab,
            "vocab_recent": self.vocab_recent,
            "daily": self.daily,
            "topics": self.topics,
            "style": self.style,
            "style_n": self.style_n,
            "moments": self.moments,
            "praised": self.praised,
            "praise_ts": self.praise_ts,
        }

    def load(self, d: dict) -> None:
        old = int(d.get("version", 1) or 1) < MEMORY_VERSION
        self.facts = {}
        raw_facts = []
        for raw in d.get("facts", []):
            if not isinstance(raw, dict):
                continue
            try:
                raw_facts.append(Fact(**{k: v for k, v in raw.items() if k in FACT_FIELDS}))
            except TypeError:
                continue
        if old:
            self._migrate_facts(raw_facts)
        else:
            for f in raw_facts:
                self.facts.setdefault((f.subject, f.key), []).append(f)
        self.level = d.get("level", "unknown")
        self.level_history = [tuple(x) for x in d.get("level_history", [])]
        self.level_votes = [v for v in d.get("level_votes", []) if v in LEVELS][-self.LEVEL_VOTES:]
        self.mistakes = {}
        for raw in d.get("mistakes", []):
            if not isinstance(raw, dict):
                continue
            try:
                m = Mistake(**{k: v for k, v in raw.items() if k in MISTAKE_FIELDS})
            except TypeError:
                continue
            m.pattern = rules.canonical_pattern(m.pattern)
            if not m.examples and m.wrong:
                m.examples = [[m.wrong, m.right]]
            key = _k(m.pattern)
            if key in self.mistakes:                   # 前の形式: 言い換えをまとめる
                cur = self.mistakes[key]
                cur.count += m.count
                if m.last_turn > cur.last_turn:
                    cur.wrong, cur.right, cur.last_turn = m.wrong, m.right, m.last_turn
                cur.examples = (cur.examples + [e for e in m.examples if e not in cur.examples])[:3]
            else:
                self.mistakes[key] = m
        self.resolved = [r for r in d.get("resolved", []) if isinstance(r, dict)][-30:]
        self.expressions = list(d.get("expressions", []))
        self.taught = list(d.get("taught", []))
        self.adopted = [a for a in d.get("adopted", []) if isinstance(a, dict) and a.get("text")][-40:]
        lr = d.get("learner", {})
        self.learner = {"messages": int(lr.get("messages", 0)), "words": float(lr.get("words", 0.0)),
                        "ja": float(lr.get("ja", 0.0))}
        self.traits = {}
        self.trait_ts = {str(k): float(v) for k, v in d.get("trait_ts", {}).items()}
        for k, v in d.get("traits", {}).items():
            if old:
                hit = next((t for t in self.traits if rules.similar_trait(t, str(k))), None)
                if hit:
                    self.traits[hit] += float(v)
                    continue
            self.traits[str(k)] = float(v)
        for k in list(self.traits):                    # 強さの上限(前の形式には上限がなかった)
            self.traits[k] = min(self.TRAIT_CAP, max(0.0, _f(self.traits[k])))
        self.trait_meta = {}
        for k, m in (d.get("trait_meta") or {}).items():
            if str(k) in self.traits and isinstance(m, dict):
                mm: Dict[str, Any] = {"first": _f(m.get("first")), "n": max(1, int(_f(m.get("n"), 1))),
                                      "pin": bool(m.get("pin")), "src": str(m.get("src") or "talk")[:10]}
                if m.get("core"):
                    mm["core"] = _f(m["core"], 1.0)
                self.trait_meta[str(k)] = mm
        for k, v in self.traits.items():               # 前の形式: 記録のない個性(もう強い個性は、いまさら歩みに残さない)
            if k not in self.trait_meta:
                ts = self.trait_ts.get(k, 0.0)
                self.trait_meta[k] = {"first": ts, "n": 1, "pin": False, "src": "talk"}
                if v >= self.TRAIT_CORE:
                    self.trait_meta[k]["core"] = ts or 1.0
        self._new_core = []
        self.self_description = d.get("self_description", "")
        self.self_history = [h for h in d.get("self_history", []) if isinstance(h, dict) and h.get("text")][-5:]
        self.self_level = int(_f(d.get("self_level"), 0))
        self.growth_notes = [{"ts": _f(n.get("ts")), "text": str(n["text"]), "level": int(_f(n.get("level"), 0))}
                             for n in d.get("growth_notes", []) if isinstance(n, dict) and n.get("text")
                             ][-self.MAX_GROWTH_NOTES:]
        self.dreams = [{"id": str(x["id"]), "ts": _f(x.get("ts")), "text": str(x["text"]), "told": bool(x.get("told"))}
                       for x in d.get("dreams", []) if isinstance(x, dict) and x.get("id") and x.get("text")
                       ][-self.MAX_DREAMS:]
        hours = d.get("hours")
        self.hours = ([max(0.0, _f(h)) for h in hours] if isinstance(hours, list) and len(hours) == 24
                      else [0.0] * 24)
        self.hours_day = str(d.get("hours_day") or "")
        self.decay_turn = int(_f(d.get("decay_turn"), -1))
        self.episodes = [e for e in d.get("episodes", []) if isinstance(e, dict)]
        for e in self.episodes:
            e.setdefault("topics", [])
            if "date" not in e and e.get("ts"):
                e["date"] = datetime.fromtimestamp(float(e["ts"])).strftime("%Y-%m-%d")
        self.followups = [f for f in d.get("followups", []) if isinstance(f, dict) and f.get("id")]
        for f in self.followups:                       # 版 2 までの予定には日付がない: 文から読み取る
            if "due" not in f:
                f["due"] = rules.parse_due(str(f.get("text", "")), float(f.get("ts", 0) or time.time()))
            f.setdefault("wished", False)
        self.focus = str(d.get("focus", "") or "")
        self.review = {str(k): dict(v) for k, v in (d.get("review") or {}).items()
                       if isinstance(v, dict) and v.get("text")}
        if "review" not in d:                          # 版 2 まで: まだ使えていない教えた表現を、いま復習の時期に
            now = time.time()
            done = {rules.norm_text(a["text"]) for a in self.adopted}
            for t in self.taught[-20:]:
                k = rules.norm_text(t)
                if k and k not in done:
                    self.review[k] = {"text": t, "step": 0, "due": now, "seen": 0, "ts": now}
        self.vocab = {str(k): int(v) for k, v in (d.get("vocab") or {}).items()}
        self.vocab_recent = [list(x) for x in d.get("vocab_recent", []) if isinstance(x, (list, tuple)) and len(x) == 2][-20:]
        self.daily = {str(k): {kk: int(vv) for kk, vv in v.items()} for k, v in (d.get("daily") or {}).items()
                      if isinstance(v, dict)}
        self.topics = {str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in (d.get("topics") or {}).items()
                       if isinstance(v, dict) and {"n", "w", "s", "ts"} <= set(v)}
        self.style = {str(k): float(v) for k, v in (d.get("style") or {}).items()}
        self.style_n = int(d.get("style_n", 0) or 0)
        self.moments = [m for m in d.get("moments", []) if isinstance(m, dict) and m.get("id") and m.get("text")]
        self.praised = [str(x) for x in d.get("praised", [])][-200:]
        self.praise_ts = float(d.get("praise_ts", 0.0) or 0.0)
        self.learner["q"] = float(lr.get("q", 0.0))

    def _migrate_facts(self, facts: List[Fact]) -> None:
        """前の形式(項目名の言い換えをまとめる前)を、古い順に覚え直してまとめる。"""
        for f in sorted(facts, key=lambda f: f.ts):
            key = rules.canonical_key(f.key, f.subject)
            value = rules.clean_value(f.value)
            if not key or rules.is_junk(value):
                continue
            bucket = self.facts.setdefault((f.subject, key), [])
            functional = rules.is_single(key, f.functional, bucket[0].functional if bucket else None)
            twin = next((g for g in bucket if rules.same_item(g.value, value)
                         or (not functional and rules.covers(g.value, value))), None)
            if twin:
                twin.count += f.count
                twin.ts, twin.turn = max(twin.ts, f.ts), max(twin.turn, f.turn)
                continue
            f.key, f.value, f.functional = key, value, functional
            f.first_ts = f.first_ts or f.ts
            if rules.is_temporal(key) and not f.expires:
                f.expires = f.ts + rules.TEMPORAL_DAYS * DAY
            if functional and bucket:
                cur = bucket[0]
                prev = [p for p in cur.previous + f.previous if not rules.same_item(p, f.value)]
                cur.previous = (prev + [cur.value])[-5:]
                cur.value, cur.ts, cur.turn, cur.count = f.value, f.ts, f.turn, f.count
                continue
            bucket.append(f)
