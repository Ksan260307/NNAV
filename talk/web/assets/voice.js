/* 読み上げ (speechSynthesis)。会話画面と設定画面で共有する。
 * 設定(声・速さ・ON/OFF)はこのブラウザの localStorage に保存する。
 */
"use strict";

const tts = {
  enabled: store.get("tts", true),
  rate: store.get("rate", 1.0),
  volume: store.get("volume", 1.0),
  voiceURI: store.get("voice", null),
  voice: null,
  voices: [],
  pending: 0,
  buffer: "",
  onIdle: null,
  onVoices: null,
  onState: null,     // (mode) => void  "speaking" | ""
  readings: [],      // [[書き方, 読み方]] 名前などを読み上げるときの綴り(設定画面で決める)

  available() { return "speechSynthesis" in window; },
  init() {
    if (!this.available()) { this.enabled = false; return; }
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
  setRate(r) { this.rate = r; store.set("rate", r); },
  setVolume(v) { this.volume = v; store.set("volume", v); },
  setEnabled(on) { this.enabled = on; store.set("tts", on); if (!on) this.cancel(); },

  /** 読み方の設定を当てる(Kyohei → Kyo-hey)。画面の文字は変えず、読み上げだけ。 */
  applyReadings(text) {
    for (const [from, to] of this.readings || []) {
      if (!from || !to) continue;
      const esc = from.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      text = text.replace(new RegExp(`(^|[^\\w'])${esc}(?![\\w'])`, "gi"), (m, pre) => pre + to);
    }
    return text;
  },
  /** rate を指定すると、その速さで 1 回だけ読む(「ゆっくり聞く」) */
  say(text, rate) {
    text = this.applyReadings((text || "").trim());
    if (!this.enabled || !text || !this.available()) return;
    const u = new SpeechSynthesisUtterance(text);
    u.lang = this.voice ? this.voice.lang : "en-US";
    if (this.voice) u.voice = this.voice;
    u.rate = rate || this.rate;
    u.volume = this.volume;
    this.pending++;
    if (this.onState) this.onState("speaking");
    const end = () => {
      this.pending = Math.max(0, this.pending - 1);
      if (this.pending === 0) {
        if (this.onState) this.onState("");
        if (this.onIdle) { const f = this.onIdle; this.onIdle = null; f(); }
      }
    };
    u.onend = end;
    u.onerror = end;
    speechSynthesis.speak(u);
  },
  /** ストリーミング中の文字を受け取り、文が完成するごとに読み上げる。 */
  feed(delta) {
    this.buffer += delta;
    const re = /^([\s\S]*?[.!?]+["')\]]*)\s+/;
    let m;
    while ((m = this.buffer.match(re))) {
      this.say(m[1]);
      this.buffer = this.buffer.slice(m[0].length);
    }
  },
  flush() { const rest = this.buffer; this.buffer = ""; this.say(rest); },
  cancel() {
    this.buffer = "";
    this.pending = 0;
    this.onIdle = null;
    if (this.available()) speechSynthesis.cancel();
    if (this.onState) this.onState("");
  },
  /** スマホのブラウザは、タップの中で一度話させないと後から読み上げられない。 */
  unlock() {
    if (this.unlocked || !this.available()) return;
    this.unlocked = true;
    const u = new SpeechSynthesisUtterance(" ");
    u.volume = 0;
    speechSynthesis.speak(u);
  },
  /** 読み終わったら(読んでいなければすぐ)呼ぶ */
  whenIdle(f) { if (this.pending === 0) f(); else this.onIdle = f; },
};
