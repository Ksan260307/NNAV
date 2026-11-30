"""ローカル Web サーバ。ブラウザの画面からマイクで話しかける。

  GET  /                     画面
  GET  /api/state            段階・記憶・直近の会話
  POST /api/chat             {"text", "source"} → 返事を SSE で少しずつ返す
  POST /api/feedback         {"id", "positive"}
  POST /api/translate        {"id"} → {"ja"}
  POST /api/sleep            いま記憶を整理させる
  GET  /api/events           裏で起きたこと(添削・成長・自発発話)を SSE で受け取る
  GET  /api/diary            日記(journal.jsonl)の末尾

音声認識・読み上げはブラウザ (Web Speech API) が行う。Chrome / Edge 推奨。
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
from typing import Any, Dict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .navi import TalkNavi

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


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


def create_app(navi: TalkNavi) -> FastAPI:
    app = FastAPI(title="Navi English Talk")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))

    @app.get("/api/state")
    def state() -> Dict[str, Any]:
        return {
            "status": navi.status(),
            "messages": navi.recent_messages(40),
            "speech": {"lang": navi.cfg.speech_lang, "rate": navi.cfg.voice_rate},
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
            from .navi import _describe_error

            raise HTTPException(502, _describe_error(exc))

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

    return app
