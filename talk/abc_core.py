"""ABC モデル Core 層 v3.2.2 の実装(ナビの内面の力学)。

仕様書「ABC Model Core3.2.2」の §2.8(時間構造)・§5(RuinScore)・§6(EF 投影)・
§7(相互作用 I とパイプライン)・§8(状態判定)・§11(TR-1〜TR-6) を、§7.3 の
固定順パイプラインどおりに 1 フレーム = 1 往復 (frame_policy = event) で実行する。

  A: Authenticity (生/自然感)   B: Aesthetic (基準/評価)   C: Meta (見方/俯瞰)
  EF: E0 Health / E1 環境 / E2 社会 / E3 ノイズ

観測(Observation)は観測層 (abc_observe.py) が作り、Core は State を観測から受け取らない。
既定値は仕様 §13 のとおり(本番設定: β=ζ=0、二峰性補足なし、サブタイプ弱修飾は既定無効)。

実装上の解釈(仕様が一意に定めていない箇所):
  * §8.1 の Zero 解除条件「EMA_vA(t) > EMA_vA(t-1)」は、状態判定(手順 3)の時点で
    最新の 2 つの commit 済み EMA を比べる(EMA の更新は手順 13 のため)。
  * §8.2 の Zero-Lock 発動時は A を Zero に保持する(§8.2.3「Zero 優先保持」)。
  * §11.3 TR-3 の「ΔB'' := 1(減衰)」は min(ΔB'', 1) として扱う(増加させない)。
  * §2.8.3 の v_neutral はチャネル別に指定できる(既定 1.0)。ナビの性格の基準値を渡す。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

CH = ("A", "B", "C")
EF = ("E0", "E1", "E2", "E3")
NORMAL, RUNAWAY, ZERO = "Normal", "Runaway", "Zero"
PRIORITY = {NORMAL: 0, RUNAWAY: 1, ZERO: 2}          # Zero > Runaway > Normal
STATE_MAG = {NORMAL: 0, ZERO: 1, RUNAWAY: 2}
SGN = {RUNAWAY: 1, NORMAL: 0, ZERO: 0}
W_STATE = {RUNAWAY: 0.9, ZERO: 0.25, NORMAL: 0.0}
TRS = ("TR1", "TR2", "TR3", "TR4", "TR5", "TR6")


def clamp(x: float, lo: float = 0.0, hi: float = 2.0) -> float:
    return lo if x < lo else hi if x > hi else x


def band(x: float) -> str:
    """§2.1.3 帯域ラベル(下端閉・上端開)。"""
    return "Low" if x < 0.5 else "Mid" if x < 1.5 else "High"


def dband(x: float) -> str:
    return "Stable" if x < 0.5 else "Swing" if x < 1.5 else "Spike"


def is_spike(d: float) -> bool:
    return d >= 1.5


def strongest(*states: str) -> str:
    """§6.1.2 / §11.7 の上書き優先 Zero > Runaway > Normal。"""
    return max(states, key=lambda s: PRIORITY[s])


@dataclass
class Params:
    # §13.1 相互作用係数 k[(Y, X)] = k_{Y→X}
    k: Dict[Tuple[str, str], float] = field(default_factory=lambda: {
        ("C", "A"): -1.0, ("B", "C"): 1.0, ("A", "B"): -1.0})
    g_max: float = 0.5
    alpha_v: float = 0.7
    b_spike: float = 0.35
    eta_gate: float = 1.0
    gamma_social: float = 1.0          # [1,2]
    kappa_socialC: float = 0.0
    beta: float = 0.0                  # 本番 β=ζ=0
    zeta: float = 0.0
    # §2.8 時間構造
    lambda_v: float = 0.6
    lambda_ef: float = 0.8
    theta_conf: float = 0.3
    kappa_jump: float = 1.0
    rho_core: float = 0.1
    v_neutral: Dict[str, float] = field(default_factory=lambda: {x: 1.0 for x in CH})
    rho_ef: float = 0.7
    # §8.0 / §8.1
    run_hi: float = 1.6
    run_persist: float = 1.5
    run_lo: float = 1.3
    zero_on: float = 3.0
    zero_off: float = 1.5
    # §7.4 cooldown
    cooldown: Dict[str, int] = field(default_factory=lambda: {
        "TR1": 1, "TR2": 2, "TR3": 0, "TR4": 0, "TR5": 1, "TR6": 0})
    tr6_m: int = 1
    zerolock_n: int = 2
    # サブタイプ(推定層の情報。弱修飾は既定無効 §13.7/§13.8)
    wB: Optional[Tuple[float, float]] = None
    wC: Optional[Tuple[float, float, float, float]] = None
    b_sub_mod: bool = False
    c_sub_mod: bool = False
    d_B1: float = 0.0                  # [-0.05, 0.05]
    d_B2: float = 0.0                  # [0, 0.1]
    d_C2: float = 0.0                  # [-0.05, 0]
    d_C3: float = 0.05                 # [0, 0.1](有効時)
    theta_C1: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    k_AB_wB1_mod: bool = False         # §6.1.4(任意)


@dataclass
class Observation:
    """観測層 → Core(観測層仕様 v1.0.0 §2.1 の部分集合)。欠測は None。"""
    channels: Dict[str, Tuple[Optional[float], Optional[float], float]] = field(default_factory=dict)
    ef: Dict[str, Tuple[Optional[float], Optional[float], float, Optional[str]]] = field(default_factory=dict)
    w_zero_int: float = 0.0
    zero_ext_flags: Dict[str, bool] = field(default_factory=dict)


class ABCCore:
    """1 体ぶんの Core の状態を持ち、step() でフレームを 1 つ進める。"""

    def __init__(self, params: Optional[Params] = None):
        self.p = params or Params()
        self.t = 0
        self.v = {x: 1.0 for x in CH}
        self.d = {x: 0.0 for x in CH}
        self.state = {x: NORMAL for x in CH}
        self.run_streak = {x: 0 for x in CH + EF}
        self.calm_streak = {x: 0 for x in CH + EF}
        self.ve = {e: 0.0 for e in EF}
        self.de = {e: 0.0 for e in EF}
        self.se = {e: NORMAL for e in EF}
        self.ef_missing = {e: 0 for e in EF}
        self.zero_lock = 0
        self.cooldown = {tr: 0 for tr in TRS}
        self.base_streak = 0
        self.tr3_latched = False
        self.tr3_streak = 0
        self.tr6_count = 0
        self.zero_low_streak = 0
        self.runaway_absent = 0
        self.ema_vA: Optional[float] = None
        self.ema_hist: List[float] = []      # commit 済み EMA の直近値
        self.ema_up_streak = 0
        self.last_audit: Dict[str, Any] = {}

    # ------------------------------------------------------------------
    def g(self, v: float) -> float:
        return self.p.g_max * math.tanh(self.p.alpha_v * v)

    def gamma_star(self) -> float:
        """§4.3 γ_social* = clamp(γ_social·(1+0.2·wC4), 1, 2)。"""
        g = self.p.gamma_social
        if self.p.wC is not None:
            g = g * (1 + 0.2 * self.p.wC[3])
        return clamp(g, 1.0, 2.0)

    # ------------------------------------------------------------------
    def step(self, obs: Optional[Observation] = None) -> Dict[str, Any]:
        p = self.p
        obs = obs or Observation()
        fired: List[str] = []
        fired_now: set = set()
        prev_state = dict(self.state)

        # --- 1. 観測の検証 ------------------------------------------------
        chan: Dict[str, Tuple[Optional[float], Optional[float], float]] = {}
        for x, (v, d, c) in obs.channels.items():
            if x not in CH:
                continue
            c = clamp(float(c), 0.0, 1.0)
            if c < p.theta_conf:
                continue                         # θ_conf 未満は欠測扱い
            chan[x] = (None if v is None else clamp(round(v, 1)),
                       None if d is None else clamp(round(d, 1)), c)
        w_int = clamp(float(obs.w_zero_int), 0.0, 5.0)
        w_ext = sum(1.0 for e in EF if obs.zero_ext_flags.get(e))

        # --- 2. 融合 (§2.8.3 / §2.8.4 / §2.8.5) ---------------------------
        fusion: Dict[str, Any] = {}
        if self.t == 0:
            for x in CH:
                if x in chan and chan[x][0] is not None:
                    self.v[x] = chan[x][0]
                    self.d[x] = chan[x][1] if chan[x][1] is not None else 0.0
                else:
                    self.v[x] = p.v_neutral.get(x, 1.0)
                    self.d[x] = 0.0
        v_t, d_t = {}, {}
        for x in CH:
            carry_v, carry_d = self.v[x], self.d[x]
            if x in chan and chan[x][0] is not None:
                v_obs, d_obs, c = chan[x]
                v_t[x] = carry_v + p.lambda_v * c * (v_obs - carry_v)
                if d_obs is None:
                    d_obs = min(2.0, p.kappa_jump * abs(v_obs - carry_v))
                d_t[x] = max(carry_d, d_obs)
                fusion[x] = {"carry": round(carry_v, 3), "obs": v_obs, "c": c}
            else:
                v_t[x] = carry_v + p.rho_core * (p.v_neutral.get(x, 1.0) - carry_v)
                d_t[x] = carry_d
                fusion[x] = {"carry": round(carry_v, 3), "obs": None, "c": 0.0}
            v_t[x], d_t[x] = clamp(v_t[x]), clamp(d_t[x])
        ve_t, de_t = {}, {}
        for e in EF:
            o = obs.ef.get(e)
            if o is not None and o[0] is not None and clamp(o[2], 0, 1) >= p.theta_conf:
                v_obs, d_obs, c, prop = o
                v_obs = clamp(round(v_obs, 1))
                if self.t == 0:
                    self.ve[e] = v_obs
                ve_t[e] = clamp(self.ve[e] + p.lambda_ef * c * (v_obs - self.ve[e]))
                if d_obs is None:
                    d_obs = min(2.0, p.kappa_jump * abs(v_obs - self.ve[e]))
                de_t[e] = clamp(max(self.de[e], d_obs))
                self.ef_missing[e] = 0
                if prop in (NORMAL, RUNAWAY, ZERO):
                    self.se[e] = prop
                else:
                    self.se[e] = self._runaway_judge(e, self.se[e], ve_t[e], de_t[e])
            else:
                ve_t[e] = p.rho_ef * self.ve[e]
                de_t[e] = max(0.0, self.de[e] - 1.0)
                self.ef_missing[e] += 1
                if self.ef_missing[e] >= 2:
                    self.se[e] = NORMAL

        # --- 3. 状態判定 (§8.0 Runaway → §8.1 Zero → §8.2 Zero-Lock) ----------
        st = dict(self.state)
        entered, exited = [], []
        for x in CH:
            if st[x] == ZERO:
                continue
            new = self._runaway_judge(x, st[x], v_t[x], d_t[x])
            if new != st[x]:
                (entered if new == RUNAWAY else exited).append(x)
            st[x] = new
        total_zero = w_int + w_ext
        if st["A"] != ZERO and total_zero >= p.zero_on:
            st["A"] = ZERO
        if w_int >= 2.0 and (self.se["E2"] == RUNAWAY or w_ext >= 2.0):
            self.zero_lock = max(self.zero_lock, 2)
            st["A"] = ZERO
        if st["A"] == ZERO and self.zero_lock == 0:
            self.zero_low_streak = self.zero_low_streak + 1 if total_zero <= p.zero_off else 0
            ema_up = len(self.ema_hist) >= 2 and self.ema_hist[-1] > self.ema_hist[-2]
            if self.zero_low_streak >= 2 and ema_up and prev_state["A"] == ZERO:
                st["A"] = NORMAL
                self.zero_low_streak = 0
        else:
            self.zero_low_streak = 0

        # --- 4. EF 投影 (§6.1 (a)(b)(c)) ------------------------------------
        gs = self.gamma_star()
        adjE2 = min(2.0, ve_t["E2"] + (gs - 1.0))
        v1 = {
            "A": v_t["A"] - 0.5 * (ve_t["E1"] + ve_t["E3"] + ve_t["E0"]),
            "B": v_t["B"] + max(0.5 * adjE2, 0.5 * ve_t["E3"]),
            "C": v_t["C"] + max(0.5 * adjE2, 0.5 * ve_t["E3"], 0.5 * ve_t["E0"]),
        }
        d1 = {
            "A": max(d_t["A"], de_t["E1"], de_t["E3"], de_t["E0"]),
            "B": max(d_t["B"], de_t["E2"], de_t["E3"]),
            "C": min(2.0, max(d_t["C"], de_t["E2"], de_t["E3"], de_t["E0"])
                     + p.kappa_socialC * (1.0 if adjE2 >= 2.0 else 0.0)),
        }
        if p.b_sub_mod and p.wB is not None:              # §2.7.2
            d1["B"] += p.d_B1 * p.wB[0] + p.d_B2 * p.wB[1]
        if p.c_sub_mod and p.wC is not None:              # §2.7.1 δ_C2
            d1["C"] += p.d_C2 * p.wC[1]
        v1 = {x: clamp(v) for x, v in v1.items()}
        d1 = {x: clamp(d) for x, d in d1.items()}
        gate = adjE2 / 2.0

        # --- 5. 外的引上げ (§6.1.1) → 競合正規化 (§6.1.2) --------------------
        cand_A, cand_C = [st["A"]], [st["C"]]
        if self.se["E1"] == RUNAWAY and v1["A"] >= 1.0:
            cand_A.append(RUNAWAY)
        if self.se["E0"] == RUNAWAY and v1["A"] <= 1.0:
            cand_A.append(ZERO)
        if self.se["E3"] == RUNAWAY and is_spike(d1["C"]):
            cand_C.append(RUNAWAY)
        if self.se["E0"] == RUNAWAY and is_spike(d1["C"]):
            cand_C.append(RUNAWAY)
        st["A"], st["C"] = strongest(*cand_A), strongest(*cand_C)
        if self.zero_lock > 0:
            st["A"] = ZERO

        # --- 6. 相互作用 I (§7.1 / §7.2) -------------------------------------
        k = dict(p.k)
        if p.c_sub_mod and p.wC is not None and ("B", "C") in k:     # θ_C1
            k[("B", "C")] *= sum(t * w for t, w in zip(p.theta_C1, p.wC))
        if p.k_AB_wB1_mod and p.b_sub_mod and p.wB is not None and ("A", "B") in k:
            k[("A", "B")] *= (1 - 0.2 * p.wB[0])

        def term(y: str, x: str) -> float:
            kyx = k.get((y, x), 0.0)
            if not kyx:
                return 0.0
            boost = 1 + p.b_spike * (1.0 if is_spike(d1[y]) else 0.0)
            return SGN[st[y]] * W_STATE[st[y]] * kyx * self.g(v1[y]) * boost

        v2 = {
            "A": clamp(v1["A"] + term("B", "A") + term("C", "A")),
            "B": clamp(v1["B"] + term("A", "B") + term("C", "B")),
            "C": clamp(v1["C"] + (1 - p.eta_gate * gate) * term("B", "C") + term("A", "C")),
        }
        d2 = {}
        for x in CH:
            linked = any(k.get((y, x), 0.0) != 0.0 and st[y] in (RUNAWAY, ZERO)
                         for y in CH if y != x)
            d2[x] = max(d1[x], 1.0 if st[x] == RUNAWAY else 0.0,
                        0.5 if st[x] == ZERO else 0.0, 0.5 if linked else 0.0)
        if p.c_sub_mod and p.wC is not None:              # δ_C3(唯一の適用点)
            d2["C"] = clamp(d2["C"] + p.d_C3 * p.wC[2])

        # --- 7. TR-1 → TR-6 (§11) ---------------------------------------------
        def fire(tr: str) -> None:
            fired.append(tr)
            fired_now.add(tr)
            self.cooldown[tr] = p.cooldown[tr]

        if (self.cooldown["TR1"] == 0 and st["C"] == RUNAWAY and d2["C"] >= 1.5
                and v2["A"] <= 1.0):
            st["A"] = ZERO
            fire("TR1")
        base = (st["B"] == RUNAWAY and st["A"] == ZERO and self.zero_lock == 0
                and self.cooldown["TR2"] == 0)
        self.base_streak = self.base_streak + 1 if base else 0
        if base and (v2["B"] >= 1.6 or self.base_streak >= 2):
            st["C"] = strongest(st["C"], RUNAWAY)
            fire("TR2")
        if v2["A"] >= 1.55:
            self.tr3_latched = True
        elif v2["A"] <= 1.45:
            self.tr3_latched = False
        tr3_base = v2["A"] >= 1.5 and d2["B"] >= 0.5
        self.tr3_streak = self.tr3_streak + 1 if tr3_base else 0
        if d2["B"] >= 0.5 and (self.tr3_latched or self.tr3_streak >= 2):
            d2["B"] = min(d2["B"], 1.0)
            fire("TR3")
        if (v2["B"] >= 1.5 and d2["C"] < 0.5 and self.zero_lock == 0
                and st["B"] != RUNAWAY and self.cooldown["TR2"] == 0 and st["C"] != ZERO):
            if st["C"] != NORMAL:
                st["C"] = NORMAL
                fire("TR4")
        if (self.cooldown["TR5"] == 0 and gs >= 2.0 and self.se["E2"] == RUNAWAY):
            st["B"] = strongest(st["B"], RUNAWAY)
            fire("TR5")
        if any(st[x] != prev_state[x] for x in CH):
            self.tr6_count = 0
        elif all(st[x] != RUNAWAY for x in CH):
            self.tr6_count += 1
        tr6 = self.tr6_count >= p.tr6_m and all(st[x] != RUNAWAY for x in CH)
        if tr6:
            for x in CH:
                d2[x] = max(0.0, d2[x] - 1.0)
            fire("TR6")
        if self.zero_lock > 0:
            st["A"] = ZERO

        # --- 8. clamp --------------------------------------------------------
        v2 = {x: clamp(v) for x, v in v2.items()}
        d2 = {x: clamp(d) for x, d in d2.items()}

        # --- 9〜11. RuinScore (§5 / §6.2) -------------------------------------
        r_comp: Dict[str, float] = {}
        forced: List[str] = []
        for x in CH:
            wv = -1.0 if x == "A" else 1.0
            r = wv * v2[x] + d2[x] + STATE_MAG[st[x]]
            r += p.beta * (1.0 if is_spike(d2[x]) and st[x] == RUNAWAY else 0.0)
            r += p.zeta * (1.0 if st[x] == ZERO else 0.0)
            if is_spike(d2[x]) and st[x] == RUNAWAY:
                r = max(r, 5.0)
                forced.append(f"SpikeRunaway:{x}")
            if st[x] == ZERO:
                r = max(r, 3.0)
                forced.append(f"ZeroGuard:{x}")
            r_comp[x] = clamp(r, 0.0, 6.0)
        for e in EF:
            ve = adjE2 if e == "E2" else ve_t[e]
            r = ve + de_t[e] + STATE_MAG[self.se[e]]
            if is_spike(de_t[e]) and self.se[e] == RUNAWAY:
                r = max(r, 5.0)
                forced.append(f"SpikeRunaway:{e}")
            if self.se[e] == ZERO:
                r = max(r, 3.0)
                forced.append(f"ZeroGuard:{e}")
            r_comp[e] = clamp(r, 0.0, 6.0)
        top = max(r_comp, key=lambda s: r_comp[s])
        r_cont = clamp(max(r_comp.values()), 0.0, 6.0)
        r_band = 2 if r_cont < 2.5 else 4 if r_cont < 4.4 else 5 if r_cont < 5.4 else 6
        r_level = {2: "R0", 4: "R1", 5: "R2", 6: "R3"}[r_band]

        audit = {
            "t": self.t,
            "v": {x: round(v2[x], 3) for x in CH},
            "d": {x: round(d2[x], 3) for x in CH},
            "state": dict(st),
            "band": {x: band(v2[x]) for x in CH},
            "dband": {x: dband(d2[x]) for x in CH},
            "fusion": fusion,
            "ef": {e: {"v": round(ve_t[e], 3), "d": round(de_t[e], 3), "state": self.se[e]}
                   for e in EF},
            "adjE2": round(adjE2, 3),
            "gate_E2C": round(gate, 3),
            "run_explain": {"entered": entered, "exited": exited},
            "w_zero_int": w_int,
            "w_zero_ext": w_ext,
            "zero_lock": self.zero_lock,
            "ruin": {x: round(r, 3) for x, r in r_comp.items()},
            "r_explain": {"top_source": top, "forced": forced, "r_cont": round(r_cont, 3),
                          "r_band": r_band, "r_level": r_level,
                          "blend_used": False, "soft_used": False},
            "fired_TR": fired,
        }

        # --- 13. commit (§2.8.2) ---------------------------------------------
        for x in CH:
            self.v[x] = v_t[x]
            self.d[x] = max(0.0, d_t[x] - (1.0 if tr6 else 0.0))
        self.state = dict(st)
        for e in EF:
            self.ve[e], self.de[e] = ve_t[e], de_t[e]
        for tr in TRS:
            if tr not in fired_now:
                self.cooldown[tr] = max(0, self.cooldown[tr] - 1)
        lam = {2: 0.7, 1: 0.6, 0: 0.5}[self.zero_lock]
        prev_ema = self.ema_vA
        self.ema_vA = v2["A"] if prev_ema is None else lam * v2["A"] + (1 - lam) * prev_ema
        self.ema_hist = (self.ema_hist + [self.ema_vA])[-3:]
        self.ema_up_streak = (self.ema_up_streak + 1
                              if prev_ema is not None and self.ema_vA > prev_ema else 0)
        if all(st[x] != RUNAWAY for x in CH):
            self.runaway_absent += 1
        else:
            self.runaway_absent = 0
        if self.zero_lock > 0 and self.runaway_absent >= p.zerolock_n:
            dec = 2 if self.ema_up_streak >= 2 else 1
            self.zero_lock = max(0, self.zero_lock - dec)
            self.runaway_absent = 0
        audit["zero_lock_after"] = self.zero_lock
        self.t += 1
        self.last_audit = audit
        return audit

    def _runaway_judge(self, x: str, cur: str, v: float, d: float) -> str:
        """§8.0 Runaway 判定(ヒステリシス付き)。Zero の間は呼ばない。"""
        p = self.p
        if cur == RUNAWAY:
            self.run_streak[x] = 0
            self.calm_streak[x] = self.calm_streak[x] + 1 if v <= p.run_lo else 0
            if self.calm_streak[x] >= 2:
                self.calm_streak[x] = 0
                return NORMAL
            return RUNAWAY
        self.calm_streak[x] = 0
        persist = v >= p.run_persist and d >= 1.0
        self.run_streak[x] = self.run_streak[x] + 1 if persist else 0
        if (v >= p.run_hi and d >= 1.0) or self.run_streak[x] >= 2:
            self.run_streak[x] = 0
            return RUNAWAY
        return cur

    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in (
            "t", "v", "d", "state", "run_streak", "calm_streak", "ve", "de", "se",
            "ef_missing", "zero_lock", "cooldown", "base_streak", "tr3_latched",
            "tr3_streak", "tr6_count", "zero_low_streak", "runaway_absent", "ema_vA",
            "ema_hist", "ema_up_streak", "last_audit")}

    def load(self, d: Dict[str, Any]) -> None:
        for k, v in d.items():
            if hasattr(self, k):
                cur = getattr(self, k)
                if isinstance(cur, dict) and isinstance(v, dict):
                    cur.update(v)
                else:
                    setattr(self, k, v)
