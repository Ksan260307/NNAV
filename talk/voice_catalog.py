"""ナビの声のカタログと、声の設定(データだけ。重いライブラリは読み込まない)。

声は 3 種類のエンジンから選ぶ:
  browser  ブラウザの読み上げ(speechSynthesis)。声は端末ごとに違う。これまでの声
  kokoro   Kokoro-82M (hexgrad, Apache-2.0)。英語 28 声。2 つの声を混ぜて新しい声を作れる
  piper    Piper (OHF-Voice/piper1-gpl) の声。VCTK (109 人)・L2-ARCTIC (24 人) などの多話者モデル

声の ID:
  "browser"
  "kokoro:<name>"           例: kokoro:af_heart
  "piper:<pack>:<speaker>"  例: piper:vctk:p239
  "piper:<pack>"            1 人だけのモデル。例: piper:hfc_female

モデルはインターネット(Hugging Face)から、使うときにダウンロードする(talk/tts.py)。
どの版を使うかは revision で固定している(同じ ID なら同じ声になる)。

声の性別・年齢・なまりは、それぞれのデータの配布元の情報をそのまま使う:
  Kokoro       https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md
  VCTK         VCTK-Corpus-0.92 の speaker-info.txt (https://datashare.ed.ac.uk/handle/10283/3443)
  L2-ARCTIC    https://psi.engr.tamu.edu/l2-arctic-corpus/
声の高さ・速さ・聞き取りやすさは tools/voice_eval/measure.py で測った値 (voice_traits.json)。
"""

from __future__ import annotations

import copy
import json
import math
import os
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# モデルの置き場所(Hugging Face。revision で版を固定する)
# ---------------------------------------------------------------------------
KOKORO_REPO = "onnx-community/Kokoro-82M-v1.0-ONNX"
KOKORO_REV = "1939ad2a8e416c0acfeecc08a694d14ef25f2231"
PIPER_REPO = "rhasspy/piper-voices"
PIPER_REV = "a2a2ad2739cb8a08e4fca97d6d08cd635d8333b7"
KOKORO_VOICE_BYTES = 522_240        # 1 声 = float32 (510, 256)


@dataclass(frozen=True)
class Pack:
    """1 回のダウンロードでそろう声のまとまり。"""
    id: str
    engine: str                     # kokoro / piper
    label: str                      # 画面の名前
    desc: str
    repo: str
    revision: str
    files: Tuple[Tuple[str, int], ...]   # (Hugging Face のパス, バイト数)
    license: str
    license_url: str
    credit: str                     # クレジット表記
    sample_rate: int
    note: str = ""                  # 使い方の注意(非商用など)
    espeak: str = "en-us"           # 発音記号を作るときの英語(Piper のモデルが学習に使ったもの)

    @property
    def size(self) -> int:
        return sum(n for _, n in self.files)


@dataclass(frozen=True)
class VoiceInfo:
    id: str
    pack: str
    key: str                        # パックの中の名前(Kokoro の声・Piper の話者。1 人だけのモデルは "")
    name: str                       # 画面の名前
    gender: str                     # F / M
    accent: str                     # us / gb / scotland / ireland / nireland / wales / canada / ...
    region: str = ""                # 出身地など(配布元の表記のまま)
    age: int = 0                    # 録音したときの年齢(わかる声だけ)
    l1: str = ""                    # 英語を学んだ人の母語(L2-ARCTIC)
    grade: str = ""                 # Kokoro の作者による品質の目安 (A〜F)


ACCENTS_JA: Dict[str, str] = {
    "us": "アメリカ", "gb": "イングランド", "scotland": "スコットランド", "ireland": "アイルランド",
    "nireland": "北アイルランド", "wales": "ウェールズ", "canada": "カナダ", "australia": "オーストラリア",
    "nz": "ニュージーランド", "safrica": "南アフリカ", "india": "インド", "l2": "英語を学んだ人",
    "other": "その他",
}
# 画面の絞り込み(なまり)
ACCENT_GROUPS: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("us", "アメリカ", ("us",)),
    ("gb", "イングランド", ("gb",)),
    ("scotland", "スコットランド", ("scotland",)),
    ("ireland", "アイルランド", ("ireland", "nireland")),
    ("wales", "ウェールズ", ("wales",)),
    ("canada", "カナダ", ("canada",)),
    ("oceania", "オーストラリア・NZ", ("australia", "nz")),
    ("safrica", "南アフリカ", ("safrica",)),
    ("india", "インド", ("india",)),
    ("l2", "英語を学んだ人", ("l2",)),
    ("other", "その他", ("other",)),
]
L1_JA = {"Arabic": "アラビア語", "Mandarin": "中国語", "Hindi": "ヒンディー語", "Korean": "韓国語",
         "Spanish": "スペイン語", "Vietnamese": "ベトナム語"}
GENDER_JA = {"F": "女性", "M": "男性"}

# ---------------------------------------------------------------------------
# Kokoro (VOICES.md: 名前, 性別, なまり, 品質の目安)
# ---------------------------------------------------------------------------
_KOKORO = """\
af_heart F us A
af_alloy F us C
af_aoede F us C+
af_bella F us A-
af_jessica F us D
af_kore F us C+
af_nicole F us B-
af_nova F us C
af_river F us D
af_sarah F us C+
af_sky F us C-
am_adam M us F+
am_echo M us D
am_eric M us D
am_fenrir M us C+
am_liam M us D
am_michael M us C+
am_onyx M us D
am_puck M us C+
am_santa M us D-
bf_alice F gb D
bf_emma F gb B-
bf_isabella F gb C
bf_lily F gb D
bm_daniel M gb D
bm_fable M gb C
bm_george M gb C
bm_lewis M gb D+
"""
KOKORO_NOTE = {"af_nicole": "ささやくような声(ヘッドホン向け)", "am_santa": "サンタクロースの声"}

# ---------------------------------------------------------------------------
# VCTK 0.92 speaker-info.txt (ID, 年齢, 性別, なまり, 地域)。Piper の en_GB-vctk-medium が使う 109 人
# ---------------------------------------------------------------------------
_VCTK = """\
p225 23 F English Southern England
p226 22 M English Surrey
p227 38 M English Cumbria
p228 22 F English Southern England
p229 23 F English Southern England
p230 22 F English Stockton-on-tees
p231 23 F English Southern England
p232 23 M English Southern England
p233 23 F English Staffordshire
p234 22 F Scottish West Dumfries
p236 23 F English Manchester
p237 22 M Scottish Fife
p238 22 F NorthernIrish Belfast
p239 22 F English SW England
p240 21 F English Southern England
p241 21 M Scottish Perth
p243 22 M English London
p244 22 F English Manchester
p245 25 M Irish Dublin
p246 22 M Scottish Selkirk
p247 22 M Scottish Argyll
p248 23 F Indian
p249 22 F Scottish Aberdeen
p250 22 F English SE England
p251 26 M Indian
p252 22 M Scottish Edinburgh
p253 22 F Welsh Cardiff
p254 21 M English Surrey
p255 19 M Scottish Galloway
p256 24 M English Birmingham
p257 24 F English Southern England
p258 22 M English Southern England
p259 23 M English Nottingham
p260 21 M Scottish Orkney
p261 26 F NorthernIrish Belfast
p262 23 F Scottish Edinburgh
p263 22 M Scottish Aberdeen
p264 23 F Scottish West Lothian
p265 23 F Scottish Ross
p266 22 F Irish Athlone
p267 23 F English Yorkshire
p268 23 F English Southern England
p269 20 F English Newcastle
p270 21 M English Yorkshire
p271 19 M Scottish Fife
p272 23 M Scottish Edinburgh
p273 23 M English Suffolk
p274 22 M English Essex
p275 23 M Scottish Midlothian
p276 24 F English Oxford
p277 23 F English NE England
p278 22 M English Cheshire
p279 23 M English Leicester
p280 25 F Unknown France
p281 29 M Scottish Edinburgh
p282 23 F English Newcastle
p283 24 F Irish Cork
p284 20 M Scottish Fife
p285 21 M Scottish Edinburgh
p286 23 M English Newcastle
p287 23 M English York
p288 22 F Irish Dublin
p292 23 M NorthernIrish Belfast
p293 22 F NorthernIrish Belfast
p294 33 F American San Francisco
p295 23 F Irish Dublin
p297 20 F American New York
p298 19 M Irish Tipperary
p299 25 F American California
p300 23 F American California
p301 23 F American North Carolina
p302 20 M Canadian Montreal
p303 24 F Canadian Toronto
p304 22 M NorthernIrish Belfast
p305 19 F American Philadelphia
p306 21 F American New York
p307 23 F Canadian Ontario
p308 18 F American Alabama
p310 21 F American Tennessee
p311 21 M American Iowa
p312 19 F Canadian Hamilton
p313 24 F Irish County Down
p314 26 F SouthAfrican Cape Town
p316 20 M Canadian Alberta
p317 23 F Canadian Hamilton
p318 32 F American Napa
p323 19 F SouthAfrican Pretoria
p326 26 M Australian Sydney
p329 23 F American
p330 26 F American
p333 19 F American Indiana
p334 18 M American Chicago
p335 25 F NewZealand
p336 18 F SouthAfrican Johannesburg
p339 21 F American Pennsylvania
p340 18 F Irish Dublin
p341 26 F American Ohio
p343 27 F Canadian Alberta
p345 22 M American Florida
p347 26 M SouthAfrican Johannesburg
p351 21 F NorthernIrish Derry
p360 19 M American New Jersey
p361 19 F American New Jersey
p362 29 F American
p363 22 M Canadian Toronto
p364 23 M Irish Donegal
p374 28 M Australian
p376 22 M Indian
s5 22 F British
"""
_VCTK_ACCENT = {"English": "gb", "British": "gb", "Scottish": "scotland", "Irish": "ireland",
                "NorthernIrish": "nireland", "Welsh": "wales", "American": "us", "Canadian": "canada",
                "Australian": "australia", "NewZealand": "nz", "SouthAfrican": "safrica",
                "Indian": "india", "Unknown": "other"}

# ---------------------------------------------------------------------------
# L2-ARCTIC (話者, 母語, 性別)。英語を学んだ人の声(アメリカ英語の文を読んだ録音)
# ---------------------------------------------------------------------------
_L2ARCTIC = """\
ABA Arabic M
SKA Arabic F
YBAA Arabic M
ZHAA Arabic F
BWC Mandarin M
LXC Mandarin F
NCC Mandarin F
TXHC Mandarin M
ASI Hindi M
RRBI Hindi M
SVBI Hindi F
TNI Hindi F
HJK Korean F
HKK Korean M
YDCK Korean F
YKWK Korean M
EBVS Spanish M
ERMS Spanish M
MBMPS Spanish F
NJS Spanish F
HQTV Vietnamese M
PNV Vietnamese F
THV Vietnamese F
TLV Vietnamese M
"""


def _kokoro_names() -> List[str]:
    return [ln.split()[0] for ln in _KOKORO.splitlines() if ln.strip()]


def _piper_files(lang: str, name: str, quality: str, onnx: int, cfg: int) -> Tuple[Tuple[str, int], ...]:
    base = f"{lang.split('_')[0]}/{lang}/{name}/{quality}/{lang}-{name}-{quality}"
    return ((base + ".onnx", onnx), (base + ".onnx.json", cfg))


PACKS: Dict[str, Pack] = {p.id: p for p in [
    Pack("kokoro", "kokoro", "Kokoro(高品質)",
         "自然で聞きやすい 28 声(アメリカ・イギリス英語)。2 つの声を混ぜて新しい声を作れます。"
         "この PC では 1 文に 2〜3 秒かかるので、返事の声が少し遅れて始まります。",
         KOKORO_REPO, KOKORO_REV,
         (("onnx/model.onnx", 325_532_232), ("tokenizer.json", 3_497))
         + tuple((f"voices/{n}.bin", KOKORO_VOICE_BYTES) for n in _kokoro_names()),
         "Apache-2.0", "https://huggingface.co/hexgrad/Kokoro-82M", "Kokoro-82M (hexgrad)", 24_000),
    Pack("vctk", "piper", "VCTK(イギリス各地など 109 人)",
         "イングランド・スコットランド・アイルランド・アメリカ・カナダ・インド・南アフリカなど、"
         "いろいろな地域の英語の声。とても速く作れます。",
         PIPER_REPO, PIPER_REV, _piper_files("en_GB", "vctk", "medium", 76_972_979, 8_061),
         "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/",
         "CSTR VCTK Corpus (University of Edinburgh) / Piper", 22_050, espeak="en-gb-x-rp"),
    Pack("l2arctic", "piper", "L2-ARCTIC(英語を学んだ 24 人)",
         "アラビア語・中国語・ヒンディー語・韓国語・スペイン語・ベトナム語を母語とする人の英語。"
         "いろいろな英語に耳を慣らす練習になります。",
         PIPER_REPO, PIPER_REV, _piper_files("en_US", "l2arctic", "medium", 76_778_673, 5_252),
         "CC BY-NC 4.0", "https://creativecommons.org/licenses/by-nc/4.0/",
         "L2-ARCTIC (Texas A&M University) / Piper", 22_050, note="非商用に限る(個人で使う分には問題ありません)"),
    Pack("hfc_female", "piper", "Hi-Fi CAPTAIN 女性",
         "はっきりしたアメリカ英語の女性の声(1 人)。",
         PIPER_REPO, PIPER_REV, _piper_files("en_US", "hfc_female", "medium", 63_221_984, 6_385),
         "CC BY-NC-SA 4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/",
         "Hi-Fi-CAPTAIN (NICT) / Piper", 22_050, note="非商用に限る(個人で使う分には問題ありません)"),
    Pack("hfc_male", "piper", "Hi-Fi CAPTAIN 男性",
         "はっきりしたアメリカ英語の男性の声(1 人)。",
         PIPER_REPO, PIPER_REV, _piper_files("en_US", "hfc_male", "medium", 63_201_294, 5_033),
         "CC BY-NC-SA 4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/",
         "Hi-Fi-CAPTAIN (NICT) / Piper", 22_050, note="非商用に限る(個人で使う分には問題ありません)"),
]}


def _build_voices() -> Dict[str, VoiceInfo]:
    out: List[VoiceInfo] = []
    for ln in _KOKORO.splitlines():
        if not ln.strip():
            continue
        key, g, acc, grade = ln.split()
        out.append(VoiceInfo(f"kokoro:{key}", "kokoro", key, key.split("_", 1)[1].capitalize(), g, acc,
                             grade=grade))
    for ln in _VCTK.splitlines():
        parts = ln.split()
        if not parts:
            continue
        sid, age, g, acc = parts[:4]
        out.append(VoiceInfo(f"piper:vctk:{sid}", "vctk", sid, sid, g, _VCTK_ACCENT[acc],
                             region=" ".join(parts[4:]), age=int(age)))
    for ln in _L2ARCTIC.splitlines():
        if not ln.strip():
            continue
        sid, l1, g = ln.split()
        out.append(VoiceInfo(f"piper:l2arctic:{sid}", "l2arctic", sid, sid, g, "l2", l1=l1))
    out.append(VoiceInfo("piper:hfc_female", "hfc_female", "", "HFC Female", "F", "us"))
    out.append(VoiceInfo("piper:hfc_male", "hfc_male", "", "HFC Male", "M", "us"))
    return {v.id: v for v in out}


VOICES: Dict[str, VoiceInfo] = _build_voices()
BROWSER = "browser"
DEFAULT_KOKORO = "kokoro:af_heart"


def describe(v: VoiceInfo) -> str:
    """画面に出す一行の説明(例: スコットランド (Edinburgh)・女性・23 歳)。"""
    parts = []
    if v.accent == "l2":
        parts.append(f"母語: {L1_JA.get(v.l1, v.l1)}")
    else:
        acc = ACCENTS_JA.get(v.accent, v.accent)
        parts.append(f"{acc} ({v.region})" if v.region else acc)
    parts.append(GENDER_JA.get(v.gender, ""))
    if v.age:
        parts.append(f"{v.age} 歳")
    if v.grade:
        parts.append(f"品質の目安 {v.grade}")
    note = KOKORO_NOTE.get(v.key) if v.pack == "kokoro" else ""
    if note:
        parts.append(note)
    return "・".join(p for p in parts if p)


def label(voice_id: str) -> str:
    """設定の履歴などに出す短い名前(例: Kokoro Heart / VCTK p239 / ブラウザの声)。"""
    if not voice_id or voice_id == BROWSER:
        return "ブラウザの声"
    v = VOICES.get(voice_id)
    if v is None:
        return voice_id
    head = {"kokoro": "Kokoro", "vctk": "VCTK", "l2arctic": "L2-ARCTIC"}.get(v.pack, "")
    return f"{head} {v.name}".strip()


# ---------------------------------------------------------------------------
# 測った値(声の高さ・速さ・聞き取りやすさ)
# ---------------------------------------------------------------------------
TRAITS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice_traits.json")
_traits_cache: Optional[Dict[str, Any]] = None
_traits_mtime = -1.0


def traits() -> Dict[str, Any]:
    """{"voices": {id: {"f0", "wpm", "bright", "wer"}}, "meta": {...}}。ファイルがなければ空。
    測り直してファイルが変わったら読み直す(サーバを起動し直さなくてよい)。"""
    global _traits_cache, _traits_mtime
    try:
        mtime = os.path.getmtime(TRAITS_PATH)
    except OSError:
        mtime = 0.0
    if _traits_cache is None or mtime != _traits_mtime:
        try:
            with open(TRAITS_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            _traits_cache = d if isinstance(d, dict) else {}
            _traits_mtime = mtime
        except (OSError, ValueError):     # 書き換えの途中など: 前に読んだ値を使う
            if _traits_cache is None:
                _traits_cache = {}
    return _traits_cache


# ---------------------------------------------------------------------------
# 声の設定(プロフィールに保存。PC とスマホで同じ声にする)
# ---------------------------------------------------------------------------
RANGES: Dict[str, Tuple[float, float]] = {
    "mix_ratio": (0.1, 0.9),   # 混ぜる声の割合
    "pitch": (-4.0, 4.0),      # 声の高さ(半音)
    "bright": (-1.0, 1.0),     # 声の明るさ(高い音の強さ)
    "expr": (0.3, 1.8),        # 抑揚(Piper。1 = モデルの既定。小さいと平板、大きいと揺れが増える)
}
STEPS = {"mix_ratio": 0.05, "pitch": 0.5, "bright": 0.1, "expr": 0.1}


def _num(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


@dataclass
class VoiceSettings:
    id: str = BROWSER          # "browser" = 各端末のブラウザの声(これまでどおり)
    mix: str = ""              # 混ぜる声(Kokoro どうしだけ)
    mix_ratio: float = 0.3
    pitch: float = 0.0
    bright: float = 0.0
    expr: float = 1.0
    mood: bool = False         # ナビの気持ちで、声の速さと高さを少し変える

    @property
    def engine(self) -> str:
        if self.id == BROWSER:
            return BROWSER
        return self.id.split(":", 1)[0]

    @property
    def info(self) -> Optional[VoiceInfo]:
        return VOICES.get(self.id)

    @classmethod
    def from_dict(cls, d: Any, base: Optional["VoiceSettings"] = None) -> "VoiceSettings":
        """画面・ファイルから来た値を検証して取り込む。来なかった項目は base のまま。"""
        s = copy.deepcopy(base) if base is not None else cls()
        if not isinstance(d, dict):
            return s
        if isinstance(d.get("id"), str):
            s.id = d["id"] if d["id"] in VOICES else BROWSER
        if isinstance(d.get("mix"), str):
            s.mix = d["mix"]
        for k, (lo, hi) in RANGES.items():
            if k in d:
                x = _num(d[k])
                if x is not None:
                    step = STEPS[k]
                    setattr(s, k, round(round(min(hi, max(lo, x)) / step) * step, 2))
        if isinstance(d.get("mood"), bool):
            s.mood = d["mood"]
        # 混ぜられるのは Kokoro の声どうしだけ
        if s.mix and (s.engine != "kokoro" or s.mix == s.id or not s.mix.startswith("kokoro:")
                      or s.mix not in VOICES):
            s.mix = ""
        return s

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        """一行の説明(例: Kokoro Heart + Emma 30%・高さ +1)。"""
        out = label(self.id)
        if self.mix:
            out += f" + {label(self.mix).replace('Kokoro ', '')} {round(self.mix_ratio * 100)}%"
        extra = []
        if self.pitch:
            extra.append(f"高さ {self.pitch:+g}")
        if self.bright:
            extra.append(f"明るさ {self.bright:+g}")
        if self.engine == "piper" and self.expr != 1.0:
            extra.append(f"抑揚 {self.expr:g}")
        if self.mood:
            extra.append("気持ちで変わる")
        return out + ("・" + "・".join(extra) if extra else "")


def catalog() -> Dict[str, Any]:
    """画面に渡すカタログ(ダウンロードの状態は tts.py が足す)。"""
    tr = traits().get("voices", {})
    voices = []
    for v in VOICES.values():
        d = asdict(v)
        d["desc"] = describe(v)
        d["label"] = label(v.id)
        d["traits"] = tr.get(v.id)
        voices.append(d)
    packs = []
    for p in PACKS.values():
        packs.append({"id": p.id, "engine": p.engine, "label": p.label, "desc": p.desc, "size": p.size,
                      "license": p.license, "license_url": p.license_url, "credit": p.credit,
                      "note": p.note, "count": sum(1 for v in VOICES.values() if v.pack == p.id)})
    return {"packs": packs, "voices": voices,
            "accents": [{"id": a, "label": lab, "members": list(m)} for a, lab, m in ACCENT_GROUPS],
            "ranges": {k: list(v) for k, v in RANGES.items()}, "steps": STEPS,
            "defaults": VoiceSettings().to_dict(), "traits_meta": traits().get("meta", {})}
