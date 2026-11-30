"""常駐スレッド。旧エンジン (navi/daemon.py) の役割を引き継ぐ。

  * 睡眠     … 無操作が続くと、その日の会話を思い出として要約し、
               ナビの自己像を書き直す(人格がゆっくり育つ)
  * 自発発話 … NAVI 段階まで育つと、放っておかれたときに自分から話しかける
  * 気分     … 時間経過で元気が落ち、好奇心が溜まる
"""

from __future__ import annotations

import threading
import time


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
        idle = now - self.navi.mood.last_input_at
        self.navi.mood.tick(idle)

        if (idle >= self.cfg.sleep_idle_sec
                and self.navi.turns_since_sleep >= self.cfg.sleep_min_new_turns):
            self.navi.sleep()

        # 画面が開かれていないときに話しかけても届かない
        if (self.navi.bus.listeners() > 0
                and idle >= self.cfg.proactive_idle_sec
                and now - self.last_speak >= self.cfg.proactive_idle_sec):
            if self.navi.speak_up(idle):
                self.last_speak = now
