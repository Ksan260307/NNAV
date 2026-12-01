/* 読み上げ。会話画面・設定画面・スマホで共有する。
 *
 * ナビの声は 2 通り:
 *   ブラウザの声 (speechSynthesis)   声・ON/OFF はこのブラウザに保存(端末ごとに声が違う)
 *   PC で作る声 (Kokoro / Piper)      どの声かはプロフィール(PC とスマホで同じ声)。
 *                                     文ができるたびに PC に WAV を頼み(/api/tts)、届いた順に鳴らす。
 *                                     1 文目を鳴らしている間に 2 文目を作るので、待つのは 1 文目だけ
 * 速さ・音量は聞く人の好みなので、どちらの声でも端末ごと。
 * PC の声が使えないとき(モデルがない・PC につながらない)は、その文からブラウザの声で読む。
 */
"use strict";

// 文の終わりに見えても区切らない略語(「Mr. Smith」で切らない)
const TTS_ABBR = /(?:^|[\s(])(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|Prof|vs|No|e\.g|i\.e|a\.m|p\.m)\.$/i;
const TTS_MIN_CHUNK = 24;   // PC の声: これより短い文(「Oh!」など)は次の文とまとめて頼む
const TTS_STICKY = ["not_downloaded", "browser", "unavailable"];   // 設定を変えるまで PC の声を使わない理由

const tts = {
  enabled: store.get("tts", true),
  rate: store.get("rate", 1.0),
  volume: store.get("volume", 1.0),
  voiceURI: store.get("voice", null),
  voice: null,
  voices: [],
  pending: 0,
  buffer: "",
  hold: "",
  onIdle: null,
  onVoices: null,
  onState: null,     // (mode) => void  "speaking" | ""
  onNotice: null,    // (text, err) => void  PC の声が使えず、ブラウザの声に切り替えたとき
  onBlocked: null,   // () => void  まだ画面に触れていないので、ブラウザが音を出させてくれない
  onCtxState: null,  // (state) => void  音の出口の状態が変わった(スマホを裏に回して戻ったときなど)
  readings: [],      // [[書き方, 読み方]] 名前などを読み上げるときの綴り(設定画面で決める)
  // --- PC で作る声 ---
  server: null,      // プロフィールの声の設定 {id, mix, pitch, ...}。ブラウザの声なら null
  ttsPath: "/api/tts",
  owner: "",
  gen: 0,
  queue: [],         // 頼んだ順の文 [{text, rate, gen, ctrl, buf, err, ready, browser}]
  playing: null,     // 鳴らしている音(AudioBufferSourceNode か {browser: true})
  inflight: new Set(),   // 試聴で頼んでいる途中のもの(止めるとき用)
  ctx: null,
  gain: null,
  serverFail: "",    // PC の声が使えない理由(空 = 使える)
  failUntil: 0,      // 一時的な失敗なら、この時刻を過ぎたらもう一度試す

  hasSpeech() { return "speechSynthesis" in window; },
  hasAudio() { return !!(window.AudioContext || window.webkitAudioContext); },
  available() { return this.hasSpeech() || (this.hasAudio() && !!this.server); },
  usingServer() {
    if (!this.server || !this.hasAudio()) return false;
    if (this.serverFail && this.failUntil && Date.now() > this.failUntil) { this.serverFail = ""; this.failUntil = 0; }
    return !this.serverFail;
  },
  /** PC の声を鳴らすのに、もう一度タップが要るか(スマホを裏に回すと止まることがある) */
  needsTap() { return !!this.server && !!this.ctx && this.ctx.state !== "running"; },
  /** いま声を出しているか、出す予定の文があるか */
  isSpeaking() {
    return !!this.playing || this.queue.length > 0
      || (this.hasSpeech() && (speechSynthesis.speaking || speechSynthesis.pending));
  },

  init() {
    if (!this.owner) this.owner = (location.pathname.includes("remote") ? "phone-" : "pc-") + Math.random().toString(36).slice(2, 10);
    if (!this.hasSpeech()) { if (!this.hasAudio()) this.enabled = false; return; }
    const load = () => this.loadVoices();
    load();
    speechSynthesis.addEventListener("voiceschanged", load);
  },
  loadVoices() {
    const all = speechSynthesis.getVoices().filter((v) => /^en[-_]/i.test(v.lang));
    const rank = (v) => (/natural|neural|online/i.test(v.name) ? 0 : /google/i.test(v.name) ? 1 : 2) + (/en[-_]US/i.test(v.lang) ? 0 : 0.5);
    all.sort((a, b) => rank(a) - rank(b));
    this.voices = all;
    this.voice = all.find((v) => v.voiceURI === this.voiceURI) || all[0] || null;
    if (this.onVoices) this.onVoices(all);
  },
  setVoice(uri) {
    this.voiceURI = uri;
    this.voice = this.voices.find((v) => v.voiceURI === uri) || null;
    store.set("voice", uri);
  },
  /** プロフィールの声の設定(サーバから)。"browser" ならブラウザの声で読む */
  setServerVoice(v) {
    const next = v && v.id && v.id !== "browser" ? { ...v } : null;
    if (JSON.stringify(next) !== JSON.stringify(this.server)) { this.serverFail = ""; this.failUntil = 0; }
    this.server = next;
  },
  setRate(r) { this.rate = r; store.set("rate", r); },
  setVolume(v) { this.volume = v; store.set("volume", v); if (this.gain) this.gain.gain.value = v; },
  setEnabled(on) { this.enabled = on; store.set("tts", on); if (!on) this.cancel(); },

  /** 読み方の設定を当てる(Kyohei → Kyo-hey)。画面の文字は変えず、読み上げだけ。 */
  applyReadings(text) {
    for (const [from, to] of this.readings || []) {
      if (!from || !to) continue;
      const esc = from.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      text = text.replace(new RegExp(`(^|[^\\w'])${esc}(?!\\w)`, "gi"), (m, pre) => pre + to);   // Kyohei's も
    }
    return text;
  },

  /** rate を指定すると、その速さで 1 回だけ読む(「ゆっくり聞く」) */
  say(text, rate) {
    text = this.applyReadings((text || "").trim());
    if (!this.enabled || !text) return;
    if (this.usingServer() || this.queue.length || this.playing) {   // 前の文の後ろに並べる
      this.enqueue(text, rate, !this.usingServer());
      return;
    }
    if (!this.hasSpeech()) return;
    this.begin();
    this.speakNow(text, rate, () => this.finishOne());
  },
  begin() {
    this.pending++;
    if (this.onState) this.onState("speaking");
  },
  finishOne() {
    this.pending = Math.max(0, this.pending - 1);
    if (this.pending === 0) {
      if (this.onState) this.onState("");
      if (this.onIdle) { const f = this.onIdle; this.onIdle = null; f(); }
    }
  },
  /** ブラウザの声で 1 文読む。done は読み終えたとき(失敗しても)に 1 回だけ呼ぶ */
  speakNow(text, rate, done) {
    if (!this.hasSpeech()) { done(); return; }
    const u = new SpeechSynthesisUtterance(text);
    u.lang = this.voice ? this.voice.lang : "en-US";
    if (this.voice) u.voice = this.voice;
    u.rate = rate || this.rate;
    u.volume = this.volume;
    let called = false;
    const end = () => { if (!called) { called = true; done(); } };
    u.onend = end;
    u.onerror = end;
    speechSynthesis.speak(u);
  },

  // --- PC で作る声 ------------------------------------------------------
  audio() {
    if (!this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      this.ctx = new AC();
      this.ctx.onstatechange = () => { if (this.onCtxState) this.onCtxState(this.ctx.state); };
      this.gain = this.ctx.createGain();
      this.gain.gain.value = this.volume;
      this.gain.connect(this.ctx.destination);
    }
    return this.ctx;
  },
  enqueue(text, rate, browser) {
    this.begin();
    const job = { text, rate: rate || this.rate, gen: this.gen, ctrl: null, buf: null, err: null, ready: browser, browser };
    this.queue.push(job);
    if (!browser) {
      job.ctrl = new AbortController();
      this.fetchAudio(job).then((b) => { job.buf = b; }, (e) => { job.err = e; })
        .finally(() => { job.ready = true; this.pump(); });
    }
    this.pump();
  },
  /** PC に 1 文ぶんの声を頼む。job.voice があれば、その(保存前の)設定で作る */
  async fetchAudio(job) {
    const body = { text: job.text, rate: job.rate, owner: this.owner, gen: job.gen };
    if (job.voice) { body.voice = job.voice; body.preview = true; }
    const r = await fetch(api(this.ttsPath), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: job.ctrl.signal,
    });
    if (r.status === 204) return null;                    // 止めたので作らなかった
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      const e = new Error(typeof j.detail === "string" ? j.detail : r.statusText);
      e.code = j.code || String(r.status);
      e.pack = j.pack || "";
      throw e;
    }
    const data = await r.arrayBuffer();
    const ctx = this.audio();
    return await new Promise((res, rej) => ctx.decodeAudioData(data, res, rej));
  },
  /** PC の声が使えなかった: 理由を覚えて知らせ、まだ鳴らしていない文はブラウザの声に回す */
  giveUp(err) {
    if (this.serverFail) return;
    this.serverFail = err.code || "error";
    this.failUntil = TTS_STICKY.includes(this.serverFail) ? 0 : Date.now() + 30000;
    for (const j of this.queue) {
      if (!j.browser) { j.browser = true; j.ready = true; if (j.ctrl) j.ctrl.abort(); }
    }
    const why = err instanceof TypeError ? "PC につながりません" : err.message;
    if (this.onNotice) this.onNotice(`PC で作る声が使えないので、ブラウザの声で読みます(${why})`, err);
  },
  /** buf を鳴らす。ブラウザが音を出させてくれない(まだ画面に触れていない)ときは鳴らさずに done */
  async playBuffer(buf, done) {
    const ctx = this.audio();
    const gen = this.gen;
    if (ctx.state !== "running") {
      try { await Promise.race([ctx.resume(), new Promise((r) => setTimeout(r, 800))]); } catch { /* 下で判断 */ }
      if (gen !== this.gen) return;              // 待っている間に止めた
    }
    if (ctx.state !== "running") {
      this.playing = null;
      if (this.onBlocked) this.onBlocked();
      done();
      return;
    }
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.gain);
    this.gain.gain.value = this.volume;
    this.playing = src;
    src.onended = () => { if (this.playing === src) { this.playing = null; done(); } };
    src.start();
  },
  pump() {
    if (this.playing || !this.queue.length) return;
    const job = this.queue[0];
    if (!job.ready) return;
    this.queue.shift();
    const next = () => { this.finishOne(); this.pump(); };
    const failed = job.err && job.err.name !== "AbortError";
    if (failed) this.giveUp(job.err);
    if (job.browser || failed) {
      this.playing = { browser: true };
      this.speakNow(job.text, job.rate, () => { this.playing = null; next(); });
      return;
    }
    if (!job.buf) { next(); return; }
    this.playing = { waiting: true };          // 鳴らし始めるまでの間、次の文を始めない
    this.playBuffer(job.buf, next);
  },
  /** 設定画面の試聴: voice の設定(保存前)で 1 回読む。PC の声が使えなければ例外(ブラウザの声にしない) */
  async preview(text, voice, rate) {
    this.cancel();
    text = this.applyReadings((text || "").trim());
    if (!text) return;
    const job = { text, rate: rate || this.rate, gen: this.gen, ctrl: new AbortController(), voice };
    this.inflight.add(job.ctrl);
    this.begin();
    let buf;
    try {
      buf = await this.fetchAudio(job);
    } catch (e) {
      if (job.gen === this.gen) this.finishOne();
      if (e.name === "AbortError") return;
      throw e;
    } finally {
      this.inflight.delete(job.ctrl);
    }
    if (job.gen !== this.gen) return;            // 待っている間に止めた(cancel が数え直した)
    if (!buf) { this.finishOne(); return; }
    this.playBuffer(buf, () => this.finishOne());
  },

  /** ストリーミング中の文字を受け取り、文が完成するごとに読み上げる。 */
  feed(delta) {
    this.buffer += delta;
    let s;
    while ((s = this.nextSentence()) !== null) this.sayChunk(s);
  },
  nextSentence() {
    const re = /[.!?]+["')\]]*\s+/g;
    let m;
    while ((m = re.exec(this.buffer))) {
      const head = this.buffer.slice(0, m.index + m[0].trimEnd().length);
      if (TTS_ABBR.test(head)) continue;
      this.buffer = this.buffer.slice(m.index + m[0].length);
      return head;
    }
    return null;
  },
  sayChunk(sentence) {
    const s = this.hold ? `${this.hold} ${sentence}` : sentence;
    if (this.usingServer() && s.length < TTS_MIN_CHUNK) { this.hold = s; return; }
    this.hold = "";
    this.say(s);
  },
  flush() {
    const rest = [this.hold, this.buffer.trim()].filter(Boolean).join(" ");
    this.hold = "";
    this.buffer = "";
    this.say(rest);
  },
  cancel() {
    const hadServer = this.queue.some((j) => !j.browser) || this.inflight.size > 0
      || (this.playing && !this.playing.browser);
    this.buffer = "";
    this.hold = "";
    this.pending = 0;
    this.onIdle = null;
    for (const j of this.queue) if (j.ctrl) j.ctrl.abort();
    for (const c of this.inflight) c.abort();
    this.inflight.clear();
    this.queue = [];
    const p = this.playing;
    this.playing = null;
    if (p && p.stop) { p.onended = null; try { p.stop(); } catch { /* もう止まっている */ } }
    this.gen++;
    if (hadServer) {
      fetch(api(this.ttsPath + "/cancel"), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ owner: this.owner, gen: this.gen }),
      }).catch(() => {});
    }
    if (this.hasSpeech()) speechSynthesis.cancel();
    if (this.onState) this.onState("");
  },
  /** スマホのブラウザは、タップの中で一度鳴らさないと後から声を出せない。 */
  unlock() {
    if (this.ctx && this.ctx.state !== "running") this.ctx.resume().catch(() => {});
    if (this.unlocked) return;
    if (!this.hasSpeech() && !this.hasAudio()) return;
    this.unlocked = true;
    if (this.hasSpeech()) {
      const u = new SpeechSynthesisUtterance(" ");
      u.volume = 0;
      speechSynthesis.speak(u);
    }
    if (this.hasAudio()) {
      try {
        const ctx = this.audio();
        if (ctx.state === "suspended") ctx.resume().catch(() => {});
        const src = ctx.createBufferSource();
        src.buffer = ctx.createBuffer(1, 1, 22050);
        src.connect(ctx.destination);
        src.start(0);
      } catch { /* 古いブラウザ */ }
    }
  },
  /** 読み終わったら(読んでいなければすぐ)呼ぶ */
  whenIdle(f) { if (this.pending === 0) f(); else this.onIdle = f; },
};
