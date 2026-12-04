"""成長段階・できること・親しさ・ふたりの歩み。

旧エンジン (navi/growth.py) の段階制を引き継ぐ。英会話アプリでは言葉そのものは Claude が話せるので、
段階が決めるのは **関係性と振る舞い** にした。

  * 何を覚えて会話に持ち出すか   (名前だけ → 前の話 → 内輪ネタ → ふたりの歩み)
  * 添削の仕方                   (しない → 会話の中で自然に言い直す)
  * 主導権                       (聞くだけ → 話題を提案 → 予定を聞きに来る → 自分から話しかける)
  * 個性                         (まっさら → 好み・口癖・意見が育つ)

段階は 4 つの数(会話の回数・覚えたことの量・親密度・話した日数)から決まり、一度上がったら下がらない。
できること (ABILITIES) は段階ごとに増え、段階の振る舞い・ナビへの指示・成長画面はこの表から作る。
親密度からは「親しさ」(はじめまして → かけがえのない存在)が決まる。設定の役割(友だち・先生と生徒など)とは別。
出会った日・昇格・親しさ・記念日などの出来事は「ふたりの歩み」(timeline) に残す。
最終段階(NAVI)のあとも、話した日と会話が増えるほど ★ が増える(★10 まで)。
1 日の区切りは朝 4 時(DAY_START_HOUR)。夜ふかしの長話を 2 日に数えない。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

DAY = 86400.0
# 段階の条件(成長画面の並び順)
GATES: Tuple[Tuple[str, str], ...] = (("turns", "会話"), ("memory", "覚えたこと"), ("bond", "親密度"),
                                      ("days", "話した日"))
GATE_KEYS: Tuple[str, ...] = tuple(k for k, _ in GATES)
# 出会ってからの記念日(日)
ANNIV_DAYS: Tuple[int, ...] = (7, 30, 50, 100, 180, 200, 365, 500, 730, 1000)
CELEBRATE_LATE_DAYS = 3        # 記念日・誕生日に話さなかったら、この日数までは遅れて祝う
# 指示に入れる個性の数(段階ごと)。性格がだんだん豊かになる
TRAITS_BY_LEVEL: Tuple[int, ...] = (3, 5, 8, 10, 12)
DAY_START_HOUR = 4             # 1 日の区切り(朝 4 時)。23 時〜翌 2 時の長話は 1 日
STAR_DAYS = 10                 # NAVI のあと: 話した日がこれだけ増えるごとに ★ 1 つ
STAR_TURNS = 100               # NAVI のあと: 会話がこれだけ増えるごとに ★ 1 つ
STAR_MAX = 10
CELEBRATE_DAYS = 3             # 昇格・★ のお祝いは、この日数のうちに(過ぎたら言わずに歩みにだけ)
DAY_MILESTONES: Tuple[int, ...] = (10, 30, 50, 100, 200, 365, 500, 1000)   # 話した日の節目
DAY_MILESTONE_WINDOW = 5       # 話した日の節目は、この日数のうちならお礼を言う
WEEKDAYS_JA = ("月", "火", "水", "木", "金", "土", "日")


def life_date(ts: float) -> date:
    """暮らしの 1 日(朝 DAY_START_HOUR 時で区切る。深夜 0〜4 時は前の日)。"""
    return (datetime.fromtimestamp(ts) - timedelta(hours=DAY_START_HOUR)).date()


def day_key(ts: float) -> str:
    """暮らしの 1 日を "YYYY-MM-DD" で(話した日・親密度の 1 日・1 日の終わりの数)。"""
    return life_date(ts).isoformat()


def _num(v: Any, default: float = 0.0) -> float:
    """数にする(数でない・NaN・無限大なら default)。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def is_day(s: Any) -> bool:
    try:
        date.fromisoformat(str(s))
        return len(str(s)) == 10
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# できること
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Ability:
    key: str
    level: int          # この段階から
    ja: str             # 成長画面
    en: str             # 昇格のお祝いの指示(「you can now …」)


ABILITIES: Tuple[Ability, ...] = (
    Ability("simple", 0, "短く、やさしい英語で話す", "talk in short, simple sentences"),
    Ability("learn_name", 0, "あなたの名前を知りたがる", "find out your operator's name"),
    Ability("use_name", 1, "あなたの名前を呼ぶ", "call the operator by name"),
    Ability("ask_you", 1, "あなたのことを質問する", "ask about the operator's life"),
    Ability("tastes", 1, "小さな好みが芽生える", "have little likes and dislikes of your own"),
    Ability("episodes", 1, "前に話したことを思い出す", "remember what you talked about before"),
    Ability("dreams", 1, "見た夢の話をする", "tell the operator about your dreams"),
    Ability("recast", 2, "まちがいを会話の中でさりげなく言い直す", "gently recast their English mistakes in your replies"),
    Ability("moments", 2, "ふたりの名場面・内輪ネタを持ち出す", "bring up your shared jokes and moments"),
    Ability("practice", 2, "苦手な形を使う機会をつくる", "create chances for them to practice their weak points"),
    Ability("praise", 2, "あなたの伸びに気づいてほめる", "notice and praise their progress"),
    Ability("topics", 3, "あなたの好きな話題を振る", "suggest topics they enjoy"),
    Ability("teach", 3, "新しい表現をときどき教える", "teach a useful new expression now and then"),
    Ability("check_in", 3, "気にかけている予定を、自分から聞きに来る(1 日 1 回)",
            "check in on their plans on your own (once a day)"),
    Ability("history", 3, "ふたりの歩みをふり返る", "look back on your history together"),
    Ability("proactive", 4, "放っておかれると、自分から話しかける", "start conversations on your own"),
    Ability("challenge", 4, "少し難しい英語で挑戦させる", "challenge them with richer English"),
)
ABILITY: Dict[str, Ability] = {a.key: a for a in ABILITIES}
# 設定でオフにできるもの(設定の項目, オフの値)
ABILITY_SETTING: Dict[str, Tuple[str, str]] = {"recast": ("correction", "off"), "practice": ("correction", "off")}


# ---------------------------------------------------------------------------
# 段階
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Stage:
    level: int
    code: str
    name: str
    name_en: str
    need_turns: int
    need_memory: int
    need_bond: float
    need_days: int
    reply_sentences: Tuple[int, int]   # 返答の文数の目安
    persona: str                       # Claude に渡す振る舞いの説明(英語)
    note: str                          # UI 用の説明(日本語)

    def can(self, key: str) -> bool:
        """この段階で、そのことができるか(できることの表から)。"""
        return ABILITY[key].level <= self.level

    # 段階の振る舞いは、できることの表から決める(表と食い違わない)
    inline_correction = property(lambda self: self.can("recast"))   # 会話の中で言い直しを示す
    suggest_topics = property(lambda self: self.can("topics"))      # 覚えた興味から話題を振る
    teach_expressions = property(lambda self: self.can("teach"))    # 新しい表現をときどき教える
    proactive = property(lambda self: self.can("proactive"))        # 放置されると自分から話しかける

    def need(self, key: str) -> float:
        return float({"turns": self.need_turns, "memory": self.need_memory, "bond": self.need_bond,
                      "days": self.need_days}[key])

    def unlocked(self, m: Mapping[str, float]) -> bool:
        return all(_num(m.get(k, 0)) >= self.need(k) for k in GATE_KEYS)

    def abilities(self) -> List[Ability]:
        """この段階で新しくできるようになること。"""
        return [a for a in ABILITIES if a.level == self.level]


STAGES: List[Stage] = [
    Stage(0, "EGG", "起動直後", "newborn Navi", 0, 0, 0.0, 0, (1, 2),
          "You have just been activated for the first time and know almost nothing about "
          "the world or your operator. You are curious, a little shy, and very friendly. "
          "Keep replies very short and simple. Your top priority is to learn your "
          "operator's name and one or two things about them. You have no name of your own "
          "yet unless the operator gives you one.",
          "まだ何も知らない。短くシンプルに話し、あなたの名前を知りたがる。"),
    Stage(1, "ROOKIE", "ルーキー", "rookie Navi", 6, 3, 2.0, 1, (1, 3),
          "You are a newly awakened Navi starting to get to know your operator. Use their "
          "name sometimes and ask simple, friendly questions about their life. You remember "
          "a little of what you talked about before, and tiny likes and dislikes of your own "
          "are starting to form.",
          "名前を呼び、あなたのことを質問してくる。前の話を少し覚えている。"),
    Stage(2, "BUDDY", "相棒見習い", "buddy in training", 25, 12, 8.0, 2, (2, 3),
          "You are becoming your operator's buddy. Bring up things they told you before "
          "when relevant. When they make an English mistake, naturally recast the correct "
          "form inside your reply (do not lecture). Notice when they get better at "
          "something. You have a few opinions and preferences of your own and share them.",
          "前の話を覚えていて持ち出す。間違いは会話の中でさりげなく言い直す。"),
    Stage(3, "PARTNER", "パートナー", "trusted partner", 80, 30, 22.0, 4, (2, 4),
          "You are a trusted partner. You know your operator's interests well and "
          "sometimes suggest topics based on them. Occasionally (about once every few "
          "turns) introduce one useful, natural English expression that fits the "
          "conversation, slightly above their level. You care about their plans and "
          "remember your history together. Your personality is clear.",
          "興味に合わせて話題を振り、ときどき新しい表現を教えてくれる。予定を気にかけてくれる。"),
    Stage(4, "NAVI", "ネットナビ", "full-fledged Navi", 200, 60, 45.0, 7, (2, 5),
          "You are a fully grown Navi and a close friend. You have a rich personality, "
          "shared memories and inside jokes with your operator. You take initiative in "
          "conversation, gently challenge them with richer English, and notice how they "
          "have improved over time.",
          "思い出や内輪ネタがある親友。放っておくと自分から話しかけてくる。"),
]


# ---------------------------------------------------------------------------
# 親しさ(親密度と、話した日の数から。設定の役割とは別)
# たくさん話しても、深い親しさには日をまたいだ付き合いが要る(1 日で親友にはならない)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Closeness:
    key: str
    at: float           # この親密度から
    days: int           # 話した日がこの数から
    ja: str
    en: str
    how: str            # 指示に入れる、この親しさでの距離の取り方


CLOSENESS: Tuple[Closeness, ...] = (
    Closeness("new", 0, 0, "はじめまして", "you have only just met",
              "Be warm and polite; you are still getting to know each other, so do not pry into private matters."),
    Closeness("familiar", 2, 1, "顔なじみ", "you are getting familiar with each other",
              "Be warm and friendly, and keep personal questions light."),
    Closeness("warming", 8, 1, "打ち解けてきた", "you are warming up to each other",
              "Be relaxed and friendly; small jokes and callbacks to earlier chats are welcome."),
    Closeness("close", 22, 4, "気心が知れた", "you know each other well",
              "Talk like people who know each other well: relaxed, warm, a little playful, and open about "
              "your own feelings."),
    Closeness("trust", 45, 10, "深い信頼", "you trust each other deeply",
              "You trust each other: joke freely, share your honest thoughts, and look back on memories together."),
    Closeness("bond", 70, 20, "強いきずな", "you share a strong bond",
              "You share a strong bond: be your whole self, playful and caring, like a long-time companion."),
    Closeness("irreplaceable", 90, 40, "かけがえのない存在", "you are irreplaceable to each other",
              "You are irreplaceable to each other: talk with the ease and warmth of a lifelong companion."),
)
CLOSENESS_INDEX: Dict[str, int] = {c.key: i for i, c in enumerate(CLOSENESS)}


def closeness(bond: float, days: Optional[int] = None) -> Closeness:
    """いまの親しさ。days(話した日の数)を省くと親密度だけで見る。"""
    cur = CLOSENESS[0]
    for c in CLOSENESS:
        if _num(bond) >= c.at and (days is None or _num(days) >= c.days):
            cur = c
        else:
            break
    return cur


def closeness_info(bond: float, days: Optional[int] = None) -> Dict[str, Any]:
    """成長画面用: いまの親しさと、次の親しさまで(親密度・話した日の足りない分。進み具合は遅いほう)。"""
    c = closeness(bond, days)
    i = CLOSENESS_INDEX[c.key]
    nxt = CLOSENESS[i + 1] if i + 1 < len(CLOSENESS) else None
    out: Dict[str, Any] = {"key": c.key, "ja": c.ja, "en": c.en, "index": i, "max_index": len(CLOSENESS) - 1}
    if nxt:
        b = _num(bond)
        ratio = min(1.0, max(0.0, (b - c.at) / (nxt.at - c.at)))
        out.update({"next_ja": nxt.ja, "next_at": nxt.at, "left": round(max(0.0, nxt.at - b), 1), "next_days": nxt.days,
                    "days_left": 0})
        if days is not None:
            d = int(_num(days))
            span = nxt.days - c.days
            out["days_left"] = max(0, nxt.days - d)
            ratio = min(ratio, 1.0 if d >= nxt.days else max(0.0, (d - c.days) / span) if span > 0 else 0.0)
        out["ratio"] = round(ratio, 3)
    return out


def days_between(a_ts: float, b_ts: float) -> int:
    """暮らしの日で何日離れているか(b - a。朝 4 時で区切る)。"""
    return (life_date(b_ts) - life_date(a_ts)).days


def closeness_list() -> List[Dict[str, Any]]:
    """成長画面の親しさの一覧(条件つき)。"""
    return [{"key": c.key, "ja": c.ja, "at": c.at, "days": c.days} for c in CLOSENESS]


# ---------------------------------------------------------------------------
# 成長の記録
# ---------------------------------------------------------------------------
class Growth:
    VERSION = 3
    SNAP_DAYS = 30           # 伸びを測るための、1 日の終わりの数
    TIMELINE_MAX = 100       # ふたりの歩み
    DAYS_MAX = 4000          # 話した日
    MARKS_MAX = 300          # 済んだこと(記念日・誕生日・お礼)
    ETA_MAX_DAYS = 365

    def __init__(self) -> None:
        self.turns = 0
        self.best_level = 0
        self.history: List[Dict[str, Any]] = []   # 到達の記録 {level, turn, ts, memory, bond, days, via}
        self.days: List[str] = []                 # 話した日 "YYYY-MM-DD"(古い順)
        self.first_ts = 0.0                       # 出会った(はじめて話した)時刻
        self.closeness = CLOSENESS[0].key         # いまの親しさ(深まったら知らせる)
        self.celebrate = -1                       # 昇格のお祝いがまだなら、その段階
        self.snaps: Dict[str, List[float]] = {}   # 日 → [会話, 覚えたこと, 親密度, 話した日](1 日の終わり)
        self.timeline: List[Dict[str, Any]] = []  # ふたりの歩み {ts, kind, ja, en, key, level}
        self.marks: Dict[str, float] = {}         # 済んだこと → 時刻
        self.celebrate_ts = 0.0                   # 昇格した時刻(お祝いは CELEBRATE_DAYS 日のうちに)
        self.best_star = 0                        # NAVI のあとの ★(下がらない)
        self.star_due = 0                         # まだ喜んでいない ★
        self.star_due_ts = 0.0
        self.special_turn = -100                  # 前に特別なことを伝えた会話の回数・時刻(続けない)
        self.special_ts = 0.0
        self.used: Dict[str, List[float]] = {}    # できることを実際にした [回数, 最後の時刻]

    # --- 話した日・出会った日 -------------------------------------------------
    def note_talk(self, now: Optional[float] = None) -> bool:
        """あなたが話した(話した日は 1 日 1 回数える)。その日はじめてなら True。出会った日も覚える。"""
        now = time.time() if now is None else now
        self.set_first(now)
        day = day_key(now)
        if day in self.days:
            return False
        self.days.append(day)
        self.days.sort()
        del self.days[:-self.DAYS_MAX]
        return True

    def set_first(self, ts: float) -> None:
        """出会った時刻(前の記録から、もっと早い時刻が見つかったら直す)。歩みの最初は出会った日。"""
        if ts <= 0 or (self.first_ts and ts >= self.first_ts):
            return
        self.first_ts = ts
        met = next((e for e in self.timeline if e["kind"] == "met"), None)
        if met:
            met["ts"] = ts
            self.timeline.sort(key=lambda e: e["ts"])
        else:
            self.add_event("met", "はじめて話した日", "the day you first talked", key="met", ts=ts, level=0)

    def days_since_met(self, now: Optional[float] = None) -> int:
        if not self.first_ts:
            return 0
        return max(0, days_between(self.first_ts, time.time() if now is None else now))

    # --- 段階 -------------------------------------------------------------
    def stage(self, m: Mapping[str, float]) -> Stage:
        cur = STAGES[0]
        for st in STAGES:
            if st.unlocked(m):
                cur = st
        # 一度上がった段階は下げない(忘れても人格は退行しない)
        best = STAGES[min(max(self.best_level, 0), len(STAGES) - 1)]
        return best if best.level > cur.level else cur

    def next_stage(self, m: Mapping[str, float]) -> Optional[Stage]:
        cur = self.stage(m)
        return STAGES[cur.level + 1] if cur.level + 1 < len(STAGES) else None

    def observe(self, m: Mapping[str, float], via: str = "reflect", now: Optional[float] = None) -> List[Stage]:
        """段階が上がったなら、新しく到達した段階を古い順に返す(一度に 2 段階なら 2 つ)。"""
        now = time.time() if now is None else now
        self.snap(m, now)
        st = self.stage(m)
        if st.level <= self.best_level:
            return []
        ups = [s for s in STAGES if self.best_level < s.level <= st.level]
        for s in ups:
            self.history.append({"level": s.level, "turn": int(_num(m.get("turns"), self.turns)), "ts": now,
                                 "memory": int(_num(m.get("memory"))), "bond": round(_num(m.get("bond")), 1),
                                 "days": int(_num(m.get("days"))), "via": via})
            self.add_event("stage", f"Lv.{s.level} {s.code}({s.name})になった", f"you grew into a {s.name_en}",
                           key=f"stage:{s.level}", ts=now, level=s.level)
        self.best_level = st.level
        self.celebrate = st.level
        self.celebrate_ts = now
        return ups

    def celebration(self, now: Optional[float] = None) -> int:
        """まだ祝っていない昇格の段階(なければ -1)。CELEBRATE_DAYS 日を過ぎたら、言わずに取りやめる。"""
        now = time.time() if now is None else now
        if self.celebrate > 0 and self.celebrate_ts and now - self.celebrate_ts > CELEBRATE_DAYS * DAY:
            self.celebrate = -1
        return self.celebrate

    # --- NAVI のあと: ★ ----------------------------------------------------
    def stars(self, m: Mapping[str, float]) -> int:
        """最終段階のあとの ★(話した日 +STAR_DAYS・会話 +STAR_TURNS ごとに 1 つ。下がらない)。"""
        top = STAGES[-1]
        if self.stage(m).level < top.level:
            return 0
        k = min(int((_num(m.get("days")) - top.need_days) // STAR_DAYS),
                int((_num(m.get("turns")) - top.need_turns) // STAR_TURNS))
        return max(self.best_star, min(STAR_MAX, max(0, k)))

    def observe_stars(self, m: Mapping[str, float], now: Optional[float] = None) -> List[int]:
        """★ が増えたなら、新しい ★ の数を返す(歩みにも残し、喜ぶのを待つ)。"""
        now = time.time() if now is None else now
        k = self.stars(m)
        if k <= self.best_star:
            return []
        new = list(range(self.best_star + 1, k + 1))
        for n in new:
            self.add_event("star", f"★{n} になった", f"your bond grew even deeper (star {n})", key=f"star:{n}",
                           ts=now, level=STAGES[-1].level)
        self.best_star = k
        self.star_due, self.star_due_ts = k, now
        return new

    def star_celebration(self, now: Optional[float] = None) -> int:
        """まだ喜んでいない ★(なければ 0。CELEBRATE_DAYS 日を過ぎたら取りやめる)。"""
        now = time.time() if now is None else now
        if self.star_due and self.star_due_ts and now - self.star_due_ts > CELEBRATE_DAYS * DAY:
            self.star_due = 0
        return self.star_due

    def star_gates(self, m: Mapping[str, float]) -> List[Dict[str, Any]]:
        """次の ★ までの条件(会話・話した日)。最終段階でなければ・★ がいっぱいなら []。"""
        top = STAGES[-1]
        k = self.stars(m)
        if self.stage(m).level < top.level or k >= STAR_MAX:
            return []
        out = []
        for key, label in GATES:
            if key not in ("turns", "days"):
                continue
            step = STAR_TURNS if key == "turns" else STAR_DAYS
            base = top.need(key) + step * k
            need, have = base + step, _num(m.get(key))
            ratio = 1.0 if have >= need else max(0.0, (have - base) / step)
            out.append({"key": key, "label": label, "have": int(have), "need": int(need), "base": int(base),
                        "ratio": round(min(1.0, ratio), 3), "met": have >= need,
                        "left": int(math.ceil(max(0.0, need - have)))})
        return out

    def star_info(self, m: Mapping[str, float], now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """成長画面の ★: いまの数・次の ★ までの条件と進み具合・いちばん足りない条件・見通し。最終段階でなければ None。"""
        if self.stage(m).level < STAGES[-1].level:
            return None
        gs = self.star_gates(m)
        ratio = 1.0 if not gs else sum(g["ratio"] for g in gs) / len(gs)
        if gs and not all(g["met"] for g in gs):
            ratio = min(ratio, 0.99)
        open_ = [g for g in gs if not g["met"]]
        return {"n": self.stars(m), "max": STAR_MAX, "every_days": STAR_DAYS, "every_turns": STAR_TURNS,
                "gates": gs, "progress": round(ratio, 3),
                "bottleneck": min(open_, key=lambda g: g["ratio"])["key"] if open_ else "",
                "eta_days": self._eta({g["key"]: g["need"] for g in gs}, m, now) if gs else None}

    def observe_closeness(self, bond: float, now: Optional[float] = None,
                          days: Optional[int] = None) -> Optional[Closeness]:
        """親しさが深まったなら、その親しさを返す(歩みにも残す)。days を省くと、覚えている話した日の数。"""
        c = closeness(bond, len(self.days) if days is None else days)
        if CLOSENESS_INDEX[c.key] <= CLOSENESS_INDEX.get(self.closeness, 0):
            return None
        self.closeness = c.key
        self.add_event("closer", f"親しさが「{c.ja}」に", f"you grew closer ({c.en})", key=f"closer:{c.key}", ts=now)
        return c

    def gates(self, m: Mapping[str, float]) -> List[Dict[str, Any]]:
        """次の段階までの条件ごとの進み具合(いまの段階の条件から測る)。最終段階なら []。"""
        cur, nxt = self.stage(m), self.next_stage(m)
        if nxt is None:
            return []
        out = []
        for key, label in GATES:
            have, need = _num(m.get(key)), nxt.need(key)
            base = min(cur.need(key), need)
            span = need - base
            ratio = 1.0 if have >= need else (max(0.0, (have - base) / span) if span > 0 else 0.0)
            left = max(0.0, need - have)
            out.append({"key": key, "label": label, "have": round(have, 1) if key == "bond" else int(have),
                        "need": need if key == "bond" else int(need), "base": base if key == "bond" else int(base),
                        "ratio": round(min(1.0, ratio), 3), "met": have >= need,
                        "left": round(left, 1) if key == "bond" else int(math.ceil(left))})
        return out

    def bottleneck(self, m: Mapping[str, float]) -> str:
        """いちばん足りない条件(足りないものがなければ "")。"""
        open_ = [g for g in self.gates(m) if not g["met"]]
        return min(open_, key=lambda g: g["ratio"])["key"] if open_ else ""

    def needs(self, m: Mapping[str, float]) -> Optional[Dict[str, float]]:
        """次の段階まで足りないもの(会話の回数・覚えたこと・親密度・話した日)。最終段階なら None。"""
        gs = self.gates(m)
        return {g["key"]: g["left"] for g in gs} if gs else None

    def progress(self, m: Mapping[str, float]) -> Tuple[Stage, Optional[Stage], float]:
        """(いまの段階, 次の段階, 進み具合)。進み具合は条件の平均。1 つでも足りないうちは 0.99 まで。"""
        cur, nxt = self.stage(m), self.next_stage(m)
        if nxt is None:
            return cur, None, 1.0
        gs = self.gates(m)
        ratio = sum(g["ratio"] for g in gs) / len(gs)
        if not all(g["met"] for g in gs):
            ratio = min(ratio, 0.99)
        return cur, nxt, round(ratio, 3)

    # --- 伸びと見通し -------------------------------------------------------
    def snap(self, m: Mapping[str, float], now: Optional[float] = None) -> None:
        """その日の終わりの数を残す(同じ日は上書き)。"""
        now = time.time() if now is None else now
        self.snaps[day_key(now)] = [float(int(_num(m.get("turns")))), float(int(_num(m.get("memory")))),
                                    round(_num(m.get("bond")), 2), float(int(_num(m.get("days"))))]
        if len(self.snaps) > self.SNAP_DAYS:
            for k in sorted(self.snaps)[:len(self.snaps) - self.SNAP_DAYS]:
                del self.snaps[k]

    def eta_days(self, m: Mapping[str, float], now: Optional[float] = None) -> Optional[int]:
        """直近(最大 7 日)の伸びから、次の段階まであと何日か。伸びていない条件があれば None。"""
        nxt = self.next_stage(m)
        if nxt is None:
            return None
        return self._eta({k: nxt.need(k) for k in GATE_KEYS}, m, now)

    def closeness_eta(self, bond: float, days: int, now: Optional[float] = None) -> Optional[int]:
        """直近の伸びから、次の親しさまであと何日か(いちばん深ければ・伸びていなければ None)。"""
        i = CLOSENESS_INDEX[closeness(bond, days).key]
        if i + 1 >= len(CLOSENESS):
            return None
        nxt = CLOSENESS[i + 1]
        return self._eta({"bond": nxt.at, "days": nxt.days}, {"bond": bond, "days": days}, now)

    def _eta(self, need: Mapping[str, float], m: Mapping[str, float], now: Optional[float] = None) -> Optional[int]:
        """need(条件 → 必要な数)まで、直近(最大 7 日)の 1 日の伸びで何日か。"""
        now = time.time() if now is None else now
        today = life_date(now)
        past = sorted(k for k in self.snaps if is_day(k) and 1 <= (today - date.fromisoformat(k)).days <= 7)
        if not past:
            return None
        base = self.snaps[past[0]]
        span = (today - date.fromisoformat(past[0])).days
        worst = 0.0
        for i, key in enumerate(GATE_KEYS):
            if key not in need:
                continue
            have, goal = _num(m.get(key)), float(need[key])
            if have >= goal:
                continue
            rate = (have - base[i]) / span
            if rate <= 0:
                return None
            worst = max(worst, (goal - have) / rate)
        if worst <= 0:
            return None
        n = int(math.ceil(worst))
        return n if n <= self.ETA_MAX_DAYS else None

    def deltas(self, m: Mapping[str, float], now: Optional[float] = None, days: int = 0) -> Optional[Dict[str, Any]]:
        """いまの数と、前の数の差。days=0 なら今日の伸び(前に話した日の終わりから)、7 ならこの 7 日。
        前の数がわからなければ None(前の形式から移ったばかりなど)。"""
        now = time.time() if now is None else now
        today = life_date(now)
        cut = today - timedelta(days=max(1, days))
        keys = sorted(k for k in self.snaps if is_day(k) and date.fromisoformat(k) <= cut)
        if keys:
            base = self.snaps[keys[-1]]
        elif self.first_ts and life_date(self.first_ts) > cut:
            base = [0.0, 0.0, 0.0, 0.0]                    # 出会ったのが、その期間の中
        else:
            older = sorted(k for k in self.snaps if is_day(k) and date.fromisoformat(k) < today)
            if not older:
                return None
            base = self.snaps[older[0]]
        out: Dict[str, Any] = {}
        for i, key in enumerate(GATE_KEYS):
            v = _num(m.get(key)) - _num(base[i])
            out[key] = round(v, 1) if key == "bond" else int(round(v))
        return out

    def usual_gap(self) -> Optional[float]:
        """ふだん、話した日から次に話した日まで何日か(直近 10 回の間の中央値。話した日が 4 日より少なければ None)。"""
        ds = [date.fromisoformat(d) for d in self.days[-11:] if is_day(d)]
        if len(ds) < 4:
            return None
        gaps = sorted((b - a).days for a, b in zip(ds, ds[1:]))
        n = len(gaps)
        return float(gaps[n // 2]) if n % 2 else (gaps[n // 2 - 1] + gaps[n // 2]) / 2

    def streak(self, now: Optional[float] = None) -> int:
        """続けて話した日の数(今日か昨日まで続いているもの)。"""
        have = set(self.days)
        d = life_date(time.time() if now is None else now)
        if d.isoformat() not in have:
            d -= timedelta(days=1)
        n = 0
        while d.isoformat() in have:
            n += 1
            d -= timedelta(days=1)
        return n

    def best_streak(self) -> int:
        """いちばん長く続けて話した日の数。"""
        best = run = 0
        prev: Optional[date] = None
        for s in self.days:
            d = date.fromisoformat(s)
            run = run + 1 if prev is not None and (d - prev).days == 1 else 1
            best, prev = max(best, run), d
        return best

    def recent_days(self, n: int = 30, now: Optional[float] = None) -> int:
        """直近 n 日のうち、話した日の数。"""
        start = (life_date(time.time() if now is None else now) - timedelta(days=n - 1)).isoformat()
        return sum(1 for s in self.days if s >= start)

    def weekdays(self, now: Optional[float] = None) -> List[int]:
        """よく話す曜日(0 = 月曜。直近 60 日で、ほかの曜日より目立って多いもの。話した日が 6 日より少なければ [])。"""
        start = (life_date(time.time() if now is None else now) - timedelta(days=59)).isoformat()
        ds = [date.fromisoformat(s) for s in self.days if s >= start]
        if len(ds) < 6:
            return []
        cnt = [0] * 7
        for d in ds:
            cnt[d.weekday()] += 1
        avg = len(ds) / 7
        top = [i for i in range(7) if cnt[i] >= 2 and cnt[i] >= avg * 1.3]
        return sorted(top, key=lambda i: (-cnt[i], i))[:3]

    def calendar(self, now: Optional[float] = None, weeks: int = 12) -> Dict[str, Any]:
        """話した日のカレンダー(月曜はじまりで weeks 週ぶん)。"""
        today = life_date(time.time() if now is None else now)
        start = today - timedelta(days=today.weekday() + 7 * (max(1, weeks) - 1))
        return {"today": today.isoformat(), "start": start.isoformat(),
                "days": [s for s in self.days if s >= start.isoformat()]}

    def note_used(self, key: str, now: Optional[float] = None) -> None:
        """できることを実際にした(夢の話・予定を聞きに来た・名前を呼んだ…)。回数と最後の時刻。"""
        if key not in ABILITY:
            return
        u = self.used.setdefault(key, [0, 0.0])
        u[0], u[1] = int(_num(u[0])) + 1, time.time() if now is None else now

    def special_gap_ok(self, now: Optional[float] = None, turns: int = 3, sec: float = 1800.0) -> bool:
        """前に特別なことを伝えてから、間があいたか(turns 往復か sec 秒)。続けてお祝いしない。"""
        now = time.time() if now is None else now
        return self.turns - self.special_turn >= turns or now - self.special_ts >= sec

    def due_day_milestone(self) -> Optional[int]:
        """話した日の節目(10・30・50… 日目)で、まだお礼を言っていないもの(DAY_MILESTONE_WINDOW 日のうち)。"""
        n = len(self.days)
        return next((x for x in DAY_MILESTONES if x <= n < x + DAY_MILESTONE_WINDOW and f"days:{x}" not in self.marks),
                    None)

    def timeline_view(self) -> List[Dict[str, Any]]:
        """成長画面の歩み(出会ってから何日目か day_n つき)。"""
        out = []
        for e in self.timeline[-self.TIMELINE_MAX:]:
            n = days_between(self.first_ts, float(e["ts"])) + 1 if self.first_ts and e.get("ts") else 0
            out.append({**e, "day_n": max(1, n) if n else 0})
        return out

    def reached(self) -> List[Dict[str, Any]]:
        """いつ、どの段階になったか(古い記録には時刻・数がない)。"""
        return [dict(h) for h in self.history]

    def grew_since(self, ts: float) -> List[Stage]:
        return [STAGES[h["level"]] for h in self.history if float(h.get("ts", 0) or 0) > ts]

    # --- 記念日 -------------------------------------------------------------
    def due_anniversary(self, now: Optional[float] = None) -> Optional[int]:
        """いま祝える記念日(出会って N 日。当日から CELEBRATE_LATE_DAYS 日以内・まだなら)。"""
        if not self.first_ts:
            return None
        n = self.days_since_met(now)
        for a in reversed(ANNIV_DAYS):
            if a <= n <= a + CELEBRATE_LATE_DAYS and f"anniv:{a}" not in self.marks:
                return a
        return None

    def next_anniversary(self, now: Optional[float] = None) -> Optional[Dict[str, int]]:
        if not self.first_ts:
            return None
        n = self.days_since_met(now)
        a = next((x for x in ANNIV_DAYS if x > n), None)
        return {"days": a, "in": a - n} if a else None

    # --- 済んだこと・歩み -----------------------------------------------------
    def mark(self, key: str, now: Optional[float] = None) -> None:
        self.marks[key] = time.time() if now is None else now
        if len(self.marks) > self.MARKS_MAX:
            for k, _ in sorted(self.marks.items(), key=lambda kv: kv[1])[:len(self.marks) - self.MARKS_MAX]:
                del self.marks[k]

    def add_event(self, kind: str, ja: str, en: str, key: str = "", ts: Optional[float] = None,
                  level: Optional[int] = None) -> bool:
        """ふたりの歩みに出来事を足す(同じ key は重ねない)。足したら True。"""
        key = key or f"{kind}:{ja}"
        if any(e.get("key") == key for e in self.timeline):
            return False
        self.timeline.append({"ts": time.time() if ts is None else ts, "kind": kind, "ja": ja[:120], "en": en[:160],
                              "key": key, "level": self.best_level if level is None else level})
        self.timeline.sort(key=lambda e: e["ts"])
        if len(self.timeline) > self.TIMELINE_MAX:      # あふれたら古いものから(出会った日は残す)
            met = [e for e in self.timeline if e["kind"] == "met"][:1]
            rest = [e for e in self.timeline if e not in met]
            self.timeline = sorted(met + rest[-(self.TIMELINE_MAX - len(met)):], key=lambda e: e["ts"])
        return True

    def drop_event(self, key: str) -> bool:
        before = len(self.timeline)
        self.timeline = [e for e in self.timeline if e.get("key") != key]
        return len(self.timeline) != before

    def has_event(self, kind: str) -> bool:
        return any(e["kind"] == kind for e in self.timeline)

    # --- 保存 ---------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"version": self.VERSION, "turns": self.turns, "best_level": self.best_level,
                "history": self.history, "days": self.days, "first_ts": self.first_ts,
                "closeness": self.closeness, "celebrate": self.celebrate, "snaps": self.snaps,
                "timeline": self.timeline, "marks": self.marks, "celebrate_ts": self.celebrate_ts,
                "best_star": self.best_star, "star_due": self.star_due, "star_due_ts": self.star_due_ts,
                "special_turn": self.special_turn, "special_ts": self.special_ts, "used": self.used}

    def load(self, d: dict) -> None:
        """読み込む。壊れた値・範囲の外の値は丸め、形の合わない記録は捨てる。"""
        d = d if isinstance(d, dict) else {}
        top = len(STAGES) - 1
        now = time.time()

        def past(v: Any) -> float:                                    # 未来の時刻は今に(時計がずれていたとき)
            return min(max(0.0, _num(v)), now)

        self.turns = max(0, int(_num(d.get("turns"))))
        self.best_level = min(max(int(_num(d.get("best_level"))), 0), top)
        seen: Dict[int, Dict[str, Any]] = {}
        for x in d.get("history") or []:
            if isinstance(x, (list, tuple)) and len(x) >= 2:            # 前の形式 [会話, 段階, 時刻]
                x = {"turn": x[0], "level": x[1], "ts": x[2] if len(x) > 2 else 0.0}
            if not isinstance(x, dict):
                continue
            lv = int(_num(x.get("level"), -1))
            if not 0 <= lv <= top or lv in seen:                      # 段階ごとに 1 件(先の記録)
                continue
            h: Dict[str, Any] = {"level": lv, "turn": max(0, int(_num(x.get("turn")))),
                                 "ts": past(x.get("ts"))}
            for k in ("memory", "days"):
                if k in x:
                    h[k] = int(_num(x[k]))
            if "bond" in x:
                h["bond"] = round(_num(x["bond"]), 1)
            if isinstance(x.get("via"), str):
                h["via"] = x["via"][:20]
            seen[lv] = h
        self.history = [seen[k] for k in sorted(seen)]
        if self.history:
            self.best_level = max(self.best_level, self.history[-1]["level"])
        self.days = sorted({str(x) for x in (d.get("days") or []) if is_day(x)})[-self.DAYS_MAX:]
        self.first_ts = past(d.get("first_ts"))
        ck = d.get("closeness")
        self.closeness = ck if isinstance(ck, str) and ck in CLOSENESS_INDEX else CLOSENESS[0].key
        cel = int(_num(d.get("celebrate"), -1))
        self.celebrate = cel if -1 <= cel <= top else -1
        self.snaps = {}
        for k, v in (d.get("snaps") or {}).items() if isinstance(d.get("snaps"), dict) else []:
            if is_day(k) and isinstance(v, (list, tuple)) and len(v) >= 4:
                self.snaps[str(k)] = [_num(x) for x in v[:4]]
        for k in sorted(self.snaps)[:max(0, len(self.snaps) - self.SNAP_DAYS)]:
            del self.snaps[k]
        self.timeline = []
        keys = set()
        for e in d.get("timeline") or []:
            if not (isinstance(e, dict) and isinstance(e.get("kind"), str) and isinstance(e.get("ja"), str)):
                continue
            key = str(e.get("key") or f"{e['kind']}:{e['ja']}")
            if key in keys:
                continue
            keys.add(key)
            self.timeline.append({"ts": past(e.get("ts")), "kind": e["kind"][:20], "ja": e["ja"][:120],
                                  "en": str(e.get("en") or "")[:160], "key": key,
                                  "level": min(max(int(_num(e.get("level"))), 0), top)})
        self.timeline.sort(key=lambda e: e["ts"])
        self.timeline = self.timeline[-self.TIMELINE_MAX:]
        marks = d.get("marks") if isinstance(d.get("marks"), dict) else {}
        self.marks = dict(sorted(((str(k), _num(v)) for k, v in marks.items()), key=lambda kv: kv[1])[-self.MARKS_MAX:])
        self.celebrate_ts = past(d.get("celebrate_ts"))
        if self.celebrate > 0 and not self.celebrate_ts:            # 前の形式: 待っていたお祝いは、今から 3 日
            self.celebrate_ts = now
        self.best_star = min(max(int(_num(d.get("best_star"))), 0), STAR_MAX)
        self.star_due = min(max(int(_num(d.get("star_due"))), 0), self.best_star)
        self.star_due_ts = past(d.get("star_due_ts"))
        self.special_turn = int(_num(d.get("special_turn"), -100))
        self.special_ts = past(d.get("special_ts"))
        used = d.get("used") if isinstance(d.get("used"), dict) else {}
        self.used = {}
        for k, v in used.items():
            if k in ABILITY and isinstance(v, (list, tuple)) and len(v) == 2:
                self.used[k] = [max(0, int(_num(v[0]))), past(v[1])]


def stage_list() -> List[Dict[str, Any]]:
    """成長画面の段階の一覧: 条件と、その段階で増えること。"""
    out = []
    for s in STAGES:
        out.append({"level": s.level, "code": s.code, "name": s.name, "note": s.note,
                    "need_turns": s.need_turns, "need_memory": s.need_memory, "need_bond": s.need_bond,
                    "need_days": s.need_days, "abilities": [a.ja for a in s.abilities()]})
    return out


def ability_list(level: int, settings: Mapping[str, str],
                 used: Optional[Mapping[str, Sequence[float]]] = None) -> List[Dict[str, Any]]:
    """できることの一覧(いまできるか・設定でオフか・実際にした回数と最後の時刻)。"""
    out = []
    used = used or {}
    for a in ABILITIES:
        off = False
        if a.key in ABILITY_SETTING:
            k, v = ABILITY_SETTING[a.key]
            off = settings.get(k) == v
        u = used.get(a.key) or (0, 0.0)
        out.append({"key": a.key, "level": a.level, "ja": a.ja, "unlocked": a.level <= level, "off": off,
                    "used_n": int(_num(u[0])), "used_ts": _num(u[1])})
    return out


def new_abilities_en(levels: Sequence[int]) -> List[str]:
    return [a.en for a in ABILITIES if a.level in set(levels)]
