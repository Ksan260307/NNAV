/* スマホのコントローラー (remote.html)
 *   大きなボタン = PC のマイク(会話モード)の ON/OFF。聞き取りは PC の会話画面が行う。
 *   ナビの声はこのスマホから出す。読み終えたら PC に知らせ、PC が次の聞き取りを始める。
 *   入力欄・よく使う一言から文字でも送れる。返事には 訳 / もう一度聞く / ゆっくり / 👍👎。
 *   PC が聞き取り中の文字は字幕として出し、添削(振り返り)も自分の発言の下に出す。
 *   この画面は QR コード経由で開く(合言葉は Cookie に入っている)。
 *   表示・合図の設定はこのスマホの localStorage に保存する。
 */
"use strict";

const chatEl = $("chat");
const MAX_MSGS = 200;
const DEFAULT_QUICK = [
  "Sorry, can you say that again?",
  "Could you speak more slowly?",
  "What does that mean?",
  "How do you say it in English?",
  "Let's change the topic.",
  "That's interesting!",
];
const DEFAULT_SETTINGS = {
  font: "m", mic: "l", theme: "auto", autoTr: false, notes: true, quick: true,
  quickList: DEFAULT_QUICK.join("\n"), vibrate: true, sound: false,
};

const S = {
  mic: { conv: false, listening: false, busy: false, pc_online: false, seq: 0 },
  want: null,          // タップした直後の希望 { on, seq, until }。PC から新しい状態が届くまで表示に使う
  authed: true,
  net: true,           // サーバに届いている
  lastOk: 0,
  speaking: false,
  readingEl: null,     // 読み上げ中の吹き出し
  streamEl: null,      // 返事を受け取り中の吹き出し
  streamId: null,
  pending: null,       // 送信中の自分の吹き出し
  lastSent: "",
  atBottom: true,
  more: false,
  loading: null,
  listenStart: 0,
  wasListening: false,
  lastTap: 0,
  status: { mood: "", stage: "", level: 0, busy: false },
  set: { ...DEFAULT_SETTINGS, ...store.get("remoteSettings", {}) },
};

// ---------------------------------------------------------------------------
// 設定(このスマホ)
// ---------------------------------------------------------------------------
function applySettings() {
  const app = $("app");
  app.dataset.font = S.set.font;
  app.dataset.mic = S.set.mic;
  const root = document.documentElement;
  if (S.set.theme === "auto") root.removeAttribute("data-theme"); else root.dataset.theme = S.set.theme;
  for (const m of document.querySelectorAll('meta[name="theme-color"]')) {
    const darkMeta = m.media.includes("dark");
    const dark = S.set.theme === "auto" ? darkMeta : S.set.theme === "dark";
    m.setAttribute("content", dark ? "#0f1420" : "#f4f6fb");
  }
  chatEl.classList.toggle("hide-notes", !S.set.notes);
  renderQuick();
}

function saveSettings() { store.set("remoteSettings", S.set); applySettings(); }

function fillSettings() {
  $("setFont").value = S.set.font;
  $("setMic").value = S.set.mic;
  $("setTheme").value = S.set.theme;
  $("setAutoTr").checked = S.set.autoTr;
  $("setNotes").checked = S.set.notes;
  $("setQuick").checked = S.set.quick;
  $("setQuickList").value = S.set.quickList;
  $("setVibrate").checked = S.set.vibrate;
  $("setSound").checked = S.set.sound;
  $("rateInput").value = tts.rate;
  $("rateOut").textContent = Number(tts.rate).toFixed(2);
  $("volInput").value = tts.volume;
  $("volOut").textContent = `${Math.round(tts.volume * 100)}%`;
}

const BIND = { setFont: "font", setMic: "mic", setTheme: "theme", setAutoTr: "autoTr", setNotes: "notes",
  setQuick: "quick", setQuickList: "quickList", setVibrate: "vibrate", setSound: "sound" };
for (const [id, key] of Object.entries(BIND)) {
  $(id).addEventListener(id === "setQuickList" ? "input" : "change", (e) => {
    S.set[key] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
    saveSettings();
  });
}
$("settingsReset").addEventListener("click", () => {
  S.set = { ...DEFAULT_SETTINGS };
  tts.setRate(1);
  tts.setVolume(1);
  saveSettings();
  fillSettings();
  toast("設定を初期値に戻しました");
});
$("reloadBtn").addEventListener("click", () => location.reload());
$("settingsBtn").addEventListener("click", () => { fillSettings(); $("settingsDlg").showModal(); });
$("helpBtn").addEventListener("click", () => $("helpDlg").showModal());
$("helpDlg").addEventListener("close", () => store.set("remoteHelpSeen", true));

function vibrate(pattern) {
  // 一度も画面に触れていないうちは振動できない(ブラウザの決まり)
  const touched = !navigator.userActivation || navigator.userActivation.hasBeenActive;
  if (S.set.vibrate && navigator.vibrate && touched) navigator.vibrate(pattern);
}

let audioCtx = null;
function beep() {
  if (!S.set.sound) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const o = audioCtx.createOscillator(), g = audioCtx.createGain();
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.0001, audioCtx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.15, audioCtx.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.18);
    o.connect(g).connect(audioCtx.destination);
    o.start();
    o.stop(audioCtx.currentTime + 0.2);
  } catch { /* 音が出せない環境 */ }
}

// ---------------------------------------------------------------------------
// 表示: メッセージ
// ---------------------------------------------------------------------------
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

function scrollDown(force = false) {
  if (!force && !S.atBottom) { $("newerBtn").hidden = false; return; }
  chatEl.scrollTo({ top: chatEl.scrollHeight, behavior: reduceMotion || force ? "auto" : "smooth" });
  $("newerBtn").hidden = true;
}
chatEl.addEventListener("scroll", () => {
  S.atBottom = chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 60;
  if (S.atBottom) $("newerBtn").hidden = true;
});
$("newerBtn").addEventListener("click", () => { S.atBottom = true; scrollDown(true); });

const fmtTime = (ts) => new Date(ts * 1000).toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" });
const dayKey = (ts) => new Date(ts * 1000).toDateString();
function dayLabel(ts) {
  const d = new Date(ts * 1000), today = new Date(), y = new Date();
  y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "今日";
  if (d.toDateString() === y.toDateString()) return "昨日";
  return d.toLocaleDateString("ja-JP", { month: "long", day: "numeric", weekday: "short" });
}

/** メッセージの要素を作る(追加はしない) */
function buildMessage(m) {
  const navi = m.role === "assistant";
  const wrap = el("div", "msg " + (navi ? "navi" : "user") + (m.proactive ? " proactive" : ""));
  wrap.dataset.role = m.role;
  if (m.source) wrap.dataset.source = m.source;
  if (m.proactive) wrap.appendChild(el("span", "r-from", m.kindJa ? `ナビから・${m.kindJa}` : "ナビから"));
  wrap.appendChild(el("div", "bubble", m.text || ""));
  if (m.id) wrap.dataset.id = m.id;
  if (m.ja) wrap.dataset.ja = m.ja;
  const ts = m.ts || Date.now() / 1000;
  wrap.dataset.ts = ts;
  wrap.appendChild(el("span", "r-time", fmtTime(ts)));
  if (m.id && m.text) addActions(wrap, m.rating);
  return wrap;
}

function addMessage(m) {
  const wrap = buildMessage(m);
  const last = lastMsg();
  if (!last || dayKey(Number(last.dataset.ts)) !== dayKey(Number(wrap.dataset.ts))) {
    chatEl.appendChild(el("div", "r-day", dayLabel(Number(wrap.dataset.ts))));
  }
  chatEl.appendChild(wrap);
  trimMessages();
  scrollDown();
  return wrap;
}

function trimMessages() {
  while (chatEl.querySelectorAll(".msg").length > MAX_MSGS) {
    const first = chatEl.querySelector(".msg");
    while (chatEl.firstElementChild !== first) chatEl.firstElementChild.remove();
    first.remove();
    S.more = true;
  }
  renderMoreBtn();
}

function renderMoreBtn() {
  let b = $("moreBtn");
  if (!S.more) { if (b) b.remove(); return; }
  if (!b) {
    b = el("button", "r-more", "前の会話を読む");
    b.id = "moreBtn";
    b.type = "button";
    b.addEventListener("click", loadOlder);
  }
  chatEl.prepend(b);
}

async function loadOlder() {
  const first = chatEl.querySelector(".msg[data-id]");
  if (!first) return;
  const b = $("moreBtn");
  b.disabled = true;
  b.textContent = "読み込み中…";
  try {
    const r = await api2("GET", `/api/remote/history?before=${encodeURIComponent(first.dataset.id)}&n=30`);
    const h0 = chatEl.scrollHeight;
    const frag = document.createDocumentFragment();
    let prevDay = "";
    for (const m of r.messages) {
      const w = buildMessage(m);
      const k = dayKey(Number(w.dataset.ts));
      if (k !== prevDay) { frag.appendChild(el("div", "r-day", dayLabel(Number(w.dataset.ts)))); prevDay = k; }
      frag.appendChild(w);
    }
    // 今の先頭の日付の区切りが、足した分と同じ日なら消す
    const sep = first.previousElementSibling;
    if (sep && sep.classList.contains("r-day") && prevDay === dayKey(Number(first.dataset.ts))) sep.remove();
    (sep && sep.isConnected ? sep : first).before(frag);
    S.more = r.more;
    renderMoreBtn();
    chatEl.scrollTop += chatEl.scrollHeight - h0;   // 読んでいた位置を保つ
  } catch (e) {
    toast("読み込めませんでした: " + e.message);
  } finally {
    if ($("moreBtn")) { $("moreBtn").disabled = false; $("moreBtn").textContent = "前の会話を読む"; }
  }
}

// ---------------------------------------------------------------------------
// メッセージの操作: 訳 / もう一度聞く / ゆっくり / コピー / 👍👎
// ---------------------------------------------------------------------------
function actBtn(label, title, fn, cls = "") {
  const b = el("button", ("act " + cls).trim(), label);
  b.type = "button";
  b.title = title;
  b.setAttribute("aria-label", title);
  b.addEventListener("click", fn);
  return b;
}

function addActions(wrap, rating) {
  if (wrap.querySelector(".actions")) return;
  const actions = el("div", "actions");
  const text = () => wrap.querySelector(".bubble").textContent;
  if (wrap.dataset.role === "assistant") {
    actions.append(
      actBtn("訳", "日本語訳", () => toggleTranslation(wrap), "tr"),
      actBtn("🔊", "もう一度聞く", () => replay(wrap)),
      actBtn("🐢", "ゆっくり聞く", () => replay(wrap, 0.7)),
      actBtn("📋", "コピー", () => copyText(text())),
      actBtn("👍", "よかった", () => rate(wrap, true), "up" + (rating === 1 ? " on" : "")),
      actBtn("👎", "いまいち", () => rate(wrap, false), "down" + (rating === -1 ? " on" : "")),
    );
  } else {
    actions.append(actBtn("📋", "コピー", () => copyText(text())));
    if (wrap.dataset.source === "voice") actions.append(actBtn("🎧 直す", "聞き間違いを直す", () => fixHearing(wrap)));
  }
  const time = wrap.querySelector(".r-time");
  wrap.insertBefore(actions, time);
  actions.appendChild(time);              // 時刻はボタンと同じ行に(縦の場所を取らない)
}

/** 吹き出しの下(ボタンの行の上)に差し込む */
function insertUnder(wrap, node) {
  const anchor = wrap.querySelector(":scope > .actions") || wrap.querySelector(":scope > .r-time");
  wrap.insertBefore(node, anchor);
}

/** 声で送った発言の聞き間違いを直す(直した言葉は聞き取りの辞書に覚える) */
async function fixHearing(wrap) {
  const bubble = wrap.querySelector(".bubble");
  const text = prompt("本当に言った文に直してください(直した言葉は辞書に覚えます)", bubble.textContent);
  if (text === null || !text.trim() || text.trim() === bubble.textContent.trim()) return;
  try {
    const j = await post("/api/remote/fix", { id: wrap.dataset.id, text: text.trim() });
    bubble.textContent = j.text;
    const old = wrap.querySelector(".heard-fix");
    if (old) old.remove();
    insertUnder(wrap, el("div", "heard-fix", j.learned.length
      ? "🎧 覚えました: " + j.learned.map(([h, m]) => `${h} → ${m}`).join("、") : "🎧 直しました"));
  } catch (e) { toast("直せませんでした: " + e.message); }
}

function replay(wrap, rate) {
  unlockVoice();
  const was = tts.enabled;
  tts.enabled = true;
  tts.cancel();
  markReading(wrap);
  tts.say(wrap.querySelector(".bubble").textContent, rate);
  tts.whenIdle(() => markReading(null));
  tts.enabled = was;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("コピーしました");
    return;
  } catch { /* http では使えないことがある */ }
  const ta = el("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand("copy"); toast("コピーしました"); } catch { toast("コピーできませんでした"); }
  ta.remove();
}

async function rate(wrap, positive) {
  try {
    await post("/api/remote/feedback", { id: wrap.dataset.id, positive });
    wrap.querySelector(".act.up").classList.toggle("on", positive);
    wrap.querySelector(".act.down").classList.toggle("on", !positive);
    vibrate(15);
    toast(positive ? "👍 ナビに伝えました" : "👎 ナビに伝えました");
  } catch (e) { toast("伝えられませんでした: " + e.message); }
}

// 日本語訳(PC の会話画面と同じ訳を使う。一度訳したものはサーバに残る)
async function toggleTranslation(wrap) {
  const btn = wrap.querySelector(".act.tr");
  if (!btn) return;
  const box = wrap.querySelector(".ja");
  if (box) {
    box.hidden = !box.hidden;
    btn.classList.toggle("on", !box.hidden);
    btn.textContent = box.hidden ? "訳" : "訳を隠す";
    return;
  }
  if (!wrap.dataset.ja) {
    btn.disabled = true;
    btn.textContent = "翻訳中…";
    try {
      const j = await post("/api/remote/translate", { id: wrap.dataset.id });
      wrap.dataset.ja = j.ja;
    } catch (e) {
      btn.textContent = "訳";
      if (S.authed) toast("翻訳できませんでした: " + e.message);
      return;
    } finally {
      btn.disabled = false;
    }
  }
  insertUnder(wrap, el("div", "ja", wrap.dataset.ja));
  btn.classList.add("on");
  btn.textContent = "訳を隠す";
  if (wrap === lastMsg()) scrollDown();
}

function lastMsg() { const all = chatEl.querySelectorAll(".msg"); return all[all.length - 1] || null; }
const msgById = (id) => chatEl.querySelector(`.msg[data-id="${CSS.escape(id)}"]`);

function markReading(wrap) {
  if (S.readingEl) S.readingEl.classList.remove("reading");
  S.readingEl = wrap;
  if (wrap) wrap.classList.add("reading");
}

/** 聞き取りの辞書で直したとき(PC と同じ表示) */
function showHeardFix(wrap, fixed) {
  if (!fixed || !fixed.length) return;
  insertUnder(wrap, el("div", "heard-fix", "🎧 " + fixed.map(([h, w]) => `${h} → ${w}`).join("、") + " に直しました"));
}

/** 添削(振り返り)を自分の発言の下に出す。折りたたみで、タップで開く */
function showReflection(ev) {
  const wrap = msgById(ev.reply_to || "");
  if (!wrap) return;
  const items = [];
  for (const c of ev.corrections || []) {
    const fix = el("span", "fix");
    fix.append(el("span", "wrong", c.original), " → ", el("span", "right", c.corrected));
    if (c.explanation) fix.append(el("span", "why", c.explanation));
    items.push(fix);
  }
  for (const g of ev.good || []) items.push(el("span", "learned", "👏 いい表現: " + g));
  for (const t of ev.taught || []) items.push(el("span", "learned", "📘 覚えたい表現: " + t));
  const mastery = ev.mastery || [];
  for (const m of mastery) {
    items.push(el("span", "learned", m.mastered ? `🏆 克服しました: ${m.pattern}`
      : `✅ 正しく使えました: ${m.pattern}(続けて ${m.streak}/${m.need} 回)`));
  }
  if (!items.length) return;
  const n = (ev.corrections || []).length, good = (ev.good || []).length;
  const det = el("details", "note r-note");
  det.appendChild(el("summary", "", [n ? `✏️ 直し方 ${n} 件` : "", good ? `👏 いい表現 ${good}` : "",
    (ev.taught || []).length ? "📘 表現" : "",
    mastery.length ? (mastery.some((m) => m.mastered) ? "🏆 克服" : "✅ 正しく使えた") : ""].filter(Boolean).join(" ・ ")));
  det.append(...items);
  det.open = n === 1;
  insertUnder(wrap, det);
  if (wrap === lastMsg() || wrap.nextElementSibling === lastMsg()) scrollDown();
}

// ---------------------------------------------------------------------------
// 表示: 状態
// ---------------------------------------------------------------------------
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
  "network": "PC が音声認識サービスにつながりません。PC のネットワークを確かめてください",
  "aborted": "PC の会話画面が裏に隠れていると聞き取れません。PC の会話画面を前に出してください",
  "language-not-supported": "PC のブラウザが英語の聞き取りに対応していません。Chrome か Edge で開いてください",
  "bad-grammar": "PC の聞き取りの設定に問題があります。PC の会話画面を読み込み直してください",
};

const fmtSec = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

function render() {
  const b = $("micBtn");
  const want = S.want && Date.now() < S.want.until ? S.want : null;
  if (!want && S.want) {
    // 押してから 5 秒たっても PC の状態が追いつかない
    if (S.want.on !== S.mic.conv && S.mic.pc_online) toast("PC が応答しません。PC の会話画面を確かめてください");
    S.want = null;
  }
  const { listening, busy, pc_online: online } = S.mic;
  const conv = want ? want.on : S.mic.conv;
  // 聞き取りの開始を知らせる(振動・音)と、経過時間
  const nowListening = conv && listening;
  if (nowListening && !S.wasListening) { S.listenStart = Date.now(); vibrate([10, 40, 10]); beep(); }
  S.wasListening = nowListening;

  let mode = "off", label = "タップして話す", sub = "PC のマイクで聞き取ります";
  if (!S.authed) {
    mode = "dead"; label = "接続できません"; sub = "PC の画面に出ている QR コードを読み取り直してください(タップで再読み込み)";
  } else if (!S.net) {
    mode = "dead"; label = "PC につながりません"; sub = "同じ Wi-Fi か、PC のサーバが動いているか確かめてください(タップで再接続)";
  } else if (!online) {
    mode = "dead"; label = "PC を待っています"; sub = "PC で会話画面を開いたままにしてください(? に手順)";
  } else if (!conv && S.mic.error) {
    sub = PC_ERRORS[S.mic.error] || `PC で聞き取りを始められませんでした(${S.mic.error})`;
  } else if (nowListening) {
    mode = "listening"; label = `聞いています ${fmtSec(Date.now() - S.listenStart)}`; sub = "話し終えると自動で送ります ・ タップで止める";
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
  b.setAttribute("aria-label", `${label}。${sub}`);
  $("micLabel").textContent = label;
  $("micSub").textContent = sub;

  const st = $("status");
  const text = !S.authed ? "未接続(合言葉が古い)" : !S.net ? "サーバに届きません"
    : !online ? "PC の画面が開いていません"
    : nowListening ? "PC で聞き取り中" : busy ? "返事を作っています" : conv ? "PC と接続中・会話モード" : "PC と接続中";
  if (st.textContent !== text) st.textContent = text;
  st.classList.toggle("ok", S.authed && S.net && online);
  $("meta").textContent = [S.status.mood && `気分: ${S.status.mood}`, S.status.stage && `段階: ${S.status.stage}`]
    .filter(Boolean).join(" ・ ");

  const a = $("avatar");
  a.classList.toggle("listening", nowListening);
  a.classList.toggle("thinking", busy && !S.speaking);
  a.classList.toggle("speaking", S.speaking);

  const sp = $("speakerBtn");
  sp.textContent = tts.enabled ? "🔊 声" : "🔇 声";
  sp.title = tts.enabled ? "ナビの声: このスマホ(押すと PC に戻す)" : "ナビの声: PC(押すとこのスマホ)";
  sp.setAttribute("aria-pressed", String(tts.enabled));
  sp.setAttribute("aria-label", sp.title);
  $("stopVoiceBtn").hidden = !S.speaking;

  const banner = $("banner");
  if (tts.enabled && tts.available() && (!tts.unlocked || tts.needsTap())) {
    banner.hidden = false;
    banner.textContent = "🔈 ナビの声はこのスマホから出ます。ここをタップすると声が出るようになります。";
  } else if (!tts.enabled) {
    banner.hidden = false;
    banner.textContent = "🔇 声は OFF です。ナビの返事は PC が読み上げます(タップでこのスマホに戻す)。";
  } else {
    banner.hidden = true;
  }

  const blocked = S.mic.busy || S.status.busy || !S.authed || !S.net;
  $("sendBtn").disabled = blocked;
  $("sendBtn").title = S.mic.busy || S.status.busy ? "ナビが返事をしているところです" : "";
  for (const q of $("quick").querySelectorAll("button")) q.disabled = blocked;
}
// 経過時間の表示を進める
setInterval(() => { if (S.wasListening) render(); }, 1000);

// 読み上げの終わりの知らせが来ないことがある(声がない・Chrome が「話し中」のまま固まる)。
// 何も話していない状態が続くか、文の長さから見て長すぎるときは、読み終えたことにして PC に知らせる
let silentChecks = 0;
setInterval(() => {
  if (!S.speaking || !tts.available()) { silentChecks = 0; S.speakStart = 0; return; }
  if (S.streamEl) return;                                   // まだ返事を受け取り中
  if (!S.speakStart) S.speakStart = Date.now();
  const chars = S.readingEl ? S.readingEl.querySelector(".bubble").textContent.length : 120;
  // 1 秒あたり約 11 文字 + 余裕(PC で作る声は、1 文目を作る時間も見込む)
  const limit = (tts.usingServer() ? 12000 : 6000) + (chars * 90) / (tts.rate || 1);
  const idle = !tts.isSpeaking();
  silentChecks = idle ? silentChecks + 1 : 0;
  if (silentChecks >= 2 || Date.now() - S.speakStart > limit) {
    silentChecks = 0;
    tts.cancel();
    spoken(S.speakId || null);
  }
}, 1500);

// ---------------------------------------------------------------------------
// サーバとのやりとり
// ---------------------------------------------------------------------------
async function api2(method, path, body) {
  let r;
  try {
    r = await fetch(path, {
      method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    netDown();
    const err = new Error("サーバに届きません");
    err.network = true;
    throw err;
  }
  netUp();
  if (r.status === 401) { S.authed = false; render(); throw new Error("合言葉が古くなっています"); }
  if (!r.ok) {
    const err = new Error(await errorText(r));
    err.status = r.status;
    throw err;
  }
  return r.json();
}
const post = (path, body) => api2("POST", path, body || {});

function netUp() {
  S.lastOk = Date.now();
  if (S.net) return;
  S.net = true;
  $("netBanner").hidden = true;
  render();
}

let retryTimer = 0, retryDelay = 1000;
function netDown() {
  const first = S.net;
  S.net = false;
  const since = S.lastOk ? `(最後につながったのは ${new Date(S.lastOk).toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" })})` : "";
  $("netText").textContent = navigator.onLine === false
    ? "このスマホがオフラインです。Wi-Fi を確かめてください。"
    : `PC のサーバに接続できません${since}。自動で再接続します。`;
  $("netBanner").hidden = false;
  render();
  if (first || !retryTimer) scheduleRetry();
}

function scheduleRetry(delay = retryDelay) {
  clearTimeout(retryTimer);
  retryTimer = setTimeout(async () => {
    retryTimer = 0;
    if (await loadState()) { retryDelay = 1000; connectEvents(); hello(); }
    else { retryDelay = Math.min(retryDelay * 2, 30000); scheduleRetry(); }
  }, delay);
}
const retryNow = () => scheduleRetry(0);
$("netRetry").addEventListener("click", retryNow);
window.addEventListener("offline", () => netDown());
window.addEventListener("online", retryNow);

/** 心拍。speaker = このスマホから声を出せる状態か(出せない間は PC が読み上げる)。 */
async function hello() {
  try {
    const j = await post("/api/remote/hello", { speaker: tts.enabled && tts.available() && !!tts.unlocked });
    setMic(j.mic);
    render();
  } catch { /* 次の心拍で再試行 */ }
}

async function refreshStatus() {
  try { S.status = await api2("GET", "/api/remote/status"); render(); } catch { /* 次の機会に */ }
}

/** 名前・会話・状態を取り直す。同時に何本も走らせない。 */
function loadState() {
  if (S.loading) return S.loading;
  S.loading = (async () => {
    let j;
    try {
      j = await api2("GET", "/api/remote/state");
    } catch {
      return false;
    } finally {
      setTimeout(() => { S.loading = null; }, 0);
    }
    S.authed = true;
    if (!(Number(j.api) >= API_VERSION)) toast("PC のサーバが古いままです。PC でサーバを止めて(Ctrl+C)、起動し直してください。", 10000);
    $("naviName").textContent = j.name;
    document.title = `${j.name} コントローラー`;
    tts.readings = j.readings || [];
    tts.setServerVoice(j.voice);
    S.voiceLabel = j.voice_label || "";
    renderVoiceInfo();
    S.status = { mood: j.mood, stage: j.stage, level: j.level, busy: j.busy };
    chatEl.replaceChildren();
    S.more = !!j.more;
    S.streamEl = null;
    S.pending = null;
    for (const m of j.messages) addMessage(m);
    renderMoreBtn();
    if (!j.messages.length) {
      chatEl.appendChild(el("div", "sys", "大きなボタンを押して、英語で話しかけてみましょう。例: \"Hi! How are you today?\""));
    }
    S.atBottom = true;
    scrollDown(true);
    setMic(j.mic);
    render();
    return true;
  })();
  return S.loading;
}

function spoken(id) {
  S.speaking = false;
  S.speakId = null;
  S.speakStart = 0;
  markReading(null);
  render();
  if (id) post("/api/remote/spoken", { id }).catch(() => {});
}

// ほかのアプリ(API)と、スマホのアプリでの会話は、表示だけ(声は、そのアプリが出す)
const elsewhere = (ev) => ev.origin === "api" || ev.origin === "app";

function onEvent(ev) {
  switch (ev.type) {
    case "chat_user": {
      S.streamEl = null;
      if (S.speaking) { tts.cancel(); spoken(null); }       // 前の返事の読み上げと重ねない
      let w;
      if (ev.origin === "phone" && S.pending) {             // 送信中の吹き出しを本物にする
        w = S.pending;
        S.pending = null;
        w.classList.remove("pending");
        w.dataset.id = ev.id;
        w.querySelector(".bubble").textContent = ev.text;
        w.querySelector(".r-time").textContent = fmtTime(Date.now() / 1000);
        addActions(w);
      } else {
        w = addMessage({ id: ev.id, role: "user", text: ev.text, source: ev.source });
      }
      showHeardFix(w, ev.fixed);
      $("caption").hidden = true;
      break;
    }
    case "chat_delta":
      if (!S.streamEl || S.streamId !== ev.id) {
        S.streamEl = addMessage({ id: ev.id, role: "assistant", text: "" });
        S.streamEl.querySelector(".bubble").classList.add("typing");
        S.streamId = ev.id;
      }
      S.streamEl.querySelector(".bubble").textContent += ev.text;
      if (tts.enabled && tts.unlocked && !elsewhere(ev)) { S.speaking = true; markReading(S.streamEl); tts.feed(ev.text); }
      scrollDown();
      break;
    case "chat_done": {
      let w = S.streamId === ev.id ? S.streamEl : null;
      if (!w) w = addMessage({ id: ev.id, role: "assistant", text: ev.text });
      const bub = w.querySelector(".bubble");
      bub.classList.remove("typing");
      bub.textContent = ev.text;
      w.dataset.id = ev.id;
      addActions(w);
      S.streamEl = null;
      if (S.set.autoTr) toggleTranslation(w);
      if (elsewhere(ev)) {
        // 表示だけ
      } else if (tts.enabled && tts.unlocked) {
        S.speakId = ev.id;
        tts.flush();
        tts.whenIdle(() => spoken(ev.id));
      } else {
        spoken(ev.id);
      }
      break;
    }
    case "chat_error": {
      if (S.streamEl) S.streamEl.remove();
      S.streamEl = null;
      const failedText = ev.origin === "phone" ? S.lastSent : "";
      if (S.pending) { S.pending.remove(); S.pending = null; }
      const w = addMessage({ role: "assistant", text: ev.message });
      w.classList.add("error");
      if (failedText) {
        const box = el("div", "actions");
        box.appendChild(actBtn("もう一度送る", "もう一度送る", () => { w.remove(); sendText(failedText); }));
        insertUnder(w, box);
      }
      break;
    }
    case "proactive": {
      const w = addMessage({ id: ev.id, role: "assistant", text: ev.text, proactive: true, kindJa: ev.kind_ja });
      if (S.set.autoTr) toggleTranslation(w);
      if (tts.enabled && tts.unlocked && !S.mic.busy) {
        S.speaking = true; markReading(w); tts.say(ev.text); tts.whenIdle(() => spoken(null));
      }
      vibrate(30);
      break;
    }
    case "interim": {
      const c = $("caption");
      c.hidden = !ev.text;
      c.textContent = ev.text ? `🎙 ${ev.text}${ev.whisper ? "  (聞き取りを確かめています…)" : ""}` : "";
      break;
    }
    case "reflection":
      showReflection(ev);
      refreshStatus();
      break;
    case "hearing_advice":
      if (ev.advice && ev.advice.length) toast("🎙 " + ev.advice[0].text, 6000);
      break;
    case "stage_up": {
      const ab = (ev.abilities || []).slice(0, 2);
      toast(`🎉 ナビが成長しました: ${ev.name}` + (ab.length ? `(${ab.join("、")}ができるように)` : ""), 7000);
      vibrate([30, 60, 30, 60, 60]);
      refreshStatus();
      break;
    }
    case "closer":
      toast(`💞 ナビとの親しさが「${ev.ja}」になりました`, 6000);
      vibrate(30);
      break;
    case "star_up":
      toast(`⭐ ナビとのきずなが、もっと深まりました(★${ev.stars})`, 6000);
      vibrate([30, 60, 30]);
      refreshStatus();
      break;
    case "mic_state":
      setMic(ev);
      break;
    case "navi_switched":
      location.reload();     // PC でナビを切り替えた
      return;
    case "profile":
      $("naviName").textContent = ev.name;
      document.title = `${ev.name} コントローラー`;
      if (ev.readings) tts.readings = ev.readings;
      if (ev.voice) { tts.setServerVoice(ev.voice); S.voiceLabel = ev.voice_label || ""; renderVoiceInfo(); }
      break;
    default: break;
  }
  render();
}

let es = null, probeTimer = 0;
function connectEvents() {
  if (es) es.close();
  es = new EventSource("/api/remote/events");
  es.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch { /* 壊れたイベントは無視 */ } };
  es.onerror = () => {
    $("status").textContent = "再接続中…";
    $("status").classList.remove("ok");
    if (es.readyState === EventSource.CLOSED) { netDown(); return; }   // ブラウザが諦めたら、こちらで再接続する
    // ブラウザが再接続を試している間に、サーバに届くかを確かめて、届かなければすぐ知らせる
    clearTimeout(probeTimer);
    probeTimer = setTimeout(() => api2("GET", "/api/remote/status").catch(() => {}), 1500);
  };
  es.onopen = () => { netUp(); loadState(); };
}

// ---------------------------------------------------------------------------
// 操作
// ---------------------------------------------------------------------------
function unlockVoice() {
  const firstTap = !tts.unlocked;
  tts.unlock();
  if (firstTap) hello();
}

$("micBtn").addEventListener("click", async () => {
  const now = Date.now();
  if (now - S.lastTap < 400) return;           // 連打で ON/OFF が行ったり来たりしないように
  S.lastTap = now;
  unlockVoice();
  if (!S.authed) { location.reload(); return; }
  if (!S.net) { retryNow(); return; }
  const shown = S.want && Date.now() < S.want.until ? S.want.on : S.mic.conv;
  const on = !shown;
  vibrate(on ? 40 : 15);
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

$("stopVoiceBtn").addEventListener("click", () => {
  tts.cancel();
  spoken(S.streamId);
  vibrate(15);
});

/** 文字を送る(返事は PC とこのスマホの両方に流れる) */
async function sendText(text) {
  text = text.trim();
  if (!text) return false;
  unlockVoice();                 // 送信ボタンのタップでも、スマホから声が出せるようになる
  if (S.speaking) { tts.cancel(); spoken(S.streamId); }
  if (S.pending) S.pending.remove();
  S.pending = addMessage({ role: "user", text });
  S.pending.classList.add("pending");
  S.pending.querySelector(".r-time").textContent = "送信中…";
  S.atBottom = true;
  scrollDown(true);
  S.lastSent = text;
  $("sendBtn").disabled = true;
  try {
    await post("/api/remote/chat", { text });
    return true;
  } catch (err) {
    if (S.pending) { S.pending.remove(); S.pending = null; }
    const msg = err.status === 409 ? "ナビが返事をしているところです。返事が終わってから送ってください"
      : err.network ? "サーバに届きませんでした。入力は残してあります" : err.message;
    if (S.authed) toast(msg, 5000);
    return false;
  } finally {
    render();
  }
}

const input = $("textInput");
$("textForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = input.value;
  if (!text.trim()) return;
  if (await sendText(text)) {
    input.value = "";
    store.del("remoteDraft");
    updateCount();
    input.blur();               // キーボードを閉じて、返事とボタンを見えるようにする
  }
});
// 日本語の変換を確定する Enter では送らない
input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.isComposing || e.keyCode === 229)) e.preventDefault(); });
function updateCount() {
  const n = input.value.length, max = input.maxLength;
  const c = $("textCount");
  c.hidden = n < max * 0.8;
  c.textContent = `${n} / ${max}`;
}
input.addEventListener("input", () => { store.set("remoteDraft", input.value); updateCount(); });
// 入力中はマイクボタンを小さくして、チャット欄を広く見せる
input.addEventListener("focus", () => { $("app").classList.add("typing"); setTimeout(() => scrollDown(true), 300); });
input.addEventListener("blur", () => $("app").classList.remove("typing"));

function renderQuick() {
  const box = $("quick");
  box.replaceChildren();
  box.hidden = !S.set.quick;
  if (!S.set.quick) return;
  for (const line of String(S.set.quickList).split("\n").map((x) => x.trim()).filter(Boolean).slice(0, 12)) {
    const b = el("button", "chip-btn", line);
    b.type = "button";
    b.addEventListener("click", () => { vibrate(10); sendText(line); });
    box.appendChild(b);
  }
}

function toggleSpeaker() {
  tts.unlock();
  tts.setEnabled(!tts.enabled);
  if (!tts.enabled && S.speaking) spoken(S.streamId);
  render();
  hello();
  toast(tts.enabled ? "ナビの声はこのスマホから出ます" : "ナビの声は PC から出ます");
}
$("speakerBtn").addEventListener("click", toggleSpeaker);
$("banner").addEventListener("click", () => {
  if (!tts.enabled) { toggleSpeaker(); return; }
  tts.unlock();
  hello();
  render();
  toast("声が出るようになりました");
});

tts.onState = (mode) => { if (mode === "speaking") { S.speaking = true; render(); } };
tts.onNotice = (text) => toast(text, 6000);
tts.onCtxState = () => render();           // スマホを裏に回して音が止まったら、タップを促す

/** 声の設定の欄: PC で作る声なら、このスマホの声の選択は使わない */
function renderVoiceInfo() {
  const server = !!tts.server;
  $("serverVoice").hidden = !server;
  $("voicePick").hidden = server;
  $("noVoice").hidden = server || tts.voices.length > 0 || !tts.hasSpeech();
  if (server) {
    const name = S.voiceLabel ? `「${S.voiceLabel}」` : "PC の設定画面で選んだ声";
    $("serverVoiceName").textContent = tts.serverFail
      ? `${name}(いまは使えないので、このスマホの声で読んでいます)`
      : `ナビの声: ${name}(PC で作って、このスマホで鳴らします)`;
  }
}

// 声の設定
function setupVoice() {
  tts.ttsPath = "/api/remote/tts";      // スマホは LAN から使える /api/remote/ を通す
  tts.init();
  tts.onVoices = (voices) => {
    const sel = $("voiceSelect");
    sel.replaceChildren(...voices.map((v) => { const o = el("option", "", `${v.name} (${v.lang})`); o.value = v.voiceURI; return o; }));
    if (tts.voice) sel.value = tts.voice.voiceURI;
    $("noVoice").hidden = voices.length > 0 || !tts.hasSpeech() || !!tts.server;
  };
  if (tts.voices.length) tts.onVoices(tts.voices);
  $("voiceSelect").addEventListener("change", (e) => { tts.setVoice(e.target.value); testVoice(); });
  $("rateInput").addEventListener("input", (e) => { tts.setRate(Number(e.target.value)); $("rateOut").textContent = tts.rate.toFixed(2); });
  $("volInput").addEventListener("input", (e) => { tts.setVolume(Number(e.target.value)); $("volOut").textContent = `${Math.round(tts.volume * 100)}%`; });
  $("voiceTest").addEventListener("click", testVoice);
}
function testVoice() {
  tts.unlock();
  const was = tts.enabled;
  tts.enabled = true;
  tts.cancel();
  tts.say(`Hi! I'm ${$("naviName").textContent}. This is how I sound.`);
  tts.enabled = was;
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") { hello(); loadState(); refreshStatus(); }
});
window.addEventListener("pagehide", () => {
  try { navigator.sendBeacon("/api/remote/bye"); } catch { /* ignore */ }
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applySettings);

(async () => {
  applySettings();
  setupVoice();
  input.value = store.get("remoteDraft", "");
  updateCount();
  render();
  if (!(await loadState())) { render(); return; }
  connectEvents();
  hello();
  setInterval(hello, 15000);
  if (!store.get("remoteHelpSeen", false)) $("helpDlg").showModal();
})();
