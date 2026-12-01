"""学習画面の問題を作る(LLM を使わない)。クイズ・文法レッスンの練習・発音の聞き分けで同じ形を使う。

問題の形(画面の learn-more.js がそのまま表示する)
  choice  選ぶ。prompt = 大きく出す文 / q = 空欄つきの文(___)/ say = 読み上げる文 / hidden = 文字を出さない
          ja = 日本語のヒント / options / answer = 正しい番号 / why = 説明 / full = 答えの文(あとで ▶ できる)
          meanings = 選択肢の意味(聞き分け)
  order   並べる。tokens = ばらばらの単語 / answer = 正しい順の文(最後の記号を除く)/ end = 最後の記号
  fix     間違いを直す。q = 間違った文 / answer / alts
  speak   英語で言う。ja / answer / alts / seconds = 制限時間(瞬間英作文。0 なら時間制限なし)
"""

from __future__ import annotations

import random
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import learn_content as lc
from . import learn_lessons as ll

KINDS = ("mix", "meaning", "listen", "order", "cloze", "instant", "pairs")
KIND_LABEL = {"meaning": "意味", "listen": "聞き取り", "order": "並べ替え", "cloze": "穴埋め", "instant": "瞬間英作文",
              "pairs": "聞き分け", "mix": "おまかせ"}
PREPS = ("in", "on", "at", "to", "for", "with", "about", "from", "of", "by")
_SKIP = {"the", "and", "you", "your", "are", "was", "were", "this", "that", "have", "has", "had", "its", "it's",
         "i'm", "i'll", "i've", "i'd", "don't", "can't", "isn't", "what", "it", "is", "be", "do", "does", "did"}


def _word(tok: str) -> Tuple[str, str, str]:
    """「(again?」→ ("(", "again", "?")"""
    m = re.match(r"^([^A-Za-z']*)([A-Za-z][A-Za-z'-]*)([^A-Za-z']*)$", tok)
    return (m.group(1), m.group(2), m.group(3)) if m else ("", "", tok)


def order_question(en: str, ja: str, rng: random.Random, label: str = "日本語に合うように並べる") -> Dict[str, Any]:
    text = " ".join(en.split())
    end = text[-1] if text and text[-1] in ".?!" else ""
    body = text[:-1] if end else text
    tokens = body.split()
    shuffled = tokens[:]
    if len(set(tokens)) > 1:
        for _ in range(30):
            rng.shuffle(shuffled)
            if shuffled != tokens:
                break
    return {"type": "order", "ja": ja, "answer": body, "end": end, "tokens": shuffled, "full": text, "label": label}


def prepare_drill(d: Dict[str, Any], rng: random.Random) -> Dict[str, Any]:
    """文法レッスンの練習問題を、画面に出す形にする。"""
    t = d["type"]
    if t == "choice":
        return {"type": "choice", "q": d["q"], "ja": d.get("ja", ""), "options": d["options"], "answer": d["answer"],
                "why": d.get("why", ""), "full": ll.drill_sentence(d), "label": "空欄に入る語は?"}
    if t == "order":
        return order_question(d["answer"], d.get("ja", ""), rng)
    if t == "fix":
        return {"type": "fix", "q": d["q"], "answer": d["answer"], "alts": d.get("alts", []), "label": "間違いを直して言う・書く"}
    return {"type": "speak", "ja": d["ja"], "answer": d["answer"], "alts": d.get("alts", []), "seconds": 0,
            "label": "英語で言う"}


def lesson_for_client(lesson: Dict[str, Any], rng: Optional[random.Random] = None) -> Dict[str, Any]:
    rng = rng or random.Random()
    return {**{k: v for k, v in lesson.items() if k not in ("drills", "match")},
            "drills": [prepare_drill(d, rng) for d in lesson["drills"]]}


def pool_for(source: str, cards: Sequence[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """クイズに使う (英語, 日本語) の組。"""
    pool: List[Tuple[str, str]] = []
    if source.startswith("deck:"):
        pool = [(en, ja) for en, ja, _ in lc.items(lc.deck_by_id(source[5:]))]
    elif source.startswith("level:"):
        pool = [(en, ja) for d in lc.DECKS if d.get("level") == source[6:] for en, ja, _ in lc.items(d)]
    elif source == "cards":
        pool = [(c["back"], c.get("ja", "")) for c in cards if c.get("kind") in ("phrase", "repeat") and c.get("ja")]
    elif source == "lessons":
        for lesson in ll.LESSONS:
            pool += [(en, ja) for en, ja in lesson["examples"]]
            pool += [(d["answer"], d["ja"]) for d in lesson["drills"] if d["type"] in ("speak", "order")]
    elif source == "scenes":
        pool = [(st["model"], st["task"]) for sc in lc.SCENARIOS for st in sc["steps"] if not st.get("free")]
    else:
        pool = [(en, ja) for d in lc.DECKS for en, ja, _ in lc.items(d)]
    seen, out = set(), []
    for en, ja in pool:
        if en and en not in seen:
            seen.add(en)
            out.append((en, ja))
    return out


def _options(answer: str, others: Sequence[str], rng: random.Random, n: int = 4) -> Tuple[List[str], int]:
    cand = [o for o in dict.fromkeys(others) if o and o != answer]
    rng.shuffle(cand)
    opts = cand[:n - 1] + [answer]
    rng.shuffle(opts)
    return opts, opts.index(answer)


def _meaning(en: str, ja: str, pool: List[Tuple[str, str]], rng: random.Random) -> Dict[str, Any]:
    if rng.random() < 0.5:
        opts, ans = _options(ja, [j for _, j in pool], rng)
        return {"type": "choice", "prompt": en, "say": en, "options": opts, "answer": ans, "full": en, "label": "意味は?"}
    opts, ans = _options(en, [e for e, _ in pool], rng)
    return {"type": "choice", "prompt": ja, "options": opts, "answer": ans, "full": en, "en_options": True,
            "label": "英語では?"}


def _listen(en: str, ja: str, pool: List[Tuple[str, str]], rng: random.Random) -> Dict[str, Any]:
    n = len(en.split())
    near = [e for e, _ in pool if e != en and abs(len(e.split()) - n) <= 2]
    if len(near) < 3:
        near = [e for e, _ in pool if e != en]
    opts, ans = _options(en, near, rng)
    return {"type": "choice", "say": en, "hidden": True, "ja": "", "options": opts, "answer": ans, "full": en,
            "en_options": True, "label": "聞こえた文は?", "after_ja": ja}


def _cloze(en: str, ja: str, pool: List[Tuple[str, str]], rng: random.Random) -> Optional[Dict[str, Any]]:
    toks = en.split()
    preps, words = [], []
    for i, t in enumerate(toks):
        pre, w, post = _word(t)
        lw = w.lower()
        if not w or i == 0 and lw != w:
            continue
        if lw in PREPS:
            preps.append(i)
        elif len(w) >= 4 and lw not in _SKIP and w == lw:
            words.append(i)
    if not preps and not words:
        return None
    use_prep = bool(preps) and (not words or rng.random() < 0.5)
    i = rng.choice(preps if use_prep else words)
    pre, w, post = _word(toks[i])
    if use_prep:
        others = [p for p in PREPS if p != w.lower()]
        rng.shuffle(others)
        opts, ans = _options(w, others, rng)
    else:
        bag = [_word(t)[1].lower() for e, _ in pool if e != en for t in e.split()]
        near = [b for b in bag if b and b != w.lower() and abs(len(b) - len(w)) <= 2 and b not in _SKIP and b not in PREPS]
        opts, ans = _options(w, near or [b for b in bag if b and b != w.lower()], rng)
    q = " ".join(toks[:i] + [pre + "___" + post] + toks[i + 1:])
    return {"type": "choice", "q": q, "ja": ja, "options": opts, "answer": ans, "full": en, "en_options": True,
            "label": "空欄に入る語は?"}


def _instant(en: str, ja: str) -> Dict[str, Any]:
    n = len(en.split())
    return {"type": "speak", "ja": ja, "answer": en, "alts": [], "seconds": int(min(15, max(5, 3 + 0.7 * n))),
            "label": "英語で言う(瞬間英作文)"}


def pair_questions(group: str, n: int, rng: random.Random) -> List[Dict[str, Any]]:
    groups = [ll.pair_group(group)] if ll.pair_group(group) else ll.PAIRS
    items = [(g, p) for g in groups for p in g["pairs"]]
    rng.shuffle(items)
    out = []
    for k in range(n):
        g, (w1, w2, m1, m2) = items[k % len(items)]
        ans = rng.randrange(2)
        out.append({"type": "choice", "say": (w1, w2)[ans], "hidden": True, "options": [w1, w2], "meanings": [m1, m2],
                    "answer": ans, "full": (w1, w2)[ans], "en_options": True, "pair": True, "group": g["id"],
                    "tip": g["tip"], "label": f"どちらが聞こえた?({g['title']})"})
    return out


def make_quiz(kind: str, source: str, n: int, cards: Sequence[Dict[str, Any]] = (),
              rng: Optional[random.Random] = None) -> List[Dict[str, Any]]:
    """クイズの問題 n 問。作れないときは空。"""
    rng = rng or random.Random()
    n = max(1, min(int(n), 30))
    if kind == "pairs":
        return pair_questions(source, n, rng)
    pool = pool_for(source, cards)
    if kind in ("meaning", "listen", "mix") and len(pool) < 4:
        return []
    if kind == "order":
        pool = [p for p in pool if 3 <= len(p[0].split()) <= 12 and p[1]]
    if kind == "instant":
        pool = [p for p in pool if p[1]]
    picked = pool[:]
    rng.shuffle(picked)
    out: List[Dict[str, Any]] = []
    kinds = ("meaning", "listen", "order", "cloze")
    for en, ja in picked:
        if len(out) >= n:
            break
        k = kinds[len(out) % len(kinds)] if kind == "mix" else kind
        if k == "meaning":
            out.append(_meaning(en, ja, pool, rng))
        elif k == "listen":
            out.append(_listen(en, ja, pool, rng))
        elif k == "order":
            if 3 <= len(en.split()) <= 12:
                out.append(order_question(en, ja, rng))
        elif k == "cloze":
            q = _cloze(en, ja, pool, rng)
            if q:
                out.append(q)
        elif k == "instant":
            out.append(_instant(en, ja))
    return out
