"""永続化: 出来事の日記 (WAL) + JSON スナップショット。

旧エンジン (navi/store.py) の考え方を引き継ぐ。

  talk_data/journal.jsonl  … 追記のみ。ナビが経験した出来事の時系列日記
  talk_data/state.json     … 現在の状態(成長・気分・記憶・直近の会話)

日記には「起きた出来事」(何を言われ、何と返し、何を覚えたか)を記録する。
スナップショットが壊れても、日記を読めば何があったかは辿れる。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional


class Journal:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def record(self, op: str, **fields: Any) -> None:
        rec = {"op": op, "ts": round(time.time(), 3)}
        rec.update(fields)
        line = json.dumps(rec, ensure_ascii=False)
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def tail(self, n: int = 50, ops: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        out: List[Dict[str, Any]] = []
        with self._lock:
            with open(self.path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        for line in reversed(lines):
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # 途中で電源が落ちた行は捨てる
            if ops and rec.get("op") not in ops:
                continue
            out.append(rec)
            if len(out) >= n:
                break
        return list(reversed(out))


def atomic_write_json(obj: Any, path: str) -> None:
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read_json(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        print(f"[System] {os.path.basename(path)} の読み込みに失敗 ({exc})。初期状態で起動します。")
        return {}
