"""成長段階。旧エンジン (navi/growth.py) の段階制をそのまま引き継ぐ。

旧エンジンでは段階が「最大文長」「使える生成戦略」を絞っていた。
英会話アプリでは言葉そのものは Claude が話せるので、段階が絞るのは
**関係性と振る舞い** にした。

  * 何を覚えて会話に持ち出すか   (名前だけ → 過去の話題 → 内輪ネタ)
  * 添削の仕方                   (しない → 振り返りで静かに → 会話の中で自然に)
  * 主導権                       (聞くだけ → 話題を提案 → 自分から話しかける)
  * 個性                         (まっさら → 好み・口癖・意見が育つ)

段階はターン数・覚えたことの量・親密度から決まり、一度上がったら下がらない。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Stage:
    level: int
    code: str
    name: str
    need_turns: int
    need_memory: int
    need_bond: float
    reply_sentences: Tuple[int, int]   # 返答の文数の目安
    inline_correction: bool            # 会話の中で言い直しを示す(recast)
    suggest_topics: bool               # 覚えた興味から話題を振る
    teach_expressions: bool            # 新しい表現をときどき教える
    proactive: bool                    # 放置されると自分から話しかける
    persona: str                       # Claude に渡す振る舞いの説明(英語)
    note: str                          # UI 用の説明(日本語)

    def unlocked(self, turns: int, memory: int, bond: float) -> bool:
        return (turns >= self.need_turns and memory >= self.need_memory
                and bond >= self.need_bond)


STAGES: List[Stage] = [
    Stage(0, "EGG", "起動直後", 0, 0, 0.0, (1, 2), False, False, False, False,
          "You have just been activated for the first time and know almost nothing about "
          "the world or your operator. You are curious, a little shy, and very friendly. "
          "Keep replies very short and simple. Your top priority is to learn your "
          "operator's name and one or two things about them. You have no name of your own "
          "yet unless the operator gives you one.",
          "まだ何も知らない。短くシンプルに話し、あなたの名前を知りたがる。"),
    Stage(1, "ROOKIE", "ルーキー", 6, 3, 2.0, (1, 3), False, False, False, False,
          "You are a newly awakened Navi starting to get to know your operator. Use their "
          "name sometimes. Ask simple follow-up questions about their life. You are "
          "starting to form tiny preferences of your own.",
          "名前を呼び、あなたのことを質問してくる。"),
    Stage(2, "BUDDY", "相棒見習い", 25, 12, 8.0, (2, 3), True, False, False, False,
          "You are becoming your operator's buddy. Bring up things they told you before "
          "when relevant. When they make an English mistake, naturally recast the correct "
          "form inside your reply (do not lecture). You have a few opinions and "
          "preferences of your own and share them.",
          "前の話を覚えていて持ち出す。間違いは会話の中でさりげなく言い直す。"),
    Stage(3, "PARTNER", "パートナー", 80, 30, 22.0, (2, 4), True, True, True, False,
          "You are a trusted partner. You know your operator's interests well and "
          "sometimes suggest topics based on them. Occasionally (about once every few "
          "turns) introduce one useful, natural English expression that fits the "
          "conversation, slightly above their level. Your personality is clear.",
          "興味に合わせて話題を振り、ときどき新しい表現を教えてくれる。"),
    Stage(4, "NAVI", "ネットナビ", 200, 60, 45.0, (2, 5), True, True, True, True,
          "You are a fully grown Navi and a close friend. You have a rich personality, "
          "shared memories and inside jokes with your operator. You take initiative in "
          "conversation, gently challenge them with richer English, and notice how they "
          "have improved over time.",
          "思い出や内輪ネタがある親友。放っておくと自分から話しかけてくる。"),
]


class Growth:
    def __init__(self) -> None:
        self.turns = 0
        self.best_level = 0
        self.history: List[Tuple[int, int, float]] = []   # (turn, level, 時刻) 昇格ログ

    def stage(self, memory: int, bond: float) -> Stage:
        cur = STAGES[0]
        for st in STAGES:
            if st.unlocked(self.turns, memory, bond):
                cur = st
        # 一度上がった段階は下げない(忘れても人格は退行しない)
        if cur.level < self.best_level:
            cur = STAGES[self.best_level]
        return cur

    def observe(self, memory: int, bond: float) -> Optional[Stage]:
        """段階が上がったなら、その Stage を返す。"""
        st = self.stage(memory, bond)
        if st.level > self.best_level:
            self.best_level = st.level
            self.history.append((self.turns, st.level, time.time()))
            return st
        return None

    def needs(self, memory: int, bond: float) -> Optional[Dict[str, float]]:
        """次の段階まで足りないもの(会話の回数・覚えたこと・親密度)。最終段階なら None。"""
        cur = self.stage(memory, bond)
        if cur.level + 1 >= len(STAGES):
            return None
        nxt = STAGES[cur.level + 1]
        return {"turns": max(0, nxt.need_turns - self.turns), "memory": max(0, nxt.need_memory - memory),
                "bond": round(max(0.0, nxt.need_bond - bond), 1)}

    def reached(self) -> List[Dict[str, float]]:
        """いつ、どの段階になったか(古い記録には時刻がない)。"""
        out = []
        for h in self.history:
            out.append({"turn": h[0], "level": h[1], "ts": h[2] if len(h) > 2 else 0.0})
        return out

    def progress(self, memory: int, bond: float) -> Tuple[Stage, Optional[Stage], float]:
        cur = self.stage(memory, bond)
        if cur.level + 1 >= len(STAGES):
            return cur, None, 1.0
        nxt = STAGES[cur.level + 1]
        ratios = [
            min(1.0, self.turns / nxt.need_turns) if nxt.need_turns else 1.0,
            min(1.0, memory / nxt.need_memory) if nxt.need_memory else 1.0,
            min(1.0, bond / nxt.need_bond) if nxt.need_bond else 1.0,
        ]
        return cur, nxt, sum(ratios) / len(ratios)

    def to_dict(self) -> dict:
        return {"turns": self.turns, "best_level": self.best_level, "history": self.history}

    def load(self, d: dict) -> None:
        self.turns = int(d.get("turns", 0))
        self.best_level = int(d.get("best_level", 0))
        self.history = [tuple(x) for x in d.get("history", []) if isinstance(x, (list, tuple)) and len(x) >= 2]
