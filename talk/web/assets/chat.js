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
  discardRound: false,  // この聞き取りは捨てる(ナビの声が流れ始めた など)
  resumeAfterTts: false,// ナビの声が終わったら聞き取りを再開する
  ttsOverlap: false,    // 聞き取りの最中にナビの声が流れた(マイクが拾ったかもしれない)
  starting: false,      // マイクを開いている途中
  pendingVoice: null,   // 「確認してから送る」で入力欄に入れた聞き取り結果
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

// ナビから話しかけた種類(サーバの PROACTIVE_KINDS_JA と同じ)
const PROACTIVE_JA = { check_in: "予定を聞きに来た", dream: "夢の話", memory: "思い出話", topic: "話題をふった", thought: "ひとりごと" };

/** 成長した・親しくなったときの知らせ(成長画面へのリンク付き)。 */
function growLine(text) {
  const line = el("div", "sys grow", text);
  const a = el("a", "small", "成長を見る →");
  a.href = "growth.html";
  line.append(a);
  chatEl.appendChild(line);
  scrollDown();
}

/** メッセージを 1 件追加する。各メッセージの下に「日本語訳」ボタンを付ける。 */
function addMessage(m) {
  const isNavi = m.role === "assistant";
  const wrap = el("div", "msg " + (isNavi ? "navi" : "user") + (m.proactive ? " proactive" : ""));
  if (m.proactive) {
    const kind = m.kindJa || PROACTIVE_JA[m.kind];
    wrap.appendChild(el("span", "from-label", kind ? `ナビから・${kind}` : "ナビから"));
  }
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
    const keep = el("button", "act keep", "⭐ 覚える");
    keep.type = "button";
    keep.title = "この文(選んだ部分があればその部分)を復習カードにする。「学ぶ」画面で練習できます";
    keep.addEventListener("click", () => keepPhrase(wrap, keep));
    actions.append(say, up, down, keep);
    const look = el("button", "act look", "📖 調べる");   // 質問箱(ローカル版は用意した説明・教材・単語の意味から)
    look.type = "button";
    look.title = state.local ? "選んだ語(選んでいなければ、この文)の意味を、用意した説明と教材から調べる"
      : "選んだ語(選んでいなければ、この文)の意味と使い方をナビに聞く";
    look.addEventListener("click", () => lookUp(wrap, look));
    actions.appendChild(look);
  }
  wrap.appendChild(actions);

  if (!isNavi && m.source === "voice") addFixButton(wrap);
  if (m.ja) wrap.dataset.ja = m.ja;
  if (m.id) setMsgId(wrap, m.id);
  chatEl.appendChild(wrap);
  scrollDown();
  return wrap;
}

/** 声で送った発言に「🎧 直す」: 聞き間違いを直すと、直した言葉を聞き取りの辞書に覚える。 */
function addFixButton(wrap) {
  if (wrap.querySelector(".act.fix-hear")) return;
  const b = el("button", "act fix-hear", "🎧 直す");
  b.type = "button";
  b.title = "聞き間違いを直す(直した言葉は聞き取りの辞書に覚えます)";
  b.addEventListener("click", () => fixHearing(wrap));
  wrap.querySelector(".actions").appendChild(b);
}

async function fixHearing(wrap) {
  const id = wrap.dataset.id;
  if (!id) { toast("返事が終わってから押してください"); return; }
  const bubble = wrap.querySelector(".bubble");
  const text = prompt("聞き取った文を、本当に言った文に直してください。\n直した言葉は聞き取りの辞書に覚え、次から自動で直します。", bubble.textContent);
  if (text === null || !text.trim() || text.trim() === bubble.textContent.trim()) return;
  try {
    const j = await sendJSON("POST", "/api/hearing/fix", { id, text: text.trim() });
    bubble.textContent = j.text;
    const old = wrap.querySelector(".heard-fix");
    if (old) old.remove();
    const msg = (j.learned.length ? "🎧 覚えました: " + j.learned.map(([h, m]) => `${h} → ${m}`).join("、")
      : "🎧 直しました(辞書に覚える言葉はありませんでした)")
      + (j.forgot && j.forgot.length ? "。聞き間違いから覚えたことは忘れました: " + j.forgot.join("、") : "");
    wrap.insertBefore(el("div", "heard-fix", msg), wrap.querySelector(".actions"));
    if (confirm("直した文で、もう一度ナビに話しかけますか?")) send(j.text, "text");
  } catch (e) {
    toast("直せませんでした: " + e.message);
  }
}

/** 選んだ語(選んでいなければ文全体)の意味と使い方を、AI 先生の質問箱で調べて、返事の下に出す */
async function lookUp(wrap, button) {
  const bubble = wrap.querySelector(".bubble");
  const sel = window.getSelection();
  const picked = sel && !sel.isCollapsed && bubble.contains(sel.anchorNode) ? String(sel).trim().slice(0, 80) : "";
  const old = wrap.querySelector(".ask-note");
  if (old && !picked) { old.remove(); return; }
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "調べています…";
  try {
    const j = await sendJSON("POST", "/api/learn/ask", {
      question: picked ? `「${picked}」の意味と使い方` : "この文の意味と、覚えておくといい表現",
      context: bubble.textContent.slice(0, 800),
    });
    const a = j.entry;
    const note = el("div", "ask-note");
    note.appendChild(el("div", "ask-text", a.answer));
    for (const x of [...a.examples, ...a.phrases].slice(0, 5)) {
      const row = el("div", "ask-ex");
      const play = el("button", "act", "▶");
      play.type = "button";
      play.addEventListener("click", () => { tts.cancel(); tts.say(x.en); });
      const star = el("button", "act", "⭐");
      star.type = "button";
      star.title = "カードにする";
      star.addEventListener("click", async () => {
        try {
          const r = await sendJSON("POST", "/api/learn/cards", x.ja ? { kind: "phrase", front: x.ja, back: x.en, ja: x.ja, source: "ask" }
            : { kind: "repeat", back: x.en, source: "ask" });
          star.classList.add("on");
          toast(r.created ? "⭐ カードにしました" : "もうカードにあります");
        } catch (e) { toast(e.message); }
      });
      row.append(play, el("strong", "", x.en), " ", el("span", "", x.ja || ""), star);
      note.appendChild(row);
    }
    if (old) old.remove();
    wrap.insertBefore(note, wrap.querySelector(".actions").nextSibling);
    if (wrap === chatEl.lastElementChild) scrollDown();
  } catch (e) {
    toast("調べられませんでした: " + e.message, 5000);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

/** 💡 答え方のヒント: ナビの返事が質問で終わったら、答え方の例を返事の下に出す。押すと書き出しが入力欄に入る */
async function showHints(wrap, text) {
  for (const old of chatEl.querySelectorAll(".hint-row")) old.remove();
  if (!store.get("hints", true) || !/\?/.test(text || "")) return;
  try {
    const j = await getJSON("/api/hints?text=" + encodeURIComponent(text.slice(-600)));
    if (!j.hints || !j.hints.length || wrap !== chatEl.lastElementChild) return;
    const row = el("div", "hint-row");
    row.appendChild(el("span", "hint-label", "💡 答え方"));
    for (const h of j.hints) {
      const b = el("button", "chip-btn hint", h.en);
      b.type = "button";
      b.title = h.ja + "(押すと書き出しが入力欄に入ります)";
      b.addEventListener("click", () => {
        const input = $("textInput");
        input.value = h.start;
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      });
      row.appendChild(b);
    }
    const off = el("button", "act hint-off", "×");
    off.type = "button";
    off.title = "答え方のヒントを出さない(設定は この PC に保存)";
    off.addEventListener("click", () => { store.set("hints", false); row.remove(); toast("💡 ヒントを止めました。設定画面の「声」の欄から戻せます"); });
    row.appendChild(off);
    wrap.insertBefore(row, wrap.querySelector(".actions").nextSibling);
    if (wrap === chatEl.lastElementChild) scrollDown();
  } catch (e) { /* ヒントは出なくても話せる */ }
}

/** ローカル版: 遊び・頼みごとをボタンで。押すと英語の文をそのまま送る(英語での頼み方の見本にもなる) */
const QUICK = [
  ["😂 ジョーク", "Tell me a joke!"],
  ["❓ クイズ", "Quiz me!"],
  ["🔤 しりとり", "Let's play word chain!"],
  ["🤔 なぞなぞ", "Tell me a riddle!"],
  ["🎯 20 の質問", "Let's play 20 questions!"],
  ["👅 早口言葉", "Give me a tongue twister!"],
  ["🔀 ならべかえ", "Let's play unscramble!"],
  ["💬 フレーズ", "Teach me a useful phrase!"],
  ["🔄 話題を変える", "Let's change the topic."],
  ["🐢 やさしく", "Please speak more simply."],
];
function setupQuick() {
  const row = $("quickRow");
  if (!row || !state.local || !store.get("quick", true)) return;
  row.replaceChildren();
  for (const [label, en] of QUICK) {
    const b = el("button", "chip-btn quick", label);
    b.type = "button";
    b.title = `「${en}」と送ります`;
    b.addEventListener("click", () => { if (!state.busy) send(en, "text"); });
    row.appendChild(b);
  }
  const off = el("button", "act hint-off", "×");
  off.type = "button";
  off.title = "このボタンの列を出さない(設定は この PC に保存)";
  off.addEventListener("click", () => {
    store.set("quick", false);
    row.hidden = true;
    toast("ボタンの列を止めました。設定画面の「声」の欄から戻せます");
  });
  row.appendChild(off);
  row.hidden = false;
}

/** たくさん話したら、会話のふり返り(学ぶ → AI 先生)をすすめる */
function suggestDebrief() {
  const line = el("div", "sys");
  const a = el("a", "", "📝 ここまでの会話をふり返る →");
  a.href = "learn.html#ai";
  a.addEventListener("click", () => store.set("learn.aiMode", "debrief"));
  line.append("たくさん話しましたね。直し・言い換え・次の目標を AI 先生がまとめます。", a);
  chatEl.appendChild(line);
  scrollDown();
}

/** ナビの文を復習カード(聞いてまねする)にする。文の一部を選んでいれば、その部分だけ。
 * 長い返事は最初の 1〜2 文(160 字まで)にする。 */
async function keepPhrase(wrap, btn) {
  const bubble = wrap.querySelector(".bubble");
  const sel = window.getSelection();
  const picked = sel && !sel.isCollapsed && bubble.contains(sel.anchorNode) ? String(sel).trim() : "";
  const full = bubble.textContent.trim();
  let text = picked || full;
  if (text.length > 160) {
    const parts = text.match(/[^.!?]+[.!?]+["')\]]*\s*/g) || [text];
    text = "";
    for (const p of parts) {
      if (text && (text + p).length > 160) break;
      text += p;
    }
    text = text.trim().slice(0, 300);
  }
  if (!text) return;
  try {
    const j = await sendJSON("POST", "/api/learn/cards", {
      kind: "repeat", front: text, back: text, ja: text === full ? wrap.dataset.ja || "" : "", source: "chat",
    });
    btn.classList.add("on");
    toast(j.created ? `⭐ 復習カードにしました: "${text}"(「学ぶ」で練習できます)` : "⭐ もうカードにあります", 5000);
  } catch (e) {
    toast("カードにできませんでした: " + e.message);
  }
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
  for (const c of ev.changed || []) parts.push(el("span", "learned", "📝 覚え直しました: " + c));
  for (const f of ev.forgotten || []) parts.push(el("span", "learned", "🧹 忘れました: " + f));
  for (const f of ev.followups || []) parts.push(el("span", "learned", "📅 あとで聞きますね: " + f));
  for (const f of ev.followups_closed || []) parts.push(el("span", "learned", "✔ 予定のその後を聞けました: " + f));
  for (const m of ev.mastery || []) {
    parts.push(el("span", "learned", m.mastered
      ? `🏆 克服しました: ${m.pattern}(続けて ${m.need} 回、正しく使えました)`
      : `✅ 正しく使えました: ${m.pattern}(続けて ${m.streak}/${m.need} 回。${m.need} 回で克服)`));
  }
  if (ev.moment) parts.push(el("span", "learned", "✨ ふたりの名場面として覚えました: " + ev.moment));
  for (const [heard, meant] of ev.heard_fixes || []) {
    parts.push(el("span", "learned", `🎧 聞き間違いを覚えました: ${heard} → ${meant}(次から自動で直します。設定画面の「聞き取りの辞書」で変えられます)`));
  }
  if (ev.cards_added > 0) {
    const line = el("span", "learned", `⭐ 復習カードに ${ev.cards_added} 枚追加しました `);
    const link = el("a", "", "学ぶ →");
    link.href = "learn.html#review";
    line.appendChild(link);
    parts.push(line);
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
tts.onState = (mode) => {
  setAvatar(mode);
  micRec.noteTts(mode === "speaking");
  if (mode === "speaking" && state.listening && pcSpeaks()) {
    // 聞き取りの最中にナビの声(自分から話しかけた・🔊 もう一度)が流れ始めた。
    // マイクがナビの声を拾って送ってしまわないよう、この聞き取りは捨てて、声が終わってから聞き直す
    state.ttsOverlap = true;
    state.discardRound = true;
    state.resumeAfterTts = true;
    state.aborting = true;
    try { rec.abort(); } catch { /* 停止済み */ }
  } else if (mode === "" && state.resumeAfterTts) {
    state.resumeAfterTts = false;
    if (state.convMode && !state.busy) setTimeout(listen, 300);
  }
};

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
// 文字が届かなくても「声があった」とみなす長さ(秒)。アプリ(shim.js)は録音だけで聞くので、「Yes.」が落ちないように短め
const VOICED_MIN = IN_APP ? 0.25 : 0.4;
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

/** 話し終えたとみなすタイマー。時間が来ても、マイクにまだ声が聞こえていれば少しずつ待つ(最大 8 秒)。
 * Chrome の認識サービスの返事が数秒止まることがあり、そのまま区切ると文の途中で送ってしまう
 * (評価: 長い発話で途中で切れる割合 7% → 2%。tools/asr_eval/endpoint_eval.py)。 */
function armSilence(limit) {
  clearTimeout(silenceTimer);
  const started = Date.now();
  const check = () => {
    if (micRec.voiceWithin(800) && Date.now() - started < limit + 8000) {
      silenceTimer = setTimeout(check, 400);
      return;
    }
    try { rec.stop(); } catch { /* 停止済み */ }
  };
  silenceTimer = setTimeout(check, limit);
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
    state.ttsOverlap = !!tts.pending;
    updateMic(); setAvatar("listening");
    showLevel(true);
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
    armSilence(silenceLimit(finalText, interim));
  };
  rec.onerror = (e) => {
    if (state.aborting && e.error === "aborted") return;     // こちらから止めた
    state.lastError = e.error;
    if (e.error === "not-allowed" || e.error === "service-not-allowed") {
      state.convMode = false;
      toast(IN_APP ? "マイクの使用が許可されていません。スマホの設定の「アプリ」→「Navi」→「権限」で、マイクを許可してください。"
        : "マイクの使用が許可されていません。ブラウザのアドレスバーから許可してください。", 6000);
    } else if (e.error === "network") {
      toast("音声認識サービスに接続できません。");
    }
  };
  rec.onend = () => {
    clearTimeout(silenceTimer);
    state.listening = false;
    $("interim").hidden = true;
    showLevel(false);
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
    if (state.discardRound) {                // ナビの声が流れ始めたので、この聞き取りは使わない
      state.discardRound = false;
      micRec.cancel();
      updateMic();
      return;
    }
    if (text && !aborted) {
      state.failRounds = 0;
      finishVoice(text, alts, segments, whisper.on ? stopRecording() : cancelRecording());
    } else if (text) {
      cancelRecording();
      send(text, "voice", alts, segments, { overlap: state.ttsOverlap, heard: { engine: "chrome" } });   // 文字の送信などで止めた
    } else if (state.convMode && !state.busy && whisper.on && micRec.voicedSec() >= VOICED_MIN) {
      // Chrome は何も返さなかったが、マイクには声があった(認識サービスの不調・強いなまり など。アプリではいつもここ)。
      // 録音を Whisper で書き起こす(Whisper も聞き取れなければ、また聞き取りに戻る)
      finishVoice("", [], [], stopRecording());
    } else if (state.convMode && !state.busy) {
      cancelRecording();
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

async function listen() {
  if (!rec || state.listening || state.busy || !state.convMode || state.starting || state.pendingVoice) return;
  if (tts.pending && pcSpeaks()) { state.resumeAfterTts = true; return; }   // ナビが話し終えてから
  rec.lang = state.speechLang;
  state.ttsOverlap = false;
  let track = null;
  if (navigator.mediaDevices) {
    // マイクを先に開く: Whisper の録音・音の大きさのメーター・「まだ話している」の判断に使う
    // (選んだマイクがあれば、Chrome の聞き取りにも同じマイクを渡す)
    state.starting = true;
    try { track = await micRec.open(); } catch (e) { console.warn("マイクを開けません", e); }
    state.starting = false;
    if (!state.convMode || state.busy || state.listening) return;
    if (whisper.on && track) micRec.begin();
  }
  try {
    if (track && micRec.device) rec.start(track); else rec.start();
  } catch { /* すでに開始している */ }
}

// ---------------------------------------------------------------------------
// Whisper: Chrome の聞き取りと同時に声を録音し(recorder.js)、話し終えたら PC の Whisper で書き起こす
// (評価では誤り率 8.5% → 3.2%。名前・辞書の言葉・直前のナビの発言も先に教えられる)。
// 準備中・失敗・時間切れのときは Chrome の結果をそのまま使う。
// ---------------------------------------------------------------------------
const whisper = { on: false };
const advice = { code: "", at: 0 };

/** 録音を止めて { blob, maxDb, clipRatio, sec } を返す */
function stopRecording() { return micRec.end().catch(() => null); }
function cancelRecording() { micRec.cancel(); return Promise.resolve(null); }
function releaseMic() { micRec.close(); showLevel(false); }

/** 音の大きさのメーター(聞き取り中だけ出す) */
function showLevel(on) {
  const box = $("level");
  if (box) box.hidden = !on || !micRec.live();
}
micRec.onLevel = (db, peak) => {
  if (!state.listening) return;
  const box = $("level");
  if (!box) return;
  box.hidden = false;
  const pct = Math.max(0, Math.min(100, (db + 60) * (100 / 54)));     // -60dB〜-6dB を 0〜100%
  box.firstElementChild.style.width = pct + "%";
  box.classList.toggle("clip", peak > 0.985);
  box.classList.toggle("low", db < -50);
};

/** 聞き取りやすくするための一言(同じものは 2 分に 1 回まで) */
function showAdvice(a) {
  if (!a) return;
  const now = Date.now();
  if (a.code === advice.code && now - advice.at < 120000) return;
  advice.code = a.code;
  advice.at = now;
  toast("🎙 " + a.text, 6000);
}

async function transcribe(rec, chromeText) {
  const ctl = new AbortController();
  // 長い発話ほど時間がかかる(短い文で数秒。30 秒の発話でも待ちすぎない)
  const timer = setTimeout(() => ctl.abort(), Math.max(20000, (rec.sec || 10) * 1500 + 10000));
  try {
    const r = await fetch(api("/api/stt"), {
      method: "POST",
      headers: { "Content-Type": rec.blob.type || "audio/webm", "X-Chrome-Text": encodeURIComponent(chromeText || "") },
      body: rec.blob, signal: ctl.signal,
    });
    if (!r.ok) return null;          // 準備中 (503) など → Chrome の結果を使う
    return await r.json();
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** 話し終えたあと: Whisper で書き起こせたらそれを、だめなら Chrome の結果を送る。 */
async function finishVoice(text, alts, segments, recording) {
  const rec = await recording;
  let final = text;
  let heard = { engine: "chrome", chrome: text };
  // 録音がほとんど無音なら Whisper に送らない(時間の節約。Chrome の結果を使う)
  const silent = rec && rec.maxDb !== null && rec.maxDb < -62;
  if (rec && rec.blob && rec.blob.size > 2000 && !silent) {
    state.busy = true;                // 書き起こしの間は次を聞き取らない
    const box = $("interim");
    box.hidden = false;
    box.textContent = text + "  (Whisper で聞き取り中…)";
    reportInterim(text, true);
    setAvatar("thinking");
    reportPc();
    const w = await transcribe(rec, text);
    box.hidden = true;
    reportInterim("");
    state.busy = false;
    if (w && w.text) {
      final = w.text;
      heard = { engine: "whisper", model: w.model || "", chrome: text, lid: w.lid || "" };
      if (w.maybe_japanese) {
        heard.maybe_japanese = "1";
        showAdvice({ code: "ja", text: "日本語で話しましたか? ナビがくみ取って、英語での言い方を教えます。" });
      }
      alts = [text, ...alts].filter((a, i, all) => a && a !== final && all.indexOf(a) === i).slice(0, 3);
      segments = [];                  // Chrome の候補は Whisper の文と合わないので使わない
    } else if (w && text) {
      // Whisper は「はっきりした英語は聞こえなかった」と判断した。Chrome の文を送るが、ナビには当てにならないと伝える
      // (日本語で話すと Chrome は関係のない英語を書く。評価: 「今日はちょっと疲れました」→「kill yourself」)
      heard.unsure = "1";
      if (w.lid) heard.lid = w.lid;
    }
    if (w && w.advice && w.advice.length) showAdvice(w.advice[0]);
  } else if (rec && rec.maxDb !== null && rec.maxDb < -50) {
    showAdvice({ code: "quiet", text: "声が小さいようです。マイクに近づくか、マイクの音量を上げてください。" });
  }
  if (!final) {                       // どちらも聞き取れなかった(テレビの声など)。続いたらマイクを止める
    state.emptyRounds++;
    if (state.emptyRounds >= 4) {
      state.convMode = false;
      state.emptyRounds = 0;
      toast("しばらく聞き取れる声がなかったので、マイクを止めました。");
      updateMic();
    } else if (state.convMode && !state.busy) {
      setTimeout(listen, 250);
    }
    return;
  }
  if (store.get("confirmVoice", false)) {
    holdForConfirm(final, alts, segments, heard);
    return;
  }
  state.emptyRounds = 0;
  send(final, "voice", alts, segments, { overlap: state.ttsOverlap, heard });
}

/** 「確認してから送る」: 聞き取った文を入力欄に入れて待つ(直してから送ると、直した言葉を辞書に覚える) */
function holdForConfirm(text, alts, segments, heard) {
  state.pendingVoice = { original: text, alts, segments, heard };
  const input = $("textInput");
  input.value = text;
  input.classList.add("voice-pending");
  input.focus();
  input.setSelectionRange(text.length, text.length);
  $("hint").hidden = false;
  $("hint").textContent = "🎙 聞き取った文です。直す所があれば直して Enter(送信)。Esc で取り消して聞き直します。";
  reportPc();
}

function clearPendingVoice() {
  state.pendingVoice = null;
  $("textInput").classList.remove("voice-pending");
  $("hint").textContent = "マイクを押すと会話モード。話し終えると自動で送信し、ナビの返事が終わるとまた聞き取ります。";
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
  if (state.pendingVoice) clearPendingVoice();      // 確認待ちの文は、ふつうの入力として残す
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
/** 学習画面の「今日の目標フレーズ」を会話で使えた */
function showUsed(wrap, used) {
  if (!wrap || !used || !used.length) return;
  const note = el("div", "used-note");
  note.append("🎯 目標フレーズを使えました: " + used.map((u) => `"${u.back}"`).join("、") + " ");
  const link = el("a", "", "学ぶ →");
  link.href = "learn.html#today";
  note.appendChild(link);
  wrap.insertBefore(note, wrap.querySelector(".actions"));
}

/** ナビが前に教えた表現を、自分の言葉で使えた */
function showAdopted(wrap, adopted) {
  if (!wrap || !adopted || !adopted.length) return;
  const note = el("div", "used-note", "🎉 教わった表現を使えました: " + adopted.map((a) => `"${a}"`).join("、"));
  wrap.insertBefore(note, wrap.querySelector(".actions"));
}

/** 語彙・続けて話した日数の節目 */
function showMilestones(wrap, milestones) {
  if (!wrap || !milestones || !milestones.length) return;
  const note = el("div", "used-note", milestones.join("・") + " ");
  const link = el("a", "", "伸びを見る →");
  link.href = "growth.html";
  note.appendChild(link);
  wrap.insertBefore(note, wrap.querySelector(".actions"));
}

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

async function send(text, source, alts = [], segments = [], extra = {}) {
  text = text.trim();
  if (!text || state.busy) return;
  state.busy = true;
  $("sendBtn").disabled = true;
  if (state.listening) { state.aborting = true; rec.abort(); }
  tts.cancel();

  const userEl = addMessage({ role: "user", text, source });
  const h = extra.heard;
  if (h && h.engine) {          // どちらの聞き取りを使ったか(吹き出しにマウスを乗せると見える)
    userEl.querySelector(".bubble").title = `聞き取り: ${h.engine === "whisper" ? "Whisper " + (h.model || "") : "Chrome"}`
      + (h.chrome && h.engine === "whisper" ? `\nChrome の聞き取り: ${h.chrome}` : "");
  }
  let naviEl = null;
  let bubble = null;
  let replyId = null;
  let replyLen = 0;
  setAvatar("thinking");
  reportPc();

  try {
    const r = await fetch(api("/api/chat"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, source, alts, segments, overlap: !!extra.overlap, heard: extra.heard || {} }),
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
          if (ev.type === "ignored") {
            // ナビ自身の声をマイクが拾った(サーバが判断)。送らずに聞き直す
            userEl.remove();
            sysLine("🎙 ナビの声を拾ったようなので、送らずに聞き直します");
          } else if (ev.type === "user") {
            setMsgId(userEl, ev.id);
            showHeardFix(userEl, ev.text, ev.fixed);
            showUsed(userEl, ev.used);
            showAdopted(userEl, ev.adopted);
            showMilestones(userEl, ev.milestones);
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
            showHints(naviEl, ev.text);
            state.turnsHere = (state.turnsHere || 0) + 1;
            if (state.turnsHere === 8) suggestDebrief();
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
// ほかの画面(PC ↔ スマホのアプリ)や、ほかのアプリ(キャラクター API の「ナビ本人」)での会話: 表示だけ。
// 読み上げ・聞き取りは変えない(声は、話しているほうが出す)
// ---------------------------------------------------------------------------
const apiChat = { el: null, id: null, last: 0, origin: "" };
const HERE = IN_APP ? "app" : "pc";
const ELSEWHERE = { api: "🔌 ほかのアプリ(キャラクター API)からの会話です", app: "📱 スマホのアプリでの会話です", pc: "💻 PC の画面での会話です" };

function onApiChat(ev) {
  switch (ev.type) {
    case "chat_user":
      if (ev.origin !== apiChat.origin || Date.now() - apiChat.last > 5 * 60 * 1000) sysLine(ELSEWHERE[ev.origin] || ELSEWHERE.api);
      apiChat.last = Date.now();
      apiChat.origin = ev.origin;
      setMsgId(addMessage({ role: "user", text: ev.text }), ev.id);
      apiChat.el = null;
      break;
    case "chat_delta":
      if (!apiChat.el || apiChat.id !== ev.id) {
        apiChat.el = addMessage({ role: "assistant", text: "" });
        apiChat.el.querySelector(".bubble").classList.add("typing");
        apiChat.id = ev.id;
      }
      apiChat.el.querySelector(".bubble").textContent += ev.text;
      scrollDown();
      break;
    case "chat_done": {
      const w = apiChat.id === ev.id && apiChat.el ? apiChat.el : addMessage({ role: "assistant", text: ev.text });
      w.querySelector(".bubble").classList.remove("typing");
      w.querySelector(".bubble").textContent = ev.text;
      setMsgId(w, ev.id);
      apiChat.el = null;
      break;
    }
    case "chat_error":
      if (apiChat.el) apiChat.el.remove();
      apiChat.el = null;
      break;
    default: break;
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
      {
        const w = addMessage({ role: "user", text: ev.text });
        setMsgId(w, ev.id);
        showUsed(w, ev.used);
        showAdopted(w, ev.adopted);
        showMilestones(w, ev.milestones);
      }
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
  const pv = state.pendingVoice;
  if (pv) {
    clearPendingVoice();
    send(text, "voice", pv.alts, pv.segments, { heard: { ...pv.heard, original: pv.original } });
  } else {
    send(text, "text");
  }
});
$("textInput").addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.pendingVoice) {
    e.preventDefault();
    $("textInput").value = "";
    clearPendingVoice();
    if (state.convMode) listen();
  }
});

/** イベントが途切れていた間の会話を足す(スマホを閉じていた・Wi-Fi が切れた) */
async function catchUp() {
  if (state.busy) return;
  try {
    const j = await getJSON("/api/state");
    if (state.navi && j.navi !== state.navi) { location.reload(); return; }   // その間にナビを切り替えた
    if (state.busy) return;
    if (apiChat.el) { apiChat.el.remove(); apiChat.el = null; }
    for (const m of j.messages) if (!state.msgEls.has(m.id)) addMessage(m);
  } catch { /* 次につながったときに */ }
}

function connectEvents() {
  // role=chat = PC の画面が開いている(スマホのコントローラーに伝わる)。アプリは別の画面として数える
  const es = new EventSource(api("/api/events" + (IN_APP ? "" : "?role=chat")));
  let before = false;
  es.onopen = () => { if (before) { checkServer(); catchUp(); } before = true; };
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    switch (ev.type) {
      case "reflection": showReflection(ev); break;
      case "chat_user": case "chat_delta": case "chat_done": case "chat_error":
        if (ev.origin === "phone") onPhoneChat(ev);   // この画面から送った会話は send() が表示する
        else if (ev.origin !== HERE) onApiChat(ev);
        break;
      case "proactive":
        addMessage({ id: ev.id, role: "assistant", text: ev.text, proactive: true, kindJa: ev.kind_ja });
        if (!state.busy && pcSpeaks()) tts.say(ev.text);
        break;
      case "stage_up": growLine(`✨ ナビが成長しました: Lv.${ev.level} ${ev.code}(${ev.name})`
        + ((ev.abilities || []).length ? `。できるようになったこと: ${ev.abilities.slice(0, 3).join("、")}` : "")); break;
      case "closer": growLine(`💞 ナビとの親しさが「${ev.ja}」になりました`); break;
      case "star_up": growLine(`⭐ ナビとのきずなが、もっと深まりました(★${ev.stars})`); break;
      case "remote_mic": setConvMode(ev.on); break;
      case "phone_state": setPhoneSpeaker(ev.phone_speaker); break;
      case "phone_spoken": if (remote.wait && remote.wait.id === ev.id) finishWait(); break;
      case "profile":
        $("naviName").textContent = ev.name;
        document.title = `${ev.name} — Navi English Talk`;
        if (ev.readings) tts.readings = ev.readings;
        if (ev.voice) tts.setServerVoice(ev.voice);
        if (ev.summary && ev.reason !== "learned") sysLine(`設定が変わりました: ${ev.summary}`);
        break;
      case "notice": if (/失敗|エラー|error/i.test(ev.message)) toast(ev.message, 5000); break;
      case "navi_switched": location.reload(); break;   // ほかの画面でナビを切り替えた
      default: break;     // ほかの成長・内面の通知は成長画面で見る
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
  $("remoteBtn").title = on ? "スマホとつながっています(ナビの声はスマホから)" : "スマホで使う(アプリ・コントローラー)";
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

// --- スマホのアプリとつなぐ(talk/app_link.py) ---
function showAppLink(j) {
  $("appOff").hidden = j.on;
  $("appOn").hidden = !j.qr;
  // サーバが自分で作った SVG(QR コード)。文字列から組み立てたものではない
  if ($("appQr").dataset.url !== (j.url || "")) { $("appQr").innerHTML = j.qr || ""; $("appQr").dataset.url = j.url || ""; }
  const at = j.last && j.last.ts;
  $("appLast").textContent = at ? `✔ ${j.last.name} とつながりました(${new Date(at * 1000).toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" })})`
    : "スマホからの接続を待っています…";
  $("appError").hidden = !j.error;
  $("appError").textContent = j.error || "";
}
async function setAppLink(body) {
  try { showAppLink(await sendJSON("POST", "/api/app", body)); } catch (e) { toast("変えられませんでした: " + e.message); }
}
/** 窓が開いている間は、スマホがつながったかを見直す */
async function watchAppLink() {
  while ($("remoteDlg").open) {
    try { showAppLink(await getJSON("/api/app")); } catch { /* 次でもう一度 */ }
    await new Promise((r) => setTimeout(r, 2000));
  }
}
$("appStart").addEventListener("click", () => setAppLink({ on: true }));
$("appStop").addEventListener("click", () => setAppLink({ on: false }));
$("appRenew").addEventListener("click", () => {
  if (confirm("QR コードを作り直すと、いまつないでいるスマホのアプリは、つなぎ直しが要ります。作り直しますか?")) setAppLink({ renew: true });
});

async function openRemoteDialog() {
  const dlg = $("remoteDlg");
  try {
    showAppLink(await getJSON("/api/app"));
    showRemoteInfo(await getJSON("/api/remote/info"));
  } catch (e) {
    toast("サーバに接続できません: " + e.message);
    return;
  }
  dlg.showModal();
  watchAppLink();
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

// PC で作る声が使えなかった(モデルがない・PC が止まった)ときは、ブラウザの声で読んで知らせる
tts.onNotice = (text, err) => {
  sysLine(err && err.code === "not_downloaded" ? `${text} 設定画面の「声」でダウンロードできます。` : text);
};
let blockedShown = false;
tts.onBlocked = () => {
  if (blockedShown) return;
  blockedShown = true;
  sysLine("ナビの声を出すには、画面のどこかを一度クリックしてください(ブラウザの決まりで、最初に操作が必要です)。");
};
// 最初の操作で音の出口を開けておく(ナビから話しかけたときにも声が出るように)
for (const t of ["pointerdown", "keydown"]) document.addEventListener(t, () => tts.unlock(), { once: true });

async function init() {
  tts.init();
  updateTtsQuick();
  setupRecognition();
  const ok = await checkServer();
  if (!ok) return;
  remote.enabled = !!ok.remote && !IN_APP;   // コントローラーが動かすのは PC の画面だけ
  state.local = ok.llm === "local";
  naviPicker.mount($("naviPick"));
  // Whisper が使えるサーバなら録音する(準備中でも録音し、届かなければ Chrome の結果を使う)
  whisper.on = !!(ok.stt && ok.stt.engine === "whisper" && !ok.stt.error
    && navigator.mediaDevices && (micRec.supported || window.MediaRecorder));
  if (remote.enabled) reportPc(true);
  try {
    const j = await getJSON("/api/state");
    $("naviName").textContent = j.name;
    state.navi = j.navi;
    document.title = `${j.name} — Navi English Talk`;
    naviPicker.paint($("avatar"), j.hue);
    tts.readings = j.readings || [];
    tts.setServerVoice(j.voice);             // PC で作る声(Kokoro / Piper)なら、PC に声を頼む
    state.speechLang = store.get("speechLang", "") || j.speech.lang || "en-US";   // 設定画面で選べる
    if (store.get("rate", null) === null) tts.rate = j.speech.rate || 1;
    for (const m of j.messages) addMessage(m);
    if (!j.messages.length) sysLine("はじめまして。マイクを押して、英語で話しかけてみましょう。例: \"Hi! My name is ...\"");
    if (state.local) {
      sysLine("ローカル版で動いています(Claude を使いません)。ナビは 30 の話題で質問し、気持ち・したこと・予定に反応して、"
        + "間違いは正しい形で言い直します。「What can you do?」で、できること(クイズ・しりとり・ジョーク・フレーズ)を聞けます。"
        + "💡 で答え方のヒント、📖 で意味を調べられます。学ぶ画面のロールプレイ・読み物・質問箱もローカルで使えます。"
        + "入力欄の上のボタンで、ジョーク・クイズ・しりとりなどをすぐ始められます(押すと英語の頼み方がそのまま送られます)。");
      setupQuick();
    }
  } catch (e) {
    sysLine("読み込みに失敗しました: " + e.message);
  }
  connectEvents();
}

init();
