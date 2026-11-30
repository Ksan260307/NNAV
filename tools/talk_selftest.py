"""英会話ナビの自己診断。Claude は呼ばない(FakeLLM を使う)ので API キー不要・無料。

    python tools/talk_selftest.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from talk.config import Config  # noqa: E402
from talk.fake import FakeLLM  # noqa: E402
from talk.growth import STAGES, Growth  # noqa: E402
from talk.llm import Reflection  # noqa: E402
from talk.memory import Memory  # noqa: E402
from talk.navi import TalkNavi  # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def wait_for(pred, timeout=3.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def test_memory() -> None:
    print("[memory]")
    m = Memory()
    check("覚える", m.learn_fact("user", "name", "Kei", True, 1) is None and m.get("user", "name") == "Kei")
    note = m.learn_fact("user", "name", "Ken", True, 2)
    check("単一値の訂正が通る", m.get("user", "name") == "Ken" and note == "name: Kei → Ken", str(note))
    check("古い値は残る", m.facts[("user", "name")][0].previous == ["Kei"])
    m.learn_fact("user", "likes", "curry", False, 3)
    m.learn_fact("user", "likes", "sushi", False, 3)
    check("複数値は共存", len(m.facts[("user", "likes")]) == 2)
    m.learn_fact("user", "likes", "Curry", False, 4)
    check("同じ値は回数が増える", m.facts[("user", "likes")][0].count == 2.0)
    m.add_mistake("third-person -s", "he go", "he goes", 1)
    m.add_mistake("Third-person -s", "she like", "she likes", 2)
    check("ミスは型ごとに数える", len(m.mistakes) == 1 and m.recurring_mistakes()[0].count == 2.0)
    m.set_level("b1", 3)
    check("レベル推定", m.level == "B1")
    m2 = Memory()
    m2.load(json.loads(json.dumps(m.to_dict())))
    check("保存と復元", m2.get("user", "name") == "Ken" and m2.level == "B1"
          and len(m2.mistakes) == 1)


def test_growth() -> None:
    print("[growth]")
    g = Growth()
    check("最初は EGG", g.stage(0, 0).code == "EGG")
    g.turns = STAGES[2].need_turns
    up = g.observe(STAGES[2].need_memory, STAGES[2].need_bond)
    check("条件を満たすと昇格", up is not None and up.code == "BUDDY")
    check("一度上がったら下がらない", g.stage(0, 0).code == "BUDDY")
    cur, nxt, r = g.progress(0, 0)
    check("次の段階と達成率", nxt is not None and nxt.code == "PARTNER" and 0 <= r <= 1)


def test_navi(tmp: str) -> None:
    print("[navi]")
    cfg = Config.load(tmp)
    fake = FakeLLM()
    navi = TalkNavi(cfg, llm=fake)
    q = navi.bus.subscribe()

    evs = list(navi.chat("Hi, my name is Kei and I like soccer. She go to school.", "voice"))
    types = [e["type"] for e in evs]
    check("user → delta → done の順", types[0] == "user" and types[-1] == "done" and "delta" in types, str(types))
    done = evs[-1]
    check("返事が組み上がる", done["text"].startswith("Nice to meet you, Kei"), done["text"])
    check("返事が履歴に残る", navi.history[-1]["role"] == "assistant" and navi.growth.turns == 1)
    check("固定プロンプトはキャッシュ指定", fake.last_system[0].get("cache_control") == {"type": "ephemeral"})
    check("初回は名前を知らない", "do not even know the operator's name" in fake.last_system[1]["text"])

    check("振り返りが裏で走る", wait_for(lambda: navi.memory.get("user", "name") == "Kei"))
    events = []
    wait_for(lambda: (events.extend(_drain(q)) or any(e["type"] == "reflection" for e in events)))
    refl = next((e for e in events if e["type"] == "reflection"), None)
    check("振り返りの通知", refl is not None and refl["reply_to"] == evs[0]["id"])
    check("添削が届く", refl is not None
          and [c["corrected"] for c in refl["corrections"]] == ["She goes"], str(refl))
    check("ミスが記憶される", "third-person_-s" in navi.memory.mistakes, str(list(navi.memory.mistakes)))
    check("ナビの個性が育つ", "curious about people" in navi.memory.traits)

    list(navi.chat("What do you remember about me?"))
    sp = fake.last_system[1]["text"]
    check("覚えたことが次のプロンプトに入る", "name: Kei" in sp and "likes: soccer" in sp, sp[:400])
    check("レベル推定がプロンプトに入る", wait_for(lambda: navi.memory.level == "A2"))

    ja = navi.translate(done["id"])
    check("翻訳", ja.startswith("(和訳)"))
    n_calls = fake.calls.count("translate")
    navi.translate(done["id"])
    check("翻訳はキャッシュされる", fake.calls.count("translate") == n_calls)

    navi.feedback(done["id"], True)
    check("評価で親密度が上がる", navi.mood.bond > 1.0)
    try:
        navi.feedback(evs[0]["id"], True)
        check("ユーザー発話は評価できない", False)
    except KeyError:
        check("ユーザー発話は評価できない", True)

    summary = navi.sleep()
    check("睡眠で思い出ができる", summary is not None and navi.memory.episodes
          and navi.memory.self_description.startswith("I am"))
    check("睡眠後のカウンタ", navi.turns_since_sleep == 0)

    check("NAVI 段階前は自発発話しない", navi.speak_up(600) is None)
    navi.growth.best_level = len(STAGES) - 1
    msg = navi.speak_up(600)
    check("NAVI 段階で自発発話", msg is not None and msg.get("proactive"))
    check("自発発話の指示は履歴に残らない",
          all(not m["text"].startswith("[app note") for m in navi.history))

    # 失敗した返事は文脈に残さない
    class Boom(FakeLLM):
        def stream_reply(self, system, messages):
            raise RuntimeError("network down")
            yield  # pragma: no cover

    before = len(navi.history)
    navi.llm = Boom()
    evs = list(navi.chat("Are you there?"))
    check("エラーは error イベント", evs[-1]["type"] == "error")
    check("失敗した発話は履歴から外す", len(navi.history) == before)
    navi.llm = fake

    # 再起動しても覚えている
    navi2 = TalkNavi(Config.load(tmp), llm=FakeLLM())
    check("再起動後も記憶が残る", navi2.memory.get("user", "name") == "Kei"
          and navi2.growth.turns == navi.growth.turns and navi2.translations.get(done["id"]))
    check("日記に出来事が残る", any(r["op"] == "reflected" for r in navi2.journal.tail(50)))

    # 無効な振り返りでも落ちない
    r = Reflection(facts=[], corrections=[], good_expressions=[], taught_expressions=[],
                   navi_traits=[], estimated_level="unknown", user_sentiment=5.0, new_topic=False)
    navi2.apply_reflection("m1", r)
    check("範囲外の感情値を丸める", -1.0 <= navi2.mood.valence <= 1.0)


def _drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def test_server(tmp: str) -> None:
    print("[server]")
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:  # httpx 未導入など
        print(f"  skip ({exc})")
        return
    from talk.server import create_app

    navi = TalkNavi(Config.load(tmp), llm=FakeLLM())
    client = TestClient(create_app(navi))
    r = client.get("/")
    check("画面が返る", r.status_code == 200 and "Navi English Talk" in r.text)
    check("静的ファイル", client.get("/static/app.js").status_code == 200)
    st = client.get("/api/state").json()
    check("状態 API", "status" in st and "messages" in st)
    with client.stream("POST", "/api/chat", json={"text": "my name is Ann", "source": "voice"}) as resp:
        body = "".join(resp.iter_text())
    evs = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
    check("チャットは SSE", evs and evs[-1]["type"] == "done", body[:200])
    aid = evs[-1]["id"]
    r = client.post("/api/translate", json={"id": aid})
    check("翻訳 API", r.status_code == 200 and r.json()["ja"].startswith("(和訳)"))
    check("翻訳 API: 不明な ID は 404", client.post("/api/translate", json={"id": "nope"}).status_code == 404)
    check("評価 API", client.post("/api/feedback", json={"id": aid, "positive": True}).status_code == 200)
    check("空メッセージは 400", client.post("/api/chat", json={"text": "  "}).status_code == 400)
    st = client.get("/api/state").json()
    check("翻訳が状態に載る", any(m.get("ja") for m in st["messages"]))
    check("日記 API", client.get("/api/diary").status_code == 200)


def test_cli(tmp: str) -> None:
    print("[cli]")
    from talk.llm_cli import ClaudeCodeLLM, CLIError, render_conversation

    here = os.path.dirname(os.path.abspath(__file__))
    log = os.path.join(tmp, "cli_log.jsonl")
    os.makedirs(tmp, exist_ok=True)
    os.environ["FAKE_CLAUDE_LOG"] = log
    os.environ["FAKE_CLAUDE_MODE"] = "ok"
    os.environ["ANTHROPIC_API_KEY"] = "sk-test-should-not-leak"
    try:
        cfg = Config.load(tmp)
        llm = ClaudeCodeLLM(cfg, cli_cmd=[sys.executable, os.path.join(here, "fake_claude_cli.py")])
        navi = TalkNavi(cfg, llm=llm)
        evs = list(navi.chat("Hi, my name is Kei."))
        deltas = [e["text"] for e in evs if e["type"] == "delta"]
        check("CLI: 返事がストリーミングで届く", len(deltas) == 4 and evs[-1]["text"] == "Hello there! How are you?",
              str(evs[-1]))
        calls = [json.loads(line) for line in open(log, encoding="utf-8")]
        a = calls[0]["args"]
        check("CLI: ツールを無効化", a[a.index("--tools") + 1] == "")
        check("CLI: 個人設定を読まない", "--safe-mode" in a and "--strict-mcp-config" in a)
        check("CLI: モデルと effort", a[a.index("--model") + 1] == cfg.model and "--effort" in a)
        check("CLI: API キーを子プロセスに渡さない", not calls[0]["has_key"])
        check("CLI: 会話がプロンプトに入る", "Hi, my name is Kei." in calls[0]["prompt"])
        check("CLI: 振り返り(構造化出力)", wait_for(lambda: navi.memory.get("user", "name") == "Kei"))
        check("CLI: 翻訳", navi.translate(evs[-1]["id"]) == "こんにちは")
        check("CLI: 睡眠", navi.sleep() == "We talked.")
        check("CLI: 一時ファイルを残さない", wait_for(lambda: not os.listdir(llm.workdir)),
              str(os.listdir(llm.workdir)))

        os.environ["FAKE_CLAUDE_MODE"] = "not_logged_in"
        evs = list(navi.chat("Are you there?"))
        check("CLI: 未ログインはわかるエラー", evs[-1]["type"] == "error"
              and "auth login" in evs[-1]["message"], str(evs[-1]))
        try:
            llm.translate("hi")
            check("CLI: 未ログインの翻訳は例外", False)
        except CLIError:
            check("CLI: 未ログインの翻訳は例外", True)

        p = render_conversation([{"role": "user", "content": "a"},
                                 {"role": "assistant", "content": "b"},
                                 {"role": "user", "content": "c"}])
        check("CLI: 履歴の台本化", "operator: a" in p and "you: b" in p
              and p.index("The operator now says:") < p.index("\nc\n"))
    finally:
        for k in ("FAKE_CLAUDE_LOG", "FAKE_CLAUDE_MODE", "ANTHROPIC_API_KEY"):
            os.environ.pop(k, None)


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    tmp =tempfile.mkdtemp(prefix="talk_selftest_")
    try:
        test_memory()
        test_growth()
        test_navi(os.path.join(tmp, "a"))
        test_server(os.path.join(tmp, "b"))
        test_cli(os.path.join(tmp, "c"))
    finally:
        time.sleep(0.2)
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
