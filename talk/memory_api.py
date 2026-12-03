"""成長画面から、ナビの記憶を手直しする API(PC の画面から。LAN の端末からは使えない)。

  POST /api/memory/forget            {"subject", "key", "value"?}  覚えたことを忘れる(value を省くと項目ごと)
  POST /api/memory/fact              {"subject", "key", "value", "old"?}  覚えたことを直す・足す
  POST /api/memory/trait/forget      {"text"}  ナビの個性・好みを消す
  POST /api/memory/trait/pin         {"text", "pinned"}  個性を固定する(薄れない・置き換わらない)・外す(10 個まで)
  POST /api/memory/trait/add         {"text"}  ナビの個性・好みを足す(固定して足す)
  POST /api/memory/mistake/forget    {"text"}  「よくあるミス」から外す
  POST /api/memory/followup/done     {"id"}    気にかけていること(予定)を、もう聞かなくていいことにする
  POST /api/memory/topic/forget      {"text"}  話題の好みの記録を消す
  POST /api/memory/moment/forget     {"id"}    ふたりの名場面を忘れる
  POST /api/memory/taught/forget     {"text"}  教わった表現を使い直すのをやめる(一覧からも外す)

どれも {"ok": true, "status": 成長画面の状態} を返す。直した値は「あなたが決めた値」として、
声からの振り返りでは上書きされない。設定画面で決めた名前は、ここでは変えられない(409)。
"""

from __future__ import annotations

from typing import Any, Dict, Literal

from pydantic import BaseModel, Field


class FactBody(BaseModel):
    subject: Literal["user", "navi"] = "user"
    key: str = Field(min_length=1, max_length=60)
    value: str = Field(default="", max_length=200)
    old: str = Field(default="", max_length=200)


class TextBody(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class IdBody(BaseModel):
    id: str = Field(min_length=1, max_length=40)


class PinBody(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    pinned: bool = True


def mount_memory(app: Any, navi: Any) -> None:
    from fastapi import HTTPException

    def run(fn: Any, *args: Any) -> Dict[str, Any]:
        try:
            return {"ok": True, "status": fn(*args)}
        except PermissionError:
            raise HTTPException(409, "名前は設定画面で変えてください")
        except KeyError:
            raise HTTPException(404, "見つかりませんでした(もう消えているかもしれません)")
        except ValueError as exc:
            raise HTTPException(400, f"固定できるのは {navi.memory.MAX_PINS} 個までです" if str(exc) == "pins"
                                else "覚えられない値です")

    @app.post("/api/memory/forget")
    def memory_forget(body: FactBody) -> Dict[str, Any]:
        return run(navi.forget_memory, body.subject, body.key, body.value or None)

    @app.post("/api/memory/fact")
    def memory_fact(body: FactBody) -> Dict[str, Any]:
        if not body.value.strip():
            raise HTTPException(400, "値を書いてください")
        return run(navi.correct_memory, body.subject, body.key, body.value, body.old or None)

    @app.post("/api/memory/trait/forget")
    def memory_trait_forget(body: TextBody) -> Dict[str, Any]:
        return run(navi.forget_trait, body.text)

    @app.post("/api/memory/trait/pin")
    def memory_trait_pin(body: PinBody) -> Dict[str, Any]:
        return run(navi.pin_trait, body.text, body.pinned)

    @app.post("/api/memory/trait/add")
    def memory_trait_add(body: TextBody) -> Dict[str, Any]:
        if not body.text.strip():
            raise HTTPException(400, "個性を書いてください")
        return run(navi.add_trait, body.text)

    @app.post("/api/memory/mistake/forget")
    def memory_mistake_forget(body: TextBody) -> Dict[str, Any]:
        return run(navi.forget_mistake, body.text)

    @app.post("/api/memory/followup/done")
    def memory_followup_done(body: IdBody) -> Dict[str, Any]:
        return run(navi.close_followup, body.id)

    @app.post("/api/memory/topic/forget")
    def memory_topic_forget(body: TextBody) -> Dict[str, Any]:
        return run(navi.forget_topic, body.text)

    @app.post("/api/memory/moment/forget")
    def memory_moment_forget(body: IdBody) -> Dict[str, Any]:
        return run(navi.forget_moment, body.id)

    @app.post("/api/memory/taught/forget")
    def memory_taught_forget(body: TextBody) -> Dict[str, Any]:
        return run(navi.forget_review, body.text)
