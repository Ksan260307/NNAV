"""聞き取りの辞書: 音声認識が聞き間違えやすい言葉を、正しい言葉に直す。

ブラウザの音声認識 (en-US) は、日本語の名前などの固有名詞をよく聞き間違える
(例: Kyohei → Kelly)。そこで

  * 設定画面の「聞き取りの辞書」に「正しい言葉 = 聞き間違い, 聞き間違い」を書いておくと、
    声で話した文に出てきた聞き間違いをサーバで直してから Claude に渡す
  * 振り返りで Claude が「この語は○○の聞き間違い」と判断したものは、自動で辞書に足す
    (設定画面で確認・削除できる)
"""

from __future__ import annotations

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


def hint_words(entries: Iterable[Dict[str, Any]], user_name: str = "") -> List[str]:
    words = [user_name] if user_name else []
    words += [e["word"] for e in entries if e["word"] not in words]
    return words[:40]
