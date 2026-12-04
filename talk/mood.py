"""気分と親密度。旧エンジン (navi/emotion.py) の Mood を引き継ぐ。

  energy    元気(0..1)    すぐ返事が来ると上がる。10 分〜3 時間放っておかれると少しずつ下がり(退屈)、
                          3 時間を超えると休んで戻る(0.65 へ)。眠っても戻る
  curiosity 好奇心(0..1)  新しい話題・知らない情報に触れると上がる。放っておかれると少しずつ溜まる
  bond      親密度(0..100) 会話を重ねるほど蓄積する。成長段階の条件の 1 つ。下がらない
  valence   機嫌(-1..1)   あなたの気持ちと 👍/👎 で上下する(悪い気持ちには引きずられすぎない)

親密度は、増えた理由(会話・新しく知った・👍・今日も話せた…)ごとに日ごとに記録する(30 日分)。
1 日の区切りは朝 4 時(growth.day_key と同じ。夜ふかしの長話で 1 日の上限がリセットされない)。
1 日に BOND_DAILY_SOFT_CAP を超えると増え方が 1/4 になり(1 日の長話だけで最終段階にならず、毎日話すほど育つ)、
👍 などは理由ごとにも 1 日の上限がある (BOND_REASON_CAPS)。
時間による変化は経過時間で計算する(常駐スレッドの刻みの間隔によらない)。
気分の理由(久しぶりに会えた・👍 をもらった…)と、あなたの最近の気持ちも覚える。

旧エンジンでは感情語の辞書を持たず対話のリズムだけで動かしていた。
ここでは「ユーザーの発話の感情」と「新しい話題か」を、振り返り(reflect)で Claude に判定させて流し込む。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from .growth import day_key, life_date

BOND_DAILY_SOFT_CAP = 20.0
# 理由ごとの 1 日の上限(増やす前の量で)。同じ理由だけで 1 日に何度も増えない
BOND_REASON_CAPS: Dict[str, float] = {"thumbs": 5.0, "ask": 0.9, "new": 6.0, "moment": 3.0, "trust": 2.0,
                                      "followup": 2.4, "progress": 2.0, "proactive": 1.8, "reunion": 1.0,
                                      "daily": 0.5}
BOND_LOG_DAYS = 30
BOND_REASONS = ("talk", "new", "thumbs", "daily", "reunion", "followup", "moment", "trust", "proactive",
                "progress", "ask")
MOOD_REASONS_EN: Dict[str, str] = {
    "missed": "the operator came back after a few days",
    "back": "the operator came back after a while",
    "thumbs_up": "the operator liked your last reply",
    "thumbs_down": "the operator did not like your last reply",
    "fun": "the conversation is fun",
    "sad": "the operator seemed down",
    "rested": "you just had a good rest",
    "grew": "you feel you have grown a little thanks to your talks",
    "closer": "you feel closer to the operator than before",
    "celebrated": "you just celebrated a special day together",
    "proud": "the operator used an expression you taught them",
}
MOOD_REASONS_JA: Dict[str, str] = {
    "missed": "久しぶりに会えた", "back": "また来てくれた", "thumbs_up": "👍 をもらった",
    "thumbs_down": "👎 をもらった", "fun": "話が楽しい", "sad": "あなたが元気なさそう", "rested": "ぐっすり眠った",
    "grew": "成長できた", "closer": "親しくなれた", "celebrated": "記念日を祝えた", "proud": "教えた表現を使ってくれた",
}
BOND_REASONS_JA: Dict[str, str] = {
    "talk": "会話", "new": "新しく知った", "thumbs": "👍", "daily": "今日も話せた", "reunion": "久しぶりの再会",
    "followup": "予定の報告", "moment": "名場面", "trust": "打ち明けてくれた", "proactive": "話しかけに応えた",
    "progress": "あなたの伸び", "ask": "ナビへの質問",
}
REASON_TTL = 3600.0             # 気分の理由を覚えている時間
BORED_AFTER = 600.0             # これより長く放っておかれると退屈してくる
REST_AFTER = 3 * 3600.0         # これより長いと、休んで元気が戻る
USER_MOOD_SEC = 6 * 3600.0      # あなたの「最近の気持ち」に使う時間
LABEL_MARGIN = 0.05             # 気分のラベルの境目の幅(ころころ変わらない)


def _day(ts: float) -> str:
    """親密度を数える 1 日(朝 4 時で区切る。growth.day_key と同じ)。"""
    return day_key(ts)


def _clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return lo if f < lo else hi if f > hi else f


@dataclass
class Mood:
    energy: float = 0.55
    curiosity: float = 0.6
    bond: float = 0.0
    valence: float = 0.0
    last_input_at: float = field(default_factory=time.time)
    bond_day: str = ""          # 親密度を数えている日
    bond_today: float = 0.0     # その日に増えた親密度
    raw_today: Dict[str, float] = field(default_factory=dict)            # その日の理由ごとの量(上限を数える)
    bond_log: Dict[str, Dict[str, float]] = field(default_factory=dict)  # 日 → 理由 → 増えた親密度
    reason: str = ""            # 気分の理由(MOOD_REASONS_EN のキー)
    reason_ts: float = 0.0
    label_now: str = ""         # いまの気分のラベル(境目に幅を持たせるため)
    user_recent: List[List[float]] = field(default_factory=list)          # あなたの気持ち [時刻, -1..1]
    tick_at: float = 0.0        # 時間の変化を最後に計算した時刻

    # --- 親密度 -------------------------------------------------------------
    def _roll_day(self, now: float) -> str:
        day = _day(now)
        if day != self.bond_day:
            self.bond_day, self.bond_today, self.raw_today = day, 0.0, {}
        return day

    def gain_bond(self, amount: float, reason: str = "talk", now: Optional[float] = None) -> float:
        """親密度を増やす(1 日の上限を超えたら 1/4。理由ごとの上限も)。実際に増えた量を返す。"""
        if amount <= 0:
            return 0.0
        now = time.time() if now is None else now
        day = self._roll_day(now)
        cap = BOND_REASON_CAPS.get(reason)
        if cap is not None:
            amount = min(amount, cap - self.raw_today.get(reason, 0.0))
            if amount <= 0:
                return 0.0
            self.raw_today[reason] = round(self.raw_today.get(reason, 0.0) + amount, 4)
        if self.bond_today >= BOND_DAILY_SOFT_CAP:
            amount *= 0.25
        before = self.bond
        self.bond = min(100.0, self.bond + amount)
        got = self.bond - before
        self.bond_today += got
        if got > 0:
            log = self.bond_log.setdefault(day, {})
            log[reason] = round(log.get(reason, 0.0) + got, 4)
            if len(self.bond_log) > BOND_LOG_DAYS:
                for k in sorted(self.bond_log)[:len(self.bond_log) - BOND_LOG_DAYS]:
                    del self.bond_log[k]
        return got

    def today(self, now: Optional[float] = None) -> float:
        """今日増えた親密度。"""
        now = time.time() if now is None else now
        return self.bond_today if self.bond_day == _day(now) else 0.0

    def capped_today(self, now: Optional[float] = None) -> bool:
        """今日はもう 1 日の上限に届いたか(ここからは増え方が 1/4)。"""
        return self.today(now) >= BOND_DAILY_SOFT_CAP

    def bond_days(self, n: int = 14, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """直近 n 日の、1 日に増えた親密度と理由の内訳(古い順。話さなかった日は 0)。"""
        today = life_date(time.time() if now is None else now)
        out = []
        for i in range(n - 1, -1, -1):
            d = (today - timedelta(days=i)).isoformat()
            parts = {k: round(v, 2) for k, v in self.bond_log.get(d, {}).items() if v > 0}
            total = round(sum(parts.values()), 2)
            out.append({"date": d, "total": total, "parts": parts, "capped": total >= BOND_DAILY_SOFT_CAP})
        return out

    def bond_parts(self, days: int = 30, now: Optional[float] = None) -> Dict[str, float]:
        """直近 days 日に、何で親密度が増えたか(多い順)。"""
        start = (life_date(time.time() if now is None else now) - timedelta(days=days - 1)).isoformat()
        tot: Dict[str, float] = {}
        for d, parts in self.bond_log.items():
            if d >= start:
                for k, v in parts.items():
                    tot[k] = tot.get(k, 0.0) + v
        return {k: round(v, 2) for k, v in sorted(tot.items(), key=lambda kv: -kv[1]) if v > 0}

    # --- 出来事 -------------------------------------------------------------
    def on_input(self, n_words: int, now: Optional[float] = None, weight: float = 1.0) -> float:
        """あなたが話しかけた。前の発言からの間(秒)を返す。
        weight = 会話で増える親密度の重み(聞き取りが不確かなら 0・相づちだけなら 0.5)。"""
        now = time.time() if now is None else now
        gap = max(0.0, now - self.last_input_at)
        self.tick(gap, now)                        # 放っておかれた分を先に(アプリを閉じていたときも)
        self.last_input_at = now
        if gap < 120:
            self.energy = min(1.0, self.energy + 0.06)
        if gap >= 2 * 86400:                       # 久しぶりに会えてうれしい(元気は休んで戻っている)
            self.valence = min(1.0, self.valence + 0.2)
            self.curiosity = min(1.0, self.curiosity + 0.1)
            self.set_reason("missed", now)
        elif gap >= 3600:
            self.set_reason("back", now)
        if weight > 0:                             # 長く話してくれるほど親密度が少し多く貯まる
            self.gain_bond(weight * (0.25 + 0.02 * min(n_words, 30)), "talk", now)
        self._relabel()
        return gap

    def on_reflect(self, user_sentiment: float, n_new_things: int, now: Optional[float] = None) -> None:
        """振り返りの結果を反映する。あなたが沈んでいても、ナビの機嫌は引きずられすぎない(半分)。"""
        now = time.time() if now is None else now
        s = _clamp(user_sentiment, -1.0, 1.0, 0.0)
        w = 0.2 if s >= 0 else 0.1
        self.valence = max(-1.0, min(1.0, (1 - w) * self.valence + w * s))
        if n_new_things > 0:
            self.curiosity = min(1.0, self.curiosity + 0.05 * math.log1p(n_new_things))
            self.gain_bond(0.3 * n_new_things, "new", now)
        else:
            self.curiosity = max(0.1, self.curiosity - 0.01)
        self.user_recent.append([round(now, 1), round(s, 2)])
        del self.user_recent[:-8]
        if s >= 0.5:
            self.set_reason("fun", now)
        elif s <= -0.4:
            self.set_reason("sad", now)
        self._relabel()

    def on_feedback(self, positive: bool, now: Optional[float] = None) -> None:
        """👍 / 👎(評価が変わったときだけ呼ぶ)。👎 では親密度は増えない。"""
        delta = 0.35 if positive else -0.35
        self.valence = max(-1.0, min(1.0, self.valence + delta))
        self.energy = max(0.0, min(1.0, self.energy + (0.05 if positive else -0.02)))
        if positive:
            self.gain_bond(1.0, "thumbs", now)
        self.set_reason("thumbs_up" if positive else "thumbs_down", now)
        self._relabel()

    def tick(self, idle_sec: float, now: Optional[float] = None) -> None:
        """時間による変化(前に計算したときからの経過時間で)。10 分〜3 時間は退屈して元気が下がり、
        3 時間を超えると休んで戻る。好奇心は溜まり、機嫌は落ち着いていく。"""
        now = time.time() if now is None else now
        last = self.tick_at or (now - idle_sec)
        dt = max(0.0, now - last)
        self.tick_at = now
        quiet = min(dt, max(0.0, idle_sec - BORED_AFTER))     # 放っておかれた時間のうち、10 分を超えた分
        if quiet <= 0:
            return
        h = quiet / 3600.0
        target, rate = (0.65, 0.5) if idle_sec >= REST_AFTER else (0.35, 0.3)
        self.energy += (target - self.energy) * (1 - math.exp(-rate * h))
        self.curiosity = min(1.0, self.curiosity + 0.05 * h)
        self.valence *= math.exp(-0.1 * h)
        self._relabel()

    def on_event(self, key: str, now: Optional[float] = None, lift: float = 0.1) -> None:
        """うれしい出来事(成長できた・親しくなれた・記念日を祝えた・教えた表現を使ってくれた)。
        機嫌が少し上がり、気分の理由になる。"""
        self.valence = min(1.0, self.valence + max(0.0, lift))
        if key in MOOD_REASONS_EN:
            self.set_reason(key, now)
        self._relabel()

    def after_sleep(self, now: Optional[float] = None) -> None:
        """眠ると元気が戻り、少しわくわくする。"""
        self.energy = max(self.energy, 0.65)
        self.curiosity = min(1.0, self.curiosity + 0.05)
        self.set_reason("rested", now)
        self._relabel()

    # --- 気分の理由・あなたの気持ち -------------------------------------------
    def set_reason(self, key: str, now: Optional[float] = None) -> None:
        self.reason, self.reason_ts = key, time.time() if now is None else now

    def mood_reason(self, now: Optional[float] = None) -> str:
        """いまの気分の理由(1 時間以内のもの。なければ "")。"""
        now = time.time() if now is None else now
        ok = self.reason in MOOD_REASONS_EN and 0 <= now - self.reason_ts < REASON_TTL
        return self.reason if ok else ""

    def operator_mood(self, now: Optional[float] = None) -> Optional[float]:
        """あなたの最近の気持ち(6 時間以内の直近 3 往復の平均。なければ None)。"""
        now = time.time() if now is None else now
        recent = [s for ts, s in self.user_recent if 0 <= now - ts <= USER_MOOD_SEC][-3:]
        return round(sum(recent) / len(recent), 2) if recent else None

    def day_mood(self, now: Optional[float] = None) -> str:
        """その日のあなたの気持ちの傾向(睡眠の材料)。"""
        day = _day(time.time() if now is None else now)
        xs = [s for ts, s in self.user_recent if _day(ts) == day]
        if len(xs) < 2:
            return ""
        avg = sum(xs) / len(xs)
        return ("mostly cheerful" if avg >= 0.35 else "a bit down at times" if avg <= -0.2 else "calm")

    # ------------------------------------------------------------------
    def _raw_label(self, keep: str = "") -> str:
        """気分のラベル。いまのラベル(keep)からは、境目を LABEL_MARGIN 越えるまで変わらない。"""
        m = LABEL_MARGIN

        def above(lbl: str, x: float, th: float) -> bool:
            return x > (th - m if lbl == keep else th)

        def below(lbl: str, x: float, th: float) -> bool:
            return x < (th + m if lbl == keep else th)

        if above("cheerful", self.valence, 0.45):
            return "cheerful"
        if below("a bit down", self.valence, -0.45):
            return "a bit down"
        if above("energetic", self.energy, 0.78):
            return "energetic"
        if below("sleepy", self.energy, 0.28):
            return "sleepy"
        if above("very curious", self.curiosity, 0.8):
            return "very curious"
        return "calm"

    def _relabel(self) -> None:
        self.label_now = self._raw_label(self.label_now)

    def label(self) -> str:
        return self._raw_label(self.label_now)

    def label_ja(self) -> str:
        return {"cheerful": "ごきげん", "a bit down": "しょんぼり", "energetic": "げんき",
                "sleepy": "ねむい", "very curious": "そわそわ", "calm": "ふつう"}[self.label()]

    def energy_words(self) -> str:
        """元気を数字ではなく言葉で(指示に入れる)。"""
        e = self.energy
        return ("full of energy" if e >= 0.75 else "fairly lively" if e >= 0.45
                else "a little tired" if e >= 0.28 else "sleepy")

    def to_dict(self) -> dict:
        return {"energy": self.energy, "curiosity": self.curiosity,
                "bond": self.bond, "valence": self.valence,
                "bond_day": self.bond_day, "bond_today": round(self.bond_today, 3),
                "raw_today": self.raw_today, "bond_log": self.bond_log,
                "reason": self.reason, "reason_ts": self.reason_ts, "label_now": self.label_now,
                "user_recent": self.user_recent, "last_input_at": self.last_input_at, "tick_at": self.tick_at}

    def load(self, d: dict) -> None:
        """読み込む。範囲の外の値・数でない値は丸める(壊れた値でも起動できる)。"""
        d = d if isinstance(d, dict) else {}
        now = time.time()
        self.energy = _clamp(d.get("energy", 0.55), 0.0, 1.0, 0.55)
        self.curiosity = _clamp(d.get("curiosity", 0.6), 0.0, 1.0, 0.6)
        self.bond = _clamp(d.get("bond", 0.0), 0.0, 100.0, 0.0)
        self.valence = _clamp(d.get("valence", 0.0), -1.0, 1.0, 0.0)
        self.bond_day = str(d.get("bond_day", "") or "")
        self.bond_today = _clamp(d.get("bond_today", 0.0), 0.0, 100.0, 0.0)
        raw = d.get("raw_today") if isinstance(d.get("raw_today"), dict) else {}
        self.raw_today = {str(k): _clamp(v, 0.0, 100.0, 0.0) for k, v in raw.items()}
        self.bond_log = {}
        logs = d.get("bond_log") if isinstance(d.get("bond_log"), dict) else {}
        for day, parts in logs.items():
            try:
                date.fromisoformat(str(day))
            except ValueError:
                continue
            if isinstance(parts, dict):
                self.bond_log[str(day)] = {str(k): _clamp(v, 0.0, 100.0, 0.0) for k, v in parts.items()}
        for k in sorted(self.bond_log)[:max(0, len(self.bond_log) - BOND_LOG_DAYS)]:
            del self.bond_log[k]
        if not logs and self.bond_today > 0 and self.bond_day:      # 前の形式: その日の分は「会話」として
            try:
                date.fromisoformat(self.bond_day)
                self.bond_log[self.bond_day] = {"talk": round(self.bond_today, 4)}
            except ValueError:
                pass
        self.reason = str(d.get("reason", "") or "")
        self.reason_ts = _clamp(d.get("reason_ts", 0.0), 0.0, now + 60, 0.0)
        self.label_now = str(d.get("label_now", "") or "")
        self.user_recent = [[_clamp(x[0], 0.0, now + 60, 0.0), _clamp(x[1], -1.0, 1.0, 0.0)]
                            for x in (d.get("user_recent") or []) if isinstance(x, (list, tuple)) and len(x) == 2][-8:]
        # 最後に話しかけられた時刻(再起動しても「久しぶり」がわかる。未来の時刻は今にする)
        last = _clamp(d.get("last_input_at", now), 0.0, now, now)
        self.last_input_at = last or now
        self.tick_at = _clamp(d.get("tick_at", 0.0), 0.0, now, 0.0)
