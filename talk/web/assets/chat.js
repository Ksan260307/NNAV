/* 会話画面
 *   音声認識: Web Speech API (SpeechRecognition)   ※Chrome / Edge
 *   読み上げ: voice.js (文ごとに区切って届いた端から読む)
 * 成長状況はここには出さない(成長画面 growth.html)。
 */
"use strict";

const chatEl = $("chat");

const state = {
  busy: false,          // 返事待ち
  convMode: false,      // 会話モード(マイク ON)
  listening: false,
  emptyRounds: 0,       // 何も聞こえないまま終わった回数(続いたらマイクを止める)
  failRounds: 0,        // 聞き取りがエラーですぐ終わった回数
  lastError: "",        // 直近の聞き取りのエラー(スマホに理由を出す)
  aborting: false,      // こちらから止めた(エラー扱いしない)
  speechLang: "en-US",
  msgEls: new Map(),    // id -> element
};

// スマホのコントローラー(remote.html)。つながっている間、ナビの声はスマホから出す
const remote = {
  enabled: false,       // サーバが --remote で起動している
  phoneSpeaker: false,  // スマホが声を出している(この PC は読み上げない)
  wait: null,           // スマホが読み終えるのを待っている { id, timer, then }
  lastReport: "",
};
const pcSpeaks = () => !remote.phoneSpeaker;

// ---------------------------------------------------------------------------
// 表示
// ---------------------------------------------------------------------------
function scrollDown() { chatEl.scrollTop = chatEl.scrollHeight; }

function sysLine(text, cls = "") {
  chatEl.appendChild(el("div", "sys " + cls, text));
  scrollDown();
}

/** メッセージを 1 件追加する。各メッセージの下に「日本語訳」ボタンを付ける。 */
function addMessage(m) {
  const isNavi = m.role === "assistant";
  const wrap = el("div", "msg " + (isNavi ? "navi" : "user") + (m.proactive ? " proactive" : ""));
  const bubble = el("div", "bubble", m.text || "");
  wrap.appendChild(bubble);

  const actions = el("div", "actions");
  const trBtn = el("button", "act tr", "日本語訳");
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
  const btn = wrap.querySelector(".act.tr");
  const box = wrap.querySelector(".ja");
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
    const j = await sendJSON("POST", "/api/translate", { id });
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
  const actions = wrap.querySelector(".actions");
  wrap.insertBefore(el("div", "ja", ja), actions.nextSibling);
  wrap.querySelector(".act.tr").classList.add("on");
  if (wrap === chatEl.lastElementChild) scrollDown();
}

async function rate(wrap, positive, btn, other) {
  const id = wrap.dataset.id;
  if (!id) return;
  try {
    await sendJSON("POST", "/api/feedback", { id, positive });
    btn.classList.add("on");
    other.classList.remove("on");
  } catch { toast("送信できませんでした"); }
}

/** 振り返りの結果(英語の添削・表現)をユーザー発話の下に出す。ナビの記憶や成長は出さない。 */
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
  for (const [heard, meant] of ev.heard_fixes || []) {
    parts.push(el("span", "learned", `🎧 聞き間違いを覚えました: ${heard} → ${meant}(次から自動で直します。設定画面の「聞き取りの辞書」で変えられます)`));
  }
  if (!parts.length) return;
  const note = el("div", "note");
  note.append(...parts);
  wrap.appendChild(note);
  if (wrap.nextElementSibling === chatEl.lastElementChild || wrap === chatEl.lastElementChild) scrollDown();
}

function setAvatar(mode) {
  const a = $("avatar");
  a.classList.toggle("speaking", mode === "speaking");
  a.classList.toggle("thinking", mode === "thinking");
  a.classList.toggle("listening", mode === "listening");
}
tts.onState = (mode) => setAvatar(mode);

function updateTtsQuick() {
  const b = $("ttsQuick");
  b.textContent = tts.enabled ? "🔊" : "🔇";
  b.title = tts.enabled ? "読み上げ ON(押すと OFF)" : "読み上げ OFF(押すと ON)";
}
$("ttsQuick").addEventListener("click", () => { tts.setEnabled(!tts.enabled); updateTtsQuick(); });

// ---------------------------------------------------------------------------
// 音声認識
// ---------------------------------------------------------------------------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null;
let finalText = "";
let finalAlts = [];       // 確定した区間ごとの候補 [[1 番目, 2 番目, 3 番目], ...]
let silenceTimer = null;

// 話し終えたとみなすまでの無音の長さ。短すぎると文の途中で切れて聞き取りが崩れる
// 値は tools/asr_eval の評価(老若男女・母語の違う 77 本)で決めた:
//   * 確定のあとの無音 1.4 秒: 会話文の途中切れ 0%。長い朗読では 7% が途中で切れるが、
//     ほとんどは文の切れ目(…for the kids. の後など)。旧設定(最初の確定で止める)は 33% / 64%
//   * 認識途中の無音は 2.6 秒を超えることがなかった
//   * 文の途中で考え込んだとき(最後の語が to / the / and / can など)は 3 秒まで待つ
const SILENCE_AFTER_FINAL_MS = 1400;
const SILENCE_MID_SENTENCE_MS = 3000;
const SILENCE_AFTER_INTERIM_MS = 2600;
// 英文の最後に来ない語(ここで止まったら、まだ続きを考えている)
const CONTINUES = new Set(("a an the to of in on at for with from about into by as and or but so because " +
  "if when that which who than then my your his her our their its this these those some any very really " +
  "i you he she we they it is am are was were be been can could will would should must have has had do " +
  "does did not don't can't i'm i'd i'll i've it's there's want like going um uh er hmm").split(" "));

function silenceLimit(text, interim) {
  if (interim) return SILENCE_AFTER_INTERIM_MS;
  const words = text.trim().toLowerCase().replace(/[^a-z' ]/g, " ").split(/\s+/).filter(Boolean);
  return words.length && CONTINUES.has(words[words.length - 1]) ? SILENCE_MID_SENTENCE_MS : SILENCE_AFTER_FINAL_MS;
}

function setupRecognition() {
  if (!SR) {
    $("micBtn").disabled = true;
    $("hint").textContent = "このブラウザは音声認識に対応していません。Chrome か Edge で開くとマイクが使えます(テキスト入力は使えます)。";
    return;
  }
  rec = new SR();
  rec.interimResults = true;
  // 1 文ごとに自動で切らず、こちらで無音を測って区切る(文の途中の息継ぎで切れないように)
  rec.continuous = true;
  rec.maxAlternatives = 3;

  rec.onstart = () => {
    state.listening = true; finalText = ""; finalAlts = [];
    state.lastError = "";
    updateMic(); setAvatar("listening");
  };
  rec.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) {
        // 区間ごとの候補を取っておき、最後に「2 番目どうし」「3 番目どうし」をつないで別候補にする
        finalAlts.push([0, 1, 2].map((k) => (r[k] || r[0]).transcript));
        finalText += r[0].transcript;
      } else {
        interim += r[0].transcript;
      }
    }
    const box = $("interim");
    box.hidden = false;
    box.textContent = (finalText + " " + interim).trim() || "…";
    reportInterim((finalText + " " + interim).trim());
    // 無音が続いたら話し終えたとみなす
    clearTimeout(silenceTimer);
    silenceTimer = setTimeout(() => { try { rec.stop(); } catch { /* 停止済み */ } },
      silenceLimit(finalText, interim));
  };
  rec.onerror = (e) => {
    if (state.aborting && e.error === "aborted") return;     // こちらから止めた
    state.lastError = e.error;
    if (e.error === "not-allowed" || e.error === "service-not-allowed") {
      state.convMode = false;
      toast("マイクの使用が許可されていません。ブラウザのアドレスバーから許可してください。", 6000);
    } else if (e.error === "network") {
      toast("音声認識サービスに接続できません。");
    }
  };
  rec.onend = () => {
    clearTimeout(silenceTimer);
    state.listening = false;
    $("interim").hidden = true;
    reportInterim("");
    setAvatar("");
    const text = finalText.trim();
    const alts = [1, 2].map((k) => finalAlts.map((seg) => seg[k]).join("").trim())
      .filter((a, i, all) => a && a !== text && all.indexOf(a) === i);
    const segments = finalAlts.map((seg) => seg.map((s) => s.trim()));
    finalText = "";
    finalAlts = [];
    const err = state.lastError;
    const aborted = state.aborting;
    state.aborting = false;
    const recording = whisper.on ? stopRecording() : Promise.resolve(null);
    if (text && !aborted) {
      state.emptyRounds = 0;
      state.failRounds = 0;
      finishVoice(text, alts, segments, recording);
    } else if (text) {
      send(text, "voice", alts, segments);   // 文字の送信などで止めた(録音は使わない)
    } else if (state.convMode && !state.busy) {
      if (err && err !== "no-speech") {
        // 聞き取り自体がすぐ失敗した(画面が裏に隠れた・画面ロック・マイクが使えない など)。
        // 「声が聞こえなかった」と数えると数秒でマイクが切れてしまうので、間をあけて数回だけ試す
        state.failRounds++;
        if (state.failRounds >= 3) {
          state.convMode = false;
          state.failRounds = 0;
          toast("聞き取りを始められませんでした(" + err + ")。この画面を前に出してから、もう一度マイクを押してください。", 7000);
        } else {
          setTimeout(listen, 1200 * state.failRounds);
        }
      } else {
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
    }
    updateMic();
  };
}

function listen() {
  if (!rec || state.listening || state.busy || !state.convMode) return;
  rec.lang = state.speechLang;
  if (whisper.on) startRecording();
  try { rec.start(); } catch { /* すでに開始している */ }
}

// ---------------------------------------------------------------------------
// Whisper: Chrome の聞き取りと同時に声を録音し、話し終えたら PC の Whisper で書き起こす
// (評価では誤り率 8.5% → 3.2%。名前・辞書の言葉も先に教えられる)。
// 準備中・失敗・時間切れのときは Chrome の結果をそのまま使う。
// ---------------------------------------------------------------------------
const whisper = { on: false, stream: null, recorder: null, chunks: [], done: null, stopReq: false };
const WHISPER_TIMEOUT_MS = 20000;

async function micStream() {
  if (whisper.stream && whisper.stream.getAudioTracks().some((t) => t.readyState === "live")) return whisper.stream;
  whisper.stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  });
  return whisper.stream;
}

function startRecording() {
  if (whisper.recorder && whisper.recorder.state === "recording") return;
  whisper.chunks = [];
  whisper.stopReq = false;
  whisper.done = micStream().then((stream) => new Promise((resolve) => {
    const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "";
    const r = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    whisper.recorder = r;
    r.ondataavailable = (e) => { if (e.data.size) whisper.chunks.push(e.data); };
    r.onstop = () => resolve(new Blob(whisper.chunks, { type: r.mimeType || "audio/webm" }));
    r.start(250);
    if (whisper.stopReq) r.stop();   // マイクの準備中に止められていた
  })).catch(() => null);      // 録音できなくても Chrome の結果で続ける
}

/** 録音を止めて、録った音 (Blob) を返す。録っていなければ null。 */
function stopRecording() {
  const done = whisper.done;
  whisper.done = null;
  if (!done) return Promise.resolve(null);
  whisper.stopReq = true;
  if (whisper.recorder && whisper.recorder.state === "recording") whisper.recorder.stop();
  return done;
}

function releaseMic() {
  if (whisper.recorder && whisper.recorder.state === "recording") whisper.recorder.stop();
  if (whisper.stream) whisper.stream.getTracks().forEach((t) => t.stop());
  whisper.stream = null;
}

async function transcribe(blob) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), WHISPER_TIMEOUT_MS);
  try {
    const r = await fetch(api("/api/stt"), {
      method: "POST", headers: { "Content-Type": blob.type || "audio/webm" }, body: blob, signal: ctl.signal,
    });
    if (!r.ok) return null;          // 準備中 (503) など → Chrome の結果を使う
    const j = await r.json();
    return (j.text || "").trim() || null;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** 話し終えたあと: Whisper で書き起こせたらそれを、だめなら Chrome の結果を送る。 */
async function finishVoice(text, alts, segments, recording) {
  const blob = await recording;
  let final = text;
  if (blob && blob.size > 2000) {
    state.busy = true;                // 書き起こしの間は次を聞き取らない
    const box = $("interim");
    box.hidden = false;
    box.textContent = text + "  (Whisper で聞き取り中…)";
    reportInterim(text, true);
    setAvatar("thinking");
    reportPc();
    const w = await transcribe(blob);
    box.hidden = true;
    reportInterim("");
    state.busy = false;
    if (w) {
      final = w;
      alts = [text, ...alts].filter((a, i, all) => a && a !== w && all.indexOf(a) === i).slice(0, 3);
      segments = [];                  // Chrome の候補は Whisper の文と合わないので使わない
    }
  }
  send(final, "voice", alts, segments);
}

function updateMic() {
  const b = $("micBtn");
  b.classList.toggle("active", state.convMode && state.listening);
  b.classList.toggle("paused", state.convMode && !state.listening);
  b.title = state.convMode ? "会話モードを終了" : "話しかける";
  reportPc();
}

/** 会話モード(マイク)の ON/OFF。PC のボタンとスマホのボタンの両方から呼ぶ。 */
function setConvMode(on) {
  if (!rec) { reportPc(true); return; }
  if (!on) {
    state.convMode = false;
    cancelWait();
    if (state.listening) { state.aborting = true; rec.abort(); }
    setTimeout(releaseMic, 300);      // マイクを手放す(録音中の表示も消える)
    updateMic();
    return;
  }
  if (state.convMode && (state.listening || state.busy)) { reportPc(true); return; }
  state.convMode = true;
  state.emptyRounds = 0;
  state.failRounds = 0;
  cancelWait();
  tts.cancel();               // ナビが話している途中でも割り込める
  updateMic();
  listen();
}

$("micBtn").addEventListener("click", () => setConvMode(!state.convMode));

// ---------------------------------------------------------------------------
// 送信と受信
// ---------------------------------------------------------------------------
function errorBubble(text) {
  const e = addMessage({ role: "assistant", text });
  e.classList.add("error");
  e.querySelector(".actions").remove();
}

/** サーバが聞き取りの辞書で直したとき、直した文に差し替えて小さく知らせる。 */
function showHeardFix(wrap, text, fixed) {
  if (!fixed || !fixed.length) return;
  wrap.querySelector(".bubble").textContent = text;
  const note = el("div", "heard-fix", "🎧 " + fixed.map(([h, w]) => `${h} → ${w}`).join("、") + " に直しました");
  wrap.insertBefore(note, wrap.querySelector(".actions"));
}

/** 返事が終わったあと: 会話モードなら、ナビが話し終えてから次を聞き取る(自分の声を拾わないため)。 */
function afterReply(replyId, replyLen) {
  state.busy = false;
  $("sendBtn").disabled = false;
  if (!tts.pending) setAvatar("");
  reportPc();
  if (state.convMode) {
    if (remote.phoneSpeaker && replyId) waitPhone(replyId, replyLen, () => setTimeout(listen, 300));
    else tts.whenIdle(() => setTimeout(listen, 200));
  }
}

async function send(text, source, alts = [], segments = []) {
  text = text.trim();
  if (!text || state.busy) return;
  state.busy = true;
  $("sendBtn").disabled = true;
  if (state.listening) { state.aborting = true; rec.abort(); }
  tts.cancel();

  const userEl = addMessage({ role: "user", text });
  let naviEl = null;
  let bubble = null;
  let replyId = null;
  let replyLen = 0;
  setAvatar("thinking");
  reportPc();

  try {
    const r = await fetch(api("/api/chat"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, source, alts, segments }),
    });
    if (!r.ok || !r.body) throw new Error(await errorText(r));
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
            showHeardFix(userEl, ev.text, ev.fixed);
          } else if (ev.type === "delta") {
            if (!naviEl) {
              naviEl = addMessage({ role: "assistant", text: "" });
              bubble = naviEl.querySelector(".bubble");
              bubble.classList.add("typing");
            }
            bubble.textContent += ev.text;
            if (pcSpeaks()) tts.feed(ev.text);
            scrollDown();
          } else if (ev.type === "done") {
            if (!naviEl) naviEl = addMessage({ role: "assistant", text: ev.text });
            naviEl.querySelector(".bubble").classList.remove("typing");
            naviEl.querySelector(".bubble").textContent = ev.text;
            setMsgId(naviEl, ev.id);
            replyId = ev.id;
            replyLen = ev.text.length;
            if (pcSpeaks()) tts.flush();
            if (store.get("autoTr", false)) toggleTranslation(naviEl);
          } else if (ev.type === "error") {
            errorBubble(ev.message);
          }
        }
      }
    }
  } catch (e) {
    errorBubble("接続できませんでした: " + e.message);
    checkServer();
  } finally {
    if (bubble) bubble.classList.remove("typing");
    afterReply(replyId, replyLen);
  }
}

// ---------------------------------------------------------------------------
// スマホの入力欄から送られた会話を、この画面にも出す(読み上げ・添削も同じ)
// ---------------------------------------------------------------------------
const phoneChat = { el: null, id: null };

function onPhoneChat(ev) {
  switch (ev.type) {
    case "chat_user":
      if (state.listening) { state.aborting = true; rec.abort(); }
      tts.cancel();
      state.busy = true;
      $("sendBtn").disabled = true;
      setMsgId(addMessage({ role: "user", text: ev.text }), ev.id);
      phoneChat.el = null;
      setAvatar("thinking");
      reportPc();
      break;
    case "chat_delta":
      if (!phoneChat.el || phoneChat.id !== ev.id) {
        phoneChat.el = addMessage({ role: "assistant", text: "" });
        phoneChat.el.querySelector(".bubble").classList.add("typing");
        phoneChat.id = ev.id;
      }
      phoneChat.el.querySelector(".bubble").textContent += ev.text;
      if (pcSpeaks()) tts.feed(ev.text);
      scrollDown();
      break;
    case "chat_done": {
      const w = phoneChat.id === ev.id && phoneChat.el ? phoneChat.el : addMessage({ role: "assistant", text: ev.text });
      w.querySelector(".bubble").classList.remove("typing");
      w.querySelector(".bubble").textContent = ev.text;
      setMsgId(w, ev.id);
      phoneChat.el = null;
      if (pcSpeaks()) tts.flush();
      if (store.get("autoTr", false)) toggleTranslation(w);
      afterReply(ev.id, ev.text.length);
      break;
    }
    case "chat_error":
      if (phoneChat.el) phoneChat.el.remove();
      phoneChat.el = null;
      errorBubble(ev.message);
      afterReply(null, 0);
      break;
    default: break;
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
  const es = new EventSource(api("/api/events?role=chat"));
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    switch (ev.type) {
      case "reflection": showReflection(ev); break;
      case "chat_user": case "chat_delta": case "chat_done": case "chat_error":
        if (ev.origin === "phone") onPhoneChat(ev);   // この画面から送った会話は send() が表示する
        break;
      case "proactive":
        addMessage({ id: ev.id, role: "assistant", text: ev.text, proactive: true });
        if (!state.busy && pcSpeaks()) tts.say(ev.text);
        break;
      case "remote_mic": setConvMode(ev.on); break;
      case "phone_state": setPhoneSpeaker(ev.phone_speaker); break;
      case "phone_spoken": if (remote.wait && remote.wait.id === ev.id) finishWait(); break;
      case "profile":
        $("naviName").textContent = ev.name;
        document.title = `${ev.name} — Navi English Talk`;
        if (ev.readings) tts.readings = ev.readings;
        if (ev.summary && ev.reason !== "learned") sysLine(`設定が変わりました: ${ev.summary}`);
        break;
      case "notice": if (/失敗|エラー|error/i.test(ev.message)) toast(ev.message, 5000); break;
      default: break;     // 成長・内面の通知は成長画面で見る
    }
  };
}

// ---------------------------------------------------------------------------
// スマホのコントローラー
// ---------------------------------------------------------------------------
/** この画面のマイク状態をサーバへ(スマホのボタン表示に使う)。変化したときだけ。 */
function reportPc(force = false) {
  if (!remote.enabled) return;
  const body = { conv: state.convMode, listening: state.listening, busy: state.busy,
                 error: state.lastError === "no-speech" ? "" : state.lastError, hidden: document.hidden };
  const key = JSON.stringify(body);
  if (!force && key === remote.lastReport) return;
  remote.lastReport = key;
  sendJSON("POST", "/api/remote/pc", body)
    .then((j) => setPhoneSpeaker(j.phone_speaker))
    .catch(() => { remote.lastReport = ""; });
}

/** 聞き取り中の文字をスマホへ(字幕)。間引いて送り、空文字で消す。 */
function reportInterim(text, whisper = false) {
  if (!remote.enabled) return;
  const now = Date.now();
  const send = () => {
    remote.interimAt = Date.now();
    sendJSON("POST", "/api/remote/interim", { text: remote.interimText, whisper: remote.interimWhisper }).catch(() => {});
  };
  remote.interimText = text;
  remote.interimWhisper = whisper;
  clearTimeout(remote.interimTimer);
  if (!text || whisper || now - (remote.interimAt || 0) > 400) send();
  else remote.interimTimer = setTimeout(send, 400 - (now - remote.interimAt));
}

function setPhoneSpeaker(on) {
  on = !!on;
  if (on === remote.phoneSpeaker) return;
  remote.phoneSpeaker = on;
  $("remoteBtn").classList.toggle("on", on);
  $("remoteBtn").title = on ? "スマホとつながっています(ナビの声はスマホから)" : "スマホをコントローラーにする(QR コード)";
  if (on) {                          // 声はスマホに任せる
    const resume = state.convMode && !state.busy && !state.listening && tts.pending > 0;
    tts.cancel();                    // 読み終わり待ちの聞き取りも消えるので、必要なら再開する
    if (resume) setTimeout(listen, 300);
  } else if (remote.wait) {
    finishWait();                    // スマホが離れたら待たずに聞き取りへ
  }
}

/** スマホが返事を読み終えるまで聞き取りを待つ(PC のマイクがスマホの声を拾わないように)。 */
function waitPhone(id, len, then) {
  cancelWait();
  const ms = Math.min(60000, 4000 + len * 85);   // 知らせが来なくても、読み終わる頃には再開
  remote.wait = { id, then, timer: setTimeout(finishWait, ms) };
}
function finishWait() {
  const w = remote.wait;
  if (!w) return;
  clearTimeout(w.timer);
  remote.wait = null;
  w.then();
}
function cancelWait() {
  if (remote.wait) clearTimeout(remote.wait.timer);
  remote.wait = null;
}

async function openRemoteDialog() {
  const dlg = $("remoteDlg");
  try {
    showRemoteInfo(await getJSON("/api/remote/info"));
  } catch (e) {
    toast("サーバに接続できません: " + e.message);
    return;
  }
  dlg.showModal();
}

function showRemoteInfo(info) {
  $("remoteOn").hidden = !info.enabled;
  $("remoteOff").hidden = !!info.enabled;
  $("qrReissue").hidden = !info.enabled;
  if (!info.enabled) return;
  const urls = info.urls || [];
  // サーバが自分で作った SVG(QR コード)。文字列から組み立てたものではない
  $("qrBox").innerHTML = info.qr || "";
  $("qrUrl").textContent = urls[0] || "この PC の LAN アドレスが見つかりません。Wi-Fi につながっているか確認してください。";
  $("qrMore").hidden = urls.length < 2;
  $("qrOthers").replaceChildren(...urls.slice(1).map((u) => el("div", "qr-url", u)));
}

$("remoteBtn").addEventListener("click", openRemoteDialog);
// 画面が裏に隠れると聞き取れないことがある。スマホに知らせ、前に戻ったら聞き取りを再開する
document.addEventListener("visibilitychange", () => {
  reportPc();
  if (!document.hidden && state.convMode && !state.listening && !state.busy && !remote.wait) listen();
});
$("remoteClose").addEventListener("click", () => $("remoteDlg").close());
$("qrReissue").addEventListener("click", async () => {
  if (!confirm("QR コードを作り直すと、いま接続しているスマホは使えなくなります。作り直しますか?")) return;
  try { showRemoteInfo(await sendJSON("POST", "/api/remote/reissue")); toast("新しい QR コードを作りました"); }
  catch (e) { toast("失敗しました: " + e.message); }
});

async function init() {
  tts.init();
  updateTtsQuick();
  setupRecognition();
  const ok = await checkServer();
  if (!ok) return;
  remote.enabled = !!ok.remote;
  // Whisper が使えるサーバなら録音する(準備中でも録音し、届かなければ Chrome の結果を使う)
  whisper.on = !!(ok.stt && ok.stt.engine === "whisper" && !ok.stt.error
    && navigator.mediaDevices && window.MediaRecorder);
  if (remote.enabled) reportPc(true);
  try {
    const j = await getJSON("/api/state");
    $("naviName").textContent = j.name;
    document.title = `${j.name} — Navi English Talk`;
    tts.readings = j.readings || [];
    state.speechLang = j.speech.lang || "en-US";
    if (store.get("rate", null) === null) tts.rate = j.speech.rate || 1;
    for (const m of j.messages) addMessage(m);
    if (!j.messages.length) sysLine("はじめまして。マイクを押して、英語で話しかけてみましょう。例: \"Hi! My name is ...\"");
  } catch (e) {
    sysLine("読み込みに失敗しました: " + e.message);
  }
  connectEvents();
}

init();
