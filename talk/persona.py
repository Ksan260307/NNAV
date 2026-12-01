"""ナビのプロフィール・しゃべり方・性格の設定と、ABC モデルによる性格の力学。

性格は ABC モデルの言葉で設定する(画面にはモデルの名前を出さない)。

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

設定まわりの決まり:
  * 選択肢・文字数の上限・プリセットはここで決め、/api/profile/meta で画面に渡す
    (画面とサーバで食い違わないように)
  * 保存は「送られた項目だけ」更新する(Profile.from_dict(data, base=今の設定))
  * 自由記述は制御文字を除き、行頭の "#" を外してプロンプトの見出しに化けないようにする
  * ナビの声(どの声か・混ぜる声・高さ・明るさ・抑揚)も Profile.voice に入れる(voice_catalog.py)。
    PC とスマホで同じ声になり、履歴から戻せる。読み上げの速さ・音量は聞く人の好みなので端末ごと
"""

from __future__ import annotations

import copy
import math
import random
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import hearing
from . import voice_catalog
from .abc_core import CH, NORMAL, RUNAWAY, ZERO, ABCCore, Observation, Params, band, clamp

SCHEMA_VERSION = 2

# ---------------------------------------------------------------------------
# 選択肢: 値 → (画面のラベル, プロンプトに入れる英文)
# ---------------------------------------------------------------------------
CHOICES: Dict[str, Dict[str, Tuple[str, str]]] = {
    "formality": {
        "casual": ("くだけた(親友)", "very casual, like a close friend (contractions, slang is OK)"),
        "friendly": ("フレンドリー", "friendly and natural, everyday spoken English"),
        "polite": ("ていねい(先生)", "polite and gentle, like a kind tutor"),
    },
    "talkative": {
        "short": ("少なめ", "Keep replies on the short side."),
        "normal": ("ふつう", ""),
        "chatty": ("おしゃべり", "You are talkative: feel free to add a little more of your own thoughts."),
    },
    "english_level": {
        "auto": ("自動(あなたに合わせる)", ""),
        "easier": ("やさしめ", "Use noticeably easier words and shorter sentences than the operator's level."),
        "harder": ("少し難しめ", "Use slightly richer vocabulary and expressions than the operator's level "
                              "to stretch them."),
    },
    "relationship": {
        "friend": ("友だち", "You and the operator are friends of the same age."),
        "buddy": ("相棒", "You are the operator's trusty partner: you face things together as a team."),
        "sibling": ("きょうだい", "You act like the operator's younger sibling: open, curious and a little cheeky."),
        "tutor": ("先生と生徒", "You are like a kind private tutor who also enjoys chatting."),
        "coworker": ("同僚", "You talk like a friendly coworker: relaxed but considerate."),
    },
    "humor": {
        "none": ("まじめ", "Keep a sincere tone; avoid jokes."),
        "some": ("ほどよく", "A light joke now and then is welcome."),
        "lots": ("たっぷり", "You love humor: playful remarks and light jokes are part of your style "
                            "(keep them kind and easy to understand)."),
    },
    "questions": {
        "few": ("少なめ", "Ask questions only sometimes; often just react and share your own thoughts."),
        "normal": ("ふつう", ""),
        "many": ("多め", "You are very curious: usually end with an easy question about the operator."),
    },
    "praise": {
        "low": ("控えめ", "Praise sparingly and only when it is really earned."),
        "normal": ("ふつう", ""),
        "high": ("たくさん", "Be generous with encouragement: notice and praise the operator's efforts often."),
    },
    "correction": {
        "off": ("直さない", "Do not correct the operator's English in your replies at all, not even by "
                         "rephrasing; just keep the conversation flowing."),
        "recast": ("さりげなく言い直す", ""),
        "explicit": ("はっきり教える", "When the operator makes a clear mistake, after replying add one short, "
                                  "friendly tip about it (one sentence, at most one tip per reply). This "
                                  "overrides the rule about not explaining mistakes."),
    },
    "japanese": {
        "never": ("使わない", ""),
        "stuck": ("困ったときだけ", "If the operator seems stuck or says they do not understand, you may add a "
                                "very short Japanese hint in parentheses, then continue in English."),
        "sometimes": ("ときどき", "You may occasionally add a short Japanese gloss in parentheses after a "
                                "difficult word or phrase."),
    },
    "user_goal": {
        "": ("特になし", ""),
        "daily": ("日常会話", "everyday conversation"),
        "travel": ("旅行", "travel abroad"),
        "business": ("仕事", "work and business situations"),
        "exam": ("試験", "an English exam (speaking test)"),
        "hobby": ("趣味・好きなこと", "enjoying hobbies and media in English"),
    },
    "user_level": {
        "auto": ("自動(会話から推定)", ""),
        "A1": ("A1 はじめて", ""), "A2": ("A2 初級", ""), "B1": ("B1 中級", ""),
        "B2": ("B2 中上級", ""), "C1": ("C1 上級", ""), "C2": ("C2 ネイティブ並み", ""),
    },
}
DEFAULT_CHOICE = {"formality": "friendly", "talkative": "normal", "english_level": "auto",
                  "relationship": "friend", "humor": "some", "questions": "normal",
                  "praise": "normal", "correction": "recast", "japanese": "never",
                  "user_goal": "", "user_level": "auto"}
# 互換のため(以前の名前)
FORMALITY = {k: v[1] for k, v in CHOICES["formality"].items()}
TALKATIVE = {k: v[1] for k, v in CHOICES["talkative"].items()}
LEVEL = {k: v[1] for k, v in CHOICES["english_level"].items()}

# 文字数の上限(画面の maxlength もここから)
LIMITS: Dict[str, int] = {
    "name": 40, "name_reading": 40, "profile": 2000, "catchphrases": 300,
    "speaking_notes": 2000, "likes": 300, "dislikes": 300, "topics_like": 300,
    "topics_avoid": 300, "notes": 2000, "user_name": 40, "user_nickname": 40,
    "user_name_reading": 40, "user_about": 1000, "vocab_text": 4000,
}
NAME_FIELDS = ("name", "name_reading", "user_name", "user_nickname", "user_name_reading")
TEXT_FIELDS = ("profile", "catchphrases", "speaking_notes", "likes", "dislikes", "topics_like",
               "topics_avoid", "user_about")
MAX_CATCHPHRASES = 8
PROMPT_WARN_CHARS = 4000          # 設定から作る指示がこれより長いと、画面で注意を出す
C_TYPES = ("C1", "C2", "C3", "C4")
NUM_RANGES = {"a": (0, 2), "b": (0, 2), "c": (0, 2), "volatility": (0, 2), "social": (1, 2),
              "b_inner": (0, 1)}

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_NAME_BAD = re.compile(r"[<>{}\[\]\"#\\/|`*_=~^$@]")


def clean_text(s: Any, limit: int) -> str:
    """自由記述を整える: 制御文字を除き、行頭の # を外し、空行を詰める。"""
    s = _CTRL.sub("", str(s or "").replace("\r\n", "\n").replace("\r", "\n"))
    lines = [re.sub(r"^\s*#+\s*", "", ln).strip() for ln in s.split("\n")]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return out[:limit].strip()


def clean_name(s: Any, limit: int = 40) -> str:
    """名前を整える: 1 行・記号なし・前後の句読点なし。"""
    s = _NAME_BAD.sub("", _CTRL.sub("", str(s or "")))
    s = " ".join(s.split()).strip(" .,;:!?、。・-'")
    return s[:limit].strip()


def clean_catchphrases(s: Any) -> str:
    """口癖: カンマ・読点・改行で区切り、重複を除いて最大 8 個。"""
    out: List[str] = []
    for part in re.split(r"[,、\n]", clean_text(s, 2000)):
        part = part.strip()[:60].strip()
        if part and part.lower() not in (x.lower() for x in out):
            out.append(part)
    return ", ".join(out[:MAX_CATCHPHRASES])[:LIMITS["catchphrases"]]


def has_non_ascii_letters(s: str) -> bool:
    return any(ord(ch) > 0x2FF for ch in s)


def _num(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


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
    name_reading: str = ""         # 読み上げで使う綴り(例: Navi → Nah-vee)
    profile: str = ""              # 年齢設定・生い立ち・好きなもの など自由記述
    formality: str = "friendly"    # casual / friendly / polite
    talkative: str = "normal"      # short / normal / chatty
    english_level: str = "auto"    # auto / easier / harder
    relationship: str = "friend"   # friend / buddy / sibling / tutor / coworker
    humor: str = "some"            # none / some / lots
    questions: str = "normal"      # few / normal / many
    praise: str = "normal"         # low / normal / high
    correction: str = "recast"     # off / recast / explicit
    japanese: str = "never"        # never / stuck / sometimes
    catchphrases: str = ""         # 口癖(カンマ区切り)
    speaking_notes: str = ""       # しゃべり方の自由記述
    likes: str = ""                # ナビの好きなもの
    dislikes: str = ""             # ナビの苦手なもの
    topics_like: str = ""          # 話したい話題
    topics_avoid: str = ""         # 避けたい話題
    abc_enabled: bool = True       # ABC モデルで内面を動かす
    personality: Personality = field(default_factory=Personality)
    # あなた(操作する人)について
    user_name: str = ""            # あなたの名前(会話で聞き取った名前より優先)
    user_nickname: str = ""        # ナビが呼ぶ名前(空なら user_name)
    user_name_reading: str = ""    # 読み上げで使う綴り(例: Kyohei → Kyo-hey)
    user_about: str = ""           # 仕事・趣味など
    user_goal: str = ""            # daily / travel / business / exam / hobby
    user_level: str = "auto"       # auto / A1..C2(推定より優先)
    vocab: List[Dict[str, Any]] = field(default_factory=list)   # 聞き取りの辞書 (hearing.py)
    voice: voice_catalog.VoiceSettings = field(default_factory=voice_catalog.VoiceSettings)  # ナビの声
    version: int = SCHEMA_VERSION
    rev: int = 0                   # 保存のたびに増える(別の画面との上書き事故を防ぐ)

    # ------------------------------------------------------------------
    @classmethod
    def from_dict(cls, d: Dict[str, Any], base: Optional["Profile"] = None) -> "Profile":
        """画面・ファイルから来た値を検証して取り込む。base があれば、来なかった項目は base のまま。"""
        p = copy.deepcopy(base) if base is not None else cls()
        if not isinstance(d, dict):
            return p
        for k in NAME_FIELDS:
            if isinstance(d.get(k), str):
                setattr(p, k, clean_name(d[k], LIMITS[k]))
        for k in TEXT_FIELDS:
            if isinstance(d.get(k), str):
                setattr(p, k, clean_catchphrases(d[k]) if k == "catchphrases"
                        else clean_text(d[k], LIMITS[k]))
        for k, opts in CHOICES.items():
            if k in d:
                v = d[k]
                setattr(p, k, v if isinstance(v, str) and v in opts else DEFAULT_CHOICE[k])
        if isinstance(d.get("abc_enabled"), bool):
            p.abc_enabled = d["abc_enabled"]
        if isinstance(d.get("vocab_text"), str):          # 設定画面から(1 行 1 語のテキスト)
            p.vocab = _keep_learned(hearing.parse_text(d["vocab_text"][:LIMITS["vocab_text"]]),
                                    p.vocab)
        elif isinstance(d.get("vocab"), list):
            p.vocab = hearing.normalize(d["vocab"])
        if isinstance(d.get("voice"), dict):
            p.voice = voice_catalog.VoiceSettings.from_dict(d["voice"], base=p.voice)
        if isinstance(d.get("rev"), int) and base is None:
            p.rev = max(0, d["rev"])
        raw = d.get("personality")
        if isinstance(raw, dict):
            q = p.personality
            for k, (lo, hi) in NUM_RANGES.items():
                if k in raw:
                    x = _num(raw[k])
                    if x is not None:
                        setattr(q, k, round(clamp(x, lo, hi), 2))
            cw = raw.get("c_weights")
            if isinstance(cw, list) and len(cw) == 4:
                ws = [_num(x) for x in cw]
                if all(w is not None for w in ws):
                    ws = [max(0.0, w) for w in ws]      # type: ignore[type-var]
                    s = sum(ws)
                    q.c_weights = [round(x / s, 3) for x in ws] if s > 0 else [0.25] * 4
            if isinstance(raw.get("subtype_mod"), bool):
                q.subtype_mod = raw["subtype_mod"]
            if isinstance(raw.get("notes"), str):
                q.notes = clean_text(raw["notes"], LIMITS["notes"])
        p.version = SCHEMA_VERSION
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
    @property
    def call_name(self) -> str:
        """ナビが呼ぶ名前(呼び方 → 名前)。"""
        return self.user_nickname or self.user_name

    def hint_words(self, navi_name: str = "") -> List[str]:
        """聞き取りのヒント(Whisper の initial_prompt・候補の選び直し)。"""
        words = hearing.hint_words(self.vocab, self.user_name)
        for w in (self.user_nickname, navi_name or self.name):
            if w and w.lower() not in (x.lower() for x in words):
                words.insert(1 if words else 0, w)
        return words[:40]

    def readings(self, navi_name: str = "") -> List[List[str]]:
        """読み上げの言い換え [[書き方, 読み方]]。"""
        out = []
        for word, say in ((navi_name or self.name, self.name_reading),
                          (self.user_name, self.user_name_reading),
                          (self.user_nickname, self.user_name_reading if not self.user_name else "")):
            if word and say and word.lower() != say.lower():
                out.append([word, say])
        return out

    def style_prompt(self) -> str:
        c = lambda k: CHOICES[k][getattr(self, k)][1]          # noqa: E731
        lines = ["# Your profile and way of speaking (set by the operator; where these settings "
                 "conflict with the general rules above, follow these settings)"]
        if self.profile:
            lines.append("Profile: " + self.profile)
        lines.append("Relationship: " + c("relationship"))
        lines.append("Tone: " + c("formality") + ".")
        for k in ("talkative", "english_level", "humor", "questions", "praise", "correction",
                  "japanese"):
            if c(k):
                lines.append(c(k))
        if self.catchphrases:
            lines.append("Catchphrases you like to use now and then (not every reply): "
                         + self.catchphrases)
        if self.speaking_notes:
            lines.append("Speaking style notes: " + self.speaking_notes)
        if self.likes:
            lines.append("Things you like: " + self.likes)
        if self.dislikes:
            lines.append("Things you are not fond of: " + self.dislikes)
        if self.topics_like:
            lines.append("Topics the operator would like to talk about: " + self.topics_like)
        if self.topics_avoid:
            lines.append("Topics to avoid (never bring these up; if the operator raises one, "
                         "respond briefly and gently move on): " + self.topics_avoid)
        q = self.personality
        lines.append("Base personality: " + describe_base(q) + ".")
        if q.notes:
            lines.append("Personality notes: " + q.notes)

        about = []
        if self.call_name:
            about.append(f"Call the operator \"{self.call_name}\".")
        if self.user_about:
            about.append("About the operator (from the operator; this takes priority over "
                         "what you remember): " + self.user_about)
        if self.user_goal:
            about.append("The operator is learning English mainly for "
                         + CHOICES["user_goal"][self.user_goal][1] + "; when natural, steer "
                         "toward situations and expressions useful for that.")
        if self.user_level != "auto":
            about.append(f"The operator says their English level is about {self.user_level} "
                         "(CEFR); use this rather than your own estimate.")
        if about:
            lines.append("\n# About the operator")
            lines.extend(about)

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


    def character_prompt(self) -> str:
        """ほかのアプリで話すとき(キャラクター API)の性格・話し方。あなた(操作する人)のことは入れない。"""
        def c(k: str) -> str:
            return (CHOICES[k][getattr(self, k)][1].replace("the operator", "the other person")
                    .replace("spoken English", "speech"))

        lines = ["# Your profile and way of speaking (set by your operator)"]
        if self.profile:
            lines.append("Profile: " + self.profile)
        lines.append("Tone: " + c("formality") + ".")
        for k in ("talkative", "humor", "questions", "praise"):
            if c(k):
                lines.append(c(k))
        if self.catchphrases:
            lines.append("Catchphrases you like to use now and then (not every reply): " + self.catchphrases)
        if self.speaking_notes:
            lines.append("Speaking style notes: " + self.speaking_notes)
        if self.likes:
            lines.append("Things you like: " + self.likes)
        if self.dislikes:
            lines.append("Things you are not fond of: " + self.dislikes)
        if self.topics_avoid:
            lines.append("Topics to avoid (never bring these up; if someone raises one, respond briefly "
                         "and gently move on): " + self.topics_avoid)
        q = self.personality
        lines.append("Base personality: " + describe_base(q).replace("the operator", "the other person") + ".")
        if q.notes:
            lines.append("Personality notes: " + q.notes)
        return "\n".join(lines)


def _keep_learned(new: List[Dict[str, Any]], old: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """テキストで書き直した辞書でも、ナビが自動で覚えた語の印は残す。"""
    learned = {e["word"].lower(): {h.lower() for h in e.get("heard", [])}
               for e in old if e.get("learned")}
    for e in new:
        prev = learned.get(e["word"].lower())
        if prev is not None and {h.lower() for h in e["heard"]} <= prev:
            e["learned"] = True
    return new


# ---------------------------------------------------------------------------
# プリセット(画面とテストで共有)
# ---------------------------------------------------------------------------
PRESETS: List[Dict[str, Any]] = [
    {"id": "buddy", "label": "元気な相棒", "desc": "ノリがよく、楽しいことにまっすぐ。気分の浮き沈みも大きめ。",
     "p": {"a": 1.7, "b": 0.6, "b_inner": 0.5, "c": 0.7, "volatility": 1.2, "social": 1.0,
           "c_weights": [0.2, 0.3, 0.2, 0.3]},
     "s": {"formality": "casual", "relationship": "buddy", "humor": "lots", "questions": "normal",
           "praise": "high"}},
    {"id": "teacher", "label": "まじめな先生", "desc": "きっちり丁寧。間違いははっきり教えてくれる。",
     "p": {"a": 0.9, "b": 1.4, "b_inner": 0.8, "c": 1.1, "volatility": 0.5, "social": 1.0,
           "c_weights": [0.5, 0.3, 0.1, 0.1]},
     "s": {"formality": "polite", "relationship": "tutor", "humor": "none", "questions": "normal",
           "praise": "normal", "correction": "explicit"}},
    {"id": "observer", "label": "物知りな観察者", "desc": "一歩引いて物事の仕組みを考えるのが好き。落ち着いている。",
     "p": {"a": 1.0, "b": 0.8, "b_inner": 0.5, "c": 1.6, "volatility": 0.6, "social": 1.0,
           "c_weights": [0.7, 0.1, 0.1, 0.1]},
     "s": {"formality": "friendly", "relationship": "friend", "humor": "some", "questions": "normal",
           "praise": "normal"}},
    {"id": "carer", "label": "気配り屋", "desc": "あなたがどう感じているかをいつも気にかける。少し繊細。",
     "p": {"a": 1.2, "b": 1.2, "b_inner": 0.2, "c": 1.1, "volatility": 1.0, "social": 1.6,
           "c_weights": [0.1, 0.2, 0.2, 0.5]},
     "s": {"formality": "friendly", "relationship": "friend", "humor": "some", "questions": "many",
           "praise": "high"}},
    {"id": "mypace", "label": "マイペース", "desc": "細かいことは気にしない。いつも安定していておおらか。",
     "p": {"a": 1.1, "b": 0.3, "b_inner": 0.5, "c": 0.6, "volatility": 0.3, "social": 1.0,
           "c_weights": [0.25, 0.25, 0.25, 0.25]},
     "s": {"formality": "casual", "relationship": "friend", "humor": "some", "questions": "few",
           "praise": "normal"}},
    {"id": "listener", "label": "やさしい聞き役", "desc": "あなたの話をじっくり聞いて、たくさん質問してくれる。",
     "p": {"a": 1.0, "b": 0.7, "b_inner": 0.4, "c": 1.0, "volatility": 0.5, "social": 1.2,
           "c_weights": [0.1, 0.3, 0.2, 0.4]},
     "s": {"formality": "friendly", "relationship": "friend", "humor": "some", "questions": "many",
           "praise": "high", "japanese": "stuck"}},
    {"id": "joker", "label": "ツッコミ役", "desc": "冗談好きで反応が速い。ちょっと生意気な弟・妹のよう。",
     "p": {"a": 1.8, "b": 0.5, "b_inner": 0.5, "c": 0.9, "volatility": 1.4, "social": 1.0,
           "c_weights": [0.2, 0.4, 0.2, 0.2]},
     "s": {"formality": "casual", "relationship": "sibling", "humor": "lots", "questions": "normal",
           "praise": "normal"}},
    {"id": "cool", "label": "クールな相棒", "desc": "口数は少なめで落ち着いている。でも頼れる。",
     "p": {"a": 0.6, "b": 1.0, "b_inner": 0.7, "c": 1.3, "volatility": 0.3, "social": 1.0,
           "c_weights": [0.4, 0.3, 0.2, 0.1]},
     "s": {"formality": "casual", "relationship": "buddy", "humor": "some", "questions": "few",
           "praise": "low", "talkative": "short"}},
    {"id": "coach", "label": "熱血コーチ", "desc": "目標に向けて励ましてくれる。上達にはこだわる。",
     "p": {"a": 1.5, "b": 1.5, "b_inner": 0.6, "c": 0.9, "volatility": 0.9, "social": 1.0,
           "c_weights": [0.3, 0.4, 0.1, 0.2]},
     "s": {"formality": "friendly", "relationship": "tutor", "humor": "some", "questions": "many",
           "praise": "high", "correction": "explicit"}},
]
PERSONALITY_KEYS = ("a", "b", "b_inner", "c", "volatility", "social")
STYLE_KEYS = ("formality", "relationship", "humor", "questions", "praise", "correction",
              "japanese", "talkative")


def preset_by_id(pid: str) -> Optional[Dict[str, Any]]:
    return next((x for x in PRESETS if x["id"] == pid), None)


def match_preset(p: Profile) -> str:
    """いまの性格がどのプリセットと同じか(なければ "")。性格の数値だけで判定する。"""
    q = p.personality
    for pr in PRESETS:
        v = pr["p"]
        if all(abs(getattr(q, k) - v[k]) < 0.051 for k in PERSONALITY_KEYS) and all(
                abs(a - b) < 0.051 for a, b in zip(q.c_weights, v["c_weights"])):
            return pr["id"]
    return ""


def random_personality(rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """「おまかせ」: 極端すぎない範囲でランダムな性格。"""
    r = rng or random.Random()
    pick = lambda lo, hi: round(r.uniform(lo, hi), 1)        # noqa: E731
    ws = [r.uniform(0.1, 1.0) for _ in range(4)]
    s = sum(ws)
    return {"a": pick(0.5, 1.8), "b": pick(0.3, 1.6), "b_inner": pick(0.2, 0.8),
            "c": pick(0.5, 1.6), "volatility": pick(0.3, 1.4), "social": pick(1.0, 1.6),
            "c_weights": [round(w / s, 2) for w in ws]}


# ---------------------------------------------------------------------------
# 変更点の要約(履歴・日記・画面の知らせ)
# ---------------------------------------------------------------------------
LABELS_JA = {
    "name": "ナビの名前", "name_reading": "ナビの名前の読み方", "profile": "プロフィール",
    "formality": "口調", "talkative": "話す量", "english_level": "英語の難しさ",
    "relationship": "関係", "humor": "ユーモア", "questions": "質問の多さ", "praise": "ほめ方",
    "correction": "間違いの直し方", "japanese": "日本語の手助け", "catchphrases": "口癖",
    "speaking_notes": "しゃべり方のメモ", "likes": "好きなもの", "dislikes": "苦手なもの",
    "topics_like": "話したい話題", "topics_avoid": "避けたい話題",
    "abc_enabled": "気持ちの揺れ動き", "user_name": "あなたの名前", "user_nickname": "呼び方",
    "user_name_reading": "あなたの名前の読み方", "user_about": "あなたについて",
    "user_goal": "英語の目的", "user_level": "英語のレベル", "vocab": "聞き取りの辞書",
    "a": "ノリ", "b": "こだわり", "b_inner": "こだわりの向き", "c": "冷静さ",
    "volatility": "揺れやすさ", "social": "人の反応への敏感さ", "c_weights": "冷静さの比率",
    "subtype_mod": "揺れ方の癖", "notes": "性格のメモ", "voice": "ナビの声",
}


def diff(old: Profile, new: Profile) -> List[Dict[str, Any]]:
    """変わった項目 [{key, label, before, after}]。"""
    a, b = old.to_dict(), new.to_dict()
    out = []
    for k in LABELS_JA:
        if k in NUM_RANGES or k in ("c_weights", "subtype_mod", "notes"):
            x, y = a["personality"][k], b["personality"][k]
        else:
            x, y = a.get(k), b.get(k)
        if x != y:
            out.append({"key": k, "label": LABELS_JA[k], "before": x, "after": y})
    return out


def diff_text(changes: List[Dict[str, Any]]) -> str:
    """変更点を 1 行の日本語に(例: ノリ 1.3→1.7、口調 フレンドリー→くだけた)。"""
    parts = []
    for ch in changes[:6]:
        k, x, y = ch["key"], ch["before"], ch["after"]
        if k in NUM_RANGES:
            parts.append(f"{ch['label']} {x}→{y}")
        elif k == "voice":
            a = voice_catalog.VoiceSettings.from_dict(x if isinstance(x, dict) else {})
            b = voice_catalog.VoiceSettings.from_dict(y if isinstance(y, dict) else {})
            parts.append(f"{ch['label']} {a.summary()}→{b.summary()}" if a.id != b.id or a.mix != b.mix
                         else f"{ch['label']}の調整({b.summary()})")
        elif k in CHOICES:
            parts.append(f"{ch['label']} {CHOICES[k][x][0] if x in CHOICES[k] else x}"
                         f"→{CHOICES[k][y][0] if y in CHOICES[k] else y}")
        elif isinstance(y, bool):
            parts.append(f"{ch['label']} {'オン' if y else 'オフ'}")
        else:
            parts.append(ch["label"])
    if len(changes) > 6:
        parts.append(f"ほか {len(changes) - 6} 項目")
    return "、".join(parts)


def change_size(old: Profile, new: Profile) -> float:
    """性格の数値がどれだけ変わったか(大きいときは気持ちのリセットをすすめる)。"""
    a, b = old.personality, new.personality
    return round(sum(abs(getattr(a, k) - getattr(b, k)) for k in PERSONALITY_KEYS), 2)


def meta() -> Dict[str, Any]:
    """設定画面が使う選択肢・上限・プリセット。"""
    return {
        "choices": {k: [{"value": v, "label": lab[0]} for v, lab in opts.items()]
                    for k, opts in CHOICES.items()},
        "limits": LIMITS,
        "presets": [{"id": x["id"], "label": x["label"], "desc": x["desc"], "p": x["p"],
                     "s": x["s"]} for x in PRESETS],
        "defaults": Profile().to_dict(),
        "prompt_warn_chars": PROMPT_WARN_CHARS,
        "max_catchphrases": MAX_CATCHPHRASES,
        "voice": {"ranges": {k: list(v) for k, v in voice_catalog.RANGES.items()},
                  "steps": voice_catalog.STEPS},
    }


# ---------------------------------------------------------------------------
# 性格(基準値)の言語化
# ---------------------------------------------------------------------------
def _main_c(q: Personality) -> str:
    return C_TYPES[max(range(4), key=lambda i: q.c_weights[i])] if q.c_weights else "C1"


def describe_base(q: Personality) -> str:
    parts = []
    parts.append({"Low": "calm and reserved rather than impulsive",
                  "Mid": "naturally curious and easy-going",
                  "High": "spontaneous, playful and openly enthusiastic"}[band(q.a)])
    b = band(q.b)
    if b != "Low":
        who = ("holds yourself to your own ideals" if q.b_inner >= 0.6 else
               "cares a lot about how the operator feels about you" if q.b_inner <= 0.4 else
               "likes to get things right and also cares what the operator thinks")
        parts.append(("fairly conscientious and " if b == "Mid" else "a perfectionist who ") + who)
    else:
        parts.append("relaxed about doing things perfectly")
    c = band(q.c)
    if c != "Low":
        parts.append({
            "C1": "you like to step back and see the big picture",
            "C2": "you like to keep the conversation organized and on track",
            "C3": "you are quite self-aware and notice your own feelings",
            "C4": "you are mindful of what people usually think or do",
        }[_main_c(q)] + (" (strongly)" if c == "High" else ""))
    else:
        parts.append("you live in the moment rather than stepping back to analyze")
    if q.volatility >= 1.4:
        parts.append("your mood shifts easily with the conversation")
    elif q.volatility <= 0.4:
        parts.append("your mood is very steady")
    else:
        parts.append("your mood moves a little with the conversation")
    if q.social >= 1.6:
        parts.append("you are sensitive to criticism")
    elif q.social >= 1.3:
        parts.append("criticism stings you a bit")
    return "; ".join(parts)


def describe_base_ja(q: Personality) -> str:
    """設定画面・成長画面に出す、ふだんの性格の日本語の説明。"""
    s = [{"Low": "落ち着いていて控えめ", "Mid": "好奇心があってのんびり",
          "High": "ノリがよく、楽しいことに全力"}[band(q.a)]]
    b = band(q.b)
    if b == "Low":
        s.append("細かいことは気にしないおおらかさ")
    else:
        who = ("自分の理想に厳しい" if q.b_inner >= 0.6 else
               "あなたにどう思われるかを気にする" if q.b_inner <= 0.4 else "きちんとしたい")
        s.append(("少し" if b == "Mid" else "とても") + who + "ところ")
    c = band(q.c)
    if c == "Low":
        s.append("その場の会話に夢中になるタイプ")
    else:
        s.append({"C1": "物事の仕組みを", "C2": "話の流れを", "C3": "自分の気持ちを",
                  "C4": "相手との関係を"}[_main_c(q)]
                 + ("いつも一歩引いて考える" if c == "High" else "ときどき冷静に考える"))
    v = ("気分がころころ変わる" if q.volatility >= 1.4 else
         "気分がとても安定している" if q.volatility <= 0.4 else "会話で気分が少し動く")
    s.append(v)
    if q.social >= 1.6:
        s.append("否定されると落ち込みやすい")
    elif q.social >= 1.3:
        s.append("否定されると少し気にする")
    return "。".join([s[0] + "で、" + s[1] + "がある", s[2], s[3]] + s[4:]) + "。"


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
