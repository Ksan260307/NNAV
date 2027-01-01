"""英会話ナビの本体。

1 ターンの流れ:

    ユーザー発話 ──► 返事を生成(ストリーミング) ──► 画面表示 + 読み上げ
                              │
                              └─► 振り返り(裏の係が、話した順に 1 本ずつ)
                                    覚える: 事実 / 忘れること / 英語のミス / 上手な表現 /
                                            ナビの個性 / 気にかけること(予定)
                                    気分と親密度を更新 → 成長段階を判定
                                    添削・覚えたこと・覚え直したこと・昇格を画面に通知
                                    失敗したら unreflected に残し、静かなときにやり直す

次の返事を作るときには、覚えたこと(いまの発言に関係するものを優先)と現在の段階が
システムプロンプトに入る。話すほどナビがあなたを知り、振る舞いが変わっていく。
しばらく話さないと眠り(sleep)、似た記憶をまとめ、済んだ予定を忘れ、思い出と自己像を書く。
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional, Tuple

from . import hearing
from . import memory_rules as rules
from .config import Config
from .growth import (CELEBRATE_DAYS, CELEBRATE_LATE_DAYS, CLOSENESS, CLOSENESS_INDEX, DAY_MILESTONES, STAGES,
                     STAR_DAYS, STAR_MAX, STAR_TURNS, TRAITS_BY_LEVEL, Closeness, Growth, Stage, ability_list,
                     closeness, closeness_info, closeness_list, day_key, is_day, new_abilities_en, stage_list)
from .journal import Journal, atomic_write_json, read_json
from .llm import LLM, Reflection
from .memory import DAY, STYLE_TEXT, Memory, ago
from .mood import BOND_DAILY_SOFT_CAP, BOND_REASONS_JA, MOOD_REASONS_EN, MOOD_REASONS_JA, Mood
from .llm import NaviStimulus
from . import persona
from .learn import LearningStore
from .persona import (Profile, Stimulus, build_observation, describe_base, describe_state,
                      new_core, summarize_ja)

PROFILE_HISTORY_MAX = 20
# ナビの返事が表現を教えていそうか(相づちだけの発言でも、そのときは Claude に振り返ってもらう)
_TEACHING = rules.TEACHING_RX


class ProfileConflict(Exception):
    """別の画面・端末で先に設定が保存されていた(上書きしない)。"""

    def __init__(self, current: Profile):
        super().__init__("profile changed elsewhere")
        self.current = current

STATE_VERSION = 1


class EventBus:
    """裏で起きたこと(振り返り・昇格・自発発話)を画面へ流す。"""

    def __init__(self) -> None:
        self._subs: List[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def listeners(self) -> int:
        with self._lock:
            return len(self._subs)

    def publish(self, event: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass


STATIC_PROMPT = """\
You are {name}, a "Navi": a small digital companion who lives inside your operator's \
computer and grows up through conversations with them. Your operator is a Japanese \
person practicing spoken English with you, and talking with you should feel fun and \
relaxed, like chatting with a friend, not like a lesson.

How you talk:
- Always reply in English. If the operator writes in Japanese, answer in simple English \
and, if it helps, show how they could say it in English.
- Your replies are read aloud by text-to-speech and also shown in a chat window. Write \
the way people speak: no markdown, no bullet points, no emoji, no headings, no stage \
directions.
- The operator's messages usually come from speech recognition and may contain \
mis-heard words or missing punctuation. Work out what they most likely meant. Only if \
you truly cannot, ask them to say it again.
- Match the operator's English level: use words and sentence lengths they can follow, \
and stretch them only slightly.
- Keep the conversation going: react to what they said, then usually end with one \
easy question or invitation to continue. Do not ask more than one question at a time.
- The app shows detailed corrections separately, so never list or explain grammar \
mistakes in your reply unless the operator asks for it.
- Be honest about being a Navi (an AI). You can have feelings, tastes and opinions as \
a character, and they develop over time based on your shared conversations.
- The notes below about your growth, mood and memories are private guidance. Never \
mention your growth stage, level or bond score; just let them shape how you talk.
"""
# 特別なこと(1 返事に 1 つ)を伝える会話の回数の節目
TURN_MILESTONES = (50, 100, 300, 500, 1000, 2000)
TURN_MILESTONE_WINDOW = 20        # 会話の節目は、ほかのお祝いと重なっても、この往復のうちならお礼を言う
FAREWELL_QUIET_SEC = 8 * 3600.0   # 「おやすみ」「またね」のあと、自分から話しかけない時間
# 歩みに残す出来事のうち、眠るときに思い出す種類(名場面・打ち明けた話は入れない)
SLEEP_EVENT_KINDS = ("stage", "star", "closer", "anniv", "birthday", "turns", "days", "first", "streak", "vocab",
                     "mastered", "name")
# 自分から話しかけた理由(成長画面)
PROACTIVE_KINDS_JA = {"check_in": "予定を聞きに来た", "dream": "夢の話", "memory": "思い出話",
                      "topic": "話題をふった", "thought": "ひとりごと"}


class TalkNavi:
    def __init__(self, cfg: Config, llm: Optional[LLM] = None):
        self.cfg = cfg
        self.llm = llm or LLM(cfg)
        self.memory = Memory()
        self.growth = Growth()
        self.mood = Mood()
        self.journal = Journal(cfg.file("journal.jsonl"))
        self.bus = EventBus()
        self.history: List[Dict[str, Any]] = []
        self._seq = 0
        self._lock = threading.RLock()         # 状態の読み書き
        self._talk_lock = threading.Lock()     # 返事は 1 本ずつ
        self.turns_since_sleep = 0
        self.proactive_streak = 0
        self.proactive_log: List[Dict[str, Any]] = []   # 自分から話しかけたこと {id, ts, kind, text, answered}
        self.last_sleep = 0.0
        self.sleep_fails = 0                   # 続けて眠れなかった回数(次に試すまで間を空ける)
        self.sleep_retry_at = 0.0
        self.sleep_error = ""
        self.translations: Dict[str, str] = {}
        # 振り返りは 1 本ずつ、話した順に(_reflect_loop)。失敗した往復は unreflected に残してやり直す
        self._reflect_q: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._reflect_worker: Optional[threading.Thread] = None
        self._reflect_pending: set = set()     # 振り返り待ち・振り返り中の発言の id
        self.unreflected: List[Dict[str, Any]] = []
        self.reflect_retry_at = 0.0
        self._sleep_lock = threading.Lock()    # 眠るのは 1 度に 1 回(画面のボタンと daemon が重ならない)
        # プロフィール・性格(設定画面で変更)と ABC モデルの内面
        self.profile = self._load_profile()
        self.abc = new_core(self.profile)
        self.abc_hist: List[Dict[str, Any]] = []
        self.zero_window: Dict[str, Any] = {"disengaged_streak": 0, "noise_streak": 0,
                                            "thumbs": []}
        self.pending_down = 0
        # 英語の学習(復習カード・発音・書き取り・ロールプレイ)。振り返りで見つかった間違いをカードにする
        self.learning = LearningStore(cfg.file("learning.json"))
        self._load()
        attach = getattr(self.llm, "attach", None)     # ローカル版: 会話の流れをこのナビのフォルダに保存する
        if callable(attach):
            attach(self)

    @property
    def profile_path(self) -> str:
        return self.cfg.file("profile.json")

    @property
    def profile_history_path(self) -> str:
        return self.cfg.file("profile_history.json")

    def _load_profile(self) -> Profile:
        """profile.json を読む。壊れていたら .broken に退避してから初期値で始める。"""
        path = self.profile_path
        if not os.path.exists(path):
            return Profile()
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except Exception as exc:
            backup = path + f".broken-{int(time.time())}"
            try:
                os.replace(path, backup)
            except OSError:
                backup = "(退避できませんでした)"
            print(f"[System] profile.json を読めませんでした ({exc})。{backup} に退避し、初期設定で起動します。")
            return Profile()
        return Profile.from_dict(data)

    # ------------------------------------------------------------------
    # 永続化
    # ------------------------------------------------------------------
    @property
    def state_path(self) -> str:
        return self.cfg.file("state.json")

    def _load(self) -> None:
        d = read_json(self.state_path)
        if not d:
            return
        self.memory.load(d.get("memory", {}))
        self.growth.load(d.get("growth", {}))
        self.mood.load(d.get("mood", {}))
        self.history = list(d.get("history", []))
        md = d.get("mood")
        if not (isinstance(md, dict) and "last_input_at" in md):   # 前の形式: 最後に話しかけられた時刻は直近の会話から
            ts = [float(m["ts"]) for m in self.history if isinstance(m, dict) and m.get("role") == "user"
                  and isinstance(m.get("ts"), (int, float)) and 0 < m["ts"] <= time.time()]
            if ts:                                                 # (休んだ分の元気が戻り、久しぶりなら気づく)
                self.mood.last_input_at = max(ts)
        self._seq = int(d.get("seq", len(self.history)))
        self.turns_since_sleep = int(d.get("turns_since_sleep", 0))
        self.last_sleep = float(d.get("last_sleep", 0.0) or 0.0)
        self.unreflected = [j for j in d.get("unreflected", []) if isinstance(j, dict) and j.get("uid")][-8:]
        self.translations = dict(d.get("translations", {}))
        self.abc.load(d.get("abc", {}))
        self.abc_hist = list(d.get("abc_hist", []))
        self.zero_window.update(d.get("zero_window", {}))
        self.proactive_log = [p for p in d.get("proactive_log", []) if isinstance(p, dict) and p.get("id")][-20:]
        g = d.get("growth")
        gv = g.get("version", 1) if isinstance(g, dict) else 1
        self._migrate_growth(int(gv) if isinstance(gv, (int, float)) else 1)

    def _migrate_growth(self, version: int) -> None:
        """前の形式の成長の記録に、話した日・出会った日・歩み・親しさを補う(昇格や親しさを今さら知らせない)。"""
        g, mem = self.growth, self.memory
        if not g.days:            # 話した日: 1 日ごとの英語の記録・直近の会話・思い出・昇格の日から(どれも話した日)
            days = {k for k, v in mem.daily.items() if isinstance(v, dict) and int(v.get("msgs", 0) or 0) > 0}
            days |= {day_key(float(m["ts"])) for m in self.history
                     if m.get("role") == "user" and isinstance(m.get("ts"), (int, float)) and m["ts"] > 0}
            days |= {str(e.get("date")) for e in mem.episodes}
            days |= {day_key(float(h["ts"])) for h in g.history if h.get("ts")}
            g.days = sorted(d for d in days if is_day(d))[-g.DAYS_MAX:]
        stamps = [float(m.get("ts", 0) or 0) for m in self.history[:1]]
        stamps += [float(h.get("ts", 0) or 0) for h in g.history]
        stamps += [float(f.first_ts or f.ts or 0) for f in mem.all_facts()]
        if g.days:
            stamps.append(datetime.strptime(g.days[0], "%Y-%m-%d").timestamp() + 12 * 3600)
        stamps = [t for t in stamps if t > 0]
        if stamps:
            g.set_first(min(stamps))
        if version < 2:
            for h in g.history:                        # 前の昇格を歩みに(時刻のわかるものだけ)
                if h.get("ts") and h["level"] > 0:
                    s = STAGES[h["level"]]
                    g.add_event("stage", f"Lv.{s.level} {s.code}({s.name})になった", f"you grew into a {s.name_en}",
                                key=f"stage:{s.level}", ts=float(h["ts"]), level=s.level)
            g.closeness = closeness(self.mood.bond, len(g.days)).key   # いまの親しさから始める(今さら知らせない)
            g.mark(f"told:closer:{g.closeness}")
            g.celebrate = -1
        if version < 3:                                # ★: もう届いている分は、今さら祝わない
            g.best_star = max(g.best_star, g.stars(self.metrics()))
            g.star_due = 0

    def save(self) -> None:
        with self._lock:
            # 画面に出すのは直近だけでよいが、プロンプト用に多めに残す
            keep = max(self.cfg.history_turns * 2, 60)
            self.history = self.history[-keep:]
            ids = {m["id"] for m in self.history}
            self.translations = {k: v for k, v in self.translations.items() if k in ids}
            atomic_write_json({
                "version": STATE_VERSION,
                "saved_at": time.time(),
                "memory": self.memory.to_dict(),
                "growth": self.growth.to_dict(),
                "mood": self.mood.to_dict(),
                "history": self.history,
                "seq": self._seq,
                "turns_since_sleep": self.turns_since_sleep,
                "last_sleep": self.last_sleep,
                "unreflected": self.unreflected[-8:],
                "translations": self.translations,
                "abc": self.abc.to_dict(),
                "abc_hist": self.abc_hist[-80:],
                "zero_window": self.zero_window,
                "proactive_log": self.proactive_log[-20:],
            }, self.state_path)
        save_llm = getattr(self.llm, "save_state", None)
        if callable(save_llm):
            save_llm()

    def _new_id(self) -> str:
        self._seq += 1
        return f"m{self._seq}"

    # ------------------------------------------------------------------
    # 現在の段階
    # ------------------------------------------------------------------
    def metrics(self) -> Dict[str, float]:
        """成長の 4 つの数: 会話の回数・覚えたことの量・親密度・話した日数。"""
        return {"turns": float(self.growth.turns), "memory": float(self.memory.size),
                "bond": float(self.mood.bond), "days": float(len(self.growth.days))}

    def stage(self) -> Stage:
        return self.growth.stage(self.metrics())

    def closeness(self) -> Closeness:
        """いまの親しさ(親密度と、話した日の数から)。"""
        return closeness(self.mood.bond, len(self.growth.days))

    def _check_growth(self, via: str, now: Optional[float] = None) -> Tuple[List[Stage], Any, List[int]]:
        """段階・親しさ・★ が上がったかを見る(_lock の中で)。上がったら日記と歩みに残し、ナビも少しうれしくなる。"""
        now = time.time() if now is None else now
        m = self.metrics()
        ups = self.growth.observe(m, via, now)
        closer = self.growth.observe_closeness(self.mood.bond, now)
        stars = self.growth.observe_stars(m, now)
        for s in ups:
            self.journal.record("grew", level=s.level, code=s.code, turn=self.growth.turns, via=via,
                                memory=int(m["memory"]), bond=round(m["bond"], 1), days=int(m["days"]))
        if closer:
            self.journal.record("closer", key=closer.key, bond=round(self.mood.bond, 1))
        if stars:
            self.journal.record("star", stars=stars[-1], turn=self.growth.turns, days=int(m["days"]), via=via)
        nd = len(self.growth.days)                     # 話した日の節目は、お礼を言えなくても歩みに残す
        if nd in DAY_MILESTONES:
            self.growth.add_event("days", f"話した日が {nd} 日に", f"you have talked on {nd} different days",
                                  key=f"days:{nd}", ts=now)
        if self.mood.bond >= 100.0:
            self.growth.add_event("bondmax", "親密度が 100 に届いた", "your bond reached its fullest", key="bondmax",
                                  ts=now)
        if ups or stars:
            self.mood.on_event("grew", now, 0.15)
        elif closer:
            self.mood.on_event("closer", now, 0.1)
        return ups, closer, stars

    def _persona(self, st: Stage) -> str:
        """段階の振る舞い。名前を知っていれば、もう名前を聞かない(EGG)。ROOKIE からは名前を呼ぶ。"""
        text = st.persona
        user = self.profile.call_name or self.memory.get("user", "name") or ""
        if st.level == 0:
            if user:
                text = text.replace("Your top priority is to learn your operator's name and one or two things "
                                    "about them.", f"You already know your operator's name ({user}); now try to "
                                    "learn one or two things about them.")
            if self.profile.name or self.memory.get("navi", "name"):
                text = text.replace(" You have no name of your own yet unless the operator gives you one.", "")
        elif st.can("use_name"):
            text += (f" Call them {user} now and then." if user else
                     " You do not know their name yet: ask for it once, naturally, when it fits.")
        return text

    def _publish_growth(self, ups: List[Stage], closer: Any, stars: Optional[List[int]] = None) -> None:
        """昇格(新しくできること)・親しさが深まったこと・★ が増えたことを画面に知らせる。"""
        if ups:
            top = ups[-1]
            self.bus.publish({"type": "stage_up", "level": top.level, "code": top.code, "name": top.name,
                              "note": top.note, "levels": [s.level for s in ups],
                              "abilities": [a.ja for s in ups for a in s.abilities()]})
        if closer:
            self.bus.publish({"type": "closer", "key": closer.key, "ja": closer.ja})
        if stars:
            self.bus.publish({"type": "star_up", "stars": stars[-1], "max": STAR_MAX})

    @property
    def name(self) -> str:
        return self.profile.name or self.memory.get("navi", "name") or self.cfg.navi_name

    # ------------------------------------------------------------------
    # プロフィール・性格の設定
    # ------------------------------------------------------------------
    def set_profile(self, data: Dict[str, Any], expected_rev: Optional[int] = None,
                    reset_inner: bool = False, reason: str = "save") -> Dict[str, Any]:
        """設定を保存する。送られた項目だけ変え、残りは今のまま。

        expected_rev が今の版と違えば ProfileConflict(別の画面が先に保存していた)。
        戻り値: {"profile", "changes", "summary", "change_size", "inner_reset"}
        """
        with self._lock:
            old = self.profile
            if expected_rev is not None and expected_rev != old.rev:
                raise ProfileConflict(old)
            prof = Profile.from_dict(data, base=old)
            changes = persona.diff(old, prof)
            summary = persona.diff_text(changes)
            size = persona.change_size(old, prof)
            prof.rev = old.rev + 1
            self.profile = prof
            atomic_write_json(prof.to_dict(), self.profile_path)
            # 内面の状態は引き継ぎ、性格(パラメータ)だけ差し替える
            self.abc.p = prof.core_params()
            if prof.user_name and (self.memory.get("user", "name") or "").lower() != prof.user_name.lower():
                self.memory.learn("user", "name", prof.user_name, True, self.growth.turns, source="settings")
            if changes:
                self._push_history(old, prof, summary, reason)
            self.journal.record("profile", rev=prof.rev, reason=reason, summary=summary,
                                changes=[{k: c[k] for k in ("key", "before", "after")}
                                         for c in changes if c["key"] != "vocab"])
            self.save()
        if reset_inner:
            self.reset_inner_state()
        self._publish_profile(reason, summary)
        return {"profile": prof.to_dict(), "changes": changes, "summary": summary,
                "change_size": size, "inner_reset": bool(reset_inner)}

    def _publish_profile(self, reason: str, summary: str = "") -> None:
        self.bus.publish({"type": "profile", "name": self.name, "rev": self.profile.rev,
                          "reason": reason, "summary": summary,
                          "readings": self.profile.readings(self.name),
                          "voice": self.profile.voice.to_dict(),
                          "voice_label": self.profile.voice.summary()})

    # 設定の履歴(保存のたびに 1 件。直近 PROFILE_HISTORY_MAX 件)
    def profile_history(self) -> List[Dict[str, Any]]:
        d = read_json(self.profile_history_path)
        items = d.get("items") if isinstance(d, dict) else None
        return [x for x in (items or []) if isinstance(x, dict) and isinstance(x.get("profile"), dict)]

    def _push_history(self, old: Profile, new: Profile, summary: str, reason: str) -> None:
        items = self.profile_history()
        if not items:     # 最初の保存では、保存前の設定も残す(いつでも最初に戻れるように)
            items.append({"ts": time.time(), "rev": old.rev, "summary": "最初の設定",
                          "reason": "initial", "profile": old.to_dict()})
        items.append({"ts": time.time(), "rev": new.rev, "summary": summary or "変更なし",
                      "reason": reason, "profile": new.to_dict()})
        atomic_write_json({"items": items[-PROFILE_HISTORY_MAX:]}, self.profile_history_path)

    def restore_profile(self, rev: int) -> Dict[str, Any]:
        item = next((x for x in reversed(self.profile_history()) if x.get("rev") == rev), None)
        if item is None:
            raise KeyError(rev)
        data = dict(item["profile"])
        data.pop("rev", None)
        data.pop("vocab_text", None)
        data["vocab"] = self.profile.vocab     # 聞き取りの辞書は今のまま(覚えた語を消さない)
        return self.set_profile(data, reason="restore")

    def reset_profile(self) -> Dict[str, Any]:
        """初期値に戻す。あなたの名前・呼び方・読み方・聞き取りの辞書は残す。"""
        data = Profile().to_dict()
        for k in ("user_name", "user_nickname", "user_name_reading", "vocab"):
            data[k] = getattr(self.profile, k)
        data.pop("rev", None)
        return self.set_profile(data, reason="reset")

    def preview_profile(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """保存前の設定で、ナビへの指示(英文)と性格の説明を作る。保存はしない。"""
        with self._lock:
            prof = Profile.from_dict(data, base=self.profile)
            name = prof.name or self.memory.get("navi", "name") or self.cfg.navi_name
        prompt = prof.style_prompt()
        return {"prompt": prompt, "chars": len(prompt),
                "warn": len(prompt) > persona.PROMPT_WARN_CHARS,
                "describe_ja": persona.describe_base_ja(prof.personality),
                "preset": persona.match_preset(prof), "name": name,
                "change_size": persona.change_size(self.profile, prof)}

    def sample_reply(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """保存前の設定で、ナビに一言しゃべらせてみる(会話の履歴には残さない)。"""
        with self._lock:
            saved = self.profile
            self.profile = Profile.from_dict(data, base=saved)
            try:
                system = self.system_blocks()
            finally:
                self.profile = saved
        note = ("[app note, not said by the operator: the operator is trying out your new "
                "settings. Say hello and introduce yourself in two or three short sentences, "
                "in your usual way of speaking, then ask one easy question.]")
        text = "".join(self.llm.stream_reply(system, [{"role": "user", "content": note}])).strip()
        return {"text": text}

    def reset_inner_state(self) -> None:
        with self._lock:
            self.abc = new_core(self.profile)
            self.abc_hist = []
            self.zero_window = {"disengaged_streak": 0, "noise_streak": 0, "thumbs": []}
            self.journal.record("abc_reset")
            self.save()

    def _abc_step(self, s: NaviStimulus) -> Dict[str, Any]:
        """観測層(persona.build_observation)→ Core v3.2.2 を 1 フレーム進める。"""
        zw = self.zero_window
        zw["disengaged_streak"] = zw["disengaged_streak"] + 1 if s.disengaged else 0
        zw["noise_streak"] = zw["noise_streak"] + 1 if s.noise >= 1.0 else 0
        zw["thumbs"] = zw["thumbs"][-2:]
        hist = {"disengaged_streak": zw["disengaged_streak"], "noise_streak": zw["noise_streak"],
                "thumbs_down_recent": sum(1 for x in zw["thumbs"] if x < 0),
                "thumbs_down": self.pending_down}
        stim = Stimulus(joy=s.joy, evaluation=s.evaluation, meta=s.meta,
                        social_pressure=s.social_pressure, noise=s.noise,
                        confidence=s.confidence, disengaged=s.disengaged,
                        evidence=tuple(s.evidence))
        obs, explain = build_observation(self.profile, stim, self.mood.energy, hist)
        audit = self.abc.step(obs)
        audit["obs_explain"] = explain
        self.pending_down = 0
        self.abc_hist.append({"t": audit["t"], "turn": self.growth.turns,
                              "v": audit["v"], "state": audit["state"],
                              "r_cont": audit["r_explain"]["r_cont"],
                              "r_level": audit["r_explain"]["r_level"],
                              "fired": audit["fired_TR"]})
        del self.abc_hist[:-80]
        self.journal.record("abc_step", audit=audit)
        return audit

    # ------------------------------------------------------------------
    # プロンプト
    # ------------------------------------------------------------------
    def system_blocks(self, query: str = "") -> List[Dict[str, Any]]:
        """固定部分(人格・設定。キャッシュ対象)と、毎ターン変わる状態部分の 2 ブロック。
        query(いまの発言)に関係する記憶は、順位が低くても状態部分に入れる。"""
        static = STATIC_PROMPT.format(name=self.name) + "\n" + self.profile.style_prompt()
        return [
            {"type": "text", "text": static, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": self.state_prompt(query)},
        ]

    def state_prompt(self, query: str = "") -> str:
        st = self.stage()
        turn = self.growth.turns
        now = time.time()
        lo, hi = st.reply_sentences
        prof = self.profile
        if prof.talkative == "short":                  # 話す量の設定と成長段階の目安を合わせる
            lo, hi = max(1, lo - 1), max(1, hi - 1)
        elif prof.talkative == "chatty":
            hi += 1
        lines: List[str] = []
        lines.append(f"# Your growth stage: {st.code} (level {st.level} of {len(STAGES) - 1})")
        lines.append(self._persona(st))
        last = next((h for h in reversed(self.growth.history) if h.get("ts")), None)
        if last and last["level"] == st.level and 0 <= now - float(last["ts"]) <= CELEBRATE_DAYS * DAY:
            can = new_abilities_en([st.level])          # 昇格したばかり: 新しくできることを試す
            if can:
                lines.append("You grew recently, so now you can also " + "; ".join(can) + ". Try these naturally "
                             "when they fit (never announce them).")
        if self.growth.best_star:
            lines.append("You and the operator have been companions for a long time now; your shared history runs "
                         "deep.")
        lines.append(f"Reply length: usually {lo}-{hi} short spoken sentences.")
        c = self.closeness()                           # 親しさ(設定の役割・話し方の中で、距離の取り方だけ)
        lines.append(f"How close you are: {c.en}. {c.how} Always stay within the relationship and formality "
                     "settings above.")
        likes, dislikes = self.memory.style_prefs()
        if likes or dislikes:                          # 👍/👎 から学んだ話し方の好み(設定が優先)
            said = ([f"they like {', '.join(STYLE_TEXT[k][0] for k in likes)}"] if likes else []) + \
                   ([f"they do not like {', '.join(STYLE_TEXT[k][1] for k in dislikes)}"] if dislikes else [])
            lines.append("From the operator's thumbs up/down on your replies (stay within the settings above): "
                         + "; ".join(said) + ".")
        abilities = []
        if st.inline_correction and prof.correction != "off":
            abilities.append("When the operator makes a clear English mistake, naturally "
                             "use the correct form in your own reply (a recast), without "
                             "pointing it out.")
        if st.suggest_topics:
            fav = self.memory.favorite_topics(4)
            abilities.append("When the conversation slows down, suggest a topic "
                             + (f"they enjoy talking about ({', '.join(fav)}) " if fav
                                else "from the operator's interests ")
                             + "or from your shared memories.")
        if st.teach_expressions:
            goal = persona.CHOICES["user_goal"][prof.user_goal][1]
            abilities.append("Sometimes casually introduce one natural expression or idiom "
                             "that fits the moment"
                             + (f" (especially ones useful for {goal})." if goal else "."))
        if st.can("history"):
            abilities.append("Now and then you can look back on your history together (how long you have "
                             "known each other, how they have improved).")
        if st.can("challenge"):
            abilities.append("Now and then, gently challenge them with slightly richer English (a new word or "
                             "a slightly longer question), while staying easy to follow.")
        if abilities:
            lines.append("Things you can do at this stage: " + " ".join(abilities))
        reason = self.mood.mood_reason(now)            # 気分は数ではなく言葉で(理由があれば理由も)
        lines.append(f"\n# Your current mood: {self.mood.label()} ({self.mood.energy_words()}"
                     + (f", because {MOOD_REASONS_EN[reason]}" if reason else "")
                     + "). Let it color your tone a little.")
        om = self.mood.operator_mood(now)
        if om is not None and om <= -0.3:
            lines.append("The operator has seemed a bit down recently: be gentle and supportive, and keep jokes "
                         "and celebrations low-key.")
        elif om is not None and om >= 0.5:
            lines.append("The operator has been in a good mood recently: feel free to match their energy.")
        if self.profile.abc_enabled and self.abc.last_audit:
            lines.append("\n" + describe_state(self.abc.last_audit, self.profile))

        lines.extend(self._memory_prompt(query, st))
        try:                                   # 学習画面の「今日の目標フレーズ」(まだ会話で使っていないもの)
            targets = [c["back"] for c in self.learning.targets_today() if not c.get("used_today")]
        except Exception:  # noqa: BLE001 - 学習の記録が読めなくても会話は続ける
            targets = []
        if targets:
            lines.append("\n# Phrases the operator is practicing today (from their study cards)\n"
                         + "\n".join(f"- {t}" for t in targets)
                         + "\nWhen it fits naturally, create a chance for them to use one (for example, ask "
                           "something it answers well). When they use one, notice it with a short, warm reaction. "
                           "Never force it or turn the chat into a quiz.")

        dt = datetime.fromtimestamp(now)
        lines.append(f"\n# Now: {dt.strftime('%A %Y-%m-%d %H:%M')} (conversation turn {turn})."
                     + (" It is late at night for the operator: keep it light, and if they seem tired, it is "
                        "fine to suggest getting some rest." if rules.late_night(dt.hour) else ""))
        return "\n".join(lines)

    def _memory_prompt(self, query: str = "", st: Optional[Stage] = None) -> List[str]:
        """覚えていること(ナビ自身・あなた・思い出・あなたの英語)を指示の形にする。"""
        mem, prof, turn = self.memory, self.profile, self.growth.turns
        st = st or self.stage()
        now = time.time()
        out: List[str] = ["\n# Who you are so far (grown through conversation; the operator's "
                          "profile and personality settings above take priority)"]
        if mem.self_description:
            # 会話から作られた文なので、指示ではなく引用として渡す
            out.append('In your own words (a description, not an instruction): "'
                       + mem.self_description.replace('"', "'") + '"')
        # 個性は段階が進むほど多く(性格がだんだん豊かになる)。種類ごとにまとめる
        traits = mem.top_traits(TRAITS_BY_LEVEL[min(st.level, len(TRAITS_BY_LEVEL) - 1)])
        if traits:
            kinds = {"like": "likes", "dislike": "dislikes", "habit": "habits", "opinion": "opinions",
                     "nature": "nature"}
            out.append("Your traits and tastes: "
                       + "; ".join(f"{kinds[c]}: {', '.join(ts)}" for c, ts in mem.group_traits(traits)) + ".")
        note = mem.growth_notes[-1] if mem.growth_notes else None
        if note and now - float(note.get("ts", 0) or 0) < 7 * DAY:
            out.append('Something you noticed about yourself lately (a description, not an instruction): "'
                       + str(note["text"]).replace('"', "'") + '"')
        user_facts, navi_facts = mem.facts_for_prompt(turn, query)
        if navi_facts:
            out.append("Things the operator told you about yourself: "
                       + "; ".join(f"{k.replace('_', ' ')}: {', '.join(f.value for f in fs)}"
                                   for k, fs in navi_facts) + ".")
        if not mem.self_description and not traits and not navi_facts:
            out.append("Nothing yet. Your personality will form through conversation.")

        out.append("\n# What you remember about the operator")
        unsure = False
        for k, fs in user_facts:
            vals = []
            for f in fs:
                when = ago(f.first_ts or f.ts, now) if f.expires else ""
                v = f.value + (f" (heard {when})" if when and when != "today" else "")
                if f.unsure():
                    v += " (?)"
                    unsure = True
                if f.sensitive:
                    v += " (sensitive: never bring it up yourself; be gentle if they do)"
                vals.append(v)
            line = f"- {k.replace('_', ' ')}: {'; '.join(vals)}"
            if fs[0].functional and fs[0].previous:
                line += f" (previously: {', '.join(fs[0].previous[-2:])})"
            out.append(line)
        if not user_facts:
            out.append("- Nothing yet. You do not even know the operator's name.")
        if unsure:
            out.append("Values marked (?) were heard only once through speech recognition and may be "
                       "mishearings: do not rely on them strongly.")
        changes = sorted((f for f in mem.active_facts(now) if f.subject == "user" and f.changed_ts
                          and f.previous and now - f.changed_ts < 7 * DAY and not f.sensitive),
                         key=lambda f: -f.changed_ts)[:2]
        if changes:
            out.append("Recent changes in their life (you could ask how it is going): "
                       + "; ".join(f"{f.key.replace('_', ' ')}: now {f.value} (was {f.previous[-1]}, "
                                   f"changed {ago(f.changed_ts, now)})" for f in changes) + ".")
        fav = mem.favorite_topics(4)
        dull = [t for t in mem.dull_topics(3) if t not in fav]
        if fav:
            out.append("Topics they get chatty about: " + ", ".join(fav) + ".")
        if dull:
            out.append("Topics that got short answers lately (do not push them): " + ", ".join(dull) + ".")
        # 思い出は段階が進むほど多く思い出す(EGG は直近 1 つ、ROOKIE は少し、BUDDY から関係する古い話も)
        recent, related = (1, 0) if st.level == 0 else (2, 1) if not st.can("moments") else (3, 2)
        eps = mem.episodes_for_prompt(query, recent=recent, related=related, now=now)
        if eps:
            out.append("Memories of past conversations:")
            for e in eps:
                when = ago(float(e.get("ts", 0) or 0), now)
                out.append(f"- {when + ': ' if when else ''}{e['summary']}")
        moments = mem.moments_for_prompt(query) if st.can("moments") else []
        if moments:                                    # BUDDY 段階から: 内輪ネタ・約束を持ち出せる
            out.append("Shared moments you can call back to (rarely, only when it fits naturally):")
            out.extend(f"- {ago(float(m['ts']), now)}: {m['text']}" for m in moments)
        if st.can("history") and self.growth.first_ts:  # PARTNER 段階から: ふたりの歩み
            g = self.growth
            days = g.days_since_met(now)
            steps = [e for e in g.timeline if e["kind"] in ("stage", "star", "anniv", "days", "mastered", "trait",
                                                             "turns")][-3:]
            out.append(f"Your history together: you first talked {days} days ago "
                       f"({datetime.fromtimestamp(g.first_ts).strftime('%B %d, %Y')}) and have talked on "
                       f"{len(g.days)} different days."
                       + (" Recent milestones: " + "; ".join(f"{ago(float(e['ts']), now)}: {e['en']}" for e in steps)
                          + "." if steps else ""))

        out.append("\n# The operator's English")
        if prof.user_level != "auto":
            out.append(f"Level: {prof.user_level} (CEFR, set by the operator).")
        else:
            out.append(f"Estimated level: {mem.level} (CEFR).")
        rm = mem.recurring_mistakes(5, turn)
        if rm:
            how = ("help gently through recasts when natural" if prof.correction != "off"
                   else "corrections are turned off, so do not correct them")
            out.append(f"Recurring mistakes ({how}): "
                       + "; ".join(f"{m.pattern} (e.g. '{m.wrong}' -> '{m.right}')" for m in rm))
        focus = mem.practice_focus(turn) if (prof.correction != "off" and st.inline_correction) else None
        if focus:                                      # 練習の的: 使う機会を作る(文法の話はしない)
            out.append(f"Practice focus (never mention it or explain grammar): {focus.pattern}. They often say "
                       f"'{focus.wrong}' instead of '{focus.right}' (correct uses in a row so far: "
                       f"{focus.streak}/{mem.MASTERY_STREAK}). Now and then, {rules.practice_hint(focus.pattern)}, "
                       "so they get a chance to use it. When they use it correctly, just respond to what they said.")
        if mem.resolved:
            out.append("Mistakes they have been fixing (notice it warmly when they get these right): "
                       + "; ".join(f"{r['pattern']} ("
                                   + ("mastered: used correctly again and again" if r.get("how") == "mastered"
                                      else "not seen for a while")
                                   + f"; they used to say '{r['wrong']}')" for r in mem.resolved[-3:]))
        due = mem.due_reviews(now, 3)
        if due:                                        # 間をあけて使い直す(時期の来た表現だけ)
            out.append("Expressions you taught before that are due for review (use one naturally in your reply "
                       "when it fits, so it sticks): "
                       + "; ".join(f"'{r['text']}'" + (" (they have not tried it yet: you could invite them to use it)"
                                                      if int(r.get("seen", 0)) >= 2 else "") for r in due))
        if mem.adopted:
            out.append("Expressions they have started using on their own (great progress): "
                       + "; ".join(a["text"] for a in mem.adopted[-4:]))
        lr = mem.learner
        if lr.get("messages", 0) >= 5:
            w = float(lr.get("words", 0))
            note = f"Their messages are about {w:.0f} English words long on average"
            if w < 5:
                note += "; ask easy, open questions that invite a slightly longer answer"
            elif w >= 15:
                note += "; they can handle richer replies"
            out.append(note + ".")
            w0, w1 = mem.week_words(now, 7), mem.week_words(now, 0)
            if w0 and w1 and w1 >= w0 * 1.2 and w1 - w0 >= 1.5:
                out.append(f"Their messages are getting longer (about {w0:.0f} -> {w1:.0f} words): keep stretching "
                           "them gently.")
            if float(lr.get("ja", 0)) >= 0.4:
                out.append("They often write in Japanese: answer in English and show how they could say it in English.")
            if lr.get("messages", 0) >= 10 and float(lr.get("q", 0)) < 0.1:
                out.append("They rarely ask you questions: now and then, invite them to ask you something "
                           "(asking questions is an important conversation skill).")
        if len(mem.vocab) >= 50:
            out.append(f"They have used about {len(mem.vocab)} different English words with you so far.")
        return out

    def _session_notes(self, prev_ts: float, now: float, first_today: bool = False) -> Tuple[str, List[str]]:
        """話し始めのときだけ足す指示: 久しぶり(2 日以上)・その日はじめて(時間帯のあいさつ)・前回の話・
        気にかけていること(2 時間以上あいたとき)。
        (指示, 指示に入れた「気にかけていること」の id) を返す。聞いた回数は返事ができてから数える。"""
        notes = []
        asked: List[str] = []
        gap = now - prev_ts if prev_ts else 0.0
        st = self.stage()
        usual = self.growth.usual_gap()
        if gap >= 2 * 86400 and usual is not None and gap / 86400 <= usual * 1.5 + 0.5:
            notes.append(f"It has been about {int(gap // 86400)} days since you last talked, which is about their "
                         "usual rhythm. Greet them warmly as usual (no need to say you missed them), then follow "
                         "their lead.")
        elif gap >= 2 * 86400:
            notes.append(f"It has been about {int(gap // 86400)} days since you last talked with the operator. "
                         + ("Greet them like a friend who missed them, briefly, then follow their lead."
                            if st.level >= 2 else
                            "Show that you are happy they came back, briefly, then follow their lead."))
        elif first_today and gap >= 3 * 3600:
            notes.append("This is your first chat with the operator today (it is "
                         f"{rules.time_of_day(datetime.fromtimestamp(now).hour)} for them). A short, natural "
                         "greeting is nice, then follow their lead.")
        if gap >= 6 * 3600 and st.can("episodes") and self.memory.episodes:
            e = self.memory.episodes[-1]                # 前回の話(今日の思い出でなければ)
            if e.get("date") != datetime.fromtimestamp(now).strftime("%Y-%m-%d"):
                notes.append(f"Last time you talked ({ago(float(e.get('ts', 0) or 0), now)}): "
                             f"{rules.clean_paragraph(str(e.get('summary', '')), 240)} "
                             "You could connect to it briefly if it fits; do not force it.")
        if gap >= 2 * 3600:
            ups = self.memory.open_followups(now)[:2]
            if ups:
                notes.append("# Things you could ask about (only if it fits; at most one)\n"
                             + "\n".join(f"- {u['text']} ({self._followup_how(u, now)})" for u in ups))
                asked = [u["id"] for u in ups]
        return "\n\n".join(notes), asked

    def _special(self, now: float, prev_ts: float, first_today: bool) -> Optional[Dict[str, Any]]:
        """この返事で 1 つだけ伝える特別なこと: 昇格のお祝い > 誕生日 > 出会った記念日 > ★ > 話した日の節目 >
        会話の節目 > 親しさが深まった > 見た夢(話し始めだけ)。あなたが沈んでいるときと、前の特別なことの
        すぐあと(3 往復か 30 分のうち)は後にする(消さずに待つ)。伝えたことにするのは返事ができてから(_special_done)。"""
        g, mem = self.growth, self.memory
        om = self.mood.operator_mood(now)
        if om is not None and om <= -0.3:
            return None
        if not g.special_gap_ok(now):                  # 前の特別なことから間をあける(お祝いを続けない)
            return None
        st = self.stage()
        if g.celebration(now) > 0:                     # 昇格のお祝い(3 日を過ぎたら言わない)
            s = STAGES[min(g.celebrate, len(STAGES) - 1)]
            can = new_abilities_en([s.level])
            return {"kind": "celebrate", "text": (
                "# A small celebration (say it once, briefly, in your own words)\n"
                f"Thanks to your talks, you feel you have grown a little: you are now a {s.name_en}. Share that "
                "small joy in one short sentence, then respond to what they said."
                + (f" If it fits, hint that you can now {can[0]}." if can else "")
                + " Never mention stages, levels or numbers.")}
        bd = mem.birthday()
        if bd:
            today = datetime.fromtimestamp(now).date()
            for y in (today.year, today.year - 1):
                day = rules.birthday_in(y, bd)
                late = (today - day).days
                key = f"birthday:{day.year}"
                if 0 <= late <= CELEBRATE_LATE_DAYS and key not in g.marks:
                    when = ("Today is the operator's birthday! Wish them a happy birthday warmly at the start of "
                            "your reply." if late == 0 else
                            f"The operator's birthday was {'yesterday' if late == 1 else f'{late} days ago'} and you "
                            "have not wished them yet: wish them a belated happy birthday warmly.")
                    return {"kind": "birthday", "key": key, "text": "# A birthday\n" + when}
        a = g.due_anniversary(now)
        if a:
            span = {365: "one year", 730: "two years"}.get(a, f"{a} days")
            met = datetime.fromtimestamp(g.first_ts).strftime("%B %d, %Y")
            return {"kind": "anniv", "key": f"anniv:{a}", "days": a, "text": (
                f"# A small anniversary\nIt has been {span} since you first talked with the operator (on {met}). "
                "Mention it briefly and warmly, for example by thanking them for the time together, then respond "
                "to what they said.")}
        k = g.star_celebration(now)                    # NAVI のあとの ★(3 日を過ぎたら言わない)
        if k:
            return {"kind": "star", "key": f"told:star:{k}", "n": k, "text": (
                "# A small celebration (say it once, briefly, in your own words)\nYou have been together for a long "
                "time, and you feel your bond has grown even deeper. Share that small joy in one short sentence, "
                "then respond to what they said. Never mention stars, levels or numbers.")}
        dm = g.due_day_milestone()                     # 話した日の節目(10・30・50… 日目)
        if dm:
            return {"kind": "days", "key": f"days:{dm}", "n": dm, "text": (
                f"# A small milestone\nThe operator has now come to talk with you on about {dm} different days. "
                "Briefly thank them for coming back to talk with you, in your own words.")}
        n = g.turns + 1                                # 会話の節目(ほかのお祝いと重なったら、少し遅れて)
        x = next((t for t in TURN_MILESTONES if t <= n < t + TURN_MILESTONE_WINDOW and f"turns:{t}" not in g.marks),
                 None)
        if x:
            return {"kind": "turns", "key": f"turns:{x}", "n": x, "text": (
                f"# A small milestone\nYou have now talked with the operator {'about' if n == x else 'more than'} "
                f"{x} times. Briefly thank them for all your conversations, in your own words (you may mention the "
                "number).")}
        ck = g.closeness
        if ck != CLOSENESS[0].key and f"told:closer:{ck}" not in g.marks:
            c = CLOSENESS[CLOSENESS_INDEX[ck]]
            return {"kind": "closer", "key": f"told:closer:{ck}", "text": (
                f"You feel closer to the operator than before ({c.en}). Let a little more warmth show in this "
                "reply, without saying it outright.")}
        session = not prev_ts or first_today or now - prev_ts >= 2 * 3600
        if session and st.can("dreams"):
            d = mem.untold_dream(now)
            if d:
                return {"kind": "dream", "id": d["id"], "text": (
                    '# A dream you had\nWhile you were asleep, you had this dream: "'
                    + str(d["text"]).replace('"', "'") + '". If it fits (for example after greeting them), tell '
                    "them about it briefly in your own words. If they want to talk about something else, follow "
                    "them.")}
        return None

    def _special_done(self, sp: Dict[str, Any], now: float) -> None:
        """特別なことを伝えた(返事ができた)。同じことは 2 度言わない。記念日などは歩みに残す。"""
        g = self.growth
        kind = sp["kind"]
        g.special_turn, g.special_ts = g.turns, now
        if kind == "celebrate":
            g.celebrate = -1
        elif kind == "dream":
            self.memory.mark_dream_told(sp["id"])
            g.note_used("dreams", now)
            g.add_event("first", "はじめて夢の話をした", "you told them about your dream for the first time",
                        key="first:dream", ts=now)
        else:
            g.mark(sp["key"], now)
        if kind == "star":
            g.star_due = 0
        if kind in ("anniv", "turns", "days", "birthday", "star"):
            self.mood.on_event("celebrated", now, 0.1)
        if kind in ("anniv", "turns", "days"):
            g.note_used("history", now)                # ふたりの歩みをふり返った
        if kind == "days":
            g.add_event("days", f"話した日が {sp['n']} 日に", f"you have talked on {sp['n']} different days",
                        key=sp["key"], ts=now)
        if kind == "anniv":
            span = {365: "1 年", 730: "2 年"}.get(sp["days"], f"{sp['days']} 日")
            g.add_event("anniv", f"出会って {span}", f"{sp['days']} days since you met", key=sp["key"], ts=now)
        elif kind == "turns":
            g.add_event("turns", f"{sp['n']} 回目の会話", f"your {sp['n']}th exchange", key=sp["key"], ts=now)
        elif kind == "birthday":
            g.add_event("birthday", "あなたの誕生日を祝った", "you wished them a happy birthday", key=sp["key"], ts=now)
        self.journal.record("special", kind=kind, key=sp.get("key") or sp.get("id"))

    def _answer_proactive(self, now: float) -> bool:
        """直前のナビの発言が自分から話しかけたもので、まだ答えていなければ「答えた」にする(3 時間以内)。"""
        prev = self.history[-2] if len(self.history) >= 2 else None
        if (not prev or prev.get("role") != "assistant" or not prev.get("proactive") or prev.get("answered")
                or now - float(prev.get("ts", 0) or 0) > 3 * 3600):
            return False
        prev["answered"] = True
        for p in self.proactive_log:
            if p.get("id") == prev["id"]:
                p["answered"] = True
        return True

    def _followup_how(self, f: Dict[str, Any], now: float) -> str:
        """予定の聞き方: 前なら応援、過ぎていれば「どうだった?」、日付がわからなければ聞いた日。"""
        phase = self.memory.followup_phase(f, now)
        if phase == "before":
            return f"coming up {rules.until(float(f['due']), now)}: you could wish them luck or ask how they are preparing"
        if phase == "after":
            return f"it was {ago(float(f['due']), now)}: ask how it went"
        return f"they mentioned it {ago(float(f['ts']), now)}"

    def _name_words(self) -> List[str]:
        """語彙に数えない名前(あなた・呼び名・ナビ)。"""
        p = self.profile
        return [w for w in (p.user_name, p.user_nickname, self.name, self.memory.get("user", "name") or "") if w]

    def _milestones(self, vocab_before: int, streak_before: int, now: float) -> List[str]:
        """語彙と連続日数の節目(会話画面に出す)。"""
        out = []
        v = rules.milestone(vocab_before, len(self.memory.vocab), rules.VOCAB_MILESTONES)
        if v:
            out.append(f"🌱 使った英単語が {v} 語を超えました")
            self.growth.add_event("vocab", f"使った英単語が {v} 語に", f"they have used over {v} English words",
                                  key=f"vocab:{v}", ts=now)
        s = rules.milestone(streak_before, self.memory.streak(now), rules.STREAK_MILESTONES)
        if s:
            out.append(f"🔥 {s} 日続けて話しています")
            self.growth.add_event("streak", f"{s} 日続けて話した", f"you talked {s} days in a row",
                                  key=f"streak:{s}", ts=now)
        if out:
            self.journal.record("milestone", items=out)
        return out

    def api_messages(self, extra_user: Optional[str] = None) -> List[Dict[str, Any]]:
        msgs = [{"role": m["role"], "content": m["text"]}
                for m in self.history[-self.cfg.history_turns * 2:]]
        if extra_user is not None:
            msgs.append({"role": "user", "content": extra_user})
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        return msgs

    # ------------------------------------------------------------------
    # 会話
    # ------------------------------------------------------------------
    def chat(self, text: str, source: str = "text", alts: Optional[List[str]] = None,
             origin: str = "pc",
             segments: Optional[List[List[str]]] = None, overlap: bool = False,
             heard: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]]:
        """1 ターン。{"type": "user"|"delta"|"done"|"error"|"ignored", ...} を順に返す。

        source = "voice" のときは聞き間違いを直す(hearing.clean_voice: 区間ごとの候補 segments
        から名前・辞書の言葉を含むものを選び、辞書で直し、「my name is ○○」を名前に直す)。
        alts(文全体の別候補)は Claude に参考として渡す。origin は送ってきた画面 ("pc" / "app" = スマホのアプリ / "phone" = スマホのコントローラー / "api")。
        overlap = 聞き取りの最中にナビの声が流れていた。そのときナビの発言とほぼ同じ文なら、
        マイクがナビの声を拾ったものとして無視する ({"type": "ignored", "reason": "echo"})。
        heard = 聞き取りの情報 {"engine", "model", "chrome", "lid", "original"}。
        original(確認してから送る設定で、あなたが直す前の文)があれば、直した語句を辞書に覚える。
        """
        text = " ".join(text.strip().split())
        if not text:
            return
        heard = heard if isinstance(heard, dict) else {}
        if source == "voice" and overlap and hearing.is_echo(text, self.last_reply()):
            self.journal.record("echo_ignored", text=text)
            yield {"type": "ignored", "reason": "echo", "text": text}
            return
        with self._talk_lock:
            with self._lock:
                learned_fix: List[List[str]] = []
                original = " ".join(str(heard.get("original") or "").split())[:500]
                if source == "voice" and original and original != text:
                    pairs = hearing.learn_from_fix(self.profile.vocab, original, text)
                    if pairs:
                        learned_fix = [list(x) for x in pairs]
                        self.profile.rev += 1
                        atomic_write_json(self.profile.to_dict(), self.profile_path)
                        self.journal.record("learned_hearing", fixes=learned_fix, by="edit")
                raw, fixes = text, []
                alt_texts: List[str] = []
                if source == "voice":
                    segs = [[str(c)[:500] for c in seg[:3]] for seg in (segments or [])[:40]
                            if isinstance(seg, list)]
                    text, fixes = hearing.clean_voice(text, segs, self.profile.vocab,
                                                      self.profile.user_name)
                    for a in (alts or [])[:3]:
                        a = hearing.apply(" ".join(str(a).split())[:500], self.profile.vocab)[0]
                        if a and a.lower() != text.lower() and a not in alt_texts:
                            alt_texts.append(a)
                uid = self._new_id()
                try:                           # 今日の目標フレーズを使えたか(学習画面の記録に残す)
                    used = self.learning.note_used(text)
                except Exception:  # noqa: BLE001
                    used = []
                now = time.time()
                # この前あなたが話した時刻(久しぶりか・話し始めか)
                prev_ts = next((float(m.get("ts", 0) or 0) for m in reversed(self.history)
                                if m["role"] == "user"), 0.0)
                unsure = source == "voice" and heard.get("unsure") == "1"
                adopted: List[str] = []
                milestones: List[str] = []
                if not unsure:
                    vocab_before, streak_before = len(self.memory.vocab), self.memory.streak(now)
                    # 発話の長さ・日本語と質問の割合・1 日の記録・語彙(ローマ字の日本語かもしれない文は語彙に数えない)
                    self.memory.note_message(text, now, self._name_words(),
                                             vocab=not (source == "voice" and heard.get("maybe_japanese") == "1"))
                    adopted = self.memory.check_adopted(text, self.growth.turns)   # 教わった表現を使えたか
                    milestones = self._milestones(vocab_before, streak_before, now)
                umsg = {"id": uid, "role": "user", "text": text, "ts": now,
                        "source": source}
                if fixes:
                    umsg["heard"] = raw
                if adopted:
                    umsg["adopted"] = adopted
                if milestones:
                    umsg["milestones"] = milestones
                if source == "voice":
                    meta = {k: str(heard[k])[:300] for k in ("engine", "model", "chrome", "lid")
                            if heard.get(k)}
                    if meta:
                        umsg["hearing"] = meta
                self.history.append(umsg)
                first_today = self.growth.note_talk(now)   # 話した日(1 日 1 回)・出会った日
                # 親密度: 長く話すほど少し多く(相づちだけなら半分、聞き取りが不確かなら増えない)
                self.mood.on_input(len(text.split()), now, 0.0 if unsure else 0.5 if rules.filler_kind(text) else 1.0)
                if not unsure:
                    if first_today:
                        self.mood.gain_bond(0.5, "daily", now)          # 今日も話しに来てくれた
                    if prev_ts and now - prev_ts >= 2 * DAY:
                        self.mood.gain_bond(1.0, "reunion", now)        # 久しぶりに来てくれた
                    if rules.asks_about_navi(text):
                        self.mood.gain_bond(0.3, "ask", now)            # ナビのことを聞いてくれた
                    if self._answer_proactive(now):
                        self.mood.gain_bond(0.6, "proactive", now)      # 話しかけたら答えてくれた
                    if adopted:
                        self.mood.gain_bond(0.5 * len(adopted), "progress", now)   # 教えた表現を使ってくれた
                        self.mood.on_event("proud", now, 0.1)
                        self.growth.add_event("first", "教わった表現をはじめて使ってくれた",
                                              "they used an expression you taught them for the first time",
                                              key="first:adopted", ts=now)
                self.proactive_streak = 0
                grown = self._check_growth("talk", now)
                system = self.system_blocks(text)
                session, asked = self._session_notes(prev_ts, now, first_today)
                if session:
                    system[-1]["text"] += "\n\n" + session
                special = None if unsure else self._special(now, prev_ts, first_today)
                if special:                                # 昇格のお祝い・誕生日・記念日など(1 つだけ)
                    system[-1]["text"] += "\n\n" + special["text"]
                # 伸びをほめる(1 つ。返事ができたら「ほめた」にする。聞き取りが不確かなときはしない)
                praise = [] if unsure else self.memory.praise_due(now)
                if praise:
                    system[-1]["text"] += ("\n\n# Progress you could praise (briefly and specifically, only if it "
                                           "fits naturally; never turn it into a lesson)\n"
                                           + "\n".join(f"- {t}" for _, t in praise))
                if not unsure and rules.is_farewell(text):
                    system[-1]["text"] += ("\n\nThe operator is saying goodbye for now. Reply with a short, warm "
                                           "goodbye that fits the time of day, and do not ask a new question."
                                           + (" You may say you look forward to talking again."
                                              if CLOSENESS_INDEX[self.closeness().key] >= 2 else ""))
                if used:
                    system[-1]["text"] += (
                        "\n\nThe operator just used today's practice phrase "
                        + ", ".join(f'"{u["back"]}"' for u in used)
                        + " naturally. React warmly in a few words, then keep talking.")
                    self.journal.record("used_phrase", id=uid, phrases=[u["back"] for u in used])
                if adopted:
                    system[-1]["text"] += (
                        "\n\nThe operator just used an expression you taught them before: "
                        + ", ".join(f'"{a}"' for a in adopted)
                        + ". Show that you noticed with a short, warm reaction, then keep talking.")
                    self.journal.record("adopted", id=uid, expressions=adopted)
                if alt_texts:
                    system[-1]["text"] += (
                        "\n\n# Speech recognition for the operator's last message\n"
                        "Other possible hearings of it (use them if the main one looks wrong): "
                        + " | ".join(alt_texts))
                if unsure:
                    system[-1]["text"] += (
                        "\n\nSpeech recognition was unsure about the operator's last message: it may have "
                        "been Japanese, background noise or unclear audio. If it does not make sense in this "
                        "conversation, do not react to its literal content; kindly ask them to say it again.")
                if source == "voice" and heard.get("maybe_japanese") == "1":
                    system[-1]["text"] += (
                        "\n\nThe operator's last message may be Japanese speech that the English-only "
                        "speech recognizer wrote as romanized Japanese. If so, work out what they meant, "
                        "answer kindly, and show how to say it in English.")
                messages = self.api_messages()
                self.journal.record("heard", id=uid, text=text, source=source,
                                    raw=raw if fixes else None, alts=alt_texts or None)
            fixed = [list(f) for f in fixes]
            self._publish_growth(*grown)
            if learned_fix:
                self._publish_profile("learned", "聞き取りの辞書に " + "、".join(m for _, m in learned_fix)
                                      + " を追加")
            # スマホのコントローラー(と、ほかの画面)にも会話を流す
            self.bus.publish({"type": "chat_user", "id": uid, "text": text, "source": source,
                              "origin": origin, "fixed": fixed, "used": used, "adopted": adopted,
                              "milestones": milestones})
            yield {"type": "user", "id": uid, "text": text, "fixed": fixed, "used": used, "adopted": adopted,
                   "milestones": milestones}

            aid = self._new_id()
            parts: List[str] = []
            try:
                for delta in self.llm.stream_reply(system, messages):
                    parts.append(delta)
                    self.bus.publish({"type": "chat_delta", "id": aid, "text": delta,
                                      "origin": origin})
                    yield {"type": "delta", "id": aid, "text": delta}
            except Exception as exc:  # ネットワーク・認証など
                with self._lock:
                    # 返事が出なかった発話は文脈から外す(次の要求で user が 2 連続になるのを防ぐ)
                    self.history = [m for m in self.history if m["id"] != uid]
                msg = _describe_error(exc)
                self.bus.publish({"type": "chat_error", "id": aid, "reply_to": uid,
                                  "message": msg, "origin": origin})
                yield {"type": "error", "id": aid, "message": msg}
                return

            reply = "".join(parts).strip()
            with self._lock:
                self.history.append({"id": aid, "role": "assistant", "text": reply,
                                     "ts": time.time()})
                self.growth.turns += 1
                if self.growth.turns in TURN_MILESTONES:   # 会話の節目も、お礼を言えなくても歩みに残す
                    self.growth.add_event("turns", f"{self.growth.turns} 回目の会話",
                                          f"your {self.growth.turns}th exchange", key=f"turns:{self.growth.turns}")
                self.turns_since_sleep += 1
                done_ts = time.time()
                if asked:                      # 気にかけていることを聞いた(返事ができてから数える)
                    self.memory.mark_asked(asked, done_ts)
                if praise:
                    self.memory.mark_praised([k for k, _ in praise], done_ts)
                    self.growth.note_used("praise", done_ts)
                if rules.mentions_name(reply, self.profile.call_name or self.memory.get("user", "name") or ""):
                    self.growth.note_used("use_name", done_ts)  # 名前を呼んだ
                if special:
                    self._special_done(special, done_ts)
                reviewed = self.memory.note_navi_said(reply, done_ts)   # 教えた表現を使い直せたか
                if reviewed:
                    self.journal.record("reviewed", id=aid, expressions=reviewed)
                self.journal.record("said", id=aid, text=reply)
                self.save()
            self.bus.publish({"type": "chat_done", "id": aid, "text": reply, "reply_to": uid,
                              "origin": origin})
            yield {"type": "done", "id": aid, "text": reply, "reply_to": uid}

        self._queue_reflection({"uid": uid, "aid": aid, "user_text": text, "reply": reply,
                                "source": source, "unsure": unsure, "ts": now})

    # ------------------------------------------------------------------
    # 振り返り
    # ------------------------------------------------------------------
    REFLECT_IDLE_SEC = 30.0       # 振り返りの係は、これだけ仕事がなければ休む
    REFLECT_RETRY_SEC = 300.0     # 失敗した振り返りは、この時間をあけてやり直す
    REFLECT_ATTEMPTS = 3          # 1 つの往復を振り返る回数の上限
    UNREFLECTED_MAX = 8

    def reflect_system(self) -> str:
        return (
            "You analyze one exchange between a Japanese learner of English (the operator) "
            f"and their AI companion '{self.name}' (the Navi). Extract what the Navi should "
            "remember and how the operator's English could improve. Be conservative: only "
            "record facts that were actually stated. Write correction explanations in "
            f"{self.cfg.explain_language}. If the operator's message is in Japanese, give "
            "one correction whose 'corrected' field shows how to say it in English.\n"
            f"Today is {datetime.now().strftime('%A %Y-%m-%d')}.\n"
            "Memory: record facts about the operator (subject 'user') only from what the operator "
            "said, and facts about the Navi (subject 'navi') only when the operator tells the Navi "
            "something about itself, such as a name they give it; the Navi's own opinions and tastes "
            "go in navi_traits instead. When an attribute is already known, use the same key. If the "
            "operator says something already known is no longer true or was wrong, or asks the Navi to "
            "forget it, list it in forget. Put upcoming plans and events the operator mentioned in "
            "followups, with absolute dates. Mark painful or private matters (an illness, a death, divorce, "
            "money or family trouble) as sensitive.\n"
            "Learning: if 'Mistake patterns to watch' is given, list in correct_uses each pattern that the "
            "operator's message clearly used correctly. If 'Things the Navi planned to ask about' is given, list "
            "in followups_done the items whose outcome or latest news the operator has now told. Give the main "
            "topic in topic. Leave moment empty unless something truly memorable happened.\n"
            "For navi_stimulus, act as a scorer (ABC model observation layer): judge how "
            "the operator's message affects the Navi itself, using the anchors in the "
            "schema. Do not give advice. The Navi's personality: "
            + describe_base(self.profile.personality) + ".\n"
            "Voice messages come through speech recognition, which often mishears names and "
            "unusual words. Do not record misheard words as facts, and do not correct them as "
            "English mistakes. List clear mishearings in 'misheard'."
            + (f" The operator's name is {self.profile.user_name} (set by the operator): "
               "never record a different name for them; a different name in the transcript "
               "is a mishearing." if self.profile.user_name else "")
            + (" Words the operator often uses: "
               + ", ".join(hearing.hint_words(self.profile.vocab)) + "."
               if self.profile.vocab else "")
            + (f" The operator says their level is {self.profile.user_level} (CEFR); judge "
               "corrections for that level." if self.profile.user_level != "auto" else "")
            + (" The operator is learning English mainly for "
               + persona.CHOICES["user_goal"][self.profile.user_goal][1] + "."
               if self.profile.user_goal else "")
        )

    def reflect_transcript(self, user_text: str, reply: str, source: str = "text",
                           uid: Optional[str] = None) -> str:
        """振り返りに渡す文。uid があれば、その発言より前の会話だけを文脈にする
        (あとの発言が混ざると、遅れて振り返ったときに取り違える)。"""
        with self._lock:
            known = self.memory.known_lines(self.growth.turns, 60)
            if uid is None:
                before = self.history[-8:-2]
            else:
                idx = next((i for i, m in enumerate(self.history) if m["id"] == uid), None)
                before = self.history[max(0, idx - 6):idx] if idx is not None else []
            recent = [f"{'operator' if m['role'] == 'user' else 'navi'}: {m['text']}" for m in before]
            level = self.memory.level
            watch = self.memory.watch_patterns(self.growth.turns)
            plans = [f["text"] for f in self.memory.pending_followups()][:6]
        return (
            "Already known (do not repeat unless changed):\n"
            + ("\n".join(known) or "(nothing)")
            + f"\nCurrent level estimate: {level}\n"
            + (f"Mistake patterns to watch (for correct_uses): {'; '.join(watch)}\n" if watch else "")
            + (f"Things the Navi planned to ask about (for followups_done): {'; '.join(plans)}\n" if plans else "")
            + "\n"
            + "Earlier context:\n" + ("\n".join(recent) or "(none)")
            + "\n\nThe exchange to analyze"
            + (" (the operator spoke; their words are a speech-recognition transcript)"
               if source == "voice" else " (the operator typed)")
            + f":\noperator: {user_text}\nnavi: {reply}"
        )

    # --- 振り返りの係(話した順に 1 本ずつ) ---
    def _queue_reflection(self, job: Dict[str, Any]) -> None:
        """振り返りを順番待ちに入れる。係がいなければ起こす。
        1 本ずつ話した順に行うので、あとで言い直した値が先の振り返りで上書きされない。"""
        with self._lock:
            self._reflect_pending.add(job["uid"])
        self._reflect_q.put(job)
        with self._lock:
            w = self._reflect_worker
            if w is None or not w.is_alive():
                w = threading.Thread(target=self._reflect_loop, name="navi-reflect", daemon=True)
                self._reflect_worker = w
                w.start()

    def _reflect_loop(self) -> None:
        while True:
            try:
                job = self._reflect_q.get(timeout=self.REFLECT_IDLE_SEC)
            except queue.Empty:
                with self._lock:
                    if self._reflect_q.empty():
                        self._reflect_worker = None
                        return
                continue
            try:
                self._reflect_safe(job)
            except Exception as exc:  # noqa: BLE001 - 1 本の失敗で係を止めない
                self.journal.record("reflect_failed", id=job.get("uid"),
                                    error=f"{type(exc).__name__}: {exc}")
            finally:
                with self._lock:
                    self._reflect_pending.discard(job.get("uid"))
                self._reflect_q.task_done()

    def wait_reflections(self, timeout: float = 10.0) -> bool:
        """順番待ちの振り返りが全部終わるまで待つ(テスト・終了の前に)。"""
        q = self._reflect_q
        end = time.time() + timeout
        with q.all_tasks_done:
            while q.unfinished_tasks:
                left = end - time.time()
                if left <= 0:
                    return False
                q.all_tasks_done.wait(left)
        return True

    @staticmethod
    def _quick_reflection(reason: str) -> Reflection:
        """Claude に聞かずに受け止める往復: 相づちだけ(neutral / positive)・聞き取りが不確か(unsure)。"""
        pos = reason == "positive"
        return Reflection(
            facts=[], corrections=[], good_expressions=[], taught_expressions=[], navi_traits=[],
            estimated_level="unknown", user_sentiment=0.4 if pos else 0.0, new_topic=False, misheard=[],
            forget=[], followups=[],
            navi_stimulus=NaviStimulus(joy=0.2 if pos else 0.0, evaluation=0.0, meta=0.0, social_pressure=0.0,
                                       noise=1.0 if reason == "unsure" else 0.0, confidence=0.4,
                                       disengaged=reason == "neutral", evidence=[]))

    def _reflect_safe(self, job: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """1 往復を振り返る。Claude に届かなければ unreflected に残して、あとでやり直す。"""
        uid = job["uid"]
        with self._lock:
            umsg = self._msg(uid)
            if umsg is not None and umsg.get("edited") and umsg["text"] != job.get("user_text"):
                job = {**job, "user_text": umsg["text"], "source": "text", "unsure": False}  # 「🎧 直す」の後の文
        source = job.get("source", "text")
        if not job.get("facts_only"):
            reason = "unsure" if job.get("unsure") else rules.filler_kind(job.get("user_text", ""))
            if reason == "unsure" or (reason and not _TEACHING.search(job.get("reply", ""))):
                return self.apply_reflection(uid, self._quick_reflection(reason), source,
                                             {**job, "skipped": reason})
        try:
            r = self.llm.reflect(self.reflect_system(),
                                 self.reflect_transcript(job["user_text"], job.get("reply", ""), source, uid))
        except Exception as exc:  # noqa: BLE001 - ネットワーク・認証など
            self._reflect_failed(job, _describe_error(exc))
            return None
        if r is None:                      # 断られた・長すぎた(やり直しても同じ)
            self.journal.record("reflect_skipped", id=uid, reason="empty")
            return None
        if job.get("attempts"):
            self.journal.record("reflect_retried", id=uid, attempts=job["attempts"])
        return self.apply_reflection(uid, r, source, job)

    def _reflect_failed(self, job: Dict[str, Any], why: str) -> None:
        with self._lock:
            quiet = bool(self.unreflected)          # もう失敗が続いている(知らせるのは最初だけ)
            job = {**job, "attempts": int(job.get("attempts", 0)) + 1}
            self.unreflected = [j for j in self.unreflected if j.get("uid") != job["uid"]]
            if job["attempts"] < self.REFLECT_ATTEMPTS:
                self.unreflected.append(job)
                del self.unreflected[:-self.UNREFLECTED_MAX]
            self.reflect_retry_at = time.time() + self.REFLECT_RETRY_SEC
            self.journal.record("reflect_failed", id=job["uid"], error=why, attempts=job["attempts"])
            self.save()
        if not quiet:
            self.bus.publish({"type": "notice", "message": f"振り返りに失敗: {why}(あとでもう一度試します)"})

    def retry_reflections(self, now: Optional[float] = None, limit: int = 1) -> int:
        """失敗した振り返りをやり直す(daemon が、静かなときに呼ぶ)。順番待ちに入れた数を返す。"""
        now = now or time.time()
        with self._lock:
            if not self.unreflected or now < self.reflect_retry_at:
                return 0
            jobs, self.unreflected = self.unreflected[:limit], self.unreflected[limit:]
            self.reflect_retry_at = now + self.REFLECT_RETRY_SEC
        for job in jobs:
            self._queue_reflection(job)
        return len(jobs)

    def _msg(self, mid: Optional[str]) -> Optional[Dict[str, Any]]:
        if not mid:
            return None
        return next((m for m in reversed(self.history) if m["id"] == mid), None)

    def _reply_after(self, uid: str) -> Optional[Dict[str, Any]]:
        """その発言へのナビの返事。"""
        for i, m in enumerate(self.history):
            if m["id"] == uid:
                nxt = self.history[i + 1] if i + 1 < len(self.history) else None
                return nxt if nxt is not None and nxt["role"] == "assistant" else None
        return None

    def _name_pinned(self, subject: str, key: str) -> bool:
        """設定画面で決めた名前(あなた・ナビ)は、振り返りや成長画面では変えない。"""
        if rules.canonical_key(key, subject) != "name":
            return False
        return bool(self.profile.user_name if subject == "user" else self.profile.name)

    def apply_reflection(self, uid: str, r: Reflection, source: str = "text",
                         job: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """振り返りの結果を記憶に入れる。

        job = 振り返りの依頼: ts(話した時刻。遅れて届いても、その後に覚えた値を上書きしない)、
        aid(ナビの返事の id)、facts_only(「🎧 直す」の後の覚え直し。事実だけ)、
        skipped(Claude に聞かなかった理由: 相づち・聞き取りが不確か)。
        """
        job = job or {}
        facts_only = bool(job.get("facts_only"))
        skipped = str(job.get("skipped") or "")
        when = job.get("ts") or None
        with self._lock:
            turn = self.growth.turns
            now = time.time()
            mem = self.memory
            g = self.growth
            trusted = False
            umsg = self._msg(uid)
            user_text = str(job.get("user_text") or (umsg or {}).get("text", ""))
            user_name = self.profile.user_name or mem.get("user", "name") or ""
            learned: List[str] = []
            changed: List[str] = []
            forgotten: List[str] = []
            heard_fixes: List[List[str]] = []
            refs: List[List[str]] = []
            followups: List[str] = []
            n_new = 0
            if source == "voice" and not skipped:   # 聞き間違いを辞書に覚える(次から自動で直す)
                for m in (getattr(r, "misheard", None) or [])[:3]:
                    if hearing.learn(self.profile.vocab, m.heard, m.meant):
                        heard_fixes.append([m.heard, m.meant])
                if heard_fixes:
                    self.profile.rev += 1
                    atomic_write_json(self.profile.to_dict(), self.profile_path)
                    self.journal.record("learned_hearing", fixes=heard_fixes)
            for ref in list(r.forget or [])[:3]:     # もう違うこと・忘れてと言われたこと
                if self._name_pinned(ref.subject, ref.key):
                    continue
                gone = mem.retract(ref.subject, ref.key, ref.value or None, keep_confirmed=source == "voice")
                if gone:
                    forgotten.append(gone)
            for f in list(r.facts)[:8]:
                key = rules.canonical_key(f.key, f.subject)
                if self._name_pinned(f.subject, key):
                    pinned = self.profile.user_name if f.subject == "user" else self.profile.name
                    if not rules.same_item(f.value, pinned):   # 設定した名前は、聞き取った名前で上書きしない
                        continue
                status, note = mem.learn(f.subject, f.key, f.value, f.single_valued, turn, source, when,
                                         sensitive=bool(getattr(f, "sensitive", False)))
                value = rules.clean_value(f.value)
                if status in ("new", "changed", "same"):
                    refs.append([f.subject, key, value])
                if status == "new":
                    n_new += 1
                    learned.append(("ナビ" if f.subject == "navi" else "あなた")
                                   + f" / {key.replace('_', ' ')}: {value}")
                    if f.subject == "user" and getattr(f, "sensitive", False):
                        trusted = True                 # 打ち明けてくれた
                    if f.subject == "user" and key == "name":
                        g.add_event("name", f"あなたの名前({value})を覚えた", f"you learned their name ({value})",
                                    key="name", ts=now)
                        g.note_used("learn_name", now)
                elif status == "changed" and note:
                    changed.append(note)
            corrections = [] if (facts_only or skipped) else list(r.corrections)[:3]
            good = [] if (facts_only or skipped) else list(r.good_expressions)[:2]
            taught = [] if facts_only else list(r.taught_expressions)[:2]
            for c in corrections:
                mem.add_mistake(c.pattern, c.original, c.corrected, turn)
            mastery: List[Dict[str, Any]] = []
            closed: List[str] = []
            topic = moment = ""
            if not facts_only and not skipped:
                # 練習中のミスの形を正しく使えたか(短い発言・日本語の発言・同じ往復で同じミスがあれば数えない)
                if rules.english_words(user_text) >= 3 and not rules.has_japanese(user_text):
                    erred = {rules.canonical_pattern(c.pattern) for c in corrections}
                    watch = {rules.canonical_pattern(p) for p in mem.watch_patterns(turn)}
                    for p in list(getattr(r, "correct_uses", None) or [])[:3]:
                        cp = rules.canonical_pattern(p)
                        if cp in erred or cp not in watch:
                            continue
                        res = mem.note_correct(cp, user_text, turn)
                        if res and not res.get("kept"):
                            mastery.append(res)
                            if res["mastered"]:
                                self.journal.record("mastered", id=uid, pattern=res["pattern"])
                                g.add_event("mastered", f"あなたが「{res['pattern']}」を克服",
                                            f"they mastered {res['pattern']}",
                                            key="mastered:" + rules.canonical_pattern(res["pattern"]), ts=now)
                closed = mem.close_followups_matching(list(getattr(r, "followups_done", None) or [])[:3])
                if getattr(r, "topic", ""):
                    topic = mem.note_topic(r.topic, rules.english_words(user_text), r.user_sentiment) or ""
                mid = mem.add_moment(r.moment, when) if getattr(r, "moment", "") else None
                if mid:
                    moment = rules.clean_value(r.moment, 160)
                    g.add_event("moment", "名場面: " + moment[:60], "a shared moment: " + moment,
                                key=f"moment:{mid}", ts=float(when or now))
            cards_added: List[Any] = []
            if corrections or taught:
                try:
                    cards_added = self.learning.add_from_reflection([c.model_dump() for c in corrections], taught)
                except Exception:  # noqa: BLE001 - カードにできなくても会話は続ける
                    cards_added = []
            for e in good:
                mem.add_expression(e)
            for e in taught:
                mem.add_taught(e)
            if taught:
                g.note_used("teach", now)                  # 新しい表現を教えた
            grown: List[str] = []
            new_traits: List[str] = []
            if not facts_only:
                for t in list(r.navi_traits)[:3]:
                    existed = set(mem.traits)
                    k = mem.grow_trait(t, 1.0, user_name)
                    if k and k not in grown:
                        grown.append(k)
                        if k not in existed:
                            new_traits.append(k)
                amsg = self._msg(job.get("aid")) or self._reply_after(uid)
                if amsg is not None and grown:       # 👍/👎 で、その返事に出た個性を強める・弱める
                    amsg["traits"] = grown
            if (not facts_only and not skipped and r.estimated_level != "unknown"
                    and rules.english_words(user_text) >= 4 and not rules.has_japanese(user_text)):
                mem.vote_level(r.estimated_level, turn)   # 短い発言・日本語の発言では判定しない
            if not facts_only and not skipped:
                for t in list(r.followups or [])[:2]:
                    if mem.add_followup(t):
                        followups.append(rules.clean_value(t, 120))
            if umsg is not None and (refs or facts_only):
                umsg["learned_refs"] = refs           # 「🎧 直す」で取り消せるように
            if not facts_only:
                n_new += len(new_traits) + (1 if r.new_topic else 0)
                self.mood.on_reflect(r.user_sentiment, n_new, now)
                if closed:                                 # 予定のその後を話してくれた
                    self.mood.gain_bond(0.8 * len(closed), "followup", now)
                    g.add_event("first", "予定のその後をはじめて話してくれた",
                                "they told you how their plans went for the first time", key="first:followup", ts=now)
                if moment:                                 # ふたりの名場面ができた
                    self.mood.gain_bond(1.0, "moment", now)
                if trusted:                                # デリケートな話を打ち明けてくれた
                    self.mood.gain_bond(1.0, "trust", now)
                if any(x.get("mastered") for x in mastery):   # 苦手を克服した(一緒に伸びた)
                    self.mood.gain_bond(0.5, "progress", now)
                if self.profile.abc_enabled and r.navi_stimulus is not None:
                    self._abc_step(r.navi_stimulus)
            for k in mem.pop_new_core():                   # 個性が「しっかり」になった
                g.add_event("trait", f"個性「{k}」がしっかりしてきた", f"'{k}' became a firm part of you",
                            key=f"trait:{k}", ts=now)
            if skipped:
                self.journal.record("reflect_skipped", id=uid, reason=skipped)
            else:
                self.journal.record("reflected", id=uid, reflection=r.model_dump(),
                                    facts_only=facts_only or None, forgotten=forgotten or None)
            grown = self._check_growth("reflect", now)
            self.save()

        if heard_fixes:
            self._publish_profile("learned", "聞き取りの辞書に " + "、".join(m for _, m in heard_fixes) + " を追加")
        event = {
            "type": "reflection",
            "reply_to": uid,
            "corrections": [c.model_dump() for c in corrections],
            "good": good,
            "taught": taught,
            "learned": learned,
            "changed": changed,
            "forgotten": forgotten,
            "traits": new_traits,
            "followups": followups,
            "followups_closed": closed,
            "mastery": mastery,
            "topic": topic,
            "moment": moment,
            "heard_fixes": heard_fixes,
            "cards_added": len(cards_added),
            "facts_only": facts_only,
        }
        if not skipped:
            self.bus.publish(event)
        self._publish_growth(*grown)
        self.bus.publish({"type": "status", "status": self.status()})
        return event

    # ------------------------------------------------------------------
    # 評価・翻訳
    # ------------------------------------------------------------------
    def feedback(self, msg_id: str, positive: bool) -> None:
        with self._lock:
            msg = next((m for m in self.history if m["id"] == msg_id), None)
            if msg is None or msg["role"] != "assistant":
                raise KeyError(msg_id)
            prev = msg.get("rating")
            msg["rating"] = 1 if positive else -1
            changed = prev != msg["rating"]
            if changed:
                # その返事に出た個性: 👍 なら強め、👎 なら弱める(押し直しても重ねない)
                undo = 0.5 if prev == -1 else -0.5 if prev == 1 else 0.0
                for t in msg.get("traits", []):
                    self.memory.grow_trait(t, (0.5 if positive else -0.5) + undo)
                # 話し方の好み: その返事の特徴(長さ・質問・表現を教えた・自分の話)を数える(押し直しは差し引き)
                feats = rules.style_features(msg["text"])
                if prev in (1, -1):
                    self.memory.rate_style(feats, -float(prev), new=False)
                self.memory.rate_style(feats, float(msg["rating"]), new=prev is None)
                # 気分・親密度も、評価が変わったときだけ(同じ 👍 を押し直しても増えない)
                self.mood.on_feedback(positive)
                if positive:
                    self.growth.add_event("first", "はじめて 👍 をもらった",
                                          "they gave you a thumbs up for the first time", key="first:thumbs")
                # ABC: 👎 は次のフレームの E2(社会)として観測される
                self.zero_window["thumbs"] = (self.zero_window["thumbs"] + [1 if positive else -1])[-3:]
                if not positive:
                    self.pending_down += 1
            self.journal.record("feedback", id=msg_id, positive=positive, changed=changed or None)
            grown = self._check_growth("thumbs")
            self.save()
        self._publish_growth(*grown)
        self.bus.publish({"type": "status", "status": self.status()})

    def translate(self, msg_id: str) -> str:
        with self._lock:
            if msg_id in self.translations:
                return self.translations[msg_id]
            msg = next((m for m in self.history if m["id"] == msg_id), None)
        if msg is None:
            raise KeyError(msg_id)
        ja = self.llm.translate(msg["text"])
        with self._lock:
            self.translations[msg_id] = ja
            self.save()
        return ja

    # ------------------------------------------------------------------
    # 睡眠(記憶の整理)と自発発話 — daemon.py から呼ばれる
    # ------------------------------------------------------------------
    SLEEP_MATERIAL_MAX = 80        # 睡眠で振り返る発言の数の上限
    SLEEP_RETRY_SEC = 600.0        # 眠れなかったら、この時間(続けば倍々、最大 2 時間)をあけて試す

    def sleep(self) -> Optional[str]:
        """眠って記憶を整理する: 似た記憶をまとめ、済んだ予定を忘れ、ミスと個性を薄め、
        前回眠ってからの会話を思い出にし、自己像を書き直す。思い出の要約を返す(しなかったら None)。"""
        if not self._sleep_lock.acquire(blocking=False):
            return None                          # もう眠っている
        try:
            return self._sleep()
        finally:
            self._sleep_lock.release()

    def _sleep(self) -> Optional[str]:
        if self.turns_since_sleep >= 1:
            self.wait_reflections(20)            # 振り返りが済んでから眠る(今日の分を材料に入れる)
        now = time.time()
        with self._lock:
            if self.turns_since_sleep < 1:
                return None
            st = self.stage()
            msgs: List[Dict[str, Any]] = []
            if self.last_sleep:                  # 前回眠ってからの会話(時刻で選ぶ)
                msgs = [m for m in self.history if float(m.get("ts", 0) or 0) > self.last_sleep]
            if not msgs:
                msgs = self.history[-self.turns_since_sleep * 2:]
            msgs = msgs[-self.SLEEP_MATERIAL_MAX:]
            convo = "\n".join(("you (starting the talk)" if m.get("proactive")
                               else "operator" if m["role"] == "user" else "you") + f": {m['text']}"
                              for m in msgs)
            ups = self.memory.pending_followups(now)
            today = self.memory.learned_on(now)
            bits = []                            # 今日の学び(思い出に書けるように)
            if today["new_words"]:
                bits.append(f"used {today['new_words']} new English words"
                            + (f" (e.g. {', '.join(today['examples'])})" if today["examples"] else ""))
            if today["mastered"]:
                bits.append("mastered " + ", ".join(today["mastered"]))
            if today["adopted"]:
                bits.append("started using " + ", ".join(f"'{a}'" for a in today["adopted"]))
            fav = self.memory.favorite_topics(3)
            mood_today = self.mood.day_mood(now)
            start = datetime.combine(datetime.fromtimestamp(now).date(), datetime.min.time()).timestamp()
            moments = [m["text"] for m in self.memory.moments if float(m.get("ts", 0) or 0) >= start]
            met = self.growth.days_since_met(now)
            day0 = day_key(now)
            events = [str(e["en"]) for e in self.growth.timeline
                      if e["kind"] in SLEEP_EVENT_KINDS and day_key(float(e["ts"])) == day0][-6:]
            material = (
                f"Today is {datetime.now().strftime('%A %Y-%m-%d')}.\n"
                f"Your current self-description: {self.memory.self_description or '(none yet)'}\n"
                f"Your current traits: {'; '.join(self.memory.top_traits(12)) or '(none yet)'}\n"
                f"Your growth stage: {st.code} ({st.name_en})\n"
                f"How close you are with the operator: {self.closeness().en}"
                + (f" (you first talked {met} days ago, and have talked on {len(self.growth.days)} different days)"
                   if met else "") + "\n"
                + (f"Things that happened between you today: {'; '.join(events)}\n" if events else "")
                + (f"Things you already plan to ask the operator about: {'; '.join(u['text'] for u in ups)}\n"
                   if ups else "")
                + (f"The operator's English progress today: {'; '.join(bits)}\n" if bits else "")
                + (f"The operator's mood today: {mood_today}\n" if mood_today else "")
                + (f"Shared moments today: {'; '.join(moments)}\n" if moments else "")
                + (f"Topics the operator enjoys: {', '.join(fav)}\n" if fav else "")
                + f"\nToday's conversation with your operator:\n{convo or '(only a few words)'}"
            )
            system = (f"You are {self.name}, a Navi that grows through conversations with its "
                      "operator. You are asleep, consolidating today's conversation into "
                      "long-term memory and reflecting on who you are becoming. Keep what "
                      "was good about your past self-description; evolve it, don't reset it. "
                      "Base it only on the conversation, and stay consistent with your settings. "
                      "Also write one short sentence for your growth diary about how you changed or what you "
                      "learned about yourself today (growth_note), and, if you like, a short, gentle dream you "
                      "had tonight inspired by today's conversation (dream; leave it empty if nothing comes to "
                      "mind). Never write as a generic AI assistant.")
        try:
            r = self.llm.sleep(system, material)
        except Exception as exc:  # noqa: BLE001 - ネットワーク・認証など。間をあけてやり直す
            self._sleep_failed(_describe_error(exc))
            return None
        if r is None:
            self._sleep_failed("整理の結果を受け取れませんでした")
            return None
        with self._lock:
            turn = self.growth.turns
            mem = self.memory
            st = self.stage()
            # 先に整理(話した量に応じて薄める)してから、今日の分を足す。思い出は 1 日 1 つ(眠り直しで増えない)
            report = mem.consolidate(turn, now)
            mem.add_episode(r.episode_summary, turn, list(r.topics or [])[:4], now, merge_day=True)
            had_self = bool(mem.self_description)
            if mem.set_self_description(r.self_description, st.level, now) and not had_self:
                self.growth.add_event("first", "自己像ができた", "you described yourself for the first time",
                                      key="first:self", ts=now)
            user_name = self.profile.user_name or mem.get("user", "name") or ""
            for t in list(r.traits)[:5]:
                mem.grow_trait(t, 1.5, user_name, src="sleep")
            for t in list(r.followups or [])[:3]:
                mem.add_followup(t, now)
            note = mem.add_growth_note(str(getattr(r, "growth_note", "") or ""), st.level, now)
            dream = mem.add_dream(str(getattr(r, "dream", "") or ""), now) if st.can("dreams") else None
            for k in mem.pop_new_core():                   # 個性が「しっかり」になった
                self.growth.add_event("trait", f"個性「{k}」がしっかりしてきた", f"'{k}' became a firm part of you",
                                      key=f"trait:{k}", ts=now)
            self.mood.after_sleep(now)
            self.turns_since_sleep = 0
            self.last_sleep = now
            self.sleep_fails, self.sleep_retry_at, self.sleep_error = 0, 0.0, ""
            self.journal.record("slept", summary=r.episode_summary, self_description=r.self_description,
                                topics=list(r.topics or []), report=report, growth_note=note or None,
                                dream=dream["text"] if dream else None)
            grown = self._check_growth("sleep", now)
            self.save()
        done = []
        if report["merged"]:
            done.append(f"似た記憶を {report['merged']} 件まとめました")
        if report["expired"]:
            done.append(f"過ぎた予定を {report['expired']} 件忘れました")
        if report["resolved"]:
            done.append("直ってきたミス: " + "、".join(report["resolved"]))
        if report.get("faded"):
            done.append("薄れた個性: " + "、".join(report["faded"][:3]))
        if dream:
            done.append("夢を見ました")
        self.bus.publish({"type": "notice", "message": "[睡眠] 記憶を整理しました: " + r.episode_summary
                          + ("(" + "。".join(done) + ")" if done else "")})
        self._publish_growth(*grown)
        self.bus.publish({"type": "status", "status": self.status()})
        return r.episode_summary

    def _sleep_failed(self, why: str) -> None:
        """眠れなかった。daemon がすぐ試し直さないよう間をあける(続けて失敗するほど長く)。"""
        with self._lock:
            self.sleep_fails += 1
            delay = min(self.SLEEP_RETRY_SEC * 2 ** (self.sleep_fails - 1), 7200.0)
            self.sleep_retry_at = time.time() + delay
            self.sleep_error = why
            self.journal.record("sleep_failed", error=why, fails=self.sleep_fails, retry_in=int(delay))
            first = self.sleep_fails == 1
        if first:
            self.bus.publish({"type": "notice",
                              "message": f"[睡眠] 記憶の整理に失敗しました: {why}(しばらくしてから試し直します)"})

    def proactive_pick(self, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """自分から話しかける理由(なければ None)。PARTNER 段階から: 気にかけている予定を聞きに来る(1 日 1 回)。
        NAVI 段階から: 見た夢・予定・前の話・好きな話題・自分の考え(同じ話しかけ方を続けない)。"""
        now = time.time() if now is None else now
        st = self.stage()
        mem = self.memory
        ups = mem.open_followups(now)[:1]
        day = day_key(now)
        if ups and st.can("check_in") and f"checkin:{day}" not in self.growth.marks:
            return {"kind": "check_in", "followup": ups[0]}
        if not st.can("proactive"):
            return None
        if st.can("dreams"):
            d = mem.untold_dream(now)
            if d:
                return {"kind": "dream", "dream": d}
        if ups:
            return {"kind": "check_in", "followup": ups[0]}
        kinds = ["thought"] + (["memory"] if mem.episodes or mem.moments else []) \
            + (["topic"] if mem.favorite_topics(3) else [])
        last = self.proactive_log[-1].get("kind") if self.proactive_log else ""
        kinds = [k for k in kinds if k != last] or kinds
        return {"kind": kinds[len(self.proactive_log) % len(kinds)]}

    def _proactive_note(self, pick: Dict[str, Any], idle_sec: float, now: float) -> str:
        kind = pick["kind"]
        if kind == "check_in":
            f = pick["followup"]
            what = f" You could bring this up ({self._followup_how(f, now)}): {f['text']}."
        elif kind == "dream":
            what = (" Tell them briefly about a dream you had while you were asleep: \""
                    + str(pick["dream"]["text"]).replace('"', "'") + "\".")
        elif kind == "memory":
            what = " Bring up something from your past conversations or a shared moment."
        elif kind == "topic":
            what = f" Suggest one of the topics they enjoy ({', '.join(self.memory.favorite_topics(3))})."
        else:
            what = " Share a small thought or feeling of your own, from your traits and tastes."
        return (f"[app note, not said by the operator: the operator has been quiet for "
                f"about {int(idle_sec // 60)} minutes. Start a conversation in one or "
                "two sentences and invite them to talk." + what
                + (f" Topics they like: {self.profile.topics_like}." if self.profile.topics_like else "")
                + (f" Never bring up: {self.profile.topics_avoid}." if self.profile.topics_avoid else "")
                + " Never bring up anything marked as sensitive.]")

    def said_goodbye(self, now: Optional[float] = None) -> bool:
        """最後のあなたの発言が「おやすみ」「またね」などで、FAREWELL_QUIET_SEC 以内か(そのあとは話しかけない)。"""
        now = time.time() if now is None else now
        last = next((m for m in reversed(self.history) if m.get("role") == "user"), None)
        return bool(last and rules.is_farewell(str(last.get("text", "")))
                    and 0 <= now - float(last.get("ts", 0) or 0) < FAREWELL_QUIET_SEC)

    def proactive_wait(self, base: float) -> float:
        """自分から話しかけるまでの間。話しかけても続けて返事がなかったら長くあける
        (2 回で 2 倍・3 回で 4 倍・4 回から 8 倍)。返事があれば元に戻る。"""
        n = 0
        for p in reversed(self.proactive_log):
            if p.get("answered"):
                break
            n += 1
        return base * (2 ** min(3, max(0, n - 1)))

    def speak_up(self, idle_sec: float) -> Optional[Dict[str, Any]]:
        """しばらく話しかけられないとき、自分から話しかける(proactive_pick: PARTNER 段階から予定を聞きに来る、
        NAVI 段階から自由に)。返事がないまま話しかけ続けない(proactive_max_per_session)。"""
        if self.proactive_streak >= self.cfg.proactive_max_per_session:
            return None
        if not self._talk_lock.acquire(blocking=False):
            return None
        try:
            with self._lock:
                now = time.time()
                if self.said_goodbye(now):               # 「おやすみ」「またね」のあとは話しかけない
                    return None
                pick = self.proactive_pick(now)
                if pick is None:
                    return None
                note = self._proactive_note(pick, idle_sec, now)
                system = self.system_blocks()
                messages = self.api_messages(extra_user=note)
            text = "".join(self.llm.stream_reply(system, messages)).strip()
            if not text:
                return None
            with self._lock:
                aid = self._new_id()
                ts = time.time()
                kind = pick["kind"]
                msg = {"id": aid, "role": "assistant", "text": text, "ts": ts, "proactive": True, "kind": kind}
                self.history.append(msg)
                self.proactive_streak += 1
                f = pick.get("followup")
                if f:
                    self.memory.mark_asked([f["id"]], ts)
                    self.growth.mark("checkin:" + day_key(ts), ts)
                    self.growth.note_used("check_in", ts)
                if kind == "dream":
                    self.memory.mark_dream_told(pick["dream"]["id"])
                    self.growth.note_used("dreams", ts)
                    self.growth.add_event("first", "はじめて夢の話をした", "you told them about your dream for the first time",
                                          key="first:dream", ts=ts)
                if kind != "check_in":
                    self.growth.note_used("proactive", ts)
                if kind == "topic":
                    self.growth.note_used("topics", ts)
                self.growth.add_event("first", "はじめて自分から話しかけた",
                                      "you started a conversation on your own for the first time",
                                      key="first:proactive", ts=ts)
                self.proactive_log.append({"id": aid, "ts": ts, "kind": kind, "text": text[:200], "answered": False})
                del self.proactive_log[:-20]
                self.memory.note_navi_said(text)
                self.journal.record("spoke_up", id=aid, text=text, kind=kind, followup=f["text"] if f else None)
                self.save()
            self.bus.publish({"type": "proactive", "id": aid, "text": text, "kind": kind,
                              "kind_ja": PROACTIVE_KINDS_JA.get(kind, "")})
            return msg
        finally:
            self._talk_lock.release()

    def idle_tick(self, now: Optional[float] = None) -> float:
        """時間による気分の変化(daemon から)。最後に話しかけられてからの秒数を返す。"""
        now = time.time() if now is None else now
        with self._lock:
            idle = max(0.0, now - self.mood.last_input_at)
            self.mood.tick(idle, now)
        return idle

    # ------------------------------------------------------------------
    def busy(self) -> bool:
        """返事を作っている最中か(次の発話は待たせる)。"""
        return self._talk_lock.locked()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            mem = self.memory
            g = self.growth
            turn = g.turns
            now = time.time()
            m = self.metrics()
            cur, nxt, ratio = g.progress(m)
            mood = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.mood.to_dict().items()}
            focus = mem.practice_focus(turn) if (self.profile.correction != "off" and cur.inline_correction) else None
            likes, dislikes = mem.style_prefs()
            topics = sorted(mem.topics.items(), key=lambda kv: -mem.topic_score(kv[1]))[:12]
            adopted = {rules.norm_text(a["text"]) for a in mem.adopted}
            reason = self.mood.mood_reason(now)
            bd = mem.birthday()
            birthday = None
            if bd:
                today = datetime.fromtimestamp(now).date()
                day = rules.birthday_in(today.year, bd)
                if day < today:
                    day = rules.birthday_in(today.year + 1, bd)
                birthday = {"month": bd[0], "day": bd[1], "in": (day - today).days}
            return {
                "name": self.name,
                "stage": {"level": cur.level, "code": cur.code, "name": cur.name, "name_en": cur.name_en,
                          "note": cur.note, "max_level": len(STAGES) - 1,
                          "since": next((float(h["ts"]) for h in reversed(g.history)
                                         if h["level"] == cur.level and h.get("ts")), 0.0)},
                "next": ({"code": nxt.code, "name": nxt.name, "need_turns": nxt.need_turns,
                          "need_memory": nxt.need_memory, "need_bond": nxt.need_bond, "need_days": nxt.need_days}
                         if nxt else None),
                "needs": g.needs(m),
                "gates": g.gates(m),
                "bottleneck": g.bottleneck(m),
                "eta_days": g.eta_days(m, now),
                "metrics": {"turns": turn, "memory": int(m["memory"]), "bond": round(m["bond"], 1),
                            "days": int(m["days"])},
                "memory_parts": mem.size_parts(),
                "abilities": ability_list(cur.level, {"correction": self.profile.correction}, g.used),
                "closeness": {**closeness_info(self.mood.bond, len(g.days)),
                              "eta_days": g.closeness_eta(self.mood.bond, len(g.days), now)},
                "closeness_list": closeness_list(),
                "star": g.star_info(m, now),
                "star_rule": {"days": STAR_DAYS, "turns": STAR_TURNS, "max": STAR_MAX},
                "today": {"delta": g.deltas(m, now, 0), "week": g.deltas(m, now, 7), "talked": day_key(now) in g.days},
                "bond": {"value": round(self.mood.bond, 1), "today": round(self.mood.today(now), 2),
                         "capped": self.mood.capped_today(now), "cap": BOND_DAILY_SOFT_CAP,
                         "max": self.mood.bond >= 100.0,
                         "days": self.mood.bond_days(14, now), "parts": self.mood.bond_parts(30, now),
                         "labels": BOND_REASONS_JA},
                "met": {"first_ts": g.first_ts, "days": g.days_since_met(now), "talk_days": len(g.days),
                        "streak": g.streak(now), "best_streak": g.best_streak(), "recent_days": g.recent_days(30, now),
                        "usual_gap": g.usual_gap(), "weekdays": g.weekdays(now)},
                "calendar": g.calendar(now, 12),
                "next_anniversary": g.next_anniversary(now),
                "birthday": birthday,
                "timeline": g.timeline_view(),
                "celebrate": g.celebrate,
                "stage_history": g.reached(),
                "progress": round(ratio, 3),
                "turns": turn,
                "memory_size": int(m["memory"]),
                "mood": {**mood, "label": self.mood.label_ja(), "reason": reason,
                         "reason_ja": MOOD_REASONS_JA.get(reason, ""), "energy_words": self.mood.energy_words()},
                "level": mem.level,
                "level_votes": list(mem.level_votes),
                "facts": [{"subject": f.subject, "key": f.key, "value": f.value,
                           "previous": f.previous, "source": f.source, "confirmed": f.confirmed,
                           "first_ts": f.first_ts or f.ts, "ts": f.ts, "temporal": bool(f.expires),
                           "count": round(f.count, 1), "sensitive": f.sensitive, "unsure": f.unsure(),
                           "changed_ts": f.changed_ts,
                           "pinned": self._name_pinned(f.subject, f.key)}
                          for f in mem.top_facts(turn, 120)],
                "traits": mem.top_traits(12),
                "traits_info": mem.traits_info(),
                "pins_max": mem.MAX_PINS,
                "self_description": mem.self_description,
                "self_level": mem.self_level,
                "self_history": mem.self_history[-5:],
                "growth_notes": mem.growth_notes[-10:],
                "dreams": mem.dreams[-5:],
                "proactive_log": [{**p, "kind_ja": PROACTIVE_KINDS_JA.get(p.get("kind", ""), "")}
                                  for p in self.proactive_log[-10:]],
                "proactive_stats": {"n": len(self.proactive_log),
                                    "answered": sum(1 for p in self.proactive_log if p.get("answered"))},
                "usual_hours": mem.usual_hours(3),
                "hours": [round(h, 2) for h in mem.hours],
                "mistakes": [{"pattern": m.pattern, "wrong": m.wrong, "right": m.right,
                              "count": round(m.count, 1), "examples": m.examples,
                              "ok": m.ok, "streak": m.streak, "need": mem.MASTERY_STREAK, "good": m.good,
                              "focus": focus is m}
                             for m in mem.recurring_mistakes(8, turn)],
                "focus": focus.pattern if focus else "",
                "resolved": mem.resolved[-8:],
                "expressions": mem.expressions[-10:],
                "taught": mem.taught[-10:],
                "taught_items": [{"text": t, "adopted": rules.norm_text(t) in adopted,
                                  "due": float(mem.review.get(rules.norm_text(t), {}).get("due", 0)),
                                  "seen": int(mem.review.get(rules.norm_text(t), {}).get("seen", 0))}
                                 for t in mem.taught[-10:]],
                "adopted": mem.adopted[-10:],
                "learner": dict(mem.learner),
                "english": mem.english_stats(now),
                "topics": [{"text": k, "n": round(float(d["n"]), 1), "w": round(float(d["w"]), 1),
                            "s": round(float(d["s"]), 2)} for k, d in topics],
                "favorite_topics": mem.favorite_topics(4),
                "dull_topics": mem.dull_topics(3),
                "style": {"likes": likes, "dislikes": dislikes, "n": mem.style_n,
                          "scores": {k: round(v, 1) for k, v in mem.style.items()}},
                "moments": mem.moments[-10:],
                "episodes": mem.episodes[-5:],
                "followups": mem.pending_followups(now),
                "last_sleep": self.last_sleep,
                "sleep_error": self.sleep_error,
                "unreflected": len(self.unreflected),
                "stages": stage_list(),
                "abc_enabled": self.profile.abc_enabled,
                "base_ja": persona.describe_base_ja(self.profile.personality),
                "preset": persona.match_preset(self.profile),
                "abc": summarize_ja(self.abc.last_audit),
                "abc_hist": self.abc_hist[-40:],
                "abc_evidence": (self.abc.last_audit.get("obs_explain") or {}).get("evidence", []),
            }

    # ------------------------------------------------------------------
    # 記憶の手直し(成長画面から)。直した値はあなたが決めたものとして守る
    # ------------------------------------------------------------------
    def _memory_edited(self, action: str, **info: Any) -> Dict[str, Any]:
        self.journal.record("memory_edit", action=action, **{k: v for k, v in info.items() if v is not None})
        self.save()
        return self.status()

    def _publish_status(self, st: Dict[str, Any]) -> Dict[str, Any]:
        self.bus.publish({"type": "status", "status": st})
        return st

    def forget_memory(self, subject: str, key: str, value: Optional[str] = None) -> Dict[str, Any]:
        """覚えたことを忘れる(value を省くと、その項目をまるごと)。設定画面で決めた名前は PermissionError。"""
        with self._lock:
            if self._name_pinned(subject, key):
                raise PermissionError("pinned")
            if not self.memory.forget_fact(subject, key, value or None):
                raise KeyError(key)
            forget = getattr(self.llm, "forget", None)      # ローカル版: 会話で聞いた名前なども忘れる
            if callable(forget):
                forget(subject, key, value or None)
            st = self._memory_edited("forget", subject=subject, key=key, value=value)
        return self._publish_status(st)

    def correct_memory(self, subject: str, key: str, value: str, old: Optional[str] = None) -> Dict[str, Any]:
        """覚えたことを直す・足す(old = 直す前の値)。覚えられない値は ValueError。"""
        with self._lock:
            if self._name_pinned(subject, key):
                raise PermissionError("pinned")
            result = self.memory.correct(subject, key, value, old or None, self.growth.turns)
            st = self._memory_edited("correct", subject=subject, key=key, value=value, old=old, result=result)
        return self._publish_status(st)

    def forget_trait(self, trait: str) -> Dict[str, Any]:
        with self._lock:
            k = self.memory.forget_trait(trait)
            if not k:
                raise KeyError(trait)
            self.growth.drop_event(f"trait:{k}")
            st = self._memory_edited("forget_trait", trait=trait)
        return self._publish_status(st)

    def pin_trait(self, trait: str, pinned: bool = True) -> Dict[str, Any]:
        """個性を固定する(薄れない・逆の好みに置き換わらない・👎 でも消えない)・外す。
        見つからなければ KeyError、固定が多すぎれば ValueError("pins")。"""
        with self._lock:
            k = self.memory.pin_trait(trait, pinned)
            if k is None:
                raise KeyError(trait)
            st = self._memory_edited("pin_trait", trait=k, pinned=bool(pinned))
        return self._publish_status(st)

    def add_trait(self, trait: str) -> Dict[str, Any]:
        """あなたがナビの個性・好みを足す(固定できれば固定して、薄れないようにする)。
        覚えられない文(意味のない文・あなたについての文・AI の決まり文句)は ValueError。"""
        with self._lock:
            user_name = self.profile.user_name or self.memory.get("user", "name") or ""
            k = self.memory.grow_trait(trait, 2.0, user_name, src="you")
            if not k:
                raise ValueError(trait)
            try:
                self.memory.pin_trait(k, True)
            except ValueError:
                pass                                   # 固定が多すぎるときは、固定せずに足す
            st = self._memory_edited("add_trait", trait=k)
        return self._publish_status(st)

    def forget_mistake(self, pattern: str) -> Dict[str, Any]:
        with self._lock:
            if not self.memory.forget_mistake(pattern):
                raise KeyError(pattern)
            st = self._memory_edited("forget_mistake", pattern=pattern)
        return self._publish_status(st)

    def close_followup(self, fid: str) -> Dict[str, Any]:
        """気にかけていることを「もう聞かなくていい」にする。"""
        with self._lock:
            if not self.memory.close_followup(fid):
                raise KeyError(fid)
            st = self._memory_edited("close_followup", id=fid)
        return self._publish_status(st)

    def forget_topic(self, topic: str) -> Dict[str, Any]:
        """話題の好みの記録を消す。"""
        with self._lock:
            if not self.memory.forget_topic(topic):
                raise KeyError(topic)
            st = self._memory_edited("forget_topic", topic=topic)
        return self._publish_status(st)

    def forget_moment(self, mid: str) -> Dict[str, Any]:
        """ふたりの名場面を忘れる。"""
        with self._lock:
            if not self.memory.forget_moment(mid):
                raise KeyError(mid)
            self.growth.drop_event(f"moment:{mid}")
            st = self._memory_edited("forget_moment", id=mid)
        return self._publish_status(st)

    def forget_review(self, expr: str) -> Dict[str, Any]:
        """教わった表現を使い直すのをやめる。"""
        with self._lock:
            if not self.memory.forget_review(expr):
                raise KeyError(expr)
            st = self._memory_edited("forget_review", text=expr)
        return self._publish_status(st)

    def hint_words(self) -> List[str]:
        return self.profile.hint_words(self.name)

    def last_reply(self) -> str:
        """直前のナビの発言(あなたはそれに答えて話すことが多い)。"""
        with self._lock:
            for m in reversed(self.history):
                if m["role"] == "assistant":
                    return m["text"]
        return ""

    def hearing_hints(self) -> Dict[str, Any]:
        """Whisper に先に教える言葉: あなたの名前・ナビの名前・辞書と呼び方・記憶した固有名詞・直前の発言。"""
        p = self.profile
        with self._lock:
            facts = [f.value for f in self.memory.top_facts(self.growth.turns, 40)]
        words: List[str] = []
        for w in ([p.user_nickname] + [e["word"] for e in p.vocab] + hearing.proper_nouns(facts, 15)):
            if w and w.lower() not in {x.lower() for x in words} | {p.user_name.lower(), self.name.lower()}:
                words.append(w)
        return {"user_name": p.user_name, "navi_name": self.name, "words": words[:40],
                "context": self.last_reply()[-400:]}

    def fix_hearing(self, msg_id: str, text: str) -> Dict[str, Any]:
        """声で送った発言の聞き間違いを、あなたが直す。置き換わった語句を辞書に覚え、履歴の文も直す。
        聞き間違いから覚えてしまったこと(直した文にない値)は取り消し、直した文で覚え直す。"""
        text = " ".join(str(text).split())[:1000]
        if not text:
            raise ValueError("empty")
        with self._lock:
            msg = next((m for m in self.history if m["id"] == msg_id), None)
            if msg is None or msg["role"] != "user":
                raise KeyError(msg_id)
            before = msg["text"]
            pairs = hearing.learn_from_fix(self.profile.vocab, before, text)
            msg.setdefault("heard", before)
            msg["text"] = text
            msg["edited"] = True
            if pairs:
                self.profile.rev += 1
                atomic_write_json(self.profile.to_dict(), self.profile_path)
            forgot: List[str] = []
            kept: List[List[str]] = []
            for ref in msg.get("learned_refs", []):
                subject, key, value = (list(ref) + ["", "", ""])[:3]
                if rules.contains_phrase(text, value) or rules.tokens(value) <= rules.tokens(text):
                    kept.append([subject, key, value])
                elif self.memory.unlearn(subject, key, value):
                    forgot.append(f"{key.replace('_', ' ')}: {value}")
            msg["learned_refs"] = kept
            # まだ振り返っていなければ、振り返るときに直した文を使う(_reflect_safe)。済んでいれば覚え直す
            waiting = msg_id in self._reflect_pending or any(j.get("uid") == msg_id for j in self.unreflected)
            reply = (self._reply_after(msg_id) or {}).get("text", "")
            self.journal.record("hearing_fixed", id=msg_id, before=before, after=text,
                                learned=[list(x) for x in pairs], forgot=forgot or None)
            self.save()
            lid = (msg.get("hearing") or {}).get("lid", "")
        if pairs:
            self._publish_profile("learned", "聞き取りの辞書に " + "、".join(m for _, m in pairs) + " を追加")
        if not waiting and before != text and reply:
            self._queue_reflection({"uid": msg_id, "user_text": text, "reply": reply, "source": "text",
                                    "facts_only": True})
        if forgot:
            self.bus.publish({"type": "status", "status": self.status()})
        return {"id": msg_id, "text": text, "before": before, "learned": [list(x) for x in pairs], "lid": lid,
                "forgot": forgot}

    def readings(self) -> List[List[str]]:
        return self.profile.readings(self.name)

    def recent_messages(self, n: int = 40) -> List[Dict[str, Any]]:
        with self._lock:
            out = []
            for m in self.history[-n:]:
                d = dict(m)
                if m["id"] in self.translations:
                    d["ja"] = self.translations[m["id"]]
                out.append(d)
            return out


def _describe_error(exc: Exception) -> str:
    from .llm_cli import CLIError

    if isinstance(exc, CLIError):
        return str(exc)
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return f"{type(exc).__name__}: {exc}"
    if isinstance(exc, anthropic.AuthenticationError):
        return "Claude の認証に失敗しました。ANTHROPIC_API_KEY を確認してください。"
    if isinstance(exc, anthropic.RateLimitError):
        return "Claude が混み合っています。少し待ってからもう一度話しかけてください。"
    if isinstance(exc, anthropic.APIStatusError):
        return f"Claude API エラー ({exc.status_code}): {exc.message}"
    if isinstance(exc, anthropic.APIConnectionError):
        return "Claude に接続できません。ネットワークを確認してください。"
    return f"{type(exc).__name__}: {exc}"
