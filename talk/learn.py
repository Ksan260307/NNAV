"""英語の学習: 復習カード(間隔反復)・発音・書き取り・ロールプレイ・学習の記録。

LLM を使わずに動く(採点は単語の比較、教材は learn_content.py)。ナビとの会話(Claude)を使っているときは、
振り返りで見つかった「あなたの間違い」と「ナビが教えた表現」を自動でカードにする。

カードの種類:
  fix     あなたの間違い → 正しく言い直す(front = 間違えた言い方, back = 正しい言い方, note = 説明)
  phrase  日本語 → 英語で言う(front = 日本語, back = 英語)
  repeat  英語を聞いて、まねして言う(front = back = 英語)

間隔反復 (SM-2 を簡単にしたもの): もう一度 = 10 分後 / 難しい = 1.2 倍 / できた = 1 → 3 日 → ×ease / かんたん = さらに 1.3 倍

保存先: <data_dir>/learning.json(カード・日ごとの記録・ロールプレイの成績・設定)
"""

from __future__ import annotations

import hashlib
import random
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel

from . import hearing
from . import learn_content as lc
from .journal import atomic_write_json, read_json

KINDS = ("fix", "phrase", "repeat")
GRADES = ("again", "hard", "good", "easy")
DEFAULT_SETTINGS = {"daily_reviews": 10, "daily_shadow": 3, "daily_scenario": 1, "new_per_day": 10,
                    "auto_add": True}
MAX_CARDS = 2000
MAX_TEXT = 300

_CONTRACTIONS = {"i'm": "i am", "you're": "you are", "we're": "we are", "they're": "they are",
                 "he's": "he is", "she's": "she is", "it's": "it is", "that's": "that is",
                 "what's": "what is", "there's": "there is", "here's": "here is", "let's": "let us",
                 "can't": "cannot", "don't": "do not", "doesn't": "does not", "didn't": "did not",
                 "isn't": "is not", "aren't": "are not", "wasn't": "was not", "weren't": "were not",
                 "won't": "will not", "wouldn't": "would not", "couldn't": "could not",
                 "shouldn't": "should not", "i've": "i have", "you've": "you have", "we've": "we have",
                 "i'll": "i will", "you'll": "you will", "we'll": "we will", "i'd": "i would",
                 "you'd": "you would", "that'll": "that will"}


# ---------------------------------------------------------------------------
# 採点: 言うべき文と、言った文(聞き取り・入力)を単語ごとに比べる
# ---------------------------------------------------------------------------
def norm_words(s: str) -> List[str]:
    """比べるための単語列(短縮形はのばし、数字は読み方に、o'clock と oclock は同じに)。"""
    s = str(s or "").lower().replace("’", "'")
    for a, b in _CONTRACTIONS.items():
        s = re.sub(r"(?<![a-z'])" + re.escape(a) + r"(?![a-z'])", b, s)
    return [w for w in (x.replace("'", "") for x in hearing.wer_words(s)) if w]


def compare(expected: str, said: str) -> Dict[str, Any]:
    """{"accuracy": 0..1, "tokens": [{"t": 表示する単語, "ok": bool}], "extra": [余分な単語], "grade": おすすめの評価}"""
    tokens = str(expected or "").split()
    flat: List[Tuple[str, int]] = []
    for i, tok in enumerate(tokens):
        for w in norm_words(tok):
            flat.append((w, i))
    hyp = norm_words(said)
    n, m = len(flat), len(hyp)
    # 編集距離(置き換え・抜け・余分)と、どの単語が合っていたか
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (flat[i - 1][0] != hyp[j - 1]))
    ok = [False] * n
    extra: List[str] = []
    missed = 0                             # 違った・抜けた単語
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (flat[i - 1][0] != hyp[j - 1]):
            ok[i - 1] = flat[i - 1][0] == hyp[j - 1]
            missed += not ok[i - 1]
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            missed += 1
            i -= 1
        else:
            extra.append(hyp[j - 1])
            j -= 1
    tok_ok = [True] * len(tokens)
    for (w, ti), good in zip(flat, ok):
        if not good:
            tok_ok[ti] = False
    # 余分な単語は半分に数える(言うべき単語を全部言えていれば、付け足しただけで 0 点にはしない)
    acc = max(0.0, 1.0 - (missed + 0.5 * len(extra)) / n) if n else (1.0 if not m else 0.0)
    return {"accuracy": round(acc, 3), "tokens": [{"t": t, "ok": o} for t, o in zip(tokens, tok_ok)],
            "extra": list(reversed(extra)), "grade": suggest_grade(acc), "heard": said}


def best_compare(expected: str, said: str, alts: Optional[List[str]] = None) -> Dict[str, Any]:
    """言い方が何通りかあるとき(alts)は、いちばん近いものと比べる。"""
    targets = [expected] + [a for a in (alts or []) if a]
    results = [compare(t, said) for t in targets]
    i = max(range(len(results)), key=lambda k: results[k]["accuracy"])
    return {**results[i], "target": targets[i]}


def suggest_grade(acc: float) -> str:
    return "good" if acc >= 0.9 else "hard" if acc >= 0.6 else "again"


# ---------------------------------------------------------------------------
# ロールプレイの答えを確かめる(伝わる言葉が入っているか)
# ---------------------------------------------------------------------------
def _has(text: str, kw: str) -> bool:
    return re.search(r"(?<![a-z0-9'])" + re.escape(kw.lower()) + r"(?![a-z0-9'])", text) is not None


def check_step(step: Dict[str, Any], answer: str) -> Dict[str, Any]:
    from . import grammar
    text = " ".join(str(answer or "").lower().replace("’", "'").split())
    words = norm_words(answer)
    if step.get("free"):
        passed = len(words) >= 2
        missing: List[str] = []
    else:
        missing = [g[0] for g in step.get("expect", []) if not any(_has(text, k) for k in g)]
        passed = bool(words) and not missing
    return {"pass": passed, "missing_groups": len(missing), "model": step["model"],
            "similar": compare(step["model"], answer)["accuracy"],
            "corrections": grammar.check(answer)}


# ---------------------------------------------------------------------------
# 保存
# ---------------------------------------------------------------------------
def _today(ts: Optional[float] = None) -> str:
    return (datetime.fromtimestamp(ts) if ts else datetime.now()).strftime("%Y-%m-%d")


def _clean(s: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(str(s or "").split())[:limit]


class LearningStore:
    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.RLock()
        d = read_json(path)
        self.cards: List[Dict[str, Any]] = [c for c in d.get("cards", []) if isinstance(c, dict) and c.get("id")]
        self.days: Dict[str, Dict[str, float]] = d.get("days", {}) if isinstance(d.get("days"), dict) else {}
        self.scenarios: Dict[str, Dict[str, Any]] = d.get("scenarios", {}) if isinstance(d.get("scenarios"), dict) else {}
        self.settings: Dict[str, Any] = {**DEFAULT_SETTINGS, **(d.get("settings") or {})}
        self.recent: List[str] = []           # 発音・書き取りで最近出した文(続けて同じ文を出さない)

    def _save(self) -> None:
        atomic_write_json({"cards": self.cards, "days": self.days, "scenarios": self.scenarios,
                           "settings": self.settings, "version": 1}, self.path)

    # --- カード --------------------------------------------------------
    @staticmethod
    def card_id(kind: str, front: str, back: str) -> str:
        # 英語は単語でそろえる(句読点・大文字の違いは同じカード)。日本語の問題文はそのまま
        f = " ".join(norm_words(front)) or " ".join(front.lower().split())
        raw = kind + "|" + " ".join(norm_words(back)) + "|" + f
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]

    def add(self, kind: str, front: str, back: str, ja: str = "", note: str = "", source: str = "saved",
            alts: Optional[List[str]] = None) -> Tuple[Optional[Dict[str, Any]], bool]:
        """カードを足す。同じカードがあれば足さない(戻り値: (カード, 新しく足したか))。"""
        if kind not in KINDS:
            raise ValueError("kind")
        front, back = _clean(front), _clean(back)
        if kind == "repeat":
            front = back = back or front
        if not back or not norm_words(back):
            raise ValueError("empty")
        cid = self.card_id(kind, front, back)
        with self._lock:
            old = next((c for c in self.cards if c["id"] == cid), None)
            if old is not None:
                return old, False
            if len(self.cards) >= MAX_CARDS:
                raise OverflowError("too many cards")
            now = time.time()
            card = {"id": cid, "kind": kind, "front": front, "back": back, "ja": _clean(ja), "note": _clean(note, 500),
                    "source": _clean(source, 40), "alts": [_clean(a) for a in (alts or []) if a][:5],
                    "created": now, "due": now, "interval": 0.0, "ease": 2.5, "reps": 0, "lapses": 0,
                    "last": 0.0, "seen": False}
            self.cards.append(card)
            self._save()
            return card, True

    def delete(self, cid: str) -> bool:
        with self._lock:
            n = len(self.cards)
            self.cards = [c for c in self.cards if c["id"] != cid]
            if len(self.cards) != n:
                self._save()
                return True
            return False

    def add_deck(self, did: str) -> int:
        deck = lc.deck_by_id(did)
        if not deck:
            raise KeyError(did)
        n = 0
        for en, ja in deck["items"]:
            _, created = self.add("phrase", ja, en, ja=ja, note=deck["title"], source="deck:" + did)
            n += int(created)
        return n

    def add_from_reflection(self, corrections: List[Dict[str, Any]], taught: List[str]) -> List[str]:
        """振り返りの結果からカードを作る(設定でオフにできる)。足したカードの ID。"""
        if not self.settings.get("auto_add", True):
            return []
        out = []
        for c in corrections[:3]:
            orig, right = _clean(c.get("original")), _clean(c.get("corrected"))
            if orig and right and orig.lower() != right.lower():
                card, created = self.add("fix", orig, right, note=c.get("explanation", ""), source="mistake")
                if created and card:
                    out.append(card["id"])
        for t in taught[:3]:
            t = _clean(t)
            if 2 <= len(t.split()) <= 20:
                card, created = self.add("repeat", t, t, source="taught")
                if created and card:
                    out.append(card["id"])
        return out

    def due(self, limit: int = 20, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """いま復習するカード: 期限の来たもの(古い順)+ 新しいカード(1 日の上限まで)。"""
        now = now or time.time()
        with self._lock:
            old = sorted((c for c in self.cards if c["seen"] and c["due"] <= now), key=lambda c: c["due"])
            new_today = int(self.days.get(_today(now), {}).get("new", 0))
            room = max(0, int(self.settings["new_per_day"]) - new_today)
            new = sorted((c for c in self.cards if not c["seen"]), key=lambda c: c["created"])[:room]
            return (old + new)[:limit]

    def review(self, cid: str, grade: str, accuracy: Optional[float] = None, now: Optional[float] = None
               ) -> Dict[str, Any]:
        if grade not in GRADES:
            raise ValueError("grade")
        now = now or time.time()
        with self._lock:
            c = next((x for x in self.cards if x["id"] == cid), None)
            if c is None:
                raise KeyError(cid)
            first = not c["seen"]
            if grade == "again":
                c["reps"] = 0
                c["lapses"] += 1
                c["ease"] = max(1.3, c["ease"] - 0.2)
                c["interval"] = 0.0
                c["due"] = now + 10 * 60
            else:
                if c["reps"] == 0:
                    iv = 3.0 if grade == "easy" else 1.0
                elif c["reps"] == 1:
                    iv = {"hard": 2.0, "good": 3.0, "easy": 5.0}[grade]
                else:
                    iv = c["interval"] * (1.2 if grade == "hard" else c["ease"] * (1.3 if grade == "easy" else 1.0))
                c["ease"] = min(3.0, max(1.3, c["ease"] + {"hard": -0.15, "good": 0.0, "easy": 0.15}[grade]))
                c["interval"] = round(max(1.0, iv), 1)
                c["reps"] += 1
                c["due"] = now + c["interval"] * 86400
            c["seen"] = True
            c["last"] = now
            self._count(now, reviews=1, correct=int(grade in ("good", "easy")), new=int(first),
                        acc_sum=accuracy if accuracy is not None else 0.0,
                        acc_n=1 if accuracy is not None else 0)
            self._save()
            return c

    @staticmethod
    def next_intervals(c: Dict[str, Any]) -> Dict[str, str]:
        """評価ボタンに出す「次はいつ」。"""
        def fmt(days: float) -> str:
            return "10 分" if days <= 0 else f"{days:.0f} 日" if days < 30 else f"{days / 30:.0f} か月"
        if c["reps"] == 0:
            return {"again": fmt(0), "hard": fmt(1), "good": fmt(1), "easy": fmt(3)}
        if c["reps"] == 1:
            return {"again": fmt(0), "hard": fmt(2), "good": fmt(3), "easy": fmt(5)}
        return {"again": fmt(0), "hard": fmt(max(1, c["interval"] * 1.2)), "good": fmt(c["interval"] * c["ease"]),
                "easy": fmt(c["interval"] * c["ease"] * 1.3)}

    # --- 記録 ------------------------------------------------------------
    def _count(self, now: float, **add: float) -> None:
        day = self.days.setdefault(_today(now), {})
        for k, v in add.items():
            day[k] = round(day.get(k, 0) + v, 3)

    def practice(self, kind: str, accuracy: float, now: Optional[float] = None) -> None:
        """発音・書き取りを 1 回した。"""
        if kind not in ("shadow", "dictation"):
            raise ValueError("kind")
        acc = min(1.0, max(0.0, float(accuracy)))
        with self._lock:
            self._count(now or time.time(), **{kind: 1, kind + "_acc": acc})
            self._save()

    def scenario_done(self, sid: str, passed: int, total: int, now: Optional[float] = None) -> Dict[str, Any]:
        if not lc.scenario_by_id(sid):
            raise KeyError(sid)
        now = now or time.time()
        with self._lock:
            s = self.scenarios.setdefault(sid, {"plays": 0, "best": 0.0})
            s["plays"] += 1
            score = round(passed / total, 3) if total else 0.0
            s["best"] = max(s["best"], score)
            s["last"] = now
            self._count(now, scenario=1)
            self._save()
            return s

    def streak(self, now: Optional[float] = None) -> int:
        d = datetime.fromtimestamp(now or time.time()).date()
        active = {k for k, v in self.days.items() if any(v.get(x, 0) for x in ("reviews", "shadow", "dictation", "scenario"))}
        if d.strftime("%Y-%m-%d") not in active:
            d -= timedelta(days=1)            # 今日はまだでも、昨日まで続いていれば数える
        n = 0
        while d.strftime("%Y-%m-%d") in active:
            n += 1
            d -= timedelta(days=1)
        return n

    def summary(self, now: Optional[float] = None) -> Dict[str, Any]:
        now = now or time.time()
        with self._lock:
            today = dict(self.days.get(_today(now), {}))
            due_now = len([c for c in self.cards if c["seen"] and c["due"] <= now])
            new_left = min(len([c for c in self.cards if not c["seen"]]),
                           max(0, int(self.settings["new_per_day"]) - int(today.get("new", 0))))
            last14 = []
            d0 = datetime.fromtimestamp(now).date()
            for i in range(13, -1, -1):
                k = (d0 - timedelta(days=i)).strftime("%Y-%m-%d")
                v = self.days.get(k, {})
                last14.append({"day": k, "reviews": int(v.get("reviews", 0)), "shadow": int(v.get("shadow", 0)),
                               "dictation": int(v.get("dictation", 0)), "scenario": int(v.get("scenario", 0))})
            tot = {k: sum(v.get(k, 0) for v in self.days.values()) for k in ("reviews", "correct", "shadow",
                                                                              "shadow_acc", "dictation",
                                                                              "dictation_acc", "scenario")}
            by_source: Dict[str, int] = {}
            for c in self.cards:
                key = c["source"].split(":")[0]
                by_source[key] = by_source.get(key, 0) + 1
            return {
                "today": {k: today.get(k, 0) for k in ("reviews", "correct", "new", "shadow", "dictation", "scenario")},
                "goals": {k: self.settings[k] for k in ("daily_reviews", "daily_shadow", "daily_scenario")},
                "due": due_now, "new_left": new_left, "cards": len(self.cards), "by_source": by_source,
                "streak": self.streak(now), "last14": last14,
                "totals": {"reviews": int(tot["reviews"]),
                           "review_rate": round(tot["correct"] / tot["reviews"], 3) if tot["reviews"] else None,
                           "shadow": int(tot["shadow"]),
                           "shadow_acc": round(tot["shadow_acc"] / tot["shadow"], 3) if tot["shadow"] else None,
                           "dictation": int(tot["dictation"]),
                           "dictation_acc": round(tot["dictation_acc"] / tot["dictation"], 3) if tot["dictation"] else None,
                           "scenario": int(tot["scenario"])},
                "settings": dict(self.settings),
            }

    def set_settings(self, d: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            for k, (lo, hi) in {"daily_reviews": (1, 200), "daily_shadow": (0, 50), "daily_scenario": (0, 10),
                                "new_per_day": (0, 100)}.items():
                if k in d:
                    try:
                        self.settings[k] = int(min(hi, max(lo, int(d[k]))))
                    except (TypeError, ValueError):
                        pass
            if isinstance(d.get("auto_add"), bool):
                self.settings["auto_add"] = d["auto_add"]
            self._save()
            return dict(self.settings)

    # --- 発音・書き取りの文 ------------------------------------------------
    def sentences(self, source: str, n: int, navi_messages: List[Dict[str, Any]],
                  mistakes: List[Any]) -> List[Dict[str, str]]:
        pool: List[Dict[str, str]] = []
        if source.startswith("deck:"):
            deck = lc.deck_by_id(source[5:])
            pool = [{"en": en, "ja": ja} for en, ja in deck.get("items", [])]
        elif source == "cards":
            pool = [{"en": c["back"], "ja": c.get("ja", "")} for c in self.cards]
        elif source == "mistakes":
            pool = [{"en": m.right, "ja": ""} for m in mistakes if getattr(m, "right", "")]
        elif source == "navi":
            for m in navi_messages:
                if m.get("role") != "assistant":
                    continue
                for s in re.split(r"(?<=[.!?])\s+", m.get("text", "")):
                    if 4 <= len(s.split()) <= 18:
                        pool.append({"en": s.strip(), "ja": ""})
        elif source == "scenes":
            pool = [{"en": st["model"], "ja": st["task"]} for sc in lc.SCENARIOS for st in sc["steps"]]
        pool = [p for p in pool if norm_words(p["en"])]
        fresh = [p for p in pool if p["en"] not in self.recent] or pool
        random.shuffle(fresh)
        out = fresh[:max(1, min(n, 30))]
        self.recent = (self.recent + [p["en"] for p in out])[-60:]
        return out


# ---------------------------------------------------------------------------
# API(会話画面と同じサーバ。PC の画面から使う)
# ---------------------------------------------------------------------------
# 受け取る形(関数の外に置く: from __future__ import annotations のもとで FastAPI が型を解決できるように)
class CardIn(BaseModel):
    kind: str = "repeat"
    front: str = ""
    back: str = ""
    ja: str = ""
    note: str = ""
    source: str = "saved"


class ReviewIn(BaseModel):
    id: str
    grade: str
    accuracy: Optional[float] = None


class CheckIn(BaseModel):
    expected: str
    said: str
    alts: List[str] = []


class StepIn(BaseModel):
    step: int
    answer: str


class DoneIn(BaseModel):
    passed: int
    total: int


class PracticeIn(BaseModel):
    kind: str
    accuracy: float


class Confirm(BaseModel):
    """本文のいらない操作も JSON の本文 {} を求める(ほかのサイトのフォームから送らせない: CSRF 対策)。"""


class SettingsIn(BaseModel):
    daily_reviews: Optional[int] = None
    daily_shadow: Optional[int] = None
    daily_scenario: Optional[int] = None
    new_per_day: Optional[int] = None
    auto_add: Optional[bool] = None


def mount_learning(app: Any, navi: Any) -> None:
    from fastapi import HTTPException

    store: LearningStore = navi.learning

    def card_out(c: Dict[str, Any]) -> Dict[str, Any]:
        return {**c, "next": LearningStore.next_intervals(c)}

    @app.get("/api/learn/home")
    def learn_home() -> Dict[str, Any]:
        mistakes = navi.memory.recurring_mistakes(5)
        return {"summary": store.summary(),
                "decks": [{"id": d["id"], "title": d["title"], "desc": d["desc"], "count": len(d["items"]),
                           "added": sum(1 for c in store.cards if c["source"] == "deck:" + d["id"])} for d in lc.DECKS],
                "scenarios": [{"id": s["id"], "title": s["title"], "level": s["level"], "role": s["role"],
                               "desc": s["desc"], "steps": len(s["steps"]), **store.scenarios.get(s["id"], {})}
                              for s in lc.SCENARIOS],
                "mistakes": [{"pattern": m.pattern, "wrong": m.wrong, "right": m.right, "count": m.count}
                             for m in mistakes],
                "level": navi.memory.level, "turns": navi.growth.turns, "local": bool(getattr(navi.llm, "local", False))}

    @app.get("/api/learn/cards")
    def learn_cards(source: str = "", q: str = "") -> Dict[str, Any]:
        q = q.lower().strip()
        items = [c for c in store.cards if (not source or c["source"].split(":")[0] == source)
                 and (not q or q in (c["front"] + " " + c["back"] + " " + c.get("ja", "")).lower())]
        return {"cards": [card_out(c) for c in sorted(items, key=lambda c: -c["created"])[:500]], "total": len(items)}

    @app.post("/api/learn/cards")
    def learn_add(body: CardIn) -> Dict[str, Any]:
        try:
            card, created = store.add(body.kind, body.front, body.back, ja=body.ja, note=body.note,
                                      source=body.source if body.source in ("saved", "chat", "scenario") else "saved")
        except ValueError:
            raise HTTPException(400, "カードにする文がありません")
        except OverflowError:
            raise HTTPException(409, f"カードは {MAX_CARDS} 枚までです")
        return {"card": card_out(card), "created": created}

    @app.post("/api/learn/cards/{cid}/delete")
    def learn_delete(cid: str, body: Confirm) -> Dict[str, Any]:
        if not store.delete(cid):
            raise HTTPException(404, "card not found")
        return {"ok": True}

    @app.post("/api/learn/decks/{did}/add")
    def learn_deck(did: str, body: Confirm) -> Dict[str, Any]:
        try:
            return {"added": store.add_deck(did)}
        except KeyError:
            raise HTTPException(404, "deck not found")

    @app.get("/api/learn/review")
    def learn_review(limit: int = 20) -> Dict[str, Any]:
        return {"cards": [card_out(c) for c in store.due(max(1, min(limit, 100)))], "summary": store.summary()}

    @app.post("/api/learn/review")
    def learn_grade(body: ReviewIn) -> Dict[str, Any]:
        try:
            c = store.review(body.id, body.grade, body.accuracy)
        except KeyError:
            raise HTTPException(404, "card not found")
        except ValueError:
            raise HTTPException(400, "grade")
        return {"card": card_out(c), "summary": store.summary()}

    @app.post("/api/learn/check")
    def learn_check(body: CheckIn) -> Dict[str, Any]:
        return best_compare(body.expected[:MAX_TEXT], body.said[:1000], body.alts[:5])

    @app.get("/api/learn/sentences")
    def learn_sentences(source: str = "deck:talk", n: int = 10) -> Dict[str, Any]:
        return {"sentences": store.sentences(source, n, navi.recent_messages(80),
                                             navi.memory.recurring_mistakes(30))}

    @app.post("/api/learn/practice")
    def learn_practice(body: PracticeIn) -> Dict[str, Any]:
        try:
            store.practice(body.kind, body.accuracy)
        except ValueError:
            raise HTTPException(400, "kind")
        return {"summary": store.summary()}

    @app.get("/api/learn/scenarios/{sid}")
    def learn_scenario(sid: str) -> Dict[str, Any]:
        s = lc.scenario_by_id(sid)
        if not s:
            raise HTTPException(404, "scenario not found")
        return {**s, **{"record": store.scenarios.get(sid, {})}}

    @app.post("/api/learn/scenarios/{sid}/check")
    def learn_scenario_check(sid: str, body: StepIn) -> Dict[str, Any]:
        s = lc.scenario_by_id(sid)
        if not s or not 0 <= body.step < len(s["steps"]):
            raise HTTPException(404, "step not found")
        return check_step(s["steps"][body.step], body.answer[:1000])

    @app.post("/api/learn/scenarios/{sid}/done")
    def learn_scenario_done(sid: str, body: DoneIn) -> Dict[str, Any]:
        try:
            return {"record": store.scenario_done(sid, max(0, body.passed), max(0, body.total)),
                    "summary": store.summary()}
        except KeyError:
            raise HTTPException(404, "scenario not found")

    @app.post("/api/learn/settings")
    def learn_settings(body: SettingsIn) -> Dict[str, Any]:
        return {"settings": store.set_settings(body.model_dump(exclude_none=True))}
