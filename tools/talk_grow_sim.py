"""会話ナビ(talk)の成長の早さを見積もるシミュレーター。

いくつかの使い方(話す曜日・時間帯・1 日の往復・発言の長さ・👍 の数)で、出会ってから何日目に
各段階・NAVI のあとの ★・各親しさに届くかを表にする。docs/navi_growth.md・docs/navi_growth_2.md の表はこれで作る。

    python tools/talk_grow_sim.py                 # 180 日ぶん
    python tools/talk_grow_sim.py --days 365 --markdown

段階の条件(Growth)と親密度の増え方(Mood: 1 往復の量・1 日の目安・理由ごとの上限)は本物を使う。
覚えたことの増え方だけは簡単なモデルで近似する(新しく知ることは、知るほど減っていく)。
乱数は使わず、期待値で積み上げる(何度動かしても同じ表になる)。
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from talk.growth import CLOSENESS, GATES, STAGES, Growth, closeness  # noqa: E402
from talk.mood import Mood  # noqa: E402

DAY = 86400.0
GATE_JA = dict(GATES)


@dataclass
class Pattern:
    key: str
    ja: str
    weekdays: Tuple[int, ...]      # 話す日(出会った日を 0 として、7 で割った余り)
    turns: int                     # 1 日の往復
    words: int                     # 1 回の発言の英単語の数
    thumbs: float = 0.5            # 1 日の 👍
    asks: float = 0.5              # 1 日に、ナビ自身のことを聞く回数
    first_days: int = 0            # はじめの何日かだけ毎日たくさん話す(その日数)
    first_turns: int = 0           # そのときの 1 日の往復
    start_hour: float = 19.0       # 話しはじめる時刻(23.5 なら 23 時半。日をまたいでもよい)
    gap: float = 90.0              # 1 往復の間(秒)


PATTERNS: List[Pattern] = [
    Pattern("light", "週 2 日・1 日 6 往復(短い発言)", (0, 3), 6, 5, thumbs=0.3, asks=0.2),
    Pattern("casual", "週 3 日・1 日 10 往復", (0, 2, 4), 10, 8),
    Pattern("daily", "毎日 10 往復", tuple(range(7)), 10, 8, thumbs=1.0),
    Pattern("heavy", "毎日 30 往復(長めの発言)", tuple(range(7)), 30, 12, thumbs=2.0, asks=1.0),
    Pattern("burst", "最初の 3 日は 1 日 60 往復、あとは週 1 日 10 往復", (0,), 10, 8, first_days=3, first_turns=60),
    Pattern("owl", "毎晩 23 時半から 20 往復(日をまたぐ)", tuple(range(7)), 20, 8, thumbs=1.0, start_hour=23.5,
            gap=240.0),
]
STAR_COLS = (1, 3)                 # 表に出す ★


class MemoryModel:
    """覚えたこと(memory.size_parts)の近似。新しく知る割合は、知るほど減る。"""

    FACT_ROOM = 80.0        # あなたについて知りうることの目安
    FACT_RATE = 0.35        # はじめのうち、1 往復で新しく知る数(期待値)

    def __init__(self) -> None:
        self.facts = 0.0
        self.episodes = 0
        self.traits = 0.0
        self.mistakes = 0.0
        self.expressions = 0.0
        self.moments = 0.0

    def turn(self) -> float:
        """1 往復。新しく知った数(期待値)を返す。"""
        new = self.FACT_RATE * max(0.0, 1.0 - self.facts / self.FACT_ROOM)
        self.facts += new
        self.mistakes = min(16.0, self.mistakes + 1 / 12)
        self.expressions = min(30.0, self.expressions + 1 / 20)
        return new

    def end_of_day(self, level: int) -> float:
        """眠って整理する(思い出は 1 日 1 つ)。新しくできた名場面の数(期待値)を返す。"""
        self.episodes = min(60, self.episodes + 1)
        self.traits = min(12.0, self.traits + 0.5)
        moment = 0.25 if level >= 2 else 0.0           # 名場面は BUDDY から、4 日に 1 つほど
        self.moments += moment
        return moment

    def size(self) -> int:
        return (int(self.facts) + self.episodes + int(min(20.0, self.traits)) + int(self.mistakes) // 2
                + int(self.expressions) // 3 + int(self.moments))


def simulate(p: Pattern, days: int) -> Dict[str, object]:
    """出会った日から days 日。段階・親しさに届いた (日目, 往復の数) と、最後まで足りなかった条件。"""
    start = datetime(2026, 1, 5, 0, 0).timestamp()
    g = Growth()
    mood = Mood(last_input_at=start - 30 * DAY)
    mem = MemoryModel()
    stage_at: Dict[int, Tuple[int, int]] = {}
    last_gate: Dict[int, str] = {}
    close_at: Dict[str, Tuple[int, int]] = {}
    star_at: Dict[int, Tuple[int, int]] = {}
    # 👍・ナビへの質問・予定の報告(週に 1 回ほど): 1 日あたりの数を貯めて、その日の往復に散らす
    extras = (("thumbs", p.thumbs, 1.0), ("ask", p.asks, 0.3), ("followup", 1 / 7, 0.8))
    acc = {k: 0.0 for k, _, _ in extras}
    prev_bn = ""
    for d in range(days):
        burst = d < p.first_days
        if not burst and (d % 7) not in p.weekdays:
            continue
        n = p.first_turns if burst else p.turns
        t0 = start + d * DAY + p.start_hour * 3600
        at: Dict[int, List[Tuple[str, float]]] = {}
        for key, per_day, amount in extras:
            acc[key] += per_day
            cnt = int(acc[key])
            acc[key] -= cnt
            for k in range(cnt):
                at.setdefault((k + 1) * n // (cnt + 1), []).append((key, amount))
        for i in range(n):
            now = t0 + i * p.gap
            first_today = g.note_talk(now)
            gap = now - mood.last_input_at
            mood.on_input(p.words, now, 1.0)
            if first_today:
                mood.gain_bond(0.5, "daily", now)
                if gap >= 2 * DAY:
                    mood.gain_bond(1.0, "reunion", now)
            g.turns += 1
            mood.gain_bond(0.3 * mem.turn(), "new", now)
            for reason, amount in at.get(i, []):
                mood.gain_bond(amount, reason, now)
            m = {"turns": g.turns, "memory": mem.size(), "bond": mood.bond, "days": len(g.days)}
            bn = g.bottleneck(m)
            for s in g.observe(m, "sim", now):
                stage_at.setdefault(s.level, (d + 1, g.turns))
                last_gate.setdefault(s.level, prev_bn)
            for k in g.observe_stars(m, now):
                star_at.setdefault(k, (d + 1, g.turns))
            prev_bn = bn or ""
            c = closeness(mood.bond, len(g.days))
            for x in CLOSENESS:
                if x.at <= c.at:
                    close_at.setdefault(x.key, (d + 1, g.turns))
        mood.gain_bond(1.0 * mem.end_of_day(g.best_level), "moment", t0 + n * p.gap)
    return {"stage": stage_at, "gate": last_gate, "close": close_at, "stars": star_at, "turns": g.turns,
            "bond": round(mood.bond, 1), "memory": mem.size(), "days": len(g.days)}


def cell(x: Optional[Tuple[int, int]]) -> str:
    return f"{x[0]} 日目({x[1]} 往復)" if x else "—"


def table(days: int, markdown: bool) -> str:
    rows = [(p, simulate(p, days)) for p in PATTERNS]
    stages = [s for s in STAGES if s.level > 0]
    near = [c for c in CLOSENESS if c.at >= 8]
    out: List[str] = []
    head1 = ["使い方"] + [f"Lv.{s.level} {s.code}" for s in stages] + [f"★{k}" for k in STAR_COLS]
    head2 = ["使い方"] + [f"{c.ja}({c.at})" for c in near]
    for head, cols in ((head1, [lambda r, s=s: cell(r["stage"].get(s.level)) for s in stages]
                        + [lambda r, k=k: cell(r["stars"].get(k)) for k in STAR_COLS]),
                       (head2, [lambda r, c=c: cell(r["close"].get(c.key)) for c in near])):
        if markdown:
            out.append("| " + " | ".join(head) + " |")
            out.append("|" + "---|" * len(head))
        else:
            out.append("  ".join(head))
        for p, r in rows:
            vals = [p.ja] + [f(r) for f in cols]
            out.append(("| " + " | ".join(vals) + " |") if markdown else "  ".join(vals))
        out.append("")
    gate_head = ["使い方"] + [f"Lv.{s.level} で最後に満たした条件" for s in stages]
    if markdown:
        out.append("| " + " | ".join(gate_head) + " |")
        out.append("|" + "---|" * len(gate_head))
    else:
        out.append("  ".join(gate_head))
    for p, r in rows:
        vals = [p.ja] + [GATE_JA.get(r["gate"].get(s.level, ""), "—") if s.level in r["stage"] else "—" for s in stages]
        out.append(("| " + " | ".join(vals) + " |") if markdown else "  ".join(vals))
    out.append("")
    out.append(f"({days} 日後) " + "・".join(f"{p.key}: 会話 {r['turns']} 往復・親密度 {r['bond']}・覚えたこと {r['memory']}・"
                                          f"話した日 {r['days']}" for p, r in rows))
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=180, help="何日ぶん見るか")
    ap.add_argument("--markdown", action="store_true", help="Markdown の表で出す")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(table(max(1, args.days), args.markdown))


if __name__ == "__main__":
    main()
