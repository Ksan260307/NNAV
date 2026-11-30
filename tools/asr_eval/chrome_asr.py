"""Chrome の音声認識 (Web Speech API) に音声ファイルを聞かせて、結果を記録する。

    python tools/asr_eval/chrome_asr.py <wav フォルダ> <結果 jsonl> [--lang en-US] [--only 文字列]

使い捨てのプロフィールで Chrome を 1 つ起動し、harness.html が各クリップを再生して、その音声
トラックを recognition.start(track) で直接認識させる(マイクは使わない)。会話画面と同じ設定で
認識した result イベントを時刻つきで 1 クリップ 1 行の JSON で書き出す。
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def wav_ms(path: str) -> int:
    with wave.open(path, "rb") as w:
        return int(w.getnframes() * 1000 / w.getframerate())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("wav_dir")
    ap.add_argument("out")
    ap.add_argument("--lang", default="en-US")
    ap.add_argument("--only", default="", help="この文字列を含むファイルだけ")
    a = ap.parse_args()

    done_ids = set()
    if os.path.exists(a.out):
        with open(a.out, encoding="utf-8") as f:
            done_ids = {json.loads(line)["id"] for line in f if line.strip()}
    clips = [{"id": n[:-4], "dur": wav_ms(os.path.join(a.wav_dir, n))}
             for n in sorted(os.listdir(a.wav_dir))
             if n.endswith(".wav") and a.only in n and n[:-4] not in done_ids]
    if not clips:
        print("nothing to do")
        return
    total = len(clips)
    finished = threading.Event()
    count = [0]

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body: bytes, ctype: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/harness.html":
                self._send(open(os.path.join(HERE, "harness.html"), "rb").read(), "text/html; charset=utf-8")
            elif path == "/clips":
                self._send(json.dumps(clips).encode(), "application/json")
            elif path.startswith("/audio/") and path.endswith(".wav"):
                name = os.path.basename(path)
                full = os.path.join(a.wav_dir, name)
                if not os.path.isfile(full):
                    self.send_error(404)
                    return
                self._send(open(full, "rb").read(), "audio/wav")
            else:
                self.send_error(404)

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n)
            if self.path == "/result":
                res = json.loads(body)
                with open(a.out, "a", encoding="utf-8") as f:
                    f.write(json.dumps(res, ensure_ascii=False) + "\n")
                count[0] += 1
                finals = " ".join(e["alts"][0]["text"] for e in res["events"] if e["type"] == "final")
                errs = sorted({e["error"] for e in res["events"] if e["type"] == "error"})
                print(f"[{count[0]}/{total}] {res['id']}: {res['reason']} {errs or ''} | {finals[:90]}",
                      flush=True)
            elif self.path == "/done":
                finished.set()
            self.send_response(204)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    # Chrome が途中で閉じられたり落ちたりしたら、残りのクリップで起動し直す(最大 3 回)
    for attempt in range(3):
        done_now = set()
        if os.path.exists(a.out):
            with open(a.out, encoding="utf-8") as f:
                done_now = {json.loads(line)["id"] for line in f if line.strip()}
        clips[:] = [c for c in clips if c["id"] not in done_now]
        if not clips:
            break
        finished.clear()
        profile = tempfile.mkdtemp(prefix="asr_chrome_")
        proc = subprocess.Popen([
            CHROME, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--autoplay-policy=no-user-gesture-required", "--disable-features=Translate",
            "--window-size=520,360", "--window-position=20,20",
            f"http://127.0.0.1:{port}/harness.html?lang={a.lang}",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        budget = time.time() + sum(c["dur"] for c in clips) / 1000 + 20 * len(clips) + 30
        try:
            while not finished.wait(2) and time.time() < budget:
                # Chrome の起動プロセスはすぐ終わることがあるので、プロフィールを使う Chrome が
                # 残っているかで判断する
                if proc.poll() is not None and not _chrome_alive(profile):
                    print("Chrome が終了したので、残りで起動し直します", flush=True)
                    break
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
            _kill_chrome(profile)
            time.sleep(1)
            shutil.rmtree(profile, ignore_errors=True)
        if finished.is_set():
            break
    srv.shutdown()
    print(f"done {count[0]}/{total}")


def _chrome_procs(profile: str) -> list:
    """このプロフィールで動いている Chrome のプロセス ID(Windows の wmic なしで調べる)。"""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
             f"Where-Object {{ $_.CommandLine -like '*{os.path.basename(profile)}*' }} | "
             "ForEach-Object { $_.ProcessId }"],
            capture_output=True, text=True, timeout=20).stdout
        return [int(x) for x in out.split() if x.isdigit()]
    except Exception:
        return []


def _chrome_alive(profile: str) -> bool:
    return bool(_chrome_procs(profile))


def _kill_chrome(profile: str) -> None:
    for pid in _chrome_procs(profile):
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


if __name__ == "__main__":
    sys.exit(main())
