/* スマホのコントローラー (remote.html)
 *   大きなボタン = PC のマイク(会話モード)の ON/OFF。聞き取りは PC の会話画面が行う。
 *   ナビの声はこのスマホから出す。読み終えたら PC に知らせ、PC が次の聞き取りを始める。
 *   入力欄から文字でも送れる。各メッセージの「日本語訳」で訳を表示する。
 *   この画面は QR コード経由で開く(合言葉は Cookie に入っている)。
 */
"use strict";

const chatEl = $("chat");
const S = {
  mic: { conv: false, listening: false, busy: false, pc_online: false, seq: 0 },
  want: null,          // タップした直後の希望 { on, seq, until }。PC から新しい状態が届くまで表示に使う
  authed: true,
  speaking: false,
  streamEl: null,      // 返事を受け取り中の吹き出し
  streamId: null,
};

// ---------------------------------------------------------------------------
// 表示
// ---------------------------------------------------------------------------
function scrollDown() { chatEl.scrollTop = chatEl.scrollHeight; }

function addMessage(m) {
  const wrap = el("div", "msg " + (m.role === "assistant" ? "navi" : "user") + (m.proactive ? " proactive" : ""));
  wrap.appendChild(el("div", "bubble", m.text || ""));
  if (m.id) wrap.dataset.id = m.id;
  if (m.ja) wrap.dataset.ja = m.ja;
  if (m.id && m.text) addTranslateButton(wrap);
  chatEl.appendChild(wrap);
  while (chatEl.childElementCount > 60) chatEl.firstElementChild.remove();
  scrollDown();
  return wrap;
}

// ---------------------------------------------------------------------------
// 日本語訳(PC の会話画面と同じ訳を使う。一度訳したものはサーバに残る)
// ---------------------------------------------------------------------------
function addTranslateButton(wrap) {
  if (wrap.querySelector(".act.tr")) return;
  const actions = el("div", "actions");
  const btn = el("button", "act tr", "日本語訳");
  btn.type = "button";
  btn.addEventListener("click", () => toggleTranslation(wrap));
  actions.appendChild(btn);
  wrap.appendChild(actions);
}

async function toggleTranslation(wrap) {
  const btn = wrap.querySelector(".act.tr");
  const box = wrap.querySelector(".ja");
  if (box) {
    box.hidden = !box.hidden;
    btn.classList.toggle("on", !box.hidden);
    return;
  }
  if (!wrap.dataset.ja) {
    btn.disabled = true;
    btn.textContent = "翻訳中…";
    try {
      const j = await post("/api/remote/translate", { id: wrap.dataset.id });
      wrap.dataset.ja = j.ja;
    } catch (e) {
      if (S.authed) toast("翻訳できませんでした: " + e.message);
      return;
    } finally {
      btn.disabled = false;
      btn.textContent = "日本語訳";
    }
  }
  wrap.appendChild(el("div", "ja", wrap.dataset.ja));
  btn.classList.add("on");
  if (wrap === chatEl.lastElementChild) scrollDown();
}

/** PC の状態を受け取る。前に受け取ったものより古い状態(seq が小さい)は使わない。 */
function setMic(m) {
  if (!m) return;
  if ((m.seq || 0) < (S.mic.seq || 0)) return;
  if (S.want && (m.seq || 0) > S.want.seq) S.want = null;   // タップのあとに PC が動いた
  S.mic = m;
}

const PC_ERRORS = {
  "not-allowed": "PC のマイクが許可されていません。PC のブラウザでマイクを許可してください",
  "service-not-allowed": "PC のマイクが許可されていません。PC のブラウザでマイクを許可してください",
  "audio-capture": "PC のマイクが見つかりません。PC にマイクがつながっているか確かめてください",
  "network": "PC が音声認識サービスにつながりません",
  "aborted": "PC の会話画面が裏に隠れていると聞き取れません。PC の会話画面を前に出してください",
};

function render() {
  const b = $("micBtn");
  const want = S.want && Date.now() < S.want.until ? S.want : null;
  if (!want) S.want = null;
  const { listening, busy, pc_online: online } = S.mic;
  const conv = want ? want.on : S.mic.conv;
  let mode = "off", label = "タップして話す", sub = "PC のマイクで聞き取ります";
  if (!S.authed) {
    mode = "dead"; label = "接続できません"; sub = "PC の画面に出ている QR コードを読み取り直してください";
  } else if (!online) {
    mode = "dead"; label = "PC を待っています"; sub = "PC で会話画面を開いたままにしてください";
  } else if (!conv && S.mic.error) {
    label = "タップして話す"; sub = PC_ERRORS[S.mic.error] || `PC で聞き取りを始められませんでした(${S.mic.error})`;
  } else if (conv && listening) {
    mode = "listening"; label = "聞いています"; sub = "話し終えると自動で送ります ・ タップで止める";
  } else if (conv && S.speaking) {
    mode = "waiting"; label = "ナビが話しています"; sub = "話し終えるとまた聞き取ります ・ タップで止める";
  } else if (conv && busy) {
    mode = "waiting"; label = "ナビが考えています"; sub = "タップで止める";
  } else if (conv) {
    mode = "waiting"; label = "会話モード"; sub = S.mic.hidden
      ? "PC の会話画面が裏に隠れています。前に出すと聞き取れます"
      : "まもなく聞き取ります ・ タップで止める";
  }
  b.dataset.mode = mode;
  b.setAttribute("aria-pressed", String(conv));
  $("micLabel").textContent = label;
  $("micSub").textContent = sub;
  $("status").textContent = !S.authed ? "未接続" : online ? "PC と接続中" : "PC の画面が開いていません";
  $("status").classList.toggle("ok", S.authed && online);

  const a = $("avatar");
  a.classList.toggle("listening", conv && listening);
  a.classList.toggle("thinking", busy && !S.speaking);
  a.classList.toggle("speaking", S.speaking);

  const sp = $("speakerBtn");
  sp.textContent = tts.enabled ? "🔊 声" : "🔇 声";
  sp.setAttribute("aria-pressed", String(tts.enabled));
  const banner = $("banner");
  if (tts.enabled && tts.available() && !tts.unlocked) {
    banner.hidden = false;
    banner.textContent = "ナビの声はこのスマホから出ます。一度ボタンをタップすると声が出るようになります。";
  } else {
    banner.hidden = true;
  }
}

// ---------------------------------------------------------------------------
// サーバとのやりとり
// ---------------------------------------------------------------------------
async function post(path, body) {
  const r = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  if (r.status === 401) { S.authed = false; render(); throw new Error("unauthorized"); }
  if (!r.ok) throw new Error(await errorText(r));
  return r.json();
}

/** 心拍。speaker = このスマホから声を出せる状態か(出せない間は PC が読み上げる)。 */
async function hello() {
  try {
    const j = await post("/api/remote/hello", { speaker: tts.enabled && tts.available() && !!tts.unlocked });
    setMic(j.mic);
    render();
  } catch { /* 次の心拍で再試行 */ }
}

async function loadState() {
  const r = await fetch("/api/remote/state");
  if (r.status === 401) { S.authed = false; render(); return false; }
  const j = await r.json();
  S.authed = true;
  $("naviName").textContent = j.name;
  document.title = `${j.name} コントローラー`;
  tts.readings = j.readings || [];
  chatEl.replaceChildren();
  for (const m of j.messages) addMessage(m);
  if (!j.messages.length) chatEl.appendChild(el("div", "sys", "大きなボタンを押して、英語で話しかけてみましょう。"));
  setMic(j.mic);
  render();
  return true;
}

function spoken(id) {
  S.speaking = false;
  render();
  if (id) post("/api/remote/spoken", { id }).catch(() => {});
}

function onEvent(ev) {
  switch (ev.type) {
    case "chat_user":
      S.streamEl = null;
      addMessage({ id: ev.id, role: "user", text: ev.text });
      break;
    case "chat_delta":
      if (!S.streamEl || S.streamId !== ev.id) {
        S.streamEl = addMessage({ id: ev.id, role: "assistant", text: "" });
        S.streamEl.querySelector(".bubble").classList.add("typing");
        S.streamId = ev.id;
      }
      S.streamEl.querySelector(".bubble").textContent += ev.text;
      if (tts.enabled && tts.unlocked) { S.speaking = true; tts.feed(ev.text); }
      scrollDown();
      break;
    case "chat_done": {
      let w = S.streamId === ev.id ? S.streamEl : null;
      if (!w) w = addMessage({ id: ev.id, role: "assistant", text: ev.text });
      const bub = w.querySelector(".bubble");
      bub.classList.remove("typing");
      bub.textContent = ev.text;
      w.dataset.id = ev.id;
      addTranslateButton(w);
      S.streamEl = null;
      if (tts.enabled && tts.unlocked) {
        tts.flush();
        tts.whenIdle(() => spoken(ev.id));
      } else {
        spoken(ev.id);
      }
      break;
    }
    case "chat_error":
      if (S.streamEl) S.streamEl.remove();
      S.streamEl = null;
      addMessage({ role: "assistant", text: ev.message }).classList.add("error");
      break;
    case "proactive":
      addMessage({ id: ev.id, role: "assistant", text: ev.text, proactive: true });
      if (tts.enabled && tts.unlocked && !S.mic.busy) { S.speaking = true; tts.say(ev.text); tts.whenIdle(() => spoken(null)); }
      break;
    case "mic_state":
      setMic(ev);
      break;
    case "profile":
      $("naviName").textContent = ev.name;
      if (ev.readings) tts.readings = ev.readings;
      break;
    default: break;
  }
  render();
}

let es = null;
function connectEvents() {
  if (es) es.close();
  es = new EventSource("/api/remote/events");
  es.onmessage = (m) => onEvent(JSON.parse(m.data));
  es.onerror = () => { $("status").textContent = "再接続中…"; $("status").classList.remove("ok"); };
  es.onopen = () => { loadState(); };
}

// ---------------------------------------------------------------------------
// 操作
// ---------------------------------------------------------------------------
$("micBtn").addEventListener("click", async () => {
  const firstTap = !tts.unlocked;
  tts.unlock();
  if (navigator.vibrate) navigator.vibrate(25);
  if (!S.authed) { location.reload(); return; }
  if (firstTap) hello();
  const shown = S.want && Date.now() < S.want.until ? S.want.on : S.mic.conv;
  const on = !shown;
  if (on && S.speaking) {           // ナビの声を止めて話し始める
    tts.cancel();
    spoken(S.streamId);
  }
  // PC から新しい状態が届くまで(最大 5 秒)、押した結果を先に表示する
  S.want = { on, seq: S.mic.seq || 0, until: Date.now() + 5000 };
  render();
  setTimeout(render, 5100);
  try {
    const j = await post("/api/remote/mic", { on });
    if (!j.mic.pc_online) toast("PC の会話画面が開いていません");
  } catch (e) {
    if (S.authed) toast("送れませんでした: " + e.message);
  }
});

// 入力欄から送る(返事は PC とこのスマホの両方に流れる)
$("textForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("textInput");
  const text = input.value.trim();
  if (!text) return;
  const firstTap = !tts.unlocked;
  tts.unlock();                 // 送信ボタンのタップでも、スマホから声が出せるようになる
  if (firstTap) hello();
  if (S.speaking) { tts.cancel(); spoken(S.streamId); }
  $("sendBtn").disabled = true;
  try {
    await post("/api/remote/chat", { text });
    input.value = "";
    input.blur();               // キーボードを閉じて、返事とボタンを見えるようにする
  } catch (err) {
    if (S.authed) toast(err.message);
  } finally {
    $("sendBtn").disabled = false;
  }
});
// 入力中はマイクボタンを小さくして、チャット欄を広く見せる
$("textInput").addEventListener("focus", () => { document.querySelector(".remote").classList.add("typing"); setTimeout(scrollDown, 300); });
$("textInput").addEventListener("blur", () => document.querySelector(".remote").classList.remove("typing"));

$("speakerBtn").addEventListener("click", () => {
  tts.unlock();
  tts.setEnabled(!tts.enabled);
  if (!tts.enabled && S.speaking) spoken(S.streamId);
  render();
  hello();
});

tts.onState = (mode) => { if (mode === "speaking") { S.speaking = true; render(); } };

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") { hello(); loadState(); }
});
window.addEventListener("pagehide", () => {
  try { navigator.sendBeacon("/api/remote/bye"); } catch { /* ignore */ }
});

(async () => {
  tts.init();
  render();
  if (!(await loadState())) return;
  connectEvents();
  hello();
  setInterval(hello, 15000);
})();
