"""気分。旧エンジン (navi/emotion.py) の Mood をほぼそのまま引き継ぐ。

  energy    元気(0..1)    話しかけられる間隔が短いほど上がる
  curiosity 好奇心(0..1)  新しい話題・知らない情報に触れると上がる
  bond      親密度(0..100) 会話を重ねるほど蓄積。成長段階のゲートの 1 つ
  valence   機嫌(-1..1)   ユーザーの感情と 👍/👎 で上下

親密度は 1 日に BOND_DAILY_SOFT_CAP を超えると増え方が 1/4 になる(1 日の長話だけで最終段階に
ならず、毎日話すほど育つ)。眠ると元気が戻る。

旧エンジンでは感情語の辞書を持たず対話のリズムだけで動かしていた。
ここでは「ユーザーの発話の感情」と「新しい話題か」を、振り返り(reflect)で
Claude に判定させて流し込む。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

BOND_DAILY_SOFT_CAP = 20.0


@dataclass
class Mood:
    energy: float = 0.55
    curiosity: float = 0.6
    bond: float = 0.0
    valence: float = 0.0
    last_input_at: float = field(default_factory=time.time)
    bond_day: str = ""          # 親密度を数えている日
    bond_today: float = 0.0     # その日に増えた親密度

    def gain_bond(self, amount: float) -> float:
        """親密度を増やす(1 日の上限を超えたら 1/4)。実際に増えた量を返す。"""
        if amount <= 0:
            return 0.0
        day = time.strftime("%Y-%m-%d")
        if day != self.bond_day:
            self.bond_day, self.bond_today = day, 0.0
        if self.bond_today >= BOND_DAILY_SOFT_CAP:
            amount *= 0.25
        before = self.bond
        self.bond = min(100.0, self.bond + amount)
        self.bond_today += self.bond - before
        return self.bond - before

    def on_input(self, n_words: int) -> None:
        now = time.time()
        gap = now - self.last_input_at
        self.last_input_at = now
        if gap < 120:
            self.energy = min(1.0, self.energy + 0.06)
        elif gap > 3600:
            self.energy = max(0.15, self.energy - 0.12)
        # 長く話してくれるほど親密度が少し多く貯まる
        self.gain_bond(0.25 + 0.02 * min(n_words, 30))

    def on_reflect(self, user_sentiment: float, n_new_things: int) -> None:
        """振り返りの結果を反映する。"""
        s = max(-1.0, min(1.0, user_sentiment))
        self.valence = max(-1.0, min(1.0, 0.8 * self.valence + 0.2 * s))
        if n_new_things > 0:
            self.curiosity = min(1.0, self.curiosity + 0.05 * math.log1p(n_new_things))
            self.gain_bond(0.3 * n_new_things)
        else:
            self.curiosity = max(0.1, self.curiosity - 0.01)

    def on_feedback(self, positive: bool) -> None:
        delta = 0.35 if positive else -0.35
        self.valence = max(-1.0, min(1.0, self.valence + delta))
        self.energy = min(1.0, self.energy + (0.05 if positive else -0.02))
        self.gain_bond(1.0 if positive else 0.1)

    def tick(self, idle_sec: float) -> None:
        """時間経過による自然減衰。放置されると元気が落ち、好奇心が溜まる。"""
        if idle_sec > 600:
            self.energy = max(0.15, self.energy - 0.01)
            self.curiosity = min(1.0, self.curiosity + 0.004)
            self.valence *= 0.995

    def after_sleep(self) -> None:
        """眠ると元気が戻り、少しわくわくする。"""
        self.energy = max(self.energy, 0.65)
        self.curiosity = min(1.0, self.curiosity + 0.05)

    # ------------------------------------------------------------------
    def label(self) -> str:
        if self.valence > 0.45:
            return "cheerful"
        if self.valence < -0.45:
            return "a bit down"
        if self.energy > 0.78:
            return "energetic"
        if self.energy < 0.28:
            return "sleepy"
        if self.curiosity > 0.8:
            return "very curious"
        return "calm"

    def label_ja(self) -> str:
        return {"cheerful": "ごきげん", "a bit down": "しょんぼり", "energetic": "げんき",
                "sleepy": "ねむい", "very curious": "そわそわ", "calm": "ふつう"}[self.label()]

    def to_dict(self) -> dict:
        return {"energy": self.energy, "curiosity": self.curiosity,
                "bond": self.bond, "valence": self.valence,
                "bond_day": self.bond_day, "bond_today": round(self.bond_today, 3)}

    def load(self, d: dict) -> None:
        self.energy = float(d.get("energy", 0.55))
        self.curiosity = float(d.get("curiosity", 0.6))
        self.bond = float(d.get("bond", 0.0))
        self.valence = float(d.get("valence", 0.0))
        self.bond_day = str(d.get("bond_day", ""))
        self.bond_today = float(d.get("bond_today", 0.0))
        self.last_input_at = time.time()
