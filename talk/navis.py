"""複数のナビ: 作る・選ぶ・消す。

  保存先
    <data_dir>/navis.json      ナビの一覧(作った順)と、いま話しているナビ
    <data_dir>/                最初のナビ(id "main")の会話・記憶・性格・日記(前からの置き場所のまま)
    <data_dir>/navis/<id>/     2 体目からのナビの、同じ名前のファイル
    <data_dir>/navis/.trash/   消したナビ(すぐには消さず、ここへ移す)

  ナビごと: 会話と記憶・成長・気分 (state.json)、名前・性格・声 (profile.json)、設定の履歴、日記 (journal.jsonl)
  共有:     設定 (config.json)、学習 (learning.json: カードや XP は「あなた」のもの)、API キー、スマホの合言葉、
            聞き取りの記録、イベントの通知 (EventBus)

NaviHub は、いま話しているナビ(current)に属性をそのまま渡す。サーバ・常駐スレッド・キャラクター API は
hub を TalkNavi と同じように使えばよい(返事の途中のナビは、切り替えても最後まで返事をする)。
"""

from __future__ import annotations

import os
import random
import shutil
import threading
import time
from typing import Any, Dict, List

from pydantic import BaseModel

from . import persona
from .config import Config
from .growth import closeness
from .journal import atomic_write_json, read_json
from .navi import TalkNavi

PER_NAVI_FILES = {"state.json", "profile.json", "profile_history.json", "journal.jsonl", "local_state.json"}
MAIN = "main"
MAX_NAVIS = 12
# 新しいナビへ引き継ぐ「あなたについて」(名前・呼び方・目的・レベル・メモ・聞き取りの辞書)
USER_KEYS = ("user_name", "user_nickname", "user_name_reading", "user_about", "user_goal", "user_level", "vocab")


class NaviConfig:
    """ナビ 1 体ぶんの設定。設定値は全体の Config をそのまま使い(書き換えも全体に効く)、
    ナビごとのファイルだけ、そのナビのフォルダに置く。"""

    def __init__(self, base: Config, folder: str) -> None:
        object.__setattr__(self, "_base", base)
        object.__setattr__(self, "_folder", folder)

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_base"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_base"), name, value)

    def file(self, name: str) -> str:
        if name in PER_NAVI_FILES:
            folder = object.__getattribute__(self, "_folder")
            os.makedirs(folder, exist_ok=True)
            return os.path.join(folder, name)
        return object.__getattribute__(self, "_base").file(name)


class NaviHub:
    """複数のナビをまとめ、いま話しているナビに属性を渡す。"""

    def __init__(self, base: Config, main: TalkNavi) -> None:
        self._lock = threading.RLock()
        self.base = base
        self.path = os.path.join(base.data_dir, "navis.json")
        self.bus = main.bus                       # 通知はナビの間で共有(切り替えても画面の接続はそのまま)
        self.learning = main.learning             # 学習は「あなた」のもの
        self.loaded: Dict[str, TalkNavi] = {MAIN: main}
        d = read_json(self.path)
        items = [x for x in d.get("navis", []) if isinstance(x, dict) and isinstance(x.get("id"), str)]
        if not any(x["id"] == MAIN for x in items):
            items.insert(0, {"id": MAIN, "created": 0.0, "hue": 0})
        self.items: List[Dict[str, Any]] = items
        cur = d.get("current")
        self.current_id = cur if any(x["id"] == cur for x in items) else MAIN

    @classmethod
    def wrap(cls, navi: Any) -> "NaviHub":
        """TalkNavi 1 体から(すでに hub ならそのまま)。"""
        if isinstance(navi, NaviHub):
            return navi
        base = navi.cfg if isinstance(navi.cfg, Config) else navi.cfg._base
        return cls(base, navi)

    # --- いまのナビに渡す --------------------------------------------------
    def __getattr__(self, name: str) -> Any:
        # hub 自身の属性で見つからなかったものだけ、ここに来る
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.current, name)

    @property
    def current(self) -> TalkNavi:
        return self.get(self.current_id)

    def folder(self, nid: str) -> str:
        return self.base.data_dir if nid == MAIN else os.path.join(self.base.data_dir, "navis", nid)

    def get(self, nid: str) -> TalkNavi:
        with self._lock:
            navi = self.loaded.get(nid)
            if navi is not None:
                return navi
            if not any(x["id"] == nid for x in self.items):
                raise KeyError(nid)
            navi = TalkNavi(NaviConfig(self.base, self.folder(nid)), llm=self._llm_for_new())
            self._attach(navi)
            self.loaded[nid] = navi
            return navi

    def _llm_for_new(self) -> Any:
        llm = self.loaded[MAIN].llm
        # ローカル版の話し相手は会話の流れ(話題など)を覚えているので、ナビごとに分ける
        return type(llm)() if getattr(llm, "local", False) else llm

    def _attach(self, navi: TalkNavi) -> None:
        navi.bus = self.bus
        navi.learning = self.learning

    def _save(self) -> None:
        atomic_write_json({"current": self.current_id, "navis": self.items, "version": 1}, self.path)

    # --- 一覧・作る・選ぶ・消す -----------------------------------------------
    def info(self, nid: str) -> Dict[str, Any]:
        navi = self.get(nid)
        item = next(x for x in self.items if x["id"] == nid)
        msgs = [m for m in navi.history if m.get("role") == "user"]
        st = navi.stage()
        near = closeness(navi.mood.bond, len(navi.growth.days))
        return {"id": nid, "name": navi.name, "hue": int(item.get("hue", 0)), "created": item.get("created", 0.0),
                "turns": navi.growth.turns, "stage": st.code, "stage_name": st.name, "level": st.level,
                "closeness": near.key, "closeness_ja": near.ja, "days": len(navi.growth.days),
                "stars": navi.growth.best_star,
                "last": msgs[-1]["ts"] if msgs else 0.0, "preset": persona.match_preset(navi.profile),
                "voice": navi.profile.voice.summary(), "current": nid == self.current_id,
                "profile": navi.profile.profile[:80], "deletable": nid not in (MAIN, self.current_id)}

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self.info(x["id"]) for x in self.items]

    def create(self, name: str, preset: str = "", copy_user: bool = True, select: bool = True) -> Dict[str, Any]:
        name = persona.clean_name(name or "", persona.LIMITS["name"])
        if not name:
            raise ValueError("name")
        with self._lock:
            if len(self.items) >= MAX_NAVIS:
                raise OverflowError("too many")
            ids = {x["id"] for x in self.items}
            nid = ""
            while not nid or nid in ids:
                nid = "n" + "".join(random.choice("0123456789abcdef") for _ in range(6))
            used = {int(x.get("hue", 0)) for x in self.items}
            hue = next((h for h in (200, 300, 40, 120, 340, 260, 80, 160, 20, 280, 60, 180) if h not in used),
                       random.randrange(0, 360))
            self.items.append({"id": nid, "created": time.time(), "hue": hue})
            self._save()
            navi = self.get(nid)
            data: Dict[str, Any] = {"name": name}
            if copy_user:
                cur = self.current.profile.to_dict()
                data.update({k: cur[k] for k in USER_KEYS if k in cur})
            pr = persona.preset_by_id(preset)
            if pr:
                data.update(pr["s"])
                data["personality"] = dict(pr["p"])
            navi.set_profile(data, reason="create")
            navi.journal.record("navi_created", name=name, preset=preset or None)
            if select:
                self.select(nid)
            return self.info(nid)

    def select(self, nid: str) -> Dict[str, Any]:
        with self._lock:
            navi = self.get(nid)
            if nid != self.current_id:
                if self.current.busy():
                    raise RuntimeError("busy")
                self.current.save()
                self.current_id = nid
                self._save()
            info = self.info(nid)
        self.bus.publish({"type": "navi_switched", "id": nid, "name": navi.name, "hue": info["hue"]})
        return info

    def delete(self, nid: str) -> None:
        with self._lock:
            if nid == MAIN:
                raise PermissionError("main")
            if nid == self.current_id:
                raise RuntimeError("current")
            if not any(x["id"] == nid for x in self.items):
                raise KeyError(nid)
            navi = self.loaded.pop(nid, None)
            if navi is not None:
                navi.save()
            self.items = [x for x in self.items if x["id"] != nid]
            self._save()
            src = self.folder(nid)
            if os.path.isdir(src):                 # すぐには消さない(navis/.trash へ)
                trash = os.path.join(self.base.data_dir, "navis", ".trash")
                os.makedirs(trash, exist_ok=True)
                shutil.move(src, os.path.join(trash, f"{nid}-{int(time.time())}"))

    def save_all(self) -> None:
        with self._lock:
            for navi in self.loaded.values():
                navi.save()


class NewNavi(BaseModel):
    name: str
    preset: str = ""
    copy_user: bool = True


class Body(BaseModel):
    """本文のいらない操作も JSON の本文 {} を求める(CSRF 対策)。"""


def mount_navis(app: Any, hub: NaviHub, studio: Any = None) -> None:
    """ナビを作る・選ぶ・消す API(PC の画面から)。"""
    from fastapi import HTTPException

    def out() -> Dict[str, Any]:
        return {"current": hub.current_id, "navis": hub.list(), "max": MAX_NAVIS,
                "presets": [{"id": x["id"], "label": x["label"], "desc": x["desc"]} for x in persona.PRESETS]}

    def preload(info: Dict[str, Any]) -> None:
        """切り替えたナビの声を前もって読み込んでおく(PC で声を作るとき)。"""
        if studio is None:
            return
        try:
            voice = hub.current.profile.voice
            if voice.engine != "browser" and not studio.needs(voice):
                studio.preload(voice)
        except Exception:  # noqa: BLE001 - 声がなくても切り替えはできる
            pass

    @app.get("/api/navis")
    def navis_list() -> Dict[str, Any]:
        return out()

    @app.post("/api/navis")
    def navis_create(body: NewNavi) -> Dict[str, Any]:
        try:
            info = hub.create(body.name, body.preset, body.copy_user)
        except ValueError:
            raise HTTPException(400, "名前を書いてください")
        except OverflowError:
            raise HTTPException(409, f"ナビは {MAX_NAVIS} 体までです")
        except RuntimeError:
            raise HTTPException(409, "いまのナビが返事の途中です。返事が終わってから作ってください")
        preload(info)
        return {**out(), "created": info["id"]}

    @app.post("/api/navis/{nid}/select")
    def navis_select(nid: str, body: Body) -> Dict[str, Any]:
        try:
            info = hub.select(nid)
        except KeyError:
            raise HTTPException(404, "navi not found")
        except RuntimeError:
            raise HTTPException(409, "いまのナビが返事の途中です。返事が終わってから切り替えてください")
        preload(info)
        return out()

    @app.post("/api/navis/{nid}/delete")
    def navis_delete(nid: str, body: Body) -> Dict[str, Any]:
        try:
            hub.delete(nid)
        except KeyError:
            raise HTTPException(404, "navi not found")
        except PermissionError:
            raise HTTPException(409, "最初のナビは消せません")
        except RuntimeError:
            raise HTTPException(409, "いま話しているナビは消せません。ほかのナビに切り替えてから消してください")
        return out()
