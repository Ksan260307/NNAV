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

  english   … ユーザーの英語: 推定レベル(多数決)、繰り返すミスと直ってきたミス、
              上手に使えた表現、教わって使えるようになった表現、発話の長さ・日本語の割合
  self      … ナビ自身: 会話の中で育った好み・口癖・性格(薄れもする)と自己像
  episodes  … 睡眠中に要約された「一緒に話したこと」の思い出(日付・話題つき)
  followups … あなたが話した予定やできごと。次に話すときに聞く(気にかけていること)
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from . import memory_rules as rules

SUBJECTS = ("user", "navi")
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
MEMORY_VERSION = 2
DAY = 86400.0


def _norm(s: str) -> str:
    return " ".join(str(s).strip().split())


def _k(s: str) -> str:
    return _norm(s).lower().replace(" ", "_")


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

    def confidence(self, now_turn: int) -> float:
        recency = 1.0 / (1.0 + max(0, now_turn - self.turn) / 80.0)
        c = (1.0 + math.log1p(self.count)) * (0.35 + 0.65 * recency)
        if self.source == "voice" and self.count < 2 and not self.confirmed:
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
    MAX_EPISODES = 40
    MAX_TRAITS = 30
    MAX_FOLLOWUPS = 12
    FOLLOWUP_DAYS = 10
    FOLLOWUP_ASKS = 2
    LEVEL_VOTES = 9
    MISTAKE_QUIET_TURNS = 30        # この往復数のあいだ出なかったミスは、眠るたびに薄れる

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
        self.learner: Dict[str, float] = {"messages": 0, "words": 0.0, "ja": 0.0}
        self.traits: Dict[str, float] = {}   # ナビの性格・好み・口癖 -> 強さ
        self.trait_ts: Dict[str, float] = {}  # 個性が最後に育った時刻
        self.self_description: str = ""     # 睡眠中に書き直される自己像
        self.self_history: List[Dict[str, Any]] = []   # 前の自己像(新しい順ではなく古い順)
        self.episodes: List[Dict[str, Any]] = []
        self.followups: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 事実
    # ------------------------------------------------------------------
    def learn(self, subject: str, key: str, value: str, functional: bool, turn: int,
              source: str = "text", ts: Optional[float] = None) -> Tuple[str, Optional[str]]:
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
            Fact(subject, key, value, functional, turn, when, 1.0, [], source, when, expires, mine))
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
        if m:
            m.count += 1.0
            m.wrong, m.right, m.last_turn, m.last_ts = wrong, right, turn, time.time()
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
                self.resolved.append({"pattern": m.pattern, "wrong": m.wrong, "right": m.right,
                                      "ts": time.time(), "turn": turn})
                moved.append(m.pattern)
        del self.resolved[:-30]
        return moved

    def forget_mistake(self, pattern: str) -> bool:
        key = _k(rules.canonical_pattern(pattern))
        hit = self.mistakes.pop(key, None) or self.mistakes.pop(_k(pattern), None)
        return hit is not None

    def add_expression(self, expr: str) -> None:
        self._push_unique(self.expressions, _norm(expr), self.MAX_EXPRESSIONS)

    def add_taught(self, expr: str) -> None:
        self._push_unique(self.taught, _norm(expr), self.MAX_EXPRESSIONS)

    def check_adopted(self, text: str, turn: int) -> List[str]:
        """教わった表現(2 語以上)を自分で使えたか。使えたものを「使えるようになった表現」へ。"""
        done = {rules.norm_text(a["text"]) for a in self.adopted}
        out = []
        for t in self.taught:
            if len(rules.words(t)) < 2 or rules.norm_text(t) in done:
                continue
            if rules.contains_phrase(text, t):
                self.adopted.append({"text": t, "ts": time.time(), "turn": turn})
                self.add_expression(t)
                out.append(t)
        del self.adopted[:-40]
        return out

    def taught_to_practice(self, n: int = 5) -> List[str]:
        """まだ使えていない、最近教えた表現。"""
        done = {rules.norm_text(a["text"]) for a in self.adopted}
        return [t for t in self.taught if rules.norm_text(t) not in done][-n:]

    def note_message(self, text: str) -> None:
        """発話の長さ(英単語の数)と日本語で書く割合を、ならして記録する。"""
        n = int(self.learner.get("messages", 0))
        alpha = 0.15 if n >= 6 else 1.0 / (n + 1)
        ja = 1.0 if rules.has_japanese(text) else 0.0
        self.learner["words"] = round((1 - alpha) * float(self.learner.get("words", 0.0))
                                      + alpha * rules.english_words(text), 3)
        self.learner["ja"] = round((1 - alpha) * float(self.learner.get("ja", 0.0)) + alpha * ja, 3)
        self.learner["messages"] = n + 1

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
    def grow_trait(self, trait: str, amount: float = 1.0, user_name: str = "") -> Optional[str]:
        """個性を育てる(amount が負なら弱める)。言い換えはまとめ、逆の好みは新しいほうに。
        育った(弱まった)個性の名前を返す。"""
        trait = rules.clean_value(trait, 60)
        if rules.is_junk(trait) or rules.about_operator(trait, user_name):
            return None
        now = time.time()
        for k in list(self.traits):
            if rules.similar_trait(k, trait):
                self.traits[k] += amount
                if self.traits[k] <= 0:
                    del self.traits[k]
                    self.trait_ts.pop(k, None)
                else:
                    self.trait_ts[k] = now
                return k
        if amount <= 0:
            return None
        for k in list(self.traits):
            if rules.opposite_traits(k, trait):
                del self.traits[k]
                self.trait_ts.pop(k, None)
        self.traits[trait] = amount
        self.trait_ts[trait] = now
        if len(self.traits) > self.MAX_TRAITS:
            weakest = sorted(self.traits.items(), key=lambda kv: (kv[1], self.trait_ts.get(kv[0], 0)))
            for k, _ in weakest[: len(self.traits) - self.MAX_TRAITS]:
                del self.traits[k]
                self.trait_ts.pop(k, None)
        return trait if trait in self.traits else None

    def forget_trait(self, trait: str) -> bool:
        for k in list(self.traits):
            if k.lower() == _norm(trait).lower() or rules.same_item(k, trait):
                del self.traits[k]
                self.trait_ts.pop(k, None)
                return True
        return False

    def decay_traits(self, factor: float = 0.95, floor: float = 0.3) -> List[str]:
        """眠るたびに少し薄める。言わなくなった個性は消える(性格がゆっくり変わる)。"""
        gone = []
        for k in list(self.traits):
            self.traits[k] *= factor
            if self.traits[k] < floor:
                del self.traits[k]
                self.trait_ts.pop(k, None)
                gone.append(k)
        return gone

    def top_traits(self, n: int = 10) -> List[str]:
        """強い順 + 最近育った 2 つ(新しい個性が埋もれない)。"""
        strong = [k for k, _ in sorted(self.traits.items(), key=lambda kv: -kv[1])]
        if len(strong) <= n:
            return strong
        head = strong[:max(1, n - 2)]
        recent = sorted((k for k in strong if k not in head), key=lambda k: -self.trait_ts.get(k, 0))
        return head + recent[:n - len(head)]

    def set_self_description(self, text: str) -> bool:
        """自己像を書き直す。短すぎる・空の自己像では上書きしない。前の自己像は 5 つまで残す。"""
        text = rules.clean_paragraph(text, 600)
        if len(text) < 20:
            return False
        if self.self_description and text != self.self_description:
            self.self_history.append({"ts": time.time(), "text": self.self_description})
            del self.self_history[:-5]
        self.self_description = text
        return True

    # ------------------------------------------------------------------
    # 思い出・気にかけていること
    # ------------------------------------------------------------------
    def add_episode(self, summary: str, turn: int, topics: Optional[List[str]] = None) -> None:
        summary = rules.clean_paragraph(summary, 500)
        if not summary:
            return
        tops = []
        for t in topics or []:
            t = rules.clean_value(t, 30)
            if not rules.is_junk(t) and t.lower() not in (x.lower() for x in tops):
                tops.append(t)
        now = time.time()
        self.episodes.append({"ts": now, "turn": turn, "summary": summary,
                              "date": datetime.fromtimestamp(now).strftime("%Y-%m-%d"), "topics": tops[:4]})
        del self.episodes[:-self.MAX_EPISODES]

    def episodes_for_prompt(self, query: str = "", recent: int = 3, related: int = 2) -> List[Dict[str, Any]]:
        """最近の思い出 + いまの話題に関係する古い思い出。"""
        last = self.episodes[-recent:]
        older = self.episodes[:-recent] if len(self.episodes) > recent else []
        q = rules.tokens(query)
        picks = []
        if q and older:
            scored = []
            for i, e in enumerate(older):
                words = rules.tokens(str(e.get("summary", "")) + " " + " ".join(e.get("topics", [])))
                hit = len(q & words)
                if hit:
                    scored.append((hit, i))
            picks = [older[i] for _, i in sorted(scored, reverse=True)[:related]]
        return sorted(picks, key=lambda e: e.get("ts", 0)) + last

    def add_followup(self, text: str, now: Optional[float] = None) -> Optional[str]:
        """気にかけていること(予定・できごと)を足す。同じことなら時刻だけ新しく。"""
        now = now or time.time()
        text = rules.clean_value(text, 120)
        if rules.is_junk(text):
            return None
        for f in self.followups:
            if not f.get("done") and (rules.same_item(f["text"], text) or rules.covers(f["text"], text)):
                f["ts"] = now
                return None
        fid = "f" + uuid.uuid4().hex[:8]
        self.followups.append({"id": fid, "text": text, "ts": now, "asked": 0, "done": False})
        self.followups = [f for f in self.followups if not f.get("done")][-self.MAX_FOLLOWUPS:]
        return fid

    def open_followups(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        now = now or time.time()
        return [f for f in self.followups
                if not f.get("done") and f.get("asked", 0) < self.FOLLOWUP_ASKS
                and now - float(f.get("ts", 0)) < self.FOLLOWUP_DAYS * DAY]

    def mark_asked(self, ids: List[str]) -> None:
        for f in self.followups:
            if f["id"] in ids:
                f["asked"] = int(f.get("asked", 0)) + 1

    def close_followup(self, fid: str) -> bool:
        for f in self.followups:
            if f["id"] == fid and not f.get("done"):
                f["done"] = True
                return True
        return False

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
        report["faded"] = self.decay_traits()
        self.followups = [f for f in self.followups
                          if not f.get("done") and now - float(f.get("ts", 0)) < self.FOLLOWUP_DAYS * DAY]
        return report

    # ------------------------------------------------------------------
    @property
    def size(self) -> int:
        """成長の指標に使う「覚えていることの量」(期限切れの予定は数えない。個性は 20 まで)。"""
        return (len(self.active_facts()) + len(self.episodes) + min(len(self.traits), 20)
                + len(self.mistakes) // 2 + len(self.expressions) // 3)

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
            "episodes": self.episodes,
            "followups": self.followups,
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
        self.self_description = d.get("self_description", "")
        self.self_history = [h for h in d.get("self_history", []) if isinstance(h, dict)][-5:]
        self.episodes = [e for e in d.get("episodes", []) if isinstance(e, dict)]
        for e in self.episodes:
            e.setdefault("topics", [])
            if "date" not in e and e.get("ts"):
                e["date"] = datetime.fromtimestamp(float(e["ts"])).strftime("%Y-%m-%d")
        self.followups = [f for f in d.get("followups", []) if isinstance(f, dict) and f.get("id")]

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
