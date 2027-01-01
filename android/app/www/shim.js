/* PC の画面(talk/web)を、スマホのアプリの中で動かすための橋渡し。アプリが、どの画面でもいちばん先に読み込む。
 *
 * 画面のほうは、PC のブラウザで開いたときと同じ書き方のままでよい。ここで次のものを、アプリの道具(window.NaviPhone)につなぎ替える:
 *   fetch / EventSource          PC への通信。暗号にして送る(Link.java)
 *   webkitSpeechRecognition      聞き取り。PC の Whisper が使えるときは、録音の声の切れ目だけを見る(書き起こしは PC)。
 *                                使えないときは、スマホの音声認識
 *   speechSynthesis              ブラウザの声。スマホの「テキスト読み上げ」で読む
 *   コピー・ファイルの保存
 */
"use strict";
(() => {
  const phone = window.NaviPhone;
  if (!phone) return;

  const page = Math.random().toString(36).slice(2, 10);
  let count = 0;
  const newId = () => `${page}-${++count}`;
  phone.begin(page);                                   // 前の画面の頼みは、ここで片付く
  document.documentElement.classList.add("in-app");
  // マイクの音の加工は、はじめは OFF。ON だとスマホが「通話中」の音になり、ナビの声がこもる(設定画面で変えられる)
  try { if (localStorage.getItem("micRaw") === null) localStorage.setItem("micRaw", "true"); } catch { /* 保存できない */ }

  const toB64 = (bytes) => {
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const fromB64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  const aborted = (signal) => (signal && signal.reason) || new DOMException("The operation was aborted.", "AbortError");

  // ───────── 通信 ─────────
  const WORDS = {
    away: "PC のナビとつながりません。PC の電源と、家の Wi-Fi(または Tailscale)を確かめてください",
    key: "PC とつなぎ直してください(PC の 📱 の QR コードを読み取ります)",
    big: "大きすぎて送れません",
    broken: "PC との通信が途中で切れました",
  };
  const waiting = new Map();                           // 頼みの番号 → {head, data, end, fail}

  /** PC に頼む。返事が少しずつ届くもの(会話)も、ふつうの fetch と同じ Response で返す */
  function ask(method, path, headers, bytes, signal) {
    return new Promise((ok, no) => {
      if (signal && signal.aborted) { no(aborted(signal)); return; }
      const id = newId();
      let body = null, over = false;
      const finish = () => { over = true; waiting.delete(id); if (signal) signal.removeEventListener("abort", stop); };
      const stop = () => { if (over) return; finish(); phone.cancel(id); if (body) body.error(aborted(signal)); else no(aborted(signal)); };
      if (signal) signal.addEventListener("abort", stop);
      waiting.set(id, {
        head(m) {
          const empty = m.status === 204 || m.status === 205 || m.status === 304;
          const stream = empty ? null : new ReadableStream({ start(c) { body = c; }, cancel() { if (!over) { finish(); phone.cancel(id); } } });
          ok(new Response(stream, { status: m.status, headers: m.headers }));
        },
        data(m) { if (body) body.enqueue(fromB64(m.b)); },
        end() { finish(); if (body) body.close(); },
        fail(m) {
          finish();
          if (m.why === "key") location.replace("/__app/start.html#key");        // 合言葉が変わった。つなぎ直してもらう
          const e = new TypeError(WORDS[m.why] || WORDS.broken);
          if (body) body.error(e); else no(e);
        },
      });
      phone.call(id, method, path, JSON.stringify(headers), bytes && bytes.length ? toB64(bytes) : "");
    });
  }

  const plainFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const req = new Request(input, init);
    const u = new URL(req.url);
    if (!/^https?:$/.test(u.protocol) || u.origin !== location.origin || u.pathname.startsWith("/__app/")) return plainFetch(input, init);
    const bytes = req.method === "GET" || req.method === "HEAD" ? null : new Uint8Array(await req.arrayBuffer());
    return ask(req.method, u.pathname + u.search, Object.fromEntries(req.headers), bytes, (init && init.signal) || req.signal);
  };

  // ───────── イベント(PC からの知らせ) ─────────
  /** on○○ と addEventListener の両方で受けられるもの */
  class Target extends EventTarget {
    fire(type, props = {}) {
      const ev = Object.assign(new Event(type), props);
      const f = this["on" + type];
      if (typeof f === "function") f.call(this, ev);
      this.dispatchEvent(ev);
    }
  }
  const streams = new Set();
  let asleep = false;                                  // アプリが裏に回っている

  class NaviEventSource extends Target {
    constructor(url) {
      super();
      this.url = new URL(url, location.href).href;
      this.readyState = 0;
      this.onopen = this.onmessage = this.onerror = null;
      this.tries = 0;
      this.line = null;
      this.timer = 0;
      streams.add(this);
      this.open();
    }
    async open() {
      clearTimeout(this.timer);
      if (this.readyState === 2 || this.line || asleep) return;
      const line = this.line = new AbortController();
      try {
        const r = await window.fetch(this.url, { headers: { accept: "text/event-stream" }, signal: line.signal });
        if (!r.ok) throw new Error(String(r.status));
        this.readyState = 1;
        this.tries = 0;
        this.fire("open");
        const reader = r.body.getReader(), text = new TextDecoder();
        let buf = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += text.decode(value, { stream: true });
          for (let i; (i = buf.indexOf("\n\n")) >= 0;) {
            const data = buf.slice(0, i).split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).replace(/^ /, ""));
            buf = buf.slice(i + 2);
            if (data.length && this.line === line) this.fire("message", { data: data.join("\n"), lastEventId: "", origin: location.origin });
          }
        }
      } catch { /* 切れた。下でつなぎ直す */ }
      if (this.line !== line) return;                  // こちらから切った
      this.line = null;
      this.readyState = 0;
      this.fire("error");
      this.timer = setTimeout(() => this.open(), Math.min(15000, 1000 * 2 ** this.tries++));
    }
    rest() {
      clearTimeout(this.timer);
      const line = this.line;
      this.line = null;
      if (this.readyState !== 2) this.readyState = 0;
      if (line) line.abort();
    }
    close() { this.readyState = 2; this.rest(); streams.delete(this); }
  }
  Object.assign(NaviEventSource, { CONNECTING: 0, OPEN: 1, CLOSED: 2 });
  window.EventSource = NaviEventSource;

  // ───────── 聞き取り ─────────
  const QUIET = 1800;        // これだけ声が途切れたら、話し終えた(言葉がわからないので、Chrome のときの 1.4 秒より少し長く待つ)
  const VOICE = 0.25;        // 声とみなす長さ(秒)。「Yes.」が落ちないように短め
  const NOBODY = 12000;      // 何も聞こえないまま待つ長さ
  const LONGEST = 60000;     // 1 回に話せる長さ
  let ear = null;            // いま聞いているもの

  /** 会話画面の録音(recorder.js)が動いていて、PC の Whisper が使える */
  const pcHears = () => {
    try { return whisper.on && micRec.live() && !!micRec.seg; } catch { return false; }   // 会話画面のほかには whisper がない
  };
  const closeMic = () => { try { micRec.close(); } catch { /* この画面では録音を使わない */ } };

  class NaviRecognition extends Target {
    constructor() {
      super();
      Object.assign(this, { lang: "en-US", continuous: false, interimResults: false, maxAlternatives: 1,
        onstart: null, onresult: null, onerror: null, onend: null });
      this.id = "";
      this.timer = 0;
      this.phone = false;    // スマホの音声認識で聞いている
    }
    start() {
      if (this.id) throw new DOMException("recognition has already started", "InvalidStateError");
      if (ear) ear.end("aborted");
      ear = this;
      const id = this.id = newId();
      phone.awake();
      phone.askMic(id);      // 答えは heard("mic") に届く
    }
    allowed(ok) {
      if (!ok) { this.end("not-allowed"); return; }
      this.phone = !pcHears();
      if (!this.phone) { this.fire("start"); this.watch(); return; }
      closeMic();            // スマホの音声認識と、マイクを取り合わない
      const id = this.id;
      this.timer = setTimeout(() => { if (this.id === id) { this.fire("start"); phone.listen(id, this.lang || "en-US"); } }, 250);
    }
    /** 録音に声があるかだけを見て、話し終えたら終わる。書き起こしは、このあと画面が PC に頼む */
    watch() {
      const from = Date.now();
      this.timer = setInterval(() => {
        const spent = Date.now() - from;
        if (!pcHears()) { this.end("audio-capture"); return; }
        const spoke = micRec.voicedSec() >= VOICE;
        if (spoke ? !micRec.voiceWithin(QUIET) || spent > LONGEST : spent > NOBODY) this.end(spoke ? "" : "no-speech");
      }, 100);
    }
    texts(list, final) {
      if (!list.length) return;
      const r = list.slice(0, Math.max(1, this.maxAlternatives)).map((transcript) => ({ transcript, confidence: 0 }));
      r.isFinal = final;
      if (final || this.interimResults) this.fire("result", { resultIndex: 0, results: [r] });
    }
    heard(ev, m) {
      if (ev === "mic") { this.allowed(m.ok); return; }
      if (m.error) { this.end(m.error); return; }
      this.texts(m.texts, m.final);
      if (m.final) this.end(m.texts.length ? "" : "no-speech");
    }
    end(error = "") {
      if (!this.id) return;
      this.id = "";
      clearInterval(this.timer);
      clearTimeout(this.timer);
      if (ear === this) ear = null;
      if (this.phone) { this.phone = false; phone.drop(); }
      if (error) this.fire("error", { error, message: "" });
      this.fire("end");
    }
    stop() { if (this.phone) phone.finish(); else if (this.id) { const id = this.id; setTimeout(() => { if (this.id === id) this.end(); }, 0); } }
    abort() { const id = this.id; if (id) setTimeout(() => { if (this.id === id) this.end("aborted"); }, 0); }
  }
  window.SpeechRecognition = window.webkitSpeechRecognition = NaviRecognition;

  // ───────── 読み上げ(スマホの声) ─────────
  class NaviUtterance extends Target {
    constructor(text = "") {
      super();
      Object.assign(this, { text: String(text), lang: "", voice: null, volume: 1, rate: 1, pitch: 1, onstart: null, onend: null, onerror: null });
    }
  }
  class NaviSynthesis extends Target {
    constructor() { super(); this.onvoiceschanged = null; this.paused = false; this.lines = new Map(); this.list = null; }
    get speaking() { return this.lines.size > 0; }
    get pending() { return this.lines.size > 1; }
    getVoices() {
      if (this.list) return this.list;
      let all = [];
      try { all = JSON.parse(phone.voices()); } catch { /* まだ用意できていない */ }
      const rank = (v) => (v.local ? 0 : 2) + (v.lang === "en-US" ? 0 : 1);
      all.sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
      const seen = {};
      const list = all.map((v) => {
        const n = seen[v.lang] = (seen[v.lang] || 0) + 1;
        return { name: `スマホの声 ${v.lang} ${n}${v.local ? "" : "(通信が要る)"}`, lang: v.lang, voiceURI: "phone:" + v.name, localService: v.local, default: false };
      });
      if (list.length) this.list = list;
      return list;
    }
    speak(u) {
      const id = newId();
      this.lines.set(id, u);
      if (!u.text.trim()) { setTimeout(() => this.said(id, "end"), 0); return; }          // 音を出す許しを得るための空の声
      const uri = (u.voice && u.voice.voiceURI) || "";
      phone.awake();
      phone.say(id, u.text, u.lang || (u.voice && u.voice.lang) || "en-US", uri.startsWith("phone:") ? uri.slice(6) : "", u.rate, u.pitch, u.volume);
    }
    said(id, what) {
      const u = this.lines.get(id);
      if (!u) return;
      if (what !== "start") this.lines.delete(id);
      u.fire(what, { error: what === "error" ? "synthesis-failed" : undefined });
    }
    cancel() {
      const left = [...this.lines.values()];
      this.lines.clear();
      if (left.length) phone.hush();
      setTimeout(() => { for (const u of left) u.fire("error", { error: "canceled" }); }, 0);
    }
    pause() { /* スマホの読み上げは、途中で止めて続きから読むことができない */ }
    resume() { /* 同じ */ }
    changed() { this.list = null; this.fire("voiceschanged"); }
  }
  const synth = new NaviSynthesis();
  window.SpeechSynthesisUtterance = NaviUtterance;
  Object.defineProperty(window, "speechSynthesis", { value: synth, configurable: true });

  // ───────── コピー・保存 ─────────
  Object.defineProperty(navigator, "clipboard", { value: { async writeText(t) { phone.copy(String(t)); } }, configurable: true });
  document.addEventListener("click", (e) => {
    const a = e.target.closest && e.target.closest("a[download]");
    if (!a || !a.href) return;
    e.preventDefault();
    (async () => {
      const r = await window.fetch(a.href);
      if (!r.ok) throw new Error(String(r.status));
      const type = (r.headers.get("content-type") || "").split(";")[0];
      phone.save(a.download || "navi.txt", type, toB64(new Uint8Array(await r.arrayBuffer())));
    })().catch((err) => alert("書き出せませんでした: " + err.message));
  }, true);

  // ───────── アプリから呼ばれるところ ─────────
  function rest() {          // アプリが裏に回った: マイクと声を止め、つながりを休ませる
    asleep = true;
    try { if (state.convMode) setConvMode(false); } catch { /* 会話画面ではない */ }
    try { if (L.listening) L.listening.stop = true; } catch { /* 学習の画面ではない */ }
    try { tts.cancel(); } catch { /* 読み上げのない画面 */ }
    for (const s of streams) s.rest();
  }
  function wake() { asleep = false; for (const s of streams) s.open(); }

  window.NaviApp = Object.freeze({
    on(ev, m) {
      if (ev === "say") synth.said(m.id, m.what);
      else if (ev === "voices") synth.changed();
      else if (ev === "pause") rest();
      else if (ev === "resume") wake();
      else if (ev === "ear" || ev === "mic") { if (ear && ear.id === m.id) ear.heard(ev, m); }
      else { const w = waiting.get(m.id); if (w && w[ev]) w[ev](m); }
    },
    /** 戻るボタン。開いている窓があれば閉じる */
    back() {
      const open = [...document.querySelectorAll("dialog[open]")].pop();
      if (open) open.close();
      return !!open;
    },
  });
})();
