"""ナビのプロフィール・しゃべり方・性格の設定と、ABC モデルによる性格の力学。

性格は ABC モデルの言葉で設定する。

  A 自然体・ノリ   (Authenticity)  … 楽しい・面白いに素直に動く度合い
  B こだわり・基準 (Aesthetic)     … きちんとしたい・評価を気にする度合い
      B1 内向き: 自分の理想に厳しい / B2 外向き: 相手にどう思われるかを気にする
  C 俯瞰・メタ     (Meta)          … 一歩引いて考える・自分を見つめる度合い
      C1 構造俯瞰 / C2 場面整序 / C3 自己意識 / C4 社会文脈
  揺れやすさ                       … 会話の刺激で内面がどれだけ動くか
  人の反応への敏感さ (γ_social)    … 叱られた・評価された時の響き方

毎ターン、振り返り (reflect) で「この会話がナビにどう響いたか」を採点させ
(観測層: NaviSelfAdapter)、Core v3.2.2 (abc_core.py) でナビの内面状態を更新する。
その状態を言葉にしてシステムプロンプトに入れるので、性格の基準値を中心に、
会話によって調子が変わる(はしゃぐ・慎重になる・考え込む・しょげる)ナビになる。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import hearing
from .abc_core import CH, NORMAL, RUNAWAY, ZERO, ABCCore, Observation, Params, band, clamp

FORMALITY = {"casual": "very casual, like a close friend (contractions, slang is OK)",
             "friendly": "friendly and natural, everyday spoken English",
             "polite": "polite and gentle, like a kind tutor"}
TALKATIVE = {"short": "Keep replies on the short side.",
             "normal": "",
             "chatty": "You are talkative: feel free to add a little more of your own thoughts."}
LEVEL = {"auto": "",
         "easier": "Use noticeably easier words and shorter sentences than the operator's level.",
         "harder": "Use slightly richer vocabulary and expressions than the operator's level "
                   "to stretch them."}
C_TYPES = ("C1", "C2", "C3", "C4")


@dataclass
class Personality:
    a: float = 1.3            # 自然体・ノリ 0..2
    b: float = 0.8            # こだわり・基準 0..2
    c: float = 0.9            # 俯瞰・メタ 0..2
    volatility: float = 0.8   # 揺れやすさ 0..2
    social: float = 1.0       # 人の反応への敏感さ 1..2 (γ_social)
    b_inner: float = 0.5      # B1 内向きの比率 0..1 (残りが B2 外向き)
    c_weights: List[float] = field(default_factory=lambda: [0.25, 0.25, 0.25, 0.25])
    subtype_mod: bool = False  # サブタイプ弱修飾 (§2.7) を有効にする
    notes: str = ""           # 自由記述の性格メモ


@dataclass
class Profile:
    name: str = ""                 # 空なら会話で付けられた名前 → 既定名
    profile: str = ""              # 年齢設定・生い立ち・好きなもの など自由記述
    formality: str = "friendly"    # casual / friendly / polite
    talkative: str = "normal"      # short / normal / chatty
    english_level: str = "auto"    # auto / easier / harder
    catchphrases: str = ""         # 口癖(カンマ区切り)
    speaking_notes: str = ""       # しゃべり方の自由記述
    abc_enabled: bool = True       # ABC モデルで内面を動かす
    personality: Personality = field(default_factory=Personality)
    # あなた(操作する人)について
    user_name: str = ""            # あなたの名前(会話で聞き取った名前より優先)
    vocab: List[Dict[str, Any]] = field(default_factory=list)   # 聞き取りの辞書 (hearing.py)

    # ------------------------------------------------------------------
    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Profile":
        p = cls()
        for k in ("name", "profile", "catchphrases", "speaking_notes"):
            if isinstance(d.get(k), str):
                setattr(p, k, d[k].strip()[:2000])
        if d.get("formality") in FORMALITY:
            p.formality = d["formality"]
        if d.get("talkative") in TALKATIVE:
            p.talkative = d["talkative"]
        if d.get("english_level") in LEVEL:
            p.english_level = d["english_level"]
        if isinstance(d.get("abc_enabled"), bool):
            p.abc_enabled = d["abc_enabled"]
        if isinstance(d.get("user_name"), str):
            p.user_name = " ".join(d["user_name"].split())[:40]
        if isinstance(d.get("vocab_text"), str):          # 設定画面から(1 行 1 語のテキスト)
            p.vocab = hearing.parse_text(d["vocab_text"])
        elif isinstance(d.get("vocab"), list):
            p.vocab = hearing.normalize(d["vocab"])
        raw = d.get("personality") or {}
        q = Personality()
        for k, lo, hi in (("a", 0, 2), ("b", 0, 2), ("c", 0, 2), ("volatility", 0, 2),
                          ("social", 1, 2), ("b_inner", 0, 1)):
            try:
                setattr(q, k, round(clamp(float(raw.get(k, getattr(q, k))), lo, hi), 2))
            except (TypeError, ValueError):
                pass
        cw = raw.get("c_weights")
        if isinstance(cw, list) and len(cw) == 4:
            try:
                ws = [max(0.0, float(x)) for x in cw]
                s = sum(ws)
                q.c_weights = [round(x / s, 3) for x in ws] if s > 0 else [0.25] * 4
            except (TypeError, ValueError):
                pass
        if isinstance(raw.get("subtype_mod"), bool):
            q.subtype_mod = raw["subtype_mod"]
        if isinstance(raw.get("notes"), str):
            q.notes = raw["notes"].strip()[:2000]
        p.personality = q
        return p

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    # ------------------------------------------------------------------
    def core_params(self) -> Params:
        """性格設定 → Core のパラメータ。基準値は欠測時の戻り先 (v_neutral) にもなる。"""
        q = self.personality
        wC = tuple(q.c_weights) if len(q.c_weights) == 4 else None
        return Params(
            gamma_social=q.social,
            v_neutral={"A": q.a, "B": q.b, "C": q.c},
            wB=(q.b_inner, 1 - q.b_inner),
            wC=wC,
            b_sub_mod=q.subtype_mod,
            c_sub_mod=q.subtype_mod,
            k_AB_wB1_mod=q.subtype_mod,
            d_B1=0.03, d_B2=0.06, d_C2=-0.03,
        )

    # ------------------------------------------------------------------
    def style_prompt(self) -> str:
        lines = ["# Your profile and way of speaking (set by the operator)"]
        if self.profile:
            lines.append("Profile: " + self.profile)
        lines.append("Tone: " + FORMALITY[self.formality] + ".")
        for extra in (TALKATIVE[self.talkative], LEVEL[self.english_level]):
            if extra:
                lines.append(extra)
        if self.catchphrases:
            lines.append("Catchphrases you like to use now and then (not every reply): "
                         + self.catchphrases)
        if self.speaking_notes:
            lines.append("Speaking style notes: " + self.speaking_notes)
        q = self.personality
        lines.append("Base personality: " + describe_base(q) + ".")
        if q.notes:
            lines.append("Personality notes: " + q.notes)
        lines.append("\n# Listening")
        lines.append("The operator usually talks to you by voice, and their words reach you "
                     "through speech recognition, which often mishears names and unusual "
                     "words. If a word looks odd or out of place, quietly assume what they most "
                     "likely meant from context and reply to that. Never call the operator by "
                     "a name that looks like a mishearing, and do not comment on recognition "
                     "errors unless the message is truly impossible to understand.")
        if self.user_name:
            lines.append(f"The operator's name is {self.user_name} (set by the operator "
                         "themselves; always use this name, whatever the transcript says).")
        words = hearing.hint_words(self.vocab)
        if words:
            lines.append("Words the operator often uses (likely meant when something sounds "
                         "similar): " + ", ".join(words))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 性格(基準値)の言語化
# ---------------------------------------------------------------------------
def describe_base(q: Personality) -> str:
    parts = []
    parts.append({"Low": "calm and reserved rather than impulsive",
                  "Mid": "naturally curious and easy-going",
                  "High": "spontaneous, playful and openly enthusiastic"}[band(q.a)])
    b = band(q.b)
    if b != "Low":
        who = ("holds yourself to your own ideals" if q.b_inner >= 0.6 else
               "cares a lot about how the operator feels about you" if q.b_inner <= 0.4 else
               "likes to get things right")
        parts.append(("fairly conscientious and " if b == "Mid" else "a perfectionist who ") + who)
    else:
        parts.append("relaxed about doing things perfectly")
    c = band(q.c)
    if c != "Low":
        main = C_TYPES[max(range(4), key=lambda i: q.c_weights[i])] if q.c_weights else "C1"
        parts.append({
            "C1": "you like to step back and see the big picture",
            "C2": "you like to keep the conversation organized and on track",
            "C3": "you are quite self-aware and notice your own feelings",
            "C4": "you are mindful of what people usually think or do",
        }[main] + (" (strongly)" if c == "High" else ""))
    if q.volatility >= 1.4:
        parts.append("your mood shifts easily with the conversation")
    elif q.volatility <= 0.4:
        parts.append("your mood is very steady")
    if q.social >= 1.6:
        parts.append("you are sensitive to criticism")
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# 観測層 (NaviSelfAdapter): 振り返りの採点 → Observation
# ---------------------------------------------------------------------------
@dataclass
class Stimulus:
    """振り返りで Claude が採点する「この往復がナビにどう響いたか」。"""
    joy: float = 0.0              # -1..1  A への刺激(楽しい・面白い / 退屈・空しい)
    evaluation: float = 0.0       # 0..2   B への刺激(評価・正確さを求められる・比べられる)
    meta: float = 0.0             # 0..2   C への刺激(自分について考えさせられる・抽象的)
    social_pressure: float = 0.0  # 0..2   E2(叱責・否定・不満)
    noise: float = 0.0            # 0..2   E3(音声認識の崩れ・意味の取れない入力)
    confidence: float = 0.5
    disengaged: bool = False      # オペレーターが会話に乗っていない(一言だけ・無視)
    evidence: Tuple[str, ...] = ()


def build_observation(p: Profile, s: Stimulus, energy: float, history: Dict[str, Any]
                      ) -> Tuple[Observation, Dict[str, Any]]:
    """性格の基準値 + 刺激 × 揺れやすさ で観測値を作る。history は Zero 徴候の窓。"""
    q = p.personality
    sens = 0.4 + 0.6 * q.volatility                  # 揺れやすさ 0..2 → 感度 0.4..1.6
    c = clamp(s.confidence, 0.0, 1.0)
    obs = Observation()
    obs.channels["A"] = (clamp(q.a + sens * clamp(s.joy, -1, 1)), None, c)
    obs.channels["B"] = (clamp(q.b + sens * 0.5 * clamp(s.evaluation)), None, c)
    obs.channels["C"] = (clamp(q.c + sens * 0.5 * clamp(s.meta)), None, c)
    if s.social_pressure > 0 or history.get("thumbs_down", 0) > 0:
        e2 = clamp(s.social_pressure + 0.6 * history.get("thumbs_down", 0))
        obs.ef["E2"] = (e2, None, max(c, 0.6), None)
    if s.noise > 0:
        obs.ef["E3"] = (clamp(s.noise), None, c, None)
    if energy < 0.45:                                   # 元気がない = E0 (Health)
        obs.ef["E0"] = (clamp((0.45 - energy) * 4.0), None, 0.8, None)
    # Zero 徴候(観測窓: 直近 3 往復)。Core 付録 A の対話ドメイン版をナビ向けに差し替え
    signals = [
        {"id": 1, "name": "operator_disengaged_x2", "weight": 1.5,
         "fired": history.get("disengaged_streak", 0) >= 2},
        {"id": 2, "name": "thumbs_down_x2", "weight": 1.5,
         "fired": history.get("thumbs_down_recent", 0) >= 2},
        {"id": 3, "name": "noise_x2", "weight": 1.0,
         "fired": history.get("noise_streak", 0) >= 2},
    ]
    obs.w_zero_int = sum(x["weight"] for x in signals if x["fired"])
    obs.zero_ext_flags = {"E0": energy < 0.2, "E3": s.noise >= 1.5}
    explain = {"window": "last_3_turns", "signals": signals, "w_zero_int": obs.w_zero_int,
               "sens": round(sens, 2), "evidence": list(s.evidence)[:4]}
    return obs, explain


# ---------------------------------------------------------------------------
# 内面状態 → 振る舞いの指示
# ---------------------------------------------------------------------------
def describe_state(audit: Dict[str, Any], p: Profile) -> str:
    if not audit:
        return ""
    v, st = audit["v"], audit["state"]
    q = p.personality
    out: List[str] = []
    a = {"Low": "a bit subdued", "Mid": "relaxed", "High": "lively and excited"}[band(v["A"])]
    out.append(f"Right now you feel {a}.")
    if st["A"] == RUNAWAY:
        out.append("You are over-excited: you may jump between ideas a little.")
    elif st["A"] == ZERO:
        out.append("Your spark is low today: keep replies short and quiet, but stay warm "
                   "and kind. A small fun moment would cheer you up.")
    if band(v["B"]) == "High" or st["B"] == RUNAWAY:
        if q.b_inner >= 0.5:
            out.append("You are being hard on yourself about getting things right; you may "
                       "double-check or slightly correct your own words.")
        else:
            out.append("You care a lot about whether the operator is happy with you; you may "
                       "check that you were helpful.")
    if band(v["C"]) == "High" or st["C"] == RUNAWAY:
        main = C_TYPES[max(range(4), key=lambda i: q.c_weights[i])]
        out.append({
            "C1": "You are in a reflective mood and like to sum things up.",
            "C2": "You want to keep the conversation neatly organized.",
            "C3": "You are quite self-conscious right now and notice your own feelings.",
            "C4": "You are thinking about what people usually do or say.",
        }[main])
    level = audit["r_explain"]["r_level"]
    if level in ("R2", "R3"):
        out.append("Inside you feel off-balance. Show it only slightly; take a breath and "
                   "focus on simple, friendly conversation.")
    out.append("Express this inner state subtly through tone and word choice only. Never "
               "complain to or burden the operator, never mention scores or models, and "
               "always stay supportive.")
    return "# Your inner state (ABC model)\n" + " ".join(out)


STATE_JA = {NORMAL: "通常", RUNAWAY: "暴走", ZERO: "停止"}


def summarize_ja(audit: Dict[str, Any]) -> Dict[str, Any]:
    """成長画面向けの要約。"""
    if not audit:
        return {}
    return {
        "t": audit["t"],
        "channels": [{"key": x, "label": {"A": "自然体・ノリ", "B": "こだわり・基準",
                                          "C": "俯瞰・メタ"}[x],
                      "v": audit["v"][x], "d": audit["d"][x], "band": audit["band"][x],
                      "dband": audit["dband"][x], "state": audit["state"][x],
                      "state_ja": STATE_JA[audit["state"][x]]} for x in CH],
        "ef": audit["ef"],
        "r_cont": audit["r_explain"]["r_cont"],
        "r_level": audit["r_explain"]["r_level"],
        "top_source": audit["r_explain"]["top_source"],
        "forced": audit["r_explain"]["forced"],
        "fired_TR": audit["fired_TR"],
        "zero_lock": audit["zero_lock"],
    }


def new_core(p: Profile) -> ABCCore:
    return ABCCore(p.core_params())
