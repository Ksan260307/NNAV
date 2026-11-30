"""スマホをコントローラーにする(QR コードで接続)。

PC の会話画面に QR コードを出し、同じ Wi-Fi のスマホで読み取ると、スマホが
「大きなマイクボタン + チャット欄」のコントローラー (remote.html) になる。

  * 音声認識は PC の会話画面が行う。スマホのボタンは PC のマイクを ON/OFF する。
    (スマホのブラウザは http の LAN アドレスではマイクを使わせてくれないため)
  * ナビの声はスマホから出す(スマホの「声」が ON の間、PC は読み上げない)。
    PC のマイクがスマホの声を拾わないよう、スマホが読み終えたら PC が聞き取りを再開する。
  * スマホからの接続は、QR に入れた合言葉 (トークン) を Cookie に移して確かめる。
    LAN からはコントローラーに必要な画面と API しか開けない(server.py の lan_guard)。
  * 起動時に --remote を付けたときだけ LAN に公開する。
"""

from __future__ import annotations

import hmac
import ipaddress
import os
import secrets
import socket
import threading
import time
from typing import Any, Dict, List, Optional

COOKIE = "navi_remote"
COOKIE_MAX_AGE = 30 * 24 * 3600
PHONE_SILENT_SEC = 90    # スマホの心拍(15 秒ごと)がこれより途絶えたら、声は PC に戻す


def is_loopback(host: Optional[str]) -> bool:
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def lan_addresses() -> List[str]:
    """この PC の LAN 側 IPv4 アドレス(よく使われる順)。"""
    found: List[str] = []
    try:
        # UDP の connect はパケットを送らない。外向きに使われるインターフェースを知るだけ
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    out: List[str] = []
    for a in found:
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or a in out:
            continue
        out.append(a)
    return out


def qr_svg(text: str) -> str:
    """QR コードの SVG(白地に黒。大きさは CSS で決める)。"""
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, border=2)
    svg = img.to_string(encoding="unicode")
    # mm 指定の幅・高さを外して、表示側で伸縮できるようにする
    head, rest = svg.split(">", 1)
    for attr in ("width", "height"):
        i = head.find(f' {attr}="')
        if i >= 0:
            j = head.find('"', i + len(attr) + 3)
            head = head[:i] + head[j + 1:]
    return head + ' role="img" aria-label="QR code">' + rest


class RemoteHub:
    """合言葉の管理と、PC の会話画面のマイク状態。"""

    def __init__(self, token_path: str, enabled: bool, port: int) -> None:
        self.enabled = enabled
        self.port = port
        self._path = token_path
        self._lock = threading.Lock()
        self._token = self._load_or_create()
        self.pc: Dict[str, Any] = {"conv": False, "listening": False, "busy": False,
                                   "error": "", "hidden": False}
        self.seq = 0             # PC の状態が変わるたびに増える(スマホが古い状態で上書きしないため)
        self.phone: Dict[str, Any] = {"speaker": False, "ts": 0.0}
        # 開いている画面の数(イベントの接続で数える。タイマーと違って裏のタブでも正確)
        self.pc_streams = 0
        self.phone_streams = 0

    # --- 合言葉 ----------------------------------------------------------
    def _load_or_create(self) -> str:
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                tok = f.read().strip()
            if len(tok) >= 16:
                return tok
        except OSError:
            pass
        return self._write(secrets.token_urlsafe(18))

    def _write(self, tok: str) -> str:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        with open(self._path, "w", encoding="utf-8") as f:
            f.write(tok)
        return tok

    @property
    def token(self) -> str:
        return self._token

    def check(self, tok: Optional[str]) -> bool:
        return bool(tok) and hmac.compare_digest(str(tok), self._token)

    def reissue(self) -> str:
        """合言葉を作り直す(読み取り済みのスマホは使えなくなる)。"""
        with self._lock:
            self._token = self._write(secrets.token_urlsafe(18))
            return self._token

    # --- 接続先 ----------------------------------------------------------
    def urls(self) -> List[str]:
        return [f"http://{a}:{self.port}/r/{self._token}" for a in lan_addresses()]

    def info(self) -> Dict[str, Any]:
        if not self.enabled:
            return {"enabled": False}
        urls = self.urls()
        return {"enabled": True, "urls": urls, "qr": qr_svg(urls[0]) if urls else ""}

    # --- PC 側のマイク状態 -----------------------------------------------
    def set_pc(self, conv: bool, listening: bool, busy: bool, error: str = "",
               hidden: bool = False) -> Dict[str, Any]:
        with self._lock:
            self.pc = {"conv": bool(conv), "listening": bool(listening), "busy": bool(busy),
                       "error": str(error), "hidden": bool(hidden)}
            self.seq += 1
            return self.pc_state()

    def attach(self, who: str, delta: int) -> None:
        """会話画面 (pc) / コントローラー (phone) のイベント接続が開いた(+1)・閉じた(-1)。"""
        with self._lock:
            if who == "pc":
                self.pc_streams = max(0, self.pc_streams + delta)
                if self.pc_streams == 0:   # 会話画面が全部閉じた = マイクも止まっている
                    self.pc = {"conv": False, "listening": False, "busy": False,
                               "error": "", "hidden": False}
                self.seq += 1
            else:
                self.phone_streams = max(0, self.phone_streams + delta)

    def pc_state(self) -> Dict[str, Any]:
        online = self.pc_streams > 0
        return {"conv": online and self.pc["conv"], "listening": online and self.pc["listening"],
                "busy": online and self.pc["busy"], "pc_online": online,
                "error": self.pc["error"] if online else "", "hidden": online and self.pc["hidden"],
                "seq": self.seq}

    # --- スマホ側(声を出すか) ---------------------------------------------
    def set_phone(self, speaker: bool, online: bool = True) -> bool:
        """スマホの状態を更新する。「スマホから声を出す」が切り替わったら True。"""
        with self._lock:
            before = self.phone_state()["phone_speaker"]
            self.phone = {"speaker": bool(speaker), "ts": time.time() if online else 0.0}
            return before != self.phone_state()["phone_speaker"]

    def phone_state(self) -> Dict[str, Any]:
        age = time.time() - self.phone["ts"] if self.phone["ts"] else None
        online = self.phone_streams > 0 and age is not None and age < PHONE_SILENT_SEC
        return {"phone_online": online, "phone_speaker": online and self.phone["speaker"]}
