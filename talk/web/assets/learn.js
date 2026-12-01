/* 学習画面: 復習カード(間隔反復)・発音・書き取り・ロールプレイ・カードの管理・学習の記録。
 *
 * 採点はサーバ (talk/learn.py) が単語ごとに比べる。声で答えるときは、PC の Whisper(なければ Chrome の
 * 聞き取り)で書き起こす。手本の声はナビの声(PC で作る声があればそれ、なければブラウザの声)。
 * LLM を使わないので、ローカル版 (--local) でもすべて使える。
 */
"use strict";

const L = {
  home: null,
  health: null,
  queue: [],          // 復習するカード
  card: null,
  shown: false,       // 答えを見た
  lastCheck: null,
  sp: { list: [], i: 0, hidden: false },
  dc: { list: [], i: 0 },
  sc: null,           // ロールプレイ中 { data, step, passed, tries, done }
  listening: null,    // 録音中のボタン(押すと止める)
};

const KIND_LABEL = { fix: "あなたの間違いを直して言う", phrase: "日本語を英語で言う", repeat: "聞いて、まねして言う" };
const SOURCE_LABEL = { mistake: "あなたの間違い", taught: "ナビが教えた", saved: "保存した", chat: "会話から",
  scenario: "ロールプレイ", deck: "教材" };
const GRADE_LABEL = { again: "もう一度", hard: "難しい", good: "できた", easy: "かんたん" };

// ---------------------------------------------------------------------------
// 共通: タブ・声・聞き取り・採点の表示
// ---------------------------------------------------------------------------
function showTab(name) {
  for (const b of document.querySelectorAll("#tabs [role=tab]")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
  for (const s of document.querySelectorAll(".tab")) s.hidden = s.id !== "tab-" + name;
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  if (name === "review" && !L.queue.length) loadReview();
  if (name === "speak" && !L.sp.list.length) loadSentences("sp");
  if (name === "dictation" && !L.dc.list.length) loadSentences("dc");
  if (name === "cards") loadCards();
  if (name === "progress" || name === "today") loadHome();
}
for (const b of document.querySelectorAll("#tabs [role=tab]")) b.addEventListener("click", () => showTab(b.dataset.tab));

/** 手本を読む(この画面ではいつも声を出す) */
function speak(text, slow = false) {
  tts.cancel();
  const was = tts.enabled;
  tts.enabled = true;
  tts.say(text, slow ? 0.75 : undefined);
  tts.enabled = was;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** 1 回ぶん聞き取る。btn を押すと早めに終わる。PC の Whisper → Chrome の聞き取り の順に使う */
async function listenOnce(btn) {
  if (L.listening) { L.listening.stop = true; return null; }
  const wasSpeaking = tts.isSpeaking();
  tts.cancel();
  const label = btn.textContent;
  const job = { stop: false };
  L.listening = job;
  btn.classList.add("rec");
  btn.textContent = "■ 聞いています(押すと終わり)";
  try {
    const st = L.health && L.health.stt;
    const whisper = !!(st && st.engine === "whisper" && !st.error && Date.now() > (L.noWhisperUntil || 0)
      && navigator.mediaDevices && (micRec.supported || window.MediaRecorder));
    if (whisper) {
      await micRec.open();
      if (wasSpeaking) micRec.noteTts(false);   // 止めた手本の声の残りを録らない
      micRec.begin();
      const vad = micRec.live();                // 話し終えたのがわかる(MediaRecorder で録るときは、ボタンか時間で止める)
      const t0 = Date.now();
      let heard = false;
      while (!job.stop && Date.now() - t0 < 12000) {
        await sleep(100);
        if (!vad) continue;
        if (micRec.voiceWithin(300)) heard = true;
        if (heard && !micRec.voiceWithin(1300) && micRec.voicedSec() > 0.3) break;   // 話し終えた
        if (!heard && Date.now() - t0 > 7000) break;                                  // 何も聞こえない
      }
      btn.textContent = "書き起こしています…";
      const rec = await micRec.end();
      micRec.close();
      if (!rec || !rec.blob || (vad && !heard)) return "";
      const r = await fetch(api("/api/stt"), {
        method: "POST", body: rec.blob,
        headers: { "Content-Type": rec.blob.type || "audio/wav", "X-No-Context": "1", "X-No-Log": "1" },
      });
      if (r.ok) return (await r.json()).text || "";
      if (r.status !== 503) throw new Error(await errorText(r));
      // PC の聞き取り(Whisper)がまだ準備中: しばらくはブラウザの聞き取りを使う
      L.noWhisperUntil = Date.now() + 60000;
      toast("PC の聞き取りは準備中です。もう一度押して話してください(ブラウザの聞き取りを使います)", 6000);
      return null;
    }
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) throw new Error("このブラウザでは声で答えられません。入力してください");
    return await new Promise((resolve, reject) => {
      const rec = new SR();
      rec.lang = "en-US";
      rec.interimResults = false;
      rec.maxAlternatives = 1;
      let text = "";
      rec.onresult = (e) => { text = Array.from(e.results).map((x) => x[0].transcript).join(" "); };
      const timer = setInterval(() => { if (job.stop) rec.stop(); }, 150);   // もう一度押したら止める
      rec.onerror = (e) => {
        clearInterval(timer);
        if (e.error === "no-speech" || e.error === "aborted") resolve(""); else reject(new Error(e.error));
      };
      rec.onend = () => { clearInterval(timer); resolve(text); };
      rec.start();
    });
  } catch (e) {
    micRec.close();
    toast("聞き取れませんでした: " + e.message + "(マイクを許可するか、入力してください)", 6000);
    return null;
  } finally {
    L.listening = null;
    btn.classList.remove("rec");
    btn.textContent = label;
  }
}

/** 単語ごとの採点を描く(合っている単語は緑、違う・抜けた単語は赤) */
function renderDiff(box, res, opts = {}) {
  box.replaceChildren();
  const pct = Math.round(res.accuracy * 100);
  const head = el("div", "score " + (pct >= 90 ? "good" : pct >= 60 ? "mid" : "low"), `${pct}%`);
  head.title = "合っていた単語の割合";
  const line = el("div", "diff");
  for (const t of res.tokens) line.appendChild(el("span", "tok " + (t.ok ? "ok" : "ng"), t.t));
  box.append(head, line);
  if (res.extra && res.extra.length) box.appendChild(el("div", "muted small", "余分に聞こえた単語: " + res.extra.join(" ")));
  if (opts.heard !== false) box.appendChild(el("div", "muted small", "あなたの答え: " + (res.heard || "(なし)")));
  box.hidden = false;
}

async function check(expected, said, alts = []) {
  return sendJSON("POST", "/api/learn/check", { expected, said, alts });
}

// ---------------------------------------------------------------------------
// 今日・記録
// ---------------------------------------------------------------------------
async function loadHome() {
  try { L.home = await getJSON("/api/learn/home"); } catch (e) { toast("読み込めませんでした: " + e.message); return; }
  renderToday();
  renderProgress();
}

function renderToday() {
  const h = L.home;
  const s = h.summary;
  $("streak").textContent = s.streak ? `🔥 ${s.streak} 日連続` : "";
  $("localNote").hidden = !h.local;
  $("whoSub").textContent = `レベルの目安 ${h.level}`;
  const goals = $("goals");
  goals.replaceChildren();
  const rows = [
    ["review", "復習", s.today.reviews, s.goals.daily_reviews, `残り ${s.due} 枚 + 新しいカード ${s.new_left} 枚`],
    ["speak", "発音", s.today.shadow, s.goals.daily_shadow, "ナビの声をまねして言う"],
    ["scenes", "ロールプレイ", s.today.scenario, s.goals.daily_scenario, "カフェ・ホテル・病院など"],
  ];
  for (const [tab, name, done, goal, sub] of rows) {
    if (!goal) continue;
    const li = el("li", "goal" + (done >= goal ? " done" : ""));
    const bar = el("div", "bar");
    const fill = el("span");
    fill.style.width = `${Math.min(100, Math.round((100 * done) / goal))}%`;
    bar.appendChild(fill);
    const b = el("button", "chip-btn", done >= goal ? "もっとやる" : "はじめる");
    b.type = "button";
    b.addEventListener("click", () => showTab(tab));
    li.append(el("strong", "", name), bar, el("span", "muted small count", `${Math.round(done)} / ${goal}`),
      el("span", "muted small goal-sub", sub), b);
    goals.appendChild(li);
  }
  const allDone = rows.every(([, , done, goal]) => !goal || done >= goal);
  $("todayNote").textContent = !s.cards ? "まだカードがありません。「カード」で教材を追加するか、ナビと話して間違いを見つけてもらいましょう。"
    : allDone ? "今日の目標を達成しました。おつかれさま! ナビとの会話でも、覚えた言い方を使ってみましょう。" : "";
  renderMistakes($("todayMistakes"), h.mistakes);
}

function renderMistakes(box, list) {
  box.replaceChildren();
  if (!list.length) { box.appendChild(el("li", "empty", "まだありません。ナビと話すと、ここに出てきます。")); return; }
  for (const m of list) {
    const li = el("li");
    li.append(el("span", "wrong", m.wrong), " → ", el("span", "right", m.right), el("span", "muted small", ` (${m.pattern}・${Math.round(m.count)} 回)`));
    const b = el("button", "act", "▶");
    b.type = "button";
    b.title = "正しい言い方を聞く";
    b.addEventListener("click", () => speak(m.right));
    li.appendChild(b);
    box.appendChild(li);
  }
}

function renderProgress() {
  const s = L.home.summary;
  const t = s.totals;
  const pct = (x) => (x === null || x === undefined ? "-" : `${Math.round(x * 100)}%`);
  const tiles = [["連続", `${s.streak} 日`], ["復習した回数", t.reviews], ["復習の正解", pct(t.review_rate)],
    ["発音の平均", pct(t.shadow_acc)], ["書き取りの平均", pct(t.dictation_acc)], ["ロールプレイ", `${t.scenario} 回`],
    ["カード", `${s.cards} 枚`], ["会話", `${L.home.turns} 往復`]];
  $("pgTiles").replaceChildren(...tiles.map(([k, v]) => { const d = el("div", "tile"); d.append(el("span", "k", k), el("strong", "v", String(v))); return d; }));
  // 積み上げ棒(下から 復習・発音・書き取り・ロールプレイ)。色の順は固定(dataviz の検査済みの 4 色)
  const series = [["reviews", "復習", "s1"], ["shadow", "発音", "s2"], ["dictation", "書き取り", "s3"], ["scenario", "ロールプレイ", "s4"]];
  $("pgLegend").replaceChildren(...series.map(([, n, c]) => { const sp = el("span", "legend-item"); sp.append(el("i", "swatch " + c), n); return sp; }));
  const max = Math.max(1, ...s.last14.map((d) => d.reviews + d.shadow + d.dictation + d.scenario));
  const bars = $("pgBars");
  bars.replaceChildren();
  const tip = el("div", "tooltip");
  tip.hidden = true;
  for (const d of s.last14) {
    const col = el("div", "col");
    const stack = el("div", "stack");
    for (const [k, , c] of series) {
      if (!d[k]) continue;
      const seg = el("span", "seg " + c);
      seg.style.height = `${(100 * d[k]) / max}%`;
      stack.appendChild(seg);
    }
    col.append(stack, el("span", "day", String(Number(d.day.slice(8)))));
    col.addEventListener("pointerenter", () => {
      tip.replaceChildren(el("strong", "", d.day));
      for (const [k, n, c] of series) {
        const row = el("div", "tip-row");
        row.append(el("i", "swatch " + c), el("span", "", n), el("strong", "tip-v", `${d[k]} 回`));
        tip.appendChild(row);
      }
      tip.hidden = false;
      const x = col.offsetLeft + col.offsetWidth / 2 - tip.offsetWidth / 2;
      tip.style.left = `${Math.max(0, Math.min(bars.clientWidth - tip.offsetWidth, x))}px`;
    });
    col.addEventListener("pointerleave", () => { tip.hidden = true; });
    bars.appendChild(col);
  }
  bars.appendChild(tip);
  const table = el("table");
  const head = el("tr");
  for (const x of ["日付", "復習", "発音", "書き取り", "ロールプレイ"]) head.appendChild(el("th", "", x));
  table.appendChild(head);
  for (const d of s.last14) {
    const tr = el("tr");
    for (const x of [d.day, d.reviews, d.shadow, d.dictation, d.scenario]) tr.appendChild(el("td", "", String(x)));
    table.appendChild(tr);
  }
  $("pgTable").replaceChildren(table);
  renderMistakes($("pgMistakes"), L.home.mistakes);
}

// ---------------------------------------------------------------------------
// 復習
// ---------------------------------------------------------------------------
async function loadReview() {
  try {
    const j = await getJSON("/api/learn/review?limit=50");
    L.queue = j.cards;
  } catch (e) { toast("読み込めませんでした: " + e.message); return; }
  nextCard();
}

function nextCard() {
  L.card = L.queue.shift() || null;
  L.shown = false;
  L.lastCheck = null;
  const has = !!L.card;
  $("reviewBox").hidden = !has;
  $("reviewEmpty").hidden = has;
  $("reviewCount").textContent = has ? `残り ${L.queue.length + 1} 枚` : "";
  if (!has) {
    const box = $("reviewEmpty");
    box.replaceChildren(el("p", "", "いま復習するカードはありません。"));
    const b = el("button", "chip-btn", "カードを追加する");
    b.type = "button";
    b.addEventListener("click", () => showTab("cards"));
    const b2 = el("button", "chip-btn", "発音の練習をする");
    b2.type = "button";
    b2.addEventListener("click", () => showTab("speak"));
    box.append(b, " ", b2);
    loadHome();
    return;
  }
  const c = L.card;
  $("rvKind").textContent = KIND_LABEL[c.kind] + (c.source ? `・${SOURCE_LABEL[c.source.split(":")[0]] || ""}` : "");
  const front = $("rvFront");
  front.classList.toggle("en", c.kind !== "phrase");
  front.textContent = c.kind === "repeat" ? "(聞いて、まねして言いましょう)" : c.front;
  $("rvListen").hidden = c.kind !== "repeat";
  $("rvInput").value = "";
  $("rvResult").hidden = true;
  $("rvGrades").hidden = true;
  if (c.kind === "repeat") speak(c.back);
}

async function answerCard(said) {
  const c = L.card;
  if (!c) return;
  try { L.lastCheck = await check(c.back, said, c.alts || []); } catch (e) { toast(e.message); return; }
  showAnswer(L.lastCheck);
}

function showAnswer(res) {
  const c = L.card;
  L.shown = true;
  const box = $("rvResult");
  if (res) renderDiff(box, res);
  else box.replaceChildren();
  const ans = el("div", "answer");
  ans.append(el("span", "k", "答え"), el("strong", "en", c.back));
  const play = el("button", "act", "▶");
  play.type = "button";
  play.addEventListener("click", () => speak(c.back));
  ans.appendChild(play);
  box.appendChild(ans);
  if (c.kind === "repeat") $("rvFront").textContent = c.back;
  if (c.note && c.kind === "fix") box.appendChild(el("div", "why small", c.note));
  if (c.note && c.source === "scenario") box.appendChild(el("div", "muted small", "相手のせりふ: " + c.note));
  if (c.ja && c.kind !== "phrase") box.appendChild(el("div", "muted small", c.ja));
  box.hidden = false;
  if (!res) speak(c.back);
  renderGrades(res ? res.grade : "again");
}

function renderGrades(suggest) {
  const box = $("rvGrades");
  box.replaceChildren();
  for (const g of ["again", "hard", "good", "easy"]) {
    const b = el("button", "grade " + g + (g === suggest ? " suggest" : ""));
    b.type = "button";
    b.append(el("span", "", GRADE_LABEL[g]), el("span", "muted small", L.card.next ? L.card.next[g] : ""));
    b.addEventListener("click", () => gradeCard(g));
    box.appendChild(b);
  }
  box.hidden = false;
}

async function gradeCard(grade) {
  const c = L.card;
  if (!c) return;
  try {
    await sendJSON("POST", "/api/learn/review", { id: c.id, grade, accuracy: L.lastCheck ? L.lastCheck.accuracy : null });
  } catch (e) { toast("記録できませんでした: " + e.message); }
  if (grade === "again") L.queue.splice(Math.min(3, L.queue.length), 0, { ...c, next: c.next });   // 少しあとにもう一度
  nextCard();
}

$("rvMic").addEventListener("click", async () => {
  const said = await listenOnce($("rvMic"));
  if (said !== null) { $("rvInput").value = said; answerCard(said); }
});
$("rvCheck").addEventListener("click", () => answerCard($("rvInput").value));
$("rvInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); answerCard($("rvInput").value); } });
$("rvShow").addEventListener("click", () => { if (L.card) { L.lastCheck = null; showAnswer(null); } });
$("rvPlay").addEventListener("click", () => L.card && speak(L.card.back));
$("rvSlow").addEventListener("click", () => L.card && speak(L.card.back, true));
$("rvReveal").addEventListener("click", () => { if (L.card) $("rvFront").textContent = L.card.back; });

// ---------------------------------------------------------------------------
// 発音・書き取り
// ---------------------------------------------------------------------------
function fillSources() {
  const opts = [["deck:talk", "会話を続けるひとこと"], ["deck:daily", "毎日のこと"], ["deck:travel", "旅行"],
    ["deck:work", "仕事"], ["deck:feelings", "気持ちを伝える"], ["scenes", "ロールプレイの答え"],
    ["mistakes", "あなたの間違いの正しい形"], ["cards", "自分のカード"], ["navi", "ナビが最近言った文"]];
  for (const id of ["spSource", "dcSource"]) {
    const sel = $(id);
    sel.replaceChildren(...opts.map(([v, t]) => { const o = el("option", "", t); o.value = v; return o; }));
    sel.value = store.get("learn." + id, "deck:talk");
    if (!sel.value) sel.value = "deck:talk";       // 前に選んだ種類がなくなっていたら
    sel.addEventListener("change", () => { store.set("learn." + id, sel.value); loadSentences(id === "spSource" ? "sp" : "dc"); });
  }
}

async function loadSentences(which) {
  const src = $(which === "sp" ? "spSource" : "dcSource").value;
  try {
    const j = await getJSON(`/api/learn/sentences?source=${encodeURIComponent(src)}&n=10`);
    L[which] = { list: j.sentences, i: 0, hidden: which === "sp" ? L.sp.hidden : false };
  } catch (e) { toast("読み込めませんでした: " + e.message); return; }
  if (!L[which].list.length) toast("この種類の文はまだありません。ほかの文を選んでください。", 5000);
  if (which === "sp") showSpeak(); else showDictation();
}

function current(which) { return L[which].list[L[which].i] || null; }

function showSpeak() {
  const s = current("sp");
  $("spText").textContent = s ? (L.sp.hidden ? "(文字を隠しています)" : s.en) : "-";
  $("spJa").textContent = s && s.ja ? s.ja : "";
  $("spResult").hidden = true;
  if (s) speak(s.en);
}

$("spPlay").addEventListener("click", () => { const s = current("sp"); if (s) speak(s.en); });
$("spSlow").addEventListener("click", () => { const s = current("sp"); if (s) speak(s.en, true); });
$("spHide").addEventListener("click", () => {
  L.sp.hidden = !L.sp.hidden;
  $("spHide").textContent = L.sp.hidden ? "文字を見せる" : "文字を隠す";
  const s = current("sp");
  $("spText").textContent = s ? (L.sp.hidden ? "(文字を隠しています)" : s.en) : "-";
});
$("spMic").addEventListener("click", async () => {
  const s = current("sp");
  if (!s) return;
  const said = await listenOnce($("spMic"));
  if (said === null) return;
  let res;
  try { res = await check(s.en, said); } catch (e) { toast(e.message); return; }
  renderDiff($("spResult"), res);
  $("spText").textContent = s.en;
  sendJSON("POST", "/api/learn/practice", { kind: "shadow", accuracy: res.accuracy }).catch(() => {});
  if (res.accuracy >= 0.9) toast("よく言えました!");
});
$("spNext").addEventListener("click", () => {
  if (L.sp.i + 1 >= L.sp.list.length) { loadSentences("sp"); return; }
  L.sp.i++;
  showSpeak();
});

function showDictation() {
  const s = current("dc");
  $("dcInput").value = "";
  $("dcResult").hidden = true;
  $("dcHint").textContent = s ? `${s.en.split(/\s+/).length} 語` : "";
  if (s) speak(s.en);
}
$("dcPlay").addEventListener("click", () => { const s = current("dc"); if (s) speak(s.en); });
$("dcSlow").addEventListener("click", () => { const s = current("dc"); if (s) speak(s.en, true); });
async function checkDictation() {
  const s = current("dc");
  if (!s) return;
  let res;
  try { res = await check(s.en, $("dcInput").value); } catch (e) { toast(e.message); return; }
  renderDiff($("dcResult"), res, { heard: false });
  const ans = el("div", "answer");
  ans.append(el("span", "k", "正解"), el("strong", "en", s.en));
  if (s.ja) ans.append(el("span", "muted small", " " + s.ja));
  $("dcResult").appendChild(ans);
  sendJSON("POST", "/api/learn/practice", { kind: "dictation", accuracy: res.accuracy }).catch(() => {});
}
$("dcCheck").addEventListener("click", checkDictation);
$("dcInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); checkDictation(); } });
$("dcNext").addEventListener("click", () => {
  if (L.dc.i + 1 >= L.dc.list.length) { loadSentences("dc"); return; }
  L.dc.i++;
  showDictation();
});

// ---------------------------------------------------------------------------
// ロールプレイ
// ---------------------------------------------------------------------------
function renderScenes() {
  const box = $("sceneList");
  box.replaceChildren();
  for (const s of L.home.scenarios) {
    const li = el("li", "scene-item" + (s.plays ? " played" : ""));
    const head = el("div");
    head.append(el("strong", "", s.title), el("span", "tag", s.level), el("span", "muted small", ` ${s.steps} 回の受け答え`));
    li.append(head, el("div", "muted small", `${s.desc} ナビは「${s.role}」です。`));
    if (s.plays) li.appendChild(el("div", "small", `✓ ${s.plays} 回 ・ いちばん良かったとき ${Math.round(s.best * 100)}%`));
    const b = el("button", "chip-btn", s.plays ? "もう一度" : "はじめる");
    b.type = "button";
    b.addEventListener("click", () => startScene(s.id));
    li.appendChild(b);
    box.appendChild(li);
  }
}

async function startScene(id) {
  let data;
  try { data = await getJSON("/api/learn/scenarios/" + encodeURIComponent(id)); } catch (e) { toast(e.message); return; }
  L.sc = { data, step: 0, passed: 0, tries: 0, done: false, models: [] };
  $("sceneList").hidden = true;
  $("scene").hidden = false;
  $("scTitle").textContent = data.title;
  $("scRole").textContent = `ナビ = ${data.role}`;
  $("scLog").replaceChildren(el("div", "sys", data.desc));
  $("scAnswer").hidden = false;
  $("scTaskBox").hidden = false;
  sceneStep();
}

function sceneBubble(who, text, ja) {
  const wrap = el("div", "msg " + (who === "navi" ? "navi" : "user"));
  wrap.appendChild(el("div", "bubble", text));
  if (who === "navi") {
    const actions = el("div", "actions");
    const play = el("button", "act", "▶");
    play.type = "button";
    play.addEventListener("click", () => speak(text));
    const slow = el("button", "act", "🐢");
    slow.type = "button";
    slow.title = "ゆっくり";
    slow.addEventListener("click", () => speak(text, true));
    const tr = el("button", "act", "訳");
    tr.type = "button";
    tr.addEventListener("click", () => { const j = wrap.querySelector(".ja"); if (j) j.hidden = !j.hidden; });
    actions.append(play, slow, tr);
    wrap.appendChild(actions);
    const j = el("div", "ja", ja || "");
    j.hidden = true;
    wrap.appendChild(j);
  }
  $("scLog").appendChild(wrap);
  wrap.scrollIntoView({ block: "nearest" });
  return wrap;
}

function sceneStep() {
  const sc = L.sc;
  const st = sc.data.steps[sc.step];
  sc.tries = 0;
  sceneBubble("navi", st.navi, st.ja);
  $("scTask").textContent = st.task;
  $("scInput").value = "";
  $("scResult").hidden = true;
  speak(st.navi);
}

async function sceneAnswer(said) {
  const sc = L.sc;
  if (!sc || sc.done || !said.trim()) return;
  const st = sc.data.steps[sc.step];
  sc.tries++;
  sceneBubble("user", said);
  $("scInput").value = "";
  let res;
  try { res = await sendJSON("POST", `/api/learn/scenarios/${sc.data.id}/check`, { step: sc.step, answer: said }); }
  catch (e) { toast(e.message); return; }
  const box = $("scResult");
  box.replaceChildren();
  box.appendChild(el("div", "verdict " + (res.pass ? "good" : "mid"),
    res.pass ? "✓ 伝わりました" : "△ もう少し: " + st.task + "(下の答えの例を参考に)"));
  for (const c of res.corrections || []) {
    const fix = el("div", "fix small");
    fix.append(el("span", "wrong", c.original), " → ", el("span", "right", c.corrected), el("span", "why", c.explanation));
    box.appendChild(fix);
  }
  const model = el("div", "answer");
  model.append(el("span", "k", "答えの例"), el("strong", "en", res.model));
  const play = el("button", "act", "▶");
  play.type = "button";
  play.addEventListener("click", () => speak(res.model));
  model.appendChild(play);
  box.appendChild(model);
  const row = el("div", "row-chips");
  if (!res.pass) {
    const again = el("button", "chip-btn", "もう一度言う");
    again.type = "button";
    again.addEventListener("click", () => { box.hidden = true; $("scInput").focus(); });
    row.appendChild(again);
  }
  if (res.pass || sc.tries >= 2) {
    const next = el("button", "chip-btn primary-chip", sc.step + 1 < sc.data.steps.length ? "次へ →" : "おわり");
    next.type = "button";
    next.addEventListener("click", () => {
      if (res.pass && sc.tries === 1) sc.passed++;
      sc.models.push({ task: st.task, model: st.model, navi: st.navi, ja: st.ja });
      sc.step++;
      if (sc.step < sc.data.steps.length) sceneStep(); else finishScene();
    });
    row.appendChild(next);
  }
  box.appendChild(row);
  box.hidden = false;
  if (res.pass) speak(res.model, false);
}

async function finishScene() {
  const sc = L.sc;
  sc.done = true;
  $("scAnswer").hidden = true;
  $("scTaskBox").hidden = true;
  const total = sc.data.steps.length;
  try { await sendJSON("POST", `/api/learn/scenarios/${sc.data.id}/done`, { passed: sc.passed, total }); } catch { /* 記録できなくても続ける */ }
  const box = $("scResult");
  box.replaceChildren(el("div", "verdict good", `おつかれさま! 1 回で伝わったのは ${sc.passed} / ${total} 回でした。`));
  const add = el("button", "chip-btn", "この会話の言い方をカードにする");
  add.type = "button";
  add.addEventListener("click", async () => {
    let n = 0;
    for (const m of sc.models) {
      try {
        // 問題は「相手のせりふ(日本語)+ すること」、答えは答えの例。相手の英語のせりふは答えのあとに出す
        const j = await sendJSON("POST", "/api/learn/cards", {
          kind: "phrase", front: `${sc.data.role}「${m.ja}」→ ${m.task}`, back: m.model, ja: m.task,
          note: m.navi, source: "scenario",
        });
        if (j.created) n++;
      } catch { /* 次へ */ }
    }
    toast(`${n} 枚のカードを追加しました(復習に出てきます)`);
    add.disabled = true;
  });
  const back = el("button", "chip-btn", "一覧に戻る");
  back.type = "button";
  back.addEventListener("click", quitScene);
  const row = el("div", "row-chips");
  row.append(add, back);
  box.appendChild(row);
  box.hidden = false;
  loadHome().then(renderScenes);
}

function quitScene() {
  L.sc = null;
  tts.cancel();
  $("scene").hidden = true;
  $("sceneList").hidden = false;
}

$("scQuit").addEventListener("click", quitScene);
$("scMic").addEventListener("click", async () => {
  const said = await listenOnce($("scMic"));
  if (said) sceneAnswer(said);
  else if (said === "") toast("聞き取れませんでした。もう一度言うか、入力してください。");
});
$("scSend").addEventListener("click", () => sceneAnswer($("scInput").value));
$("scInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); sceneAnswer($("scInput").value); } });
$("scHint").addEventListener("click", () => {
  const sc = L.sc;
  if (!sc || sc.done) return;
  const st = sc.data.steps[sc.step];
  toast(`答えの例: ${st.model}`, 6000);
});

// ---------------------------------------------------------------------------
// カード
// ---------------------------------------------------------------------------
function renderDecks() {
  const box = $("deckList");
  box.replaceChildren();
  for (const d of L.home.decks) {
    const li = el("li");
    const head = el("div", "pack-head");
    head.append(el("strong", "", d.title), el("span", "muted small", `${d.count} フレーズ`));
    const done = d.added >= d.count;
    const b = el("button", "chip-btn", done ? "✓ 追加済み" : d.added ? `残りを追加(${d.count - d.added})` : "追加する");
    b.type = "button";
    b.disabled = done;
    b.addEventListener("click", async () => {
      try {
        const j = await sendJSON("POST", `/api/learn/decks/${d.id}/add`, {});
        toast(`${j.added} 枚追加しました。1 日 ${L.home.summary.settings.new_per_day} 枚ずつ新しいカードとして出てきます。`, 5000);
        await loadHome();
        renderDecks();
        loadCards();
      } catch (e) { toast("追加できませんでした: " + e.message); }
    });
    head.appendChild(b);
    li.append(head, el("div", "pack-desc", d.desc));
    box.appendChild(li);
  }
}

async function loadCards() {
  if (!L.home) await loadHome();
  renderDecks();
  fillCardSettings();
  const src = $("cdSource").value, q = $("cdQuery").value.trim();
  let j;
  try { j = await getJSON(`/api/learn/cards?source=${encodeURIComponent(src)}&q=${encodeURIComponent(q)}`); }
  catch (e) { toast(e.message); return; }
  $("cardsCount").textContent = `${L.home.summary.cards} 枚`;
  const box = $("cardList");
  box.replaceChildren();
  if (!j.cards.length) box.appendChild(el("li", "empty", "カードはまだありません。"));
  for (const c of j.cards.slice(0, 200)) {
    const li = el("li");
    const main = el("div", "c-main");
    main.append(el("span", "tag", SOURCE_LABEL[c.source.split(":")[0]] || c.source),
      el("span", "", c.kind === "fix" ? `${c.front} → ` : c.kind === "phrase" ? `${c.front} → ` : ""), el("strong", "en", c.back));
    const due = c.seen ? `次は ${new Date(c.due * 1000).toLocaleDateString("ja-JP", { month: "numeric", day: "numeric" })}` : "まだ出ていない";
    main.appendChild(el("span", "muted small", ` ・ ${due}`));
    const play = el("button", "act", "▶");
    play.type = "button";
    play.addEventListener("click", () => speak(c.back));
    const del = el("button", "act", "削除");
    del.type = "button";
    del.addEventListener("click", async () => {
      if (!confirm(`カード「${c.back}」を削除します。よろしいですか?`)) return;
      try { await sendJSON("POST", `/api/learn/cards/${c.id}/delete`, {}); li.remove(); await loadHome(); renderDecks(); }
      catch (e) { toast(e.message); }
    });
    li.append(main, play, del);
    box.appendChild(li);
  }
  if (j.total > 200) box.appendChild(el("li", "empty", `ほか ${j.total - 200} 枚(さがすで絞り込めます)`));
}
$("cdSource").addEventListener("change", loadCards);
let cdTimer = 0;
$("cdQuery").addEventListener("input", () => { clearTimeout(cdTimer); cdTimer = setTimeout(loadCards, 300); });

function fillCardSettings() {
  const s = L.home.summary.settings;
  $("setReviews").value = s.daily_reviews;
  $("setNew").value = s.new_per_day;
  $("setShadow").value = s.daily_shadow;
  $("setScene").value = s.daily_scenario;
  $("setAuto").checked = !!s.auto_add;
}
async function saveSettings() {
  try {
    await sendJSON("POST", "/api/learn/settings", {
      daily_reviews: Number($("setReviews").value), new_per_day: Number($("setNew").value),
      daily_shadow: Number($("setShadow").value), daily_scenario: Number($("setScene").value), auto_add: $("setAuto").checked,
    });
    toast("保存しました");
    loadHome();
  } catch (e) { toast("保存できませんでした: " + e.message); }
}
for (const id of ["setReviews", "setNew", "setShadow", "setScene", "setAuto"]) $(id).addEventListener("change", saveSettings);

// ---------------------------------------------------------------------------
(async () => {
  tts.init();
  fillSources();
  const health = await checkServer();
  if (!health || health.outdated) return;
  L.health = health;
  try {
    const st = await getJSON("/api/state");
    tts.readings = st.readings || [];
    tts.setServerVoice(st.voice);
    if (store.get("rate", null) === null) tts.rate = (st.speech && st.speech.rate) || 1;
  } catch { /* 声はブラウザの声で */ }
  await loadHome();
  renderScenes();
  const tab = (location.hash || "#today").slice(1);
  showTab(["today", "review", "speak", "dictation", "scenes", "cards", "progress"].includes(tab) ? tab : "today");
})();
