/* スマホのアプリの橋渡し(android/app/www/shim.js)のテスト。アプリの道具(NaviPhone)の代わりを置いて、Node で動かす。
 *   node tools/app_shim_test.js
 */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SHIM = fs.readFileSync(path.join(__dirname, "../android/app/www/shim.js"), "utf8");
const ORIGIN = "https://appassets.androidplatform.net";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let pass = 0, fail = 0;
function check(name, ok, detail = "") {
  if (ok) pass++; else fail++;
  console.log(`  ${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : " " + JSON.stringify(detail)}`);
}

/** 画面を 1 つ開く。before = shim より前に置くもの(ないのがふつう)、page = 画面のプログラム(shim のあと) */
function open(page = "") {
  const log = [], phone = {};
  for (const name of ["begin", "call", "cancel", "say", "hush", "listen", "finish", "drop", "askMic", "awake", "copy", "save"]) {
    phone[name] = (...a) => { log.push([name, ...a]); };
  }
  phone.voices = () => JSON.stringify([{ name: "net-us", lang: "en-US", local: false }, { name: "gb", lang: "en-GB", local: true }, { name: "us", lang: "en-US", local: true }]);
  const kept = new Map(), classes = new Set(), listeners = {};
  const location = { origin: ORIGIN, href: ORIGIN + "/", pathname: "/", went: "", replace(u) { this.went = u; } };
  const win = {
    NaviPhone: phone, location, console, setTimeout, clearTimeout, setInterval, clearInterval, URL, Response, ReadableStream, TextDecoder, TextEncoder,
    EventTarget, Event, AbortController, DOMException, btoa, atob, navigator: {}, alert() {},
    Request: class extends Request { constructor(u, i) { super(typeof u === "string" ? new URL(u, ORIGIN).href : u, i); } },
    localStorage: { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, v) },
    document: { documentElement: { classList: classes }, addEventListener: (ev, f) => { listeners[ev] = f; }, querySelectorAll: () => win.dialogs, },
    dialogs: [], fetch: async (u) => { log.push(["plain", String(u)]); return new Response("plain"); },
  };
  win.window = win;
  vm.createContext(win);
  vm.runInContext(SHIM, win);
  if (page) vm.runInContext(page, win);
  const on = (ev, m) => win.NaviApp.on(ev, m);
  return { win, log, on, kept, classes, location, listeners, last: (name) => log.filter((l) => l[0] === name).pop() };
}
const b64 = (s) => Buffer.from(s).toString("base64");

(async () => {
  console.log("[app shim]");
  let p = open();
  check("始まりに、前の画面の頼みを片付ける", p.log[0][0] === "begin" && /^\w{4,}$/.test(p.log[0][1]));
  check("印を付ける・マイクの音の加工は、はじめ OFF", p.classes.has("in-app") && p.kept.get("micRaw") === "true");

  // --- fetch ---
  let r = p.win.fetch("/api/chat?x=1", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"text":"やあ"}' });
  await sleep(5);
  let [, id, method, where, heads, body] = p.last("call");
  check("fetch: 方法・行き先・ヘッダー・本文を渡す", method === "POST" && where === "/api/chat?x=1" && JSON.parse(heads)["content-type"] === "application/json"
    && Buffer.from(body, "base64").toString() === '{"text":"やあ"}', p.last("call"));
  check("fetch: 番号に画面のしるしが付く", id.startsWith(p.log[0][1] + "-"));
  p.on("head", { id, status: 200, headers: { "content-type": "text/event-stream" } });
  r = await r;
  const reader = r.body.getReader();
  p.on("data", { id, b: b64("one") });
  check("fetch: 届いた分から読める", Buffer.from((await reader.read()).value).toString() === "one" && r.headers.get("content-type") === "text/event-stream");
  p.on("data", { id, b: b64("two") });
  p.on("end", { id });
  check("fetch: 最後まで読める", Buffer.from((await reader.read()).value).toString() === "two" && (await reader.read()).done);

  const big = new Uint8Array(200000).map((_, i) => i % 251);
  p.win.fetch("/api/stt", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: new Blob([big]) });
  await sleep(20);
  check("fetch: 録音(バイナリ)をそのまま渡す", Buffer.compare(Buffer.from(p.last("call")[5], "base64"), Buffer.from(big)) === 0);

  r = p.win.fetch("/api/tts/cancel", { method: "POST" });
  await sleep(5);
  p.on("head", { id: p.last("call")[1], status: 204, headers: {} });
  p.on("end", { id: p.last("call")[1] });
  check("fetch: 中身のない返事(204)", (await r).status === 204);

  r = p.win.fetch("/api/state");
  await sleep(5);
  p.on("head", { id: p.last("call")[1], status: 404, headers: { "content-type": "application/json" } });
  p.on("data", { id: p.last("call")[1], b: b64('{"detail":"ない"}') });
  p.on("end", { id: p.last("call")[1] });
  r = await r;
  check("fetch: 断りも、番号と理由が読める", !r.ok && r.status === 404 && (await r.json()).detail === "ない");

  let ctl = new AbortController();
  r = p.win.fetch("/api/tts", { method: "POST", body: "x", signal: ctl.signal }).catch((e) => e);
  await sleep(5);
  id = p.last("call")[1];
  ctl.abort();
  check("fetch: やめると、アプリにも伝わる", (await r).name === "AbortError" && p.last("cancel")[1] === id);
  p.on("head", { id, status: 200, headers: {} });      // やめたあとに届いても何も起きない
  r = p.win.fetch("/api/tts", { signal: ctl.signal }).catch((e) => e);
  const calls = p.log.filter((l) => l[0] === "call").length;
  check("fetch: もうやめてあれば、送らない", (await r).name === "AbortError" && p.log.filter((l) => l[0] === "call").length === calls);

  r = p.win.fetch("/api/state").catch((e) => e);
  await sleep(5);
  p.on("fail", { id: p.last("call")[1], why: "away" });
  check("fetch: つながらないときは、わかる言葉で", (await r).name === "TypeError" && /つながりません/.test((await r).message) && p.location.went === "");
  r = p.win.fetch("/api/state").catch((e) => e);
  await sleep(5);
  p.on("fail", { id: p.last("call")[1], why: "key" });
  check("fetch: 合言葉が変わっていたら、つなぎ直しの案内へ", /つなぎ直/.test((await r).message) && p.location.went === "/__app/start.html#key");
  await p.win.fetch("blob:" + ORIGIN + "/123");
  check("fetch: PC への頼みのほかは、もとの fetch", p.last("plain")[1].startsWith("blob:"));

  // --- EventSource ---
  p = open();
  const got = [];
  const es = new p.win.EventSource("/api/events?role=chat");
  es.onopen = () => got.push("open");
  es.onerror = () => got.push("error");
  es.onmessage = (m) => got.push(m.data);
  await sleep(5);
  id = p.last("call")[1];
  check("知らせ: つなぎに行く", p.last("call")[3] === "/api/events?role=chat" && es.readyState === 0);
  p.on("head", { id, status: 200, headers: { "content-type": "text/event-stream" } });
  await sleep(5);
  p.on("data", { id, b: b64('data: {"a":1}\n\n: keep-alive\n\ndata: {"b"') });
  p.on("data", { id, b: b64(":2}\n\n") });
  await sleep(10);
  check("知らせ: 切れ目をまたいでも読める・つなぎ留めの行は出さない", got.join("|") === 'open|{"a":1}|{"b":2}', got);
  p.on("fail", { id, why: "broken" });
  await sleep(20);
  check("知らせ: 切れたら知らせて、つなぎ直しを待つ", got[got.length - 1] === "error" && es.readyState === 0);
  await sleep(1100);
  const second = p.last("call")[1];
  check("知らせ: 自分でつなぎ直す", second !== id);
  p.on("head", { id: second, status: 200, headers: {} });
  await sleep(5);
  p.on("pause", {});
  await sleep(5);
  check("裏に回ると休む", p.last("cancel")[1] === second);
  const before = p.log.filter((l) => l[0] === "call").length;
  await sleep(1100);
  check("裏にいる間は、つなぎに行かない", p.log.filter((l) => l[0] === "call").length === before);
  p.on("resume", {});
  await sleep(5);
  p.on("head", { id: p.last("call")[1], status: 200, headers: {} });
  await sleep(5);
  check("戻ると、つなぎ直す", got[got.length - 1] === "open" && p.log.filter((l) => l[0] === "call").length === before + 1);
  es.close();
  await sleep(5);
  check("閉じる", es.readyState === 2 && p.last("cancel")[1] === p.last("call")[1]);

  // --- 聞き取り(PC の Whisper が使えるとき: 録音の声の切れ目だけを見る) ---
  const CHAT = `const whisper = { on: true }; let convOff = 0; const state = { convMode: true };
    function setConvMode(on) { if (!on) { convOff++; state.convMode = false; } }
    const micRec = { seg: {}, voiced: 0, quiet: false, closed: 0, live() { return true; }, voicedSec() { return this.voiced; }, voiceWithin() { return !this.quiet; }, close() { this.closed++; } };`;
  p = open(CHAT);
  const hear = (rec) => { const seen = []; for (const k of ["start", "result", "error", "end"]) rec["on" + k] = (e) => seen.push(k === "error" ? "error:" + e.error : k === "result" ? "result:" + Array.from(e.results).map((x) => x[0].transcript + (x.isFinal ? "!" : "")).join() : k); return seen; };
  let rec = new p.win.webkitSpeechRecognition();
  let seen = hear(rec);
  rec.start();
  check("聞き取り: 先にマイクの許可を確かめる・画面を消さない", p.last("askMic")[1] === rec.id && !!p.last("awake") && !seen.length);
  p.on("mic", { id: rec.id, ok: true });
  check("聞き取り: PC が書き起こせるなら、スマホの音声認識は使わない", seen.join() === "start" && !p.last("listen"));
  vm.runInContext("micRec.voiced = 0.1; micRec.quiet = true;", p.win);
  await sleep(250);
  check("聞き取り: 声がないうちは終わらない", seen.join() === "start");
  vm.runInContext("micRec.voiced = 0.4; micRec.quiet = false;", p.win);
  await sleep(250);
  check("聞き取り: 話している間は終わらない", seen.join() === "start");
  vm.runInContext("micRec.quiet = true;", p.win);
  await sleep(250);
  check("聞き取り: 声が途切れたら終わる(文字は PC が作る)", seen.join() === "start,end");
  rec.start();
  check("聞き取り: 同じものをもう一度使える", (() => { try { rec.start(); return false; } catch (e) { return e.name === "InvalidStateError"; } })());
  p.on("mic", { id: rec.id, ok: true });
  rec.abort();
  await sleep(5);
  check("聞き取り: こちらから止める", seen.slice(2).join() === "start,error:aborted,end", seen);
  rec.start();
  p.on("mic", { id: rec.id, ok: false });
  check("聞き取り: マイクが許可されていない", seen.slice(5).join() === "error:not-allowed,end", seen);
  p.on("pause", {});
  check("裏に回ると、会話モードを止める", vm.runInContext("convOff", p.win) === 1);

  // --- 聞き取り(PC が使えないとき: スマホの音声認識) ---
  p = open(CHAT.replace("on: true", "on: false"));
  rec = new p.win.webkitSpeechRecognition();
  rec.lang = "en-GB"; rec.interimResults = true; rec.maxAlternatives = 3;
  seen = hear(rec);
  rec.start();
  p.on("mic", { id: rec.id, ok: true });
  await sleep(300);
  check("スマホの音声認識: マイクを空けてから始める", vm.runInContext("micRec.closed", p.win) === 1 && p.last("listen")[1] === rec.id && p.last("listen")[2] === "en-GB");
  p.on("ear", { id: rec.id, texts: ["I like"], final: false });
  p.on("ear", { id: "other", texts: ["no"], final: true });
  p.on("ear", { id: rec.id, texts: ["I like tea", "I like T"], final: true });
  check("スマホの音声認識: 途中と、決まった文", seen.join() === "start,result:I like,result:I like tea!,end", seen);
  rec.start();
  p.on("mic", { id: rec.id, ok: true });
  await sleep(300);
  rec.stop();
  check("スマホの音声認識: 早めに終わる", !!p.last("finish") && seen.length === 5);
  p.on("ear", { id: rec.id, error: "no-speech" });
  check("スマホの音声認識: 聞こえなかった", seen.slice(4).join() === "start,error:no-speech,end", seen);

  // --- 読み上げ ---
  p = open();
  const s = p.win.speechSynthesis;
  let changed = 0;
  s.addEventListener("voiceschanged", () => changed++);
  const v = s.getVoices();
  check("声: スマホの中の、アメリカ英語から並ぶ", v.map((x) => x.voiceURI).join() === "phone:us,phone:gb,phone:net-us" && /通信/.test(v[2].name), v);
  p.on("voices", {});
  check("声: 用意できたら知らせる", changed === 1);
  const say = (t) => { const u = new p.win.SpeechSynthesisUtterance(t); u.seen = []; for (const k of ["start", "end", "error"]) u["on" + k] = () => u.seen.push(k); s.speak(u); return u; };
  const a = say("Hello.");
  const sent = p.last("say");
  check("読み上げ: 文と速さを渡す", sent[2] === "Hello." && sent[3] === "en-US" && sent[5] === 1 && s.speaking);
  p.on("say", { id: sent[1], what: "start" });
  p.on("say", { id: sent[1], what: "end" });
  check("読み上げ: 終わりがわかる", a.seen.join() === "start,end" && !s.speaking);
  const quiet = say(" ");
  await sleep(5);
  check("読み上げ: 空の声は、スマホに頼まず終わる", quiet.seen.join() === "end" && p.last("say")[1] === sent[1]);
  const x = say("One."), y = say("Two.");
  s.cancel();
  check("読み上げ: 止める", !!p.last("hush") && !s.speaking && !x.seen.length);
  await sleep(5);
  check("読み上げ: 止めた分も、終わったことが伝わる", x.seen.join() === "error" && y.seen.join() === "error");

  // --- そのほか ---
  await p.win.navigator.clipboard.writeText("copy me");
  check("コピー", p.last("copy")[1] === "copy me");
  let stopped = false, closed = false;
  const link = { href: ORIGIN + "/api/learn/export", download: "navi-cards.tsv" };
  p.listeners.click({ target: { closest: () => link }, preventDefault: () => { stopped = true; } });
  await sleep(5);
  id = p.last("call")[1];
  p.on("head", { id, status: 200, headers: { "content-type": "text/tab-separated-values; charset=utf-8" } });
  p.on("data", { id, b: b64("a\tb") });
  p.on("end", { id });
  await sleep(10);
  check("保存", stopped && p.last("save").slice(1).join("|") === "navi-cards.tsv|text/tab-separated-values|" + b64("a\tb"), p.last("save"));
  check("戻る: 窓が開いていなければ、前の画面へ", p.win.NaviApp.back() === false);
  p.win.dialogs.push({ close() { closed = true; } });
  check("戻る: 開いている窓を閉じる", p.win.NaviApp.back() === true && closed);

  console.log(`\n${pass} ok, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
