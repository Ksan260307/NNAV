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
import unicodedata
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
    text = unaccent(text)
    segments = [[unaccent(c) for c in seg] for seg in segments]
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


# ---------------------------------------------------------------------------
# 聞き取りの改善(2026-12): アクセント記号・ナビ自身の声・直した文から覚える・記憶の固有名詞
# ---------------------------------------------------------------------------
def unaccent(text: str) -> str:
    """ローマ字の上のアクセント記号を外す(Whisper が名前を Kyuhé と書くことがある)。
    日本語の濁点などはそのまま残す。"""
    out: List[str] = []
    latin = False
    for ch in unicodedata.normalize("NFD", text):
        if unicodedata.combining(ch):
            if latin:
                continue
        else:
            latin = ch.isascii() and ch.isalpha()
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def _plain_words(text: str) -> List[str]:
    return re.sub(r"[^a-z0-9' ]+", " ", unaccent(text).lower().replace("’", "'")).split()


def is_echo(text: str, reply: str, min_words: int = 3, ratio: float = 0.8) -> bool:
    """聞き取った文が、直前のナビの発言をマイクが拾ったものか(言葉の 8 割以上が同じ順で含まれる)。
    ナビが話している最中に聞き取っていたときだけ使う(言われた表現をまねて練習することもあるため)。"""
    a, b = _plain_words(text), _plain_words(reply)
    if len(a) < min_words or not b:
        return False
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    same = sum(m.size for m in sm.get_matching_blocks())
    return same / len(a) >= ratio


# 日本語をローマ字で書いた語らしいか: l・v・x・q・th などがなく、母音か n で終わり、母音が多く、
# 子音が 4 つ以上続かない(話し言葉では「tskarimasta」のように母音が落ちるので 3 つまでは許す)。
# 英語の単語にもこう読めるものはあるので、長い語(6 文字以上)が多いことと、
# Whisper の自信のなさ(avg_logprob)を合わせて判断する
_NOT_ROMAJI = re.compile(r"[lvxq]|c(?!h)|th|ph|wh|ck|gh|[^aiueo]{4,}")
_ENGLISH_OK = {"banana", "tomato", "potato", "karaoke", "tsunami", "kimono", "origami", "sushi", "ramen",
               "anime", "manga", "hawaii", "tokyo", "osaka", "kyoto", "nagoya", "yokohama", "sapporo",
               "hokkaido", "okinawa", "japanese", "piano", "radio", "video", "studio", "ninety"}


def _romaji_like(w: str) -> bool:
    if _NOT_ROMAJI.search(w) or not re.search(r"[aiueon]$", w):
        return False
    return sum(ch in "aiueo" for ch in w) / len(w) >= 0.35


def looks_like_japanese(text: str, avg_logprob: float = 0.0, known: Iterable[str] = ()) -> bool:
    """英語のモデルが日本語の声を書き起こすと、「Kyuwachottotskarimasta」のようなローマ字になる。
    その文らしいか(ナビに「日本語かもしれない」と伝えるため。送るのはやめない)。"""
    skip = _ENGLISH_OK | {k.lower() for k in known if k}      # 名前・辞書の言葉は日本語の語でもよい
    words = [w for w in _plain_words(text) if len(w) >= 6 and w not in skip]
    if not words or avg_logprob > -0.6:
        return False
    romaji = [w for w in words if _romaji_like(w)]
    return len(romaji) * 2 > len(words)


def learn_from_fix(entries: List[Dict[str, Any]], heard: str, meant: str) -> List[Tuple[str, str]]:
    """聞き取った文と、あなたが直した文を比べて、置き換わった語句(4 語まで)を辞書に覚える。"""
    a, b = heard.split(), meant.split()
    learned: List[Tuple[str, str]] = []
    sm = difflib.SequenceMatcher(a=[_plain_words(x)[0] if _plain_words(x) else x for x in a],
                                 b=[_plain_words(x)[0] if _plain_words(x) else x for x in b], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace":
            continue
        h = " ".join(a[i1:i2]).strip(".,!?;:")
        m = " ".join(b[j1:j2]).strip(".,!?;:")
        if 0 < len(h.split()) <= 4 and 0 < len(m.split()) <= 4 and learn(entries, h, m):
            learned.append((h, m))
    return learned


_COMMON_CAPS = {"I", "I'm", "I've", "I'd", "I'll", "OK", "Okay", "Yes", "No", "The", "A", "An", "My", "It",
                "This", "That", "We", "You", "He", "She", "They", "Mr", "Mrs", "Ms", "Dr"}


def proper_nouns(texts: Iterable[str], limit: int = 15) -> List[str]:
    """記憶した事実(「friend: Takumi」「hometown: Saitama」など)から、名前らしい言葉を取り出す。"""
    out: List[str] = []
    for t in texts:
        for w in re.findall(r"(?<![A-Za-z])[A-Z][a-zA-Z'\-]{1,30}(?![A-Za-z])", str(t)):
            if w not in _COMMON_CAPS and w.lower() not in (x.lower() for x in out):
                out.append(w)
                if len(out) >= limit:
                    return out
    return out


# ---------------------------------------------------------------------------
# 単語誤り率 (WER): 聞き取りの記録と評価 (tools/asr_eval) で同じ数え方をする
# ---------------------------------------------------------------------------
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SAME = {"ok": "okay", "mr": "mister", "mrs": "missus", "&": "and", "uh": "", "um": "", "hmm": "",
         "alright": "all right", "gonna": "going to", "wanna": "want to"}


def number_words(n: int) -> str:
    """数字を英語の読み方に(1992 → nineteen ninety two, 15000 → fifteen thousand)。"""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + number_words(n % 100))
    if 1100 <= n <= 1999 or 2010 <= n <= 2099:
        hi, lo = divmod(n, 100)
        return number_words(hi) + " " + ("hundred" if lo == 0 else
                                         ("oh " + _ONES[lo] if lo < 10 else number_words(lo)))
    if n < 1_000_000:
        return number_words(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + number_words(n % 1000))
    return str(n)


def _number_token(m: "re.Match[str]") -> str:
    s = m.group(0)
    t = re.match(r"^(\d{1,2})[:.](\d{2})$", s)        # 6:30 / 6.30 → six thirty
    if t:
        h, mi = int(t.group(1)), int(t.group(2))
        return number_words(h) + ("" if mi == 0 else " " + ("oh " + _ONES[mi] if mi < 10 else number_words(mi)))
    s = s.replace(",", "")
    return number_words(int(s)) if s.isdigit() else s


def wer_words(s: str) -> List[str]:
    """比べるための単語列: 小文字・句読点なし・数字は読み方に・表記の揺れをそろえる。"""
    s = unaccent(str(s)).lower().replace("’", "'").replace("-", " ")
    s = re.sub(r"\d[\d,]*(?:[:.]\d{2})?", _number_token, s)
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    out: List[str] = []
    for w in s.split():
        w = _SAME.get(w.strip("'"), w.strip("'"))
        out.extend(w.split())
    return out


def word_errors(ref: str, hyp: str) -> Tuple[int, int]:
    """(誤りの数, 正解の単語数)。誤り = 置き換わった・抜けた・増えた単語。"""
    r, h = wer_words(ref), wer_words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev = cur
    return d[len(h)], len(r)
