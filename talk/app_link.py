"""スマホのアプリ(android/)とつなぐ口。

会話画面の 📱 で「アプリとつなぐ」を ON にしたときだけ、家の Wi-Fi と Tailscale の番地に、
画面とは別の番号(port + 1000)の口を開く。そこで答えるのは次の 3 つだけ。

  GET  /pair        QR コードの行き先。アプリを開いて合言葉を渡す案内(合言葉は # の後ろなので、ここには届かない)
  GET  /api/hello   整理券(1 回かぎり)を渡す
  POST /api/call    アプリからの頼み。中身は暗号。開けられたら、このサーバの API をそのまま呼んで、返事を暗号で返す

  * 合言葉は送らない。合言葉から作った鍵(行きと帰りで別)で中身を AES-256-GCM で包むので、
    合言葉を知らない相手は読めず、作れない。鍵の合わない PC(なりすまし)の返事は、アプリが読めない
  * 整理券と順番も一緒に封じるので、使い回し・差し替え・途中で切れたのが分かる
  * 頼みは「POST /api/chat」のような HTTP の形のまま通す。画面も声も API も PC にあるものをそのまま使うので、
    画面を直したときに、アプリを作り直さなくてよい

包み方は android/app/src/io/github/ksan260307/nnav/Link.java と同じ(tools/app_link_test.py で、両方をつないで確かめる)。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import unquote

from .remote import lan_addresses, qr_svg

PORT_STEP = 1000                 # 口の番号 = 画面の番号 + これ(config.json の app_port で変えられる)
TICKET_LIFE = 600                # 整理券の期限(秒)
MAX_ASK = 12_000_000             # 1 回の頼みの大きさ(録音の上限 8MB + 余裕)
LOOK_AGAIN = 30                  # 番地が変わっていないか見直す間隔(秒)
MAX_LINES = 64                   # 1 つの口で同時につなげる数

# アプリからは開けない所。つなぐ設定と API キーは PC の前でだけ変えられる。コントローラーは別の入口がある
CLOSED = ("/api/app", "/api/apikeys", "/api/remote/", "/r/", "/v1/")
METHODS = {"GET", "POST", "PUT", "DELETE"}
PAIR_FILES = {"/pair": ("pair.html", "text/html; charset=utf-8"),
              "/assets/pair.js": ("assets/pair.js", "text/javascript; charset=utf-8"),
              "/assets/remote-icon.svg": ("assets/remote-icon.svg", "image/svg+xml")}
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
SAFE = [(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"),
        (b"content-security-policy", b"default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src 'self'; "
                                     b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'")]

Send = Callable[[Dict[str, Any]], Awaitable[None]]
Receive = Callable[[], Awaitable[Dict[str, Any]]]


class Refused(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


# ---------------------------------------------------------------------------
# 暗号
# ---------------------------------------------------------------------------
def crypto_ready() -> bool:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
    except Exception:  # noqa: BLE001 - 入っていない・壊れている
        return False
    return True


def key_for(word: str, way: str) -> bytes:
    """way = "app"(アプリ → PC)/ "pc"(PC → アプリ)"""
    return hmac.new(word.encode(), b"nnav/" + way.encode(), hashlib.sha256).digest()


def seal(key: bytes, mark: str, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    iv = os.urandom(12)
    return iv + AESGCM(key).encrypt(iv, data, mark.encode())


def unseal(key: bytes, mark: str, sealed: bytes) -> Optional[bytes]:
    """開けられなければ None"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(sealed) < 28:
        return None
    try:
        return AESGCM(key).decrypt(sealed[:12], sealed[12:], mark.encode())
    except Exception:  # noqa: BLE001 - InvalidTag
        return None


class Tickets:
    """整理券。渡した分は覚えず、自分が作ったしるし(HMAC)で見分けるので、大量に取りに来られても、ほかの分は消えない。
    覚えるのは、正しい合言葉で使われた分だけ(使い回しを断るため)。"""

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)
        self._used: Dict[str, float] = {}

    def _mark(self, head: str) -> str:
        return hmac.new(self._key, head.encode(), hashlib.sha256).hexdigest()[:24]

    def new(self, now: Optional[float] = None) -> str:
        head = f"{int(now or time.time()):010x}{secrets.token_hex(8)}"
        return head + self._mark(head)

    def good(self, ticket: str, now: Optional[float] = None) -> bool:
        now = now or time.time()
        if not re.fullmatch(r"[0-9a-f]{50}", ticket) or not hmac.compare_digest(ticket[26:], self._mark(ticket[:26])):
            return False
        return -5 <= now - int(ticket[:10], 16) <= TICKET_LIFE

    def use(self, ticket: str, now: Optional[float] = None) -> bool:
        """使う。もう使われていたら False"""
        now = now or time.time()
        if len(self._used) > 500:
            self._used = {t: at for t, at in self._used.items() if now - at <= TICKET_LIFE + 10}
        if ticket in self._used:
            return False
        self._used[ticket] = now
        return True


# ---------------------------------------------------------------------------
# 番地
# ---------------------------------------------------------------------------
def home_addresses() -> List[str]:
    """家の Wi-Fi でのこの PC の番地と、あれば Tailscale の番地(WSL などの仮想の番地は入れない)"""
    found = lan_addresses()                       # 先頭が、外へ出るときに使う番地
    tail = [a for a in found if ipaddress.ip_address(a) in ipaddress.ip_network("100.64.0.0/10")]
    home = [a for a in found if a not in tail and ipaddress.ip_address(a).is_private]
    return home[:1] + tail[:1]


# ---------------------------------------------------------------------------
# つなぎ口
# ---------------------------------------------------------------------------
class AppLink:
    def __init__(self, cfg: Any, addresses: Callable[[], List[str]] = home_addresses) -> None:
        self.cfg = cfg
        self.addresses = addresses
        self.app: Any = None                      # 中の API(server.create_app が入れる)
        self.port = int(cfg.app_port or cfg.port + PORT_STEP)
        self.error = ""
        self.last: Dict[str, Any] = {}            # 最後に話したスマホ {"name", "ts"}
        self.tickets = Tickets()
        self.doors: Dict[str, Tuple[Any, asyncio.Task]] = {}
        self._path = cfg.file("app_key")
        self._word = ""
        self._gate: Optional[asyncio.Lock] = None
        self._watch: Optional[asyncio.Task] = None

    # --- 合言葉 ----------------------------------------------------------
    @property
    def word(self) -> str:
        if not self._word:
            try:
                with open(self._path, "r", encoding="utf-8") as f:
                    self._word = f.read().strip()
            except OSError:
                pass
            if not re.fullmatch(r"[\w-]{20,64}", self._word):
                self.renew()
        return self._word

    def renew(self) -> None:
        """合言葉を作り直す(つないであるスマホは、全部つなぎ直しになる)"""
        self._word = secrets.token_urlsafe(18)
        with open(self._path, "w", encoding="utf-8") as f:
            f.write(self._word)
        self.last = {}
        for door, _ in self.doors.values():       # 前の合言葉でつながっている線も切る
            self._cut(door)

    # --- 開ける・閉める ----------------------------------------------------
    async def start(self) -> None:
        """サーバの始まりに呼ぶ(server.py の lifespan)"""
        self._gate = asyncio.Lock()
        await self.refresh()
        self._watch = asyncio.create_task(self._look())

    async def stop(self) -> None:
        if self._watch:
            self._watch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watch
            self._watch = None
        for address in list(self.doors):
            await self._shut(address)
        self._gate = None

    async def _look(self) -> None:
        while True:
            await asyncio.sleep(LOOK_AGAIN)
            try:
                await self.refresh()
            except Exception as exc:  # noqa: BLE001 - 次の見直しでもう一度試す
                print(f"[System] スマホのアプリの口を見直せませんでした: {type(exc).__name__}: {exc}")

    async def refresh(self) -> None:
        """設定と、いまの番地に合わせて、口を開け閉めする(Wi-Fi が変わった・あとからつながったときも)"""
        if self._gate is None:                    # サーバとして動いていない(テスト・道具)
            return
        async with self._gate:
            on = bool(self.cfg.app_enabled)
            if on and not crypto_ready():
                on, self.error = False, ("暗号の部品がありません。pip install -r requirements.txt を実行してから、"
                                         "サーバを起動し直してください。")
            elif on:
                self.error = ""
            want = await asyncio.to_thread(self.addresses) if on else []
            for address, (_, task) in list(self.doors.items()):
                if address not in want or task.done():
                    await self._shut(address)
            if on and not want:
                self.error = "家の Wi-Fi(ネットワーク)につながっていないようです。"
            for address in want:
                if address in self.doors:
                    continue
                try:
                    await self._open(address)
                except OSError as exc:
                    if address == want[0]:
                        self.error = f"スマホの口を開けられませんでした({address}:{self.port} {exc.strerror or exc})。"

    async def _open(self, address: str) -> None:
        import uvicorn

        class Door(uvicorn.Server):
            @contextlib.contextmanager
            def capture_signals(self):            # Ctrl+C は、画面のほうのサーバが受け取る
                yield

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":           # ほかのプログラムに、同じ番号を横取りされない
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((address, self.port))
        except OSError:
            sock.close()
            raise
        self.port = sock.getsockname()[1]
        door = Door(uvicorn.Config(self.serve, interface="asgi3", lifespan="off", log_level="warning",
                                   access_log=False, proxy_headers=False, server_header=False, ws="none",
                                   limit_concurrency=MAX_LINES))
        self.doors[address] = (door, asyncio.create_task(door.serve(sockets=[sock])))

    @staticmethod
    def _cut(door: Any) -> None:
        """いまつながっている線を切る(会話の知らせは、つないだまま流し続けているので)"""
        for line in list(door.server_state.connections):
            if line.transport is not None:
                line.transport.close()

    async def _shut(self, address: str) -> None:
        door, task = self.doors.pop(address)
        door.should_exit = door.force_exit = True
        self._cut(door)
        done, _ = await asyncio.wait({task}, timeout=5)
        if not done:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    @property
    def places(self) -> List[str]:
        return [f"{a}:{self.port}" for a in self.doors]

    def view(self) -> Dict[str, Any]:
        """PC の画面に出すもの(QR コードに合言葉が入るので、PC にだけ返す)"""
        out: Dict[str, Any] = {"on": bool(self.cfg.app_enabled), "error": self.error, "places": self.places,
                               "last": dict(self.last)}
        if out["on"] and self.doors:
            out["url"] = f"http://{self.places[0]}/pair#k={self.word}"
            out["qr"] = qr_svg(out["url"])
        return out

    # --- 口に来た頼み ------------------------------------------------------
    async def serve(self, scope: Dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        try:
            await self._answer(scope, receive, send)
        except Refused as why:
            await _plain(send, why.status, "application/json", json.dumps({"error": why.code}).encode())

    async def _answer(self, scope: Dict[str, Any], receive: Receive, send: Send) -> None:
        heads = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host, port = (scope.get("server") or ("", 0))[:2]
        # よその Web ページから、この口を使わせない(名前のすり替え = DNS リバインディングも)
        if heads.get("host") != f"{host}:{port}" or "origin" in heads:
            raise Refused(403, "host")
        what = (scope["method"], scope["path"])
        if what[0] == "GET" and what[1] in PAIR_FILES:
            name, kind = PAIR_FILES[what[1]]
            with open(os.path.join(WEB_DIR, name), "rb") as f:
                return await _plain(send, 200, kind, f.read())
        if what == ("GET", "/api/hello"):
            body = {"app": "nnav", "tickets": [self.tickets.new() for _ in range(4)]}
            return await _plain(send, 200, "application/json", json.dumps(body).encode())
        if what == ("POST", "/api/call"):
            return await self._call(heads, receive, send)
        raise Refused(404, "none")

    async def _call(self, heads: Dict[str, str], receive: Receive, send: Send) -> None:
        ticket = heads.get("x-navi-ticket", "")
        if not self.tickets.good(ticket):
            raise Refused(410, "ticket")          # 期限切れ・PC が起動し直した。アプリは取り直して、もう一度送る
        sealed = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            sealed += message.get("body", b"")
            if len(sealed) > MAX_ASK:
                raise Refused(413, "big")
            if not message.get("more_body"):
                break
        ask = unseal(key_for(self.word, "app"), ticket + "/ask", bytes(sealed))
        if ask is None:
            raise Refused(403, "key")             # 合言葉が変わった。つなぎ直しが要る
        if not self.tickets.use(ticket):
            raise Refused(409, "used")            # 同じものが 2 度届いた。2 度は動かさない
        head, _, body = ask.partition(b"\n\n")
        first, *lines = head.decode("utf-8", "replace").split("\n")
        method, _, target = first.partition(" ")
        fields = [(k.strip().lower(), v.strip()) for k, _, v in (line.partition(":") for line in lines)]
        device = next((v for k, v in fields if k == "x-navi-device"), "")
        self.last = {"name": device[:60] or "スマホ", "ts": time.time()}
        await self._pass(method, target, [(k, v) for k, v in fields if k != "x-navi-device"], body,
                         _Sealer(send, key_for(self.word, "pc"), ticket, self), receive)

    async def _pass(self, method: str, target: str, fields: List[Tuple[str, str]], body: bytes,
                    out: "_Sealer", receive: Receive) -> None:
        """中の API を、この PC からの頼みとして呼ぶ"""
        raw, _, query = target.partition("?")
        path = unquote(raw)
        if method not in METHODS or not path.startswith("/") or ".." in path or "\\" in path:
            return await out.whole(400, {"detail": "読めない頼みです"})
        if any(path == c.rstrip("/") or path.startswith(c.rstrip("/") + "/") for c in CLOSED):
            return await out.whole(403, {"detail": "これは PC の画面でだけ使えます"})
        keep = [(k.encode("latin-1", "ignore"), v.encode("latin-1", "ignore")) for k, v in fields
                if re.fullmatch(r"[a-z0-9-]+", k) and k not in ("host", "origin", "cookie", "content-length", "connection")]
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
                 "method": method, "scheme": "http", "path": path, "raw_path": raw.encode("latin-1", "ignore"),
                 "query_string": query.encode("latin-1", "ignore"), "root_path": "",
                 "headers": [(b"host", f"127.0.0.1:{self.cfg.port}".encode()),
                             (b"content-length", str(len(body)).encode()), *keep],
                 "client": ("127.0.0.1", 0), "server": ("127.0.0.1", self.cfg.port), "navi_app": True}
        given = False

        async def take() -> Dict[str, Any]:
            nonlocal given
            if not given:
                given = True
                return {"type": "http.request", "body": body, "more_body": False}
            while True:                           # スマホが切ったら、中の API にも伝える(声づくりや返事を続けないように)
                message = await receive()
                if message["type"] == "http.disconnect":
                    return message

        try:
            await self.app(scope, take, out)
        except Exception:  # noqa: BLE001 - 中の API の失敗(500 の返事はもう送られている)
            if not out.started:
                await out.whole(500, {"detail": "PC 側で問題が起きました"})


class _Sealer:
    """中の API の返事(ASGI)を、1 かたまりずつ包んで送る。

    かたまり = 長さ(4 バイト)+ 包んだもの。中身は先頭の 1 文字で見分ける:
      H = 番号・いまの番地・次の整理券・ヘッダー(1 行に 1 つ)/ D = 本文の続き / E = 終わり(これがなければ途中で切れた)"""

    def __init__(self, send: Send, key: bytes, ticket: str, link: AppLink) -> None:
        self.send, self.key, self.ticket, self.link = send, key, ticket, link
        self.n = 0
        self.started = False

    async def _put(self, kind: bytes, data: bytes, more: bool = True) -> None:
        sealed = seal(self.key, f"{self.ticket}/{self.n}", kind + data)
        self.n += 1
        await self.send({"type": "http.response.body", "body": len(sealed).to_bytes(4, "big") + sealed, "more_body": more})

    async def __call__(self, message: Dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            self.started = True
            await self.send({"type": "http.response.start", "status": 200,
                             "headers": [(b"content-type", b"application/octet-stream"), *SAFE]})
            heads = [f"{k.decode('latin-1')}: {v.decode('latin-1')}" for k, v in message.get("headers", [])
                     if k.lower() not in (b"set-cookie", b"connection", b"transfer-encoding")]
            await self._put(b"H", "\n".join([str(message["status"]), ",".join(self.link.places),
                                            self.link.tickets.new(), *heads]).encode("utf-8"))
        elif message["type"] == "http.response.body":
            if message.get("body"):
                await self._put(b"D", message["body"])
            if not message.get("more_body"):
                await self._put(b"E", b"", more=False)

    async def whole(self, status: int, value: Dict[str, Any]) -> None:
        await self({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json")]})
        await self({"type": "http.response.body", "body": json.dumps(value, ensure_ascii=False).encode()})


async def _plain(send: Send, status: int, kind: str, body: bytes) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", kind.encode()), (b"content-length", str(len(body)).encode()), *SAFE]})
    await send({"type": "http.response.body", "body": body})
