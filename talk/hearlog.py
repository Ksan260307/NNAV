"""聞き取りの記録(設定画面で ON にしたときだけ)。

声で話すたびに、録音と書き起こし(Whisper・Chrome・直したあとの文)を talk_data/hearing_log/ に残す。
会話画面の「聞き取りを直す」で正しい文を入れると、その記録に「正解」として付き、
設定画面と tools/asr_eval/personal_eval.py で、あなた自身の声での正確さ(単語誤り率)を測れる。
記録はこの PC の中だけに置き、いつでも消せる。件数が上限を超えたら古いものから消す。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from . import hearing

EXT = {"audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/webm": "webm",
       "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3"}
_ID = re.compile(r"^h\d{13}$")


class HearingLog:
    def __init__(self, directory: str, max_items: int = 200) -> None:
        self.dir = directory
        self.max_items = max(1, int(max_items))
        self._lock = threading.Lock()
        self._last = 0                  # 最後に付けた id の数(id は必ず増える)

    # ------------------------------------------------------------------
    def _json(self, lid: str) -> str:
        return os.path.join(self.dir, lid + ".json")

    def _read(self, lid: str) -> Optional[Dict[str, Any]]:
        if not _ID.match(lid or ""):
            return None
        try:
            with open(self._json(lid), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _write(self, item: Dict[str, Any]) -> None:
        os.makedirs(self.dir, exist_ok=True)
        tmp = self._json(item["id"]) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(item, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._json(item["id"]))

    def ids(self) -> List[str]:
        if not os.path.isdir(self.dir):
            return []
        return sorted(n[:-5] for n in os.listdir(self.dir) if n.endswith(".json") and _ID.match(n[:-5]))

    # ------------------------------------------------------------------
    def add(self, data: bytes, mime: str, result: Dict[str, Any], chrome: str = "", context: str = "") -> str:
        """録音と書き起こしを残す。記録の id を返す。"""
        with self._lock:
            # id は時刻(ミリ秒)。同じミリ秒に続いたときも、いちばん新しい記録より必ず後ろの id にする
            # (古い記録を消したあとに空いた id を使い直すと、新しい記録が古いほうに並んで消されてしまう)
            ids = self.ids()
            n = max(int(time.time() * 1000), self._last + 1, int(ids[-1][1:]) + 1 if ids else 0)
            self._last = n
            lid = f"h{n}"
            ext = EXT.get(mime.split(";")[0].strip().lower(), "webm")
            os.makedirs(self.dir, exist_ok=True)
            with open(os.path.join(self.dir, f"{lid}.{ext}"), "wb") as f:
                f.write(data)
            self._write({
                "id": lid, "ts": time.time(), "audio_file": f"{lid}.{ext}",
                "whisper": result.get("text", ""), "chrome": chrome[:1000], "final": "", "ref": "",
                "model": result.get("model", ""), "sec": result.get("sec"), "dur": result.get("dur"),
                "audio": result.get("audio", {}), "dropped": result.get("dropped", []),
                "context": context[:400],
            })
            self._trim()
            return lid

    def _trim(self) -> None:
        ids = self.ids()
        for lid in ids[: max(0, len(ids) - self.max_items)]:
            self._remove(lid)

    def _remove(self, lid: str) -> None:
        item = self._read(lid) or {}
        for name in (item.get("audio_file"), lid + ".json"):
            if name:
                try:
                    os.remove(os.path.join(self.dir, name))
                except OSError:
                    pass

    def update(self, lid: str, **fields: Any) -> bool:
        with self._lock:
            item = self._read(lid)
            if item is None:
                return False
            for k in ("final", "ref", "chrome"):
                if k in fields and isinstance(fields[k], str):
                    item[k] = fields[k][:1000]
            self._write(item)
            return True

    def get(self, lid: str) -> Optional[Dict[str, Any]]:
        return self._read(lid)

    def audio_path(self, lid: str) -> Optional[str]:
        item = self._read(lid)
        if not item:
            return None
        p = os.path.join(self.dir, item["audio_file"])
        return p if os.path.exists(p) else None

    def items(self, n: int = 50) -> List[Dict[str, Any]]:
        out = []
        for lid in reversed(self.ids()):
            item = self._read(lid)
            if item:
                out.append(item)
            if len(out) >= n:
                break
        return out

    def clear(self) -> int:
        with self._lock:
            ids = self.ids()
            for lid in ids:
                self._remove(lid)
            return len(ids)

    def summary(self) -> Dict[str, Any]:
        """正解(直した文)が付いた記録で、Whisper・Chrome・直したあとの文の単語誤り率を出す。"""
        items = [self._read(lid) for lid in self.ids()]
        items = [x for x in items if x]
        scored = [x for x in items if x.get("ref")]
        out: Dict[str, Any] = {"count": len(items), "with_ref": len(scored)}
        for key in ("whisper", "chrome", "final"):
            e = n = 0
            for x in scored:
                if x.get(key):
                    ee, nn = hearing.word_errors(x["ref"], x[key])
                    e += ee
                    n += nn
            out["wer_" + key] = round(e / n, 3) if n else None
        secs = [x["sec"] for x in items if isinstance(x.get("sec"), (int, float))]
        out["avg_sec"] = round(sum(secs) / len(secs), 2) if secs else None
        return out
