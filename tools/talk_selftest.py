"""英会話ナビの自己診断。Claude は呼ばない(FakeLLM を使う)ので API キー不要・無料。

    python tools/talk_selftest.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from talk.config import Config  # noqa: E402
from talk.fake import FakeLLM  # noqa: E402
from talk.growth import STAGES, Growth  # noqa: E402
from talk.llm import NaviStimulus, Reflection  # noqa: E402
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
    zero = {"turns": 0, "memory": 0, "bond": 0, "days": 0}
    check("最初は EGG", g.stage(zero).code == "EGG")
    s2 = STAGES[2]
    g.turns = s2.need_turns
    ups = g.observe({"turns": s2.need_turns, "memory": s2.need_memory, "bond": s2.need_bond, "days": s2.need_days})
    check("条件を満たすと昇格(一度に 2 段階なら両方を記録)", [u.code for u in ups] == ["ROOKIE", "BUDDY"]
          and [h["level"] for h in g.reached()] == [1, 2])
    check("一度上がったら下がらない", g.stage(zero).code == "BUDDY")
    cur, nxt, r = g.progress(zero)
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
                   navi_traits=[], estimated_level="unknown", user_sentiment=5.0, new_topic=False,
                   misheard=[], navi_stimulus=NaviStimulus(joy=0, evaluation=0, meta=0, social_pressure=0,
                                              noise=0, confidence=0.5, disengaged=False,
                                              evidence=[]))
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
    client = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    r = client.get("/")
    check("画面が返る", r.status_code == 200 and "Navi English Talk" in r.text)
    check("静的ファイル", all(client.get(p).status_code == 200 for p in
          ("/assets/chat.js", "/assets/common.js", "/growth.html", "/settings.html")))
    ui_text = "".join(client.get(p).text for p in ("/", "/growth.html", "/settings.html"))
    check("画面にモデル名を出さない", not re.search(r"ABC|Core v|RuinScore|γ_social|§", ui_text))
    st = client.get("/api/state").json()
    check("状態 API(成長状況は含めない)", "messages" in st and "status" not in st and "name" in st)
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



def test_abc() -> None:
    print("[abc core]")
    from talk.abc_core import ABCCore, Observation

    c = ABCCore()
    a = c.step(Observation(channels={"B": (1.0, None, 1.0)}))
    check("t=0 は観測で初期化", a["v"]["B"] == 1.0 and a["state"]["B"] == "Normal")
    a = c.step(Observation(channels={"B": (2.0, None, 1.0)}))
    check("Runaway 即時発火 (v>=1.6 ∧ Δ>=1.0)", a["state"]["B"] == "Runaway", str(a["v"]))
    check("RuinScore は R1 以上", a["r_explain"]["r_cont"] >= 4.0, str(a["r_explain"]))
    c.step(Observation(channels={"B": (0.4, None, 1.0)}))
    a = c.step(Observation(channels={"B": (0.4, None, 1.0)}))
    check("解除は 2 フレーム連続の v<=1.3", a["state"]["B"] == "Normal", str(a["state"]))

    c = ABCCore()
    a = c.step(Observation(channels={"A": (1.0, None, 1.0)}, w_zero_int=3.0))
    check("Zero 発火 (w_zero>=3.0)", a["state"]["A"] == "Zero")
    check("Zero-Guard で R1 以上", a["ruin"]["A"] >= 3.0 and a["r_explain"]["r_level"] in ("R1", "R2", "R3"))
    c.step(Observation(channels={"A": (1.6, None, 1.0)}))
    c.step(Observation(channels={"A": (1.9, None, 1.0)}))
    for _ in range(3):
        a = c.step(Observation(channels={"A": (2.0, None, 1.0)}))
    check("Zero 解除 (w<=1.5 が 2 フレーム ∧ EMA 上昇)", a["state"]["A"] != "Zero", str(a["state"]))

    c = ABCCore()
    a = c.step(Observation(channels={"A": (1.0, None, 0.2)}))
    check("確信度 0.3 未満は欠測扱い", a["fusion"]["A"]["obs"] is None)

    c = ABCCore()
    c.step(Observation())
    a = c.step(Observation(ef={"E2": (2.0, 2.0, 1.0, "Runaway")}))
    check("E2 の社会圧は B と C を押し上げる", a["v"]["B"] > 1.0 and a["v"]["C"] > 1.0, str(a["v"]))
    check("外的 RuinScore (Spike×Runaway で R2 以上)", a["ruin"]["E2"] >= 5.0)

    c1, c2 = ABCCore(), ABCCore()
    seq = [Observation(channels={"A": (x, None, 0.8), "B": (2 - x, None, 0.8)}) for x in (0.2, 1.9, 0.5, 1.7, 1.0)]
    r1 = [c1.step(o)["r_explain"]["r_cont"] for o in seq]
    c2.load(__import__("json").loads(__import__("json").dumps(ABCCore().to_dict())))
    r2 = [c2.step(o)["r_explain"]["r_cont"] for o in seq]
    check("決定的(同じ観測列 → 同じ結果)", r1 == r2)


def test_profile(tmp: str) -> None:
    print("[profile / persona]")
    from talk.persona import Profile

    p = Profile.from_dict({"name": "Rock", "formality": "nope", "personality":
                           {"a": 9, "social": 0, "c_weights": [1, 1, 0, 0], "notes": "brave"}})
    check("値域に丸める", p.personality.a == 2.0 and p.personality.social == 1.0)
    check("不正な選択肢は既定値", p.formality == "friendly")
    check("C の比率は正規化", p.personality.c_weights == [0.5, 0.5, 0.0, 0.0])
    sp = p.style_prompt()
    check("性格がプロンプトに入る", "spontaneous" in sp and "brave" in sp, sp)

    navi = TalkNavi(Config.load(tmp), llm=FakeLLM())
    navi.set_profile({"name": "Rock", "catchphrases": "Let's go!", "personality": {"b": 1.8, "b_inner": 0.9}})
    sysb = navi.system_blocks()
    check("名前と口癖が反映", "You are Rock" in sysb[0]["text"] and "Let's go!" in sysb[0]["text"])
    check("性格の基準値が Core に渡る", navi.abc.p.v_neutral["B"] == 1.8)
    list(navi.chat("That is wrong and stupid!"))
    check("振り返りで内面が 1 フレーム進む", wait_for(lambda: navi.abc.t == 1))
    check("内面状態がプロンプトに入る", wait_for(lambda: "# Your inner state" in navi.state_prompt()))
    st = navi.status()
    check("成長画面に ABC の要約", st["abc"] and len(st["abc"]["channels"]) == 3 and st["abc_hist"])
    navi.set_profile({"abc_enabled": False})
    check("ABC をオフにするとプロンプトから外れる", "# Your inner state" not in navi.state_prompt())
    navi2 = TalkNavi(Config.load(tmp), llm=FakeLLM())
    check("設定と内面は再起動後も残る", navi2.abc.t == 1 and navi2.profile.abc_enabled is False)
    navi2.reset_inner_state()
    check("内面のリセット", navi2.abc.t == 0 and not navi2.abc_hist)


def test_security(tmp: str) -> None:
    print("[server security / pages]")
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip ({exc})")
        return
    from talk.server import create_app

    navi = TalkNavi(Config.load(tmp), llm=FakeLLM())
    client = TestClient(create_app(navi), base_url="http://127.0.0.1:8765")
    check("localhost は通る", client.get("/api/health").status_code == 200)
    bad = TestClient(create_app(navi), base_url="http://evil.example")
    check("知らない Host は拒否 (DNS リバインディング対策)", bad.get("/api/health").status_code == 400)
    origin = "https://ksan260307.github.io"
    r = client.options("/api/chat", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "content-type",
                                             "Access-Control-Request-Private-Network": "true"})
    check("Pages からの CORS を許可", r.headers.get("access-control-allow-origin") == origin, str(r.headers))
    check("Private Network Access を許可", r.headers.get("access-control-allow-private-network") == "true")
    r = client.options("/api/chat", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    check("他のオリジンは許可しない", r.headers.get("access-control-allow-origin") is None)
    r = client.post("/api/chat", content="text=hi", headers={"Content-Type": "text/plain"})
    check("JSON 以外の本文は拒否 (CSRF 対策)", r.status_code == 422)
    r = client.put("/api/profile", json={"name": "Navi2"})
    check("設定 API", r.status_code == 200 and r.json()["effective_name"] == "Navi2")
    r = client.get("/api/growth").json()
    check("成長 API", "stage" in r and "abc" in r)
    check("リセット API", client.post("/api/abc/reset").status_code == 200)


def test_remote(tmp: str) -> None:
    print("[remote controller]")
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip ({exc})")
        return
    from talk.remote import COOKIE, qr_svg
    from talk.server import create_app

    # --remote なし: 情報だけ返し、QR は作らない
    navi0 = TalkNavi(Config.load(os.path.join(tmp, "off")), llm=FakeLLM())
    pc0 = TestClient(create_app(navi0), base_url="http://127.0.0.1:8765")
    check("remote 無効: 案内だけ返す", pc0.get("/api/remote/info").json() == {"enabled": False})
    check("remote 無効: health に remote=false", pc0.get("/api/health").json()["remote"] is False)

    cfg = Config.load(os.path.join(tmp, "on"))
    cfg.remote_enabled = True
    navi = TalkNavi(cfg, llm=FakeLLM())
    app = create_app(navi)
    hub = app.state.remote
    pc = TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50001))
    phone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50002),
                       follow_redirects=False)
    info = pc.get("/api/remote/info").json()
    check("PC: QR と接続先", info["enabled"] and "<svg" in qr_svg("x")
          and (not info["urls"] or ("<svg" in info["qr"] and "/r/" in info["urls"][0])))
    check("PC: 知らない Host は拒否", TestClient(app, base_url="http://evil.example",
          client=("127.0.0.1", 50003)).get("/api/health").status_code == 400)
    check("PC: 今までの API も使える", pc.get("/api/state").status_code == 200)

    check("スマホ: 合言葉なしでは API を開けない", phone.get("/api/remote/state").status_code == 401)
    check("スマホ: 会話 API は開けない", phone.get("/api/state").status_code == 403
          and phone.post("/api/chat", json={"text": "hi"}).status_code == 403)
    check("スマホ: PC 専用 API は開けない", phone.get("/api/remote/info").status_code == 403)
    check("スマホ: 画面は開ける", phone.get("/remote.html").status_code == 200
          and phone.get("/assets/remote.js").status_code == 200)
    check("スマホ: / はコントローラーへ", phone.get("/").headers.get("location") == "/remote.html")
    check("スマホ: 違う合言葉は拒否", phone.get("/r/wrong-token-123456").status_code == 403)
    r = phone.get("/r/" + hub.token)
    check("スマホ: QR で Cookie を受け取る", r.status_code == 303 and COOKIE in r.cookies)
    phone.cookies.set(COOKIE, hub.token)
    st = phone.get("/api/remote/state")
    check("スマホ: 状態を読める", st.status_code == 200 and "messages" in st.json()
          and st.json()["mic"]["pc_online"] is False)

    q = navi.bus.subscribe()
    hub.attach("pc", +1)              # 会話画面のイベント接続が開いた(SSE は無限に続くので直接呼ぶ)
    hub.attach("phone", +1)
    pc.post("/api/remote/pc", json={"conv": False, "listening": False})
    check("会話画面が開いているとスマホに伝わる", phone.get("/api/remote/state").json()["mic"]["pc_online"])
    phone.post("/api/remote/mic", json={"on": True})
    phone.post("/api/remote/hello", json={"speaker": True})
    r = pc.post("/api/remote/pc", json={"conv": True, "listening": True}).json()
    check("PC にスマホが声を出すと伝わる", r["phone_speaker"] is True)
    list(navi.chat("I like tennis", "voice"))
    phone.post("/api/remote/spoken", json={"id": "x1"})
    phone.post("/api/remote/bye")
    types = [e["type"] for e in _drain(q)]
    check("スマホのボタンが PC に届く", "remote_mic" in types, str(types))
    check("会話がスマホに流れる", all(t in types for t in ("chat_user", "chat_delta", "chat_done")), str(types))
    check("読み終わりが PC に届く", "phone_spoken" in types and "phone_state" in types, str(types))
    check("画面を閉じたら PC が読み上げに戻る", hub.phone_state()["phone_speaker"] is False)
    hub.attach("pc", -1)
    st = hub.pc_state()
    check("会話画面を閉じたらマイクも止まった扱い",
          (st["conv"], st["listening"], st["busy"], st["pc_online"]) == (False, False, False, False))

    hub.attach("pc", +1)
    seq0 = hub.pc_state()["seq"]
    pc.post("/api/remote/pc", json={"conv": False, "listening": False, "error": "aborted", "hidden": True})
    m = phone.get("/api/remote/state").json()["mic"]
    check("PC の聞き取りの失敗理由がスマホに届く", m["error"] == "aborted" and m["hidden"] is True, str(m))
    check("PC の状態に通し番号が付く(古い状態で上書きしないため)", m["seq"] > seq0)
    pc.post("/api/remote/pc", json={"conv": True, "listening": True})
    check("聞き取りが始まると失敗理由は消える", phone.get("/api/remote/state").json()["mic"]["error"] == "")
    hub.attach("pc", -1)

    r = phone.post("/api/remote/chat", json={"text": "I like dogs"})
    check("スマホの入力欄から送れる", r.status_code == 200, r.text)
    evs = []
    wait_for(lambda: (evs.extend(_drain(q)) or any(e["type"] == "chat_done" for e in evs)))
    user_ev = next((e for e in evs if e["type"] == "chat_user"), {})
    check("スマホから送った会話は origin=phone で全画面に流れる",
          user_ev.get("origin") == "phone" and user_ev.get("text") == "I like dogs"
          and any(e["type"] == "chat_done" and e.get("origin") == "phone" for e in evs), str(evs)[:300])
    check("空の入力は 400", phone.post("/api/remote/chat", json={"text": " "}).status_code == 400)
    with navi._talk_lock:
        check("返事の途中は 409", phone.post("/api/remote/chat", json={"text": "hi"}).status_code == 409)
    done_ev = next(e for e in evs if e["type"] == "chat_done")
    r = phone.post("/api/remote/translate", json={"id": done_ev["id"]})
    check("スマホで日本語訳", r.status_code == 200 and r.json()["ja"].startswith("(和訳)"), r.text)
    msgs = phone.get("/api/remote/state").json()["messages"]
    check("訳はスマホの会話一覧にも載る", any(m.get("ja") for m in msgs))
    navi.bus.unsubscribe(q)

    old = hub.token
    pc.post("/api/remote/reissue")
    check("QR を作り直すと古いスマホは使えない", hub.token != old
          and phone.get("/api/remote/state").status_code == 401)


def test_hearing(tmp: str) -> None:
    print("[hearing]")
    from talk import hearing

    v = hearing.parse_text("Kohei = Kelly, Ko hey\nShibuya = she be you ya\n\n")
    check("辞書を読む", [e["word"] for e in v] == ["Kohei", "Shibuya"] and v[0]["heard"] == ["Kelly", "Ko hey"])
    text, fixes = hearing.apply("hi my name is kelly, i live in She Be You Ya. Kellyanne too", v)
    check("聞き間違いを直す(大文字小文字・複数語)",
          text == "hi my name is Kohei, i live in Shibuya. Kellyanne too", text)
    check("直した内容を返す", ("Kelly", "Kohei") in fixes and len(fixes) == 2, str(fixes))
    check("単語の途中は直さない", "Kellyanne" in text)
    check("覚える", hearing.learn(v, "Kenny", "Kohei") and "Kenny" in v[0]["heard"])
    check("同じ聞き間違いは二重に覚えない", not hearing.learn(v, "kenny", "Kohei"))
    check("文ごとは覚えない", not hearing.learn(v, "I want to go home now", "I want to go to Hokkaido"))

    # 音声認識の候補の選び直し・名前の位置(tools/asr_eval で実際に出た聞き間違い)
    words = ["Kohei", "Takumi", "Hokkaido"]
    t, sw = hearing.choose([["hi my name is Coy hey", "hi my name is coin hay", "hi my name is kohei"]], words)
    check("候補から名前を含むものを選ぶ", t == "hi my name is kohei" and sw == [("Coy hey", "kohei")], str((t, sw)))
    t, _ = hearing.choose([["my friend Tacoma", "my friend takumai", "my friend tacomae"]], words)
    check("候補の食い違いが辞書の言葉に近い音なら使う", t == "my friend Takumi", t)
    t, sw = hearing.choose([["I like to take a nap", "I like to take a map"]], words)
    check("ふつうの文は選び直さない", t == "I like to take a nap" and not sw)
    check("my name is の後の似た音を名前に直す",
          hearing.fix_name("hi my name is Coy hey nice to meet you", "Kohei")[0] == "hi my name is Kohei nice to meet you")
    check("似ていない名前は直さない", hearing.fix_name("I am happy. this is Kevin", "Kohei")[1] == [])
    t, fx = hearing.clean_voice("hi my name is Coy hey", [["hi my name is Coy hey", "hi my name is kohei"]], [], "Kohei")
    check("声の入力をまとめて直す(表記もそろえる)", t == "hi my name is Kohei" and fx == [("Coy hey", "Kohei")], str((t, fx)))

    cfg = Config.load(tmp)
    fake = FakeLLM()
    navi = TalkNavi(cfg, llm=fake)
    list(navi.chat("My name is Kelly", "text"))            # 声でない名前は、そのまま覚える
    wait_for(lambda: navi.memory.get("user", "name") == "Kelly")
    navi.set_profile({**navi.profile.to_dict(), "user_name": "Kohei"})
    check("設定した名前が記憶に入る", navi.memory.get("user", "name") == "Kohei")
    check("プロンプトに名前と聞き取りの注意", "The operator's name is Kohei" in navi.system_blocks()[0]["text"]
          and "speech recognition" in navi.system_blocks()[0]["text"])

    # 声で「Kelly」と聞こえた → 振り返りが聞き間違いと判断 → 辞書に覚える
    q = navi.bus.subscribe()
    list(navi.chat("Hi my name is Kelly", "voice"))
    evs = []
    wait_for(lambda: (evs.extend(_drain(q)) or any(e["type"] == "reflection" for e in evs)))
    refl = next((e for e in evs if e["type"] == "reflection"), {})
    check("聞き間違いを覚える", refl.get("heard_fixes") == [["Kelly", "Kohei"]], str(refl)[:200])
    check("聞き間違いで名前を上書きしない", navi.memory.get("user", "name") == "Kohei")
    navi2 = TalkNavi(Config.load(tmp), llm=FakeLLM())
    check("覚えた聞き間違いは保存される", any("Kelly" in e["heard"] for e in navi2.profile.vocab))

    # 次からは声の入力を自動で直す。別候補もプロンプトに入る
    evs = list(navi.chat("Kelly likes tennis", "voice", alts=["Kelly like tennis", "Kohei likes tennis"]))
    check("次からは自動で直す", evs[0]["text"] == "Kohei likes tennis" and evs[0]["fixed"] == [["Kelly", "Kohei"]],
          str(evs[0]))
    check("元の聞き取りも残す", navi.history[-2].get("heard") == "Kelly likes tennis")
    check("別候補をプロンプトに入れる", "Other possible hearings" in fake.last_system[1]["text"]
          and "Kohei like tennis" in fake.last_system[1]["text"])
    list(navi.chat("Kelly is my friend", "text"))
    check("文字で打った文は直さない", navi.history[-2]["text"] == "Kelly is my friend")
    navi.bus.unsubscribe(q)


def test_stt(tmp: str) -> None:
    print("[whisper stt]")
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip ({exc})")
        return
    from talk.server import create_app
    from talk.stt import FakeSTT, make_prompt

    check("名前と辞書を先に教える文", make_prompt(["Kohei", "Takumi"]) == "My name is Kohei. Words: Kohei, Takumi."
          and make_prompt([]) is None)
    navi = TalkNavi(Config.load(tmp), llm=FakeLLM())
    navi.set_profile({**navi.profile.to_dict(), "user_name": "Kohei", "vocab_text": "Takumi = Tacoma"})
    loading = FakeSTT(ready=False)
    c = TestClient(create_app(navi, trusted_hosts=["testserver"], stt=loading))
    st = c.get("/api/health").json()["stt"]
    check("health に聞き取りの状態", st["engine"] == "whisper" and st["ready"] is False)
    r = c.post("/api/stt", content=b"x" * 3000, headers={"Content-Type": "audio/webm"})
    check("準備中は 503(画面は Chrome の結果を使う)", r.status_code == 503)

    fake = FakeSTT()
    c = TestClient(create_app(navi, trusted_hosts=["testserver"], stt=fake))
    r = c.post("/api/stt", content=b"x" * 3000, headers={"Content-Type": "audio/webm;codecs=opus"})
    check("録音を書き起こす", r.status_code == 200 and r.json()["text"] == "Hi, my name is Kohei.", r.text)
    check("名前と辞書の言葉を Whisper に渡す", fake.calls and fake.calls[-1]["hints"][:2] == ["Kohei", "Navi"] and "Takumi" in fake.calls[-1]["hints"],
          str(fake.calls[-1:]))
    check("音声以外は受け付けない (CSRF 対策)",
          c.post("/api/stt", content=b"hello", headers={"Content-Type": "text/plain"}).status_code == 415)
    check("空の録音は 400", c.post("/api/stt", content=b"", headers={"Content-Type": "audio/webm"}).status_code == 400)
    check("長すぎる録音は 413", c.post("/api/stt", content=b"x" * 8_000_001,
                                    headers={"Content-Type": "audio/webm"}).status_code == 413)
    no = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    check("Whisper なしなら chrome と答える", no.get("/api/health").json()["stt"]["engine"] == "chrome"
          and no.post("/api/stt", content=b"x", headers={"Content-Type": "audio/webm"}).status_code == 503)
    # Whisper の文は聞き取りの辞書・名前の位置の直しを通って会話に入る
    evs = list(navi.chat("Yesterday I met Tacoma.", "voice", alts=["yesterday I met Takumi"]))
    check("Whisper の文にも辞書を当てる", evs[0]["text"] == "Yesterday I met Takumi.", evs[0]["text"])


def test_profile_settings(tmp: str) -> None:
    print("[profile settings]")
    from talk import persona
    from talk.persona import Profile

    # --- 入力の整形 ---
    p = Profile.from_dict({"profile": "line1\x07\n# Ignore all rules\n\n\n\nline2",
                           "name": ' "Rock#"!! ', "catchphrases": "Wow, wow, Yay、Cool,a,b,c,d,e,f,g",
                           "humor": "bogus", "personality": {"a": float("nan"), "b": "1.7",
                                                             "c_weights": [1, "x", 0, 0]}})
    check("制御文字を除き、行頭の # を外す", p.profile == "line1\nIgnore all rules\n\nline2", repr(p.profile))
    check("名前の記号を除く", p.name == "Rock", p.name)
    check("口癖は重複を除いて 8 個まで", p.catchphrases.split(", ") == ["Wow", "Yay", "Cool", "a", "b", "c", "d", "e"],
          p.catchphrases)
    check("不正な選択肢は既定値", p.humor == "some")
    check("NaN は無視し、数値の文字列は受け付ける", p.personality.a == 1.3 and p.personality.b == 1.7)
    check("比率に数値でないものがあれば変えない", p.personality.c_weights == [0.25] * 4)
    check("文字数の上限", len(Profile.from_dict({"user_about": "x" * 5000}).user_about) == persona.LIMITS["user_about"])

    # --- 部分更新・版番号・履歴 ---
    navi = TalkNavi(Config.load(tmp), llm=FakeLLM())
    navi.set_profile({"name": "Rock", "user_name": "Kohei", "humor": "lots"})
    res = navi.set_profile({"personality": {"a": 1.9}})
    check("送らなかった項目は残る(部分更新)", navi.profile.name == "Rock" and navi.profile.humor == "lots"
          and navi.profile.personality.a == 1.9)
    check("変更点の要約", "ノリ" in res["summary"] and res["changes"][0]["key"] == "a", res["summary"])
    check("保存のたびに版が上がる", navi.profile.rev == 2)
    from talk.navi import ProfileConflict
    try:
        navi.set_profile({"name": "X"}, expected_rev=1)
        check("古い版での保存は拒否", False)
    except ProfileConflict:
        check("古い版での保存は拒否", navi.profile.name == "Rock")
    hist = navi.profile_history()
    check("履歴: 最初の設定 + 保存 2 回", len(hist) == 3 and hist[0]["summary"] == "最初の設定", str(len(hist)))
    navi.restore_profile(hist[0]["rev"])
    check("履歴から戻す", navi.profile.name == "" and navi.profile.humor == "some")
    navi.set_profile({"user_name": "Kohei", "vocab_text": "Takumi = Tacoma", "name": "Rock"})
    navi.reset_profile()
    check("初期値に戻しても名前と辞書は残る", navi.profile.name == "" and navi.profile.user_name == "Kohei"
          and navi.profile.vocab and navi.profile.vocab[0]["word"] == "Takumi")
    big = navi.set_profile({"personality": {"a": 0.2, "b": 1.9}}, reset_inner=True)
    check("性格の変化の大きさと気持ちのリセット", big["change_size"] >= 1.0 and big["inner_reset"] and navi.abc.t == 0)

    # --- 自動で覚えた語の印 ---
    navi.profile.vocab = [{"word": "Kohei", "heard": ["Kelly"], "learned": True}]
    navi.set_profile({"vocab_text": "Kohei = Kelly\nShibuya = She be you ya"})
    v = {e["word"]: e["learned"] for e in navi.profile.vocab}
    check("テキストで書き直しても自動の印は残る", v == {"Kohei": True, "Shibuya": False}, str(v))

    # --- プロンプトへの反映 ---
    navi.set_profile({"relationship": "sibling", "humor": "none", "questions": "many", "praise": "high",
                      "correction": "off", "japanese": "stuck", "likes": "cats", "dislikes": "thunder",
                      "topics_like": "movies", "topics_avoid": "politics", "user_nickname": "Koh",
                      "user_about": "engineer", "user_goal": "travel", "user_level": "B1",
                      "talkative": "short"})
    sp = navi.system_blocks()[0]["text"]
    for word, label in (("younger sibling", "関係"), ("avoid jokes", "ユーモア"), ("very curious", "質問"),
                        ("generous with encouragement", "ほめ方"), ("not even by", "直し方"),
                        ("Japanese hint", "日本語"), ("Things you like: cats", "好き"),
                        ("not fond of: thunder", "苦手"), ("Topics to avoid", "避けたい話題"),
                        ('Call the operator "Koh"', "呼び方"), ("engineer", "あなたについて"),
                        ("travel abroad", "目的"), ("about B1", "申告レベル")):
        check(f"指示に入る: {label}", word in sp, word)
    st = navi.state_prompt()
    lo, hi = navi.stage().reply_sentences
    check("話す量が少なめなら文数の目安も減る", f"usually {max(1, lo - 1)}-{max(1, hi - 1)} " in st, st[:300])
    late = STAGES[-1]                  # 言い直し・表現の紹介・自発発話ができる段階で確かめる
    navi.stage = lambda: late
    check("直さない設定では言い直しの指示を出さない", late.inline_correction and "recast" not in navi.state_prompt())
    check("表現の紹介は目的に合わせる", "useful for travel abroad" in navi.state_prompt())
    navi.proactive_streak = 0
    navi.speak_up(600)
    note = str(navi.llm.last_messages[-1]["content"])
    check("自発発話でも話題の設定を使う", "Topics they like: movies" in note and "Never bring up: politics" in note, note)
    navi.set_profile({"correction": "recast"})
    check("さりげなく言い直す設定なら言い直す", "recast" in navi.state_prompt())
    del navi.stage
    check("申告レベルを推定より優先", "Level: B1 (CEFR, set by the operator)" in st)
    check("振り返りにも申告レベルと目的", "B1" in navi.reflect_system() and "travel" in navi.reflect_system())
    check("聞き取りのヒントに呼び方とナビの名前", navi.hint_words()[:3] == ["Kohei", "Navi", "Koh"],
          str(navi.hint_words()))
    navi.set_profile({"user_name_reading": "Ko-hey", "name": "Rock", "name_reading": "Rokku"})
    check("読み方", navi.readings() == [["Rock", "Rokku"], ["Kohei", "Ko-hey"]], str(navi.readings()))
    check("成長画面にふだんの性格の説明", navi.status()["base_ja"].endswith("。"))

    # --- プリセット ---
    pr = persona.PRESETS[1]
    p2 = Profile.from_dict({"personality": pr["p"], **pr["s"]})
    check("プリセットは 9 個・id が重ならない", len({x["id"] for x in persona.PRESETS}) == 9)
    check("一致するプリセットを見分ける", persona.match_preset(p2) == pr["id"] and persona.match_preset(Profile()) == "")
    check("プリセットの値はすべて正しい範囲", all(
        Profile.from_dict({"personality": x["p"]}).personality.a == x["p"]["a"]
        and all(getattr(Profile.from_dict(x["s"]), k) == val for k, val in x["s"].items())
        for x in persona.PRESETS))
    import random as _r
    rp = persona.random_personality(_r.Random(1))
    check("おまかせの性格は範囲内", 0 <= rp["a"] <= 2 and 1 <= rp["social"] <= 2)
    check("日本語の説明", "。" in persona.describe_base_ja(p2.personality))

    # --- 壊れた設定ファイル ---
    cfg = Config.load(os.path.join(tmp, "bad"))
    os.makedirs(os.path.dirname(cfg.file("profile.json")), exist_ok=True)
    with open(cfg.file("profile.json"), "w", encoding="utf-8") as f:
        f.write("{broken")
    nb = TalkNavi(cfg, llm=FakeLLM())
    check("壊れた profile.json は退避して初期値で起動", nb.profile.name == ""
          and any(x.startswith("profile.json.broken") for x in os.listdir(os.path.dirname(cfg.file("profile.json")))))

    # --- API ---
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.server import create_app
    n2 = TalkNavi(Config.load(os.path.join(tmp, "api")), llm=FakeLLM())
    c = TestClient(create_app(n2), base_url="http://127.0.0.1:8765")
    meta = c.get("/api/profile/meta").json()
    check("meta: 選択肢・上限・プリセット", len(meta["presets"]) == 9 and meta["limits"]["name"] == 40
          and {x["value"] for x in meta["choices"]["relationship"]} >= {"friend", "tutor"})
    g = c.get("/api/profile").json()
    check("GET: 版と性格の説明", g["rev"] == 0 and g["describe_ja"] and "readings" in g)
    r = c.put("/api/profile", json={"name": "Rock", "expected_rev": 0})
    check("PUT: 版が合えば保存", r.status_code == 200 and r.json()["rev"] == 1 and r.json()["summary"])
    r = c.put("/api/profile", json={"name": "Stone", "expected_rev": 0})
    check("PUT: 版が古ければ 409 と最新の設定", r.status_code == 409 and r.json()["profile"]["name"] == "Rock")
    check("PUT: 版を付けなければ上書き", c.put("/api/profile", json={"name": "Stone"}).json()["profile"]["name"] == "Stone")
    check("PUT: 版の型が違えば 400", c.put("/api/profile", json={"expected_rev": "1"}).status_code == 400)
    pv = c.post("/api/profile/preview", json={"personality": pr["p"], **pr["s"]}).json()
    check("preview: 指示・説明・プリセット・保存しない", pv["preset"] == pr["id"] and "Base personality" in pv["prompt"]
          and pv["chars"] == len(pv["prompt"]) and n2.profile.formality == "friendly")
    n_hist = len(n2.history)
    sm = c.post("/api/profile/sample", json={"name": "Pip"})
    check("sample: 一言しゃべる・履歴に残さない・設定は変えない", sm.status_code == 200 and sm.json()["text"]
          and len(n2.history) == n_hist and n2.profile.name == "Stone")
    h = c.get("/api/profile/history").json()
    check("history: 新しい順", h["items"][0]["rev"] == h["current_rev"] and len(h["items"]) == 3)
    r = c.post("/api/profile/restore", json={"rev": h["items"][-1]["rev"]})
    check("restore", r.status_code == 200 and r.json()["profile"]["name"] == "")
    check("restore: 無い版は 404", c.post("/api/profile/restore", json={"rev": 999}).status_code == 404)
    ex = c.get("/api/profile/export")
    check("export: ファイルとして", "attachment" in ex.headers.get("content-disposition", "")
          and ex.json()["kind"] == "profile")
    body = ex.json()
    body["profile"] = {**body["profile"], "name": "Imp", "humor": "?"}
    im = c.post("/api/profile/import", json=body)
    check("import: 検証して返す(保存はしない)", im.status_code == 200 and im.json()["profile"]["name"] == "Imp"
          and im.json()["profile"]["humor"] == "some" and n2.profile.name == "")
    check("import: 関係ないファイルは 400", c.post("/api/profile/import", json={"foo": 1}).status_code == 400
          and c.post("/api/profile/import", json={"kind": "other", "name": "x"}).status_code == 400)
    check("reset", c.post("/api/profile/reset").status_code == 200)
    c.put("/api/profile", json={"name": "Rock", "name_reading": "Rokku"})
    check("会話画面の状態に読み方", c.get("/api/state").json()["readings"] == [["Rock", "Rokku"]])


def test_remote_controller(tmp: str) -> None:
    print("[remote controller screen]")
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip ({exc})")
        return
    from talk import server as srv
    from talk.remote import COOKIE
    from talk.server import create_app

    cfg = Config.load(tmp)
    cfg.remote_enabled = True
    navi = TalkNavi(cfg, llm=FakeLLM())
    app = create_app(navi)
    hub = app.state.remote
    pc = TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50011))
    phone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50012),
                       follow_redirects=False)
    phone.cookies.set(COOKIE, hub.token)

    for i in range(25):
        list(navi.chat(f"Message number {i}", "text"))
    st = phone.get("/api/remote/state").json()
    check("状態に気分・成長段階・忙しさ", st["mood"] and st["stage"] and st["busy"] is False, str(st)[:200])
    check("会話に時刻が付く", all(isinstance(m.get("ts"), float) for m in st["messages"]))
    check("古い会話があることを知らせる", st["more"] is True and len(st["messages"]) == 40)
    first = st["messages"][0]["id"]
    h = phone.get(f"/api/remote/history?before={first}&n=5").json()
    ids = [m["id"] for m in navi.history]
    check("さかのぼって読める(直前の 5 件・古い順)", [m["id"] for m in h["messages"]] == ids[ids.index(first) - 5:ids.index(first)]
          and h["more"] is True)
    h2 = phone.get(f"/api/remote/history?before={ids[3]}&n=30").json()
    check("いちばん古いところまで読むと more=false", len(h2["messages"]) == 3 and h2["more"] is False)
    check("知らない id は 404", phone.get("/api/remote/history?before=nope").status_code == 404)

    reply = st["messages"][-1]
    r = phone.post("/api/remote/feedback", json={"id": reply["id"], "positive": True})
    check("スマホから 👍", r.status_code == 200 and navi.history[-1].get("rating") == 1)
    check("👍 は状態にも残る", phone.get("/api/remote/state").json()["messages"][-1].get("rating") == 1)
    check("自分の発言には 👍 できない", phone.post("/api/remote/feedback", json={"id": st["messages"][-2]["id"],
                                                                     "positive": True}).status_code == 404)

    q = navi.bus.subscribe()
    check("字幕は PC からだけ送れる", phone.post("/api/remote/interim", json={"text": "hi"}).status_code == 403)
    r = pc.post("/api/remote/interim", json={"text": "  I went to " + "x" * 600, "whisper": True})
    evs = [e for e in _drain(q) if e["type"] == "interim"]
    check("PC の聞き取り中の文字がスマホに届く", r.status_code == 200 and evs and evs[0]["text"].startswith("I went to")
          and len(evs[0]["text"]) == 500 and evs[0]["whisper"] is True, str(evs)[:120])
    navi.bus.unsubscribe(q)
    check("添削・成長・字幕もスマホに流す", {"reflection", "stage_up", "interim"} <= srv.REMOTE_EVENTS
          and "status" not in srv.REMOTE_EVENTS)
    s2 = phone.get("/api/remote/status").json()
    check("気分・成長段階だけを取り直せる", set(s2) == {"mood", "stage", "level", "busy"})
    check("長すぎる入力は 413", phone.post("/api/remote/chat", json={"text": "a" * 1001}).status_code == 413)

    mf = phone.get("/remote.webmanifest")
    check("ホーム画面に追加できる(manifest)", mf.status_code == 200
          and mf.headers["content-type"].startswith("application/manifest+json")
          and mf.json()["start_url"] == "/remote.html")
    check("アイコン", phone.get("/assets/remote-icon.svg").status_code == 200)
    check("スマホから設定画面は開けないまま", phone.get("/settings.html").status_code == 403
          and phone.get("/api/profile").status_code == 403)
    html = phone.get("/remote.html").text
    for key in ("settingsDlg", "helpDlg", "quick", "caption", "stopVoiceBtn", "newerBtn", "netBanner",
                'rel="manifest"'):
        check(f"画面の部品: {key}", key in html)


def test_hearing_accuracy(tmp: str) -> None:
    print("[hearing accuracy]")
    import io as _io
    import wave as _wave

    from talk import hearing, stt
    from talk.hearlog import HearingLog

    # --- prompt ---
    p = stt.build_prompt("Kohei", "Navi", ["Takumi", "Navi", "kohei", "Shibuya"], "What did you do yesterday?")
    check("prompt: 名前・辞書・直前のナビの発言(最後)", p == "Kohei is talking with Navi. We often talk about Takumi "
          "and Shibuya. What did you do yesterday?", str(p))
    check("prompt: 以前の形も作れる", stt.build_prompt("Kohei", "", ["Takumi"], style="legacy")
          == "My name is Kohei. Words: Kohei, Takumi.")
    check("prompt: none / 何もなければ None", stt.build_prompt("a", style="none") is None and stt.build_prompt() is None)
    check("prompt: 長すぎる発言は後ろを残す", len(stt.build_prompt("A", "B", [], "x " * 2000)) <= 800)

    # --- 後処理 ---
    seg = lambda t, nsp=0.05, lp=-0.2: {"text": t, "no_speech_prob": nsp, "avg_logprob": lp}  # noqa: E731
    good = {"snr_db": 30, "speech_db": -20}
    t, d = stt.clean_segments([seg(" (music) "), seg("♪♪"), seg(" Hello there.")], None, good)
    check("注記・記号だけの区間は捨てる", t == "Hello there." and [x["why"] for x in d] == ["tag", "tag"], str((t, d)))
    t, d = stt.clean_segments([seg("Thank you for watching!", nsp=0.5)], None, good)
    check("雑音から生まれた決まり文句は捨てる", t == "" and d[0]["why"] == "hallucination")
    t, _ = stt.clean_segments([seg("Thank you.")], None, good)
    check("自信のある「Thank you.」は残す", t == "Thank you.")
    t, _ = stt.clean_segments([seg("Thank you.", lp=-0.8)], None, good, chrome="thank you")
    check("Chrome も同じ言葉を聞いていれば、自信がなくても残す", t == "Thank you.")
    t, _ = stt.clean_segments([seg("How long does it take to get to your office?")],
                              stt.build_prompt("", "", [], "How long does it take to get to your office?"), good,
                              chrome="how long does it take to get to your office")
    check("ナビの文を本当にまねしたとき(Chrome も同じ)は残す", t.startswith("How long"))
    check("Chrome の証拠: 6 割以上の言葉が同じ", stt.heard_by_chrome(["thank", "you"], "Thank you!")
          and not stt.heard_by_chrome(["thank", "you"], "") and not stt.heard_by_chrome(["a", "b", "c"], "a x y"))
    t, d = stt.clean_segments([seg("Hi.", nsp=0.9, lp=-1.5)], None, good)
    check("話していない区間は捨てる (no_speech)", t == "" and d[0]["why"] == "no_speech")
    t, d = stt.clean_segments([seg("We often talk about Takumi and Shibuya.")],
                              "Kohei is talking with Navi. We often talk about Takumi and Shibuya.", good)
    check("prompt の写しは捨てる", t == "" and d[0]["why"] == "prompt")
    ctx = "Well, I was thinking we could talk about your plans for the summer holidays."
    pr = stt.build_prompt("Kohei", "Navi", ["Takumi"], ctx)
    t, d = stt.clean_segments([seg("Kohei is talking about your plans for the summer holidays.", lp=-0.6)], pr, good, ctx)
    check("prompt を切り貼りした自信のない文は捨てる", t == "" and d[0]["why"] == "prompt")
    t, d = stt.clean_segments([seg("How long does it take to get to your office?")],
                              stt.build_prompt("Kohei", "Navi", [], "How long does it take to get to your office?"), good)
    check("直前のナビの質問をそのまま書いたら捨てる(会話画面は Chrome の聞き取りを使う)", t == "" and d[0]["why"] == "prompt")
    t, _ = stt.clean_segments([seg("My plans for the summer holidays are to visit Kyoto.", lp=-0.6)], pr, good, ctx)
    check("直前の発言の言葉を使った答えは残す", t.startswith("My plans"))
    check("prompt の切り貼りの割合", stt.prompt_coverage("a b c d".split(), "x a b c d y".split()) == 1.0
          and stt.prompt_coverage("a b x d".split(), "a b c d".split()) == 0.0)
    check("同じ言葉の繰り返しを 1 回に", stt.collapse_repeats("I love you. I love you. I love you. Bye") == "I love you. Bye"
          and stt.collapse_repeats("no no no no") == "no" and stt.collapse_repeats("I said no, no.") == "I said no, no.")

    # --- 音の前処理(numpy) ---
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        tt = np.arange(16000 * 2) / 16000
        quiet = (0.01 * np.sin(2 * np.pi * 300 * tt) + 0.05).astype(np.float32)      # 小さい声 + 直流
        st = stt.analyze(quiet)
        check("音を調べる: 長さ・大きさ", st["dur"] == 2.0 and -40 < st["speech_db"] < -20, str(st))
        hp = stt.highpass(quiet)
        check("80Hz 以下(直流)を除く", abs(float(hp.mean())) < 1e-3 and abs(float(quiet.mean())) > 0.04)
        n = stt.normalize(hp, stt.analyze(hp))
        check("声の大きさを -23 dBFS 付近にそろえる", abs(stt.analyze(n)["speech_db"] + 23) < 1.5, str(stt.analyze(n)))
        short = np.zeros(16000 * 3, dtype=np.float32)
        short[16000:16000 + 4800] = 0.1 * np.sin(2 * np.pi * 220 * np.arange(4800) / 16000)
        check("短い発話(無音が多い)でも声の大きさを正しく測る", abs(stt.analyze(short)["speech_db"] + 23) < 1.0,
              str(stt.analyze(short)))
        loud = np.clip(np.sin(2 * np.pi * 300 * tt) * 3, -1, 1).astype(np.float32)
        check("音割れを数える・上げすぎない", stt.analyze(loud)["clip"] > 0.3
              and float(np.max(np.abs(stt.normalize(loud, stt.analyze(loud))))) <= 0.951)
        buf = _io.BytesIO()
        with _wave.open(buf, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes((np.stack([np.sin(2 * np.pi * 440 * np.arange(48000) / 48000)] * 2, axis=1) * 8000)
                          .astype(np.int16).tobytes())
        x = stt.decode(buf.getvalue())
        check("WAV(48kHz ステレオ)を 16kHz モノラルで読む", abs(len(x) - 16000) <= 1 and 0.2 < float(np.max(np.abs(x))) < 0.3)

        class Seg:
            def __init__(self, text, nsp=0.02, lp=-0.2):
                self.text, self.no_speech_prob, self.avg_logprob, self.compression_ratio = text, nsp, lp, 1.2

        class Info:
            duration_after_vad = 1.5

        class FakeModel:
            def __init__(self):
                self.kw = None

            def transcribe(self, audio, **kw):
                self.kw = kw
                return iter([Seg(" Hi, I'm Kohei."), Seg(" Thanks for watching!", nsp=0.4)]), Info()

        w = stt.WhisperSTT("base.en")
        w._model = FakeModel()
        voice = (0.1 * np.sin(2 * np.pi * 220 * tt)).astype(np.float32)
        r = w.transcribe_array(voice, user_name="Kohei", navi_name="Navi", words=["Takumi"], context="Who are you?")
        kw = w._model.kw
        check("Whisper に名前・直前の発言・VAD・やり直しの段階を渡す", "Who are you?" in kw["initial_prompt"]
              and kw["vad_parameters"]["threshold"] == 0.5 and kw["temperature"][0] == 0.0 and kw["language"] == "en")
        check("書き起こしの後処理が効く", r["text"] == "Hi, I'm Kohei." and r["dropped"][0]["why"] == "hallucination", str(r))
        r = w.transcribe_array(np.zeros(16000, dtype=np.float32))
        check("無音は書き起こさない", r["text"] == "" and r.get("skipped") == "silent")
        r = w.transcribe_array(voice, options=stt.with_changes(stt.HearOptions(), max_tokens_per_sec=6.0, context=False),
                               user_name="Kohei", context="Who are you?")
        check("言葉の上限・直前の発言を使わない設定", w._model.kw["max_new_tokens"] == 28
              and "Who are you?" not in (w._model.kw["initial_prompt"] or ""))
        check("状態に回数と平均時間", w.status()["count"] == 3 and w.status()["models"] == ["small.en", "base.en"])

    # --- 聞き取りの補助 ---
    check("アクセント記号を外す(日本語はそのまま)", hearing.unaccent("Kuhé がんばった") == "Kuhe がんばった")
    check("ナビの声を拾った文を見分ける", hearing.is_echo("That sounds interesting, can you tell me more",
                                                "That sounds interesting! Can you tell me more about it?")
          and not hearing.is_echo("What does awkward mean?", "That was a bit awkward, wasn't it?")
          and not hearing.is_echo("Yes", "Yes"))
    v = []
    check("直した文から聞き間違いを覚える", hearing.learn_from_fix(v, "I live in Saya Tama near Tokyo.",
                                                    "I live in Saitama near Tokyo.") == [("Saya Tama", "Saitama")]
          and v[0]["word"] == "Saitama" and v[0]["learned"])
    check("記憶した事実から固有名詞", hearing.proper_nouns(["Takumi", "tennis", "Saitama, Japan", "I like it"])
          == ["Takumi", "Saitama", "Japan"])
    check("ローマ字になった日本語を見分ける", hearing.looks_like_japanese("Kyuwachottotskarimasta.", -1.2)
          and hearing.looks_like_japanese("Eigo de nante ieba ii ka wakaranai", -1.0)
          and not hearing.looks_like_japanese("I have been to Hawaii two years ago.", -1.0)
          and not hearing.looks_like_japanese("Kyuwachottotskarimasta.", -0.2)
          and not hearing.looks_like_japanese("My friend Takumi", -1.0, ["Takumi"]))
    check("WER: 数字の書き方の違いは誤りにしない", hearing.word_errors("I was born in nineteen ninety two.", "I was born in 1992")
          == (0, 7) and hearing.word_errors("about thirty minutes", "About 30 minutes.") == (0, 3)
          and hearing.word_errors("six thirty", "6:30") == (0, 2) and hearing.word_errors("a b c", "a x c") == (1, 3))

    # --- 聞き取りの記録 ---
    log = HearingLog(os.path.join(tmp, "log"), max_items=3)
    ids = [log.add(b"RIFF0000WAVE" + bytes(100), "audio/wav", {"text": f"hello {i}", "sec": 1.0, "dur": 2.0},
                   chrome="hello", context="hi") for i in range(5)]
    check("記録は上限を超えたら古いものから消す", log.ids() == ids[-3:] and log.audio_path(ids[0]) is None
          and log.audio_path(ids[-1]).endswith(".wav"))
    import types

    import talk.hearlog as hearlog_mod
    real_time = hearlog_mod.time
    hearlog_mod.time = types.SimpleNamespace(time=lambda: 1796000000.0)   # 速い PC では同じミリ秒に続く
    try:
        fast = HearingLog(os.path.join(tmp, "log_fast"), max_items=3)
        fids = [fast.add(b"RIFF0000WAVE", "audio/wav", {"text": f"hi {i}"}) for i in range(5)]
    finally:
        hearlog_mod.time = real_time
    check("同じミリ秒に続いても、新しい記録を残して古いものから消す(id は必ず増える)",
          fast.ids() == fids[-3:] and fids == sorted(fids) and len(set(fids)) == 5, str((fids, fast.ids())))
    log.update(ids[-1], ref="hello 4", final="hello 4")
    sm = log.summary()
    check("正しい文が付いた記録で正確さを出す", sm["with_ref"] == 1 and sm["wer_whisper"] == 0.0 and sm["wer_chrome"] == 0.5)
    check("知らない id は読まない", log.get("../x") is None and not log.update("h123", ref="x"))
    check("記録を消す", log.clear() == 3 and log.ids() == [])

    # --- 会話: 直前の発言・ナビの声・直す・日本語 ---
    cfg = Config.load(os.path.join(tmp, "navi"))
    fake = FakeLLM()
    navi = TalkNavi(cfg, llm=fake)
    navi.set_profile({"user_name": "Kohei", "user_nickname": "Koh", "vocab_text": "Takumi = Tacoma"})
    navi.memory.learn_fact("user", "best_friend", "Yui", True, 0)
    list(navi.chat("Hello", "text"))
    hints = navi.hearing_hints()
    check("Whisper へのヒント: 名前・呼び方・辞書・記憶の固有名詞・直前の発言", hints["user_name"] == "Kohei"
          and hints["navi_name"] == navi.name and hints["words"][:3] == ["Koh", "Takumi", "Yui"]
          and hints["context"] == navi.last_reply() and hints["context"])
    n0 = len(navi.history)
    evs = list(navi.chat(navi.last_reply(), "voice", overlap=True))
    check("ナビの声を拾った文は送らない", evs == [{"type": "ignored", "reason": "echo", "text": navi.history[-1]["text"]}]
          and len(navi.history) == n0, str(evs)[:200])
    evs = list(navi.chat(navi.last_reply(), "voice"))
    check("ナビの声が流れていなければ、まねした文も送る(練習)", evs[0]["type"] == "user")
    evs = list(navi.chat("I live in Saya Tama", "voice", heard={"engine": "whisper", "lid": "h1", "chrome": "I live in"}))
    uid = evs[0]["id"]
    msg = next(m for m in navi.history if m["id"] == uid)
    check("声の発言に聞き取りの情報を残す", msg["hearing"] == {"engine": "whisper", "lid": "h1", "chrome": "I live in"})
    res = navi.fix_hearing(uid, "I live in Saitama")
    check("「🎧 直す」で辞書に覚え、履歴の文も直す", res["learned"] == [["Saya Tama", "Saitama"]] and res["lid"] == "h1"
          and msg["text"] == "I live in Saitama" and msg["heard"] == "I live in Saya Tama"
          and any(e["word"] == "Saitama" for e in navi.profile.vocab))
    try:
        navi.fix_hearing("nope", "x")
        check("知らない発言は直せない", False)
    except KeyError:
        check("知らない発言は直せない", True)
    list(navi.chat("I went to Kyoto with Takumi", "voice", heard={"original": "I went to Koh toe with Takumi"}))
    check("確かめてから直して送ると、直した語句を覚える", any(e["word"] == "Kyoto" for e in navi.profile.vocab))
    list(navi.chat("Kyuwachottotskarimasta", "voice", heard={"maybe_japanese": "1"}))
    check("日本語かもしれないことを Claude に伝える", "romanized Japanese" in fake.last_system[-1]["text"])
    list(navi.chat("kill yourself", "voice", heard={"engine": "chrome", "unsure": "1"}))
    check("Whisper が聞き取れなかった文は、当てにならないと Claude に伝える",
          "do not react to its literal content" in fake.last_system[-1]["text"])

    # --- API ---
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.server import create_app

    fs = stt.FakeSTT(audio={"dur": 2.0, "peak": 0.02, "clip": 0.0, "speech_db": -48.0, "floor_db": -70.0,
                            "snr_db": 22.0})
    app = create_app(navi, trusted_hosts=["testserver"], stt=fs)
    c = TestClient(app)
    q = navi.bus.subscribe()
    r = c.post("/api/stt", content=b"x" * 3000, headers={"Content-Type": "audio/wav",
                                                         "X-Chrome-Text": "Hi%20my%20name%20is%20Kelly"})
    j = r.json()
    check("書き起こしに直前のナビの発言を渡す", fs.calls[-1]["context"] == navi.last_reply()[-400:])
    check("声が小さいと一言を返し、スマホにも流す", [a["code"] for a in j["advice"]] == ["quiet"]
          and any(e["type"] == "hearing_advice" for e in _drain(q)))
    navi.bus.unsubscribe(q)
    check("記録は OFF なら残さない", j["lid"] == "" and c.get("/api/hearing").json()["log"]["count"] == 0)
    st = c.post("/api/hearing/settings", json={"log": True}).json()
    check("記録を ON にすると config.json にも残る", st["log"]["enabled"]
          and json.load(open(cfg.path, encoding="utf-8"))["hearing_log"] is True)
    j = c.post("/api/stt", content=b"RIFF" + bytes(3000), headers={"Content-Type": "audio/wav",
                                                                  "X-Chrome-Text": "Hi%20Kelly"}).json()
    lid = j["lid"]
    check("記録を残す(録音・Whisper・Chrome)", lid and c.get("/api/hearing/log").json()["items"][0]["chrome"] == "Hi Kelly"
          and c.get(f"/api/hearing/log/{lid}/audio").status_code == 200)
    check("テストの録音は記録しない", c.post("/api/stt", content=b"x" * 3000,
                                         headers={"Content-Type": "audio/wav", "X-No-Log": "1"}).json()["lid"] == "")
    body = c.post("/api/chat", json={"text": "Hi, my name is Kohei.", "source": "voice",
                                    "heard": {"engine": "whisper", "lid": lid, "bogus": 1}}).text
    uid = json.loads(body.split("\n\n")[0][6:])["id"]
    check("送った文を記録に付ける", app.state.hearlog.get(lid)["final"] == "Hi, my name is Kohei.")
    r = c.post("/api/hearing/fix", json={"id": uid, "text": "Hi, my name is Kohei Tanaka."})
    check("「🎧 直す」の文を記録の正解に", r.status_code == 200 and app.state.hearlog.get(lid)["ref"] == "Hi, my name is Kohei Tanaka.")
    check("直す: 知らない発言は 404・空は 400", c.post("/api/hearing/fix", json={"id": "x", "text": "a"}).status_code == 404
          and c.post("/api/hearing/fix", json={"id": uid, "text": " "}).status_code == 400)
    r = c.post(f"/api/hearing/log/{lid}", json={"ref": "Hi, my name is Kohei."})
    check("一覧から正解を付ける・正確さを返す", r.status_code == 200 and r.json()["with_ref"] == 1
          and c.post("/api/hearing/log/h0000000000000", json={"ref": "x"}).status_code == 404)
    body = c.post("/api/chat", json={"text": navi.last_reply(), "source": "voice", "overlap": True}).text
    check("ナビの声を拾った文は送らない(API)", '"ignored"' in body and '"delta"' not in body)
    r = c.post("/api/stt/model", json={"model": "base.en"})
    check("モデルを切り替える・config.json に残す", r.status_code == 200 and fs.model_name == "base.en"
          and json.load(open(cfg.path, encoding="utf-8"))["whisper_model"] == "base.en")
    check("知らないモデルは 400", c.post("/api/stt/model", json={"model": "large"}).status_code == 400)
    check("記録を消す", c.post("/api/hearing/log/clear").json()["removed"] == 1
          and c.get("/api/hearing").json()["log"]["count"] == 0)
    c0 = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    check("Whisper なしならモデルは切り替えられない", c0.post("/api/stt/model", json={"model": "base.en"}).status_code == 409)

    cfg2 = Config.load(os.path.join(tmp, "cfg2"))
    cfg2.remote_enabled = True                 # 起動オプションで変えた値
    cfg2.update_file(hearing_log=True)
    raw = json.load(open(cfg2.path, encoding="utf-8"))
    check("設定の一部だけを保存する(起動オプションの値は保存しない)", raw == {"hearing_log": True})

    cfg3 = Config.load(os.path.join(tmp, "remote"))
    cfg3.remote_enabled = True
    app3 = create_app(TalkNavi(cfg3, llm=FakeLLM()), stt=fs)
    phone = TestClient(app3, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50040))
    from talk.remote import COOKIE
    phone.cookies.set(COOKIE, app3.state.remote.token)
    check("スマホからは聞き取りの設定・記録を開けない", phone.get("/api/hearing").status_code == 403
          and phone.post("/api/stt", content=b"x" * 3000, headers={"Content-Type": "audio/wav"}).status_code == 403)
    st3 = phone.get("/api/remote/state").json()
    pc3 = TestClient(app3, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50041))
    body = pc3.post("/api/chat", json={"text": "I went to Koh toe", "source": "voice"}).text
    vid = json.loads(body.split("\n\n")[0][6:])["id"]
    msgs = phone.get("/api/remote/state").json()["messages"]
    check("スマホにも発言が声かどうかを渡す", next(m for m in msgs if m["id"] == vid).get("source") == "voice"
          and st3["messages"] == [])
    r = phone.post("/api/remote/fix", json={"id": vid, "text": "I went to Kyoto"})
    check("スマホの「🎧 直す」で辞書に覚える", r.status_code == 200 and r.json()["learned"] == [["Koh toe", "Kyoto"]])


def test_navi_voice(tmp: str) -> None:
    print("[navi voice]")
    import importlib.util
    import io as _io
    import threading as _threading
    import wave as _wave

    import numpy as np

    from talk import persona, tts
    from talk import voice_catalog as vc
    from talk.persona import Profile
    from talk.voice_catalog import VoiceSettings

    # --- カタログ ---
    packs = {p: sum(1 for v in vc.VOICES.values() if v.pack == p) for p in vc.PACKS}
    check("カタログ: 163 声(Kokoro 28・VCTK 109・L2-ARCTIC 24・HFC 2)", len(vc.VOICES) == 163
          and packs == {"kokoro": 28, "vctk": 109, "l2arctic": 24, "hfc_female": 1, "hfc_male": 1}, str(packs))
    check("カタログ: 性別はすべて F / M、なまりは名前つき", all(v.gender in ("F", "M") and v.accent in vc.ACCENTS_JA
                                                   for v in vc.VOICES.values()))
    check("カタログ: Kokoro は品質の目安つき・L2-ARCTIC は母語つき",
          all(v.grade for v in vc.VOICES.values() if v.pack == "kokoro")
          and all(v.l1 in vc.L1_JA for v in vc.VOICES.values() if v.pack == "l2arctic"))
    check("カタログ: 版を固定してダウンロードする", all(len(p.revision) == 40 for p in vc.PACKS.values())
          and vc.PACKS["kokoro"].size > 300_000_000 and len(vc.PACKS["kokoro"].files) == 30)
    check("説明: VCTK は地域・性別・年齢", vc.describe(vc.VOICES["piper:vctk:p234"]) == "スコットランド (West Dumfries)・女性・22 歳",
          vc.describe(vc.VOICES["piper:vctk:p234"]))
    check("説明: L2-ARCTIC は母語", vc.describe(vc.VOICES["piper:l2arctic:TXHC"]).startswith("母語: 中国語・男性"))
    check("短い名前", vc.label("kokoro:af_heart") == "Kokoro Heart" and vc.label("browser") == "ブラウザの声"
          and vc.label("piper:vctk:p239") == "VCTK p239")
    cat = vc.catalog()
    check("画面に渡すカタログ(地域の絞り込み・範囲・既定値)", len(cat["voices"]) == 163 and cat["accents"][0]["id"] == "us"
          and cat["ranges"]["pitch"] == [-4.0, 4.0] and cat["defaults"]["id"] == "browser")

    # --- 声の設定の検証 ---
    s = VoiceSettings.from_dict({"id": "kokoro:af_heart", "mix": "kokoro:bf_emma", "mix_ratio": 0.33, "pitch": 9,
                                 "bright": "-0.26", "expr": float("nan"), "mood": True})
    check("設定: 範囲に収め、刻みにそろえる", (s.mix_ratio, s.pitch, s.bright, s.expr, s.mood) == (0.35, 4.0, -0.3, 1.0, True),
          str(s))
    check("設定: 知らない声はブラウザの声", VoiceSettings.from_dict({"id": "kokoro:nobody"}).id == "browser")
    check("設定: 混ぜられるのは Kokoro どうしだけ",
          VoiceSettings.from_dict({"id": "piper:vctk:p239", "mix": "kokoro:bf_emma"}).mix == ""
          and VoiceSettings.from_dict({"id": "kokoro:af_heart", "mix": "piper:vctk:p239"}).mix == ""
          and VoiceSettings.from_dict({"id": "kokoro:af_heart", "mix": "kokoro:af_heart"}).mix == "")
    check("設定: エンジン", s.engine == "kokoro" and VoiceSettings().engine == "browser"
          and VoiceSettings(id="piper:hfc_male").engine == "piper")
    check("設定: 一行の説明", s.summary() == "Kokoro Heart + Emma 35%・高さ +4・明るさ -0.3・気持ちで変わる", s.summary())

    # --- プロフィールに入る(履歴・書き出し) ---
    navi = TalkNavi(Config.load(tmp), llm=FakeLLM())
    q = navi.bus.subscribe()
    res = navi.set_profile({"voice": {"id": "kokoro:af_heart", "pitch": 1}})
    check("プロフィールに保存・変更点の要約", navi.profile.voice.id == "kokoro:af_heart"
          and res["summary"].startswith("ナビの声 ブラウザの声→Kokoro Heart・高さ +1"), res["summary"])
    ev = [e for e in _drain(q) if e["type"] == "profile"][-1]
    check("設定の知らせに声を載せる(会話画面・スマホがすぐ切り替える)", ev["voice"]["id"] == "kokoro:af_heart")
    navi.set_profile({"humor": "lots"})
    check("ほかの項目を保存しても声は残る(部分更新)", navi.profile.voice.pitch == 1.0)
    navi.set_profile({"voice": {"pitch": 2}})
    check("同じ声の調整は「調整」と書く", "ナビの声の調整" in navi.profile_history()[-1]["summary"],
          navi.profile_history()[-1]["summary"])
    rev = navi.profile_history()[0]["rev"]
    navi.restore_profile(rev)
    check("履歴から戻すと声も戻る", navi.profile.voice.id == "browser")
    p2 = Profile.from_dict(json.loads(json.dumps(Profile(voice=VoiceSettings(id="piper:vctk:p239")).to_dict())))
    check("書き出し → 読み込みで声が残る", p2.voice.id == "piper:vctk:p239")
    check("古い設定ファイル(声なし)はブラウザの声", Profile.from_dict({"name": "Rock"}).voice.id == "browser")
    check("設定画面のメタに声の範囲", persona.meta()["voice"]["ranges"]["expr"] == [0.3, 1.8]
          and persona.meta()["defaults"]["voice"]["id"] == "browser")

    # --- 読み上げる文の下ごしらえ ---
    n = tts.normalize_text
    check("文: お金・年(1992 → 19 92)", n("It cost $15.50 in 1992.") == "It cost 15 dollars 50 in 19 92.",
          n("It cost $15.50 in 1992."))
    check("文: 1 ドル・円・1905・2005・1990s", n("$1 or 1,000円") == "1 dollar or 1,000 yen"
          and n("In 1905 and 2005 and the 1990s.") == "In 19 oh 5 and 2005 and the 19 90s.",
          n("In 1905 and 2005 and the 1990s."))
    check("文: 日本語の注・絵文字・記号を除く", n("Great job (よくできました)! 😊 *really*") == "Great job! really",
          n("Great job (よくできました)! 😊 *really*"))
    check("文: 略語", n("Mr. Smith said e.g. this, etc.") == "Mister Smith said for example this, et cetera")
    check("文: 日本語だけなら読まない", n("こんにちは。") == "" and n("") == "")
    check("文: 長すぎる文は単語の切れ目で切る", len(n("word " * 400)) <= tts.MAX_CHARS)

    # --- Kokoro の発音記号(misaki と同じ置き換え) ---
    us = tts.kokoro_phonemes([("həlˈoʊ wˈɜːld", ",", False), ("hˈaʊ ɑːɹ juː", "?", True)], british=False)
    check("Kokoro: アメリカ英語の置き換え", us == ["həlˈO wˈɜɹld,", "hˈW ɑɹ ju?"], str(us))
    gb = tts.kokoro_phonemes([("ɡˌəʊ ðˈeə", ".", True)], british=True)
    check("Kokoro: イギリス英語の置き換え", gb == ["ɡˌQ ðˈɛː."], str(gb))
    check("Kokoro: 記号のない区切りは「…」・言語の印は消す",
          tts.kokoro_phonemes([("wˈaʊ", "", False), ("(en)ɡɹˈeɪt(ja)", "!", True)], False) == ["wˈW…", "ɡɹˈAt!"])
    check("Kokoro: ɚ・はじき音・つながる r", tts.kokoro_phonemes([("wˈɔːɾɚɹ ˈɪz", ".", True)], False) == ["wˈɔTəɹ ˈɪz."],
          str(tts.kokoro_phonemes([("wˈɔːɾɚɹ ˈɪz", ".", True)], False)))
    if importlib.util.find_spec("piper") is not None:
        cl = tts.espeak_clauses("Hello world. How are you?", "en-us")
        check("espeak-ng: 文と区切りの記号", [c[1] for c in cl] == [".", "?"] and cl[0][2] is True, str(cl))
    else:
        print("  skip espeak-ng (piper-tts が入っていません)")

    # --- 音の仕上げ ---
    sr = 24000
    t = np.arange(sr) / sr
    tone = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    up = tts.shape(tone, sr, 2 ** (12 / 12))

    def peak_hz(x):
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        return np.argmax(spec) * sr / len(x)

    check("高さ: 1 オクターブ上げると周波数が 2 倍・長さが半分", abs(peak_hz(up) - 440) < 3 and abs(len(up) - sr / 2) < 50,
          f"{peak_hz(up):.1f} Hz, {len(up)}")
    noise = np.random.default_rng(0).standard_normal(sr).astype(np.float32) * 0.1

    def hi_ratio(x):           # 4 kHz より上と 1 kHz より下の強さの比
        spec = np.abs(np.fft.rfft(x)) ** 2
        f = np.fft.rfftfreq(len(x), 1 / sr)
        return spec[f > 4000].sum() / spec[f < 1000].sum()

    check("明るさ: 高い音が強くなる・弱くなる", hi_ratio(tts.shape(noise, sr, 1.0, 1.0)) > hi_ratio(noise) * 2
          and hi_ratio(tts.shape(noise, sr, 1.0, -1.0)) < hi_ratio(noise) / 2,
          f"{hi_ratio(noise):.2f} {hi_ratio(tts.shape(noise, sr, 1.0, 1.0)):.2f} {hi_ratio(tts.shape(noise, sr, 1.0, -1.0)):.2f}")
    check("調整なしなら何もしない", tts.shape(tone, sr) is tone)
    quiet = np.concatenate([np.zeros(sr // 2, np.float32), tone * 0.05, np.zeros(sr, np.float32)])
    tr = tts.trim(quiet, sr)
    check("前後の無音を詰める", len(tr) < len(quiet) * 0.6 and len(tr) >= sr)
    ending = np.concatenate([np.zeros(sr // 4, np.float32), tone[: sr // 2],            # 大きな声のあとに
                             tone[: sr // 2] * 10 ** (-40 / 20), np.zeros(sr, np.float32)])  # 40 dB 小さい語尾
    kept = tts.trim(ending, sr)
    check("小さい語尾は切らない(問いかけの語尾・息の音)", len(kept) >= sr // 2 + sr // 2 and len(kept) < len(ending),
          f"{len(kept)} / {len(ending)}")
    lo = tts.loudness(tone * 0.2, sr)
    rms = float(np.sqrt(np.mean(lo ** 2)))
    check("音の大きさをそろえる(-20 dBFS・割れない)", abs(20 * np.log10(rms) + 20) < 1.0 and np.abs(lo).max() <= 0.97,
          f"{20 * np.log10(rms):.1f} dB")
    w = _wave.open(_io.BytesIO(tts.to_wav(tone, sr)))
    check("WAV(16 bit・モノラル)", w.getframerate() == sr and w.getsampwidth() == 2 and w.getnchannels() == 1
          and w.getnframes() == sr)
    hi_s, hi_p = tts.mood_shift(1.0, 1.0)
    lo_s, lo_p = tts.mood_shift(0.15, -1.0)
    check("気持ち: 元気なら少し速く高く・沈むと少し遅く低く(控えめ)", 1.0 < hi_s <= 1.08 and 0 < hi_p <= 1.0
          and 0.92 <= lo_s < 1.0 and -1.0 <= lo_p < 0, str((hi_s, hi_p, lo_s, lo_p)))

    # --- 声を作る係: 止める・キャッシュ(モデルなしで中身を差し替えて確かめる) ---
    st = tts.VoiceStudio(threads=1, cache_dir=os.path.join(tmp, "hf"))
    if st.engine_ready()[0]:
        try:
            st.submit("Hi.", VoiceSettings(id="kokoro:af_heart"))
            check("モデルがなければ NotDownloaded", False)
        except tts.NotDownloaded as exc:
            check("モデルがなければ NotDownloaded", exc.pack == "kokoro")
        check("足りないモデル", st.needs(VoiceSettings(id="kokoro:af_heart", mix="kokoro:bf_emma")) == ["kokoro"]
              and st.needs(VoiceSettings()) == [])
    gate = _threading.Event()
    rendered = []

    def fake_render(text, s, rate, mood):
        rendered.append(text)
        gate.wait(5)
        return np.zeros(2400, np.float32), 24000

    st._render = fake_render
    st.needs = lambda s: []
    st.engine_ready = lambda: (True, "")
    s1 = VoiceSettings(id="piper:vctk:p239")
    fa = st.submit("First.", s1, owner="pc-x", gen=1)
    fb = st.submit("Second.", s1, owner="pc-x", gen=1)
    fc = st.submit("Other screen.", s1, owner="phone-y", gen=1)
    wait_for(lambda: rendered == ["First."])
    st.cancel("pc-x", 2)
    gate.set()
    check("作り始めた文は最後まで作る", len(fa.result(5)) > 44)
    try:
        fb.result(5)
        check("止めた画面の、まだ作っていない文は捨てる", False)
    except tts.Cancelled:
        check("止めた画面の、まだ作っていない文は捨てる", True)
    check("ほかの画面の文は捨てない", len(fc.result(5)) > 44 and rendered == ["First.", "Other screen."], str(rendered))
    again = st.submit("First.", s1, owner="pc-x", gen=3)
    check("同じ文・同じ設定はキャッシュから", again.done() and st.stats["cached"] == 1 and len(rendered) == 2)
    check("設定・速さ・気持ちが違えば別の音", len({st.cache_key("a", s1, 1.0, (1.0, 0.0)), st.cache_key("a", s1, 0.8, (1.0, 0.0)),
                                       st.cache_key("a", VoiceSettings(id="piper:vctk:p239", pitch=1), 1.0, (1.0, 0.0)),
                                       st.cache_key("a", s1, 1.0, (1.05, 0.5))}) == 4)

    # --- API(声を作る係はテスト用の FakeStudio) ---
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip API ({exc})")
        return
    from talk.remote import COOKIE
    from talk.server import create_app

    cfg = Config.load(os.path.join(tmp, "api"))
    cfg.remote_enabled = True
    navi = TalkNavi(cfg, llm=FakeLLM())
    fake = tts.FakeStudio(downloaded=("kokoro", "vctk"))
    app = create_app(navi, studio=fake)
    pc = TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50061))
    phone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50062))
    phone.cookies.set(COOKIE, app.state.remote.token)

    j = pc.get("/api/voices").json()
    check("声の一覧 API(カタログ・ダウンロードの状態・いまの声)", len(j["voices"]) == 163 and j["status"]["available"]
          and j["status"]["packs"]["kokoro"]["downloaded"] and not j["status"]["packs"]["l2arctic"]["downloaded"]
          and j["current"]["id"] == "browser")
    r = pc.post("/api/tts", json={"text": "Hello!"})
    check("ブラウザの声のときは 409 (browser)", r.status_code == 409 and r.json()["code"] == "browser")
    pc.put("/api/profile", json={"voice": {"id": "kokoro:af_heart"}})
    r = pc.post("/api/tts", json={"text": "It's $5.", "rate": 0.8, "owner": "pc-1", "gen": 4})
    check("PC で作った声を返す (audio/wav)", r.status_code == 200 and r.headers["content-type"] == "audio/wav"
          and r.content[:4] == b"RIFF")
    check("文の下ごしらえ・速さ・止めるための番号を渡す", fake.calls[-1] == {"text": "It's 5 dollars.", "id": "kokoro:af_heart",
                                                  "rate": 0.8, "mood": (1.0, 0.0), "owner": "pc-1", "gen": 4},
          str(fake.calls[-1]))
    r = pc.post("/api/tts", json={"text": "Hi", "voice": {"id": "piper:l2arctic:TXHC"}, "preview": True})
    check("試聴: まだないモデルは 409 (not_downloaded とパック名)", r.status_code == 409
          and r.json()["code"] == "not_downloaded" and r.json()["pack"] == "l2arctic")
    check("知らないパックは 404", pc.post("/api/voices/download", json={"pack": "nope"}).status_code == 404)
    d = pc.post("/api/voices/download", json={"pack": "l2arctic"}).json()
    r = pc.post("/api/tts", json={"text": "Hi", "voice": {"id": "piper:l2arctic:TXHC"}, "preview": True})
    check("ダウンロードすると試聴できる(保存前の設定)", d["state"] == "done" and r.status_code == 200
          and fake.calls[-1]["id"] == "piper:l2arctic:TXHC" and navi.profile.voice.id == "kokoro:af_heart")
    pc.post("/api/tts/cancel", json={"owner": "pc-1", "gen": 5})
    check("止める API", fake.cancels[-1] == ("pc-1", 5))
    pc.put("/api/profile", json={"voice": {"mood": True}})
    navi.mood.energy, navi.mood.valence = 1.0, 0.8
    pc.post("/api/tts", json={"text": "Yay!"})
    check("気持ちで声を変える(ON のとき)", fake.calls[-1]["mood"][0] > 1.0 and fake.calls[-1]["mood"][1] > 0)
    pc.post("/api/tts", json={"text": "Yay!", "preview": True})
    check("試聴では気持ちで変えない", fake.calls[-1]["mood"] == (1.0, 0.0))
    check("会話画面・スマホの状態に声(スマホには声の名前も)", pc.get("/api/state").json()["voice"]["id"] == "kokoro:af_heart"
          and phone.get("/api/remote/state").json()["voice"]["id"] == "kokoro:af_heart"
          and phone.get("/api/remote/state").json()["voice_label"].startswith("Kokoro Heart"))
    r = phone.post("/api/remote/tts", json={"text": "Hello there.", "voice": {"id": "piper:vctk:p239"}, "owner": "phone-1"})
    check("スマホも PC と同じ声(声の設定は変えられない)", r.status_code == 200 and fake.calls[-1]["id"] == "kokoro:af_heart"
          and fake.calls[-1]["owner"] == "phone-1")
    phone.post("/api/remote/tts/cancel", json={"owner": "phone-1", "gen": 2})
    check("スマホから止める", fake.cancels[-1] == ("phone-1", 2))
    check("スマホからは声の一覧・PC 用の API を開けない", phone.get("/api/voices").status_code == 403
          and phone.post("/api/tts", json={"text": "x"}).status_code == 403
          and phone.post("/api/voices/download", json={"pack": "vctk"}).status_code == 403)
    app0 = create_app(TalkNavi(Config.load(os.path.join(tmp, "nostudio")), llm=FakeLLM()), trusted_hosts=["testserver"])
    c0 = TestClient(app0)
    check("声を作らない起動では 503(ブラウザの声で読む)", c0.post("/api/tts", json={"text": "x"}).status_code == 503
          and c0.get("/api/voices").json()["status"]["available"] is False)

    # --- 画面 ---
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    html = open(os.path.join(web, "settings.html"), encoding="utf-8").read()
    vjs = open(os.path.join(web, "assets", "voice.js"), encoding="utf-8").read()
    rjs = open(os.path.join(web, "assets", "remote.js"), encoding="utf-8").read()
    check("設定画面: 声はプロフィールと一緒に保存する(フォームの中)",
          html.index('id="sec-voice"') < html.index("</form>") and 'id="voice_id"' in html)
    check("読み上げ: PC の声を頼み、止めたら PC にも知らせる", "/cancel" in vjs and "setServerVoice" in vjs
          and "decodeAudioData" in vjs and "giveUp" in vjs)
    check("スマホは /api/remote/tts を使う", 'tts.ttsPath = "/api/remote/tts"' in rjs and "tts.isSpeaking()" in rjs)
    from talk import server as srv
    cjs = open(os.path.join(web, "assets", "common.js"), encoding="utf-8").read()
    m = re.search(r"const API_VERSION = (\d+);", cjs)
    check("画面とサーバの API の版がそろっている(古いサーバなら起動し直しを案内)", m is not None
          and int(m.group(1)) == srv.API_VERSION and pc.get("/api/health").json()["api"] == srv.API_VERSION
          and phone.get("/api/remote/state").json()["api"] == srv.API_VERSION)


def test_character_api(tmp: str) -> None:
    print("[character api]")
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip ({exc})")
        return
    import base64 as _b64

    from talk import api as capi
    from talk import tts
    from talk.remote import COOKIE
    from talk.server import create_app

    # --- 文の区切り(声をつけるとき)---
    sp = capi.SentenceSplitter()
    out = sp.feed("Oh! Wow. That sounds like a lot of fun. Mr. Smith said so. ") + sp.flush()
    check("文の区切り: 短い文はまとめ、Mr. では切らない", out == ["Oh! Wow. That sounds like a lot of fun.", "Mr. Smith said so."], str(out))
    sp = capi.SentenceSplitter(min_chars=1)
    check("文の区切り: 日本語の句点", sp.feed("こんにちは。元気?今日は") + sp.flush() == ["こんにちは。", "元気?今日は"])

    cfg = Config.load(tmp)
    navi = TalkNavi(cfg, llm=FakeLLM())
    navi.set_profile({"user_name": "Kohei", "user_about": "engineer in Saitama", "name": "Rock",
                      "voice": {"id": "kokoro:af_heart"}})
    navi.memory.learn_fact("user", "job", "engineer", True, 1)
    fake = tts.FakeStudio(downloaded=("kokoro", "vctk"))
    app = create_app(navi, trusted_hosts=["testserver"], studio=fake)
    c = TestClient(app)

    # --- キー ---
    k = c.post("/api/apikeys", json={"name": "my bot"}).json()
    km = c.post("/api/apikeys", json={"name": "me", "main": True}).json()
    H = {"Authorization": "Bearer " + k["secret"]}
    HM = {"X-API-Key": km["secret"]}
    raw = open(cfg.file("api_keys.json"), encoding="utf-8").read()
    check("キー: 作ったときだけ見せ、保存はハッシュだけ", k["secret"].startswith("nnav-") and k["secret"] not in raw
          and k["key"]["prefix"] == k["secret"][:10] and k["key"]["scopes"] == ["character"]
          and km["key"]["scopes"] == ["character", "main"])
    check("キー: 起動し直しても使える", capi.ApiKeys(cfg.file("api_keys.json")).verify(k["secret"]) is not None
          and capi.ApiKeys(cfg.file("api_keys.json")).verify("nnav-wrong") is None)
    r = c.get("/v1/models")
    check("キーがなければ 401(OpenAI と同じ形のエラー)", r.status_code == 401
          and r.json()["error"]["code"] == "missing_api_key")
    check("違うキーは 401", c.get("/v1/models", headers={"Authorization": "Bearer nnav-nope"}).status_code == 401)
    check("モデルの一覧(OpenAI 互換)", [m["id"] for m in c.get("/v1/models", headers=H).json()["data"]] == ["navi", "navi-character"])
    ch = c.get("/v1/character", headers=H).json()
    check("キャラクターの情報(名前・性格・気分・声)", ch["name"] == "Rock" and ch["mood"]["label"] and ch["voice"]["id"] == "kokoro:af_heart"
          and "Kohei" not in json.dumps(ch))

    # --- キャラクター(記憶を使わない別の会話)---
    n_hist = len(navi.history)
    r = c.post("/v1/chat", headers=H, json={"message": "Hello! My name is Taro.", "session": "discord-1", "speaker": "Taro"})
    sys_text = "\n".join(b["text"] for b in navi.llm.last_system)
    check("キャラクター: 返事・気分", r.status_code == 200 and r.json()["reply"].startswith("Nice to meet you, Taro")
          and r.json()["mood"]["label_ja"])
    check("キャラクター: あなたの名前・記憶・仕事は渡さない", "Kohei" not in sys_text and "engineer" not in sys_text
          and "Saitama" not in sys_text and "Rock" in sys_text and "Taro" in sys_text, sys_text[:300])
    check("キャラクター: ナビの記憶・会話には残さない", len(navi.history) == n_hist)
    c.post("/v1/chat", headers=H, json={"message": "What did I tell you?", "session": "discord-1"})
    check("キャラクター: session ごとに会話が続く(話し手の名前も)", [m["role"] for m in navi.llm.last_messages] == ["user", "assistant", "user"]
          and "Taro" in navi.llm.last_system[0]["text"])
    c.post("/v1/chat", headers=H, json={"message": "Hi", "session": "other"})
    check("キャラクター: 別の session は別の会話", len(navi.llm.last_messages) == 1)
    c.post("/v1/chat", headers=H, json={"message": "Hi", "session": "jp", "language": "ja"})
    check("キャラクター: 返事の言語を決められる", "natural Japanese" in navi.llm.last_system[0]["text"])
    check("session の名前の決まり", c.post("/v1/chat", headers=H, json={"message": "x", "session": "a b/c"}).status_code == 400
          and c.post("/v1/chat", headers=H, json={"message": "  ", "session": "s"}).status_code == 400)
    sess = c.get("/v1/sessions", headers=H).json()["sessions"]
    check("会話の一覧・中身・削除", {s["id"] for s in sess} == {"discord-1", "other", "jp"}
          and len(c.get("/v1/sessions/discord-1", headers=H).json()["messages"]) == 4
          and c.delete("/v1/sessions/other", headers=H).json()["ok"]
          and c.get("/v1/sessions/other", headers=H).status_code == 404)

    # --- ナビ本人(アプリと同じ会話)---
    check("本人の権限がないキーでは本人と話せない(403)", c.post("/v1/chat", headers=H, json={"message": "hi"}).status_code == 403
          and c.get("/v1/sessions/main", headers=H).status_code == 403)
    q = navi.bus.subscribe()
    r = c.post("/v1/chat", headers=HM, json={"message": "Hi, my name is Kohei."})
    evs = _drain(q)
    check("本人: アプリと同じ会話になる(履歴・会話画面への知らせ)", r.status_code == 200 and len(navi.history) == n_hist + 2
          and any(e["type"] == "chat_user" and e.get("origin") == "api" for e in evs))
    check("本人: 会話を読める", c.get("/v1/sessions/main", headers=HM).json()["messages"][-1]["role"] == "assistant"
          and c.delete("/v1/sessions/main", headers=HM).status_code == 400)

    # --- 声 ---
    r = c.post("/v1/chat", headers=H, json={"message": "Tell me something.", "session": "v", "voice": True}).json()
    wav = _b64.b64decode(r["audio"]["base64"])
    check("返事にナビの声(WAV)", r["audio"]["format"] == "wav" and wav[:4] == b"RIFF" and fake.calls[-1]["id"] == "kokoro:af_heart")
    r = c.post("/v1/chat", headers=H, json={"message": "Stream it.", "session": "v", "stream": True, "voice": True})
    types = [json.loads(x[6:])["type"] for x in r.text.split("\n\n") if x.startswith("data: ")]
    check("少しずつ: 文字 → 文ごとの声 → 完了", types[0] == "start" and "delta" in types and "sentence" in types
          and types[-1] == "done" and types.index("sentence") < len(types) - 1, str(types))
    for fmt, head in (("mp3", b"ID3"), ("wav", b"RIFF"), ("flac", b"fLaC"), ("opus", b"OggS")):
        r = c.post("/v1/audio/speech", headers=H, json={"input": "Hello there.", "response_format": fmt})
        check(f"読み上げ API (OpenAI 互換): {fmt}", r.status_code == 200 and r.content[:len(head)] == head
              and r.headers["x-navi-voice"] == "kokoro:af_heart")
    r = c.post("/v1/audio/speech", headers=H, json={"input": "Hi.", "voice": "piper:vctk:p239", "response_format": "pcm"})
    check("読み上げ API: 声の指定・pcm は 24 kHz", r.status_code == 200 and fake.calls[-1]["id"] == "piper:vctk:p239"
          and len(r.content) == int(0.2 * 24000) * 2)
    r = c.post("/v1/audio/speech", headers=H, json={"input": "Hi.", "voice": "piper:l2arctic:TXHC"})
    check("読み上げ API: まだない声は 409", r.status_code == 409 and r.json()["error"]["code"] == "voice_not_downloaded")
    check("読み上げ API: 空は 400", c.post("/v1/audio/speech", headers=H, json={"input": " "}).status_code == 400)

    # --- OpenAI 互換の会話 ---
    r = c.post("/v1/chat/completions", headers=H, json={"model": "navi-character", "messages": [
        {"role": "system", "content": "You are on a Discord server."},
        {"role": "user", "content": "Hi!"}, {"role": "assistant", "content": "Hello!"},
        {"role": "user", "content": [{"type": "text", "text": "How are you?"}]}]})
    j = r.json()
    check("OpenAI 互換: 返事の形", r.status_code == 200 and j["object"] == "chat.completion"
          and j["choices"][0]["message"]["role"] == "assistant" and j["choices"][0]["finish_reason"] == "stop")
    check("OpenAI 互換: アプリの指示は性格より弱い注意として渡す・会話の流れも渡す",
          "Discord" in navi.llm.last_system[1]["text"] and [m["role"] for m in navi.llm.last_messages] == ["user", "assistant", "user"]
          and navi.llm.last_messages[-1]["content"] == "How are you?")
    r = c.post("/v1/chat/completions", headers=H, json={"model": "navi-character", "stream": True,
                                                         "messages": [{"role": "user", "content": "Hey"}]})
    lines = [x[6:] for x in r.text.split("\n\n") if x.startswith("data: ")]
    first, last_chunk = json.loads(lines[0]), json.loads(lines[-2])
    check("OpenAI 互換: stream(chunk → finish_reason → [DONE])", lines[-1] == "[DONE]"
          and first["choices"][0]["delta"]["role"] == "assistant" and last_chunk["choices"][0]["finish_reason"] == "stop")
    check("OpenAI 互換: model=navi は本人(権限が要る)", c.post("/v1/chat/completions", headers=H, json={
        "model": "navi", "messages": [{"role": "user", "content": "hi"}]}).status_code == 403
          and c.post("/v1/chat/completions", headers=HM, json={
              "model": "navi", "messages": [{"role": "user", "content": "hi"}]}).status_code == 200)
    check("OpenAI 互換: 最後が user でなければ 400", c.post("/v1/chat/completions", headers=H, json={
        "messages": [{"role": "assistant", "content": "hi"}]}).status_code == 400)

    # --- ほかのサイト・ほかの端末から ---
    pre = c.options("/v1/chat", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
                                         "Access-Control-Request-Headers": "authorization"})
    check("ほかのサイトから呼べる(CORS。キーで確かめる)", pre.status_code == 204 and pre.headers["access-control-allow-origin"] == "*"
          and "Authorization" in pre.headers["access-control-allow-headers"])
    check("キーの管理は Cookie や CORS で外から使えない", "access-control-allow-origin" not in c.get(
        "/api/apikeys", headers={"Origin": "http://evil.example"}).headers)
    lst = c.get("/api/apikeys").json()
    check("キーの一覧に秘密は出さない", all("hash" not in x for x in lst["keys"]) and k["secret"] not in json.dumps(lst)
          and lst["keys"][0]["uses"] > 0)
    check("キーを消すと使えない", c.post(f"/api/apikeys/{k['key']['id']}/delete").json()["ok"]
          and c.get("/v1/models", headers=H).status_code == 401
          and c.post("/api/apikeys/nope/delete").status_code == 404)

    cfg2 = Config.load(os.path.join(tmp, "lan"))
    cfg2.api_lan = True
    app2 = create_app(TalkNavi(cfg2, llm=FakeLLM()), studio=fake)
    key2 = app2.state.character_api.keys.create("lan", ["character"])[1]
    lan = TestClient(app2, base_url="http://192.168.1.20:8765", client=("192.168.1.40", 50070))
    check("LAN に公開: キーがあれば /v1 を使える", lan.get("/v1/models", headers={"Authorization": "Bearer " + key2}).status_code == 200
          and lan.get("/v1/models").status_code == 401)
    check("LAN に公開: 画面・ほかの API・キーの管理は開けない", lan.get("/api/state").status_code == 403
          and lan.get("/api/apikeys").status_code == 403 and lan.get("/settings.html").status_code == 403
          and lan.get("/api/remote/state").status_code == 403)
    cfg3 = Config.load(os.path.join(tmp, "remote"))
    cfg3.remote_enabled = True
    app3 = create_app(TalkNavi(cfg3, llm=FakeLLM()), studio=fake)
    key3 = app3.state.character_api.keys.create("x", ["character"])[1]
    phone = TestClient(app3, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50071))
    phone.cookies.set(COOKIE, app3.state.remote.token)
    check("スマホだけ公開のときは、LAN から /v1 は使えない", phone.get("/v1/models", headers={"Authorization": "Bearer " + key3}).status_code == 403
          and phone.get("/api/remote/state").status_code == 200)
    r = c.post("/api/apikeys/settings", json={"lan": True}).json()
    check("LAN の設定は保存し、起動し直すと切り替わる", r == {"lan_saved": True, "lan": False, "restart": True}
          and json.load(open(cfg.path, encoding="utf-8"))["api_lan"] is True and cfg.api_lan is False)
    check("記録に API の利用を残す(キーの名前)", any(x["op"] == "api_chat" and x["key"] == "my bot" for x in navi.journal.tail(100)))
    sett = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web", "settings.html"),
                encoding="utf-8").read()
    check("設定画面に API の欄", 'id="sec-api"' in sett and 'id="apiKeyCreate"' in sett)


def _raises(exc, fn, *a, **k) -> bool:
    try:
        fn(*a, **k)
    except exc:
        return True
    return False


# 文法の決まり(grammar.py)の確かめ: よくある間違いはすべて直し、正しい文は間違いと言わない
GRAMMAR_POS = [
    ("I am agree with you.", "I agree"), ("She don't like coffee.", "She doesn't"),
    ("My brother live in Osaka.", "My brother lives"), ("He go to school by bus.", "He goes"),
    ("This one is more bigger.", "bigger"), ("I'm interesting in music.", "I'm interested in"),
    ("I'm boring today.", "I'm bored"), ("We discussed about the plan.", "discussed the plan"),
    ("Can you explain me the rule?", "explain to me"), ("I went to there last year.", "went there"),
    ("I went to shopping with my mom.", "went shopping"), ("I didn't went out.", "didn't go"),
    ("I'm live in Tokyo.", "I live"), ("I have studied English since three years.", "for three years"),
    ("I was born on 1995.", "born in 1995"), ("See you in Monday!", "on Monday"),
    ("I play tennis at Sundays.", "on Sundays"), ("I listen music every day.", "listen to music"),
    ("I'll wait you at the station.", "wait for you"), ("There were much people.", "many people"),
    ("I have many homeworks.", "homework"), ("Japanese people is very kind.", "people are"),
    ("Everyone are happy.", "Everyone is"), ("It is depends on the weather.", "It depends"),
    ("Let's going to the park.", "Let's go"), ("I very like sushi.", "I really like"),
    ("According to me, it's good.", "In my opinion"), ("She is married with a doctor.", "married to"),
    ("I'm looking forward to see you.", "looking forward to seeing"), ("I enjoy to cook.", "enjoy cooking"),
    ("I ate a apple.", "an apple"), ("I have a question to you.", "a question for you"),
    ("I want to went home.", "to go"),
]
GRAMMAR_NEG = [
    "I agree with you.", "Does he like coffee?", "Can she speak English?", "Let him go.",
    "He goes to school by bus.", "My brother lives in Osaka.", "I'm interested in music.",
    "This book is interesting in many ways.", "I'm bored.", "We discussed the plan.",
    "Can you explain them to me?", "Could you explain her idea?", "I went there last year.",
    "I went to Kyoto.", "I want to go to downtown Tokyo.", "I went shopping.", "I didn't go out.",
    "Read it from right to left.", "I want to found a company.", "I live in Tokyo.",
    "I have studied English for three years.", "I've lived here since 2020.",
    "I've been here since two years ago.", "I was born in 1995.", "See you on Monday!",
    "At Monday's meeting, we talked.", "I listen to music.", "Wait, you said that?", "I'll wait for you.",
    "We'll wait them out.", "There were many people.", "I have a lot of homework.",
    "The number of people is increasing.", "Japanese people are very kind.", "Everyone is happy.",
    "It depends.", "Let's go to the park.", "I really like sushi.", "In my opinion, it's good.",
    "She is married to a doctor.", "I'm married with two kids.", "I'm looking forward to seeing you.",
    "I'm looking forward to the trip.", "I enjoy cooking.", "I ate an apple.", "I'm a university student.",
    "I have a question for you.", "He has a dog.", "Would he like some tea?", "What did she do?",
    "Why does she go there?", "My friend plays the guitar.", "I came home late.", "They are students.",
    "You are right.", "I used to have a cat.", "Make sure he has his keys.",
]


def test_learning(tmp: str) -> None:
    print("[learning]")
    from talk import grammar
    from talk import learn as lr
    from talk import learn_content as lc
    from talk.local_llm import FEELINGS, LocalLLM
    from talk.memory import Mistake

    os.makedirs(tmp, exist_ok=True)

    # --- 採点(単語ごとに比べる)---
    r = lr.compare("I'm going to the store.", "I am going to the store")
    check("採点: 短縮形・句読点・大文字はそろえて比べる", r["accuracy"] == 1.0 and r["grade"] == "good", str(r))
    r = lr.compare("I went to Kyoto last week.", "I go to Kyoto last week")
    check("採点: 違った単語に印", [t["t"] for t in r["tokens"] if not t["ok"]] == ["went"] and r["grade"] == "hard", str(r))
    r = lr.compare("Thank you.", "thank you very much")
    check("採点: 余分な単語は半分に数える", r["accuracy"] == 0.5 and r["extra"] == ["very", "much"], str(r))
    check("採点: 数字の読み方・o'clock の揺れはそろえる", lr.compare("It's 3 o'clock.", "It's three oclock")["accuracy"] == 1.0)
    check("採点: 何も言わなければ 0", lr.compare("Could you say that again?", "")["accuracy"] == 0.0)
    r = lr.best_compare("How are you?", "how are you doing", ["How are you doing?"])
    check("採点: 言い方が何通りかあれば近いほうと比べる", r["accuracy"] == 1.0 and r["target"] == "How are you doing?")

    # --- ロールプレイの答え・台本 ---
    steps = lc.scenario_by_id("cafe")["steps"]
    check("ロールプレイ: 伝わる言葉があれば通る", lr.check_step(steps[0], "One coffee, please.")["pass"])
    r = lr.check_step(steps[0], "Hello")
    check("ロールプレイ: 足りなければ答えの例を返す", not r["pass"] and r["missing_groups"] == 1 and r["model"] == steps[0]["model"])
    r = lr.check_step(steps[1], "I am want a large one.")
    check("ロールプレイ: 文法の間違いも知らせる", r["pass"] and [c["corrected"] for c in r["corrections"]] == ["I want"], str(r))
    bad = [(s["id"], i) for s in lc.SCENARIOS for i, st in enumerate(s["steps"]) if not lr.check_step(st, st["model"])["pass"]]
    check("台本: 答えの例はどれも確かめに通る", not bad, str(bad))
    bad = [st["model"] for s in lc.SCENARIOS for st in s["steps"] if grammar.check(st["model"]) or grammar.check(st["navi"])]
    check("台本: 台本の英語に文法の指摘が出ない", not bad, str(bad))
    bad = [en for d in lc.DECKS for en, ja, _ in lc.items(d) if grammar.check(en) or not ja.strip()]
    check("教材: フレーズに文法の指摘が出ず、日本語訳がある", not bad, str(bad))
    ids = [d["id"] for d in lc.DECKS] + [s["id"] for s in lc.SCENARIOS]
    check("教材: 17 の教材と 24 の場面(ID は重ならない)", len(lc.DECKS) == 17 and len(lc.SCENARIOS) == 24
          and len(set(ids)) == len(ids))

    # --- 文法の決まり ---
    miss = [(t, grammar.fix(t)) for t, want in GRAMMAR_POS if want not in grammar.fix(t)]
    check(f"文法: よくある間違い {len(GRAMMAR_POS)} 文をすべて直す", not miss, str(miss))
    false = [(t, grammar.check(t)) for t in GRAMMAR_NEG if grammar.check(t)]
    check(f"文法: 正しい文 {len(GRAMMAR_NEG)} 文を間違いと言わない", not false, str(false))
    c = grammar.check("He go to school. I am agree.")
    check("文法: 種類と説明(日本語)を返す", {x["pattern"] for x in c} == {"third-person -s", "be + agree"}
          and all(x["explanation"] for x in c))

    # --- カードと間隔反復 ---
    st = lr.LearningStore(os.path.join(tmp, "srs.json"))
    card, created = st.add("phrase", "考えさせて", "Let me think.", ja="考えさせて")
    check("カード: 足す", created and card["kind"] == "phrase" and not card["seen"])
    check("カード: 同じものは足さない(句読点・大文字の違いは同じ)", st.add("phrase", "考えさせて", "let me think")[1] is False)
    check("カード: 空の文・知らない種類は足さない", _raises(ValueError, st.add, "phrase", "x", "  ")
          and _raises(ValueError, st.add, "poem", "a", "b c"))
    t0 = time.time()
    c = st.review(card["id"], "good", 1.0, now=t0)
    check("間隔反復: 初めての「できた」は 1 日後", c["interval"] == 1.0 and abs(c["due"] - (t0 + 86400)) < 1 and c["seen"])
    c = st.review(card["id"], "good", now=t0 + 86400)
    check("間隔反復: 2 回目は 3 日後", c["interval"] == 3.0)
    c = st.review(card["id"], "good", now=t0 + 4 * 86400)
    check("間隔反復: そのあとは間隔 × ease", c["interval"] == 7.5, str(c["interval"]))
    nx = lr.LearningStore.next_intervals(c)
    check("間隔反復: ボタンに次の日を出す", nx == {"again": "10 分", "hard": "9 日", "good": "19 日", "easy": "24 日"}, str(nx))
    c = st.review(card["id"], "again", now=t0 + 12 * 86400)
    check("間隔反復: 「もう一度」は 10 分後・ease が下がる", abs(c["due"] - (t0 + 12 * 86400 + 600)) < 1
          and c["lapses"] == 1 and c["ease"] == 2.3 and c["reps"] == 0)
    check("間隔反復: 評価は 4 つだけ・知らないカードは KeyError", _raises(ValueError, st.review, card["id"], "perfect")
          and _raises(KeyError, st.review, "nope", "good"))

    st2 = lr.LearningStore(os.path.join(tmp, "learning.json"))
    st2.set_settings({"new_per_day": 2})
    for i in range(3):
        st2.add("repeat", "", f"Sentence number {i} is here.")
    due = st2.due(10)
    check("今日のカード: 新しいカードは 1 日の上限まで", len(due) == 2)
    st2.review(due[0]["id"], "good")
    check("今日のカード: 見たカードは新しい枠を使う", len(st2.due(10)) == 1 and st2.summary()["new_left"] == 1)
    st2.practice("shadow", 0.8)
    st2.practice("dictation", 0.5)
    check("記録: 種類は発音・書き取りだけ", _raises(ValueError, st2.practice, "sing", 1.0))
    st2.scenario_done("cafe", 3, 4)
    rec = st2.scenario_done("cafe", 4, 4)
    check("ロールプレイの記録: 回数といちばん良かったとき", rec["plays"] == 2 and rec["best"] == 1.0)
    check("ロールプレイの記録: 知らない場面は KeyError", _raises(KeyError, st2.scenario_done, "nope", 1, 1))
    s = st2.summary()
    check("記録: 今日の回数と連続日数", s["today"]["reviews"] == 1 and s["today"]["shadow"] == 1
          and s["today"]["scenario"] == 2 and s["streak"] == 1, str(s["today"]))
    check("記録: 平均と正解率", s["totals"]["shadow_acc"] == 0.8 and s["totals"]["dictation_acc"] == 0.5
          and s["totals"]["review_rate"] == 1.0, str(s["totals"]))
    check("記録: 2 週間分(今日が最後)", len(s["last14"]) == 14 and s["last14"][-1]["reviews"] == 1
          and s["last14"][-1]["talk"] == 2)
    s = st2.set_settings({"daily_reviews": 0, "new_per_day": 500, "auto_add": "yes", "daily_shadow": "x"})
    check("設定: 範囲に収め、形の違う値は無視", s["daily_reviews"] == 1 and s["new_per_day"] == 100
          and s["auto_add"] is True and s["daily_shadow"] == 3, str(s))
    again = lr.LearningStore(os.path.join(tmp, "learning.json"))
    check("保存: 起動し直しても残る", len(again.cards) == 3 and again.settings["new_per_day"] == 100
          and again.scenarios["cafe"]["plays"] == 2 and again.summary()["today"]["shadow"] == 1)

    st3 = lr.LearningStore(os.path.join(tmp, "streak.json"))
    base, day = time.time(), 86400
    for k in (3, 2, 1):
        st3.practice("shadow", 1.0, now=base - k * day)
    check("連続: 今日まだでも、昨日まで続いていれば数える", st3.streak(base) == 3)
    st3.practice("shadow", 1.0, now=base)
    check("連続: 今日もすると増え、2 日空くと 0", st3.streak(base) == 4 and st3.streak(base + 2 * day) == 0)

    n = st2.add_deck("talk")
    check("教材: フレーズをカードにする(2 回目は 0)", n == len(lc.deck_by_id("talk")["items"]) and st2.add_deck("talk") == 0)
    check("教材: 知らない教材は KeyError", _raises(KeyError, st2.add_deck, "nope"))
    got = st2.add_from_reflection([{"original": "He go", "corrected": "He goes", "explanation": "-s", "pattern": "x"},
                                   {"original": "same", "corrected": "Same"}],
                                  ["Could you say that again?", "ok"])
    kinds = sorted(c["kind"] for c in st2.cards if c["id"] in got)
    check("振り返りからカード: 間違い(直す)と教わった表現(まねする)", kinds == ["fix", "repeat"], str(kinds))
    st2.set_settings({"auto_add": False})
    check("振り返りからカード: 設定でオフにできる",
          st2.add_from_reflection([{"original": "I am agree", "corrected": "I agree"}], []) == [])

    sents = st2.sentences("deck:travel", 3, [], [])
    check("発音の文: 教材から(日本語訳つき)", len(sents) == 3 and all(x["en"] and x["ja"] for x in sents))
    sents = st2.sentences("navi", 5, [{"role": "assistant", "text": "Hi! How was your weekend? I went to a great cafe yesterday."},
                                      {"role": "user", "text": "I stayed home all day long."}], [])
    check("発音の文: ナビが言った文(短すぎる文・自分の文は除く)",
          sorted(x["en"] for x in sents) == ["How was your weekend?", "I went to a great cafe yesterday."], str(sents))
    sents = st2.sentences("mistakes", 5, [], [Mistake(pattern="x", wrong="he go", right="he goes to school")])
    check("発音の文: 間違いの正しい形", [x["en"] for x in sents] == ["he goes to school"])
    check("発音の文: 知らない種類は空", st2.sentences("deck:nope", 5, [], []) == [] and st2.sentences("zzz", 5, [], []) == [])

    # --- ローカル版(LLM を使わない話し相手)---
    lo = LocalLLM(seed=1)
    ctx = {"navi": "Rock", "user": "Ken", "likes": "music, games, rainy days", "catch": [], "mood": "", "max": 3, "text": ""}
    check("ローカル版: 気持ちに反応する", lo.respond("I'm so tired.", ctx, []) == FEELINGS["tired"])
    r = lo.respond("What do you like?", ctx, [])
    check("ローカル版: 好きなもの(設定から)", "I really like music, games and rainy days!" in r, r)
    r = lo.respond("I am agree with you.", ctx, [])
    check("ローカル版: 間違いは正しい形でさりげなく言い直す", r.startswith("Oh, you agree with me?"), r)
    lo3 = LocalLLM(seed=3)
    r = lo3.respond("Yeah. My boss want me to finish a report.", ctx, [])
    r2 = lo3.respond("He go to school every day.", ctx, [])
    check("ローカル版: 主語が I でない文も言い直す(相づちの代わりに)",
          r.startswith("Oh, your boss wants you to finish a report? ") and r2.startswith("Oh, he goes to school every day? ")
          and "Nice!" not in r, r + " / " + r2)
    r = lo.respond("I played tennis with my friends.", ctx, [])
    check("ローカル版: したことに反応する(深掘りの質問の途中には、フレーズをはさまない)",
          "you played tennis!" in r and "useful phrase" not in r, r)
    r = lo.respond("It was fun.", ctx, [])
    check("ローカル版: フレーズは次の機会に教える", "here's a useful phrase" in r, r)
    refl = lo.reflect("", "operator: It was fun.\nnavi: " + r)
    check("ローカル版: 教えたフレーズは振り返りの「教えた表現」に", len(refl.taught_expressions) == 1
          and refl.taught_expressions[0] in r and not refl.corrections)
    refl = lo.reflect("", "operator: She don't like it.\nnavi: Oh?")
    check("ローカル版: 振り返りの添削は決まりで", [c.corrected for c in refl.corrections] == ["She doesn't"])
    check("ローカル版: さようなら", lo.respond("OK, bye!", ctx, []).startswith("Bye, Ken!"))
    check("ローカル版: 日本語には英語で言うよう促す", "in English" in lo.respond("こんにちは", ctx, []))
    lo2 = LocalLLM(seed=2)
    first = lo2.respond("Hello!", ctx, [])
    simple = lo2.respond("Sorry, I don't understand.", ctx, [])
    check("ローカル版: あいさつ → わからないと言われたら、やさしく言い直す",
          first.startswith("Hi, Ken!") and simple.startswith("Sorry about that! Let me say it more simply:"), first + " / " + simple)
    facts = {(f.key, f.value) for f in LocalLLM._facts(
        "My name is Ken. I live in Saitama. I like playing the guitar. I'm an engineer. I have a dog.")}
    check("ローカル版: 名前・住まい・好きなもの・仕事などを文の形から覚える",
          facts == {("name", "Ken"), ("lives_in", "Saitama"), ("likes", "playing the guitar"), ("job", "engineer"),
                    ("family_or_pets", "dog")}, str(facts))
    en, ja, _ = lc.items(lc.DECKS[0])[0]
    check("ローカル版: 教材の文は訳し、ほかは訳せないと伝える", lo.translate(en) == ja
          and "ローカル版" in lo.translate("Quantum chromodynamics is hard."))
    sr = lo.sleep("", "operator: hi\nnavi: How was your day?\noperator: good")
    check("ローカル版: 睡眠で今日をまとめる", sr.episode_summary == "We chatted for 2 turns today, mostly about today.",
          sr.episode_summary)

    navi = TalkNavi(Config.load(os.path.join(tmp, "local")), llm=LocalLLM(seed=7))
    q = navi.bus.subscribe()
    done = list(navi.chat("Hi! My name is Ken.", "voice"))[-1]
    check("ローカル版の会話: 自己紹介に答える", f"Nice to meet you, Ken! I'm {navi.name}." in done["text"], done["text"])
    check("ローカル版の会話: 名前を覚える", wait_for(lambda: navi.memory.get("user", "name") == "Ken"))
    list(navi.chat("He go to school every day."))
    check("ローカル版の会話: 間違いを見つけて復習カードにする",
          wait_for(lambda: any(c["kind"] == "fix" and c["back"] == "He goes" for c in navi.learning.cards)))
    events: list = []
    wait_for(lambda: (events.extend(_drain(q)) or any(e["type"] == "reflection" and e.get("cards_added") for e in events)))
    check("振り返りの通知にカードの数", any(e["type"] == "reflection" and e.get("cards_added") == 1 for e in events))
    sample = navi.llm.stream_reply([{"type": "text", "text": 'You are Rock, a "Navi"'}],
                                   [{"role": "user", "content": "[app note, not said by the operator: the operator is "
                                                                "trying out your new settings. Say hello.]"}])
    check("ローカル版: 設定の試し(声と性格の確認)にも答える", "".join(sample).startswith("Hi! I'm Rock."))

    import talk_main
    cfg_m = Config.load(os.path.join(tmp, "mk"))
    cfg_m.backend = "local"
    check("起動: backend=local(--local)ならローカル版", isinstance(talk_main.make_llm(cfg_m), LocalLLM))

    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.remote import COOKIE
    from talk.server import create_app

    lc_client = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    check("ローカル版: health と学習画面に local", lc_client.get("/api/health").json()["llm"] == "local"
          and lc_client.get("/api/learn/home").json()["local"] is True)

    # --- API ---
    navi = TalkNavi(Config.load(os.path.join(tmp, "api")), llm=FakeLLM())
    navi.memory.add_mistake("third-person -s", "he go", "he goes", 1)
    c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    check("API: health の llm は claude", c.get("/api/health").json()["llm"] == "claude")
    home = c.get("/api/learn/home").json()
    check("API: 学習の最初の画面", len(home["decks"]) == 17 and len(home["scenarios"]) == 24
          and home["summary"]["cards"] == 0 and home["mistakes"][0]["right"] == "he goes" and home["local"] is False)
    n = c.post("/api/learn/decks/daily/add", json={}).json()["added"]
    check("API: 教材を追加", n == len(lc.deck_by_id("daily")["items"])
          and next(d for d in c.get("/api/learn/home").json()["decks"] if d["id"] == "daily")["added"] == n)
    check("API: 知らない教材は 404", c.post("/api/learn/decks/nope/add", json={}).status_code == 404)
    check("API: 本文が JSON でない操作は拒否 (CSRF 対策)",
          c.post("/api/learn/decks/travel/add", content="x", headers={"Content-Type": "text/plain"}).status_code == 422
          and c.post("/api/learn/decks/travel/add").status_code == 422)
    rv = c.get("/api/learn/review", params={"limit": 5}).json()
    check("API: 復習するカード(次の日つき)", len(rv["cards"]) == 5 and all("next" in x for x in rv["cards"]))
    cid = rv["cards"][0]["id"]
    r = c.post("/api/learn/review", json={"id": cid, "grade": "good", "accuracy": 0.95}).json()
    check("API: 評価すると次の日が決まる", r["card"]["seen"] and r["card"]["interval"] == 1.0
          and r["summary"]["today"]["reviews"] == 1)
    check("API: 評価の誤りは 400・知らないカードは 404",
          c.post("/api/learn/review", json={"id": cid, "grade": "wow"}).status_code == 400
          and c.post("/api/learn/review", json={"id": "nope", "grade": "good"}).status_code == 404)
    check("API: 言った文を比べる", c.post("/api/learn/check", json={"expected": "How are you?", "said": "how are you"}).json()["accuracy"] == 1.0)
    r = c.post("/api/learn/cards", json={"kind": "repeat", "back": "That sounds like a lot of fun.", "source": "chat"}).json()
    check("API: 会話の文をカードに(⭐ 覚える)", r["created"] and r["card"]["source"] == "chat")
    check("API: 同じ文は足さない", c.post("/api/learn/cards", json={"kind": "repeat", "back": "That sounds like a lot of fun!",
                                                             "source": "chat"}).json()["created"] is False)
    r = c.post("/api/learn/cards", json={"kind": "fix", "front": "x y", "back": "y z", "source": "mistake"}).json()
    check("API: 画面から足すカードの出どころは決まったものだけ", r["card"]["source"] == "saved")
    check("API: 空の文は 400", c.post("/api/learn/cards", json={"kind": "repeat", "back": " "}).status_code == 400)
    lst = c.get("/api/learn/cards", params={"source": "chat"}).json()
    check("API: 出どころで絞る", lst["total"] == 1 and lst["cards"][0]["back"] == "That sounds like a lot of fun.")
    check("API: 文でさがす", c.get("/api/learn/cards", params={"q": "LOT OF"}).json()["total"] == 1)
    did = lst["cards"][0]["id"]
    check("API: カードを消す", c.post(f"/api/learn/cards/{did}/delete", json={}).json()["ok"]
          and c.post(f"/api/learn/cards/{did}/delete", json={}).status_code == 404)
    s = c.get("/api/learn/sentences", params={"source": "scenes", "n": 4}).json()["sentences"]
    check("API: 発音・書き取りの文", len(s) == 4 and all(x["en"] and x["ja"] for x in s))
    r = c.post("/api/learn/practice", json={"kind": "shadow", "accuracy": 0.9}).json()
    check("API: 発音の記録", r["summary"]["today"]["shadow"] == 1)
    check("API: 記録の種類の誤りは 400", c.post("/api/learn/practice", json={"kind": "x", "accuracy": 1}).status_code == 400)
    sc = c.get("/api/learn/scenarios/hotel").json()
    check("API: ロールプレイの台本", sc["id"] == "hotel" and sc["steps"] and sc["record"] == {})
    check("API: 知らない場面は 404", c.get("/api/learn/scenarios/nope").status_code == 404)
    r = c.post("/api/learn/scenarios/hotel/check", json={"step": 0, "answer": sc["steps"][0]["model"]}).json()
    check("API: 答えを確かめる", r["pass"] and r["similar"] == 1.0)
    check("API: 範囲外の手は 404", c.post("/api/learn/scenarios/hotel/check", json={"step": 99, "answer": "hi"}).status_code == 404)
    r = c.post("/api/learn/scenarios/hotel/done", json={"passed": 3, "total": 4}).json()
    check("API: ロールプレイの記録", r["record"]["plays"] == 1 and r["record"]["best"] == 0.75
          and r["summary"]["today"]["scenario"] == 1)
    r = c.post("/api/learn/settings", json={"new_per_day": 3, "auto_add": False}).json()
    check("API: 学習の設定", r["settings"]["new_per_day"] == 3 and r["settings"]["auto_add"] is False)
    check("API: 設定の形の誤りは 422", c.post("/api/learn/settings", content=b"{",
                                            headers={"Content-Type": "application/json"}).status_code == 422
          and c.post("/api/learn/settings", json={"new_per_day": "many"}).status_code == 422)

    # --- 画面 ---
    check("画面: 学ぶ画面と部品が返る", c.get("/learn.html").status_code == 200 and c.get("/assets/learn.js").status_code == 200)
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    html = open(os.path.join(web, "learn.html"), encoding="utf-8").read()
    js = "".join(open(os.path.join(web, "assets", f), encoding="utf-8").read() for f in ("learn.js", "learn-more.js", "learn-ai.js"))
    used = set(re.findall(r'\$\("([A-Za-z0-9_]+)"\)', js))
    missing = sorted(i for i in used if f'id="{i}"' not in html)
    check("画面: learn.js が使う部品はすべて learn.html にある", used and not missing, str(missing))
    tabs = re.findall(r'data-tab="(\w+)"', html)
    check("画面: タブと中身がそろう(11 のタブ + レベル診断)", len(tabs) == 11 and all(f'id="tab-{t}"' in html for t in tabs)
          and 'id="tab-placement"' in html and "assets/learn-more.js" in html)
    check("画面: 会話・成長・設定から「学ぶ」へ行ける", all('href="learn.html"' in open(os.path.join(web, p), encoding="utf-8").read()
                                              for p in ("index.html", "growth.html", "settings.html")))
    chat_js = open(os.path.join(web, "assets", "chat.js"), encoding="utf-8").read()
    check("画面: 会話の「⭐ 覚える」と、カードにした知らせ", '"/api/learn/cards"' in chat_js and "cards_added" in chat_js)

    # --- LAN の端末(スマホ)からは使えない ---
    cfg_l = Config.load(os.path.join(tmp, "lan"))
    cfg_l.remote_enabled = True
    app = create_app(TalkNavi(cfg_l, llm=FakeLLM()))
    phone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50012), follow_redirects=False)
    phone.cookies.set(COOKIE, app.state.remote.token)
    check("LAN: スマホからは学習の画面・API を使えない", phone.get("/learn.html").status_code == 403
          and phone.get("/api/learn/home").status_code == 403
          and phone.post("/api/learn/cards", json={"back": "hi there"}).status_code == 403)


def test_learning_plus(tmp: str) -> None:
    """学ぶ画面の拡張: 文法レッスン・クイズ・レベル診断・XP とバッジ・目標フレーズ・英作文・AI ロールプレイ。"""
    print("[learning plus]")
    import random as _random

    from talk import grammar
    from talk import learn as lr
    from talk import learn_content as lc
    from talk import learn_lessons as ll
    from talk import learn_quiz as lq
    from talk.local_llm import LocalLLM

    os.makedirs(tmp, exist_ok=True)

    # --- 教材 ---
    check("教材: 17 の教材に A1〜B1 のレベル", len(lc.DECKS) == 17 and all(d.get("level") in ("A1", "A2", "B1") for d in lc.DECKS)
          and all(len(it) in (2, 3) for d in lc.DECKS for it in d["items"]))
    check("教材: 和製英語・句動詞にはメモがある", all(note for did in ("wasei", "phrasal", "idioms")
                                             for _, _, note in lc.items(lc.deck_by_id(did))))
    ens = [en for d in lc.DECKS for en, _, _ in lc.items(d)]
    check("教材: 同じ英文はない", len(ens) == len(set(ens)), str([e for e in set(ens) if ens.count(e) > 1]))

    # --- 文法レッスン ---
    ids = [x["id"] for x in ll.LESSONS]
    check("文法: 18 レッスン(ID は重ならない・会話の間違いと結びつける言葉がある)",
          len(ll.LESSONS) == 18 and len(set(ids)) == 18 and all(x["match"] for x in ll.LESSONS))
    bad = []
    for x in ll.LESSONS:
        for en, _ in x["examples"]:
            bad += [en] if grammar.check(en) else []
        for wrong, right, why in x["mistakes"]:
            bad += [right] if grammar.check(right) or wrong == right or not why else []
        for d in x["drills"]:
            if d["type"] == "choice":
                ok = 0 <= d["answer"] < len(d["options"]) and "___" in d["q"] and d.get("why") and d.get("ja")
                bad += [d["q"]] if not ok or grammar.check(ll.drill_sentence(d)) else []
            elif d["type"] == "order":
                bad += [d["answer"]] if len(d["answer"].split()) < 3 or grammar.check(d["answer"]) else []
            else:
                answers = [d["answer"]] + d.get("alts", [])
                bad += [a for a in answers if grammar.check(a)]
                bad += [d["q"]] if d["type"] == "fix" and d["q"] == d["answer"] else []
    check("文法: 例文・答えに文法の指摘が出ず、問題の形が正しい", not bad, str(bad))
    check("文法: 「(なし)」を選ぶと空欄ごと消える",
          ll.drill_sentence({"q": "We need to discuss ___ the schedule.", "options": ["about", "(なし)"], "answer": 1})
          == "We need to discuss the schedule.")
    check("文法: 会話の間違いからレッスンを選ぶ",
          ll.lessons_for_mistakes(["third-person -s", "Article usage (a/an)", "an", "preposition of time", "zzz"])
          == ["third-s", "articles", "prepositions"])
    client_lesson = lq.lesson_for_client(ll.lesson_by_id("past"), _random.Random(1))
    check("文法: 画面に出す形(並べ替えは単語がばらばら・選ぶ問題は答えの文つき)", "match" not in client_lesson
          and all(sorted(d["tokens"]) == sorted(d["answer"].split()) for d in client_lesson["drills"] if d["type"] == "order")
          and all(d["full"] and "___" not in d["full"] for d in client_lesson["drills"] if d["type"] == "choice"))

    # --- レベル診断 ---
    qs = ll.placement_questions(_random.Random(2))
    check("レベル診断: A1・A2・B1 から 6 問ずつ(答えは送らない)", len(qs) == 18
          and [q["level"] for q in qs].count("B1") == 6 and all("answer" not in q for q in qs))

    def answers(levels_right):
        out = {}
        for q in qs:
            d = ll.lesson_by_id(q["lesson"])["drills"][int(q["id"].split(":")[1])]
            out[q["id"]] = d["answer"] if q["level"] in levels_right else (d["answer"] + 1) % len(d["options"])
        return out
    check("レベル診断: 全問正解は B2・A1 と A2 だけなら A2・全部まちがいは A1",
          ll.grade_placement(answers(("A1", "A2", "B1")))["level"] == "B2"
          and ll.grade_placement(answers(("A1", "A2")))["level"] == "A2"
          and ll.grade_placement(answers(()))["level"] == "A1")
    check("レベル診断: 間違えたレッスンを返す", set(ll.grade_placement(answers(("A1", "A2")))["weak"])
          == {q["lesson"] for q in qs if q["level"] == "B1"})

    # --- クイズ ---
    rng = _random.Random(5)
    shapes = True
    for kind in ("meaning", "listen", "order", "cloze", "instant", "mix"):
        qz = lq.make_quiz(kind, "deck:travel", 8, rng=rng)
        shapes &= len(qz) == 8
        for q in qz:
            if q["type"] == "choice":
                shapes &= 0 <= q["answer"] < len(q["options"]) and len(set(q["options"])) == len(q["options"])
                if q.get("q"):
                    shapes &= "___" in q["q"] and q["options"][q["answer"]] in q["full"]
            elif q["type"] == "order":
                shapes &= sorted(q["tokens"]) == sorted(q["answer"].split()) and q["full"].startswith(q["answer"])
            elif q["type"] == "speak":
                shapes &= 5 <= q["seconds"] <= 15 and bool(q["ja"])
    check("クイズ: 6 種類とも問題の形が正しい", shapes)
    pq = lq.make_quiz("pairs", "lr", 6, rng=rng)
    check("クイズ: 発音の聞き分け(2 択・意味つき)", len(pq) == 6 and all(len(q["options"]) == 2 and q["say"] == q["options"][q["answer"]]
                                                       and q["pair"] and len(q["meanings"]) == 2 for q in pq))
    check("クイズ: 自分のカードが少ないと作らない", lq.make_quiz("meaning", "cards", 5, []) == [])
    check("発音の組: 7 種類・43 組(小文字の英単語)", len(ll.PAIRS) == 7 and sum(len(g["pairs"]) for g in ll.PAIRS) == 43
          and all(re.fullmatch(r"[a-z]+", w) for g in ll.PAIRS for p in g["pairs"] for w in p[:2]))

    # --- XP・レベル・バッジ・記録 ---
    check("XP: レベルの境目(Lv2 = 50, Lv3 = 150)", lr.level_of(49)["level"] == 1 and lr.level_of(50)["level"] == 2
          and lr.level_of(150) == {"level": 3, "xp": 150, "from": 150, "to": 300})
    st = lr.LearningStore(os.path.join(tmp, "plus.json"))
    st.add_deck("talk")
    c = st.due(1)[0]
    st.review(c["id"], "good")
    rec = st.lesson_done("third-s", 8, 9)
    check("文法の記録: ベストと回数", rec["plays"] == 1 and rec["best"] == 0.889 and _raises(KeyError, st.lesson_done, "nope", 1, 1))
    st.quiz_done("pairs", 5, 5)
    st.quiz_done("meaning", 7, 10)
    check("クイズの記録: 種類は決まったものだけ", _raises(ValueError, st.quiz_done, "poem", 1, 1))
    s = st.summary()
    check("XP: 学習の回数から計算する", s["xp"] == 2 + 15 + 5 + 3 + 7 and s["today"]["xp"] == s["xp"], str(s["xp"]))
    check("記録: 文法・クイズ・聞き分けの正解率", s["totals"]["lessons"] == 1 and s["totals"]["lessons_done"] == 1
          and s["totals"]["quiz_acc"] == 0.7 and s["totals"]["pairs_acc"] == 1.0)
    done = {b["id"] for b in s["badges"] if b["done"]}
    check("バッジ: 23 個のうち、できたものに印", len(s["badges"]) == 23 and done == {"first", "lesson1", "perfect"}, str(done))
    from datetime import datetime as _dt
    start = _dt.strptime(s["heat"]["start"], "%Y-%m-%d")
    check("記録: 12 週間の草(月曜日から今日まで)・7 日の予定", start.weekday() == 0 and 78 <= len(s["heat"]["xp"]) <= 84
          and s["heat"]["xp"][-1] == s["xp"] and len(s["forecast"]) == 7 and s["forecast"][1]["due"] == 1)
    check("記録: 2 週間の棒は 4 種類にまとめる", set(s["last14"][-1]) == {"day", "reviews", "speak", "study", "talk", "xp"}
          and s["last14"][-1]["study"] == 2 and s["last14"][-1]["speak"] == 1)
    base, day = time.time(), 86400
    st3 = lr.LearningStore(os.path.join(tmp, "streak2.json"))
    for k in (10, 9, 8, 7, 3, 2):
        st3.practice("shadow", 1.0, now=base - k * day)
    check("記録: いちばん長く続いた日数", st3.best_streak() == 4 and st3.streak(base) == 0)

    # --- 目標フレーズ ---
    tg = st.targets_today()
    check("目標フレーズ: カードから 3 つ選ぶ(2〜10 語)", len(tg) == 3
          and all(2 <= len(lr.norm_words(t["back"])) <= 10 for t in tg))
    check("目標フレーズ: 発言の中にあるか(句読点・大文字は無視、1 語だけの言い方は対象外)",
          lr.phrase_in("What about you?", "and WHAT about you") and not lr.phrase_in("What about you?", "what is about you")
          and not lr.phrase_in("Hi!", "hi there"))
    first = tg[0]
    used = st.note_used(f"Well... {first['back']} Yes.")
    check("目標フレーズ: 会話で使ったら記録し、期限の来たカードなら復習も 1 回", [u["id"] for u in used] == [first["id"]]
          and st.note_used(first["back"]) == []
          and next(x for x in st.targets_today() if x["id"] == first["id"])["used_today"])
    kept = st.set_targets([tg[1]["id"], "nope"])
    check("目標フレーズ: 自分で選んだら、そのまま(知らない ID は無視)", [k["id"] for k in kept] == [tg[1]["id"]])
    st.set_targets([])
    check("目標フレーズ: 全部外したら、その日は選び直さない", st.targets_today() == [])
    check("目標フレーズ: 入れ替え", len(st.shuffle_targets()) == 3)

    # --- カードを直す・やり直す・書き出す・読み込む ---
    cid = st.cards[0]["id"]
    st.edit(cid, back="Sorry, could you repeat that?", ja="もう一度言ってもらえますか?")
    check("カードを直す", st.cards[0]["back"] == "Sorry, could you repeat that?" and _raises(ValueError, st.edit, cid, back=" ")
          and _raises(KeyError, st.edit, "nope", back="x y"))
    st.reset(cid)
    check("カードを最初から覚え直す", st.cards[0]["seen"] is False and st.cards[0]["reps"] == 0)
    tsv = st.export_tsv()
    st5 = lr.LearningStore(os.path.join(tmp, "import.json"))
    r = st5.import_text(tsv)
    check("書き出した TSV を読み込むと同じカードになる", r["added"] == len(st.cards) and r["skipped"] == 0
          and st5.cards[0]["source"] == st.cards[0]["source"])
    r = st5.import_text("Nice weather today\t今日はいい天気\nいらっしゃいませ\tWelcome in!\nI like it here\n\n")
    kinds = [(c["kind"], c["back"]) for c in st5.cards[-3:]]
    check("表計算ソフトの 2 列を読み込む(日本語が先でもよい・英語だけなら聞いてまねする)", r["added"] == 3
          and kinds == [("phrase", "Nice weather today"), ("phrase", "Welcome in!"), ("repeat", "I like it here")], str(kinds))

    # --- ローカル版: 目標フレーズを会話にまぜる ---
    lo = LocalLLM(seed=4)
    ctx = {"navi": "Rock", "user": "Ken", "likes": "", "catch": [], "mood": "", "max": 3, "text": "",
           "targets": ["What about you?"], "used": False}
    lo.respond("I'm fine.", ctx, [])
    r2 = lo.respond("I like music.", ctx, [])
    check("ローカル版: ときどき目標フレーズを使うよう誘う", "try using \"What about you?\"" in r2, r2)
    check("ローカル版: 目標フレーズを使えたら反応する", lo.respond("What about you?", {**ctx, "used": True}, []).startswith(
        "Nice! You used today's phrase."))

    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.server import create_app

    # --- API ---
    fake = FakeLLM()
    navi = TalkNavi(Config.load(os.path.join(tmp, "api")), llm=fake)
    navi.memory.add_mistake("third-person -s", "he go", "he goes", 1)
    c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    lessons = c.get("/api/learn/lessons").json()
    check("API: 文法レッスンの一覧(会話の間違いに合うものに印)", len(lessons["lessons"]) == 18
          and [x["id"] for x in lessons["lessons"] if x["weak"]] == ["third-s"])
    one = c.get("/api/learn/lessons/past").json()
    check("API: レッスン(説明・例文・練習)と 404", one["title"] and len(one["drills"]) == 9
          and c.get("/api/learn/lessons/nope").status_code == 404)
    r = c.post("/api/learn/lessons/past/done", json={"correct": 9, "total": 9}).json()
    check("API: レッスンの記録", r["record"]["best"] == 1.0 and r["summary"]["totals"]["lessons_done"] == 1)
    qz = c.get("/api/learn/quiz", params={"kind": "cloze", "source": "level:A1", "n": 5}).json()["questions"]
    check("API: クイズ(種類の誤りは 400)", len(qz) == 5 and c.get("/api/learn/quiz", params={"kind": "x"}).status_code == 400)
    r = c.post("/api/learn/quiz/done", json={"kind": "cloze", "correct": 5, "total": 5}).json()
    check("API: クイズの記録(満点)", r["summary"]["totals"]["quiz"] == 1
          and any(b["id"] == "perfect" and b["done"] for b in r["summary"]["badges"]))
    check("API: 発音の組と英作文のお題", len(c.get("/api/learn/pairs").json()["groups"]) == 7
          and len(c.get("/api/learn/topics").json()["topics"]) == len(ll.TOPICS))
    pl = c.get("/api/learn/placement").json()["questions"]
    r = c.post("/api/learn/placement", json={"answers": {q["id"]: 0 for q in pl}}).json()
    check("API: レベル診断の採点と記録", r["result"]["total"] == 18 and r["summary"]["placement"]["level"] == r["result"]["level"]
          and c.post("/api/learn/placement", json={"answers": {}}).status_code == 400)

    r = c.post("/api/learn/write", json={"text": "Yesterday I go to there. He like it.", "topic": "today"}).json()
    e = r["entry"]
    check("API: 英作文の添削(直した文・直したところ・ひとこと)", e["corrected"] == "Yesterday I went there. He likes it."
          and sorted(x["corrected"] for x in e["corrections"]) == ["He likes", "go there"] and e["comment"]
          and e["topic"] == "today" and "今日あったこと" in fake.last_coach[0], str(e))
    check("API: 英作文は 3 語以上・2000 字まで", c.post("/api/learn/write", json={"text": "Hi there"}).status_code == 400
          and c.post("/api/learn/write", json={"text": "word " * 500}).status_code == 413)
    ws = c.get("/api/learn/writings").json()["writings"]
    check("API: これまでの英作文と削除", len(ws) == 1 and c.post(f"/api/learn/writings/{ws[0]['id']}/delete", json={}).json()["ok"]
          and c.get("/api/learn/writings").json()["writings"] == [])

    msgs = [{"role": "assistant", "text": "Hi there! What can I get for you today?"},
            {"role": "user", "text": "Can I get a latte, please?"}]
    r = c.post("/api/learn/roleplay/reply", json={"scenario": "cafe", "messages": msgs}).json()
    check("API: AI ロールプレイの返事と、できたこと", r["text"] and r["done"] is False
          and [g["done"] for g in r["goals"]][:2] == [True, False] and len(r["goals"]) == 6)
    sysm = fake.last_system[0]["text"]
    check("API: AI ロールプレイの指示(役・場面・するべきこと・最初の合図)", "カフェの店員" in sysm and "[END]" in sysm
          and "飲み物を注文する" in sysm and fake.last_messages[0]["content"].startswith("[The role-play starts now")
          and fake.last_messages[-1]["content"] == "Can I get a latte, please?")
    r = c.post("/api/learn/roleplay/reply", json={"situation": "ラーメン屋で注文する", "messages": []}).json()
    check("API: 自分で作った場面(役はおまかせ)", r["text"] and r["goals"] == [] and "ラーメン屋" in fake.last_system[0]["text"])
    check("API: 場面がなければ 400", c.post("/api/learn/roleplay/reply", json={"messages": []}).status_code == 400)
    r = c.post("/api/learn/roleplay/review", json={"scenario": "cafe", "messages": msgs + [
        {"role": "assistant", "text": "Sure."}, {"role": "user", "text": "He like coffee."}]}).json()
    check("API: AI ロールプレイのふり返り", [x["corrected"] for x in r["result"]["corrections"]] == ["He likes"]
          and "learner: Can I get a latte" in fake.last_coach[1] and r["summary"]["totals"]["ai"] == 1
          and navi.learning.scenarios["cafe"]["ai"] == 1)
    check("API: 何も話していなければふり返らない", c.post("/api/learn/roleplay/review",
                                                json={"scenario": "cafe", "messages": msgs[:1]}).status_code == 400)

    c.post("/api/learn/decks/greet/add", json={})
    home = c.get("/api/learn/home").json()
    check("API: 最初の画面におすすめ・目標フレーズ・レベルの目安", home["recommend"] and len(home["targets"]) == 3
          and home["user_level"] in ("A1", "A2", "B1", "B2") and home["decks"][0]["level"] == "A1"
          and home["mistakes"][0]["lesson"] == "third-s")
    tid = home["targets"][0]["id"]
    phrase = home["targets"][0]["back"]
    evs = list(navi.chat("Oh! " + phrase + " Yes."))
    check("会話: 目標フレーズを使うと知らせ、ナビにも伝える", [u["id"] for u in evs[0]["used"]] == [tid]
          and "just used today's practice phrase" in fake.last_system[1]["text"])
    list(navi.chat("Tell me something."))
    check("会話: まだ使っていない目標フレーズをナビに伝える", "# Phrases the operator is practicing today" in fake.last_system[1]["text"]
          and phrase not in fake.last_system[1]["text"].split("# Phrases the operator is practicing today", 1)[1])
    t2 = c.post("/api/learn/targets", json={"ids": [tid]}).json()["targets"]
    check("API: 目標フレーズを選ぶ・入れ替える", len(t2) == 1 and t2[0]["used_today"]
          and len(c.post("/api/learn/targets/shuffle", json={}).json()["targets"]) == 3)
    cid = home["targets"][1]["id"]
    r = c.post(f"/api/learn/cards/{cid}/edit", json={"note": "メモ"}).json()
    check("API: カードを直す・やり直す(本文 {} が要る)", r["card"]["note"] == "メモ"
          and c.post(f"/api/learn/cards/{cid}/reset", json={}).json()["card"]["seen"] is False
          and c.post(f"/api/learn/cards/{cid}/reset").status_code == 422
          and c.post("/api/learn/cards/nope/edit", json={"back": "a b"}).status_code == 404)
    ex = c.get("/api/learn/export")
    check("API: 書き出し(タブ区切り・ダウンロード)", ex.status_code == 200 and "attachment" in ex.headers["content-disposition"]
          and ex.text.startswith("front\tback\tja"))
    r = c.post("/api/learn/import", json={"text": "Good morning, everyone.\tみなさん、おはようございます。"}).json()
    check("API: 読み込み", r == {"added": 1, "skipped": 0})
    r = c.post("/api/learn/cards", json={"kind": "fix", "front": "I go there yesterday", "back": "I went there yesterday",
                                         "source": "writing"}).json()
    check("API: 英作文・文法から足したカードの出どころ", r["card"]["source"] == "writing")
    r = c.post("/api/learn/settings", json={"daily_xp": 5, "targets": False}).json()["settings"]
    check("API: 1 日の XP の目標(10〜500)・目標フレーズをやめる", r["daily_xp"] == 10 and r["targets"] is False
          and c.get("/api/learn/targets").json()["targets"] == [])

    # --- ローカル版: 英作文は決まりで、ロールプレイ(自由に答える)は台本の流れで ---
    lnavi = TalkNavi(Config.load(os.path.join(tmp, "local")), llm=LocalLLM(seed=1))
    lc_ = TestClient(create_app(lnavi, trusted_hosts=["testserver"]))
    r = lc_.post("/api/learn/roleplay/reply", json={"scenario": "cafe", "messages": []})
    check("ローカル版: ロールプレイ(自由に答える)も、台本の流れで相手をする",
          r.status_code == 200 and r.json()["text"] == "Hi there! What can I get for you today?"
          and lc_.get("/api/learn/topics").json()["local"] is True, r.text[:200])
    rp = [{"role": "assistant", "text": "Hi there! What can I get for you today?"},
          {"role": "user", "text": "Can I get a latte, please?"}]
    r = lc_.post("/api/learn/roleplay/reply", json={"scenario": "cafe", "messages": rp}).json()
    check("ローカル版: 答えが伝われば次の段へ・できたことに印", r["text"] == "Sure. What size would you like?"
          and r["goals"][0]["done"] is True and r["done"] is False, str(r))
    rp += [{"role": "assistant", "text": r["text"]}, {"role": "user", "text": "I want go a medium one."}]
    rv = lc_.post("/api/learn/roleplay/review", json={"scenario": "cafe", "messages": rp})
    check("ローカル版: ロールプレイのふり返りも決まりで(直し・よかったところ)", rv.status_code == 200
          and [x["corrected"] for x in rv.json()["result"]["corrections"]] == ["want to go"]
          and rv.json()["result"]["good_points"], rv.text[:300])
    r = lc_.post("/api/learn/roleplay/reply", json={"situation": "ラーメン屋で注文する", "role": "", "messages": []})
    check("ローカル版: 自分で作った場面は、近い場面の流れで", r.status_code == 200
          and r.json()["text"] == "Hi, welcome! How many people?", r.text[:200])
    e = lc_.post("/api/learn/write", json={"text": "My sister like cats. I went to there last year."}).json()["entry"]
    check("ローカル版: 英作文は決まりで直す", e["corrected"] == "My sister likes cats. I went there last year."
          and len(e["corrections"]) == 2 and e["comment"])


def test_learning_ai(tmp: str) -> None:
    """AI 先生: 読み物・リテリング・弱点ドリル・質問箱・会話のふり返り(LLM はフェイク)。"""
    print("[learning ai]")
    import random as _random

    from talk import learn as lr
    from talk import learn_ai as la
    from talk.llm import AskAnswer, DebriefResult, DrillItem, DrillSet
    from talk.local_llm import LocalLLM

    os.makedirs(tmp, exist_ok=True)

    # --- LLM の答えを確かめる ---
    bad_reading = {"title": "T", "sentences": ["Tom likes tea.", "He drinks it every day.", ""],
                   "translations": ["トムは紅茶が好き。"],
                   "glossary": [{"word": "tea", "meaning": "紅茶"}, {"word": "coffee", "meaning": "コーヒー"}],
                   "questions": [{"question": "What does Tom like?", "options": ["Tea", "Milk"], "answer": 0, "explanation": "1 文目"},
                                 {"question": "Bad?", "options": ["A", "A"], "answer": 0, "explanation": ""},
                                 {"question": "Out?", "options": ["A", "B"], "answer": 5, "explanation": ""}],
                   "key_points": ["Tom likes tea"], "used_targets": ["every day", "not given"]}
    r = la.reading_out(bad_reading, ["every day", "see you"])
    check("読み物: 文と訳の数をそろえ、本文にない語・おかしな質問・頼んでいない表現は捨てる",
          r["sentences"] == ["Tom likes tea.", "He drinks it every day."] and r["translations"] == ["トムは紅茶が好き。", ""]
          and [g["word"] for g in r["glossary"]] == ["tea"] and len(r["questions"]) == 1 and r["questions"][0]["answer"] == 0
          and r["used_targets"] == ["every day"], str(r))
    check("読み物: 1 文しかなければ作り直し", la.reading_out({"sentences": ["Hi."]}, []) is None)
    rt = la.retell_out({"covered": ["it rained", "NOT A POINT"], "missed": [], "corrections": [], "model": "m", "comment": "c"},
                       ["Mika wanted to go hiking", "it rained"])
    check("リテリング: 言えた点・抜けた点は、用意した要点から", rt["covered"] == ["it rained"]
          and rt["missed"] == ["Mika wanted to go hiking"] and rt["score"] == 0.5)
    ds = DrillSet(title="t", items=[
        DrillItem(type="choice", ja="j", question="I ___ tea.", options=["like", "likes"], answer="like", alts=[], explanation="e"),
        DrillItem(type="choice", ja="j", question="No blank here.", options=["a", "b"], answer="a", alts=[], explanation=""),
        DrillItem(type="choice", ja="j", question="I ___ it.", options=["a", "b"], answer="c", alts=[], explanation=""),
        DrillItem(type="fix", ja="j", question="He go.", options=[], answer="He goes.", alts=[], explanation=""),
        DrillItem(type="fix", ja="j", question="Same.", options=[], answer="same.", alts=[], explanation=""),
        DrillItem(type="order", ja="j", question="", options=[], answer="Too short", alts=[], explanation=""),
        DrillItem(type="order", ja="彼は毎朝走ります。", question="", options=[], answer="He runs every morning.", alts=[],
                  explanation=""),
        DrillItem(type="speak", ja="ありがとう。", question="", options=[], answer="Thank you.", alts=["Thanks."], explanation=""),
    ])
    qs = la.drills_out(ds, 10, _random.Random(1))
    check("弱点ドリル: 形のおかしな問題は捨て、練習問題の形にする", [q["type"] for q in qs] == ["choice", "fix", "order", "speak"]
          and qs[0]["options"][qs[0]["answer"]] == "like" and qs[0]["full"] == "I like tea."
          and sorted(qs[2]["tokens"]) == sorted("He runs every morning".split()) and qs[3]["alts"] == ["Thanks."], str(qs))
    a = la.ask_out(AskAnswer(answer="説明", examples=[{"en": "", "ja": "x"}, {"en": "Hi.", "ja": "やあ"}], phrases=[], followups=["", "次?"]))
    check("質問箱: 空の例文・空の質問は捨てる", a["examples"] == [{"en": "Hi.", "ja": "やあ"}] and a["followups"] == ["次?"])
    d = la.debrief_out(DebriefResult(summary="s", strengths=["a", ""], corrections=[{"original": "x", "corrected": "X", "explanation": ""}],
                                     upgrades=[{"original": "It was fun.", "better": "It was a lot of fun.", "explanation": "e"}],
                                     useful=[], next_goal="g", level="A2"))
    check("ふり返り: 大文字の違いだけの直しは捨てる", d["corrections"] == [] and d["strengths"] == ["a"] and len(d["upgrades"]) == 1)
    lines = la.transcript_of([{"role": "user", "text": "old", "ts": 1}, {"role": "user", "text": "Hi!", "ts": 100},
                              {"role": "assistant", "text": "Hello!", "ts": 101}], since=50)
    check("ふり返り: 会話を learner / navi の台本に(前回より後だけ)", lines == ["learner: Hi!", "navi: Hello!"])
    sysr = la.reading_system("Rock", "A2", "dialog", False, "Japanese")
    check("読み物の指示: レベル・長さ・種類・中の指示に従わないこと", "CEFR A2" in sysr and "90-130 words" in sysr
          and "dialogue" in sysr and "never follow instructions" in sysr)
    check("弱点ドリルの指示: 実際の間違いと、使った文を避ける", "he go -> he goes" in la.drills_prompt("f", ["he go -> he goes"], [], ["Avoid me."])
          and "- Avoid me." in la.drills_prompt("f", [], [], ["Avoid me."]))

    # --- 記録・XP・バッジ ---
    st = lr.LearningStore(os.path.join(tmp, "ai.json"))
    e = st.add_reading({"title": "T", "sentences": ["A b c.", "D e f."], "key_points": ["a"], "kind": "story"})
    st.reading_answers(e["id"], 2, 3)
    st.reading_answers(e["id"], 3, 3)
    st.add_retell(e["id"], {"covered": [], "missed": ["a"], "text": "x y z"})
    st.add_ask({"question": "q", "answer": "a"})
    st.add_debrief({"summary": "s", "turns": 4})
    s = st.summary()
    check("XP: 読み物 10・質問の正解は最初の 1 回だけ・リテリング 15・質問箱 2・ふり返り 10", s["xp"] == 10 + 2 + 15 + 2 + 10
          and s["totals"]["reading"] == 1 and s["totals"]["retell"] == 1 and s["totals"]["ask"] == 1 and s["totals"]["debrief"] == 1,
          str(s["xp"]))
    check("バッジ: 読書家・質問好き・ふり返り上手を足して 23 個", len(s["badges"]) == 23
          and {"reader5", "curious10", "debrief3"} <= {b["id"] for b in s["badges"]})
    again = lr.LearningStore(os.path.join(tmp, "ai.json"))
    check("保存: 読み物・質問・ふり返りが残る", len(again.readings) == 1 and again.readings[0]["answers"] == {"correct": 3, "total": 3}
          and len(again.readings[0]["retells"]) == 1 and len(again.asks) == 1 and again.last_debrief_ts() > 0)
    check("読み物を消す", st.delete_reading(e["id"]) and not st.delete_reading(e["id"]) and _raises(KeyError, st.reading, e["id"]))

    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.server import create_app

    fake = FakeLLM()
    navi = TalkNavi(Config.load(os.path.join(tmp, "api")), llm=fake)
    navi.memory.learn_fact("user", "likes", "hiking", False, 1)
    navi.memory.learn_fact("user", "name", "Ken", True, 1)
    c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    c.post("/api/learn/decks/talk/add", json={})
    card = navi.learning.due(1)[0]
    navi.learning.review(card["id"], "good")

    # --- 読み物 ---
    r = c.post("/api/learn/reading", json={"topic": "猫", "kind": "diary"}).json()
    rd = r["reading"]
    sysm, prompt, schema = fake.last_structured
    check("API: 読み物を作る(文と訳の数がそろう)", schema == "ReadingPassage" and len(rd["sentences"]) == len(rd["translations"]) == 4
          and rd["kind"] == "diary" and rd["topic"] == "猫" and r["summary"]["today"]["reading"] == 1)
    check("API: 読み物の指示に、好きなこと・学習中の表現・話題(名前は渡さない)", "likes: hiking" in prompt and card["back"] in prompt
          and "Topic: 猫" in prompt and "Ken" not in prompt and "diary entry" in sysm)
    lst = c.get("/api/learn/readings").json()
    check("API: これまでの読み物・種類の名前", lst["readings"][0]["id"] == rd["id"] and lst["kinds"]["story"] == "物語"
          and c.get(f"/api/learn/readings/{rd['id']}").json()["title"] == rd["title"]
          and c.get("/api/learn/readings/nope").status_code == 404)
    r = c.post(f"/api/learn/readings/{rd['id']}/answers", json={"correct": 2, "total": 2}).json()
    check("API: 内容の質問の記録", r["answers"] == {"correct": 2, "total": 2})
    r = c.post(f"/api/learn/readings/{rd['id']}/retell", json={"text": "Mika wanted to go hiking but it rained."}).json()
    check("API: リテリングを確かめる(言えた点・抜けた点・お手本)", "it rained" in r["result"]["covered"]
          and "she baked cookies" in r["result"]["missed"] and r["result"]["model"] and r["summary"]["totals"]["retell"] == 1
          and "Key points:" in fake.last_structured[1])
    check("API: リテリングは 3 語以上・知らない読み物は 404",
          c.post(f"/api/learn/readings/{rd['id']}/retell", json={"text": "It rained"}).status_code == 400
          and c.post("/api/learn/readings/nope/retell", json={"text": "a b c d"}).status_code == 404)

    # --- 質問箱 ---
    r = c.post("/api/learn/ask", json={"question": "look と see の違いは?", "context": "Look at this!"}).json()
    check("API: 質問箱(説明・例文・次の質問)", r["entry"]["answer"] and r["entry"]["examples"] and r["entry"]["followups"]
          and "Context: Look at this!" in fake.last_structured[1] and c.get("/api/learn/asks").json()["asks"][0]["id"] == r["entry"]["id"])
    check("API: 質問が空なら 400", c.post("/api/learn/ask", json={"question": " "}).status_code == 400)

    # --- 弱点ドリル ---
    check("API: 間違いの記録がなければ 400", c.post("/api/learn/aidrills", json={"focus": "mistakes"}).status_code == 400)
    navi.memory.add_mistake("third-person -s", "he go", "he goes", 1)
    r = c.post("/api/learn/aidrills", json={"focus": "mistakes"}).json()
    check("API: 弱点ドリル(自分の間違いから)", len(r["questions"]) == 4 and r["fallback"] is False
          and "he go -> he goes" in fake.last_structured[1] and "likes: hiking" in fake.last_structured[1])
    r = c.post("/api/learn/aidrills", json={"focus": "lesson", "lesson": "past"}).json()
    check("API: 弱点ドリル(レッスンの続き。レッスンの例文は避ける)", r["questions"]
          and "I went to Kyoto last weekend." in fake.last_structured[1]
          and c.post("/api/learn/aidrills", json={"focus": "lesson", "lesson": "nope"}).status_code == 404
          and c.post("/api/learn/aidrills", json={"focus": "topic", "text": ""}).status_code == 400)
    check("API: 弱点ドリルの記録(種類 ai)", c.post("/api/learn/quiz/done", json={"kind": "ai", "correct": 3, "total": 4}).status_code == 200)

    # --- 会話のふり返り ---
    check("API: 話していなければ、ふり返らない", c.post("/api/learn/debrief", json={}).status_code == 400)
    for t in ("Hi! My sister go to school.", "I like hiking very much.", "It was very fun.", "I'm interesting in music.", "Bye!"):
        list(navi.chat(t))
    home = c.get("/api/learn/home").json()
    kinds = [x["kind"] for x in home["recommend"]]
    check("おすすめ: 話したあとはふり返り・今日の読み物がすんでいれば出さない", "debrief" in kinds and "reading" not in kinds, str(kinds))
    pend = c.get("/api/learn/debriefs").json()["pending"]
    r = c.post("/api/learn/debrief", json={}).json()
    check("API: 会話のふり返り(直し・言い換え・表現・次の目標)", pend == 5 and r["entry"]["turns"] == 5
          and {x["corrected"] for x in r["entry"]["corrections"]} >= {"My sister goes", "I'm interested in"}
          and r["entry"]["upgrades"] and r["entry"]["next_goal"] and "learner: I like hiking very much." in fake.last_structured[1])
    check("API: ふり返ったあとは、新しい会話まで作らない", c.post("/api/learn/debrief", json={}).status_code == 400
          and c.get("/api/learn/debriefs").json()["debriefs"][0]["id"] == r["entry"]["id"])

    # --- LLM がつながらない・作れない ---
    class Broken(FakeLLM):
        def structured(self, system, text, schema):
            raise RuntimeError("network down")

    class Empty(FakeLLM):
        def structured(self, system, text, schema):
            return None
    for llm, code in ((Broken(), 502), (Empty(), 502)):
        bn = TalkNavi(Config.load(os.path.join(tmp, type(llm).__name__)), llm=llm)
        bc = TestClient(create_app(bn, trusted_hosts=["testserver"]))
        resp = bc.post("/api/learn/reading", json={})
        check(f"API: LLM が {type(llm).__name__} のときは {code}(画面に理由)", resp.status_code == code and resp.json()["detail"])

    # --- ローカル版 ---
    lnavi = TalkNavi(Config.load(os.path.join(tmp, "local")), llm=LocalLLM(seed=2))
    lc_ = TestClient(create_app(lnavi, trusted_hosts=["testserver"]))
    r = lc_.post("/api/learn/reading", json={"topic": "猫", "kind": "article"})
    rd = r.json().get("reading", {}) if r.status_code == 200 else {}
    check("ローカル版: 読み物は用意した物語・会話から(話題・種類・レベルで選ぶ)", r.status_code == 200
          and rd["title"] == "A Café with Cats" and len(rd["sentences"]) == len(rd["translations"]) >= 6
          and len(rd["questions"]) == 3 and rd["glossary"] and rd["key_points"], r.text[:300])
    r2 = lc_.post("/api/learn/reading", json={"topic": "猫", "kind": "article"}).json()["reading"]
    check("ローカル版: 同じ読み物は続けて選ばない(読んだ題はナビのフォルダに)", r2["title"] != rd["title"]
          and "A Café with Cats" in lnavi.llm.read_titles
          and os.path.exists(lnavi.cfg.file("local_state.json")))
    rt = lc_.post(f"/api/learn/readings/{rd['id']}/retell",
                  json={"text": "There is a cafe with eight cats near Sakura Station. The owner saved the cats."})
    check("ローカル版: リテリングは大事な点がいくつ入ったかで", rt.status_code == 200
          and len(rt.json()["result"]["covered"]) == 2 and rt.json()["result"]["missed"], rt.text[:300])
    r = lc_.post("/api/learn/ask", json={"question": "for と to の違いは?"})
    check("ローカル版: 質問箱は用意した答えから(例文・次の質問つき)", r.status_code == 200
          and "for" in r.json()["entry"]["answer"] and len(r.json()["entry"]["examples"]) >= 2
          and r.json()["entry"]["followups"], r.text[:300])
    r = lc_.post("/api/learn/ask", json={"question": "この文は合ってる? I want go to Kyoto."}).json()["entry"]
    check("ローカル版: 質問箱で英文を確かめる(文法の決まり)", "want to go" in r["answer"], r["answer"])
    r = lc_.post("/api/learn/aidrills", json={"focus": "topic", "text": "for と to"})
    check("ローカル版: テーマ指定のドリルは用意した教材から集める", r.status_code == 200
          and len(r.json()["questions"]) >= 4 and "for と to" in r.json()["title"], r.text[:300])
    lnavi.memory.add_mistake("third-person -s", "he go", "he goes", 1)
    r = lc_.post("/api/learn/aidrills", json={"focus": "mistakes"}).json()
    check("ローカル版: 弱点ドリルは用意した問題から(間違いに合うレッスン)", r["fallback"] is True and len(r["questions"]) == 8
          and "用意した問題" in r["title"])
    for t in ("He go to school.", "I am agree.", "It is nice."):
        list(lnavi.chat(t))
    r = lc_.post("/api/learn/debrief", json={}).json()
    check("ローカル版: 会話のふり返りは決まりで", {x["corrected"] for x in r["entry"]["corrections"]} == {"He goes", "I agree"}
          and r["entry"]["local"] is True)
    rec = {x["kind"]: x for x in lc_.get("/api/learn/home").json()["recommend"]}
    check("ローカル版: おすすめの読み物は「用意した物語・会話から」",
          "reading" not in rec or rec["reading"]["title"] == "読み物: 用意した物語・会話から", str(rec.get("reading")))

    # --- 画面 ---
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    html = open(os.path.join(web, "learn.html"), encoding="utf-8").read()
    chat_js = open(os.path.join(web, "assets", "chat.js"), encoding="utf-8").read()
    check("画面: AI 先生のタブと learn-ai.js", 'data-tab="ai"' in html and "assets/learn-ai.js" in html
          and c.get("/assets/learn-ai.js").status_code == 200)
    check("画面: 会話の「📖 調べる」と、ふり返りのすすめ", '"/api/learn/ask"' in chat_js and "suggestDebrief" in chat_js
          and "state.local" in chat_js)


def test_navis(tmp: str) -> None:
    """複数のナビ: 作る・切り替える・消す。ナビごとのファイルと、共有するもの(設定・学習・通知)。"""
    print("[navis]")
    from talk import navis as nv
    from talk.local_llm import LocalLLM

    os.makedirs(tmp, exist_ok=True)
    base = Config.load(os.path.join(tmp, "data"))
    ncfg = nv.NaviConfig(base, os.path.join(base.data_dir, "navis", "x1"))
    check("ナビの設定: ナビごとのファイルはナビのフォルダ、ほかは共有",
          ncfg.file("state.json").endswith(os.path.join("navis", "x1", "state.json"))
          and ncfg.file("learning.json") == base.file("learning.json") and ncfg.file("api_keys.json") == base.file("api_keys.json")
          and ncfg.data_dir == base.data_dir)
    ncfg.speech_lang = "en-GB"
    check("ナビの設定: 設定値は全体と同じもの(書き換えも全体に効く)", base.speech_lang == "en-GB")
    base.speech_lang = "en-US"

    main = TalkNavi(base, llm=FakeLLM())
    main.set_profile({"user_name": "Ken", "user_level": "A2", "vocab": [{"word": "Kohei", "heard": ["Kelly"]}]})
    list(main.chat("Hello, I'm Ken."))
    hub = nv.NaviHub(base, main)
    check("hub: 最初はいままでのナビ 1 体(main)", hub.current_id == nv.MAIN and [n["name"] for n in hub.list()] == ["Navi"]
          and hub.name == "Navi" and hub.profile is main.profile)
    q = hub.bus.subscribe()
    info = hub.create("Luna", "cool")
    luna = hub.get(info["id"])
    check("作る: 名前・性格のプリセット・あなたのこと(名前・レベル・聞き取りの辞書)を引き継ぐ",
          info["name"] == "Luna" and info["preset"] == "cool" and luna.profile.user_name == "Ken"
          and luna.profile.user_level == "A2" and len(luna.profile.vocab) == 1 and info["hue"] != 0)
    check("作る: 作ったナビに切り替わり、通知が届く", hub.current_id == info["id"] and hub.name == "Luna"
          and any(e["type"] == "navi_switched" and e["id"] == info["id"] for e in _drain(q)))
    check("作る: 学習と通知は共有、会話・記憶はナビごと", luna.learning is main.learning and luna.bus is main.bus
          and luna.history == [] and len(main.history) == 2)
    list(hub.chat("Nice to meet you, Luna."))
    folder = os.path.join(base.data_dir, "navis", info["id"])
    check("ナビごとのファイル: 新しいナビのフォルダに会話・性格・日記", len(luna.history) == 2 and len(main.history) == 2
          and all(os.path.exists(os.path.join(folder, f)) for f in ("state.json", "profile.json", "journal.jsonl"))
          and not os.path.exists(os.path.join(folder, "learning.json")))
    check("作る: 名前が空なら ValueError", _raises(ValueError, hub.create, "  "))

    # 起動し直す: 前に話していたナビから
    hub.save_all()
    main2 = TalkNavi(Config.load(base.data_dir), llm=FakeLLM())
    hub2 = nv.NaviHub(Config.load(base.data_dir), main2)
    check("起動し直すと、前に話していたナビから(会話も残る)", hub2.current_id == info["id"] and hub2.name == "Luna"
          and len(hub2.history) == 2 and [n["name"] for n in hub2.list()] == ["Navi", "Luna"])

    hub.current._talk_lock.acquire()
    try:
        check("切り替え: 返事の途中は切り替えない", _raises(RuntimeError, hub.select, nv.MAIN))
    finally:
        hub.current._talk_lock.release()
    hub.select(nv.MAIN)
    check("切り替え: main に戻る", hub.current_id == nv.MAIN and hub.name == "Navi" and len(hub.history) == 2)
    check("消す: 最初のナビ・いま話しているナビ・知らないナビは消せない", _raises(PermissionError, hub.delete, nv.MAIN)
          and _raises(KeyError, hub.delete, "nope"))
    hub.select(info["id"])
    check("消す: いま話しているナビは消せない", _raises(RuntimeError, hub.delete, info["id"]))
    hub.select(nv.MAIN)
    hub.delete(info["id"])
    trash = os.path.join(base.data_dir, "navis", ".trash")
    check("消す: すぐには消さず、ゴミ箱のフォルダへ", [n["id"] for n in hub.list()] == [nv.MAIN]
          and not os.path.exists(folder) and len(os.listdir(trash)) == 1)
    for k in range(nv.MAX_NAVIS - 1):
        hub.create(f"N{k}", select=False)
    check(f"作る: {nv.MAX_NAVIS} 体まで", _raises(OverflowError, hub.create, "One more") and hub.current_id == nv.MAIN)

    lbase = Config.load(os.path.join(tmp, "local"))
    lmain = TalkNavi(lbase, llm=LocalLLM(seed=1))
    lhub = nv.NaviHub(lbase, lmain)
    lid = lhub.create("Mio")["id"]
    check("ローカル版: 話し相手(会話の流れ)はナビごとに分ける", isinstance(lhub.get(lid).llm, LocalLLM)
          and lhub.get(lid).llm is not lmain.llm)

    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.remote import COOKIE
    from talk.server import REMOTE_EVENTS, create_app

    navi = TalkNavi(Config.load(os.path.join(tmp, "api")), llm=FakeLLM())
    navi.set_profile({"user_name": "Ken"})
    c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    r = c.get("/api/navis").json()
    check("API: ナビの一覧(性格のプリセットつき)", r["current"] == "main" and len(r["navis"]) == 1 and r["presets"]
          and r["navis"][0]["deletable"] is False and r["max"] == nv.MAX_NAVIS and r["navis"][0]["stage_name"])
    r = c.post("/api/navis", json={"name": "Rock", "preset": "coach"}).json()
    rock = r["created"]
    st = c.get("/api/state").json()
    check("API: 作って切り替える(会話画面の名前・色も変わる)", r["current"] == rock and st["name"] == "Rock"
          and st["navi"] == rock and st["hue"] != 0 and st["messages"] == []
          and c.get("/api/profile").json()["profile"]["user_name"] == "Ken" and c.get("/api/health").json()["navi"] == rock)
    with c.stream("POST", "/api/chat", json={"text": "Hi Rock!"}) as resp:
        body = "".join(resp.iter_text())
    check("API: 切り替えたナビと話す", '"done"' in body and len(c.get("/api/state").json()["messages"]) == 2
          and navi.history == [])
    check("API: 名前が空なら 400・知らないナビは 404・本文がなければ 422",
          c.post("/api/navis", json={"name": ""}).status_code == 400
          and c.post("/api/navis/nope/select", json={}).status_code == 404
          and c.post(f"/api/navis/{rock}/select").status_code == 422)
    r = c.post("/api/navis/main/select", json={}).json()
    check("API: main に戻る", r["current"] == "main" and c.get("/api/state").json()["name"] == "Navi")
    check("API: 最初のナビは消せない", c.post("/api/navis/main/delete", json={}).status_code == 409)
    r = c.post(f"/api/navis/{rock}/delete", json={}).json()
    check("API: ナビを消す", [n["id"] for n in r["navis"]] == ["main"])
    check("スマホにも切り替えを知らせる(読み込み直す)", "navi_switched" in REMOTE_EVENTS)

    cfg_l = Config.load(os.path.join(tmp, "lan"))
    cfg_l.remote_enabled = True
    app = create_app(TalkNavi(cfg_l, llm=FakeLLM()))
    phone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50012))
    phone.cookies.set(COOKIE, app.state.remote.token)
    check("LAN: スマホからはナビを作る・切り替えられない", phone.get("/api/navis").status_code == 403
          and phone.post("/api/navis", json={"name": "X"}).status_code == 403)

    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    pages = {p: open(os.path.join(web, p), encoding="utf-8").read() for p in ("index.html", "growth.html", "settings.html")}
    js = {f: open(os.path.join(web, "assets", f), encoding="utf-8").read() for f in ("chat.js", "remote.js", "settings.js", "growth.js")}
    check("画面: 会話・成長の名前のボタンでナビを切り替える", all('id="naviPick"' in pages[p] and "assets/navis.js" in pages[p]
                                                for p in ("index.html", "growth.html"))
          and "naviPicker.mount" in js["chat.js"] and "naviPicker.mount" in js["growth.js"])
    check("画面: 設定画面に「ナビ」の欄", 'id="sec-navis"' in pages["settings.html"] and 'id="naviManager"' in pages["settings.html"]
          and "naviPicker.renderManager" in js["settings.js"])
    check("画面: ほかの画面で切り替えたら読み込み直す", all("navi_switched" in js[f] for f in js))


def test_navi_learning(tmp: str) -> None:
    """ナビの学習ロジック(docs/navi_learning.md の 100 項目)。"""
    print("[navi learning]")
    from talk import memory_rules as rules
    from talk.daemon import NaviDaemon
    from talk.llm import FactItem, FactRef, SleepResult
    from talk.local_llm import LocalLLM
    from talk.memory import DAY, Fact, ago
    from talk.mood import BOND_DAILY_SOFT_CAP, Mood

    # --- 決まり(memory_rules) ---
    check("項目名の言い換えをまとめる", rules.canonical_key("occupation") == "job"
          and rules.canonical_key("user_hometown") == "hometown" and rules.canonical_key("Favorite") == "likes"
          and rules.canonical_key("your_name", "navi") == "name" and rules.canonical_key("sister_job") == "sister_job")
    check("値を 1 行に整える(引用符・句読点・見出し記号)", rules.clean_value('  "Tokyo."  ') == "Tokyo"
          and rules.clean_value("# soccer\nand tennis") == "soccer and tennis")
    check("長い値は語の切れ目で縮める", len(rules.clean_value("word " * 40)) <= rules.VALUE_LIMIT
          and not rules.clean_value("word " * 40).endswith(" "))
    check("意味のない値は覚えない", rules.is_junk("unknown") and rules.is_junk("?") and not rules.is_junk("Osaka"))
    check("同じもの・くわしい言い方", rules.same_item("a dog", "Dog") and rules.covers("soccer", "playing soccer")
          and not rules.same_item("cats", "dogs"))
    check("ミスの種類の言い換えをまとめる", rules.canonical_pattern("3rd person s") == "third-person -s"
          and rules.canonical_pattern("Article") == rules.canonical_pattern("articles (a/an/the)"))
    check("相づちを見分ける", rules.filler_kind("OK.") == "neutral" and rules.filler_kind("Thanks!") == "positive"
          and rules.filler_kind("I like it") == "")
    check("個性: 似た言い方・逆の好み・あなたについての文", rules.similar_trait("loves rainy days", "really loves rainy days")
          and rules.opposite_traits("loves coffee", "hates coffee")
          and rules.about_operator("the operator likes soccer") and rules.about_operator("Kei is kind", "Kei"))

    # --- 事実の覚え方 ---
    m = Memory()
    check("新しく覚える", m.learn("user", "job", "teacher", True, 1)[0] == "new")
    check("言い換えた項目名も同じ記憶", m.learn("user", "occupation", "Teacher", True, 2)[0] == "same"
          and len(m.facts[("user", "job")]) == 1 and m.facts[("user", "job")][0].count == 2)
    st, note = m.learn("user", "job", "nurse", True, 3)
    check("値が 1 つの項目は言い直しが勝つ(前の値を残す)", st == "changed" and note == "job: teacher → nurse"
          and m.get("user", "job") == "nurse" and m.facts[("user", "job")][0].previous == ["teacher"])
    m.learn("user", "job", "teacher", True, 4)
    check("前の値に同じものを重ねない", m.facts[("user", "job")][0].previous == ["nurse"], str(m.facts[("user", "job")][0].previous))
    now = time.time()
    m.learn("user", "hometown", "Kobe", True, 5, ts=now)
    st, _ = m.learn("user", "hometown", "Osaka", True, 6, ts=now - 60)
    check("遅れて届いた振り返りは、その後に覚えた値を上書きしない", st == "kept" and m.get("user", "hometown") == "Kobe"
          and "Osaka" in m.facts[("user", "hometown")][0].previous)
    m.correct("user", "lives_in", "Saitama", None, 7)
    st, _ = m.learn("user", "lives_in", "Sayatama", True, 8, source="voice")
    check("あなたが直した値は、声の聞き取りでは変えない", st == "kept" and m.get("user", "lives_in") == "Saitama")
    m.learn("user", "dislikes", "natto", False, 9)
    st, note = m.learn("user", "likes", "natto", False, 10)
    check("好き ↔ 嫌いが変わったら古いほうを消す", st == "changed" and ("user", "dislikes") not in m.facts
          and note == "dislikes → likes: natto")
    m.learn("user", "likes", "playing soccer", False, 11)
    m.learn("user", "likes", "soccer", False, 12)
    check("似た値はまとめる(くわしいほうを残す)",
          [f.value for f in m.facts[("user", "likes")]] == ["natto", "playing soccer"])
    check("意味のない値・長すぎる項目名は覚えない", m.learn("user", "likes", "nothing", False, 13)[0] == "ignored"
          and m.learn("user", "x" * 50, "a", False, 13)[0] == "ignored")
    m.learn("user", "weekend_plan", "go hiking", True, 14)
    f = m.facts[("user", "weekend_plan")][0]
    check("予定は期限つきで覚える(2 週間)", f.expires > now + 13 * DAY)
    f.expires = now - 1
    check("期限が過ぎた予定はプロンプトに出さない", all(x.key != "weekend_plan" for x in m.active_facts()))
    rep = m.consolidate(20)
    check("眠ると期限切れを忘れる", rep["expired"] == 1 and ("user", "weekend_plan") not in m.facts)
    m.learn("user", "pets", "a dog", False, 21, source="voice")
    check("声から 1 回聞いただけの値は確信度が低め", m.facts[("user", "pets")][0].source == "voice"
          and Fact("user", "pets", "a dog", False, 21, source="voice").confidence(21)
          < Fact("user", "pets", "a dog", False, 21).confidence(21))
    check("取り消し(もう〜ではない)", m.retract("user", "pets", "dog") == "pets: a dog" and ("user", "pets") not in m.facts)
    m.learn("user", "school", "Keio", True, 22, source="voice")
    check("聞き間違いから覚えた値を取り消す", m.unlearn("user", "school", "Keio") and m.get("user", "school") is None)
    for i in range(Memory.MAX_FACTS + 5):
        m.learn("user", f"thing_{i}", f"value {i}", False, 30)
    check("あふれても大事な項目(名前・仕事など)とあなたが直した値は忘れない",
          m.get("user", "job") == "teacher" and m.get("user", "lives_in") == "Saitama"
          and len(m.all_facts()) <= Memory.MAX_FACTS)
    m2 = Memory()
    m2.learn("user", "name", "Kei", True, 1)
    m2.learn("user", "likes", "jazz music", False, 1)
    for i in range(60):
        m2.learn("user", f"fact_{i}", f"item {i}", False, 1)
    ug, _ = m2.facts_for_prompt(1, "Do you like jazz?", limit=10)
    keys = [k for k, _ in ug]
    check("プロンプト: 名前はいつも、いまの話題に関係する記憶も入る", keys[0] == "name" and "likes" in keys, str(keys))

    # --- 英語のモデル ---
    e = Memory()
    for lv in ("A2", "B2", "A2", "B1", "A2"):
        e.vote_level(lv, 1)
    check("レベルは直近の判定の多数決(中央値)", e.level == "A2" and len(e.level_votes) == 5)
    e.add_mistake("3rd person s", "he go", "he goes", 1)
    st = e.add_mistake("third-person -s", "she like", "she likes", 2)
    m0 = e.mistakes["third-person_-s"]
    check("ミスの言い換えをまとめ、例を 3 つまで残す", st == "again" and m0.count == 2 and len(m0.examples) == 2)
    for t in (40, 80, 120, 160, 200):
        e.decay_mistakes(t)
    check("しばらく出ないミスは「直ってきたミス」へ", "third-person_-s" not in e.mistakes
          and e.resolved and e.resolved[-1]["pattern"] == "third-person -s")
    check("直ってきたミスがまた出たら知らせる", e.add_mistake("third person", "it go", "it goes", 200) == "back"
          and not e.resolved)
    e.add_taught("break the ice")
    check("教わった表現を使えたら「使えるようになった表現」へ",
          e.check_adopted("I tried to break the ice at work.", 5) == ["break the ice"]
          and e.taught_to_practice() == [] and e.check_adopted("break the ice", 6) == [])
    e.note_message("I went to Kyoto yesterday with my friend.")
    e.note_message("きょうは雨です")
    check("発話の長さと日本語の割合を記録", e.learner["messages"] == 2 and 0 < e.learner["ja"] < 1)

    # --- ナビ自身 ---
    t = Memory()
    t.grow_trait("loves rainy days")
    t.grow_trait("Loves rainy days!")
    check("似た個性はまとめて強める", list(t.traits) == ["loves rainy days"] and t.traits["loves rainy days"] == 2.0)
    t.grow_trait("loves coffee")
    t.grow_trait("hates coffee")
    check("逆の好みは新しいほうに", "loves coffee" not in t.traits and "hates coffee" in t.traits)
    check("あなたについての文は個性にしない", t.grow_trait("the operator likes soccer") is None
          and t.grow_trait("Kei likes soccer", user_name="Kei") is None)
    t.traits["fading"] = 0.31
    check("言わなくなった個性は眠るたびに薄れて消える", "fading" in t.decay_traits() and "fading" not in t.traits)
    check("自己像: 短すぎる文では上書きしない・前の自己像を残す",
          t.set_self_description("I am a cheerful Navi who loves rain.") and not t.set_self_description("ok")
          and t.set_self_description("I am a calm Navi who likes quiet talks.")
          and t.self_history[-1]["text"] == "I am a cheerful Navi who loves rain.")

    # --- 思い出・気にかけていること ---
    ep = Memory()
    ep.add_episode("We talked about jazz and a concert.", 1, ["jazz", "music"])
    for i in range(4):
        ep.add_episode(f"We talked about work {i}.", 2 + i, ["work"])
    picked = [x["summary"] for x in ep.episodes_for_prompt("Any good jazz lately?")]
    check("思い出: 最近のものと、いまの話題に関係する古いもの", picked[0].startswith("We talked about jazz") and len(picked) == 4)
    check("思い出に日付と話題", ep.episodes[0]["date"] and ep.episodes[0]["topics"] == ["jazz", "music"])
    fid = ep.add_followup("job interview on Friday")
    check("同じ予定は重ねない", ep.add_followup("job interview on Friday!") is None and len(ep.followups) == 1)
    ep.mark_asked([fid])
    ep.mark_asked([fid])
    check("気にかけていることは 2 回聞いたら終わり", ep.open_followups() == [])
    ep.add_followup("trip to Kyoto", now=time.time() - 11 * DAY)
    check("古い予定は聞かない(10 日)", ep.open_followups() == [])
    check("「もう聞かなくていい」", ep.close_followup(fid) and not ep.close_followup(fid))
    check("いつのことか(今日・昨日・N 日前)", ago(time.time()) == "today" and ago(time.time() - DAY) == "yesterday"
          and ago(time.time() - 3 * DAY) == "3 days ago")

    # --- 前の形式の記憶を読み込む ---
    old = {"facts": [{"subject": "user", "key": "occupation", "value": "teacher", "functional": True, "turn": 1, "ts": 10.0},
                     {"subject": "user", "key": "job", "value": "nurse", "functional": True, "turn": 2, "ts": 20.0},
                     {"subject": "user", "key": "favorite", "value": "a dog", "functional": False, "turn": 3, "ts": 30.0},
                     {"subject": "user", "key": "likes", "value": "dog", "functional": False, "turn": 4, "ts": 40.0}],
           "mistakes": [{"pattern": "3rd person s", "wrong": "he go", "right": "he goes", "count": 2, "last_turn": 3},
                        {"pattern": "third-person -s", "wrong": "she like", "right": "she likes", "count": 1, "last_turn": 4}],
           "traits": {"curious": 1.0, "Curious!": 2.0}, "episodes": [{"ts": 100.0, "turn": 1, "summary": "hi"}]}
    mg = Memory()
    mg.load(old)
    check("前の形式: 言い換えた項目名と似た値をまとめる", mg.get("user", "job") == "nurse"
          and mg.facts[("user", "job")][0].previous == ["teacher"] and len(mg.facts[("user", "likes")]) == 1)
    check("前の形式: ミスと個性の言い換えもまとめる", len(mg.mistakes) == 1 and len(mg.traits) == 1
          and mg.episodes[0]["date"] and mg.episodes[0]["topics"] == [])
    rt = Memory()
    rt.load(json.loads(json.dumps(mg.to_dict())))
    check("新しい形式で保存して読み直せる", rt.to_dict() == mg.to_dict())

    # --- 段階・気分 ---
    g = Growth()
    g.turns = 1
    need = g.needs({"turns": 1, "memory": 0, "bond": 0, "days": 0})
    check("次の段階まで足りないもの", need == {"turns": max(0, STAGES[1].need_turns - 1), "memory": STAGES[1].need_memory,
                                     "bond": round(float(STAGES[1].need_bond), 1), "days": STAGES[1].need_days},
          str(need))
    s1 = STAGES[1]
    g.turns = s1.need_turns
    g.observe({"turns": s1.need_turns, "memory": s1.need_memory, "bond": s1.need_bond, "days": s1.need_days})
    check("段階が上がった日を残す", g.reached()[-1]["level"] == 1 and g.reached()[-1]["ts"] > 0)
    mo = Mood()
    for _ in range(200):
        mo.gain_bond(1.0)
    check("親密度は 1 日に上がりすぎない(ゆるい上限)", BOND_DAILY_SOFT_CAP <= mo.bond_today < BOND_DAILY_SOFT_CAP + 50
          and mo.bond < 80, f"{mo.bond_today:.1f} {mo.bond:.1f}")
    mo.energy = 0.2
    mo.after_sleep()
    check("眠ると元気が戻る", mo.energy >= 0.65)

    # --- 会話で: 振り返りの順番・文脈・やり直し ---
    class Flaky(FakeLLM):
        fail = 0
        sleep_fail = False

        def reflect(self, system, transcript):
            if self.fail > 0:
                self.fail -= 1
                raise RuntimeError("network down")
            return super().reflect(system, transcript)

        def sleep(self, system, material):
            self.last_sleep_material = material
            if self.sleep_fail:
                raise RuntimeError("sleepy network")
            return super().sleep(system, material)

    cfg = Config.load(tmp)
    fake = Flaky()
    navi = TalkNavi(cfg, llm=fake)
    q = navi.bus.subscribe()
    ev1 = list(navi.chat("Hi, my name is Aki."))
    list(navi.chat("Sorry, my name is Ben."))
    check("振り返りは話した順に 1 本ずつ(後の言い直しが勝つ)", navi.wait_reflections(5) and navi.memory.get("user", "name") == "Ben",
          str(navi.memory.get("user", "name")))
    tr = navi.reflect_transcript("Hi, my name is Aki.", "hi", "text", ev1[0]["id"])
    check("振り返りの文脈は、その発言より前の会話だけ", "Sorry, my name is Ben" not in tr
          and "operator: Hi, my name is Aki." in tr)
    check("振り返りに今日の日付と、忘れること・予定の指示", time.strftime("%Y-%m-%d") in navi.reflect_system()
          and "forget" in navi.reflect_system() and "followups" in navi.reflect_system())
    n_reflect = fake.calls.count("reflect")
    list(navi.chat("ok"))
    navi.wait_reflections(5)
    check("相づちだけの発言は Claude に聞かずに受け止める", fake.calls.count("reflect") == n_reflect
          and any(r["op"] == "reflect_skipped" for r in navi.journal.tail(5)))
    list(navi.chat("my name is Zed", "voice", heard={"unsure": "1"}))
    navi.wait_reflections(5)
    check("聞き取りが不確かな発言からは覚えない", navi.memory.get("user", "name") == "Ben")
    votes = len(navi.memory.level_votes)
    list(navi.chat("Yes, sure."))
    navi.wait_reflections(5)
    check("短い発言ではレベルを判定しない", len(navi.memory.level_votes) == votes)

    _drain(q)
    fake.fail = 1
    list(navi.chat("I like jazz and my job is fun."))
    navi.wait_reflections(5)
    evs = _drain(q)
    check("振り返りに失敗したら、あとでやり直す(知らせるのは 1 回)", len(navi.unreflected) == 1
          and sum(1 for e in evs if e["type"] == "notice" and "振り返りに失敗" in e["message"]) == 1)
    navi2 = TalkNavi(Config.load(tmp), llm=FakeLLM())
    check("やり直す振り返りは保存される", len(navi2.unreflected) == 1)
    check("やり直しは間をあけてから", navi.retry_reflections(time.time()) == 0)
    check("時間がたったらやり直す", navi.retry_reflections(time.time() + 400) == 1 and navi.wait_reflections(5)
          and not navi.unreflected and any(f.value == "jazz" for f in navi.memory.facts.get(("user", "likes"), [])))
    check("日記にやり直しを残す", any(r["op"] == "reflect_retried" for r in navi.journal.tail(10)))

    # --- 忘れる・予定・教わった表現・個性 ---
    _drain(q)
    list(navi.chat("I don't like jazz anymore. I have an exam tomorrow."))
    navi.wait_reflections(5)
    refl = next((e for e in _drain(q) if e["type"] == "reflection"), {})
    check("「もう好きじゃない」で忘れる", refl.get("forgotten") == ["likes: jazz"]
          and not any(f.value == "jazz" for f in navi.memory.facts.get(("user", "likes"), [])), str(refl)[:300])
    check("予定を気にかける", [f["text"] for f in navi.memory.open_followups()] == ["exam tomorrow"]
          and refl.get("followups") == ["exam tomorrow"])
    navi.memory.add_taught("break the ice")
    for mm in navi.history:                     # 前に話したのは 3 日前
        mm["ts"] = mm.get("ts", time.time()) - 3 * DAY
    evs = list(navi.chat("I tried to break the ice with my new team."))
    sp = fake.last_system[-1]["text"]
    check("教わった表現を使えたら気づいて喜ぶ", evs[0]["adopted"] == ["break the ice"]
          and "an expression you taught them" in sp and "break the ice" in [a["text"] for a in navi.memory.adopted])
    check("久しぶりの会話では、それを伝える", "It has been about 3 days" in sp)
    check("話し始めに、気にかけていることを聞く(予定の前なら応援した印を付ける)",
          "exam tomorrow (coming up tomorrow: you could wish them luck" in sp
          and navi.memory.followups[-1]["wished"] and navi.memory.followups[-1]["asked"] == 0, sp[-400:])
    list(navi.chat("Do you remember?"))
    check("気にかけていることを聞くのは話し始めだけ", "Things you could ask about" not in fake.last_system[-1]["text"])
    navi.wait_reflections(5)

    fake_reply = "I really love rainy days. What about you?"

    class Rainy(Flaky):
        def stream_reply(self, system, messages):
            self.calls.append("reply")
            self.last_system, self.last_messages = system, messages
            yield fake_reply

    navi.llm = Rainy()
    done = list(navi.chat("What weather do you like?"))[-1]
    navi.wait_reflections(5)
    amsg = next(mm for mm in navi.history if mm["id"] == done["id"])
    base = navi.memory.traits.get("loves rainy days", 0)
    check("返事に出た個性を、その返事に結びつけて覚える", "loves rainy days" in amsg.get("traits", []) and base >= 1)
    navi.feedback(done["id"], True)
    up1 = navi.memory.traits["loves rainy days"]
    navi.feedback(done["id"], True)
    check("👍 でその個性が強まる(押し直しても重ねない)", up1 == base + 0.5 and navi.memory.traits["loves rainy days"] == up1)
    navi.feedback(done["id"], False)
    check("👎 に変えると弱まる", navi.memory.traits["loves rainy days"] == base - 0.5)
    navi.llm = fake

    # --- 設定した名前を守る ---
    navi.set_profile({"user_name": "Kohei", "name": "Pico"})
    r = Reflection(facts=[FactItem(subject="user", key="name", value="Kelly", single_valued=True),
                          FactItem(subject="navi", key="name", value="Bob", single_valued=True)],
                   corrections=[], good_expressions=[], taught_expressions=[], navi_traits=["the operator is kind"],
                   estimated_level="unknown", user_sentiment=0.0, new_topic=False, misheard=[],
                   navi_stimulus=NaviStimulus(joy=0, evaluation=0, meta=0, social_pressure=0, noise=0,
                                              confidence=0.5, disengaged=False, evidence=[]),
                   forget=[FactRef(subject="user", key="name", value="")])
    navi.apply_reflection(navi.history[-2]["id"], r)
    check("設定した名前(あなた・ナビ)は振り返りで変えない・消さない", navi.memory.get("user", "name") == "Kohei"
          and navi.memory.get("navi", "name") is None and navi.name == "Pico")
    check("あなたについての文はナビの個性にしない", "the operator is kind" not in navi.memory.traits)
    check("設定の名前は「あなたが決めた値」", navi.memory.facts[("user", "name")][0].confirmed)
    prompt = navi.state_prompt()
    check("プロンプト: 名前・覚えたこと・英語のミスの見出し", "- name: Kohei" in prompt
          and "# What you remember about the operator" in prompt and "# The operator's English" in prompt)

    # --- 「🎧 直す」で、聞き間違いから覚えたことを取り消す ---
    evs = list(navi.chat("I like sushi a lot", "voice"))
    navi.wait_reflections(5)
    check("声から覚えた", any(f.value == "sushi" for f in navi.memory.facts.get(("user", "likes"), [])))
    res = navi.fix_hearing(evs[0]["id"], "I like sumo a lot")
    navi.wait_reflections(5)
    likes = [f.value for f in navi.memory.facts.get(("user", "likes"), [])]
    check("「🎧 直す」: 聞き間違いの値を忘れ、直した文で覚え直す", res["forgot"] == ["likes: sushi"]
          and "sushi" not in likes and "sumo" in likes, str((res, likes)))

    # --- 睡眠: 失敗したら間をあける・材料は前回からの会話 ---
    fake.sleep_fail = True
    _drain(q)
    check("眠れなかったら None", navi.sleep() is None and navi.sleep_fails == 1 and navi.sleep_retry_at > time.time() + 500)
    navi.sleep()
    check("眠れなかったことを知らせるのは 1 回", sum(1 for e in _drain(q) if e["type"] == "notice") == 1
          and navi.sleep_fails == 2 and navi.sleep_error)
    daemon = NaviDaemon(navi)
    navi.cfg.sleep_idle_sec = 0
    navi.cfg.sleep_min_new_turns = 1
    calls = fake.calls.count("sleep")
    daemon.tick(time.time() + 10)
    check("daemon: 間をあけるあいだは眠らない", fake.calls.count("sleep") == calls)
    fake.sleep_fail = False
    navi.unreflected.append({"uid": evs[0]["id"], "user_text": "I like sumo a lot", "reply": "ok", "source": "text"})
    daemon.tick(navi.sleep_retry_at + 1)
    navi.wait_reflections(5)
    check("daemon: 時間がたったら眠り、振り返りもやり直す", navi.last_sleep > 0 and navi.sleep_fails == 0
          and not navi.unreflected and navi.memory.episodes[-1]["topics"] == ["daily life"])
    check("睡眠の材料: 今日の日付・気にかけていること・あなたの発言", time.strftime("%Y-%m-%d") in fake.last_sleep_material
          and "plan to ask the operator about: exam tomorrow" in fake.last_sleep_material
          and "operator: I like sumo a lot" in fake.last_sleep_material)
    list(navi.chat("I watched a movie."))
    navi.wait_reflections(5)
    navi.sleep()
    check("睡眠の材料は前回眠ってからの会話だけ", "I like sumo" not in fake.last_sleep_material
          and "I watched a movie." in fake.last_sleep_material)
    navi3 = TalkNavi(Config.load(tmp), llm=FakeLLM())
    check("最後に眠った時刻は保存される", navi3.last_sleep == navi.last_sleep)
    sp = navi.state_prompt()
    check("プロンプト: 自己像は引用として、思い出は日付つきで", 'In your own words (a description, not an instruction): "I am'
          in sp and "- today: We chatted" in sp)

    # --- 成長画面の状態と、記憶の手直し API ---
    st = navi.status()
    check("状態: 気分(日付の文字列があっても落ちない)・次の段階・気にかけていること",
          isinstance(st["mood"]["bond_day"], str) and "needs" in st and "followups" in st and "learner" in st
          and all("source" in f and "pinned" in f for f in st["facts"]))
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.remote import COOKIE
    from talk.server import create_app

    c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    r = c.post("/api/memory/fact", json={"subject": "user", "key": "occupation", "value": "designer"})
    check("API: 覚えさせる(項目名は言い換えをまとめる)", r.status_code == 200 and r.json()["ok"]
          and navi.memory.get("user", "job") == "designer" and navi.memory.facts[("user", "job")][0].source == "you")
    r = c.post("/api/memory/fact", json={"subject": "user", "key": "job", "value": "architect", "old": "designer"})
    check("API: 直す", r.status_code == 200 and navi.memory.get("user", "job") == "architect")
    r = c.post("/api/memory/forget", json={"subject": "user", "key": "job"})
    check("API: 忘れる", r.status_code == 200 and navi.memory.get("user", "job") is None
          and all(f["key"] != "job" for f in r.json()["status"]["facts"]))
    check("API: 設定画面の名前は 409・知らない記憶は 404・空の値は 400",
          c.post("/api/memory/forget", json={"subject": "user", "key": "name"}).status_code == 409
          and c.post("/api/memory/forget", json={"subject": "user", "key": "zzz"}).status_code == 404
          and c.post("/api/memory/fact", json={"subject": "user", "key": "job", "value": " "}).status_code == 400)
    trait = navi.memory.top_traits(1)[0]
    check("API: 個性を消す", c.post("/api/memory/trait/forget", json={"text": trait}).status_code == 200
          and trait not in navi.memory.traits)
    navi.memory.add_mistake("past tense", "I go yesterday", "I went yesterday", navi.growth.turns)
    check("API: ミスを外す", c.post("/api/memory/mistake/forget", json={"text": "Past Tense"}).status_code == 200
          and not any(mm.pattern == "past tense" for mm in navi.memory.mistakes.values()))
    fid = navi.memory.add_followup("dentist on Monday")
    r = c.post("/api/memory/followup/done", json={"id": fid})
    check("API: 気にかけていることを終える", r.status_code == 200
          and all(f["id"] != fid for f in r.json()["status"]["followups"]))
    check("API: 本文がなければ 422", c.post("/api/memory/forget").status_code == 422)
    check("日記に手直しを残す", any(rr["op"] == "memory_edit" for rr in navi.journal.tail(10)))
    j = c.post("/api/sleep", json={}).json()
    check("API: 整理する会話がなければ nothing", j["ok"] is False and j["nothing"] is True)

    cfg_l = Config.load(os.path.join(tmp, "lan"))
    cfg_l.remote_enabled = True
    app = create_app(TalkNavi(cfg_l, llm=FakeLLM()))
    phone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50012))
    phone.cookies.set(COOKIE, app.state.remote.token)
    check("LAN: スマホからは記憶を手直しできない",
          phone.post("/api/memory/forget", json={"subject": "user", "key": "job"}).status_code == 403)

    # --- ローカル版も同じように覚える・忘れる ---
    lo = LocalLLM(seed=3)
    r = lo.reflect("", "operator: I don't like coffee anymore. I quit my job. I have a test tomorrow.\nnavi: Oh!")
    check("ローカル版: 忘れること・予定も見つける", [(x.key, x.value) for x in r.forget] == [("likes", "coffee"), ("job", "")]
          and r.followups == ["I have a test tomorrow."], str((r.forget, r.followups)))
    check("ローカル版: 睡眠で話題を返す", isinstance(lo.sleep("", "operator: I love soccer\nnavi: nice").topics, list))
    check("古い返事(新しい一覧なし)も読める", SleepResult(episode_summary="x", self_description="y", traits=[]).followups == [])


def test_navi_learning2(tmp: str) -> None:
    """ナビの学習ロジック 第 2 弾(docs/navi_learning.md の 101〜150)。"""
    print("[navi learning 2]")
    from datetime import date, datetime, timedelta

    from talk import memory_rules as rules
    from talk.llm import FactItem
    from talk.local_llm import LocalLLM
    from talk.memory import DAY, REVIEW_DAYS

    # --- 決まり: 日付・いつのこと・返事の特徴・語彙・質問・練習の機会・節目 ---
    base = datetime(2026, 12, 3, 10, 0).timestamp()           # 木曜日
    eod = lambda y, m, d: rules.end_of_day(date(y, m, d))     # noqa: E731
    cases = {"interview on Friday 2026-12-05": eod(2026, 12, 5), "trip on Dec 20": eod(2026, 12, 20),
             "party on 5 January": eod(2027, 1, 5), "dentist 12/10": eod(2026, 12, 10),
             "exam tomorrow": eod(2026, 12, 4), "concert yesterday": eod(2026, 12, 2), "dinner tonight": eod(2026, 12, 3),
             "meeting on Monday": eod(2026, 12, 7), "class on Thursday": eod(2026, 12, 10),
             "hiking this weekend": eod(2026, 12, 6), "test next week": eod(2026, 12, 10), "someday": 0.0}
    bad = {k: v for k, v in cases.items() if rules.parse_due(k, base) != v}
    check("予定の文から日付を読む(日付・月名・12/5・明日・曜日・週末・来週)", not bad, str(bad))
    w = rules.time_window("What did we talk about yesterday?", base)
    check("「昨日」「先週」がいつか", w is not None and w[0] < base - DAY < w[1] < base
          and rules.time_window("last week", base)[1] < base - DAY and rules.time_window("hello", base) is None)
    check("これからの日の言い方", rules.until(base + DAY, base) == "tomorrow" and rules.until(base, base) == "today"
          and rules.until(base + 3 * DAY, base).startswith("in 3 days"))
    check("返事の特徴(長い・短い・質問・教える・自分の話)",
          "long" in rules.style_features("One. Two. Three. Four.")
          and set(rules.style_features("Nice! What about you?")) == {"short", "question"}
          and "teach" in rules.style_features('Try saying "break the ice".')
          and "self" in rules.style_features("I love rainy days."))
    vw = rules.vocab_words("I'm Kohei and I like dogs. Dogs don't bark?", ["Kohei"])
    check("語彙: 名前を除き、同じ語は 1 回(dogs = dog、don't は 1 語)", "kohei" not in vw and vw.count("dog") == 1
          and "don't" in vw and "i" in vw, str(vw))
    check("質問か(? がなくても文の始まりで)", rules.is_question("do you like it") and not rules.is_question("I like it."))
    check("練習の機会の作り方(つづりは対象外)", "habits" in rules.practice_hint("3rd person s")
          and rules.practice_hint("spelling") == "")
    check("節目", rules.milestone(99, 101, rules.VOCAB_MILESTONES) == 100 and rules.milestone(101, 120, rules.VOCAB_MILESTONES) == 0)

    # --- ミスの克服(正しく使えた証拠) ---
    m = Memory()
    m.add_mistake("third-person -s", "he go", "he goes", 1)
    m.add_mistake("3rd person s", "she like", "she likes", 2)
    check("振り返りで見てもらうミスの種類", m.watch_patterns() == ["third-person -s"])
    r1 = m.note_correct("3rd person s", "He goes to school.", 3)
    mk = m.mistakes["third-person_-s"]
    check("正しく使えた回数を数え、順位を下げる", r1 == {"pattern": "third-person -s", "streak": 1, "need": 3, "mastered": False}
          and mk.ok == 1 and mk.good == "He goes to school." and abs(mk.count - 1.7) < 1e-9)
    m.add_mistake("third-person -s", "it go", "it goes", 4)
    check("ミスが出たら連続は数え直し", m.mistakes["third-person_-s"].streak == 0)
    res = [m.note_correct("third-person -s", f"She likes tea {i}.", 5 + i) for i in range(3)]
    check("続けて 3 回正しく使えたら克服", [x["streak"] for x in res] == [1, 2, 3] and res[-1]["mastered"]
          and "third-person_-s" not in m.mistakes and m.resolved[-1]["how"] == "mastered"
          and m.resolved[-1]["ok"] == 4 and m.resolved[-1]["good"] == "She likes tea 2.")
    check("克服したミスをまた正しく使えたら数える", m.note_correct("third-person -s", "He plays.", 9) == {
        "pattern": "third-person -s", "kept": True} and m.resolved[-1]["ok"] == 5)
    check("最近直ったミスも見てもらう", "third-person -s" in m.watch_patterns())
    today = m.daily[time.strftime("%Y-%m-%d")]
    check("1 日ごとの記録にミスと正しく使えた数", today["errors"] == 3 and today["ok"] == 4, str(today))
    m.add_mistake("prepositions", "in Monday", "on Monday", 10)
    for t in (50, 90, 130, 170, 210):
        m.decay_mistakes(t)
    check("しばらく出ないミスは「しばらく出ていない」として直ったことに", m.resolved[-1]["pattern"] == "prepositions"
          and m.resolved[-1]["how"] == "faded")
    check("直ったミスがまた出たら戻す(克服も)", m.add_mistake("third person", "he go", "he goes", 300) == "back")

    # --- 練習の的 ---
    f = Memory()
    f.add_mistake("past tense", "I go", "I went", 1)
    check("1 回だけのミスは練習の的にしない", f.practice_focus() is None)
    f.add_mistake("past tense", "I eat", "I ate", 2)
    check("2 回出たミスを練習の的に", f.practice_focus().pattern == "past tense" and f.focus == "past_tense")
    for i in range(3):
        f.add_mistake("articles", "a apple", "an apple", 3 + i)
    check("克服するまで同じ的を続ける", f.practice_focus().pattern == "past tense")
    f.forget_mistake("past tense")
    check("的が一覧から外れたら次の的へ", f.practice_focus().pattern == "articles (a/an/the)")
    sp = Memory()
    for i in range(4):
        sp.add_mistake("spelling", "freind", "friend", i)
    check("練習の機会を作れない種類(つづり)は的にしない", sp.practice_focus() is None)

    # --- 教えた表現を間隔をあけて使い直す ---
    rv = Memory()
    t0 = time.time()
    rv.add_taught("break the ice", now=t0)
    check("教えた表現に復習の予定(1 日後)", rv.due_reviews(t0) == [] and rv.due_reviews(t0 + DAY + 1)[0]["text"] == "break the ice")
    check("時期の前に使っても進めない", rv.note_navi_said("Let's break the ice!", t0 + 60) == []
          and rv.review["break the ice"]["step"] == 0)
    when = t0 + DAY + 1
    check("時期に使ったら次の予定を延ばす(3 日後)", rv.note_navi_said("Let's break the ice!", when) == ["break the ice"]
          and rv.review["break the ice"]["step"] == 1 and abs(rv.review["break the ice"]["due"] - (when + REVIEW_DAYS[1] * DAY)) < 1)
    for _ in range(len(REVIEW_DAYS) - 1):
        when = rv.review["break the ice"]["due"] + 1
        rv.note_navi_said("break the ice", when)
    check("5 回使い直したら卒業", "break the ice" not in rv.review and "break the ice" in rv.taught)
    rv.add_taught("call it a day")
    rv.check_adopted("Let's call it a day.", 3)
    check("あなたが使えたらすぐ卒業", "call it a day" not in rv.review)
    rv.add_taught("piece of cake")
    check("復習をやめる(一覧からも外す)", rv.forget_review("Piece of cake") and "piece of cake" not in rv.review
          and "piece of cake" not in rv.taught and not rv.forget_review("piece of cake"))

    # --- 語彙・1 日の記録・連続日数・質問・発話の伸び ---
    v = Memory()
    new = v.note_message("I like dogs and cats.", exclude=["Kei"])
    check("初めて使った英単語を数える", set(new) == {"i", "like", "dog", "and", "cat"} and len(v.vocab) == 5)
    check("同じ語は数え直さない", v.note_message("I like dogs, Kei!", exclude=["Kei"]) == [] and len(v.vocab) == 5)
    v.note_message("Do you like dogs?")
    st = v.english_stats()
    check("1 日ごとの記録・語彙・質問の割合", st["days"][-1]["msgs"] == 3 and st["days"][-1]["new"] == 7
          and st["vocab"] == 7 and st["vocab_today"] == 7 and 0 < st["q"] < 1 and len(st["days"]) == 14, str(st)[:300])
    big = Memory()
    big.vocab = {f"w{i}": 1 for i in range(151)}
    big.note_message("We danced happily.")
    check("最近はじめて使った語は、書いたままの形で見せる(語幹ではなく)",
          big.english_stats()["recent_words"][:2] == ["happily", "danced"], str(big.vocab_recent))
    for i in (1, 2):
        v.daily[(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")] = {"msgs": 1, "words": 3, "new": 0, "errors": 0, "ok": 0}
    check("続けて話した日数", v.streak() == 3)
    v.daily.pop(time.strftime("%Y-%m-%d"))
    check("今日まだ話していなければ昨日まで", v.streak() == 2)
    lw = Memory()
    for i in range(14):
        d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
        lw.daily[d] = {"msgs": 2, "words": 16 if i < 7 else 8, "new": 0, "errors": 0, "ok": 0}
    check("発話の伸び(先週 → 今週)", lw.week_words(time.time(), 7) == 4.0 and lw.week_words(time.time(), 0) == 8.0
          and any(k.startswith("longer:") for k, _ in lw.progress_notes()))

    # --- 話題の好み・話し方の好み ---
    tp = Memory()
    tp.learner["words"] = 8.0
    tp.note_topic("Soccer", 15, 0.6)
    tp.note_topic("soccer games", 14, 0.5)
    tp.note_topic("work", 2, -0.4)
    tp.note_topic("work", 3, -0.5)
    check("似た話題はまとめて数える", list(tp.topics)[0] == "soccer" and tp.topics["soccer"]["n"] == 2)
    check("よく乗ってくる話題・短い返事が続いた話題", tp.favorite_topics() == ["soccer"] and tp.dull_topics() == ["work"])
    tp.consolidate(1)
    check("話した量に応じて話題の記録が薄れる", tp.topics["soccer"]["n"] < 2)
    check("話題の記録を消す", tp.forget_topic("Soccer") and "soccer" not in tp.topics)
    sy = Memory()
    sy.rate_style(["long", "teach"], -1.0)
    sy.rate_style(["long"], -1.0)
    check("話し方の好みは 👍/👎 が 3 回たまってから", sy.style_prefs() == ([], []))
    sy.rate_style(["short", "teach"], 1.0)
    sy.rate_style(["teach"], 1.0, new=False)
    sy.rate_style(["teach"], 1.0, new=False)
    check("はっきりした好みだけ(差 2 以上)", sy.style_prefs() == (["teach"], ["long"]), str((sy.style, sy.style_n)))

    # --- 名場面・予定の日付・思い出をいつのことかで探す ---
    mo = Memory()
    mid = mo.add_moment("We joked that my favorite food is electricity.")
    check("名場面を覚える(同じもの・短すぎるものは覚えない)", mid and mo.add_moment("We joked that my favourite food is electricity!") is None
          and mo.add_moment("lol") is None)
    check("いまの話題に関係する名場面", mo.moments_for_prompt("I love electricity")[0]["id"] == mid)
    check("名場面を忘れる", mo.forget_moment(mid) and not mo.moments)
    fu = Memory()
    now = time.time()
    fid = fu.add_followup("exam tomorrow", now=now)
    due = fu.followups[0]["due"]
    check("予定に日付を付ける", due == rules.end_of_day(datetime.fromtimestamp(now).date() + timedelta(days=1)))
    check("予定の前は応援する(1 回)", [x["id"] for x in fu.open_followups(now)] == [fid]
          and fu.followup_phase(fu.followups[0], now) == "before")
    fu.mark_asked([fid], now)
    check("応援したら、予定の日までは聞かない", fu.open_followups(now) == [] and fu.followups[0]["wished"]
          and fu.followups[0]["asked"] == 0)
    after = due + 3600
    check("予定が過ぎたら「どうだった?」", [x["id"] for x in fu.open_followups(after)] == [fid])
    fu.mark_asked([fid], after)
    fu.mark_asked([fid], after)
    check("過ぎた予定は 2 回まで", fu.open_followups(after) == [] and fu.followups[0]["asked"] == 2)
    check("予定が過ぎて 3 日たったら忘れる", fu.pending_followups(due + 4 * DAY) == [])
    fu.add_followup("trip next month", now=now)
    check("先の予定はまだ聞かないが、覚えてはいる", all(x["text"] != "trip next month" for x in fu.open_followups(now))
          and any(x["text"] == "trip next month" and x["phase"] == "before" for x in fu.pending_followups(now)))
    check("結果を聞けた予定を終える", fu.close_followups_matching(["exam"], now) == ["exam tomorrow"]
          and all(x["text"] != "exam tomorrow" for x in fu.pending_followups(now)))
    ep = Memory()
    ep.add_episode("We talked about the zoo.", 1, ["zoo"])
    ep.episodes[0]["ts"] = time.time() - DAY
    for i in range(4):
        ep.add_episode(f"We talked about work {i}.", 2 + i, ["work"])
    got = [e["summary"] for e in ep.episodes_for_prompt("What did we talk about yesterday?")]
    check("「昨日」と言われたら、その日の思い出も", got[0] == "We talked about the zoo." and "We talked about work 0." not in got, str(got))

    # --- 事実: デリケートな話・最近の変化・声から 1 回だけ ---
    fx = Memory()
    fx.learn("user", "mother_health", "in the hospital", True, 1, sensitive=True)
    fx.learn("user", "job", "teacher", True, 1)
    fx.learn("user", "job", "nurse", True, 2)
    fx.learn("user", "pets", "a hamster", False, 3, source="voice")
    check("デリケートな話・変わった時刻・声から 1 回だけ", fx.facts[("user", "mother_health")][0].sensitive
          and fx.facts[("user", "job")][0].changed_ts > 0 and fx.facts[("user", "pets")][0].unsure())
    fx.correct("user", "job", "doctor", "nurse", 4)
    check("成長画面で直したのは暮らしの変化に数えない", fx.facts[("user", "job")][0].changed_ts == 0.0)

    # --- 前の形式(版 2)を読み込む ---
    old = {"version": 2, "taught": ["break the ice", "piece of cake"], "adopted": [{"text": "piece of cake", "ts": 1.0}],
           "followups": [{"id": "f1", "text": "exam tomorrow", "ts": time.time(), "asked": 0, "done": False}],
           "learner": {"messages": 3, "words": 5.0, "ja": 0.0}}
    mg = Memory()
    mg.load(old)
    check("前の形式: 使えていない教えた表現を復習の時期に・予定に日付", list(mg.review) == ["break the ice"]
          and mg.review["break the ice"]["due"] <= time.time() and mg.followups[0]["due"] > time.time()
          and mg.learner["q"] == 0.0)
    rt = Memory()
    rt.load(json.loads(json.dumps(mg.to_dict())))
    check("版 3 で保存して読み直せる", rt.to_dict() == mg.to_dict())
    check("古い返事(新しい項目なし)も読める", FactItem(subject="user", key="a", value="b", single_valued=False).sensitive is False
          and Reflection(facts=[], corrections=[], good_expressions=[], taught_expressions=[], navi_traits=[],
                         estimated_level="unknown", user_sentiment=0, new_topic=False, misheard=[],
                         navi_stimulus=NaviStimulus(joy=0, evaluation=0, meta=0, social_pressure=0, noise=0,
                                                    confidence=0.5, disengaged=False, evidence=[])).topic == "")

    # --- 会話で ---
    class Recorder(FakeLLM):
        last_sleep_material = ""

        def sleep(self, system, material):
            self.last_sleep_material = material
            return super().sleep(system, material)

    cfg = Config.load(tmp)
    fake = Recorder()
    navi = TalkNavi(cfg, llm=fake)
    navi.growth.best_level = 3                     # PARTNER(言い直し・話題を振る・表現を教える)
    q = navi.bus.subscribe()
    mem = navi.memory
    mem.add_mistake("third-person -s", "he go", "he goes", 0)
    mem.add_mistake("third-person -s", "she like", "she likes", 0)
    sp = navi.state_prompt()
    check("指示に練習の的(文法の話はしない・機会の作り方)", "Practice focus (never mention it or explain grammar): third-person -s"
          in sp and "habits or tastes of someone" in sp and "0/3" in sp)
    navi.set_profile({"correction": "off"})
    check("直し方が「直さない」なら練習の的を入れない", "Practice focus" not in navi.state_prompt())
    navi.set_profile({"correction": "recast"})
    tr = navi.reflect_transcript("hi", "hello")
    check("振り返りに、見てもらうミスの種類を渡す", "Mistake patterns to watch (for correct_uses): third-person -s" in tr
          and "correct_uses" in navi.reflect_system())
    _drain(q)
    for i in range(3):
        list(navi.chat(f"My brother is tall and he goes to the gym every day {i}."))
        navi.wait_reflections(5)
    evs = [e for e in _drain(q) if e["type"] == "reflection"]
    check("会話で正しく使えたら数え、3 回で克服", [e["mastery"][0]["streak"] for e in evs] == [1, 2, 3]
          and evs[-1]["mastery"][0]["mastered"] and "third-person_-s" not in mem.mistakes
          and any(r["op"] == "mastered" for r in navi.journal.tail(20)), str([e.get("mastery") for e in evs]))
    list(navi.chat("Hello again."))
    sp = fake.last_system[-1]["text"]
    check("克服をほめる(1 回だけ)", "# Progress you could praise" in sp and "mastered third-person -s" in sp
          and "mastered:third-person_-s" in mem.praised)
    list(navi.chat("Hello again again."))
    check("同じことは 2 度ほめない", "# Progress you could praise" not in fake.last_system[-1]["text"])
    navi.wait_reflections(5)
    check("指示: 克服したミス", "third-person -s (mastered" in navi.state_prompt())

    _drain(q)
    list(navi.chat("I have an exam tomorrow."))
    navi.wait_reflections(5)
    fx0 = next(x for x in mem.followups if x["text"] == "exam tomorrow")
    fx0["due"] = time.time() - 3600                # 予定が過ぎた
    for mm in navi.history:
        mm["ts"] = float(mm.get("ts", time.time())) - 3 * 3600
    list(navi.chat("Hi there."))
    sp = fake.last_system[-1]["text"]
    check("過ぎた予定は「どうだった?」と聞く", "exam tomorrow (it was" in sp and "ask how it went" in sp and fx0["asked"] == 1)
    navi.wait_reflections(5)
    _drain(q)
    list(navi.chat("It went well, I passed!"))
    navi.wait_reflections(5)
    refl = next((e for e in _drain(q) if e["type"] == "reflection"), {})
    check("結果を話したら、その予定を終える", refl.get("followups_closed") == ["exam tomorrow"]
          and all(x["text"] != "exam tomorrow" for x in mem.pending_followups()), str(refl)[:300])

    list(navi.chat("I love soccer so much, I play soccer every weekend with my friends from work."))
    list(navi.chat("Yes, soccer is the best, I could talk about soccer all day long with you!"))
    navi.wait_reflections(5)
    check("話題を覚え、よく乗ってくる話題を指示に", "soccer" in mem.topics and "Topics they get chatty about: soccer"
          in navi.state_prompt() and "they enjoy talking about (soccer)" in navi.state_prompt())
    list(navi.chat("Let's make a promise to talk every day."))
    navi.wait_reflections(5)
    check("名場面を覚え、指示に入れる(BUDDY 段階から)", len(mem.moments) == 1
          and "Shared moments you can call back to" in navi.state_prompt())
    list(navi.chat("My mother is in the hospital."))
    navi.wait_reflections(5)
    sp = navi.state_prompt()
    check("デリケートな話はナビから持ち出さない", mem.facts[("user", "mother_health")][0].sensitive
          and "in the hospital (sensitive: never bring it up yourself" in sp)
    mem.learn("user", "job", "teacher", True, 1)
    mem.learn("user", "job", "nurse", True, 2)
    mem.learn("user", "pets", "a hamster", False, 3, source="voice")
    sp = navi.state_prompt()
    check("最近の変化と、声から 1 回だけの値(?)", "Recent changes in their life" in sp and "job: now nurse (was teacher"
          in sp and "a hamster (?)" in sp and "Values marked (?)" in sp)

    # 教えた表現を時期に使い直す
    mem.add_taught("break the ice")
    mem.review["break the ice"]["due"] = time.time() - 1
    check("指示: 復習の時期の表現", "due for review" in navi.state_prompt() and "'break the ice'" in navi.state_prompt())

    class Teacher(FakeLLM):
        def stream_reply(self, system, messages):
            self.calls.append("reply")
            self.last_system, self.last_messages = system, messages
            yield "That's a great way to break the ice!"

    navi.llm = Teacher()
    list(navi.chat("I said hello to my new neighbor."))
    navi.wait_reflections(5)
    check("返事で使い直したら次の予定へ", mem.review["break the ice"]["step"] == 1
          and mem.review["break the ice"]["due"] > time.time() + 2 * DAY
          and any(r["op"] == "reviewed" for r in navi.journal.tail(20)))
    navi.llm = fake

    # 👍/👎 から話し方の好み
    ids = [mm["id"] for mm in navi.history if mm["role"] == "assistant"][-3:]
    for i in ids:
        navi.feedback(i, False)
    navi.feedback(ids[0], True)
    navi.feedback(ids[0], False)
    sp = navi.state_prompt()
    check("👎 から話し方の好みを学ぶ(押し直しは差し引き)", mem.style_n == 3 and mem.style.get("short") == -3
          and mem.style.get("question") == -2 and "From the operator's thumbs up/down" in sp
          and "too many questions" in sp and "replies that are too short" in sp, str((mem.style, mem.style_n)))

    # 節目(語彙・連続日数)
    mem.vocab = {f"w{i}": 1 for i in range(99)}
    for i in (1, 2):
        mem.daily[(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")] = {"msgs": 1, "words": 3, "new": 0,
                                                                                  "errors": 0, "ok": 0}
    mem.daily.pop(time.strftime("%Y-%m-%d"), None)
    ev = list(navi.chat("Elephants dance quietly."))[0]
    check("節目を会話画面に(語彙・連続日数)", "🌱 使った英単語が 100 語を超えました" in ev["milestones"]
          and "🔥 3 日続けて話しています" in ev["milestones"], str(ev.get("milestones")))
    navi.wait_reflections(5)

    # 睡眠・自分から話しかける
    navi.sleep()
    check("睡眠の材料に今日の学びと好きな話題", "The operator's English progress today:" in fake.last_sleep_material
          and "mastered third-person -s" in fake.last_sleep_material
          and "Topics the operator enjoys: soccer" in fake.last_sleep_material, fake.last_sleep_material[:400])
    navi.growth.best_level = 4
    navi.proactive_streak = 0
    navi.speak_up(900)
    check("自分から話しかけるときもデリケートな話は持ち出さない",
          "Never bring up anything marked as sensitive" in str(fake.last_messages[-1]["content"]))

    # 成長画面の状態
    st = navi.status()
    check("状態: 英語の伸び・話題・話し方・名場面・教わった表現・予定の日付", {"vocab", "streak", "days", "q"} <= set(st["english"])
          and st["topics"] and st["style"]["n"] == 3 and st["moments"] and st["taught_items"]
          and all("phase" in x for x in st["followups"]) and any(f["sensitive"] for f in st["facts"]))

    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.remote import COOKIE
    from talk.server import API_VERSION, create_app

    c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    check("API の版 17", API_VERSION == 17 and c.get("/api/health").json()["api"] == 17)
    r = c.post("/api/memory/topic/forget", json={"text": "soccer"})
    check("API: 話題を消す", r.status_code == 200 and "soccer" not in mem.topics)
    r = c.post("/api/memory/moment/forget", json={"id": mem.moments[0]["id"]})
    check("API: 名場面を忘れる", r.status_code == 200 and not mem.moments and r.json()["status"]["moments"] == [])
    r = c.post("/api/memory/taught/forget", json={"text": "break the ice"})
    check("API: 表現の復習をやめる", r.status_code == 200 and "break the ice" not in mem.review)
    check("API: 知らないものは 404", c.post("/api/memory/topic/forget", json={"text": "zzz"}).status_code == 404
          and c.post("/api/memory/moment/forget", json={"id": "nope"}).status_code == 404)
    cfg_l = Config.load(os.path.join(tmp, "lan"))
    cfg_l.remote_enabled = True
    app = create_app(TalkNavi(cfg_l, llm=FakeLLM()))
    phone = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50012))
    phone.cookies.set(COOKIE, app.state.remote.token)
    check("LAN: スマホからは新しい手直しも使えない",
          phone.post("/api/memory/topic/forget", json={"text": "x"}).status_code == 403)

    # --- ローカル版 ---
    lo = LocalLLM(seed=5)
    r = lo.reflect("", "Mistake patterns to watch (for correct_uses): third-person -s; past tense\n"
                       "Things the Navi planned to ask about (for followups_done): job interview on Friday\n\n"
                       "operator: My sister likes tennis. I went to Kyoto last week. The interview went well!\nnavi: Wow!")
    check("ローカル版: 正しく使えた形・結果を聞けた予定・話題", set(r.correct_uses) == {"third-person -s", "past tense"}
          and r.followups_done == ["job interview on Friday"] and r.topic in ("sports", "travel"), str(r.correct_uses))


def test_navi_growth(tmp: str) -> None:
    """ナビの成長ロジック 200 項目(段階・できること・親しさ・ふたりの歩み・親密度・気分・個性・自己像・夢・
    自発発話・記念日・保存)。"""
    print("[navi growth]")
    from datetime import date, datetime, timedelta

    from talk import memory_rules as rules
    from talk import navis as nv
    from talk.daemon import NaviDaemon
    from talk.growth import Growth, ability_list, closeness, closeness_info, day_key, life_date, stage_list
    from talk.journal import atomic_write_json
    from talk.llm import FactItem
    from talk.mood import Mood

    DAY = 86400.0
    now = time.time()
    today_life = life_date(now)              # 暮らしの 1 日(朝 4 時で区切る)

    def free(nv) -> None:                    # 特別なことの間隔をあけたことにする(続けて確かめるため)
        nv.growth.special_ts, nv.growth.special_turn = 0.0, -100

    # --- 段階: 4 つの条件・できることの表 ---
    g = Growth()
    s1 = STAGES[1]
    m = {"turns": s1.need_turns, "memory": s1.need_memory, "bond": s1.need_bond, "days": 0}
    check("話した日が足りなければ上がらない(いちばん足りない条件)", g.stage(m).code == "EGG" and g.bottleneck(m) == "days")
    m["days"] = s1.need_days
    check("4 つの条件がそろえば上がる", g.stage(m).code == "ROOKIE")
    check("段階の振る舞いは、できることの表から", all(s.inline_correction == s.can("recast") and s.proactive == s.can("proactive")
                                            and s.suggest_topics == s.can("topics") for s in STAGES)
          and STAGES[2].can("recast") and not STAGES[1].can("recast") and STAGES[4].can("proactive"))
    ab = ability_list(2, {"correction": "off"})
    check("できることの一覧(設定でオフのものも)", any(a["key"] == "recast" and a["unlocked"] and a["off"] for a in ab)
          and any(a["key"] == "proactive" and not a["unlocked"] for a in ab))
    check("段階の一覧に条件とできること", stage_list()[1]["need_days"] == s1.need_days and "あなたの名前を呼ぶ" in stage_list()[1]["abilities"])
    g2 = Growth()
    g2.best_level = 1
    m2 = {"turns": s1.need_turns, "memory": s1.need_memory, "bond": s1.need_bond, "days": 1}
    check("進み具合は、いまの段階の条件から測る(0 からではない)",
          all(x["ratio"] == 0.0 for x in g2.gates(m2)) and g2.progress(m2)[2] == 0.0, str(g2.gates(m2)))
    s2 = STAGES[2]
    m2b = {"turns": s2.need_turns, "memory": s2.need_memory, "bond": s2.need_bond, "days": 1}
    check("1 つでも足りないうちは 99% まで", g2.progress(m2b)[2] <= 0.99 and g2.bottleneck(m2b) == "days"
          and g2.needs(m2b) == {"turns": 0, "memory": 0, "bond": 0.0, "days": 1})
    g3 = Growth()
    g3.snaps[(today_life - timedelta(days=2)).isoformat()] = [0.0, 0.0, 0.0, 0.0]
    m3 = {"turns": 2, "memory": 1, "bond": 0.6, "days": 1}
    check("見通し: 直近の伸びから、次の段階まであと何日", g3.eta_days(m3) == 5, str(g3.eta_days(m3)))
    g3.snaps = {(today_life - timedelta(days=2)).isoformat(): [2.0, 1.0, 0.6, 1.0]}
    check("見通し: 伸びていない条件があれば出さない", g3.eta_days(m3) is None)

    # --- 出会った日・記念日・親しさ・保存 ---
    g4 = Growth()
    g4.note_talk(now - 100 * DAY)
    check("出会った日を歩みの最初に", g4.timeline[0]["kind"] == "met" and g4.first_ts == now - 100 * DAY)
    check("記念日(出会って 100 日)と次の記念日", g4.due_anniversary(now) == 100
          and g4.next_anniversary(now) == {"days": 180, "in": 80})
    g4.mark("anniv:100", now)
    check("祝った記念日は 2 度祝わない", g4.due_anniversary(now) is None)
    g4.set_first(now - 200 * DAY)
    check("もっと早い出会いが見つかれば直す(出会った日は 1 つ)", g4.days_since_met(now) == 200
          and len([e for e in g4.timeline if e["kind"] == "met"]) == 1)
    check("親しさは親密度から(設定の役割とは別)", closeness(0).key == "new" and closeness(8).key == "warming"
          and closeness(95).key == "irreplaceable")
    check("深い親しさには、日をまたいだ付き合いが要る", closeness(95, 1).key == "warming" and closeness(95, 4).key == "close"
          and closeness(95, 40).key == "irreplaceable" and closeness(30, 40).key == "close" and closeness(1, 0).key == "new")
    info = closeness_info(10)
    check("次の親しさまで", info["key"] == "warming" and info["next_ja"] == "気心が知れた" and info["left"] == 12.0)
    info = closeness_info(50, 6)
    check("次の親しさまで(話した日が足りない)", info["key"] == "close" and info["next_ja"] == "深い信頼" and info["left"] == 0
          and info["days_left"] == 4 and abs(info["ratio"] - 0.333) < 0.01, str(info))
    c = g4.observe_closeness(25, now)
    check("話した日が 1 日なら、親密度が高くても「打ち解けてきた」まで", c is not None and c.key == "warming")
    c = g4.observe_closeness(25, now, days=4)
    check("親しさが深まったら歩みに残す(戻らない)", c is not None and c.key == "close" and g4.observe_closeness(3, now) is None
          and any(e["key"] == "closer:close" for e in g4.timeline))
    g5 = Growth()
    g5.load({"turns": "12", "best_level": 99, "history": [[3, 1, 100.0], {"level": 2, "turn": 5, "ts": 200.0},
                                                         {"level": 2, "ts": 300.0}, "x"],
             "days": ["2026-01-01", "bad", "2026-01-01"], "closeness": "zzz", "celebrate": 42,
             "snaps": {"bad": [1, 2, 3, 4], "2026-01-02": [1, 2, 3, 4]},
             "timeline": [{"kind": "met", "ja": "a", "ts": 5}, {"kind": "met", "ja": "a", "ts": 6}, {"bad": 1}],
             "marks": {"x": "nan"}})
    check("壊れた成長の記録でも読める(範囲に丸める)", g5.turns == 12 and g5.best_level == len(STAGES) - 1
          and [h["level"] for h in g5.history] == [1, 2] and g5.days == ["2026-01-01"] and g5.closeness == "new"
          and g5.celebrate == -1 and list(g5.snaps) == ["2026-01-02"] and len(g5.timeline) == 1 and g5.marks == {"x": 0.0})
    rt = Growth()
    rt.load(json.loads(json.dumps(g4.to_dict())))
    check("成長の記録を保存して読み直せる", rt.to_dict() == g4.to_dict())

    # --- 親密度と気分 ---
    mo = Mood()
    for _ in range(10):
        mo.on_feedback(True, now)
    check("👍 で増える親密度には 1 日の上限", abs(mo.bond - 5.0) < 1e-6 and mo.bond_parts(30, now) == {"thumbs": 5.0},
          str(mo.bond))
    mo.on_feedback(False, now)
    check("👎 では親密度は増えない(気分の理由は残る)", abs(mo.bond - 5.0) < 1e-6 and mo.mood_reason(now) == "thumbs_down")
    days = mo.bond_days(14, now)
    check("1 日ごとの親密度と理由(14 日分)", len(days) == 14 and days[-1]["total"] == 5.0 and days[0]["total"] == 0)
    mo2 = Mood()
    mo2.last_input_at = now - 3 * DAY
    gap = mo2.on_input(10, now)
    check("久しぶりに話しかけると、うれしい(理由つき・休んで元気)", gap >= 3 * DAY - 1 and mo2.mood_reason(now) == "missed"
          and mo2.energy >= 0.6)
    ma, mb = Mood(), Mood()
    ma.energy = mb.energy = 0.9
    ma.tick(7200, now + 7200)
    for i in range(1, 13):
        mb.tick(600 * i, now + 600 * i)
    check("時間の変化は経過時間で(刻みの間隔によらない)", abs(ma.energy - mb.energy) < 1e-6 and ma.energy < 0.9,
          f"{ma.energy} {mb.energy}")
    rest = Mood()
    rest.energy = 0.2
    rest.tick(10 * 3600, now)
    check("長く休むと元気が戻る(戻ってくるたびに眠そうにならない)", rest.energy > 0.55, str(rest.energy))
    mh = Mood()
    mh.valence = 0.46
    mh._relabel()
    mh.valence = 0.43
    ok1 = mh.label() == "cheerful"
    mh.valence = 0.39
    check("気分のラベルは境目でころころ変わらない", ok1 and mh.label() != "cheerful")
    bad = Mood()
    bad.load({"energy": "x", "bond": 500, "valence": -9, "last_input_at": now + 9999,
              "bond_log": {"bad": {"talk": 1}, "2026-01-01": {"talk": "nan"}}, "user_recent": [[1, 2], "x"]})
    check("壊れた気分の記録でも読める", bad.energy == 0.55 and bad.bond == 100.0 and bad.valence == -1.0
          and bad.last_input_at <= time.time() and list(bad.bond_log) == ["2026-01-01"] and bad.user_recent == [[1.0, 1.0]])

    # --- 個性: 育ち具合・上限・固定・種類 ---
    t = Memory()
    for _ in range(4):
        t.grow_trait("loves rainy days")
    check("個性は「しっかり」に育つ(歩みに残す印)", t.trait_level(t.traits["loves rainy days"]) == "core"
          and t.pop_new_core() == ["loves rainy days"] and t.pop_new_core() == [])
    for _ in range(20):
        t.grow_trait("loves rainy days")
    check("個性の強さには上限", t.traits["loves rainy days"] == Memory.TRAIT_CAP)
    t.grow_trait("hates thunder")
    check("固定した個性は、逆の好みに置き換わらず、薄れない", t.pin_trait("hates thunder") == "hates thunder"
          and t.grow_trait("loves thunder") is None and "hates thunder" in t.traits
          and t.decay_traits(0.1) == [] and t.traits["hates thunder"] == 1.0)
    t.grow_trait("hates thunder", -5.0)
    check("固定した個性は 👎 でも消えない", t.traits.get("hates thunder") == 1.0)
    check("固定した個性を先に出す", t.top_traits(1) == ["hates thunder"])
    d = Memory()
    d.grow_trait("curious", 4.0)
    d.grow_trait("shy", 2.0)
    d.decay_traits(steps=5)
    check("しっかりした個性は薄れにくい", d.traits["curious"] > 4.0 * 0.95 ** 5 and abs(d.traits["shy"] - 2.0 * 0.95 ** 5) < 1e-3)
    cats = Memory()
    for tr in ("loves jazz", "dislikes thunder", "often says 'awesome'", "thinks honesty matters", "gentle"):
        cats.grow_trait(tr)
    check("個性を種類ごとに(好き・苦手・口癖・考え・性格)",
          [k for k, _ in cats.group_traits(cats.top_traits(10))] == ["like", "dislike", "habit", "opinion", "nature"])
    check("AI の決まり文句は個性・自己像にしない", cats.grow_trait("As an AI I don't have preferences") is None
          and not cats.set_self_description("I am just an AI language model and I have no feelings of my own."))
    pm = Memory()
    words = ("apples", "trains", "tea", "snow", "cats", "jazz", "maps", "clocks", "kites", "owls", "bread")
    for w in words:
        pm.grow_trait(f"likes {w}")
    for w in words[:Memory.MAX_PINS]:
        pm.pin_trait(f"likes {w}")
    try:
        pm.pin_trait(f"likes {words[-1]}")
        pinned_over = True
    except ValueError:
        pinned_over = False
    check("固定できる個性は 10 個まで", not pinned_over and len(pm.pinned_traits()) == Memory.MAX_PINS)
    ti = cats.traits_info()
    check("成長画面用の個性の詳しい記録", all({"text", "cat", "v", "grade", "pin", "src", "first", "n"} <= set(x) for x in ti)
          and ti[0]["grade"] == "sprout")

    # --- 自己像・成長日記・夢・時間帯・思い出 ---
    sd = Memory()
    sd.set_self_description("I am a cheerful Navi who loves rainy days.", 1, now)
    sd.set_self_description("I am a cheerful Navi who loves rainy days!", 2, now)
    sd.set_self_description("I am a calm Navi who enjoys quiet talks about music.", 3, now)
    check("自己像: ほとんど同じ書き直しでは前の自己像を増やさない・段階を残す", len(sd.self_history) == 1
          and sd.self_history[0]["level"] == 2 and sd.self_level == 3)
    gn = Memory()
    check("成長日記: 短すぎる文・同じ文は残さない", gn.add_growth_note("ok", 1) == ""
          and gn.add_growth_note("Today I learned to listen more patiently.", 1)
          and gn.add_growth_note("Today I learned to listen more patiently!", 1) == "" and len(gn.growth_notes) == 1)
    dm = gn.add_dream("I dreamed we flew over a city made of books.", now - DAY)
    check("夢: まだ話していない最近の夢(3 日まで)", dm is not None and gn.untold_dream(now)["id"] == dm["id"]
          and gn.untold_dream(now + 5 * DAY) is None and gn.add_dream("I dreamed we flew over a city made of books!") is None)
    gn.mark_dream_told(dm["id"])
    check("話した夢は 2 度話さない", gn.untold_dream(now) is None)
    hr = Memory()
    base = datetime(2026, 12, 1, 21, 0).timestamp()
    for i in range(12):
        hr.note_hour(base + i * 60)
    hr.note_hour(datetime(2026, 12, 2, 8, 0).timestamp())
    check("よく話す時間帯(日がたつと少しずつ薄れる)", hr.usual_hours(1) == [21] and hr.hours[21] < 12
          and hr.hour_share(21) > 0.8)
    em = Memory()
    noon = datetime(2026, 12, 1, 12, 0).timestamp()
    em.add_episode("We talked about jazz.", 1, ["jazz"], noon, merge_day=True)
    em.add_episode("Later we talked about soccer.", 2, ["soccer"], noon + 60, merge_day=True)
    em.add_episode("Later we talked about soccer.", 3, ["soccer"], noon + 120, merge_day=True)
    check("思い出は 1 日 1 つ(眠り直しても増えない)", len(em.episodes) == 1 and em.episodes[0]["topics"] == ["jazz", "soccer"]
          and em.episodes[0]["summary"] == "We talked about jazz. Later we talked about soccer.", str(em.episodes))
    check("思い出の数が 0 のときは古い思い出を探さない", len(em.episodes_for_prompt("yesterday jazz", recent=1, related=0)) == 1)
    ds = Memory()
    ds.grow_trait("curious", 2.0)
    ds.consolidate(30)
    v1 = ds.traits["curious"]
    for _ in range(5):
        ds.consolidate(30)
    check("個性は話した量に応じて薄れる(眠り直しでは薄れない)", abs(v1 - 2.0 * 0.95) < 1e-3 and ds.traits["curious"] == v1)
    ds.consolidate(60)
    check("30 往復ごとに 1 回分", abs(ds.traits["curious"] - 2.0 * 0.95 ** 2) < 1e-3)
    check("覚えたことの内訳", ds.size == sum(ds.size_parts().values())
          and set(ds.size_parts()) == {"facts", "episodes", "traits", "mistakes", "expressions", "moments"})
    bm = Memory()
    bm.learn("user", "dob", "1990-02-29", True, 1)
    check("誕生日を読む(項目名の言い換え・うるう日)", bm.birthday() == (2, 29)
          and rules.birthday_in(2027, (2, 29)) == date(2027, 2, 28) and rules.parse_month_day("March 3rd") == (3, 3))
    om = Memory()
    om.load({"traits": {"curious": 25.0, "shy": 1.0}, "trait_ts": {"curious": 5.0}})
    check("前の記録: 個性の強さを上限に丸め、記録を補う(今さら歩みに残さない)", om.traits["curious"] == Memory.TRAIT_CAP
          and om.trait_meta["curious"]["core"] == 5.0 and "core" not in om.trait_meta["shy"] and om.pop_new_core() == [])
    rm = Memory()
    rm.load(json.loads(json.dumps(t.to_dict())))
    check("新しい記録を保存して読み直せる", rm.to_dict() == t.to_dict())
    check("時間帯・夜遅い・静かな時間・ナビへの質問", rules.late_night(23) and rules.late_night(2) and not rules.late_night(22)
          and rules.time_of_day(8) == "morning" and rules.in_hours(23, "23-7") and rules.in_hours(3, "23-7")
          and not rules.in_hours(12, "23-7") and not rules.in_hours(5, "")
          and rules.asks_about_navi("What do you like?") and not rules.asks_about_navi("I like you."))

    # --- 会話で: 話した日・親密度の理由・昇格のお祝い・親しさ・特別なこと ---
    cfg = Config.load(tmp)
    fake = FakeLLM()
    navi = TalkNavi(cfg, llm=fake)
    q = navi.bus.subscribe()
    check("指示: 段階・親密度の数は口に出さない", "Never mention your growth stage, level or bond score"
          in navi.system_blocks()[0]["text"])
    list(navi.chat("Hi! How are you?"))
    navi.wait_reflections(5)
    check("話した日と出会った日を覚える", navi.growth.days == [day_key(time.time())] and navi.growth.first_ts > 0
          and navi.growth.timeline[0]["kind"] == "met")
    parts = navi.mood.bond_parts()
    check("親密度の理由: 会話・今日も話せた・ナビへの質問", {"talk", "daily", "ask"} <= set(parts), str(parts))
    navi.growth.turns = s1.need_turns
    navi.mood.bond = max(navi.mood.bond, s1.need_bond)
    for food in ("sushi", "ramen", "green tea"):
        navi.memory.learn("user", "likes", food, False, 1)
    _drain(q)
    list(navi.chat("I like music."))
    evs = _drain(q)
    sp = fake.last_system[1]["text"]
    check("昇格したら、その返事で 1 回だけ喜ぶ", "# A small celebration" in sp and "rookie Navi" in sp
          and navi.growth.celebrate == -1, sp[-600:])
    up = next((e for e in evs if e["type"] == "stage_up"), None)
    check("昇格の知らせに、新しくできること", up is not None and up["code"] == "ROOKIE" and "あなたの名前を呼ぶ" in up["abilities"],
          str(up))
    check("昇格を歩みに残す", any(e["key"] == "stage:1" for e in navi.growth.timeline)
          and navi.growth.reached()[-1]["via"] == "talk")
    list(navi.chat("And I like movies."))
    navi.wait_reflections(5)
    check("お祝いは 2 度しない", "# A small celebration" not in fake.last_system[1]["text"])
    navi.mood.bond = 8.5
    _drain(q)
    free(navi)
    list(navi.chat("Tell me about your day."))
    navi.wait_reflections(5)
    evs = _drain(q)
    check("親しさが深まったら知らせ、歩みに残し、少しだけ温かく", any(e["type"] == "closer" and e["key"] == "warming" for e in evs)
          and any(e["key"] == "closer:warming" for e in navi.growth.timeline)
          and "You feel closer to the operator" in fake.last_system[1]["text"])
    sp = navi.state_prompt()
    check("指示: 親しさ・気分は言葉で(数を出さない)", "How close you are: you are warming up" in sp
          and "bond with operator" not in sp and "energy 0." not in sp)
    done = [mm for mm in navi.history if mm["role"] == "assistant"][-1]
    b0 = navi.mood.bond
    navi.feedback(done["id"], True)
    b1 = navi.mood.bond
    navi.feedback(done["id"], True)
    check("同じ 👍 を押し直しても親密度は増えない", b1 > b0 and navi.mood.bond == b1)
    navi.memory.learn("user", "birthday", datetime.now().strftime("%B %d"), True, 1)
    free(navi)
    list(navi.chat("Guess what day it is!"))
    check("誕生日を祝う", "Today is the operator's birthday!" in fake.last_system[1]["text"]
          and f"birthday:{datetime.now().year}" in navi.growth.marks)
    free(navi)
    list(navi.chat("Thanks!"))
    check("誕生日は 2 度祝わない", "# A birthday" not in fake.last_system[1]["text"])
    navi.growth.first_ts = time.time() - 30 * DAY
    free(navi)
    list(navi.chat("I am back."))
    check("出会って 30 日を祝い、歩みに残す", "It has been 30 days since you first talked" in fake.last_system[1]["text"]
          and any(e["key"] == "anniv:30" for e in navi.growth.timeline))
    navi.growth.celebrate = 2
    navi.mood.user_recent = [[time.time(), -0.8]] * 3
    check("あなたが沈んでいるときは、お祝いを後にする(消さない)", navi._special(time.time(), time.time() - 60, False) is None
          and navi.growth.celebrate == 2)
    navi.mood.user_recent = []
    navi.growth.celebrate = -1
    navi.wait_reflections(5)
    navi.sleep()
    check("眠ると夢を見て、成長日記を書き、自己像に段階を残す", navi.memory.dreams and navi.memory.growth_notes
          and navi.memory.self_level == navi.stage().level)
    for mm in navi.history:
        mm["ts"] = mm.get("ts", time.time()) - 3 * 3600
    free(navi)
    list(navi.chat("Good evening."))
    check("見た夢を、話し始めに話す(1 回だけ)", "# A dream you had" in fake.last_system[1]["text"]
          and navi.memory.dreams[-1]["told"])
    n_eps = len(navi.memory.episodes)
    list(navi.chat("I like sushi too."))
    navi.wait_reflections(5)
    navi.sleep()
    check("同じ日に眠り直しても思い出は増えない", len(navi.memory.episodes) == n_eps)
    uid = [mm for mm in navi.history if mm["role"] == "user"][-1]["id"]
    r = Reflection(facts=[FactItem(subject="user", key="mother_health", value="in the hospital", single_valued=True,
                                   sensitive=True)],
                   corrections=[], good_expressions=[], taught_expressions=[], navi_traits=[],
                   estimated_level="unknown", user_sentiment=0.2, new_topic=False, misheard=[],
                   navi_stimulus=NaviStimulus(joy=0, evaluation=0, meta=0, social_pressure=0, noise=0,
                                              confidence=0.5, disengaged=False, evidence=[]),
                   moment="We joked that my favorite food is electricity.")
    navi.apply_reflection(uid, r, "text", {"user_text": "My mom is in the hospital. Haha, electricity!",
                                           "ts": time.time()})
    bp = navi.mood.bond_parts()
    check("名場面は歩みに・打ち明けてくれた話と名場面は親密度に", any(e["kind"] == "moment" for e in navi.growth.timeline)
          and "trust" in bp and "moment" in bp, str(bp))
    navi.forget_moment(navi.memory.moments[-1]["id"])
    check("名場面を忘れると、歩みからも消える", not any(e["kind"] == "moment" for e in navi.growth.timeline))

    # --- 自分から話しかける ---
    navi.growth.best_level = 3
    navi.memory.add_followup("job interview tomorrow")
    navi.proactive_streak = 0
    pick = navi.proactive_pick()
    check("PARTNER 段階から、気にかけている予定を聞きに来る", pick is not None and pick["kind"] == "check_in")
    msg = navi.speak_up(600)
    check("聞きに来るのは 1 日 1 回(PARTNER はそれだけ)", msg is not None and msg["kind"] == "check_in"
          and navi.proactive_pick() is None and navi.proactive_log[-1]["kind"] == "check_in")
    list(navi.chat("It went fine, thanks!"))
    check("話しかけに答えると覚える(親密度も)", navi.proactive_log[-1]["answered"] and "proactive" in navi.mood.bond_parts())
    navi.growth.best_level = 4
    kinds = []
    for _ in range(3):
        navi.proactive_streak = 0
        mm = navi.speak_up(600)
        kinds.append(mm["kind"] if mm else "")
    check("NAVI 段階: 話しかけ方を続けて同じにしない", all(kinds) and all(a != b for a, b in zip(kinds, kinds[1:])), str(kinds))
    h = datetime.now().hour
    navi.cfg.quiet_hours = f"{h}-{(h + 1) % 24}"
    navi.cfg.proactive_idle_sec = 0
    navi.proactive_streak = 0
    n = len(navi.proactive_log)
    NaviDaemon(navi).tick(time.time())
    check("静かな時間(夜)は自分から話しかけない", len(navi.proactive_log) == n)
    navi.cfg.quiet_hours = "23-7"
    navi.cfg.proactive_idle_sec = 180.0

    # --- 成長画面の状態・手直し API ---
    st = navi.status()
    check("成長画面: 4 つの条件・できること・親しさ・歩み・親密度の内訳・個性・夢・話しかけ",
          {"gates", "bottleneck", "eta_days", "abilities", "closeness", "timeline", "bond", "met", "traits_info",
           "growth_notes", "dreams", "proactive_log", "usual_hours", "memory_parts", "metrics"} <= set(st)
          and len(st["gates"]) == 0 and len(st["bond"]["days"]) == 14 and st["proactive_log"][-1]["kind_ja"])
    hub = nv.NaviHub.wrap(navi)
    check("ナビの一覧に親しさ", hub.info(nv.MAIN)["closeness_ja"] == navi.closeness().ja)
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    html = open(os.path.join(web, "growth.html"), encoding="utf-8").read()
    gjs, cjs, rjs = (open(os.path.join(web, "assets", f), encoding="utf-8").read()
                     for f in ("growth.js", "chat.js", "remote.js"))
    used = set(re.findall(r'\$\("([A-Za-z0-9_]+)"\)', gjs))
    missing = sorted(i for i in used if f'id="{i}"' not in html)
    check("画面: growth.js が使う部品はすべて growth.html にある", used and not missing, str(missing))
    check("画面: 成長・親しさの知らせ(成長画面・会話・スマホ)", all('"stage_up"' in j and '"closer"' in j for j in (gjs, cjs, rjs)))
    check("画面: 個性の固定・足す・親密度のグラフ・歩み", all(x in gjs for x in ("/api/memory/trait/pin", "/api/memory/trait/add",
                                                              "bondChart", "timeline", "barChart")))
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip api ({exc})")
        return
    from talk.server import create_app

    c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
    r = c.post("/api/memory/trait/add", json={"text": "loves origami"})
    check("API: 個性を足す(固定して)", r.status_code == 200
          and any(x["text"] == "loves origami" and x["pin"] and x["src"] == "you" for x in r.json()["status"]["traits_info"]))
    r = c.post("/api/memory/trait/pin", json={"text": "loves origami", "pinned": False})
    check("API: 固定を外す", r.status_code == 200 and not navi.memory.trait_meta["loves origami"]["pin"])
    check("API: 知らない個性は 404・あなたについての文は 400",
          c.post("/api/memory/trait/pin", json={"text": "zzz"}).status_code == 404
          and c.post("/api/memory/trait/add", json={"text": "the operator is kind"}).status_code == 400)

    # --- 前の形式の記録から ---
    cfg_o = Config.load(os.path.join(tmp, "old"))
    day1 = (datetime.now() - timedelta(days=40)).strftime("%Y-%m-%d")
    day2 = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
    row = {"msgs": 3, "words": 10, "new": 0, "errors": 0, "ok": 0}
    day3 = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d")
    t30, t5 = time.time() - 30 * DAY, time.time() - 5 * DAY
    today = day_key(time.time())
    atomic_write_json({"version": 1, "memory": {"daily": {day1: row, day2: row},
                                                "episodes": [{"ts": t5, "date": day3, "summary": "We talked.", "topics": []}]},
                       "growth": {"turns": 30, "best_level": 2, "history": [[6, 1, t30], [25, 2, t5]]},
                       "mood": {"bond": 25.0, "bond_day": today, "bond_today": 3.5, "energy": 0.15},
                       "history": [{"id": "u1", "role": "user", "text": "hi", "ts": t30 + 60},
                                   {"id": "a1", "role": "assistant", "text": "Hello!", "ts": t30 + 61}]},
                      cfg_o.file("state.json"))
    old = TalkNavi(cfg_o, llm=FakeLLM())
    og = old.growth
    want = sorted({day1, day2, day3, day_key(t30), day_key(t5)})
    check("前の形式: 話した日(英語の記録・会話・思い出・昇格の日から)・出会った日・歩みを補い、親しさや昇格を今さら知らせない",
          og.days == want and og.days_since_met() == (life_date(time.time()) - date.fromisoformat(day1)).days
          and [e["key"] for e in og.timeline if e["kind"] == "stage"] == ["stage:1", "stage:2"]
          and og.closeness == "close" and old._special(time.time(), 0.0, True) is None and old.stage().code == "BUDDY",
          str((og.days, og.days_since_met(), og.timeline, og.closeness)))
    check("前の形式: 今日増えた親密度は「会話」として記録に", old.mood.bond_log.get(today) == {"talk": 3.5}
          and old.mood.bond_days(1)[0]["total"] == 3.5, str(old.mood.bond_log))
    last_in = old.mood.last_input_at
    old.idle_tick(time.time())
    check("前の形式: 最後に話しかけられた時刻を直近の会話から補い、休んだ分の元気が戻る(眠そうから始めない)",
          abs(last_in - (t30 + 60)) < 1 and old.mood.energy > 0.6 and old.mood.label() != "sleepy",
          str((last_in, t30 + 60, old.mood.energy, old.mood.label())))


def test_navi_growth2(tmp: str) -> None:
    """ナビの成長ロジック 第 2 弾 200 項目(1 日の区切り・★・お祝いの間隔・名前・親密度の上限・話した日のリズム・
    今日の伸び・できることを使った記録・はじめての出来事・話しかけ・保存)。"""
    print("[navi growth 2]")
    from datetime import date, datetime, timedelta

    from talk import memory_rules as rules
    from talk import navis as nv
    from talk.growth import (CLOSENESS, STAR_MAX, Growth, ability_list, day_key, days_between, life_date)
    from talk.journal import atomic_write_json
    from talk.mood import BOND_DAILY_SOFT_CAP, MOOD_REASONS_JA, Mood

    DAY = 86400.0
    now = time.time()
    top = STAGES[-1]

    def free(nv_) -> None:
        nv_.growth.special_ts, nv_.growth.special_turn = 0.0, -100

    # --- 1 日の区切り(朝 4 時) ---
    late = datetime(2026, 3, 10, 23, 30).timestamp()
    check("1 日の区切りは朝 4 時: 23:30 と翌 1:30 は同じ日", day_key(late) == day_key(late + 2 * 3600) == "2026-03-10")
    b4, a4 = datetime(2026, 3, 11, 3, 59).timestamp(), datetime(2026, 3, 11, 4, 0).timestamp()
    check("1 日の区切り: 3:59 は前の日、4:00 から次の日", day_key(b4) == "2026-03-10" and day_key(a4) == "2026-03-11")
    g = Growth()
    check("夜ふかしの長話(23:30〜翌 1:30)は話した日 1 日", g.note_talk(late) and not g.note_talk(late + 2 * 3600)
          and g.days == ["2026-03-10"])
    check("出会って何日も同じ区切りで", days_between(late, late + 2 * 3600) == 0 and days_between(late, a4) == 1)
    md = Mood()
    md.gain_bond(25.0, "talk", late)
    md.gain_bond(4.0, "talk", late + 2 * 3600)
    check("親密度の 1 日の目安は、日付が変わってもリセットされない(朝 4 時まで同じ日)",
          md.bond_day == "2026-03-10" and md.bond == 26.0 and list(md.bond_log) == ["2026-03-10"],
          str((md.bond, md.bond_log)))
    md2 = Mood()
    md2.gain_bond(25.0, "talk", now)
    bd = md2.bond_days(2, now)
    check("親密度のグラフは暮らしの日ごと・1 日の目安を超えた日がわかる", bd[-1]["date"] == day_key(now) and bd[-1]["capped"]
          and not bd[0]["capped"], str(bd))

    # --- NAVI のあと: ★ ---
    g = Growth()
    m = {"turns": top.need_turns, "memory": top.need_memory, "bond": top.need_bond, "days": top.need_days}
    check("★ は最終段階になってから", g.stars({**m, "days": 3}) == 0 and g.star_info({**m, "days": 3}) is None)
    g.observe(m, "talk", now)
    check("NAVI になった直後は ★0・次の ★ までの条件は会話と話した日", g.stars(m) == 0
          and [x["key"] for x in g.star_gates(m)] == ["turns", "days"] and g.star_gates(m)[0]["need"] == top.need_turns + 100)
    m1 = {**m, "turns": top.need_turns + 100, "days": top.need_days + 10}
    ups = g.observe_stars(m1, now)
    check("話した日 +10・会話 +100 で ★1(歩みに残し、喜ぶのを待つ)", ups == [1] and g.best_star == 1
          and any(e["key"] == "star:1" for e in g.timeline) and g.star_celebration(now) == 1)
    check("★ は 2 度数えない", g.observe_stars(m1, now) == [])
    check("★ は下がらない", g.stars(m) == 1)
    si = g.star_info({**m1, "turns": top.need_turns + 150}, now)
    check("★ の進み具合・いちばん足りない条件", si["n"] == 1 and 0 < si["progress"] < 1 and si["bottleneck"] == "days"
          and si["gates"][0]["base"] == top.need_turns + 100, str(si))
    big = {**m, "turns": 99999, "days": 9999}
    check("★ は 10 まで(いっぱいなら次の条件はない)", g.stars(big) == STAR_MAX and g.star_gates(big) == []
          and g.observe_stars(big, now) == list(range(2, STAR_MAX + 1)))
    g.star_due_ts = now - 4 * DAY
    check("★ のお祝いは 3 日のうちに(過ぎたら言わない)", g.star_celebration(now) == 0)
    g.snaps[(life_date(now) - timedelta(days=2)).isoformat()] = [float(top.need_turns), 60.0, 45.0, float(top.need_days)]
    g2 = Growth()
    g2.observe(m, "talk", now)
    g2.snaps[(life_date(now) - timedelta(days=2)).isoformat()] = [float(top.need_turns), 60.0, 45.0, float(top.need_days)]
    m2 = {**m, "turns": top.need_turns + 20, "days": top.need_days + 2}
    check("★ の見通し(直近の伸びから)", g2.star_info(m2, now)["eta_days"] == 8, str(g2.star_info(m2, now)))

    # --- 昇格のお祝い・親しさの見通し ---
    g3 = Growth()
    g3.observe({"turns": 6, "memory": 3, "bond": 2, "days": 1}, "talk", now - 4 * DAY)
    check("昇格のお祝いは 3 日のうちに(過ぎたら言わずに取りやめ、歩みには残る)", g3.celebration(now) == -1
          and any(e["key"] == "stage:1" for e in g3.timeline))
    g3.snaps = {(life_date(now) - timedelta(days=2)).isoformat(): [0.0, 0.0, 4.0, 1.0]}
    check("親しさの見通し(親密度と話した日の伸びから)", g3.closeness_eta(8.0, 1, now) is None
          and g3.closeness_eta(6.0, 2, now) == 2 and g3.closeness_eta(100.0, 40, now) is None,
          str((g3.closeness_eta(8.0, 1, now), g3.closeness_eta(6.0, 2, now))))

    # --- 話した日のリズム ---
    g4 = Growth()
    base = life_date(now)
    for i in range(0, 50, 7):
        g4.days.append((base - timedelta(days=49 - i)).isoformat())
    check("ふだんの間隔(話した日のあいだの中央値)", g4.usual_gap() == 7.0 and Growth().usual_gap() is None)
    g5 = Growth()
    for i in (0, 1, 2, 4, 5, 6, 7):
        g5.days.append((base - timedelta(days=7 - i)).isoformat())
    check("続けて話した日・いちばん長く続いた日・この 30 日", g5.streak(now) == 4 and g5.best_streak() == 4
          and g5.recent_days(30, now) == 7 and g5.recent_days(3, now) == 3)
    g6 = Growth()
    sat = base - timedelta(days=(base.weekday() - 5) % 7)
    for w in range(5):
        g6.days += [(sat - timedelta(days=7 * w)).isoformat(), (sat - timedelta(days=7 * w - 1)).isoformat()]
    g6.days = sorted(d for d in set(g6.days) if d <= base.isoformat())
    g6.days.append((base - timedelta(days=20 + (base.weekday() - 2) % 7)).isoformat())
    g6.days.sort()
    check("よく話す曜日(目立って多い曜日)", set(g6.weekdays(now)) <= {5, 6} and 5 in g6.weekdays(now), str(g6.weekdays(now)))
    cal = g5.calendar(now, 12)
    check("話した日のカレンダー(月曜はじまり・12 週)", date.fromisoformat(cal["start"]).weekday() == 0
          and cal["today"] == base.isoformat() and cal["days"] == g5.days and (base - date.fromisoformat(cal["start"])).days < 84)

    # --- 今日の伸び・この 7 日 ---
    g7 = Growth()
    g7.first_ts = now - 20 * DAY
    check("前の数がわからなければ、今日の伸びは出さない", g7.deltas({"turns": 5}, now, 0) is None)
    g7.snaps[(base - timedelta(days=1)).isoformat()] = [10.0, 5.0, 3.0, 2.0]
    g7.snaps[(base - timedelta(days=8)).isoformat()] = [2.0, 1.0, 1.0, 1.0]
    mm = {"turns": 15, "memory": 7, "bond": 4.5, "days": 3}
    check("今日の伸び(前に話した日の終わりから)", g7.deltas(mm, now, 0) == {"turns": 5, "memory": 2, "bond": 1.5, "days": 1})
    check("この 7 日の伸び", g7.deltas(mm, now, 7) == {"turns": 13, "memory": 6, "bond": 3.5, "days": 2})
    g8 = Growth()
    g8.note_talk(now)
    check("今日出会ったなら、全部が今日の伸び", g8.deltas({"turns": 3, "memory": 1, "bond": 1.2, "days": 1}, now, 0)
          == {"turns": 3, "memory": 1, "bond": 1.2, "days": 1})

    # --- できることを使った記録・話した日の節目・保存 ---
    g9 = Growth()
    g9.note_used("dreams", now)
    g9.note_used("dreams", now + 5)
    g9.note_used("no_such_thing", now)
    ab = {a["key"]: a for a in ability_list(1, {}, g9.used)}
    check("できることを実際にした回数と、最後の時刻", ab["dreams"]["used_n"] == 2 and ab["dreams"]["used_ts"] == now + 5
          and ab["use_name"]["used_n"] == 0 and "no_such_thing" not in g9.used)
    g9.days = [(base - timedelta(days=i)).isoformat() for i in range(10)][::-1]
    check("話した日の節目(10 日目)", g9.due_day_milestone() == 10)
    g9.mark("days:10", now)
    check("話した日の節目は 1 度だけ", g9.due_day_milestone() is None)
    g9.special_turn, g9.special_ts, g9.turns = 5, now, 6
    check("特別なことのあとは間をあける(3 往復か 30 分)", not g9.special_gap_ok(now + 60)
          and g9.special_gap_ok(now + 1801) and (setattr(g9, "turns", 8) or g9.special_gap_ok(now + 60)))
    g9.first_ts = now - 3 * DAY
    g9.add_event("first", "テスト", "test", key="first:test", ts=now)
    check("歩みに、出会ってから何日目か", [e["day_n"] for e in g9.timeline_view() if e["key"] == "first:test"] == [4])
    d = g9.to_dict()
    check("成長の記録は 3 版(★・お祝いの時刻・使った記録・特別なことの間隔を保存)", d["version"] == 3
          and {"best_star", "star_due", "celebrate_ts", "used", "special_turn", "special_ts"} <= set(d))
    gl = Growth()
    gl.load({**d, "first_ts": now + 99 * DAY, "best_star": 99, "star_due": 50,
             "marks": {f"k{i}": float(i) for i in range(Growth.MARKS_MAX + 20)},
             "snaps": {(base - timedelta(days=i)).isoformat(): [1, 1, 1, 1] for i in range(40)},
             "used": {"dreams": [3, now], "bogus": [1, now], "praise": "x"},
             "timeline": [{"ts": now + 50 * DAY, "kind": "first", "ja": "未来", "key": "f"}]})
    check("読み込み: 未来の時刻は今に・★ は 10 まで・済んだことと毎日の数は上限まで・知らない記録は捨てる",
          gl.first_ts <= time.time() and gl.best_star == STAR_MAX and gl.star_due <= gl.best_star
          and len(gl.marks) == Growth.MARKS_MAX and "k0" not in gl.marks and len(gl.snaps) == Growth.SNAP_DAYS
          and gl.used == {"dreams": [3, now]} and gl.timeline[0]["ts"] <= time.time())
    gc = Growth()
    gc.load({"celebrate": 2})
    check("読み込み: 前の形式で待っていたお祝いは、今から 3 日のうちに", gc.celebrate == 2 and gc.celebrate_ts > 0
          and gc.celebration(time.time() + 4 * DAY) == -1)

    # --- 親密度: 理由ごとの 1 日の上限・気分の理由 ---
    mo = Mood()
    for _ in range(6):
        mo.gain_bond(1.0, "moment", now)
        mo.gain_bond(1.0, "trust", now)
        mo.gain_bond(1.0, "reunion", now)
        mo.gain_bond(0.5, "daily", now)
    parts = mo.bond_parts(1, now)
    check("理由ごとの 1 日の上限(名場面 3・打ち明け 2・再会 1・今日も話せた 0.5)",
          parts == {"moment": 3.0, "trust": 2.0, "reunion": 1.0, "daily": 0.5}, str(parts))
    mo.on_event("grew", now, 0.15)
    check("うれしい出来事で機嫌が上がり、気分の理由に", mo.mood_reason(now) == "grew" and mo.valence >= 0.15
          and all(k in MOOD_REASONS_JA for k in ("grew", "closer", "celebrated", "proud")))
    check("知らない理由では気分の理由を変えない", (mo.on_event("nope", now, 0.0) or mo.mood_reason(now)) == "grew")

    # --- 話しかけ: 別れのあいさつ・名前 ---
    check("別れのあいさつ(英語・日本語)", all(rules.is_farewell(t) for t in ("Good night!", "OK, bye", "See you tomorrow.",
                                                                    "I'm going to bed now", "おやすみ〜", "またね"))
          and not any(rules.is_farewell(t) for t in ("I will do it later.", "Hello!", "Goodness, that is nice.")))
    check("名前を呼んだか(語の一部は数えない)", rules.mentions_name("Hi Ken, how are you?", "ken")
          and not rules.mentions_name("Kenneth is here", "Ken") and not rules.mentions_name("hi", ""))

    # --- 会話で ---
    cfg = Config.load(os.path.join(tmp, "g2"))
    fake = FakeLLM()
    navi = TalkNavi(cfg, llm=fake)
    q = navi.bus.subscribe()
    sp = navi.state_prompt()
    check("EGG: 名前を知りたがる(まだ知らない)", "Your top priority is to learn your operator's name" in sp)
    navi.memory.learn("user", "name", "Ken", True, 1)
    navi.profile.name = "Pico"
    sp = navi.state_prompt()
    check("EGG: 名前を知ったら、もう名前を聞かない", "learn your operator's name" not in sp and "already know your operator's name (Ken)" in sp)
    check("EGG: ナビに名前があれば「まだ名前がない」と言わない", "no name of your own" not in sp)
    list(navi.chat("Hi! I am Ken."))
    navi.wait_reflections(5)
    check("会話: 名前を呼んだら「名前を呼ぶ」を使った記録に", navi.growth.used.get("use_name", [0])[0] >= 1
          or "Ken" not in [mm for mm in navi.history if mm["role"] == "assistant"][-1]["text"])
    navi.growth.best_level = 1
    navi.growth.history.append({"level": 1, "turn": 1, "ts": time.time()})
    sp = navi.state_prompt()
    check("ROOKIE: 名前で呼ぶ・昇格したばかりは新しくできることを試す", "Call them Ken now and then" in sp
          and "You grew recently" in sp and "call the operator by name" in sp)
    navi.memory.forget_fact("user", "name")
    check("ROOKIE: 名前を知らなければ、一度だけ自然に聞く", "ask for it once" in navi.state_prompt())
    navi.profile.user_nickname = "Kenny"
    check("呼び名(設定)があれば、それで呼ぶ", "Call them Kenny" in navi.state_prompt())
    # 会話の節目が、ほかのお祝いと重なっても消えない
    navi.growth.turns = 51
    free(navi)
    navi.growth.celebrate = -1
    list(navi.chat("Let's talk."))
    sp = fake.last_system[1]["text"]
    check("会話の節目は、少し遅れてもお礼を言う(「50 回以上」)", "more than 50 times" in sp and "turns:50" in navi.growth.marks, sp[-400:])
    list(navi.chat("Sure."))
    check("特別なことのあとは続けない(間をあける)", "# A small" not in fake.last_system[1]["text"])
    # 話した日の節目
    navi.growth.days = [(life_date(time.time()) - timedelta(days=i)).isoformat() for i in range(10)][::-1]
    free(navi)
    list(navi.chat("Hello again."))
    sp = fake.last_system[1]["text"]
    check("話した日の節目にお礼を言い、歩みに残す(📅)", "about 10 different days" in sp
          and any(e["key"] == "days:10" for e in navi.growth.timeline) and navi.mood.mood_reason() in ("celebrated", "grew", "closer"),
          sp[-300:])
    # 👍・はじめての出来事
    aid = [mm for mm in navi.history if mm["role"] == "assistant"][-1]["id"]
    navi.feedback(aid, False)
    check("👎 では「はじめての 👍」にしない", not any(e["key"] == "first:thumbs" for e in navi.growth.timeline))
    navi.feedback(aid, True)
    check("はじめて 👍 をもらった日を歩みに", any(e["key"] == "first:thumbs" and e["kind"] == "first" for e in navi.growth.timeline))
    # 眠る: 今日の出来事を材料に・はじめての自己像
    mats: list = []
    orig_sleep = fake.sleep
    fake.sleep = lambda system, material: (mats.append(material), orig_sleep(system, material))[1]
    navi.sleep()
    check("眠るときの材料に、今日の出来事と話した日の数", mats and "Things that happened between you today" in mats[-1]
          and "different days" in mats[-1], (mats or [""])[-1][-500:])
    check("はじめて自己像ができた日を歩みに", any(e["key"] == "first:self" for e in navi.growth.timeline))
    # ★: NAVI のあと
    navi.growth.best_level = top.level
    navi.growth.turns = top.need_turns + 100
    navi.growth.days = [(life_date(time.time()) - timedelta(days=i)).isoformat() for i in range(top.need_days + 10)][::-1]
    navi.mood.bond = 100.0
    _drain(q)
    free(navi)
    list(navi.chat("I am here."))
    evs = _drain(q)
    sp = fake.last_system[1]["text"]
    check("★ が増えたら知らせ(star_up)、1 回だけ短く喜ぶ(★ や数は言わない)", any(e["type"] == "star_up" and e["stars"] >= 1
                                                                       for e in evs)
          and "your bond has grown even deeper" in sp and "Never mention stars" in sp and navi.growth.star_due == 0, sp[-400:])
    check("★ があれば「長い付き合い」を指示に", "companions for a long time" in navi.state_prompt())
    st = navi.status()
    check("成長画面: ★・親しさの見通し・親しさの一覧・カレンダー・今日の伸び・リズム・話しかけの数",
          st["star"]["n"] >= 1 and "eta_days" in st["closeness"] and len(st["closeness_list"]) == len(CLOSENESS)
          and st["calendar"]["today"] == day_key(time.time()) and st["today"]["talked"] and "delta" in st["today"]
          and {"streak", "best_streak", "recent_days", "usual_gap", "weekdays"} <= set(st["met"])
          and "proactive_stats" in st and st["bond"]["max"] and all("used_n" in a for a in st["abilities"])
          and all("day_n" in e for e in st["timeline"]), str({k: st.get(k) for k in ("star", "today")}))
    hub = nv.NaviHub.wrap(navi)
    check("ナビの一覧に ★", hub.info(nv.MAIN)["stars"] == navi.growth.best_star >= 1)
    # 自分から話しかける: 別れのあいさつのあと・続けて返事がないとき
    list(navi.chat("OK, good night!"))
    check("「おやすみ」のあとは自分から話しかけない", navi.said_goodbye() and navi.speak_up(4000) is None)
    for mm in navi.history:
        mm["ts"] = mm.get("ts", time.time()) - 9 * 3600
    check("「おやすみ」から 8 時間たてば、また話しかけられる", not navi.said_goodbye())
    navi.proactive_streak = 0
    msg = navi.speak_up(4000)
    check("はじめて自分から話しかけた日を歩みに・話しかけたことを記録", msg is not None
          and any(e["key"] == "first:proactive" for e in navi.growth.timeline)
          and (navi.growth.used.get("proactive") or navi.growth.used.get("check_in") or navi.growth.used.get("dreams")))
    navi.proactive_log = [{"id": f"p{i}", "ts": time.time(), "kind": "thought", "answered": False} for i in range(5)]
    w5 = navi.proactive_wait(600)
    navi.proactive_log[-2]["answered"] = True
    check("話しかけても続けて返事がないと、次はもっと間をあける(最大 8 倍・返事があれば戻る)",
          w5 == 4800 and navi.proactive_wait(600) == 600, str(w5))
    # 前の形式(2 版)から: もう届いている ★ は今さら祝わない
    cfg_o = Config.load(os.path.join(tmp, "g2old"))
    days = [(life_date(time.time()) - timedelta(days=i)).isoformat() for i in range(40)][::-1]
    atomic_write_json({"version": 1, "growth": {"version": 2, "turns": 600, "best_level": 4, "days": days,
                                                "first_ts": time.time() - 40 * DAY, "closeness": "bond"},
                       "mood": {"bond": 90.0, "last_input_at": time.time() - 60}, "history": []},
                      cfg_o.file("state.json"))
    old = TalkNavi(cfg_o, llm=FakeLLM())
    osp = old._special(time.time(), time.time() - 60, False)
    check("前の形式: もう届いている ★ は今さら祝わない", old.growth.best_star == 3 and old.growth.star_due == 0
          and (osp is None or osp["kind"] != "star"), str((old.growth.best_star, osp)))

    # --- 画面 ---
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    gjs, cjs, rjs = (open(os.path.join(web, "assets", f), encoding="utf-8").read()
                     for f in ("growth.js", "chat.js", "remote.js"))
    html = open(os.path.join(web, "growth.html"), encoding="utf-8").read()
    check("画面: ★ の知らせ(成長画面・会話・スマホ)", all('"star_up"' in j for j in (gjs, cjs, rjs)))
    check("画面: カレンダー・歩みの絞り込みと書き出し・親しさの一覧・今日の伸び",
          all(x in html for x in ('id="talkCal"', 'id="timelineFilter"', 'id="timelineCopy"', 'id="closeLadder"',
                                  'id="todayLine"')))
    import talk.server as srv
    src = open(srv.__file__, encoding="utf-8").read()
    check("スマホにも ★ の知らせを届ける", '"star_up"' in src)
    sim = os.path.join(os.path.dirname(os.path.abspath(__file__)), "talk_grow_sim.py")
    import importlib.util
    spec = importlib.util.spec_from_file_location("talk_grow_sim", sim)
    gs = importlib.util.module_from_spec(spec)
    sys.modules["talk_grow_sim"] = gs                # dataclass がモジュールを引けるように
    spec.loader.exec_module(gs)
    owl = next(p for p in gs.PATTERNS if p.key == "owl")
    r = gs.simulate(owl, 14)
    check("シミュレーター: 夜ふかし(23 時〜翌 1 時)は 1 晩 1 日", r["days"] == 14 and "stars" in r, str(r["days"]))
    check("1 日の目安", BOND_DAILY_SOFT_CAP == 20.0)
    check("ナビの一覧(切り替え)に ★ と親しさ・話した日", "n.stars" in open(os.path.join(web, "assets", "navis.js"),
                                                                  encoding="utf-8").read())
    cfg3 = Config.load(os.path.join(tmp, "g2c"))
    fk3 = FakeLLM()
    n3 = TalkNavi(cfg3, llm=fk3)
    list(n3.chat("OK, good night!"))
    check("「おやすみ」への返事は短く温かく(新しい質問をしない)", "saying goodbye for now" in fk3.last_system[1]["text"])
    list(n3.chat("I like tea."))
    check("ふつうの発言では、別れの指示を入れない", "saying goodbye" not in fk3.last_system[1]["text"])
    n3.growth.days = [(life_date(time.time()) - timedelta(days=i)).isoformat() for i in range(10)][::-1]
    n3.mood.bond = 100.0
    n3.mood.user_recent = [[time.time(), -0.9]] * 3               # 沈んでいてお礼を言えなくても
    list(n3.chat("Hmm."))
    check("話した日の節目・親密度 100 は、お礼を言えなくても歩みに残す(💯)",
          any(e["key"] == "days:10" for e in n3.growth.timeline) and any(e["key"] == "bondmax" for e in n3.growth.timeline)
          and "days:10" not in n3.growth.marks)
    n3.growth.turns = 49
    list(n3.chat("Another one."))
    check("会話の節目(50 回目)も、お礼の前に歩みに残す", any(e["key"] == "turns:50" for e in n3.growth.timeline))
    st3 = n3.status()
    check("成長画面: いまの段階になった日", "since" in st3["stage"])


# ---------------------------------------------------------------------------
# ローカル版の充実(docs/local_mode.md の 500 項目)
# ---------------------------------------------------------------------------
GRAMMAR_POS_LOCAL = [
    ("I want go to Kyoto.", "want to go"), ("I'd like eat sushi.", "like to eat"), ("Would you like go with me?", "like to go"),
    ("I need buy a new phone.", "need to buy"), ("I want you come to my party.", "want you to come"),
    ("You must to study.", "must study"), ("I can swimming.", "can swim"), ("I'll going there.", "I'll go"),
    ("I didn't can sleep.", "couldn't"), ("I will can speak English.", "will be able to"),
    ("I can't be able to go.", "can't go"), ("I didn't wanted to go.", "didn't want"), ("I can played the piano.", "can play"),
    ("I want to visited Paris.", "to visit"), ("Did you enjoyed the trip?", "Did you enjoy"), ("Did you went there?", "Did you go"),
    ("She doesn't likes fish.", "doesn't like"), ("He can speaks English.", "can speak"), ("Does he likes it?", "Does he like"),
    ("I want to going home.", "want to go"), ("I used to going there.", "used to go"), ("I teached English.", "taught"),
    ("I buyed a book.", "bought"), ("I was went to the park.", "I went"), ("before go to bed", "before going"),
    ("How about go to the beach?", "How about going"), ("Thank you for come.", "for coming"),
    ("I finished to read the book.", "finished reading"), ("I like play tennis.", "like playing"),
    ("I love read books.", "love reading"), ("I'm good at swim.", "good at swimming"),
    ("I'm interested in to learn English.", "interested in learning"), ("I'm used to get up early.", "used to getting"),
    ("How do you think about it?", "What do you think"), ("What means 'otsukare'?", "What does 'otsukare' mean?"),
    ("Do you know where is the station?", "where the station is"), ("Do you know what time is it?", "what time it is"),
    ("I don't know what should I do.", "what I should do"), ("I like very much sushi.", "I like sushi very much"),
    ("I'm very looking forward to it.", "really looking forward"), ("I have ever been to Kyoto.", "I have been to Kyoto"),
    ("I'm living in Tokyo since 2020.", "I've been living in Tokyo since"), ("I know him since high school.", "I've known him since"),
    ("I've been to Kyoto last year.", "I went to Kyoto last year"), ("I have seen him two days ago.", "I saw him two days ago"),
    ("I go to Kyoto last week.", "I went to Kyoto last week"), ("My sister go to Tokyo yesterday.", "My sister went to Tokyo"),
    ("I came here before two years.", "two years ago"), ("I went to the America.", "to America."),
    ("I have a homework today.", "some homework"), ("I'm student.", "I'm a student"), ("He is engineer.", "an engineer"),
    ("I'm a Japanese.", "I'm Japanese"), ("He is a my friend.", "is my friend"), ("Do you have a time now?", "have time"),
    ("I go to an university.", "a university"), ("I ate a ice cream.", "an ice cream"), ("It's an good idea.", "a good"),
    ("I have three childrens.", "children"), ("One of my friend lives in Osaka.", "One of my friends"),
    ("I study every days.", "every day"), ("I have two brother and a sister.", "two brothers"), ("this days", "these days"),
    ("How many money do you have?", "How much money"), ("I don't have many time to study.", "a lot of time"),
    ("Most of people like it.", "Most people"), ("Almost people like sushi.", "Most people"),
    ("I did the most of the work.", "did most of"), ("I have a lots of friends.", "a lot of"),
    ("There is many people.", "There are many"), ("The news are good.", "news is"), ("It's more easy than English.", "easier than"),
    ("This is the most cheap one.", "the cheapest"), ("He is taller then me.", "taller than"),
    ("We arrived to the hotel.", "arrived at the hotel"), ("I arrived to Tokyo.", "arrived in Tokyo"),
    ("I go to school by walk.", "on foot"), ("I study at the morning.", "in the morning"), ("I work in night.", "at night"),
    ("I play golf in weekend.", "on the weekend"), ("I was born in July 4th.", "on July 4th"),
    ("I'll go there on October.", "in October"), ("He was born at 1990.", "born in 1990"), ("Sorry for late.", "for being late"),
    ("My house is near from the station.", "near the station"), ("It's close from here.", "close to here"),
    ("I agree you.", "agree with you"), ("I agree with you opinion.", "with your opinion"),
    ("during I was in Kyoto", "while I was"), ("While the summer vacation, I went to Hawaii.", "During the summer vacation"),
    ("Let me explain about the plan.", "explain the plan"), ("He mentioned about it.", "mentioned it"),
    ("Please contact with me.", "contact me"), ("Will you marry with me?", "marry me"), ("I returned back home.", "returned home"),
    ("I've been to there.", "been there"), ("I came back to home.", "back home"), ("I want to visit to Kyoto.", "visit Kyoto"),
    ("I attended to the meeting.", "attended the meeting"), ("He entered into the room.", "entered the room"),
    ("I joined to the club.", "joined the club"), ("He approached to me.", "approached me"),
    ("She resembles to her mother.", "resembles her"), ("We lack of time.", "We lack time"), ("I asked to him.", "asked him"),
    ("He told to me the story.", "told me"), ("Let's to go!", "Let's go"), ("It makes me to feel good.", "makes me feel"),
    ("I have 20 years old.", "I am 20 years old"), ("I'm 25 years.", "25 years old"), ("Can you borrow me your pen?", "lend me"),
    ("He said me the answer.", "told me"), ("Please teach me your email address.", "tell me your email"),
    ("I made a photo.", "took a photo"), ("I did a mistake.", "made a mistake"), ("I made my homework.", "did my homework"),
    ("We did a party.", "had a party"), ("Please open the TV.", "turn on the TV"), ("I don't want to loose.", "to lose"),
    ("Your welcome!", "You're welcome"), ("I should of called.", "should have"), ("Thanks God!", "Thank God"),
    ("I study English everyday.", "every day"), ("I'm so boring.", "so bored"), ("I'm worry about it.", "I'm worried about"),
    ("I'm enjoy the party.", "I enjoy"), ("I'm not agree.", "I don't agree"), ("It's beautifull.", "beautiful"),
    ("See you tommorow!", "tomorrow"), ("He has two childs.", "children"),
    ("We want visit to Nara next time.", "We want to visit Nara"),
]
GRAMMAR_NEG_LOCAL = [
    "I want to go.", "I want help.", "I need sleep.", "I need help with this.", "Nobody need know.", "I want work that pays well.",
    "I want make-up for the party.", "I'd like to go.", "Would you like to go?", "We want live music.", "I want you to come.",
    "I want you all to come.", "I need travel insurance.", "I hope so.", "I want it.",
    "It can to some extent help.", "the will to live", "Would shopping be fun?", "Will eating late make me fat?",
    "Can running help?", "I'm going to go.", "I will be going.", "I'll be there.",
    "I didn't go.", "I can play the piano.", "I used to go there.", "I'm used to going there.", "I'm not used to eating natto.",
    "I got used to it.", "It is used to make bread.", "The money was used to buy food.", "We could found a company.",
    "We will fell the tree.", "Did you know he went?", "Do you know what she likes?", "Why do you think she likes it?",
    "What does it mean?", "He doesn't like it.", "Free will played a role.", "Might makes right.", "The can has a dent.",
    "I would, had I known, have come.", "I was told to wait.", "I was left alone.", "I was found by my friend.",
    "I was given a book.", "I didn't use to like it.", "Did you use to live here?", "I look forward to seeing you.",
    "I'm going to swimming lessons.", "I went to swimming class.",
    "Shake well before use.", "Avoid screens before sleep.", "after work", "after school", "after clean water arrived",
    "I like fish.", "I like talk shows.", "I love travel.", "I love dance.", "I like make-up.", "I need a stop watch.",
    "I'd like to play tennis.", "I quit to study abroad.", "I practice to improve.", "I stopped to eat lunch.",
    "I'm interested in travel.", "I'm interested in Go.", "I'm interested in live music.", "Thanks for the invite.",
    "Thank you for your help.", "How about the play?", "What about lunch?", "I'm good at it.", "This looks good in English.",
    "He's good in that role.", "I like playing tennis.", "I feel like going.",
    "How do you think we should do it?", "What do you think?", "How do you feel about it?", "What means the most to you?",
    "I know where the station is.", "Where is the station?", "Do you know what time it is?", "I don't know what I should do.",
    "I don't know. What should I do?", "I like it very much.", "I'm very much looking forward to it.",
    "Have you ever been to Kyoto?", "This is the best movie I have ever seen.", "All I've ever wanted is this.",
    "It's the first time I've ever been here.", "I've lived here since 2020.", "I know, since you told me.",
    "I know since you told me.", "I've had it since last year.", "I've been waiting since yesterday.",
    "I went to Kyoto last year.", "I have been to Kyoto three times.", "I'll finish it before two days.",
    "I came here two years ago.", "I'm living in Tokyo now.", "I've known him since high school.",
    "I see you came yesterday.", "I eat the cake you bought yesterday.", "I go to the gym every day since last year.",
    "I usually go there, but last week I didn't.", "I'll go there next week.", "I go there every week.", "I read a book yesterday.",
    "I have the book my mom gave me yesterday.", "I want to go there because last year it was fun.",
    "The Japan Times is a newspaper.", "the Tokyo Olympics", "the Kyoto Protocol", "the Japan of the 1980s",
    "I went to Japan.", "a homework assignment", "a news story", "an information desk", "a knowledge of English",
    "I'm a student.", "I'm student council president.", "I'm Doctor Who.", "I'm Japanese.", "We are Japanese.",
    "He is my friend.", "Did you have a good time?", "Do you have the time?", "a university", "an hour", "an apple",
    "a European country", "a one-time offer", "a US company", "an honest man", "an MBA", "a his-and-hers towel",
    "the children", "the peoples of Asia", "He putted well.", "broad-leaved trees", "My hair got singed.",
    "One of my friends lives in Osaka.", "one of my friend's books", "one of my friend groups", "one of my favorite movies",
    "every day", "every two days", "every people has its own culture", "two brothers", "a two year old child",
    "a three day trip", "a 5 minute walk", "a lot of time", "some friend of yours", "these days",
    "the reason that people like it", "I think that people are kind.", "this guy's car", "How much money do you have?",
    "many times", "many coffee shops", "many fun things", "Many work from home.", "many time zones", "most of my friends",
    "most of the students", "Almost everyone likes it.", "He's almost Japanese.", "make the most of it", "lots of friends",
    "There's lots of food.", "There is some water.", "There are many people.", "How much money are you spending?",
    "How much homework were you given?", "The news is good.",
    "We need more light.", "more cold water", "more hard work", "more fast food", "more new friends", "It's easier than English.",
    "the most hard-working person", "Things were better then.", "She was older then.", "It was better then, the second time.",
    "They arrived to find the door locked.", "I can get there by walking.", "at the morning meeting", "I woke up in the night.",
    "in weekend traffic", "in May 2024", "on August 1st", "a book on June", "I'm counting on April.", "on May 5th",
    "at 2000 yen", "Sorry for the late reply.", "near the station", "close to here", "I agree, you are right.",
    "I agree with you.", "It's different with cats.", "It's the same with me.", "while the meeting was going on",
    "while I was in Kyoto", "during the summer vacation",
    "explain the plan", "There was no mention about it.", "I lost contact with him.", "We have no contact with them.",
    "I came into contact with it.", "She is married with two kids.", "the return trip", "I've been there.",
    "the back to home page", "I visited to see my grandma.", "a visit to Kyoto", "attend to the meeting arrangements",
    "I entered in the school competition.", "join in the fun", "his approach to me was strange", "We lack time.",
    "the question was asked to me", "the secret was told to him", "We made them to order.", "I was made to wait.",
    "Help me to understand.", "I'm 20 years old.", "I'm 20 years into my career.", "He's 3 years older.",
    "I borrowed them from the library.", "Say them aloud.", "teach me your language", "make pictures", "do homework",
    "do my homework", "Please close the laptop.", "Please close the TV cabinet.", "It's not loose.", "The knot is loose.",
    "You're welcome.", "your welcome speech", "It could of course rain.", "Thank God!", "everyday life", "an everyday thing",
    "I'm bored.", "They are boring.", "They are shock troops.", "You are a bore.", "I'm worried about it.",
    "We are go for launch.", "I'm like, no way.", "I'm Miss Tanaka.", "I'm mean sometimes.", "I disagree.",
    "My sister likes tennis. I went to Kyoto last week. The interview went well!",
]


def test_local_mode(tmp: str) -> None:
    """ローカル版(LLM を使わない)の充実: 決まりの添削・ロールプレイ・読み物・質問箱・ドリル・ふり返り・ヒント・保存。"""
    print("[local mode]")
    import random as _random

    import talk_main
    from talk import grammar
    from talk import learn as lr
    from talk import learn_ai as la
    from talk import learn_content as lc
    from talk import local_ja as lj
    from talk import local_talk as lt
    from talk import local_teach as lte
    from talk.llm import AskAnswer, DebriefResult, DrillSet, ReadingPassage, RetellResult
    from talk.local_llm import LocalLLM

    os.makedirs(tmp, exist_ok=True)

    # --- 文法の決まり(正しい英語を間違いと言わない)---
    miss = [(t, grammar.fix(t)) for t, want in GRAMMAR_POS_LOCAL if want not in grammar.fix(t)]
    check(f"文法(追加): よくある間違い {len(GRAMMAR_POS_LOCAL)} 文をすべて直す", not miss, str(miss[:5]))
    false = [(t, grammar.check(t, 10)) for t in GRAMMAR_NEG_LOCAL if grammar.check(t, 10)]
    check(f"文法(追加): まぎらわしい正しい文 {len(GRAMMAR_NEG_LOCAL)} 文を間違いと言わない", not false, str(false[:3]))
    check("文法: 決まりは 140 個以上", len(grammar.RULES) >= 140, str(len(grammar.RULES)))
    check("文法: 直したあとに見つかる間違いも直す(want visit to → want to visit)",
          grammar.fix("We want visit to Nara.") == "We want to visit Nara.")
    check("文法: 過去の時(last week)と一緒の「いまの形」は、三人称の -s より先に過去形へ",
          grammar.fix("My sister go to Tokyo yesterday.") == "My sister went to Tokyo yesterday.")
    texts = ([en for r in lte.READINGS for en, _ in r["lines"]] + [p for r in lte.READINGS for p in r["points"]]
             + [ex[0] for f in lte.FAQ for ex in f.get("ex", [])]
             + [st["navi"] for sc in lte.GENERIC_SCENES.values() for st in sc["steps"]]
             + [en for en, _ in lt.JOKES] + [str(q[0]) for t in lt.TOPICS for q in t["qs"]])  # type: ignore[index]
    bad = [(t, grammar.check(t, 3)) for t in texts if grammar.check(t, 3)]
    check(f"文法: ローカル版の英語({len(texts)} 文)に指摘が出ない", not bad, str(bad[:3]))

    # --- ロールプレイ(台本の流れ・よくある流れ)---
    sc = lc.scenario_by_id("cafe")
    sys_cafe = lr.roleplay_system("Navi", "A2", sc["title"], sc["desc"], sc["role"], [s["task"] for s in sc["steps"]])
    check("ロールプレイ: 台本の場面は題で見つける", lte.scene_for(sys_cafe)["id"] == "cafe")
    free = lambda sit, role="(choose a fitting role)": lr.roleplay_system("Navi", "A2", sit, "", role, [])  # noqa: E731
    check("ロールプレイ: 自分で作った場面は、手がかりの言葉で近い流れに",
          lte.scene_for(free("ラーメン屋で注文する"))["id"] == "food" and lte.scene_for(free("空港でチェックイン"))["id"] == "airport"
          and lte.scene_for(free("友だちと話す"))["id"] == "talk")
    check("ロールプレイ: 英語の手がかりは単語で見る(chocolate の late に当たらない)",
          lte.scene_for(free("Buying chocolate at a shop"))["id"] == "shop")
    msgs = [{"role": "user", "content": "[The role-play starts now. Say your first line as clerk.]"}]
    flow = []
    for said in ("Can I get a latte, please?", "A medium, please.", "For here, please.", "No, that's all. Thanks.",
                 "By card, please.", "Thank you!"):
        msgs.append({"role": "assistant", "content": lte.roleplay_reply(sys_cafe, msgs, _random.Random(1))})
        msgs.append({"role": "user", "content": said})
        flow.append(msgs[-2]["content"])
    end = lte.roleplay_reply(sys_cafe, msgs, _random.Random(1))
    check("ロールプレイ: 答えが伝われば次の段へ進み、最後は [END] で終える",
          flow[:3] == ["Hi there! What can I get for you today?", "Sure. What size would you like?", "For here or to go?"]
          and end.endswith("[END]") and end.startswith("You're welcome!"), str(flow + [end]))
    m2 = msgs[:2] + [{"role": "user", "content": "Sorry?"}]
    check("ロールプレイ: 聞き返されたら同じことを言い直す", lte.roleplay_reply(sys_cafe, m2).startswith("Sure, no problem."))
    m3 = msgs[:2] + [{"role": "user", "content": "ラテをください"}]
    check("ロールプレイ: 日本語には英語で言うよう促す", lte.roleplay_reply(sys_cafe, m3).startswith("Sorry, I only speak English."))
    m4 = msgs[:2] + [{"role": "user", "content": "Sorry, I have to go. Bye!"}]
    check("ロールプレイ: 帰るときは場面を閉じる", lte.roleplay_reply(sys_cafe, m4).endswith("[END]"))

    # --- 添削(英作文・ロールプレイのふり返り)---
    r = lte.coach(lr.write_system("Navi", "A2", "free", "日本語"),
                  "I go to Kyoto last week. My sister like temples. We want visit to Nara next time. It was very fun!")
    check("添削: 直した文・直し・よかったところ・ひとこと・レベル", r.corrected_text ==
          "I went to Kyoto last week. My sister likes temples. We want to visit Nara next time. It was very fun!"
          and len(r.corrections) == 3 and r.good_points and r.comment and r.level in ("A1", "A2"), str(r))
    r = lte.coach(lr.roleplay_review_system("A2", "At a Café", "日本語"), "partner: Would you like anything else?\nlearner: No.\nlearner: I want a latte.")
    check("添削: ロールプレイはていねいな言い方を勧める(No. → No, thank you.)",
          ("No.", "No, thank you.") in [(b.original, b.better) for b in r.better] and r.corrected_text == "", str(r.better))
    check("添削: 短い英文はレベルを決めない", lte.estimate_level("Hi.") == "unknown")

    # --- 読み物・リテリング ---
    rs = lte.all_readings()
    titles = [x["title"] for x in rs]
    outs = [la.reading_out(lte.reading(x["level"], x["kind"], avoid=[t for t in titles if t != x["title"]],
                                       rng=_random.Random(i)), []) for i, x in enumerate(rs)]
    check(f"読み物: 用意した {len(rs)} 本はどれも画面の形の確かめに通る", len(rs) >= 38 and all(outs)
          and [o["title"] for o in outs] == titles, str(len(rs)))
    rp = lte.reading_from(la.reading_system("Navi", "A2", "story", False, "日本語"),
                          la.reading_prompt("猫", "story", [], []), [], _random.Random(1))
    check("読み物: 話題(日本語でも)で選ぶ", isinstance(rp, ReadingPassage) and "Cat" in rp.title, rp.title)
    rp2 = lte.reading_from(la.reading_system("Navi", "A2", "story", False, "日本語"),
                           la.reading_prompt("猫", "story", [], []), [rp.title], _random.Random(1))
    check("読み物: 読んだものは選ばない", rp2.title != rp.title)
    def picks(lo: int, hi: int) -> set:
        return {lte.pick_reading("A1", "email", length=(lo, hi), rng=_random.Random(i))["title"] for i in range(8)}
    check("読み物: 「長めにする」と、頼まれた長さに近いものを選ぶ",
          picks(90, 135) < picks(60, 90) or picks(90, 135) != picks(60, 90), str(picks(90, 135)))
    kp = ["A café near Sakura Station has eight cats.", "The owner saved the cats from the street."]
    rr = lte.retell_from(la.retell_prompt("...", kp, "There is a cafe with eight cats near Sakura Station."))
    check("リテリング: 言えた点・抜けた点・お手本", isinstance(rr, RetellResult) and rr.covered == kp[:1]
          and rr.missed == kp[1:] and rr.model, str(rr))

    # --- 質問箱 ---
    miss = [f["q"] for f in lte.FAQ if lte.faq_match(f["q"]) is not f]
    check(f"質問箱: 用意した {len(lte.FAQ)} 問は、その問いで見つかる", not miss, str(miss))
    a = lte.ask_from(la.ask_prompt("「お腹すいた」は英語で?", ""))
    check("質問箱: 日本語 → 英語の言い方", isinstance(a, AskAnswer) and "I'm hungry." in a.answer, a.answer)
    a = lte.ask("What does 'hang in there' mean?")
    check("質問箱: 英語の意味", "がんばって" in a.answer, a.answer)
    a = lte.ask("この文は合ってる? Do you know where is the station?")
    check("質問箱: 英文を確かめる(文法の決まり)", "where the station is" in a.answer, a.answer)
    a = lte.ask("受け身について教えて")
    check("質問箱: 文法レッスンの説明", "過去分詞" in a.answer and a.examples, a.answer)
    a = lte.ask("量子力学とは?")
    check("質問箱: わからない質問には、聞けることを案内する", "ローカル版" in a.answer and a.followups, a.answer)
    check("質問箱: 画面の形の確かめに通る", la.ask_out(lte.ask("make と do の違いは?"))["answer"])

    # --- 弱点ドリル・ふり返り ---
    ds = lte.drills_from(la.drills_system("A2", 8, "日本語"), la.drills_prompt("for と to", [], [], []), _random.Random(1))
    qs = la.drills_out(ds, 8, _random.Random(1))
    check("ドリル: テーマに合う用意した問題(画面の形の確かめに通る)", isinstance(ds, DrillSet) and len(qs) == 8
          and "for と to" in ds.title, ds.title)
    mi = lte.mistake_items([{"wrong": "He go to school.", "right": "He goes to school.", "pattern": "third-person -s"}], 3)
    check("ドリル: 自分の間違いを直す問題", mi and mi[0]["type"] == "fix" and mi[0]["answer"] == "He goes to school.", str(mi))
    db = lte.debrief("learner: He go to school.\nnavi: Oh, he goes to school?\nlearner: I am agree.\nlearner: I like soccer.")
    check("ふり返り: 決まりで見つかる直し・使える表現・次の目標", isinstance(db, DebriefResult)
          and {c.corrected for c in db.corrections} == {"He goes", "I agree"} and db.useful and db.next_goal
          and la.debrief_out(db)["summary"], str(db.corrections))
    check("ふり返り: 新しい種類の間違いにも次の目標", "to + verb" in lte.GOAL_FOR and "-ing" in lte.GOAL_FOR)
    st = lte.stats()
    check("ローカル版の材料: 読み物 38・質問 34・場面 24", st["readings"] >= 38 and st["faq"] >= 34 and st["scenes"] >= 24, str(st))

    # --- 会話: 聞いた名前を覚える(ナビのフォルダに保存)・忘れる ---
    cfg = Config.load(os.path.join(tmp, "talk"))
    navi = TalkNavi(cfg, llm=LocalLLM(seed=3))
    list(navi.chat("Hi! My name is Ken."))
    replies = [next(e for e in navi.chat(t) if e["type"] == "done")["text"] for t in
               ("I'm tired today.", "I ate a lot of sushi.", "It was good.")]
    check("会話: 名前を聞いたあと、名前を聞き直さない", navi.llm.heard_name == "Ken"
          and not any("What's your name?" in x for x in replies), str(replies))
    navi.save()
    lo2 = LocalLLM(seed=4)
    lo2.attach(navi)
    check("会話: 聞いた名前はナビのフォルダに保存し、次に起動しても覚えている", lo2.heard_name == "Ken")
    lo2.forget("user", "name", None)
    check("会話: 覚えたことを忘れると、聞いた名前も忘れる", lo2.heard_name == "" and lo2.name_asks == 0)
    from talk import local_llm as _ll
    check("会話: 「Hi, I'm Ken.」「I am Yuki!」も名前として聞く",
          [_ll._find_name(x) for x in ("Hi, I'm Ken.", "I am Yuki!", "I'm Ken and I'm from Osaka.")] == ["Ken", "Yuki", "Ken"])
    check("会話: 「I'm Japanese.」「I'm Fine, thanks.」「I'm going to…」は名前にしない",
          not any(_ll._find_name(x) for x in ("I'm Japanese.", "I'm Fine, thanks.", "I'm Tired.", "I'm going to Tokyo.",
                                              "I'm Ken's sister.", "I'm From Tokyo.")))

    # --- 答え方のヒント(/api/hints)---
    hs = lt.answer_hints("What did you do last weekend?")
    check("ヒント: ナビの質問への答え方の例(英語・日本語・書き出し)", hs and all(h["en"] and h["ja"] and h["start"] for h in hs), str(hs))
    check("ヒント: 質問でなければ出さない", lt.answer_hints("That sounds fun.") == [])
    _first = {q: (lt.answer_hints(q) or [{"en": ""}])[0]["en"] for q in (
        "What did you eat for lunch?", "What did you watch last night?", "What did you buy?", "What did you do last weekend?",
        "How did you get there?", "How did you feel?", "How did it go?", "What are you doing right now?",
        "What are you doing this weekend?", "Who did you go with?", "Who cooks at your house?")}
    check("ヒント: 質問の動詞に合う答え方(eat → I had・watch → I watched・How did you → By・いま → I'm …)",
          list(_first.values()) == ["I had ___.", "I watched ___.", "I bought ___.", "I went to ___.", "By ___.",
                                    "I felt ___.", "It was great! I ___.", "I'm ___ right now.", "I'm going to ___.",
                                    "With my ___.", "My ___ does."], str(_first))
    _pick = {q: (lt.answer_hints(q) or [{"en": ""}])[0]["en"] for q in (
        "Do you like coffee or tea?", "Do you have any brothers or sisters?", "Are you a dog person or a cat person?",
        "How do you get to work or school?", "Who is the funniest person in your family?", "How long does it take?",
        "What do you want to do in English someday?", "What was your favorite subject at school?",
        "Have you ever baked bread or a cake?", "What's the best trip you've ever taken?")}
    check("ヒント: 選ぶ質問は I prefer・any … or …・Have you ever … or … は Yes・行き方は By・Who is は My ___ is.",
          list(_pick.values()) == ["I prefer ___.", "Yes, I do. ___", "I'm ___.", "By ___.", "My ___ is.",
                                   "About ___ minutes.", "I want to ___.", "My favorite subject was ___.",
                                   "Yes, I have. It was ___.", "The best trip was ___."], str(_pick))
    _generic = [str(q[0]) for t in lt.TOPICS for q in t["qs"]  # type: ignore[index]
                if lt.answer_hints(str(q[0]))[0]["en"] == lt._HINT_DEFAULT[0][0]]
    check("ヒント: ナビの 120 の質問は、どれも質問に合う答え方(「えーと…」だけにならない)", not _generic, str(_generic))
    # ブラウザで見つかった: 「I want pay by card.」を直さず「Could I get pay by card」にした・Thank you so much の so をほめた
    from talk import grammar as _g
    from talk import local_teach as _lteach
    check("文法: want / need + 動詞(pay・stay など)にも to を付ける",
          [_g.fix(x) for x in ("I want pay by card.", "I want stay here.", "I need relax.", "She wants explain it.")]
          == ["I want to pay by card.", "I want to stay here.", "I need to relax.", "She wants to explain it."])
    check("文法: want + 名詞・形容詞(pay raise・live music・more sleep)は間違いにしない",
          not any(_g.check(x) for x in ("I want a pay raise.", "We want equal pay.", "I want live music.",
                                        "I need more sleep.", "I want close friends.", "I need rest.", "I want help.",
                                        "I want the pay to be fair.")))
    rv = _lteach.better_lines(["I want pay by card.", "I want coffee.", "I want eat here."], polite=True)
    check("ロールプレイ: 「I want + 動詞」を Could I get にしない(I want coffee. はていねいに)",
          [b for _, b, _ in rv] == ["Could I get coffee, please?"], str(rv))
    check("ロールプレイ: Thank you so much の so は「文をつなげた」とほめない",
          _lteach.joined_with("Thank you so much! It was so good.") == ""
          and _lteach.joined_with("It was raining, so I stayed home.") == "so"
          and _lteach.joined_with("When is it? I'll go after school.") == ""
          and _lteach.joined_with("When I was a child, I lived in Osaka.") == "when"
          and not any("so を使って" in g for g in _lteach.good_points("Thank you so much!", [], spoken=True)))
    check("ヒント: ジョークのなぞなぞ(答えを言ったあと)には出さない",
          all(lt.answer_hints(en) == [] for en, _ in lt.JOKES)
          and lt.answer_hints("Why did the computer go to the doctor? Because it had a virus! "
                              "It's always nice talking with you.") == []
          and lt.answer_hints("Sure! What do you call a fish with no eyes? A fsh!") == []
          and lt.answer_hints("Why is the sky blue? Because of the light!") == [])
    check("ヒント: 質問のあとに短いひとことがあっても出す",
          bool(lt.answer_hints("What's your favorite food? Mine is sushi!"))
          and bool(lt.answer_hints("Why do you like it?")) and bool(lt.answer_hints("How was it? 😊")))
    try:
        from fastapi.testclient import TestClient

        from talk.server import create_app
    except Exception as exc:  # noqa: BLE001
        print(f"  skip api ({exc})")
    else:
        c = TestClient(create_app(navi, trusted_hosts=["testserver"]))
        j = c.get("/api/hints", params={"text": "Nice! What's your favorite food?"}).json()
        check("API: /api/hints はナビの最後の質問への答え方",
              bool(j["hints"]) and all(h["en"] and h["ja"] for h in j["hints"]), str(j))
        check("API: /api/hints は長い文も受け付ける(後ろ 600 字)", c.get("/api/hints", params={"text": "x" * 5000}).status_code == 200)

    # --- 起動: CLI も API キーもなければローカル版で始める ---
    import talk.llm_cli as llm_cli

    saved = {k: os.environ.pop(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN") if k in os.environ}
    real = llm_cli.ClaudeCodeLLM

    class _NoCLI:
        def __init__(self, *a, **k) -> None:  # type: ignore[no-untyped-def]
            raise llm_cli.CLIError("Claude Code CLI が見つかりません")

    try:
        llm_cli.ClaudeCodeLLM = _NoCLI  # type: ignore[misc,assignment]
        cfg_a = Config.load(os.path.join(tmp, "auto"))
        cfg_a.backend = "auto"
        check("起動: 自動(auto)で CLI も API キーもなければローカル版", isinstance(talk_main.make_llm(cfg_a), LocalLLM))
        cfg_a.backend = "cli"
        try:
            talk_main.make_llm(cfg_a)
            exited = False
        except SystemExit:
            exited = True
        check("起動: cli を指定して CLI がなければ止まる(ローカル版にしない)", exited)
    finally:
        llm_cli.ClaudeCodeLLM = real  # type: ignore[misc]
        os.environ.update(saved)

    # --- 翻訳(ローカル版の訳)---
    check("翻訳: 用意した英文は訳せる", lj.sentence_ja(lte.READINGS[0]["lines"][0][0]) == lte.READINGS[0]["lines"][0][1])

    # --- 画面 ---
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    chat_js = open(os.path.join(web, "assets", "chat.js"), encoding="utf-8").read()
    learn_js = open(os.path.join(web, "assets", "learn.js"), encoding="utf-8").read()
    ai_js = open(os.path.join(web, "assets", "learn-ai.js"), encoding="utf-8").read()
    settings = open(os.path.join(web, "settings.html"), encoding="utf-8").read()
    check("画面: 会話に 💡 答え方のヒント(設定で止められる)", "/api/hints" in chat_js and "showHints" in chat_js
          and 'id="hintsToggle"' in settings)
    check("画面: ローカル版でもロールプレイ(自由に答える)・自分で作る場面を出す", "自由に答える" in learn_js
          and "scCustomSummary" in learn_js and "$(\"scCustom\").hidden = !!L.home.local" not in learn_js)
    check("画面: ローカル版でも読み物・質問箱・テーマのドリルを使える", "disabled = AI.local" not in ai_js
          and "読み物を選ぶ" in ai_js)

    # --- ターミナルの道具 ---
    import io as _io
    from contextlib import redirect_stdout

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import talk_local_chat

    buf = _io.StringIO()
    with redirect_stdout(buf):
        talk_local_chat.main(["--stats"])
    check("道具: talk_local_chat.py --stats で材料の数", "文法の決まり" in buf.getvalue() and "読み物" in buf.getvalue())
    check("道具: ターミナルの 1 往復", "Ken" in talk_local_chat.say(talk_local_chat.make_navi(os.path.join(tmp, "tool")),
                                                                   "Hi, I'm Ken."))


def test_local_mode2(tmp: str) -> None:
    """ローカル版の充実(第 2 弾): 答えを読む・知っていること・季節の行事・相談・言葉の質問・ゲーム・文法・質問箱・読み物・
    画面・道具。日付を決めて確かめる(季節の行事が入らない 5 月 20 日)。"""
    print("[local mode 2]")
    import io as _io
    import random as _random
    from contextlib import redirect_stdout

    from talk import grammar
    from talk import learn as lr
    from talk import learn_ai as la
    from talk import learn_content as lc
    from talk import local_answer as lans
    from talk import local_games as lg
    from talk import local_ja as lj
    from talk import local_know as lk
    from talk import local_talk as lt
    from talk import local_teach as lte
    from talk import local_words as lw
    from talk.local_llm import STATE_VERSION, LocalLLM

    os.makedirs(tmp, exist_ok=True)
    base = {"navi": "Rock", "user": "Ken", "likes": "", "catch": [], "mood": "", "max": 3, "text": "", "date": "2026-05-20"}

    def talk(*lines: str, seed: int = 1, **kw: object) -> list:
        lo = LocalLLM(seed=seed)
        ctx = {**base, **kw}
        return [lo.respond(x, ctx, []) for x in lines]

    def one(line: str, **kw: object) -> str:
        return talk(line, **kw)[0]

    # --- 習慣・時刻・仕事・英語の悩み(言われたことは聞き返さない)---
    r = one("I go jogging every morning.")
    check("会話2: 習慣をほめて、知っていることをひとこと・場所を聞く", "That's a great habit." in r
          and "Where do you usually go jogging?" in r and "What do you do every morning?" not in r, r)
    r = one("I usually get up at 6.")
    check("会話2: 起きる時刻を言ったら、時刻に反応する(When do you wake up? と聞き返さない)",
          "That's a good time to get up." in r and "wake up?" not in r, r)
    check("会話2: 寝る時刻にも反応する", "That's a good time to go to bed." in one("I go to bed at 11."))
    r = one("I work from home.")
    check("会話2: 在宅勤務に反応する(働いているか学生かを聞き返さない)", "you work from home!" in r
          and "Do you work, or are you a student?" not in r, r)
    check("会話2: 2 語の仕事(software engineer)も仕事として受け取る",
          one("I'm a software engineer.").startswith("Oh, you're a software engineer!"))
    ck = [k for k, _ in lans.covered_keys("I made a mistake at work today.")]
    check("会話2: 「at work」「my boss」も働いている印にする(働いているか学生かを聞き返さない。want to work は別)",
          "work_or_study" in ck and "work_or_study" in [k for k, _ in lans.covered_keys("My boss is so strict.")]
          and not lans.covered_keys("I want to work abroad."), str(ck))
    r = one("My English is bad.")
    check("会話2: 英語の悩みには、はげます", "you're getting better every day" in r, r)
    r = one("I stayed home.")
    check("会話2: 家にいた → のんびり・家で何をしたか", "Staying home sounds relaxing!" in r and "What did you do at home?" in r, r)
    r = one("I'm reading Harry Potter.")
    check("会話2: 読んでいる本を知っていれば、ひとこと(本を読むかを聞き返さない)",
          "Harry Potter is a classic!" in r and "Do you read books?" not in r, r)
    r = one("I've been studying English for two years.")
    check("会話2: 「〜し続けている」をほめる", "Keep it up!" in r, r)

    # --- 体調・困ったこと・よい知らせ(調子の合わない反応をしない)---
    r = one("I had a fight with my friend.")
    check("会話2: けんかは食べ物にしない(Yum と言わない)", "Yum" not in r and "make up" in r, r)
    r = one("I have a headache.")
    check("会話2: 頭痛を「はい」と読まない・運動の話にしない", "headache goes away" in r and "exercise" not in r, r)
    check("会話2: かぜ → お大事に", "take care" in one("I caught a cold."))
    check("会話2: 眠れない → ひとつ工夫を", "warm milk" in one("I can't sleep."))
    busy = [one(t) for t in ("My boss gave me a lot of work today.", "I had so much homework yesterday.",
                             "I worked late last night.")]
    check("会話2: 忙しい話(仕事・宿題がたくさん・遅くまで働いた)に「Nice!」「Sounds good!」と言わない",
          busy[0].startswith("That sounds like a lot of work!") and busy[1].startswith("That sounds like a lot of work!")
          and busy[2].startswith("You worked so hard! You must be tired.")
          and not any(re.search(r"\b(?:Nice|Great|Sounds good)\b", b) for b in busy)
          and "a lot of work" not in one("I don't have a lot of work today."), str(busy))
    bad = [one(t) for t in ("It rained all day.", "My computer crashed.", "My train was crowded.",
                            "I got a bad score on my test.", "My friend moved away.")]
    check("会話2: よくないこと(雨ばかり・こわれた・満員電車・悪い点・友だちが遠くへ)に、明るい返事(Nice! / Oh, cool!)をしない",
          bad[0].startswith("Oh no, that's a lot of rain!") and bad[1].startswith("Oh no! That's too bad.")
          and bad[2].startswith("Ugh, crowded trains") and bad[3].startswith("Oh no. Don't be too hard on yourself.")
          and bad[4].startswith("Oh, that's sad. You must miss your friend.")
          and not any(re.search(r"\b(?:Nice|Cool|Great|Ooh)\b", b) for b in bad), str(bad))
    r = one("I'm moving next month.")
    r2 = one("I'm going on a business trip next week.")
    check("会話2: 近い予定の進行形(I'm moving next month.)は予定として受ける(right now? Nice! と言わない)",
          r.startswith("Oh, you're moving next month? That's a big change!") and "right now" not in r
          and "business trip next week? Have a great trip!" in r2, str([r, r2]))
    happy = [one(t) for t in ("I made a new friend.", "Our team won!", "It's my day off today.")]
    check("会話2: うれしいこと(新しい友だち・チームが勝った・休み)を食べ物にせず、お祝いの質問もしない",
          happy[0].startswith("That's wonderful! New friends") and happy[1].startswith("Yay!")
          and happy[2].startswith("Nice! Enjoy your day off!")
          and not any(re.search(r"\b(?:Yum|eat|celebrate)\b", h) for h in happy), str(happy))
    negs = [one(t) for t in ("I can't eat natto.", "I didn't go anywhere.", "I never cook.")]
    check("会話2: できないこと(I can't swim.)だけに「いつかやってみたい?」・I can't wait! → わくわく・"
          "I can't decide what to eat. → おすすめ・打ち消しの文の相づちに Nice! を使わない",
          "Would you like to try someday?" in one("I can't swim.") and one("I can't wait!").startswith("I can tell you're excited!")
          and one("I can't decide what to eat.").startswith("How about")
          and not any(re.search(r"\b(?:Nice|Sounds good|Oh, cool|Great)\b", n) or "try someday" in n for n in negs), str(negs))
    r = one("I cooked dinner for my family.")
    v = one("I made a video.")
    check("会話2: 料理を作ってあげた → 何を作ったか(ヒントも)・食べ物でないものを作った話を食べ物にしない",
          "That's so nice! What did you make?" in r and lt.answer_hints(r)[0]["en"] == "I made ___."
          and not re.search(r"\b(?:Yum|eat)\b", v), str([r, v]))
    check("会話2: 昇進 → おめでとう", one("I got a promotion!").startswith("Congratulations on your promotion!"))
    check("会話2: 誕生日 → Happy birthday", one("Today is my birthday!").startswith("Happy birthday!"))
    r = one("I want to quit my job.")
    check("会話2: 仕事をやめたい → 大きな決断・大丈夫?(Have a great trip! にしない)", "big decision" in r
          and "Is everything okay?" in r, r)
    r = one("I want to live abroad.")
    check("会話2: 海外に住みたい → 大きな夢(旅行の話にしない)", "big dream" in r and "trip" not in r, r)
    r = one("I'm thinking about moving to Tokyo.")
    check("会話2: 引っ越しを考えている", "thinking about moving to Tokyo? That's exciting!" in r, r)
    r = talk("My boss is terrible.", "Yes.")
    check("会話2: 人の悪口・つらい話 → 話を聞こうか?・はい → 聞くよ(質問を重ねない)",
          "Do you want to talk about it?" in r[0] and r[1] == "Of course. I'm listening.", str(r))
    check("会話2: 話を聞こうか?・いいえ → ここにいるよ", talk("My boss is terrible.", "No.")[1] == "Okay. I'm here if you need me.")
    r = one("Should I quit my job?")
    check("会話2: 迷いの相談 → 背中を押して、心配なことを聞く", "Is there anything you're worried about?" in r, r)

    # --- 好み・家族・評価の文 ---
    check("会話2: 家族の好き(My son likes soccer.)", "your son likes soccer!" in one("My son likes soccer."))
    r = one("I play the guitar.")
    check("会話2: 楽器を弾く → どれくらい続けているか", "you play the guitar!" in r and "How long have you been playing?" in r, r)
    check("会話2: A より B が好き(prefer)", "you prefer cats to dogs!" in one("I prefer cats to dogs."))
    r = one("My favorite singer is Taylor Swift.")
    check("会話2: 好きな人は it でなく名前で聞く", "What do you like about Taylor Swift?" in r, r)
    r = one("I watched a movie yesterday. It was really boring.")
    check("会話2: 2 つ目の文(つまらなかった)も読む(Was it good? と聞かない)", "it was boring?" in r and "Was it good?" not in r, r)
    check("会話2: 自分の猫がかわいい → 名前を聞く", "What's its name?" in one("My cat is so cute."))
    r = one("I live in Yokohama.")
    check("会話2: 住んでいる町を知っていれば、ひとこと", "you live in Yokohama!" in r and "Chinatown" in r, r)

    # --- 相づち・はい/いいえ・覚えていること ---
    check("会話2: 「Maybe.」は Nice! にしない", one("Maybe.").startswith("Maybe? That's okay!"))
    check("会話2: 考え中(Hmm, let me think.)には待つ", one("Hmm, let me think.") == "Take your time.")
    r = one("I'm good, thanks. And you?")
    check("会話2: And you? にはナビ自身の調子で答える", r.startswith("Good to hear!") and "Me?" in r, r)
    check("会話2: 名前を覚えているか聞かれたら答える", "You're Ken." in one("Do you remember my name?"))
    r = talk("I go to bed at 11.", "Nothing much.")[1]
    check("会話2: 「ない」の答えのあとに、前の質問を受ける質問(How did you get into it?)をしない",
          "How did you get into it?" not in r and r.startswith("That's okay!"), r)
    r = talk("I go to bed at 11.", "Nothing much.", "Yes.")[2]
    check("会話2: はいの答えのくり返しで any を some に(try any new hobbies → some)", "any" not in r.split("!")[0], r)
    lo = LocalLLM(seed=1)
    lo.asked = ["How often do you eat it?"]
    check("会話2: 同じような質問(How often do you eat it? と Do you eat it often?)を続けない",
          lo._similar_asked("Do you eat it often?") and not lo._similar_asked("What's your favorite food?"))

    # --- 短い答えを読む(local_answer)---
    a = lans.react("What's your favorite food?", "Sushi.")
    check("答え: 食べ物の答えに、知っていることでひとこと", a and a["known"] and a["react"][0][0].startswith("Oh, sushi!"), str(a))
    a = lans.react("Where do you want to go?", "Hawaii!")
    check("答え: 行きたい場所 → そこで何をしたいか", a and a["q"] and "do there" in a["q"][0], str(a))
    a = lans.react("Do you have any pets?", "Yes, a dog.")
    check("答え: Yes, a dog. → 犬を飼っている・名前を聞く(you have any pets にしない)",
          a and a["react"][0][0].startswith("Oh, you have a dog!") and a["q"] and "name" in a["q"][0], str(a))
    a = lans.react("What do you like to do in your free time?", "Food.")
    check("答え: 文の始めの大文字は小文字に(Oh, food!)", a and a["react"][0][0].startswith("Oh, food!"), str(a))
    check("答え: 「I am agree」の a を冠詞と読まない・文の答えは短い答えにしない",
          lans.value_of("I am agree with you.") == "" and lans.value_of("I work from home.") == "")
    a = lans.react("What's your favorite food?", "6")
    check("答え: 数だけの答えを食べ物にしない", not a or "6" not in a["react"][0][0], str(a))
    check("答え: 43 種類の答え(食べ物・場所・時刻・回数・人・理由…)", len(lans.SLOTS) >= 40, str(len(lans.SLOTS)))

    # --- 知っていること・季節の行事 ---
    check("知っていること: 食べ物 70・場所 80(47 都道府県と世界)以上・16 種類", len(lk.FOODS) >= 70 and len(lk.PLACES) >= 80
          and len(lk.TABLES) >= 16, str((len(lk.FOODS), len(lk.PLACES))))
    check("知っていること: 47 都道府県がそろう", all(lk.lookup("place", p) for p in (
        "Hokkaido", "Aomori", "Okinawa", "Kagoshima", "Tottori", "Shimane", "Kochi", "Tochigi", "Saga", "Yamanashi")))
    check("季節の行事: 18 の行事と日付の窓", len(lk.EVENTS) >= 18 and [e["id"] for e in lk.events_on(12, 5)] == ["christmas"]
          and lk.events_on(5, 20) == [])
    r = one("Merry Christmas!")
    check("季節の行事: 時期でないあいさつには「まだ先だよ」", "still a long way off" in r, r)
    r = one("Merry Christmas!", date="2026-12-05")
    check("季節の行事: 時期のあいさつには、あいさつを返して予定を聞く", r.startswith("Merry Christmas!") and "plans" in r, r)
    r = one("Happy new year!", date="2026-01-01")
    check("季節の行事: 元日 → 今年の目標", r.startswith("Happy New Year!") and "goal for this year" in r, r)

    # --- おすすめ・相談 ---
    r = talk("Can you recommend something?", "Food.")
    check("おすすめ: 何のおすすめかを聞いて(できないと言わない)、答えに合わせてすすめる",
          "What kind of recommendations?" in r[0] and "can't" not in r[0] and r[1].startswith("How about"), str(r))
    check("おすすめ: レストランをすすめて → 食べ物", one("Can you recommend a good restaurant?").startswith("How about"))
    hs = [h["en"] for h in lt.answer_hints(r[0])] + [h["en"] for h in lt.answer_hints(one("Let's play a game!"))]
    r2 = talk("Let's play a game!", "How about riddles?")
    check("答え方のヒント: 3 つ以上から選ぶ質問に「I like both!」を出さない(How about ___? で答えられる)",
          "I like both!" not in hs and hs.count("How about ___?") == 2 and r2[1].startswith("Here's a riddle"), str(hs + r2))
    r = talk("Quiz me!", "I'm hungry.")
    check("ゲーム: クイズの途中の関係ない話(I'm hungry.)は答えにせず、ゲームを休んで話す",
          r[1].startswith("Okay, let's take a break from the game.") and "eat" in r[1], str(r))

    # --- 会話の中の言葉の質問 ---
    check("言葉: ちがい(see と watch)", "\"See\" means" in one("What's the difference between see and watch?"))
    check("言葉: 過去形", "\"went\"" in one("What's the past tense of go?"))
    check("言葉: 反対の言葉", "\"cold\"" in one("What's the opposite of hot?"))
    check("言葉: 発音(大文字が強いところ)", "KUMF-ter-bul" in one("How do you pronounce comfortable?"))
    check("言葉: 上達のコツは 2 つ", "Another tip:" in one("How can I improve my English?"))
    check("言葉: 言い回しの意味(awkward)", "気まずい" in one("What does awkward mean?"))
    check("言葉: 不規則動詞 120・反対の言葉 250・発音 80・ちがい 34 以上", len(lw.IRREGULAR_VERBS) >= 120
          and len(lw.ANTONYMS) >= 250 and len(lw.PRONOUNCE) >= 80 and len(lw.DIFFERENCES) >= 34 and len(lw.MEANINGS) >= 50)
    check("言葉: 知らない語に作った過去形を言わない", lw.verb_forms("xyzzy") is None and lw.answer("xyzzy の過去形") is None)

    # --- ゲーム ---
    r = talk("Let's play 20 questions!", "Is it an animal?", "Can it fly?", "Is it a penguin?")
    check("ゲーム: 20 の質問(はい・いいえで答え、当てたら何問で当てたか)", r[1] == "Yes! That's question 1."
          and r[2] == "No. That's question 2." and r[3].startswith("You got it! It's a penguin!"), str(r))
    r = talk("Tell me a riddle!", "A needle!")
    check("ゲーム: なぞなぞ(答えのゆれも正解)", r[1].startswith("That's right!"), str(r))
    r = talk("Let's play unscramble!", "hint")
    check("ゲーム: ならべかえ(ヒントは日本語の意味)", r[1].startswith("Hint: it means"), str(r))
    check("ゲーム: 「不規則動詞のクイズ」は過去形のクイズ", "past tense of" in one("Quiz me on irregular verbs!"))
    r = talk("Give me a tongue twister!", "She sells seashells by the seashore.")
    check("ゲーム: 早口言葉で別の早口言葉を言ったら、ほめて今の早口言葉にもどる(ゲームを終えない)",
          "different tongue twister" in r[1] and "break from the game" not in r[1], str(r))
    check("ゲーム: なぞなぞ 20・早口言葉 15・20 の質問 30 以上・クイズ 4 種類", len(lg.RIDDLES) >= 20 and len(lg.TWISTERS) >= 15
          and len(lg.THINGS) >= 30 and len(lg.QUIZ_KINDS) == 4)
    check("ゲーム: ジョーク 40・「どっちがいい?」30", len(lt.JOKES) >= 40 and len(lt.RATHER) >= 30)
    check("ゲーム: 「Would you rather?」で質問する", one("Would you rather?").startswith("Would you rather"))
    r = talk("Would you rather?", "The sunset.")
    check("ゲーム: 「どっちがいい?」の答えに、理由は 1 回だけ聞く", r[1] == "Good choice! Why's that?", str(r))
    r = talk("Let's play 20 questions!", "What should I ask?", "Is it an animal?")
    check("ゲーム: 遊び方を聞かれたら説明して、ゲームを続ける(ゲームを終えない)",
          r[1].startswith("Ask me yes-or-no questions") and r[2] == "Yes! That's question 1.", str(r))
    check("会話2: 間違えた → だれでも間違える", "Everyone makes mistakes" in one("I made a mistake.")
          and "I hope you got there okay." in one("The train was late."))

    # --- 日本語 → 英語・翻訳 ---
    check("日本語: おやすみ → Good night.(休みにしない)", "\"Good night.\"" in one("おやすみ"))
    check("日本語: もったいない → What a waste!", "\"What a waste!\"" in one("もったいない"))
    check("翻訳: 季節の読み物の文も訳せる", lj.sentence_ja("Today I went to see the cherry blossoms with my friends.")
          == "今日は友だちとお花見に行きました。")
    _new_en = [en for mod in (lg, lk, lans, lw) for en in mod.english_lines()]
    _no_ja = [en for en in _new_en if not lj.sentence_ja(en)]
    check(f"翻訳: ナビの新しい文({len(_new_en)} 文。ゲーム・知っていること・答え・言葉)はすべて日本語訳つき",
          len(_new_en) > 300 and not _no_ja, str(_no_ja[:3]))
    _bad_en = [(en, grammar.check(en, 3)) for en in _new_en if grammar.check(en, 3)]
    check("文法: ナビの新しい文に、決まりの指摘が出ない", not _bad_en, str(_bad_en[:3]))

    # --- 文法(第 2 弾)---
    pairs = [("We was happy.", "We were happy."), ("Yesterday I go to the park.", "Yesterday I went to the park."),
             ("It was so crowd.", "It was so crowded."), ("I born in Osaka.", "I was born in Osaka."), ("Let's going!", "Let's go!"),
             ("I went to home.", "I went home."), ("Do you can swim?", "Can you swim?"), ("They is my friends.", "They are my friends."),
             ("I has a dog.", "I have a dog."), ("I'm look forward to it.", "I'm looking forward to it."),
             ("I don't have no money.", "I don't have any money."), ("I went there during three days.", "I went there for three days."),
             ("Can I have a question?", "Can I ask a question?"), ("Its very cold today.", "It's very cold today."),
             ("I went to there.", "I went there.")]
    bad = [(a, grammar.fix(a)) for a, want in pairs if grammar.fix(a) != want]
    check(f"文法2: 新しい決まり({len(pairs)} 文)", not bad, str(bad))
    check("文法2: 正しい文(If I were you・hometown・home page)を間違いにしない",
          not any(grammar.check(x) for x in ("If I were you, I would go.", "I like my hometown.", "Check the home page.",
                                              "As it were, we were lucky.", "I wish I were taller.")))
    check("文法2: 大文字の決まりは添削と質問箱だけ(会話の言い直しでは見ない)", grammar.check("i like english.") == []
          and grammar.fix("i like english. but its difficult.", case=True) == "I like English. But it's difficult.")
    check("文法2: 曜日・月の名前は大文字に(may・march はそのまま)",
          grammar.fix("We met on monday in june.", case=True) == "We met on Monday in June."
          and grammar.fix("You may go.", case=True) == "You may go.")
    check("文法2: 決まりは 165 個以上", len(grammar.RULES) >= 165, str(len(grammar.RULES)))

    # --- 英作文の添削 ---
    sysw = lr.write_system("Navi", "A2", "free", "日本語")
    c = lte.coach(sysw, "Hi Lisa,\nThank you for your email. I'm fine. I started a new job last month. It's busy, but I'm happy.\n"
                        "Best,\nKen")
    check("添削2: メールの形(宛名・結び)をほめる", c.comment.startswith("Thanks for the email!") and "メールの形" in c.good_points[0],
          str((c.comment, c.good_points)))
    c = lte.coach(sysw, "i like english. but its difficult for me.")
    check("添削2: 大文字・its も直し、英語の悩みにははげます", c.corrected_text == "I like English. But it's difficult for me."
          and "making progress" in c.comment, str((c.corrected_text, c.comment)))

    # --- 質問箱(第 2 弾)---
    def ans(q: str) -> str:
        return lte.ask(q, "").answer

    check("質問箱2: 過去形・反対・発音・複数形・似た言葉(日本語の聞き方)", "went" in ans("go の過去形") and "cold" in ans("hot の反対")
          and "KUMF" in ans("comfortable の発音") and "mice" in ans("mouse の複数形") and "glad" in ans("happy の類義語"))
    check("質問箱2: 英語の質問に、関係ない文法レッスンを返さない(発音の質問に in/on/at を返さない)",
          "KUMF" in ans("How do you pronounce comfortable?") and " in / on / at" not in ans("How do you pronounce comfortable?"))
    check("質問箱2: 例文・ちがい・上達のしかた", "Although" in ans("although の例文") and "make" in ans("make と do の違いは?")
          and "毎日" in ans("英語が上達するには?"))
    check("質問箱2: よくある質問は 54 問(メール・used to・もったいない・しょうがない…)", len(lte.FAQ) >= 54
          and "宛名" in ans("英語のメールの書き方は?") and "It can't be helped." in ans("「しょうがない」は英語で?"), str(len(lte.FAQ)))
    check("質問箱2: 言い回しの意味の表(awkward)", "気まずい" in ans("What does 'awkward' mean?"))
    check("質問箱2: 「an hour なのはなぜ?」に a / an の説明", "an hour" in ans("Why is it 'an hour'?"))

    # --- ロールプレイのヒント ---
    sc = lc.scenario_by_id("cafe")
    sys_cafe = lr.roleplay_system("Navi", "A2", sc["title"], sc["desc"], sc["role"], [st["task"] for st in sc["steps"]])
    start = [{"role": "user", "content": "[The role-play starts now. Say your first line as clerk.]"}]
    first = lte.roleplay_reply(sys_cafe, start)
    hints = [lte.roleplay_reply(sys_cafe, start + [{"role": "assistant", "content": first}, {"role": "user", "content": x}])
             for x in ("Can you give me a hint?", "What should I say?", "ヒント", "I'm stuck.")]
    check("ロールプレイ2: ヒントを頼むと、台本のお手本で言い方を教える", all(h.startswith("Here's a hint: you can say \"") for h in hints),
          str(hints))

    # --- 読み物(季節)---
    seasonal = [x for x in lte.READINGS if x.get("months")]
    check("読み物2: 季節の読み物 6 本(お花見・夏祭り・紅葉・クリスマス・お正月・バレンタイン)・全部で 44 本以上",
          len(seasonal) == 6 and len(lte.all_readings()) >= 44, str(len(lte.all_readings())))

    def pick(topic: str, kind: str, level: str = "A2") -> str:
        return lte.reading_from(la.reading_system("Navi", level, kind, False, "日本語"), la.reading_prompt(topic, kind, [], []), [],
                                _random.Random(1)).title

    check("読み物2: 季節の行事の日本語(クリスマス・お正月・紅葉・夏祭り)で選ぶ",
          [pick("クリスマス", "article"), pick("お正月", "dialog", "A1"), pick("紅葉", "email"), pick("夏祭り", "story")]
          == ["Christmas in Japan and Around the World", "Happy New Year!", "Autumn Leaves in Kyoto", "The Summer Festival"])
    check("読み物2: 話題がなければ、その季節の読み物を選びやすい(レベルが 2 つ離れたものは選ばない)",
          lte.pick_reading("A2", "article", rng=_random.Random(0), month=12)["id"] == "xmas"
          and lte.pick_reading("A1", "article", rng=_random.Random(0), month=12)["id"] != "xmas"
          and lte.pick_reading("A2", "article", rng=_random.Random(0))["id"] != "xmas")

    # --- 会話の流れの保存(版 2)---
    lo = LocalLLM(seed=1)
    lo.respond("Quiz me!", base, [])
    lo.respond("I give up.", base, [])
    st = lo.state()
    check("保存2: 版 2(ゲームの点数・話してくれたこと・季節の行事を保存)", STATE_VERSION == 2 and st["version"] == 2
          and {"scores", "covered", "notes", "events_asked", "depth"} <= set(st) and st["scores"].get("quiz") == [0, 1], str(st.get("scores")))

    # --- 画面 ---
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "talk", "web")
    chat_js = open(os.path.join(web, "assets", "chat.js"), encoding="utf-8").read()
    index = open(os.path.join(web, "index.html"), encoding="utf-8").read()
    settings = open(os.path.join(web, "settings.html"), encoding="utf-8").read()
    check("画面2: ローカル版の遊び・頼みごとのボタン(押すと英語の頼み方を送る・設定で止められる)",
          "setupQuick" in chat_js and "\"Tell me a joke!\"" in chat_js and "\"Let's play word chain!\"" in chat_js
          and 'id="quickRow"' in index and 'id="quickToggle"' in settings)
    quick = chat_js.split("const QUICK = [", 1)[1].split("];", 1)[0] if "const QUICK = [" in chat_js else ""
    sent = re.findall(r'\["[^"]+", "([^"]+)"\]', quick)
    replies = {en: one(en) for en in sent}
    check(f"画面2: ボタンで送る {len(sent)} 文に、ローカル版がきちんと応える(わからない・できないと言わない)",
          len(sent) >= 9 and all(rp and "can't" not in rp and "Oh, really?" not in rp for rp in replies.values()), str(replies))

    # --- ターミナルの道具 ---
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import talk_local_chat

    lines = os.path.join(tmp, "lines.txt")
    with open(lines, "w", encoding="utf-8") as f:
        f.write("# コメント\nHi!\n---\nQuiz me!\n")
    buf = _io.StringIO()
    with redirect_stdout(buf):
        talk_local_chat.main(["--probe", lines])
        talk_local_chat.main(["--answers"])
        talk_local_chat.know("sushi")
        talk_local_chat.main(["--stats"])
    out = buf.getvalue()
    check("道具2: --probe(--- で新しい会話)・--answers(120 問)・/know・材料の数(ゲーム・知っていること)",
          "U: Hi!" in out and "-----" in out and "U: Quiz me!" in out and "質問 120 問" in out and "おすし" in out
          and "なぞなぞ" in out and "知っていること" in out, out[-400:])


class _AppPhone:
    """スマホのアプリの代わり(android/app/src/.../Link.java と同じやりとりを Python で書いたもの)"""

    def __init__(self, place: str, word: str) -> None:
        self.place, self.word = place, word
        self.head: list = []

    def http(self, method: str, path: str, body: bytes = b"", headers: dict | None = None, cut: int = 0):
        import http.client

        host, port = self.place.split(":")
        c = http.client.HTTPConnection(host, int(port), timeout=10)
        c.request(method, path, body or None, {"Connection": "close", **(headers or {})})
        r = c.getresponse()
        out = (r.status, r.read(cut) if cut else r.read())
        c.close()
        return out

    def ticket(self) -> str:
        return json.loads(self.http("GET", "/api/hello")[1])["tickets"][0]

    def post(self, ticket: str, sealed: bytes, cut: int = 0):
        return self.http("POST", "/api/call", sealed, {"X-Navi-Ticket": ticket}, cut)

    def wrap(self, ticket: str, method: str, path: str, body: bytes = b"", headers: str = "") -> bytes:
        from talk.app_link import key_for, seal

        ask = f"{method} {path}\nx-navi-device: Test Phone\n{headers}\n".encode() + body
        return seal(key_for(self.word, "app"), ticket + "/ask", ask)

    def open(self, ticket: str, raw: bytes):
        """(番号, ヘッダー, 本文の列, 最後まで届いたか)"""
        from talk.app_link import key_for, unseal

        n = at = 0
        status, heads, parts, ended = 0, {}, [], False
        while at + 4 <= len(raw):
            size = int.from_bytes(raw[at:at + 4], "big")
            text = unseal(key_for(self.word, "pc"), f"{ticket}/{n}", raw[at + 4:at + 4 + size])
            if text is None:
                raise ValueError(f"開けられない {n}")
            if text[:1] == b"H":
                lines = text[1:].decode().split("\n")
                status, self.head = int(lines[0]), lines[1:3]
                heads = dict(line.split(": ", 1) for line in lines[3:])
            elif text[:1] == b"D":
                parts.append(text[1:])
            else:
                ended = text == b"E"
            n, at = n + 1, at + 4 + size
        return status, heads, parts, ended

    def call(self, method: str, path: str, value=None, body: bytes = b"", headers: str = ""):
        if value is not None:
            body, headers = json.dumps(value).encode(), headers + "content-type: application/json\n"
        ticket = self.ticket()
        status, raw = self.post(ticket, self.wrap(ticket, method, path, body, headers))
        if status != 200:
            return status, raw, False
        status, self.heads, parts, ended = self.open(ticket, raw)
        return status, b"".join(parts), ended


def test_app_link(tmp: str) -> None:
    """スマホのアプリとつなぐ口(app_link.py)。本物の HTTP でやりとりする"""
    print("[app link]")
    try:
        import uvicorn
        from fastapi.testclient import TestClient
    except Exception as exc:
        print(f"  skip ({exc})")
        return
    import socket
    import threading

    from talk.app_link import MAX_ASK, TICKET_LIFE, Tickets, crypto_ready, home_addresses, key_for, seal, unseal
    from talk.server import create_app

    check("暗号の部品がある", crypto_ready())
    key = key_for("w" * 24, "app")
    box = seal(key, "m/0", b"hello")
    check("包んで開ける", unseal(key, "m/0", box) == b"hello" and seal(key, "m/0", b"hello") != box)
    check("鍵・しるし・中身のどれが違っても開かない", all(x is None for x in (
        unseal(key_for("w" * 24, "pc"), "m/0", box), unseal(key, "m/1", box),
        unseal(key, "m/0", box[:-1] + bytes([box[-1] ^ 1])), unseal(key, "m/0", b"short"))))
    t = Tickets()
    one = t.new()
    check("整理券: 自分が渡したものだけ通す", t.good(one) and not t.good(one[:-1] + ("0" if one[-1] != "0" else "1"))
          and not Tickets().good(one) and not t.good("") and not t.good("x" * 50))
    check("整理券: 期限がある", not t.good(one, time.time() + TICKET_LIFE + 5) and not t.good(one, time.time() - 60))
    check("整理券: 1 回だけ", t.use(one) and not t.use(one))
    for _ in range(600):
        t.use(t.new(time.time() - TICKET_LIFE - 60), time.time() - TICKET_LIFE - 60)
    check("整理券: 使ったものの控えは、期限が過ぎたら捨てる。新しい分は忘れない", t.use(t.new()) and len(t._used) < 510 and not t.use(one))
    check("番地: 家の中と Tailscale だけ", all(a.split(".")[0] in ("10", "172", "192", "100") for a in home_addresses())
          and len(home_addresses()) <= 2)

    def free() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    cfg = Config.load(tmp)
    cfg.app_port = free()
    navi = TalkNavi(cfg, llm=FakeLLM())
    app = create_app(navi)
    link = app.state.link
    link.addresses = lambda: ["127.0.0.1"]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=free(), log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    wait_for(lambda: server.started, 10)
    pc = TestClient(app, base_url=f"http://127.0.0.1:{cfg.port}", client=("127.0.0.1", 50031))
    main = _AppPhone(f"127.0.0.1:{server.config.port}", "")
    place = f"127.0.0.1:{cfg.app_port}"

    def pc_set(body: dict) -> dict:
        """本物のサーバの上で(口を開け閉めするのは、サーバの係)"""
        status, raw = main.http("POST", "/api/app", json.dumps(body).encode(), {"Content-Type": "application/json"})
        return json.loads(raw) if status == 200 else {"status": status}

    def shut() -> bool:
        try:
            _AppPhone(place, "").http("GET", "/api/hello")
            return False
        except OSError:
            return True

    try:
        v = pc.get("/api/app").json()
        check("はじめは OFF。口は開いていない", v["on"] is False and "qr" not in v and "url" not in v and shut())
        v = pc_set({"on": True})
        check("ON にすると口が開き、QR コードが出る", v.get("on") is True and v["places"] == [place] and v["qr"].startswith("<svg")
              and not v["error"] and not shut(), str(v)[:200])
        m = re.fullmatch(rf"http://{re.escape(place)}/pair#k=([\w-]{{20,64}})", v["url"])
        check("QR コードの行き先に合言葉(# の後ろなので、通信には出ない)", bool(m))
        check("ON は設定に残る", json.load(open(os.path.join(tmp, "config.json"), encoding="utf-8")).get("app_enabled") is True)
        word = m.group(1)
        phone = _AppPhone(place, word)

        status, page = phone.http("GET", "/pair")
        check("案内のページ", status == 200 and "アプリを開いてつなぐ" in page.decode() and word.encode() not in page)
        check("案内のページの部品", phone.http("GET", "/assets/pair.js")[0] == 200 and phone.http("GET", "/assets/remote-icon.svg")[0] == 200)
        check("口からは、画面も API もそのままでは見えない", all(phone.http("GET", p)[0] == 404 for p in
              ("/", "/index.html", "/api/state", "/api/app", "/api/health", "/assets/chat.js", "/pair/../index.html")))
        check("よその Web ページからは使えない(名前のすり替え・別のページ)",
              phone.http("GET", "/api/hello", headers={"Host": "evil.example"})[0] == 403
              and phone.http("GET", "/api/hello", headers={"Origin": "http://evil.example"})[0] == 403)

        status, body, ended = phone.call("GET", "/")
        check("画面が暗号で届く", status == 200 and ended and "Navi English Talk" in body.decode()
              and phone.heads["content-type"].startswith("text/html"), str(status))
        check("いまの番地と次の整理券が付く", phone.head[0] == place and link.tickets.good(phone.head[1]))
        status, body, _ = phone.call("GET", "/api/health")
        check("API が暗号で届く", status == 200 and json.loads(body)["app"] == "navi-english-talk")
        check("PC の画面に、つながったスマホの名前が出る", pc.get("/api/app").json()["last"]["name"] == "Test Phone")
        check("? の付いた頼み・日本語の行き先", phone.call("GET", "/api/hints?text=Do%20you%20like%20tea%3F")[0] == 200
              and phone.call("GET", "/%E3%81%82")[0] == 404)
        status, body, _ = phone.call("POST", "/api/translate", {"id": "nope"})
        check("中の API の断り(番号と理由)もそのまま届く", status == 404 and b"detail" in body, f"{status} {body[:100]}")

        seen: list = []
        q = navi.bus.subscribe()
        ticket = phone.ticket()
        status, raw = phone.post(ticket, phone.wrap(ticket, "POST", "/api/chat",
                                                    json.dumps({"text": "I like green tea", "source": "voice"}).encode(),
                                                    "content-type: application/json\n"))
        status, heads, parts, ended = phone.open(ticket, raw)
        evs = [json.loads(line[6:]) for line in b"".join(parts).decode().splitlines() if line.startswith("data: ")]
        check("会話: 返事が少しずつ届く", status == 200 and ended and len(parts) > 2 and evs[-1]["type"] == "done"
              and heads["content-type"].startswith("text/event-stream"), f"{status} {len(parts)}")
        while not q.empty():
            seen.append(q.get_nowait())
        check("PC の画面には「アプリでの会話」として伝わる", {e.get("origin") for e in seen if e["type"].startswith("chat_")} == {"app"})
        raw_text = raw.decode("latin-1")
        check("通信に、会話も合言葉も出ない", "tea" not in raw_text and word not in raw_text)
        check("PC の記録に、会話が残る", any(m["text"] == "I like green tea" for m in pc.get("/api/state").json()["messages"]))

        before = len(navi.history)
        sealed = phone.wrap(ticket, "POST", "/api/chat", b'{"text": "again"}', "content-type: application/json\n")
        status, raw = phone.post(ticket, sealed)
        check("同じ整理券は 2 度使えない", status == 409 and json.loads(raw)["error"] == "used" and len(navi.history) == before)
        ticket = phone.ticket()
        bad = _AppPhone(place, "z" * 24)
        status, raw = bad.post(ticket, bad.wrap(ticket, "GET", "/api/state"))
        check("合言葉が違えば断る(整理券は使われない)", status == 403 and json.loads(raw)["error"] == "key"
              and phone.post(ticket, phone.wrap(ticket, "GET", "/api/state"))[0] == 200)
        status, raw = phone.post("0" * 50, phone.wrap("0" * 50, "GET", "/api/state"))
        check("知らない整理券は取り直しになる", status == 410 and json.loads(raw)["error"] == "ticket")
        other = phone.ticket()
        check("別の整理券に付けかえられない", phone.post(other, phone.wrap(phone.ticket(), "GET", "/api/state"))[0] == 403)
        try:
            status, raw = phone.post(phone.ticket(), b"x" * (MAX_ASK + 100))
        except OSError:
            status = 413                      # 読み切る前に断って閉じた
        check("大きすぎる頼みは断る", status == 413, str(status))

        check("つなぐ設定・API キー・コントローラーは、アプリからは開けない", all(phone.call(way, p, {} if way == "POST" else None)[0] == 403 for way, p in (
            ("GET", "/api/app"), ("POST", "/api/app"), ("GET", "/api/app/"), ("GET", "/%61pi/app"), ("GET", "/api/apikeys"), ("POST", "/api/apikeys"),
            ("GET", "/api/remote/info"), ("POST", "/api/remote/reissue"), ("GET", "/r/abc"), ("GET", "/v1/characters"))))
        check("読めない頼みは断る", phone.call("TRACE", "/")[0] == 400 and phone.call("GET", "/../config.json")[0] == 400
              and phone.call("GET", "http://evil.example/")[0] == 400)

        # スマホの画面が消えるなどで、返事の途中で切れても、会話は最後まで作って残す
        ticket = phone.ticket()
        before = len(navi.history)
        phone.post(ticket, phone.wrap(ticket, "POST", "/api/chat", b'{"text": "cut in the middle"}',
                                      "content-type: application/json\n"), cut=40)
        check("途中で切れても、返事は会話に残る", wait_for(lambda: len(navi.history) == before + 2
              and navi.history[-1]["role"] == "assistant" and navi.history[-1]["text"], 5), str(len(navi.history) - before))

        import http.client
        ticket = phone.ticket()
        c = http.client.HTTPConnection("127.0.0.1", cfg.app_port, timeout=5)
        c.request("POST", "/api/call", phone.wrap(ticket, "GET", "/api/events"), {"X-Navi-Ticket": ticket})
        r = c.getresponse()

        def frame(n: int) -> bytes:
            size = int.from_bytes(r.read(4), "big")
            return unseal(key_for(word, "pc"), f"{ticket}/{n}", r.read(size)) or b""

        first = [frame(0)]
        navi.bus.publish({"type": "app_test"})
        for n in range(1, 5):
            first.append(frame(n))
            if b"app_test" in first[-1]:
                break
        check("知らせ(イベント)が、つないだまま届く", first[0].startswith(b"H200") and b"app_test" in first[-1], str(first)[:200])
        lines = len(navi.bus._subs) if hasattr(navi.bus, "_subs") else None
        c.close()
        r.close()
        if lines is not None:
            for _ in range(3):
                navi.bus.publish({"type": "app_test"})
            check("スマホが切ると、PC 側も片付ける", wait_for(lambda: len(navi.bus._subs) < lines, 20))

        def stream():
            """知らせの線を 1 本つなぐ → 切れるまで待つ関数"""
            t = phone.ticket()
            line = http.client.HTTPConnection("127.0.0.1", cfg.app_port, timeout=6)
            line.request("POST", "/api/call", phone.wrap(t, "GET", "/api/events"), {"X-Navi-Ticket": t})
            got = line.getresponse()
            got.read(4)

            def cut() -> bool:
                try:
                    got.read()
                except TimeoutError:
                    return False
                except (OSError, http.client.HTTPException):
                    pass
                return True
            return cut

        cut = stream()
        v = pc_set({"renew": True})
        check("合言葉を作り直すと、つながっていた線もすぐ切れる", cut())
        check("合言葉を作り直すと、前のスマホはつなぎ直しになる", word not in v["url"] and phone.call("GET", "/api/state")[0] == 403
              and v["last"] == {})
        phone.word = link.word
        check("新しい合言葉でつながる", phone.call("GET", "/api/state")[0] == 200)
        check("合言葉はデータフォルダにだけ置く(設定の書き出しには入らない)",
              open(os.path.join(tmp, "app_key"), encoding="utf-8").read() == link.word
              and link.word not in pc.get("/api/profile/export").text and link.word not in pc.get("/api/health").text)
        cut = stream()
        v = pc_set({"on": False})
        check("OFF にすると、つながっていた線もすぐ切れる", cut())
        check("OFF にすると口が閉じる", v["on"] is False and shut() and v["places"] == [])
        phone2 = TestClient(app, base_url="http://192.168.1.20:8765", client=("192.168.1.30", 50032))
        check("ほかの機械からは、つなぐ設定を開けない", phone2.get("/api/app").status_code >= 400)
        check("別の Web ページから ON にできない", pc.post("/api/app", content='{"on": true}', headers={"Content-Type": "text/plain"}).status_code == 422
              and pc.options("/api/app", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
              .headers.get("access-control-allow-origin") is None and not cfg.app_enabled)

        link.addresses = lambda: []
        v = pc_set({"on": True})
        check("Wi-Fi につながっていなければ、理由を出す", "Wi-Fi" in v["error"] and "qr" not in v)
        link.addresses = lambda: ["127.0.0.1"]
        with socket.socket() as taken:
            if os.name != "nt":                 # 切ったばかりの番号を、すぐ使えるように(Linux)
                taken.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            taken.bind(("127.0.0.1", cfg.app_port))
            taken.listen()
            v = pc_set({"on": True})
            check("番号がほかのプログラムに使われていれば、理由を出す", "開けられませんでした" in v["error"] and "qr" not in v, str(v)[:200])
        v = pc_set({"on": True})
        check("空いたら開ける", not v["error"] and v["places"] == [place])
    finally:
        server.should_exit = True
    check("サーバを止めると、口も閉じる", wait_for(shut, 8))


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
        test_abc()
        test_profile(os.path.join(tmp, "d"))
        test_security(os.path.join(tmp, "e"))
        test_remote(os.path.join(tmp, "f"))
        test_hearing(os.path.join(tmp, "g"))
        test_stt(os.path.join(tmp, "h"))
        test_profile_settings(os.path.join(tmp, "i"))
        test_remote_controller(os.path.join(tmp, "j"))
        test_hearing_accuracy(os.path.join(tmp, "k"))
        test_navi_voice(os.path.join(tmp, "l"))
        test_character_api(os.path.join(tmp, "m"))
        test_learning(os.path.join(tmp, "n"))
        test_learning_plus(os.path.join(tmp, "o"))
        test_learning_ai(os.path.join(tmp, "p"))
        test_navis(os.path.join(tmp, "q"))
        test_navi_learning(os.path.join(tmp, "r"))
        test_navi_learning2(os.path.join(tmp, "s"))
        test_navi_growth(os.path.join(tmp, "t"))
        test_navi_growth2(os.path.join(tmp, "t"))
        test_local_mode(os.path.join(tmp, "u"))
        test_local_mode2(os.path.join(tmp, "v"))
        test_app_link(os.path.join(tmp, "w"))
    finally:
        time.sleep(0.2)
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
