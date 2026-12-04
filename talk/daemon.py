"""常駐スレッド。旧エンジン (navi/daemon.py) の役割を引き継ぐ。

  * 睡眠     … 無操作が続くと、その日の会話を思い出として要約し、
               ナビの自己像を書き直す(人格がゆっくり育つ)。
               眠れなかったら(Claude に届かないなど)、間をあけてから試し直す
  * やり直し … 失敗した振り返りを、静かなときに 1 本ずつやり直す
  * 自発発話 … PARTNER 段階から気にかけている予定を聞きに来て、NAVI 段階まで育つと、
               放っておかれたときに自分から話しかける。夜(quiet_hours)と「おやすみ」のあとは話しかけない。
               話しかけても続けて返事がなかったら、次はもっと間をあける(proactive_wait)
  * 気分     … 時間経過で元気が落ち、好奇心が溜まる(経過時間で計算する)
"""

from __future__ import annotations

import threading
import time
from datetime import datetime

from . import memory_rules as rules


class NaviDaemon(threading.Thread):
    def __init__(self, navi):
        super().__init__(name="navi-daemon", daemon=True)
        self.navi = navi
        self.cfg = navi.cfg
        self._stopev = threading.Event()
        self.last_speak = 0.0

    def stop(self) -> None:
        self._stopev.set()

    def run(self) -> None:  # pragma: no cover - 時間依存
        while not self._stopev.wait(self.cfg.daemon_tick_sec):
            try:
                self.tick()
            except Exception as exc:
                self.navi.bus.publish({"type": "notice",
                                       "message": f"[daemon] {type(exc).__name__}: {exc}"})

    def tick(self, now: float | None = None) -> None:
        now = now or time.time()
        idle = self.navi.idle_tick(now)

        if (idle >= self.cfg.sleep_idle_sec
                and self.navi.turns_since_sleep >= self.cfg.sleep_min_new_turns
                and now >= getattr(self.navi, "sleep_retry_at", 0.0)):
            self.navi.sleep()

        # 失敗した振り返りは、会話が途切れているときにやり直す(返事の邪魔をしない)
        if idle >= 60 and getattr(self.navi, "unreflected", None) and not self.navi.busy():
            self.navi.retry_reflections(now)

        # 画面が開かれていないときに話しかけても届かない。夜(quiet_hours)は話しかけない
        quiet = rules.in_hours(datetime.fromtimestamp(now).hour, getattr(self.cfg, "quiet_hours", ""))
        wait = self.cfg.proactive_idle_sec
        if hasattr(self.navi, "proactive_wait"):
            wait = self.navi.proactive_wait(wait)
        if (not quiet and self.navi.bus.listeners() > 0
                and idle >= wait
                and now - self.last_speak >= wait):
            if self.navi.speak_up(idle):
                self.last_speak = now
