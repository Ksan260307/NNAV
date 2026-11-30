"""長期記憶。

旧エンジンの事実ストア (navi/facts.py) の設計を引き継ぐ。

  * 一度で覚える       … 統計ではなく記憶。1 回言われれば次のターンから使う
  * 訂正が通る         … 値が 1 つに定まる関係(名前・出身…)は言い直しが勝つ
  * 矛盾は消さない     … 古い値は previous に残し「前はこうだった」と言える
  * 確信度             … 言われた回数 x 新しさ

旧エンジンは格助詞から事実を取り出していたが、ここでは会話の振り返りで
Claude が抽出した (subject, key, value) を受け取る。

ほかに、英会話アプリとしての記憶を持つ。

  english   … ユーザーの英語: 推定レベル、繰り返すミス、上手に使えた表現
  self      … ナビ自身: 会話の中で育った好み・口癖・性格
  episodes  … 睡眠中に要約された「一緒に話したこと」の思い出
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

SUBJECTS = ("user", "navi")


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

    def confidence(self, now_turn: int) -> float:
        recency = 1.0 / (1.0 + max(0, now_turn - self.turn) / 80.0)
        return (1.0 + math.log1p(self.count)) * (0.35 + 0.65 * recency)

    def text(self) -> str:
        who = "User" if self.subject == "user" else "You (Navi)"
        s = f"{who} — {self.key.replace('_', ' ')}: {self.value}"
        if self.previous:
            s += f" (previously: {', '.join(self.previous[-2:])})"
        return s


@dataclass
class Mistake:
    pattern: str           # 例 "third-person -s", "article a/the"
    wrong: str
    right: str
    count: float = 1.0
    last_turn: int = 0


class Memory:
    MAX_FACTS = 400
    MAX_MISTAKES = 60
    MAX_EXPRESSIONS = 80
    MAX_EPISODES = 40
    MAX_TRAITS = 30

    def __init__(self) -> None:
        self.facts: Dict[Tuple[str, str], List[Fact]] = {}
        self.level: str = "unknown"          # CEFR 推定 (A1..C2)
        self.level_history: List[Tuple[int, str]] = []
        self.mistakes: Dict[str, Mistake] = {}
        self.expressions: List[str] = []     # ユーザーが上手に使えた表現
        self.taught: List[str] = []          # ナビが教えた表現
        self.traits: Dict[str, float] = {}   # ナビの性格・好み・口癖 -> 強さ
        self.self_description: str = ""     # 睡眠中に書き直される自己像
        self.episodes: List[Dict[str, object]] = []

    # ------------------------------------------------------------------
    # 事実
    # ------------------------------------------------------------------
    def learn_fact(self, subject: str, key: str, value: str, functional: bool,
                   turn: int) -> Optional[str]:
        """覚える。訂正・矛盾があれば説明文を返す(UI に出す)。"""
        subject = subject if subject in SUBJECTS else "user"
        key, value = _k(key), _norm(value)
        if not key or not value or len(value) > 120:
            return None
        bucket = self.facts.setdefault((subject, key), [])
        for f in bucket:
            if f.value.lower() == value.lower():
                f.count += 1.0
                f.turn, f.ts = turn, time.time()
                return None
        if functional and bucket:
            cur = bucket[0]
            old = cur.value
            cur.previous.append(old)
            del cur.previous[:-5]
            cur.value, cur.turn, cur.ts, cur.count = value, turn, time.time(), 1.0
            return f"{key}: {old} → {value}"
        bucket.append(Fact(subject, key, value, functional, turn))
        self._prune_facts(turn)
        return None

    def forget_fact(self, subject: str, key: str, value: Optional[str] = None) -> bool:
        bucket = self.facts.get((subject, _k(key)))
        if not bucket:
            return False
        if value is None:
            del self.facts[(subject, _k(key))]
            return True
        before = len(bucket)
        bucket[:] = [f for f in bucket if f.value.lower() != _norm(value).lower()]
        if not bucket:
            del self.facts[(subject, _k(key))]
        return len(bucket) != before

    def all_facts(self) -> List[Fact]:
        return [f for b in self.facts.values() for f in b]

    def top_facts(self, turn: int, n: int = 40) -> List[Fact]:
        facts = self.all_facts()
        facts.sort(key=lambda f: -f.confidence(turn))
        return facts[:n]

    def get(self, subject: str, key: str) -> Optional[str]:
        b = self.facts.get((subject, _k(key)))
        return b[0].value if b else None

    def _prune_facts(self, turn: int) -> None:
        facts = self.all_facts()
        if len(facts) <= self.MAX_FACTS:
            return
        facts.sort(key=lambda f: f.confidence(turn))
        for f in facts[: len(facts) - self.MAX_FACTS]:
            self.forget_fact(f.subject, f.key, f.value)

    # ------------------------------------------------------------------
    # 英語
    # ------------------------------------------------------------------
    def set_level(self, level: str, turn: int) -> None:
        level = _norm(level).upper()
        if level not in ("A1", "A2", "B1", "B2", "C1", "C2"):
            return
        if level != self.level:
            self.level = level
            self.level_history.append((turn, level))
            del self.level_history[:-30]

    def add_mistake(self, pattern: str, wrong: str, right: str, turn: int) -> None:
        key = _k(pattern)
        if not key:
            return
        m = self.mistakes.get(key)
        if m:
            m.count += 1.0
            m.wrong, m.right, m.last_turn = _norm(wrong), _norm(right), turn
        else:
            self.mistakes[key] = Mistake(_norm(pattern), _norm(wrong), _norm(right), 1.0, turn)
        if len(self.mistakes) > self.MAX_MISTAKES:
            worst = sorted(self.mistakes.items(), key=lambda kv: (kv[1].count, kv[1].last_turn))
            for k, _ in worst[: len(self.mistakes) - self.MAX_MISTAKES]:
                del self.mistakes[k]

    def recurring_mistakes(self, n: int = 6) -> List[Mistake]:
        ms = sorted(self.mistakes.values(), key=lambda m: (-m.count, -m.last_turn))
        return ms[:n]

    def add_expression(self, expr: str) -> None:
        self._push_unique(self.expressions, _norm(expr), self.MAX_EXPRESSIONS)

    def add_taught(self, expr: str) -> None:
        self._push_unique(self.taught, _norm(expr), self.MAX_EXPRESSIONS)

    @staticmethod
    def _push_unique(lst: List[str], item: str, cap: int) -> None:
        if not item or len(item) > 120:
            return
        low = item.lower()
        lst[:] = [x for x in lst if x.lower() != low]
        lst.append(item)
        del lst[:-cap]

    # ------------------------------------------------------------------
    # ナビ自身
    # ------------------------------------------------------------------
    def grow_trait(self, trait: str, amount: float = 1.0) -> None:
        trait = _norm(trait)
        if not trait or len(trait) > 100:
            return
        for k in list(self.traits):
            if k.lower() == trait.lower():
                self.traits[k] += amount
                break
        else:
            self.traits[trait] = amount
        if len(self.traits) > self.MAX_TRAITS:
            weakest = sorted(self.traits.items(), key=lambda kv: kv[1])
            for k, _ in weakest[: len(self.traits) - self.MAX_TRAITS]:
                del self.traits[k]

    def top_traits(self, n: int = 10) -> List[str]:
        return [k for k, _ in sorted(self.traits.items(), key=lambda kv: -kv[1])[:n]]

    def add_episode(self, summary: str, turn: int) -> None:
        summary = _norm(summary)
        if not summary:
            return
        self.episodes.append({"ts": time.time(), "turn": turn, "summary": summary})
        del self.episodes[:-self.MAX_EPISODES]

    # ------------------------------------------------------------------
    @property
    def size(self) -> int:
        """成長の指標に使う「覚えていることの量」。"""
        return (len(self.all_facts()) + len(self.episodes) + len(self.traits)
                + len(self.mistakes) // 2 + len(self.expressions) // 3)

    def to_dict(self) -> dict:
        return {
            "facts": [asdict(f) for f in self.all_facts()],
            "level": self.level,
            "level_history": self.level_history,
            "mistakes": [asdict(m) for m in self.mistakes.values()],
            "expressions": self.expressions,
            "taught": self.taught,
            "traits": self.traits,
            "self_description": self.self_description,
            "episodes": self.episodes,
        }

    def load(self, d: dict) -> None:
        self.facts = {}
        for raw in d.get("facts", []):
            try:
                f = Fact(**raw)
            except TypeError:
                continue
            self.facts.setdefault((f.subject, f.key), []).append(f)
        self.level = d.get("level", "unknown")
        self.level_history = [tuple(x) for x in d.get("level_history", [])]
        self.mistakes = {}
        for raw in d.get("mistakes", []):
            try:
                m = Mistake(**raw)
            except TypeError:
                continue
            self.mistakes[_k(m.pattern)] = m
        self.expressions = list(d.get("expressions", []))
        self.taught = list(d.get("taught", []))
        self.traits = {str(k): float(v) for k, v in d.get("traits", {}).items()}
        self.self_description = d.get("self_description", "")
        self.episodes = list(d.get("episodes", []))
