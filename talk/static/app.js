/* Navi English Talk — ブラウザ側
 *   音声認識: Web Speech API (SpeechRecognition)   ※Chrome / Edge
 *   読み上げ: speechSynthesis。返事を文ごとに区切り、届いた端から読む
 */
"use strict";

const $ = (id) => document.getElementById(id);
const chatEl = $("chat");

const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignore */ } },
};

const state = {
  busy: false,          // 返事待ち
  convMode: false,      // 会話モード(マイク ON)
  listening: false,
  emptyRounds: 0,
  speechLang: "en-US",
  msgEls: new Map(),    // id -> element
};

// ---------------------------------------------------------------------------
// 表示
// ---------------------------------------------------------------------------
function scrollDown() { chatEl.scrollTop = chatEl.scrollHeight; }

function toast(text, ms = 3500) {
  const t = $("toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, ms);
}

function sysLine(text, cls = "") {
  const d = document.createElement("div");
  d.className = "sys " + cls;
  d.textContent = text;
  chatEl.appendChild(d);
  scrollDown();
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** メッセージを 1 件追加する。各メッセージの下に「日本語訳」ボタンを付ける。 */
function addMessage(m) {
  const isNavi = m.role === "assistant";
  const wrap = el("div", "msg " + (isNavi ? "navi" : "user") + (m.proactive ? " proactive" : ""));
  const bubble = el("div", "bubble", m.text || "");
  wrap.appendChild(bubble);

  const actions = el("div", "actions");
  const trBtn = el("button", "act", "日本語訳");
  trBtn.type = "button";
  trBtn.addEventListener("click", () => toggleTranslation(wrap));
  actions.appendChild(trBtn);

  if (isNavi) {
    const say = el("button", "act", "🔊 もう一度");
    say.type = "button";
    say.addEventListener("click", () => { tts.cancel(); tts.say(bubble.textContent); });
    const up = el("button", "act", "👍");
    const down = el("button", "act", "👎");
    up.type = down.type = "button";
    up.title = "いい返事";
    down.title = "いまいち";
    if (m.rating === 1) up.classList.add("on");
    if (m.rating === -1) down.classList.add("on");
    up.addEventListener("click", () => rate(wrap, true, up, down));
    down.addEventListener("click", () => rate(wrap, false, down, up));
    actions.append(say, up, down);
  }
  wrap.appendChild(actions);

  if (m.ja) wrap.dataset.ja = m.ja;
  if (m.id) setMsgId(wrap, m.id);
  chatEl.appendChild(wrap);
  scrollDown();
  return wrap;
}

function setMsgId(wrap, id) {
  wrap.dataset.id = id;
  state.msgEls.set(id, wrap);
}

async function toggleTranslation(wrap) {
  const btn = wrap.querySelector(".actions .act");
  let box = wrap.querySelector(".ja");
  if (box) {                       // 2 回目以降は表示/非表示の切り替え
    box.hidden = !box.hidden;
    btn.classList.toggle("on", !box.hidden);
    return;
  }
  if (wrap.dataset.ja) { showTranslation(wrap, wrap.dataset.ja); return; }
  const id = wrap.dataset.id;
  if (!id) { toast("返事が終わってから押してください"); return; }
  btn.disabled = true;
  btn.textContent = "翻訳中…";
  try {
    const r = await fetch("/api/translate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || r.statusText);
    wrap.dataset.ja = j.ja;
    showTranslation(wrap, j.ja);
  } catch (e) {
    toast("翻訳に失敗しました: " + e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "日本語訳";
  }
}

function showTranslation(wrap, ja) {
  const box = el("div", "ja", ja);
  const actions = wrap.querySelector(".actions");
  wrap.insertBefore(box, actions.nextSibling);
  wrap.querySelector(".actions .act").classList.add("on");
  if (wrap === chatEl.lastElementChild) scrollDown();
}

async function rate(wrap, positive, btn, other) {
  const id = wrap.dataset.id;
  if (!id) return;
  try {
    const r = await fetch("/api/feedback", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, positive }),
    });
    if (!r.ok) throw new Error(r.statusText);
    btn.classList.add("on");
    other.classList.remove("on");
  } catch (e) { toast("送信できませんでした"); }
}

/** 振り返りの結果(添削・覚えたこと)をユーザー発話の下に出す。 */
function showReflection(ev) {
  const wrap = state.msgEls.get(ev.reply_to);
  if (!wrap) return;
  const parts = [];
  for (const c of ev.corrections || []) {
    const fix = el("span", "fix");
    fix.append(el("span", "wrong", c.original), " → ", el("span", "right", c.corrected));
    if (c.explanation) fix.append(el("span", "why", c.explanation));
    parts.push(fix);
  }
  for (const g of ev.good || []) parts.push(el("span", "learned", "👏 いい表現: " + g));
  for (const t of ev.taught || []) parts.push(el("span", "learned", "📘 覚えたい表現: " + t));
  for (const l of ev.learned || []) parts.push(el("span", "learned", "🧠 覚えた: " + l));
  for (const c of ev.changed || []) parts.push(el("span", "learned", "🔁 更新: " + c));
  if (!parts.length) return;
  const note = el("div", "note");
  note.append(...parts);
  wrap.appendChild(note);
  if (wrap.nextElementSibling === chatEl.lastElementChild || wrap === chatEl.lastElementChild) scrollDown();
}

function renderStatus(s) {
  if (!s) return;
  $("naviName").textContent = s.name;
  $("stageBadge").textContent = `Lv.${s.stage.level} ${s.stage.code}`;
  $("stageBadge").title = s.stage.name;
  $("mood").textContent = "気分: " + s.mood.label;
  $("stageNote").textContent = s.stage.note;
  $("progressBar").style.width = Math.round(s.progress * 100) + "%";
  $("statTurns").textContent = s.turns;
  $("statMemory").textContent = s.memory_size;
  $("statBond").textContent = Math.round(s.mood.bond);
  $("statLevel").textContent = s.level === "unknown" ? "-" : s.level;
  $("nextStage").textContent = s.next
    ? `次: ${s.next.code}(${s.next.name}) — 会話 ${s.next.need_turns} / 記憶 ${s.next.need_memory} / 親密度 ${s.next.need_bond} で到達`
    : "最終段階に到達しました。";
  $("selfDesc").textContent = s.self_description || "まだ何者でもない。話すほど個性が育ちます。";

  fillList($("traits"), s.traits, (t) => t);
  fillList($("taught"), s.taught, (t) => t);
  fillList($("facts"), s.facts, (f) => {
    const li = document.createDocumentFragment();
    li.append(el("span", "k", (f.subject === "navi" ? "ナビの" : "あなたの") + f.key.replace(/_/g, " ") + ": "), f.value);
    if (f.previous && f.previous.length) li.append(" ", el("span", "prev", "(前: " + f.previous.slice(-1)[0] + ")"));
    return li;
  });
  fillList($("mistakes"), s.mistakes, (m) => {
    const li = document.createDocumentFragment();
    li.append(m.pattern + " ×" + Math.round(m.count) + ": ", el("span", "wrong", m.wrong), " → ", el("span", "right", m.right));
    return li;
  });
  fillList($("episodes"), (s.episodes || []).slice().reverse(), (e) => e.summary);
}

function fillList(ul, items, render) {
  ul.replaceChildren();
  if (!items || !items.length) {
    const li = el("li", "empty", "まだありません");
    ul.appendChild(li);
    return;
  }
  for (const it of items) {
    const li = document.createElement("li");
    li.append(render(it));
    ul.appendChild(li);
  }
}

function setAvatar(mode) {
  const a = $("avatar");
  a.classList.toggle("speaking", mode === "speaking");
  a.classList.toggle("thinking", mode === "thinking");
  a.classList.toggle("listening", mode === "listening");
}

// ---------------------------------------------------------------------------
// 読み上げ
// ---------------------------------------------------------------------------
const tts = {
  enabled: store.get("tts", true),
  rate: store.get("rate", 1.0),
  voiceURI: store.get("voice", null),
  voice: null,
  pending: 0,
  buffer: "",
  onIdle: null,

  init() {
    if (!("speechSynthesis" in window)) { this.enabled = false; $("ttsToggle").disabled = true; return; }
    const load = () => this.loadVoices();
    load();
    speechSynthesis.addEventListener("voiceschanged", load);
  },
  loadVoices() {
    const all = speechSynthesis.getVoices().filter((v) => /^en[-_]/i.test(v.lang));
    const sel = $("voiceSelect");
    sel.replaceChildren();
    const rank = (v) => (/natural|neural|online/i.test(v.name) ? 0 : /google/i.test(v.name) ? 1 : 2) + (/en[-_]US/i.test(v.lang) ? 0 : 0.5);
    all.sort((a, b) => rank(a) - rank(b));
    for (const v of all) {
      const o = el("option", "", `${v.name} (${v.lang})`);
      o.value = v.voiceURI;
      sel.appendChild(o);
    }
    this.voice = all.find((v) => v.voiceURI === this.voiceURI) || all[0] || null;
    if (this.voice) sel.value = this.voice.voiceURI;
  },
  say(text) {
    text = (text || "").trim();
    if (!this.enabled || !text || !("speechSynthesis" in window)) return;
    const u = new SpeechSynthesisUtterance(text);
    u.lang = this.voice ? this.voice.lang : "en-US";
    if (this.voice) u.voice = this.voice;
    u.rate = this.rate;
    this.pending++;
    setAvatar("speaking");
    const end = () => {
      this.pending = Math.max(0, this.pending - 1);
      if (this.pending === 0) { setAvatar(""); if (this.onIdle) { const f = this.onIdle; this.onIdle = null; f(); } }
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
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    setAvatar("");
  },
  /** 読み終わったら(読んでいなければすぐ)呼ぶ */
  whenIdle(f) { if (this.pending === 0) f(); else this.onIdle = f; },
};

// ---------------------------------------------------------------------------
// 音声認識
// ---------------------------------------------------------------------------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null;
let finalText = "";

function setupRecognition() {
  if (!SR) {
    $("micBtn").disabled = true;
    $("hint").textContent = "このブラウザは音声認識に対応していません。Chrome か Edge で開くとマイクが使えます(テキスト入力は使えます)。";
    return;
  }
  rec = new SR();
  rec.interimResults = true;
  rec.continuous = false;   // 話し終えて間が空いたら区切る
  rec.maxAlternatives = 1;

  rec.onstart = () => { state.listening = true; finalText = ""; updateMic(); setAvatar("listening"); };
  rec.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) finalText += r[0].transcript;
      else interim += r[0].transcript;
    }
    const box = $("interim");
    box.hidden = false;
    box.textContent = (finalText + " " + interim).trim() || "…";
  };
  rec.onerror = (e) => {
    if (e.error === "not-allowed" || e.error === "service-not-allowed") {
      state.convMode = false;
      toast("マイクの使用が許可されていません。ブラウザのアドレスバーから許可してください。", 6000);
    } else if (e.error === "network") {
      toast("音声認識サービスに接続できません。");
    }
  };
  rec.onend = () => {
    state.listening = false;
    $("interim").hidden = true;
    setAvatar("");
    const text = finalText.trim();
    finalText = "";
    if (text) {
      state.emptyRounds = 0;
      send(text, "voice");
    } else if (state.convMode && !state.busy) {
      // 何も聞こえなかった。しばらく続いたら一時停止する
      state.emptyRounds++;
      if (state.emptyRounds >= 4) {
        state.convMode = false;
        state.emptyRounds = 0;
        toast("しばらく声が聞こえなかったので、マイクを止めました。");
      } else {
        setTimeout(listen, 250);
      }
    }
    updateMic();
  };
}

function listen() {
  if (!rec || state.listening || state.busy || !state.convMode) return;
  rec.lang = state.speechLang;
  try { rec.start(); } catch { /* すでに開始している */ }
}

function updateMic() {
  const b = $("micBtn");
  b.classList.toggle("active", state.convMode && state.listening);
  b.classList.toggle("paused", state.convMode && !state.listening);
  b.title = state.convMode ? "会話モードを終了" : "話しかける";
}

$("micBtn").addEventListener("click", () => {
  if (state.convMode) {
    state.convMode = false;
    if (state.listening) rec.abort();
    updateMic();
    return;
  }
  state.convMode = true;
  state.emptyRounds = 0;
  tts.cancel();               // ナビが話している途中でも割り込める
  updateMic();
  listen();
});

// ---------------------------------------------------------------------------
// 送信と受信
// ---------------------------------------------------------------------------
async function send(text, source) {
  text = text.trim();
  if (!text || state.busy) return;
  state.busy = true;
  $("sendBtn").disabled = true;
  if (state.listening) rec.abort();
  tts.cancel();

  const userEl = addMessage({ role: "user", text });
  let naviEl = null;
  let bubble = null;
  setAvatar("thinking");

  try {
    const r = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, source }),
    });
    if (!r.ok || !r.body) throw new Error((await r.text()) || r.statusText);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of chunk.split("\n")) {
          if (!line.startsWith("data: ")) continue;
          const ev = JSON.parse(line.slice(6));
          if (ev.type === "user") {
            setMsgId(userEl, ev.id);
          } else if (ev.type === "delta") {
            if (!naviEl) {
              naviEl = addMessage({ role: "assistant", text: "" });
              bubble = naviEl.querySelector(".bubble");
              bubble.classList.add("typing");
            }
            bubble.textContent += ev.text;
            tts.feed(ev.text);
            scrollDown();
          } else if (ev.type === "done") {
            if (!naviEl) naviEl = addMessage({ role: "assistant", text: ev.text });
            naviEl.querySelector(".bubble").classList.remove("typing");
            naviEl.querySelector(".bubble").textContent = ev.text;
            setMsgId(naviEl, ev.id);
            tts.flush();
            if ($("autoTrToggle").checked) toggleTranslation(naviEl);
          } else if (ev.type === "error") {
            const e = addMessage({ role: "assistant", text: ev.message });
            e.classList.add("error");
            e.querySelector(".actions").remove();
          }
        }
      }
    }
  } catch (e) {
    const err = addMessage({ role: "assistant", text: "接続できませんでした: " + e.message });
    err.classList.add("error");
    err.querySelector(".actions").remove();
  } finally {
    if (bubble) bubble.classList.remove("typing");
    state.busy = false;
    $("sendBtn").disabled = false;
    if (!tts.pending) setAvatar("");
    // 会話モードなら、ナビが話し終えてから次を聞き取る(自分の声を拾わないため)
    if (state.convMode) tts.whenIdle(() => setTimeout(listen, 200));
  }
}

$("textForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = $("textInput");
  const text = input.value;
  if (!text.trim() || state.busy) return;
  input.value = "";
  send(text, "text");
});

function connectEvents() {
  const es = new EventSource("/api/events");
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    switch (ev.type) {
      case "reflection": showReflection(ev); break;
      case "status": renderStatus(ev.status); break;
      case "stage_up":
        sysLine(`✨ ナビが成長しました → Lv.${ev.level} ${ev.code}(${ev.name}): ${ev.note}`, "up");
        break;
      case "proactive": {
        const w = addMessage({ id: ev.id, role: "assistant", text: ev.text, proactive: true });
        if (!state.busy) tts.say(ev.text);
        void w;
        break;
      }
      case "notice": sysLine(ev.message); break;
      default: break;
    }
  };
}

// ---------------------------------------------------------------------------
// 設定・初期化
// ---------------------------------------------------------------------------
const isWide = () => window.innerWidth > 820;
function setPanel(open) {
  $("panel").hidden = !open;
  if (isWide()) store.set("panel", open);   // スマホでは覆いかぶさるので覚えない
}
$("panelToggle").addEventListener("click", () => setPanel($("panel").hidden));
$("panelClose").addEventListener("click", () => setPanel(false));
$("ttsToggle").checked = tts.enabled;
$("ttsToggle").addEventListener("change", (e) => { tts.enabled = e.target.checked; store.set("tts", tts.enabled); if (!tts.enabled) tts.cancel(); });
$("autoTrToggle").checked = store.get("autoTr", false);
$("autoTrToggle").addEventListener("change", (e) => store.set("autoTr", e.target.checked));
$("rateInput").value = tts.rate;
$("rateLabel").textContent = Number(tts.rate).toFixed(2);
$("rateInput").addEventListener("input", (e) => { tts.rate = Number(e.target.value); $("rateLabel").textContent = tts.rate.toFixed(2); store.set("rate", tts.rate); });
$("voiceSelect").addEventListener("change", (e) => {
  tts.voiceURI = e.target.value;
  tts.voice = speechSynthesis.getVoices().find((v) => v.voiceURI === tts.voiceURI) || null;
  store.set("voice", tts.voiceURI);
  tts.cancel();
  tts.say("Hi! This is how I sound now.");
});
$("sleepBtn").addEventListener("click", async () => {
  const b = $("sleepBtn");
  b.disabled = true;
  b.textContent = "眠っています…";
  try {
    const r = await fetch("/api/sleep", { method: "POST" });
    const j = await r.json();
    if (!j.ok) toast("整理する新しい会話がまだありません。");
  } catch { toast("失敗しました"); }
  b.disabled = false;
  b.textContent = "いま眠らせる(記憶を整理)";
});

async function init() {
  if (isWide() && store.get("panel", true)) $("panel").hidden = false;
  tts.init();
  setupRecognition();
  try {
    const r = await fetch("/api/state");
    const j = await r.json();
    state.speechLang = j.speech.lang || "en-US";
    if (!store.get("rate", null)) { tts.rate = j.speech.rate || 1; $("rateInput").value = tts.rate; }
    renderStatus(j.status);
    for (const m of j.messages) addMessage(m);
    if (!j.messages.length) sysLine("はじめまして。マイクを押して、英語で話しかけてみましょう。例: \"Hi! My name is ...\"");
  } catch (e) {
    sysLine("サーバに接続できません。talk_main.py が動いているか確認してください。");
  }
  connectEvents();
}

init();
