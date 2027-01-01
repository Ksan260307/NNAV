"""スマホのアプリの通信の部品(android/app/src/.../Link.java)を、PC の Java で動かして、本物のサーバとつなぐテスト。

    python tools/app_link_test.py

Claude は呼ばない(FakeLLM)。JDK がなければ何もしない(JAVA_HOME か PATH、となりのフォルダの tools/android/jdk を探す)。
"""
from __future__ import annotations

import contextlib
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SOURCE = ROOT / "android/app/src/io/github/ksan260307/nnav/Link.java"
HARNESS = r'''
package io.github.ksan260307.nnav;

import java.io.*;
import java.util.*;

/** 1 行に 1 つの指示を受けて、答えを 1 行で返す */
public class LinkHarness {
  static Link link;
  static String saved = "";
  @SuppressWarnings("unchecked") static Link make(String word, String places) throws Exception {
    Link l = new Link(word, "", "Java\nPhone", list -> saved = list);
    java.lang.reflect.Field f = Link.class.getDeclaredField("places");   // clean() は 127.0.0.1 を通さないので、ここだけ直接入れる
    f.setAccessible(true);
    ((List<String>) f.get(l)).addAll(Arrays.asList(places.split(",")));
    return l;
  }
  static String run(String[] a) throws Exception {
    Link.Stop stop = new Link.Stop();
    Map<String, String> json = Collections.singletonMap("content-type", "application/json");
    long t = System.currentTimeMillis();
    switch (a[0]) {
      case "link": link = make(a[1], a[2]); return "ok";
      case "clean": return "[" + Link.clean(a[1]) + "]";
      case "good": return "" + Link.good(a[1]);
      case "get": { Link.Reply r = link.call("GET", a[1], Link.NONE, new byte[0], stop); byte[] b = r.all(); return r.status + " " + b.length + " " + r.headers.get("content-type") + " " + new String(b, 0, Math.min(b.length, 60), Link.UTF8).replaceAll("\\s+", " "); }
      case "saved": return saved;
      case "around": { List<String> r = Link.around(a[1], 9765); return r.size() + " " + (r.isEmpty() ? "" : r.get(0) + " " + r.get(r.size() - 1)); }
      case "search": return link.search(Arrays.asList(a[1].split(","))) + " " + link.places();
      case "chat": {
        Link.Reply r = link.call("POST", "/api/chat", json, ("{\"text\": \"" + a[1].replace('_', ' ') + "\"}").getBytes(Link.UTF8), stop);
        StringBuilder s = new StringBuilder(); int n = 0;
        for (byte[] b; (b = r.data()) != null; n++) s.append(new String(b, Link.UTF8));
        return r.status + " " + n + " " + (s.indexOf("\"done\"") > 0);
      }
      case "stop": {
        Link.Reply r = link.call("GET", "/api/events", Link.NONE, new byte[0], stop);
        r.data();
        new Thread(() -> { try { Thread.sleep(300); } catch (InterruptedException e) { } stop.stop(); }).start();
        t = System.currentTimeMillis();
        try { while (r.data() != null) { } } catch (IOException e) { }
        return "stopped " + stop.stopped() + " " + (System.currentTimeMillis() - t);
      }
      case "late": { stop.stop(); link.call("GET", "/api/health", Link.NONE, new byte[0], stop); return "?"; }
      case "big": { Link.Reply r = link.call("POST", "/api/stt", Collections.singletonMap("content-type", "audio/wav"), new byte[Integer.parseInt(a[1])], stop); return "" + r.status; }
    }
    return "?";
  }
  public static void main(String[] args) throws Exception {
    BufferedReader in = new BufferedReader(new InputStreamReader(System.in, "UTF-8"));
    PrintStream out = new PrintStream(System.out, true, "UTF-8");
    for (String line; (line = in.readLine()) != null; ) {
      long t = System.currentTimeMillis();
      String r;
      try { r = run(line.split(" ")); } catch (Link.Trouble e) { r = "trouble " + e.kind; } catch (Exception e) { r = "error " + e; }
      out.println(r + " @" + (System.currentTimeMillis() - t));
    }
    System.exit(0);
  }
}
'''
PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print(f"  {'ok  ' if cond else 'FAIL'} {name}{'' if cond else ' ' + str(detail)}")


def jdk() -> Path | None:
    homes = [os.environ.get("JAVA_HOME"), *sorted(ROOT.parent.glob("*/tools/android/jdk"))]
    for home in homes:
        found = shutil.which("javac", path=str(Path(home) / "bin")) if home else None
        if found:
            return Path(found).parent
    found = shutil.which("javac")
    return Path(found).parent if found else None


def free() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Cutter:
    """通信を途中で切る中継。cut 回だけ、頼みは PC へ届けるが、返事の前に切る"""

    def __init__(self, to: int) -> None:
        self.to, self.port, self.cut = to, free(), 0
        self.sock = socket.create_server(("127.0.0.1", self.port))
        threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c: socket.socket) -> None:
        with contextlib.suppress(OSError), c, socket.create_connection(("127.0.0.1", self.to)) as s:
            head = b""
            while b"\r\n\r\n" not in head:
                head += c.recv(65536) or b"\r\n\r\n"
            first, _, rest = head.partition(b"\r\n\r\n")
            need = int((re.search(rb"(?i)content-length: (\d+)", first) or [0, 0])[1])
            while len(rest) < need:
                rest += c.recv(65536)
            # 番地が違うので、Host を PC の口のものに直す
            s.sendall(re.sub(rb"(?i)host: [^\r\n]+", f"Host: 127.0.0.1:{self.to}".encode(), first) + b"\r\n\r\n" + rest)
            if self.cut and b"/api/call" in first:
                self.cut -= 1
                s.recv(1)                     # PC が受け取って、返事を始めたのを見てから切る
                return
            while data := s.recv(65536):
                c.sendall(data)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print("[app link (Java)]")
    java = jdk()
    if java is None:
        print("  skip (JDK がありません)")
        return
    import uvicorn

    from talk.app_link import Tickets
    from talk.config import Config
    from talk.fake import FakeLLM
    from talk.navi import TalkNavi
    from talk.server import create_app

    tmp = Path(tempfile.mkdtemp(prefix="app_link_test_"))
    (tmp / "LinkHarness.java").write_text(HARNESS, encoding="utf-8")
    subprocess.run([str(java / "javac"), "-encoding", "UTF-8", "-nowarn", "-Xlint:-options", "-d", str(tmp / "out"), str(SOURCE), str(tmp / "LinkHarness.java")], check=True)

    cfg = Config.load(str(tmp / "data"))
    cfg.app_port, cfg.app_enabled = free(), True
    navi = TalkNavi(cfg, llm=FakeLLM())
    app = create_app(navi)
    link = app.state.link
    link.addresses = lambda: ["127.0.0.1"]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=free(), log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not link.places:
        time.sleep(0.05)
    cutter = Cutter(cfg.app_port)

    p = subprocess.Popen([str(java / "java"), "-cp", str(tmp / "out"), "io.github.ksan260307.nnav.LinkHarness"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    answers: queue.Queue = queue.Queue()
    threading.Thread(target=lambda: [answers.put(line) for line in p.stdout], daemon=True).start()

    def run(line: str) -> tuple[str, int]:
        p.stdin.write(line + "\n")
        p.stdin.flush()
        text, _, ms = answers.get(timeout=40).rpartition("@")
        return text.strip(), int(ms)

    here, word = f"127.0.0.1:{cfg.app_port}", link.word
    try:
        check("番地: 家の中と Tailscale だけを通す", all(run(f"clean {a}")[0] == f"[{b}]" for a, b in (
            ("192.168.0.5:9765", "192.168.0.5:9765"), ("10.0.0.1:9765", "10.0.0.1:9765"), ("172.20.1.2:9765", "172.20.1.2:9765"),
            ("100.101.2.3:9765", "100.101.2.3:9765"), ("8.8.8.8:9765", ""), ("127.0.0.1:9765", ""), ("172.32.0.1:9765", ""),
            ("192.168.0.256:9765", ""), ("192.168.0.5:99999", ""), ("evil.example:80", ""), ("192.168.0.5", ""))))
        check("合言葉の形", run(f"good {word}")[0] == "true" and run("good short")[0] == "false" and run("good " + "a" * 65)[0] == "false")
        run(f"link {word} {here}")
        r = run("get /")[0]
        check("画面が届く", r.startswith("200 ") and "text/html" in r and "<!doctype html>" in r.lower(), r)
        check("大きい部品も欠けない", run("get /assets/chat.js")[0].split()[1] == str((ROOT / "talk/web/assets/chat.js").stat().st_size))
        check("つながった機種の名前(改行は入らない)", link.last["name"] == "Java Phone", link.last)
        check("番地の控えが新しくなる", run("saved")[0] in ("", here))
        r = run("chat I_like_green_tea")[0].split()
        check("会話の返事が少しずつ届く", r[0] == "200" and int(r[1]) > 2 and r[2] == "true", r)
        check("PC の断りも番号のまま届く", run("get /api/app")[0].startswith("403 ") and run("get /nope.html")[0].startswith("404 "))
        check("録音くらいの大きさを送れる(準備中の 503 も、そのまま届く)", run("big 3000000")[0] == "503")
        check("大きすぎれば、そう伝える", run("big 13000000")[0] == "trouble big")

        link.tickets = Tickets()              # PC が起動し直した = 前の整理券は使えない
        check("PC が起動し直しても、取り直して続ける", run("get /api/health")[0].startswith("200 "))
        before = len(navi.history)
        link.tickets = Tickets()
        check("発言も、1 回だけ入る", run("chat After_restart")[0].startswith("200 ") and len(navi.history) == before + 2)

        dead = f"127.0.0.1:{free()}"
        run(f"link {word} {dead},{here}")
        text, ms = run("get /api/health")
        check("つながらない番地があっても、別の番地でつながる", text.startswith("200 ") and ms < 6000, f"{text} {ms}ms")
        check("通じた番地が先頭になる", run("saved")[0].split(",")[0] == here, run("saved"))
        run(f"link {word} {dead}")
        check("どこにもつながらない", run("get /api/health")[0] == "trouble away")
        check("探す範囲は、同じ Wi-Fi の中だけ", run("around 192.168.3.7")[0] == "254 192.168.3.1:9765 192.168.3.254:9765"
              and run("around 100.100.1.2")[0] == run("around 8.8.8.8")[0] == "0")
        check("PC の番地が変わっても、探して見つける", run(f"search {dead},{here}")[0] == f"true {here},{dead}", run("saved"))
        check("見つけた番地で続ける", run("get /api/health")[0].startswith("200 "))
        run(f"link {'x' * 24} {dead}")
        check("合言葉の違う PC は、見つけたことにしない", run(f"search {here}")[0].startswith("false"))
        run(f"link {'x' * 24} {here}")
        check("合言葉が違う", run("get /api/health")[0] == "trouble key")

        run(f"link {word} 127.0.0.1:{cutter.port}")
        check("中継ごしでもつながる", run("get /api/health")[0].startswith("200 "))
        cutter.cut = 1
        check("読むだけの頼みは、返事の前に切れたら、やり直す", run("get /api/state")[0].startswith("200 "))
        before = len(navi.history)
        cutter.cut = 1
        text = run("chat Only_once_please")[0]
        end = time.time() + 5
        while time.time() < end and len(navi.history) < before + 2:
            time.sleep(0.05)
        time.sleep(0.5)
        said = sum(1 for m in navi.history if m["text"] == "Only once please")
        check("発言は、返事の前に切れても 2 度入らない", text == "trouble broken" and said == 1 and len(navi.history) == before + 2, f"{text} {said}")

        run(f"link {word} {here}")
        r = run("stop")[0].split()
        check("知らせを待っている途中でやめられる", r[0] == "stopped" and r[1] == "true" and int(r[2]) < 3000, r)
        check("やめたあとは、送らない", run("late")[0] == "trouble stopped")
    finally:
        p.kill()
        server.should_exit = True
        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
