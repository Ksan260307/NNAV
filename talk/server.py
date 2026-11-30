"""ローカル Web サーバ。

画面 (talk/web/) はこのサーバからも、GitHub Pages からも配信できる。
Pages から開いた場合は、画面がこの PC のサーバ (http://127.0.0.1:8765) に接続する。

  GET  /                     会話画面        /growth.html 成長画面   /settings.html 設定画面
  GET  /api/health           接続確認
  GET  /api/state            会話画面用(名前・直近の会話)
  POST /api/chat             {"text", "source"} → 返事を SSE で少しずつ返す
  POST /api/feedback         {"id", "positive"}
  POST /api/translate        {"id"} → {"ja"}
  GET  /api/growth           成長画面用(段階・記憶・ABC の内面状態)
  GET  /api/profile          プロフィール・しゃべり方・性格
  PUT  /api/profile          保存
  POST /api/abc/reset        内面状態を性格の基準値に戻す
  POST /api/sleep            いま記憶を整理させる
  GET  /api/events           裏で起きたこと(添削・成長・自発発話)を SSE で受け取る
  GET  /api/diary            日記(journal.jsonl)の末尾

安全のため、別オリジンからの接続は allowed_origins に書いたものだけ許可し、
Host ヘッダは 127.0.0.1 / localhost のみ受け付ける(DNS リバインディング対策)。
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .navi import TalkNavi, _describe_error

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class ChatIn(BaseModel):
    text: str
    source: str = "text"


class IdIn(BaseModel):
    id: str


class FeedbackIn(BaseModel):
    id: str
    positive: bool


def _sse(event: Dict[str, Any]) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


def create_app(navi: TalkNavi, trusted_hosts: Optional[List[str]] = None) -> FastAPI:
    cfg = navi.cfg
    app = FastAPI(title="Navi English Talk")

    app.add_middleware(CORSMiddleware, allow_origins=list(cfg.allowed_origins),
                       allow_methods=["GET", "POST", "PUT"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def private_network(request: Request, call_next):
        """公開サイト (Pages) → localhost の接続に Chrome が求める許可ヘッダ。"""
        response = await call_next(request)
        if request.headers.get("access-control-request-private-network") == "true":
            origin = request.headers.get("origin", "")
            if origin in cfg.allowed_origins:
                response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    if trusted_hosts is None:
        trusted_hosts = ["*"] if cfg.host in ("0.0.0.0", "::") else ["127.0.0.1", "localhost"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)

    # ------------------------------------------------------------------
    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {"ok": True, "name": navi.name, "app": "navi-english-talk"}

    @app.get("/api/state")
    def state() -> Dict[str, Any]:
        return {
            "name": navi.name,
            "messages": navi.recent_messages(40),
            "speech": {"lang": cfg.speech_lang, "rate": cfg.voice_rate},
        }

    @app.post("/api/chat")
    def chat(body: ChatIn) -> StreamingResponse:
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "empty message")
        source = body.source if body.source in ("voice", "text") else "text"

        def gen():
            for ev in navi.chat(text, source):
                yield _sse(ev)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    @app.post("/api/feedback")
    def feedback(body: FeedbackIn) -> Dict[str, Any]:
        try:
            navi.feedback(body.id, body.positive)
        except KeyError:
            raise HTTPException(404, "message not found")
        return {"ok": True}

    @app.post("/api/translate")
    def translate(body: IdIn) -> Dict[str, Any]:
        try:
            return {"id": body.id, "ja": navi.translate(body.id)}
        except KeyError:
            raise HTTPException(404, "message not found")
        except Exception as exc:
            raise HTTPException(502, _describe_error(exc))

    @app.get("/api/growth")
    def growth() -> Dict[str, Any]:
        return navi.status()

    @app.get("/api/profile")
    def get_profile() -> Dict[str, Any]:
        return {"profile": navi.profile.to_dict(), "effective_name": navi.name,
                "learned_name": navi.memory.get("navi", "name")}

    @app.put("/api/profile")
    async def put_profile(request: Request) -> Dict[str, Any]:
        try:
            data = await request.json()
        except Exception:
            raise HTTPException(400, "invalid json")
        if not isinstance(data, dict):
            raise HTTPException(400, "invalid profile")
        return {"profile": navi.set_profile(data), "effective_name": navi.name}

    @app.post("/api/abc/reset")
    def abc_reset() -> Dict[str, Any]:
        navi.reset_inner_state()
        return {"ok": True}

    @app.post("/api/sleep")
    def sleep() -> Dict[str, Any]:
        summary = navi.sleep()
        return {"ok": summary is not None, "summary": summary}

    @app.get("/api/diary")
    def diary(n: int = 50) -> Dict[str, Any]:
        return {"entries": navi.journal.tail(max(1, min(n, 500)))}

    @app.get("/api/events")
    async def events() -> StreamingResponse:
        q = navi.bus.subscribe()

        async def gen():
            try:
                yield _sse({"type": "hello"})
                while True:
                    try:
                        ev = await asyncio.to_thread(q.get, True, 15.0)
                        yield _sse(ev)
                    except queue.Empty:
                        yield ": keep-alive\n\n"
            finally:
                navi.bus.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    # 画面(API より後にマウントする)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
