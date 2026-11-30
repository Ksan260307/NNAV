"""聞き取りの辞書: 音声認識が聞き間違えやすい言葉を、正しい言葉に直す。

ブラウザの音声認識 (en-US) は、日本語の名前などの固有名詞をよく聞き間違える
(例: Kyohei → Kelly)。そこで

  * 設定画面の「聞き取りの辞書」に「正しい言葉 = 聞き間違い, 聞き間違い」を書いておくと、
    声で話した文に出てきた聞き間違いをサーバで直してから Claude に渡す
  * 振り返りで Claude が「この語は○○の聞き間違い」と判断したものは、自動で辞書に足す
    (設定画面で確認・削除できる)
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, Iterable, List, Tuple

MAX_ENTRIES = 80
MAX_HEARD = 12


def _clean(s: Any) -> str:
    return " ".join(str(s or "").strip().split())[:60]


def normalize(entries: Any) -> List[Dict[str, Any]]:
    """画面・ファイルから来た辞書を整える。[{word, heard: [..], learned}]"""
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(entries, list):
        return []
    for e in entries:
        if not isinstance(e, dict):
            continue
        word = _clean(e.get("word"))
        if not word:
            continue
        heard_raw = e.get("heard") or []
        if isinstance(heard_raw, str):
            heard_raw = heard_raw.split(",")
        cur = out.setdefault(word.lower(), {"word": word, "heard": [],
                                            "learned": bool(e.get("learned"))})
        cur["learned"] = cur["learned"] and bool(e.get("learned"))
        for h in heard_raw:
            h = _clean(h)
            if h and h.lower() != word.lower() and h.lower() not in (x.lower() for x in cur["heard"]):
                cur["heard"].append(h)
        del cur["heard"][MAX_HEARD:]
    return list(out.values())[:MAX_ENTRIES]


def parse_text(text: str) -> List[Dict[str, Any]]:
    """設定画面のテキスト「Kyohei = Kelly, Kyo hey」(1 行 1 語)を辞書にする。"""
    entries = []
    for line in str(text or "").splitlines():
        if "=" in line:
            word, heard = line.split("=", 1)
        else:
            word, heard = line, ""
        entries.append({"word": word, "heard": heard.split(","), "learned": False})
    return normalize(entries)


def _pattern(phrase: str) -> "re.Pattern[str]":
    # 単語の途中では直さない(Kelly → Kyohei でも Kellyanne は直さない)
    words = [re.escape(w) for w in phrase.split()]
    return re.compile(r"(?<![\w'])" + r"\s+".join(words) + r"(?![\w'])", re.IGNORECASE)


def apply(text: str, entries: Iterable[Dict[str, Any]]) -> Tuple[str, List[Tuple[str, str]]]:
    """聞き間違いを直す。(直した文, [(聞き間違い, 正しい言葉)]) を返す。長い語句から先に直す。"""
    pairs = [(h, e["word"]) for e in entries for h in e.get("heard", []) if h]
    pairs.sort(key=lambda p: -len(p[0]))
    fixes: List[Tuple[str, str]] = []
    for heard, word in pairs:
        new, n = _pattern(heard).subn(word, text)
        if n:
            fixes.append((heard, word))
            text = new
    return text, fixes


def learn(entries: List[Dict[str, Any]], heard: str, meant: str) -> bool:
    """振り返りで見つかった聞き間違いを辞書に足す。足したら True。"""
    heard, meant = _clean(heard), _clean(meant)
    if not heard or not meant or heard.lower() == meant.lower():
        return False
    if len(heard.split()) > 4 or len(meant.split()) > 4:
        return False                      # 文ごとの言い間違いは対象外(語句だけ)
    for e in entries:
        if any(h.lower() == heard.lower() for h in e["heard"]):
            return False                  # 既に別の言葉への直し方がある
    for e in entries:
        if e["word"].lower() == meant.lower():
            if len(e["heard"]) >= MAX_HEARD:
                return False
            e["heard"].append(heard)
            return True
    if len(entries) >= MAX_ENTRIES:
        return False
    entries.append({"word": meant, "heard": [heard], "learned": True})
    return True


def _has_word(text: str, word: str) -> bool:
    return bool(_pattern(word).search(text))


def choose(segments: List[List[str]], words: Iterable[str]) -> Tuple[str, List[Tuple[str, str]]]:
    """音声認識の候補から文を組み立てる。区間ごとに、知っている言葉(名前・辞書)を多く含む候補を選ぶ。

    Chrome は 1 番目の候補で「Kim hey」と聞き間違えても、3 番目に「kyohei」を出していることがよくある
    (評価: tools/asr_eval)。同じ数なら 1 番目を使う。(組み立てた文, [(1 番目の語句, 選んだ語句)])。
    """
    words = [w for w in words if w]
    out, swaps = [], []
    for seg in segments:
        cands = [" ".join(str(c).split()) for c in seg[:3] if str(c).strip()]
        if not cands:
            continue
        cands += _near_candidates(cands, words)
        best = max(range(len(cands)), key=lambda k: (sum(_has_word(cands[k], w) for w in words), -k))
        if best:
            a, b = cands[0].split(), cands[best].split()
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=[x.lower() for x in a],
                                                              b=[x.lower() for x in b]).get_opcodes():
                if op != "equal":
                    swaps.append((" ".join(a[i1:i2]), " ".join(b[j1:j2])))
        out.append(cands[best])
    return " ".join(out), swaps


def _near(span: str, word: str) -> bool:
    """span が word と 1 文字ほどしか違わない音か(takumai ≒ Takumi)。最初の音は同じであること。"""
    a, b = _sound_key(span), _sound_key(word)
    return bool(a) and len(b) >= 4 and a[0] == b[0] and _distance(a, b) <= max(1, len(b) // 5)


def _near_candidates(cands: List[str], words: List[str]) -> List[str]:
    """候補どうしで食い違う語句が、知っている言葉に近い音なら、1 番目の候補のその部分を置き換えた文を作る。

    聞き取りが割れている所だけを見るので、ふつうの英単語を固有名詞に置き換えてしまうことは少ない。
    """
    top = cands[0].split()
    extra: List[str] = []
    for alt in cands:
        toks = alt.split()
        ops = difflib.SequenceMatcher(a=[x.lower() for x in top], b=[x.lower() for x in toks]).get_opcodes()
        for op, i1, i2, j1, j2 in ops:
            if op == "equal" and alt is not cands[0]:
                continue
            spans = [(i1, i2, " ".join(toks[j1:j2]))] if alt is not cands[0] else \
                [(i, i + 1, top[i]) for i in range(len(top))]
            for s1, s2, span in spans:
                if not span or len(span.split()) > 2:
                    continue
                for w in words:
                    if not _has_word(span, w) and _near(span, w):
                        new = " ".join(top[:s1] + [w] + top[s2:])
                        if new not in cands and new not in extra:
                            extra.append(new)
    return extra[:3]


def _sound_key(s: str) -> str:
    """名前の音の比べやすい形(綴りの揺れを寄せる)。"""
    s = re.sub(r"[^a-z]", "", s.lower())
    for a, b in (("ph", "f"), ("ck", "k"), ("c", "k"), ("q", "k"), ("y", "i"), ("ee", "i"),
                 ("ey", "ei"), ("ay", "ei"), ("ou", "o"), ("oo", "u"), ("w", "u")):
        s = s.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", s)


def _distance(a: str, b: str) -> int:
    d = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(b) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
            prev = cur
    return d[len(b)]


NAME_SLOT = re.compile(r"\b(my name is|my name's|i'm|i am|call me|this is|it's)\s+([A-Za-z']+(?:\s+[A-Za-z']+)?)",
                       re.IGNORECASE)


def fix_name(text: str, user_name: str) -> Tuple[str, List[Tuple[str, str]]]:
    """「my name is ○○」「I'm ○○」の ○○ が、あなたの名前に似た音なら名前に直す(Kim hey → Kyohei)。"""
    if not user_name:
        return text, []
    key = _sound_key(user_name)
    if len(key) < 3:
        return text, []
    fixes: List[Tuple[str, str]] = []

    def repl(m: "re.Match[str]") -> str:
        head, tail = m.group(1), m.group(2)
        toks = tail.split()
        for n in (2, 1):                     # 2 語 (Kim hey) → 1 語 (Kimhey) の順に試す
            if len(toks) < n:
                continue
            span = " ".join(toks[:n])
            if span.lower() == user_name.lower():
                return m.group(0)
            cand = _sound_key(span)
            if cand and _distance(cand, key) <= max(1, len(key) // 4) and cand[0] == key[0]:
                fixes.append((span, user_name))
                return f"{head} {user_name}" + ("" if n == len(toks) else " " + " ".join(toks[n:]))
        return m.group(0)

    return NAME_SLOT.sub(repl, text), fixes


def canon(text: str, words: Iterable[str]) -> str:
    """知っている言葉の大文字小文字をそろえる(kyohei → Kyohei)。"""
    for w in words:
        if w:
            text = _pattern(w).sub(w, text)
    return text


def clean_voice(text: str, segments: List[List[str]], entries: List[Dict[str, Any]],
                user_name: str) -> Tuple[str, List[Tuple[str, str]]]:
    """声の入力を直す: 候補の選び直し → 辞書 → 名前の位置 → 表記をそろえる。"""
    words = hint_words(entries, user_name)
    fixes: List[Tuple[str, str]] = []
    if segments:
        text, swaps = choose(segments, words)
        fixes += swaps
    text, f2 = apply(text, entries)
    text, f3 = fix_name(text, user_name)
    return canon(text, words), [(a, canon(b, words)) for a, b in fixes + f2 + f3]


def hint_words(entries: Iterable[Dict[str, Any]], user_name: str = "") -> List[str]:
    words = [user_name] if user_name else []
    words += [e["word"] for e in entries if e["word"] not in words]
    return words[:40]
