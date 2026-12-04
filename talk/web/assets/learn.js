/* 学習画面(1): 今日・復習・発音(まねして言う)・書き取り・ロールプレイ・カード・記録と、共通の部品。
 * 文法・クイズ・聞き分け・英作文・レベル診断は learn-more.js。
 *
 * 採点はサーバ (talk/learn.py) が単語ごとに比べる。声で答えるときは、PC の Whisper(なければ Chrome の
 * 聞き取り)で書き起こす。手本の声はナビの声(PC で作る声があればそれ、なければブラウザの声)。
 * Claude を使うのは英作文の添削・AI のロールプレイ・AI 先生。ローカル版 (--local) では、それらも用意した教材と
 * 決まりで動く(talk/local_teach.py)ので、すべての機能が使える。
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
  sc: null,           // 台本のロールプレイ { data, step, passed, tries, done, models }
  ai: null,           // AI のロールプレイ { id, situation, role, data, messages, goals, done, busy }
  listening: null,    // 録音中のボタン(押すと止める)
  drillKeys: null,    // 練習問題のキーボード操作(learn-more.js)
  scLevel: store.get("learn.scLevel", ""),
  dkLevel: store.get("learn.dkLevel", ""),
};

const KIND_LABEL = { fix: "あなたの間違いを直して言う", phrase: "日本語を英語で言う", repeat: "聞いて、まねして言う" };
const SOURCE_LABEL = { mistake: "あなたの間違い", taught: "ナビが教えた", saved: "保存した", chat: "会話から",
  scenario: "ロールプレイ", deck: "教材", writing: "英作文", lesson: "文法・クイズ", reading: "読み物", ask: "質問箱",
  review: "会話のふり返り" };
const GRADE_LABEL = { again: "もう一度", hard: "難しい", good: "できた", easy: "かんたん" };
const TABS = ["today", "ai", "placement", "review", "lessons", "quiz", "speak", "dictation", "write", "scenes", "cards",
  "progress"];
const LEVELS = ["A1", "A2", "B1"];

// ---------------------------------------------------------------------------
// 共通: タブ・ボタン・声・聞き取り・採点の表示
// ---------------------------------------------------------------------------
function currentTab() {
  const s = document.querySelector(".tab:not([hidden])");
  return s ? s.id.slice(4) : "";
}

function showTab(name) {
  if (!TABS.includes(name)) name = "today";
  for (const b of document.querySelectorAll("#tabs [role=tab]")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
  for (const s of document.querySelectorAll(".tab")) s.hidden = s.id !== "tab-" + name;
  if (name !== "placement" && location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  const b = document.querySelector(`#tabs [data-tab="${name}"]`);
  const strip = $("tabs");
  if (b && strip.scrollWidth > strip.clientWidth) {     // 横に並んだタブだけを動かす(ページは動かさない)
    strip.scrollLeft = Math.max(0, b.offsetLeft - strip.offsetLeft - (strip.clientWidth - b.offsetWidth) / 2);
  }
  if (name === "review" && !L.card) loadReview();
  if (name === "speak") {
    const mode = store.get("learn.spMode", "shadow");
    if (mode === "shadow") { if (!L.sp.list.length) loadSentences("sp"); } else if (!L.pairs) startPairs(mode);
  }
  if (name === "dictation" && !L.dc.list.length) loadSentences("dc");
  if (name === "cards") loadCards();
  if (name === "progress" || name === "today") loadHome();
  if (name === "scenes" && L.home) renderScenes();
  if (name === "lessons") openLessonsTab();     // learn-more.js
  if (name === "quiz") openQuizTab();
  if (name === "write") openWriteTab();
  if (name === "placement") startPlacement();
  if (name === "ai") openAiTab();               // learn-ai.js
}
for (const b of document.querySelectorAll("#tabs [role=tab]")) b.addEventListener("click", () => showTab(b.dataset.tab));

/** ボタンを作る */
function btn(text, cls, onClick, title) {
  const b = el("button", cls || "chip-btn", text);
  b.type = "button";
  if (title) b.title = title;
  if (onClick) b.addEventListener("click", onClick);
  return b;
}

/** 手本を読む(この画面ではいつも声を出す) */
function speak(text, slow = false) {
  tts.cancel();
  const was = tts.enabled;
  tts.enabled = true;
  tts.say(text, slow ? 0.75 : undefined);
  tts.enabled = was;
}

function playBtn(text, cls = "act") {
  return btn("▶", cls, () => speak(text), "聞く");
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** 1 回ぶん聞き取る。btn を押すと早めに終わる。PC の Whisper → Chrome の聞き取り の順に使う */
async function listenOnce(button) {
  if (L.listening) { L.listening.stop = true; return null; }
  const wasSpeaking = tts.isSpeaking();
  tts.cancel();
  const label = button.textContent;
  const job = { stop: false };
  L.listening = job;
  button.classList.add("rec");
  button.textContent = "■ 聞いています(押すと終わり)";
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
      button.textContent = "書き起こしています…";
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
    button.classList.remove("rec");
    button.textContent = label;
  }
}

/** 単語ごとの採点を描く(合っている単語は緑、違う・抜けた単語は赤の波線) */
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

/** 比べるための単語(小文字・記号なし) */
function words(s) {
  return String(s || "").toLowerCase().replace(/[’]/g, "'").replace(/[^a-z0-9' ]+/g, " ").split(/\s+/).filter(Boolean);
}

/** カードにする */
async function addCard(payload, quiet = false) {
  try {
    const j = await sendJSON("POST", "/api/learn/cards", payload);
    if (!quiet) toast(j.created ? "⭐ カードにしました(復習に出てきます)" : "もうカードにあります");
    return j.created;
  } catch (e) { toast("カードにできませんでした: " + e.message); return false; }
}

/** 記録を送ったあと: XP・レベル・バッジが増えていたら知らせ、見出しを更新する */
function afterSummary(next) {
  if (!next) return;
  const prev = L.home && L.home.summary;
  if (prev) {
    const gain = next.xp - prev.xp;
    const msgs = [];
    if (gain > 0) msgs.push(`+${gain} XP`);
    if (next.level.level > prev.level.level) msgs.push(`🎉 Lv ${next.level.level} になりました!`);
    const had = new Set(prev.badges.filter((b) => b.done).map((b) => b.id));
    for (const b of next.badges) if (b.done && !had.has(b.id)) msgs.push(`🏅 バッジ「${b.icon} ${b.title}」`);
    if (next.today.xp >= next.goals.daily_xp && prev.today.xp < prev.goals.daily_xp) msgs.push("🎯 今日の XP の目標を達成!");
    if (msgs.length) toast(msgs.join("  "), msgs.length > 1 ? 5000 : 2500);
  }
  if (L.home) L.home.summary = next;
  renderHeader();
}

function renderHeader() {
  if (!L.home) return;
  const s = L.home.summary;
  const lv = s.level;
  $("whoSub").textContent = `Lv ${lv.level} ・ ${s.xp} XP ・ ${L.home.user_level}`;
  $("whoSub").title = `学習のレベル ${lv.level}・XP ${s.xp}・英語のレベルの目安 ${L.home.user_level}`;
  $("lvBadge").textContent = `Lv ${lv.level}`;
  $("lvFill").style.width = `${Math.round((100 * (lv.xp - lv.from)) / Math.max(1, lv.to - lv.from))}%`;
  $("lvText").textContent = `あと ${lv.to - lv.xp} XP で Lv ${lv.level + 1}`;
}

/** カードを直すフォーム */
function cardEditor(c, onDone) {
  const box = el("div", "edit-form");
  const fields = [];
  const add = (key, label, value, show = true) => {
    if (!show) return;
    const f = el("label", "field", label);
    const input = el("input");
    input.type = "text";
    input.value = value || "";
    input.dataset.key = key;
    f.appendChild(input);
    box.appendChild(f);
    fields.push(input);
  };
  add("front", c.kind === "fix" ? "間違えた言い方" : "問題(日本語)", c.front, c.kind !== "repeat");
  add("back", "答え(英語)", c.back);
  add("ja", "日本語訳", c.ja);
  add("note", "メモ", c.note);
  const row = el("div", "row-chips");
  row.append(
    btn("保存", "chip-btn primary-chip", async () => {
      const body = {};
      for (const f of fields) body[f.dataset.key] = f.value;
      try {
        const j = await sendJSON("POST", `/api/learn/cards/${c.id}/edit`, body);
        Object.assign(c, j.card);
        toast("直しました");
        onDone(j.card);
      } catch (e) { toast("直せませんでした: " + e.message); }
    }),
    btn("最初から覚え直す", "chip-btn", async () => {
      try {
        const j = await sendJSON("POST", `/api/learn/cards/${c.id}/reset`, {});
        Object.assign(c, j.card);
        toast("新しいカードに戻しました");
        onDone(j.card);
      } catch (e) { toast(e.message); }
    }, "覚えた記録を消して、新しいカードとして出し直す"),
    btn("やめる", "link-btn", () => onDone(null)),
  );
  box.appendChild(row);
  return box;
}

/** 今日の目標フレーズに足す(3 つまで。いっぱいなら古いものと入れ替え) */
async function makeTarget(id) {
  const ids = ((L.home && L.home.targets) || []).map((t) => t.id).filter((x) => x !== id);
  try {
    const j = await sendJSON("POST", "/api/learn/targets", { ids: [...ids, id].slice(-3) });
    if (L.home) L.home.targets = j.targets;
    toast("🎯 今日の「会話で使ってみるフレーズ」にしました。ナビとの会話で使ってみましょう");
    if (currentTab() === "today") renderTargets();
  } catch (e) { toast(e.message); }
}

// ---------------------------------------------------------------------------
// 今日
// ---------------------------------------------------------------------------
async function loadHome() {
  try { L.home = await getJSON("/api/learn/home"); } catch (e) { toast("読み込めませんでした: " + e.message); return; }
  renderHeader();
  renderToday();
  renderProgress();
}

function goalRow(tab, name, done, goal, sub) {
  const li = el("li", "goal" + (done >= goal ? " done" : ""));
  const bar = el("div", "bar");
  const fill = el("span");
  fill.style.width = `${Math.min(100, Math.round((100 * done) / goal))}%`;
  bar.appendChild(fill);
  li.append(el("strong", "", name), bar, el("span", "muted small count", `${Math.round(done)} / ${goal}`),
    el("span", "muted small goal-sub", sub), btn(done >= goal ? "もっとやる" : "はじめる", "chip-btn", () => showTab(tab)));
  return li;
}

function renderToday() {
  const h = L.home;
  const s = h.summary;
  $("streak").textContent = s.streak ? `🔥 ${s.streak} 日連続` : "";
  $("localNote").hidden = !h.local;
  const xg = $("xpGoal");
  const pct = Math.min(100, Math.round((100 * s.today.xp) / s.goals.daily_xp));
  const bar = el("div", "bar");
  const fill = el("span");
  fill.style.width = `${pct}%`;
  bar.appendChild(fill);
  xg.replaceChildren(el("strong", "", "今日の XP"), bar,
    el("span", "small", `${s.today.xp} / ${s.goals.daily_xp}` + (s.today.xp >= s.goals.daily_xp ? " 🎉 達成!" : "")));
  const goals = $("goals");
  goals.replaceChildren();
  const rows = [
    ["review", "復習", s.today.reviews, s.goals.daily_reviews, `残り ${s.due} 枚 + 新しいカード ${s.new_left} 枚`],
    ["speak", "発音", s.today.shadow, s.goals.daily_shadow, "ナビの声をまねして言う"],
    ["scenes", "ロールプレイ", s.today.scenario + s.today.ai, s.goals.daily_scenario, "カフェ・ホテル・面接など 24 場面"],
  ];
  for (const [tab, name, done, goal, sub] of rows) if (goal) goals.appendChild(goalRow(tab, name, done, goal, sub));
  const allDone = rows.every(([, , done, goal]) => !goal || done >= goal);
  $("todayNote").textContent = !s.cards ? "まだカードがありません。「カード」で教材を追加するか、ナビと話して間違いを見つけてもらいましょう。"
    : allDone ? "今日の目標を達成しました。おつかれさま! ナビとの会話でも、覚えた言い方を使ってみましょう。" : "";
  renderRecs();
  renderTargets();
  renderMistakes($("todayMistakes"), h.mistakes);
}

function renderRecs() {
  const box = $("recs");
  box.replaceChildren();
  for (const r of L.home.recommend || []) {
    const li = el("li", "rec");
    const main = el("div", "rec-main");
    main.append(el("strong", "", r.title), el("span", "muted small", r.desc));
    li.append(main, btn("やる →", "chip-btn primary-chip", () => doRec(r)));
    box.appendChild(li);
  }
  if (!box.children.length) box.appendChild(el("li", "empty", "おすすめは全部できています。好きな練習をどうぞ!"));
}

function doRec(r) {
  if (r.kind === "placement") showTab("placement");
  else if (r.kind === "lesson") { showTab("lessons"); openLesson(r.id); }
  else if (r.kind === "scene") { showTab("scenes"); startScene(r.id); }
  else if (r.kind === "write") showTab("write");
  else if (r.kind === "pairs") { showTab("speak"); setSpeakMode("listen", "lr"); }
  else if (r.kind === "reading") { showTab("ai"); setAiMode("read"); }
  else if (r.kind === "debrief") { showTab("ai"); setAiMode("debrief"); }
}

function renderTargets() {
  const box = $("targets");
  box.replaceChildren();
  const list = (L.home && L.home.targets) || [];
  if (!list.length) {
    box.appendChild(el("li", "empty", L.home && !L.home.summary.settings.targets
      ? "オフになっています(「カード」の設定で変えられます)" : "カードを追加すると、ここに 3 つ選ばれます。"));
    $("tgShuffle").hidden = true;
    return;
  }
  $("tgShuffle").hidden = false;
  for (const c of list) {
    const li = el("li", "target" + (c.used_today ? " used" : ""));
    const main = el("div", "t-main");
    main.append(el("strong", "en", c.back));
    if (c.ja) main.append(el("span", "muted small", c.ja));
    li.append(playBtn(c.back), main);
    li.appendChild(c.used_today ? el("span", "t-used", "✓ 使えた") : btn("×", "act", async () => {
      try {
        const j = await sendJSON("POST", "/api/learn/targets", { ids: list.map((t) => t.id).filter((x) => x !== c.id) });
        L.home.targets = j.targets;
        renderTargets();
      } catch (e) { toast(e.message); }
    }, "外す"));
    box.appendChild(li);
  }
}
$("tgShuffle").addEventListener("click", async () => {
  try {
    const j = await sendJSON("POST", "/api/learn/targets/shuffle", {});
    L.home.targets = j.targets;
    renderTargets();
  } catch (e) { toast(e.message); }
});

function renderMistakes(box, list) {
  box.replaceChildren();
  if (!list.length) { box.appendChild(el("li", "empty", "まだありません。ナビと話すと、ここに出てきます。")); return; }
  for (const m of list) {
    const li = el("li");
    li.append(el("span", "wrong", m.wrong), " → ", el("span", "right", m.right),
      el("span", "muted small", ` (${m.pattern}・${Math.round(m.count)} 回)`), playBtn(m.right));
    if (m.lesson) li.appendChild(btn("文法レッスン →", "act", () => { showTab("lessons"); openLesson(m.lesson); }));
    box.appendChild(li);
  }
}

// ---------------------------------------------------------------------------
// 記録
// ---------------------------------------------------------------------------
function renderProgress() {
  const h = L.home;
  const s = h.summary;
  const t = s.totals;
  const pct = (x) => (x === null || x === undefined ? "-" : `${Math.round(x * 100)}%`);
  const tiles = [["レベル", `Lv ${s.level.level}`], ["XP", s.xp], ["連続 / 最長", `${s.streak} / ${s.best_streak} 日`],
    ["復習", `${t.reviews} 回`], ["復習の正解", pct(t.review_rate)], ["文法レッスン", `${t.lessons_done} / ${t.lessons_total}`],
    ["クイズの正解", pct(t.quiz_acc)], ["聞き分けの正解", pct(t.pairs_acc)], ["発音の平均", pct(t.shadow_acc)],
    ["英作文", `${t.writing} 本`], ["ロールプレイ", `${t.scenes_played} / ${t.scenes_total} 場面`], ["AI ロールプレイ", `${t.ai} 回`],
    ["会話で使えた", `${t.used} 回`], ["カード", `${s.cards} 枚`], ["ナビとの会話", `${h.turns} 往復`]];
  $("pgTiles").replaceChildren(...tiles.map(([k, v]) => { const d = el("div", "tile"); d.append(el("span", "k", k), el("strong", "v", String(v))); return d; }));
  renderHeat(s.heat);
  renderBars(s.last14);
  renderForecast(s.forecast);
  renderBadges(s.badges);
  renderPlacementSummary(s.placement);
  renderMistakes($("pgMistakes"), h.mistakes);
}

/** この 12 週間の XP(GitHub の草のような表。色は 1 色の濃さだけ) */
function renderHeat(heat) {
  const box = $("pgHeat");
  box.replaceChildren();
  const start = new Date(heat.start + "T00:00:00");
  const weeks = Math.ceil(heat.xp.length / 7);
  box.style.gridTemplateColumns = `auto repeat(${weeks}, 14px)`;
  const level = (xp) => (xp <= 0 ? 0 : xp < 10 ? 1 : xp < 30 ? 2 : xp < 60 ? 3 : 4);
  const dayOf = (i) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
  const label = (d) => `${d.getMonth() + 1}/${d.getDate()}(${"日月火水木金土"[d.getDay()]})`;
  for (let r = 0; r < 7; r++) {
    box.appendChild(el("span", "heat-wd", ["月", "", "水", "", "金", "", "日"][r]));
    for (let w = 0; w < weeks; w++) {
      const i = w * 7 + r;
      if (i >= heat.xp.length) { box.appendChild(el("span", "heat-cell none")); continue; }
      const cell = el("span", `heat-cell h${level(heat.xp[i])}`);
      cell.title = `${label(dayOf(i))} ${heat.xp[i]} XP`;
      box.appendChild(cell);
    }
  }
  const lg = $("pgHeatLegend");
  lg.replaceChildren(el("span", "muted small", "少ない"));
  for (let k = 0; k <= 4; k++) lg.appendChild(el("span", `heat-cell h${k}`));
  lg.appendChild(el("span", "muted small", "多い(0・1〜9・10〜29・30〜59・60 XP〜)"));
  const table = el("table");
  const head = el("tr");
  for (const x of ["週", "月", "火", "水", "木", "金", "土", "日"]) head.appendChild(el("th", "", x));
  table.appendChild(head);
  for (let w = weeks - 1; w >= 0; w--) {
    const tr = el("tr");
    tr.appendChild(el("td", "", label(dayOf(w * 7)) + "〜"));
    for (let r = 0; r < 7; r++) tr.appendChild(el("td", "", w * 7 + r < heat.xp.length ? String(heat.xp[w * 7 + r]) : ""));
    table.appendChild(tr);
  }
  $("pgHeatTable").replaceChildren(table);
}

/** この 2 週間の回数(積み上げ棒。下から 復習・発音と聞き取り・文法とクイズ・会話と作文。色は検査済みの 4 色) */
function renderBars(last14) {
  const series = [["reviews", "復習", "s1"], ["speak", "発音・聞き取り", "s2"], ["study", "文法・クイズ", "s3"], ["talk", "会話・英作文", "s4"]];
  $("pgLegend").replaceChildren(...series.map(([, n, c]) => { const sp = el("span", "legend-item"); sp.append(el("i", "swatch " + c), n); return sp; }));
  const max = Math.max(1, ...last14.map((d) => d.reviews + d.speak + d.study + d.talk));
  const bars = $("pgBars");
  bars.replaceChildren();
  const tip = el("div", "tooltip");
  tip.hidden = true;
  for (const d of last14) {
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
      tip.replaceChildren(el("strong", "", `${d.day} ・ ${d.xp} XP`));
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
  for (const x of ["日付", ...series.map((s) => s[1]), "XP"]) head.appendChild(el("th", "", x));
  table.appendChild(head);
  for (const d of last14) {
    const tr = el("tr");
    for (const x of [d.day, d.reviews, d.speak, d.study, d.talk, d.xp]) tr.appendChild(el("td", "", String(x)));
    table.appendChild(tr);
  }
  $("pgTable").replaceChildren(table);
}

function renderForecast(list) {
  const box = $("pgForecast");
  box.replaceChildren();
  const max = Math.max(1, ...list.map((d) => d.due));
  list.forEach((d, i) => {
    const day = new Date(d.day + "T00:00:00");
    const name = i === 0 ? "今日" : i === 1 ? "明日" : `${day.getMonth() + 1}/${day.getDate()}(${"日月火水木金土"[day.getDay()]})`;
    const li = el("li");
    const bar = el("span", "fc-bar");
    const fill = el("span");
    fill.style.width = `${(100 * d.due) / max}%`;
    bar.appendChild(fill);
    li.append(el("span", "fc-day", name), bar, el("strong", "fc-n", `${d.due} 枚`));
    box.appendChild(li);
  });
}

function renderBadges(list) {
  const box = $("pgBadges");
  box.replaceChildren();
  const got = list.filter((b) => b.done).length;
  $("pgBadgeCount").textContent = `${got} / ${list.length}`;
  for (const b of list) {
    const li = el("li", "badge-item" + (b.done ? " done" : ""));
    li.title = b.desc;
    li.append(el("span", "b-icon", b.icon), el("strong", "", b.title), el("span", "muted small", b.done ? b.desc : `${b.cur} / ${b.goal}`));
    box.appendChild(li);
  }
}

function renderPlacementSummary(p) {
  const box = $("pgPlacement");
  box.replaceChildren();
  if (p) {
    const d = new Date(p.ts * 1000);
    const sc = Object.entries(p.scores).map(([lv, v]) => `${lv} ${v.right}/${v.total}`).join("・");
    box.appendChild(el("p", "small", `${d.getMonth() + 1}/${d.getDate()} の結果: ${p.level}(${sc})`));
  } else {
    box.appendChild(el("p", "muted small", "まだ受けていません。18 問・5 分ほどで、あなたに合うレッスンと教材がわかります。"));
  }
  box.appendChild(btn(p ? "もう一度受ける" : "レベル診断を受ける", "chip-btn", () => showTab("placement")));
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
  $("rvEditBox").hidden = true;
  if (!has) {
    $("reviewEmpty").replaceChildren(el("p", "", "いま復習するカードはありません。"),
      btn("カードを追加する", "chip-btn", () => showTab("cards")), " ",
      btn("クイズをする", "chip-btn", () => showTab("quiz")), " ",
      btn("発音の練習をする", "chip-btn", () => showTab("speak")));
    loadHome();
    return;
  }
  renderCardFront();
  $("rvInput").value = "";
  $("rvResult").hidden = true;
  $("rvGrades").hidden = true;
  if (L.card.kind === "repeat") speak(L.card.back);
}

function renderCardFront() {
  const c = L.card;
  $("rvKind").textContent = KIND_LABEL[c.kind] + (c.source ? `・${SOURCE_LABEL[c.source.split(":")[0]] || ""}` : "");
  const front = $("rvFront");
  front.classList.toggle("en", c.kind !== "phrase");
  front.textContent = c.kind === "repeat" && !L.shown ? "(聞いて、まねして言いましょう)" : c.kind === "repeat" ? c.back : c.front;
  $("rvListen").hidden = c.kind !== "repeat";
}

async function answerCard(said) {
  const c = L.card;
  if (!c) return;
  try { L.lastCheck = await check(c.back, said, c.alts || []); } catch (e) { toast(e.message); return; }
  showAnswer(L.lastCheck);
  $("rvInput").blur();               // 1〜4 のキーで評価できるように
}

function showAnswer(res) {
  const c = L.card;
  L.shown = true;
  const box = $("rvResult");
  if (res) renderDiff(box, res);
  else box.replaceChildren();
  const ans = el("div", "answer");
  ans.append(el("span", "k", "答え"), el("strong", "en", c.back), playBtn(c.back));
  box.appendChild(ans);
  if (c.kind === "repeat") $("rvFront").textContent = c.back;
  if (c.note && c.kind === "fix") box.appendChild(el("div", "why small", c.note));
  if (c.note && (c.source === "scenario" || c.source.startsWith("deck:"))) {
    box.appendChild(el("div", "muted small", (c.source === "scenario" ? "相手のせりふ: " : "") + c.note));
  }
  if (c.ja && c.kind !== "phrase") box.appendChild(el("div", "muted small", c.ja));
  box.hidden = false;
  if (!res) speak(c.back);
  renderGrades(res ? res.grade : "again");
}

function renderGrades(suggest) {
  const box = $("rvGrades");
  box.replaceChildren();
  ["again", "hard", "good", "easy"].forEach((g, i) => {
    const b = btn("", "grade " + g + (g === suggest ? " suggest" : ""), () => gradeCard(g), `キー ${i + 1}`);
    b.append(el("span", "", GRADE_LABEL[g]), el("span", "muted small", L.card.next ? L.card.next[g] : ""));
    box.appendChild(b);
  });
  box.hidden = false;
}

async function gradeCard(grade) {
  const c = L.card;
  if (!c) return;
  try {
    const j = await sendJSON("POST", "/api/learn/review", { id: c.id, grade, accuracy: L.lastCheck ? L.lastCheck.accuracy : null });
    afterSummary(j.summary);
  } catch (e) { toast("記録できませんでした: " + e.message); }
  if (grade === "again") L.queue.splice(Math.min(3, L.queue.length), 0, { ...c });   // 少しあとにもう一度
  nextCard();
}

async function reviewMic() {
  const said = await listenOnce($("rvMic"));
  if (said !== null) { $("rvInput").value = said; answerCard(said); }
}
$("rvMic").addEventListener("click", reviewMic);
$("rvCheck").addEventListener("click", () => answerCard($("rvInput").value));
$("rvInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); answerCard($("rvInput").value); } });
$("rvShow").addEventListener("click", () => { if (L.card) { L.lastCheck = null; showAnswer(null); } });
$("rvPlay").addEventListener("click", () => L.card && speak(L.card.back));
$("rvSlow").addEventListener("click", () => L.card && speak(L.card.back, true));
$("rvReveal").addEventListener("click", () => { if (L.card) $("rvFront").textContent = L.card.back; });
$("rvTarget").addEventListener("click", () => L.card && makeTarget(L.card.id));
$("rvEdit").addEventListener("click", () => {
  if (!L.card) return;
  const box = $("rvEditBox");
  if (!box.hidden) { box.hidden = true; return; }
  box.replaceChildren(cardEditor(L.card, (card) => {
    box.hidden = true;
    if (card) { L.card = { ...L.card, ...card }; renderCardFront(); }
  }));
  box.hidden = false;
});

function reviewKey(e) {
  if (!L.card) return;
  const k = e.key.toLowerCase();
  if (k === " " && !L.shown) { e.preventDefault(); L.lastCheck = null; showAnswer(null); }
  else if (/^[1-4]$/.test(k) && L.shown) { e.preventDefault(); gradeCard(["again", "hard", "good", "easy"][Number(k) - 1]); }
  else if (k === "r") { e.preventDefault(); reviewMic(); }
  else if (k === "p") { e.preventDefault(); speak(L.card.back); }
  else if (k === "enter" && !L.shown) { e.preventDefault(); $("rvInput").focus(); }
}

document.addEventListener("keydown", (e) => {
  if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
  const tag = document.activeElement ? document.activeElement.tagName : "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if (currentTab() === "review") reviewKey(e);
  else if (L.drillKeys) L.drillKeys(e);
});

// ---------------------------------------------------------------------------
// 発音(まねして言う)・書き取り
// ---------------------------------------------------------------------------
function sentenceSources() {
  const decks = L.home ? L.home.decks.map((d) => [`deck:${d.id}`, `教材: ${d.title}(${d.level})`]) : [["deck:talk", "教材: 会話を続けるひとこと"]];
  return [...decks, ["scenes", "ロールプレイの答え"], ["mistakes", "あなたの間違いの正しい形"], ["cards", "自分のカード"],
    ["navi", "ナビが最近言った文"]];
}

function fillSources() {
  for (const id of ["spSource", "dcSource"]) {
    const sel = $(id);
    const keep = sel.value || store.get("learn." + id, "deck:talk");
    sel.replaceChildren(...sentenceSources().map(([v, t]) => { const o = el("option", "", t); o.value = v; return o; }));
    sel.value = keep;
    if (!sel.value) sel.value = "deck:talk";       // 前に選んだ種類がなくなっていたら
  }
}
for (const id of ["spSource", "dcSource"]) {
  $(id).addEventListener("change", () => { store.set("learn." + id, $(id).value); loadSentences(id === "spSource" ? "sp" : "dc"); });
}

async function loadSentences(which) {
  const src = $(which === "sp" ? "spSource" : "dcSource").value || "deck:talk";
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
  if (s && !$("spShadow").hidden) speak(s.en);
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
  try { afterSummary((await sendJSON("POST", "/api/learn/practice", { kind: "shadow", accuracy: res.accuracy })).summary); } catch { /* 記録できなくても続ける */ }
  if (res.accuracy >= 0.9) toast("よく言えました!");
});
$("spNext").addEventListener("click", () => {
  if (L.sp.i + 1 >= L.sp.list.length) { loadSentences("sp"); return; }
  L.sp.i++;
  showSpeak();
});
for (const b of document.querySelectorAll("#spModes button")) b.addEventListener("click", () => setSpeakMode(b.dataset.mode));

/** 発音の練習の種類: shadow = まねして言う / listen = 聞き分け / say = 言い分け(learn-more.js) */
function setSpeakMode(mode, group) {
  for (const b of document.querySelectorAll("#spModes button")) b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  $("spShadow").hidden = mode !== "shadow";
  $("spPairs").hidden = mode === "shadow";
  store.set("learn.spMode", mode);
  if (mode === "shadow") { if (!L.sp.list.length) loadSentences("sp"); return; }
  startPairs(mode, group);
}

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
  ans.append(el("span", "k", "正解"), el("strong", "en", s.en), playBtn(s.en));
  if (s.ja) ans.append(el("span", "muted small", " " + s.ja));
  $("dcResult").appendChild(ans);
  try { afterSummary((await sendJSON("POST", "/api/learn/practice", { kind: "dictation", accuracy: res.accuracy })).summary); } catch { /* 続ける */ }
}
$("dcCheck").addEventListener("click", checkDictation);
$("dcInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); checkDictation(); } });
$("dcNext").addEventListener("click", () => {
  if (L.dc.i + 1 >= L.dc.list.length) { loadSentences("dc"); return; }
  L.dc.i++;
  showDictation();
});

// ---------------------------------------------------------------------------
// ロールプレイ(台本・AI と自由に)
// ---------------------------------------------------------------------------
function levelChips(box, value, onPick) {
  box.replaceChildren();
  for (const [v, t] of [["", "すべて"], ...LEVELS.map((x) => [x, x])]) {
    const b = btn(t, "", () => onPick(v));
    b.setAttribute("aria-pressed", String(v === value));
    box.appendChild(b);
  }
}

function renderScenes() {
  levelChips($("scLevels"), L.scLevel, (v) => { L.scLevel = v; store.set("learn.scLevel", v); renderScenes(); });
  const local = !!L.home.local;
  $("scCustomSummary").textContent = local ? "✨ 自分で場面を作る(近い場面の流れで、ナビが相手をします)" : "✨ 自分で場面を作る(AI と自由に)";
  $("scCustomStart").textContent = local ? "始める" : "AI と始める";
  const box = $("sceneList");
  box.replaceChildren();
  for (const s of L.home.scenarios.filter((x) => !L.scLevel || x.level === L.scLevel)) {
    const li = el("li", "scene-item" + (s.plays ? " played" : ""));
    const head = el("div");
    head.append(el("strong", "", s.title), el("span", "tag", s.level), el("span", "muted small", ` ${s.steps} 回の受け答え`));
    li.append(head, el("div", "muted small", `${s.desc} ナビは「${s.role}」です。`));
    const rec = [];
    if (s.plays) rec.push(`台本 ✓ ${s.plays} 回(ベスト ${Math.round(s.best * 100)}%)`);
    if (s.ai) rec.push(`${local ? "自由" : "AI"} ✓ ${s.ai} 回`);
    if (rec.length) li.appendChild(el("div", "small", rec.join(" ・ ")));
    const row = el("div", "row-chips");
    row.appendChild(btn(s.plays ? "台本でもう一度" : "台本で練習", "chip-btn", () => startScene(s.id)));
    row.appendChild(local ? btn("自由に答える", "chip-btn", () => startAi(s.id), "台本の画面なしで、場面の流れに沿ってナビが相手をします(答えは決まりで確かめます)")
      : btn("AI と自由に", "chip-btn", () => startAi(s.id), "台本なしで、ナビが自由に相手役をします"));
    li.appendChild(row);
    box.appendChild(li);
  }
}

function openScenePanel(title, role) {
  $("scList").hidden = true;
  $("scene").hidden = false;
  $("scTitle").textContent = title;
  $("scRole").textContent = role ? `ナビ = ${role}` : "";
  $("scLog").replaceChildren();
  $("scResult").hidden = true;
  $("scAnswer").hidden = false;
  $("scInput").value = "";
}

async function startScene(id) {
  let data;
  try { data = await getJSON("/api/learn/scenarios/" + encodeURIComponent(id)); } catch (e) { toast(e.message); return; }
  L.ai = null;
  L.sc = { data, step: 0, passed: 0, tries: 0, done: false, models: [] };
  openScenePanel(data.title, data.role);
  $("scLog").appendChild(el("div", "sys", data.desc));
  $("scTaskBox").hidden = false;
  $("scGoals").hidden = true;
  $("scEnd").hidden = true;
  $("scHint").hidden = false;
  sceneStep();
}

function sceneBubble(who, text, ja) {
  const wrap = el("div", "msg " + (who === "navi" ? "navi" : "user"));
  wrap.appendChild(el("div", "bubble", text));
  if (who === "navi" && text) {
    const actions = el("div", "actions");
    actions.append(playBtn(text), btn("🐢", "act", () => speak(text, true), "ゆっくり"));
    if (ja) {
      actions.appendChild(btn("訳", "act", () => { const j = wrap.querySelector(".ja"); if (j) j.hidden = !j.hidden; }));
      const j = el("div", "ja", ja);
      j.hidden = true;
      wrap.append(actions, j);
    } else {
      wrap.appendChild(actions);
    }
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

function fixList(box, fixes, source) {
  for (const c of fixes || []) {
    const fix = el("div", "fix small");
    fix.append(el("span", "wrong", c.original), " → ", el("span", "right", c.corrected), el("span", "why", c.explanation));
    if (source) fix.appendChild(btn("カードに", "act", () => addCard({ kind: "fix", front: c.original, back: c.corrected, note: c.explanation, source })));
    box.appendChild(fix);
  }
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
  fixList(box, res.corrections);
  const model = el("div", "answer");
  model.append(el("span", "k", "答えの例"), el("strong", "en", res.model), playBtn(res.model));
  box.appendChild(model);
  const row = el("div", "row-chips");
  if (!res.pass) row.appendChild(btn("もう一度言う", "chip-btn", () => { box.hidden = true; $("scInput").focus(); }));
  if (res.pass || sc.tries >= 2) {
    row.appendChild(btn(sc.step + 1 < sc.data.steps.length ? "次へ →" : "おわり", "chip-btn primary-chip", () => {
      if (res.pass && sc.tries === 1) sc.passed++;
      sc.models.push({ task: st.task, model: st.model, navi: st.navi, ja: st.ja });
      sc.step++;
      if (sc.step < sc.data.steps.length) sceneStep(); else finishScene();
    }));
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
  try { afterSummary((await sendJSON("POST", `/api/learn/scenarios/${sc.data.id}/done`, { passed: sc.passed, total })).summary); }
  catch { /* 記録できなくても続ける */ }
  const box = $("scResult");
  box.replaceChildren(el("div", "verdict good", `おつかれさま! 1 回で伝わったのは ${sc.passed} / ${total} 回でした。`));
  const add = btn("この会話の言い方をカードにする", "chip-btn", async () => {
    let n = 0;
    for (const m of sc.models) {
      // 問題は「相手のせりふ(日本語)+ すること」、答えは答えの例。相手の英語のせりふは答えのあとに出す
      if (await addCard({ kind: "phrase", front: `${sc.data.role}「${m.ja}」→ ${m.task}`, back: m.model, ja: m.task,
        note: m.navi, source: "scenario" }, true)) n++;
    }
    toast(`${n} 枚のカードを追加しました(復習に出てきます)`);
    add.disabled = true;
  });
  const row = el("div", "row-chips");
  row.append(add);
  row.appendChild(btn(L.home.local ? "自由に答えてみる" : "AI と自由にやってみる", "chip-btn", () => startAi(sc.data.id)));
  row.appendChild(btn("一覧に戻る", "chip-btn", quitScene));
  box.appendChild(row);
  box.hidden = false;
  await loadHome();
}

// --- AI と自由に(Claude が相手役。終わったらふり返り) ---
async function startAi(id, custom) {
  let data = null;
  if (id) {
    try { data = await getJSON("/api/learn/scenarios/" + encodeURIComponent(id)); } catch (e) { toast(e.message); return; }
  }
  L.sc = null;
  L.ai = { id: id || "", situation: custom ? custom.situation : "", role: custom ? custom.role : "", data, messages: [],
    goals: [], done: false, busy: false };
  openScenePanel(data ? data.title : custom.situation, data ? data.role : custom.role || "おまかせ");
  $("scLog").appendChild(el("div", "sys", L.home && L.home.local
    ? "自由に答えます(台本の画面なし)。ナビは場面の流れで相手をし、伝わったら次に進みます。終わったら「終わってふり返る」で、決まりで見つかった直し方を見られます。"
    : "AI と自由に話します(台本なし)。答え方は自由です。終わったら「終わってふり返る」を押すと、ナビが直し方を教えます。"));
  $("scTaskBox").hidden = true;
  $("scEnd").hidden = false;
  $("scEnd").classList.remove("primary-chip");
  $("scHint").hidden = !data;
  renderAiGoals(data ? data.steps.filter((s) => !s.free).map((s) => ({ task: s.task, done: false })) : []);
  await aiReply();
}

function renderAiGoals(goals) {
  L.ai.goals = goals;
  const box = $("scGoals");
  box.replaceChildren();
  box.hidden = !goals.length;
  for (const g of goals) box.appendChild(el("li", g.done ? "done" : "", (g.done ? "✓ " : "・") + g.task));
}

async function aiReply() {
  const ai = L.ai;
  ai.busy = true;
  const wait = sceneBubble("navi", "");
  wait.querySelector(".bubble").classList.add("typing");
  try {
    const j = await sendJSON("POST", "/api/learn/roleplay/reply",
      { scenario: ai.id, situation: ai.situation, role: ai.role, messages: ai.messages });
    wait.remove();
    if (L.ai !== ai) return;
    ai.messages.push({ role: "assistant", text: j.text });
    sceneBubble("navi", j.text);
    speak(j.text);
    if (j.goals && j.goals.length) renderAiGoals(j.goals);
    if (j.done) {
      ai.done = true;
      $("scLog").appendChild(el("div", "sys", "場面が終わりました。「終わってふり返る」でナビのふり返りを見ましょう。"));
      $("scEnd").classList.add("primary-chip");
    }
  } catch (e) {
    wait.remove();
    $("scLog").appendChild(el("div", "sys", "返事をもらえませんでした: " + e.message));
  } finally {
    ai.busy = false;
  }
}

async function aiAnswer(said) {
  const ai = L.ai;
  if (!ai || ai.busy || !said.trim()) return;
  ai.messages.push({ role: "user", text: said.trim() });
  sceneBubble("user", said.trim());
  $("scInput").value = "";
  await aiReply();
}

async function aiReview() {
  const ai = L.ai;
  if (!ai || ai.busy) return;
  if (!ai.messages.some((m) => m.role === "user")) { toast("まだ何も話していません"); return; }
  ai.busy = true;
  const box = $("scResult");
  box.replaceChildren(el("div", "muted", "ナビがふり返りを書いています…"));
  box.hidden = false;
  $("scAnswer").hidden = true;
  try {
    const j = await sendJSON("POST", "/api/learn/roleplay/review",
      { scenario: ai.id, situation: ai.situation, role: ai.role, messages: ai.messages });
    renderCoach(box, j.result, { source: "scenario", title: "ふり返り" });
    if (j.goals && j.goals.length) {
      const done = j.goals.filter((g) => g.done).length;
      box.insertBefore(el("div", "verdict good", `できたこと ${done} / ${j.goals.length}`), box.firstChild);
    }
    const row = el("div", "row-chips");
    row.append(btn("もう一度", "chip-btn", () => (ai.id ? startAi(ai.id) : startAi("", { situation: ai.situation, role: ai.role }))),
      btn("一覧に戻る", "chip-btn", quitScene));
    box.appendChild(row);
    afterSummary(j.summary);
  } catch (e) {
    box.replaceChildren(el("div", "verdict mid", "ふり返りを作れませんでした: " + e.message));
    $("scAnswer").hidden = false;
  } finally {
    ai.busy = false;
  }
}

/** 添削・ふり返りの結果(英作文と AI ロールプレイで同じ形) */
function renderCoach(box, r, opts = {}) {
  box.replaceChildren();
  if (r.comment) {
    const c = el("div", "msg navi coach-comment");
    c.appendChild(el("div", "bubble", r.comment));
    if (/[a-z]/i.test(r.comment) && !/[ぁ-ん]/.test(r.comment)) {
      const a = el("div", "actions");
      a.appendChild(playBtn(r.comment));
      c.appendChild(a);
    }
    box.appendChild(c);
  }
  if (opts.original && r.corrected && words(r.corrected).join(" ") !== words(opts.original).join(" ")) {
    box.appendChild(el("h4", "", "直した文"));
    const d = el("div", "word-diff");
    for (const [kind, w] of wordDiff(opts.original, r.corrected)) d.append(el(kind === "=" ? "span" : kind === "+" ? "ins" : "del", "", w), " ");
    box.append(d, el("div", "row-chips", ""));
    box.lastChild.append(playBtn(r.corrected, "chip-btn"), btn("直した文をコピー", "chip-btn", () => navigator.clipboard.writeText(r.corrected).then(() => toast("コピーしました"), () => toast("コピーできませんでした"))));
  } else if (opts.original) {
    box.appendChild(el("div", "verdict good", "✓ 直すところは見つかりませんでした"));
  }
  if (r.corrections.length) {
    box.appendChild(el("h4", "", `直したところ(${r.corrections.length})`));
    fixList(box, r.corrections, opts.source);
  }
  if (r.better.length) {
    box.appendChild(el("h4", "", "もっと自然な言い方"));
    for (const b of r.better) {
      const row = el("div", "fix small");
      row.append(el("span", "", b.original), " → ", el("span", "right", b.better), playBtn(b.better), el("span", "why", b.explanation),
        btn("カードに", "act", () => addCard({ kind: "fix", front: b.original, back: b.better, note: b.explanation, source: opts.source })));
      box.appendChild(row);
    }
  }
  if (r.good_points.length) {
    box.appendChild(el("h4", "", "よかったところ"));
    for (const g of r.good_points) box.appendChild(el("div", "good-point small", "👏 " + g));
  }
  box.hidden = false;
}

/** 単語ごとの差分(= 同じ / - 消した / + 足した) */
function wordDiff(a, b) {
  const x = String(a).split(/\s+/).filter(Boolean), y = String(b).split(/\s+/).filter(Boolean);
  const n = x.length, m = y.length;
  const norm = (w) => w.toLowerCase().replace(/[^a-z0-9']/g, "");
  const d = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
    d[i][j] = norm(x[i]) === norm(y[j]) ? d[i + 1][j + 1] + 1 : Math.max(d[i + 1][j], d[i][j + 1]);
  }
  const out = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (norm(x[i]) === norm(y[j])) { out.push(["=", y[j]]); i++; j++; }
    else if (d[i + 1][j] >= d[i][j + 1]) { out.push(["-", x[i]]); i++; }
    else { out.push(["+", y[j]]); j++; }
  }
  while (i < n) out.push(["-", x[i++]]);
  while (j < m) out.push(["+", y[j++]]);
  return out;
}

function quitScene() {
  L.sc = null;
  L.ai = null;
  tts.cancel();
  $("scene").hidden = true;
  $("scList").hidden = false;
  if (L.home) renderScenes();
}

function sceneSend(said) {
  if (L.ai) aiAnswer(said); else sceneAnswer(said);
}
$("scQuit").addEventListener("click", quitScene);
$("scEnd").addEventListener("click", aiReview);
$("scMic").addEventListener("click", async () => {
  const said = await listenOnce($("scMic"));
  if (said) sceneSend(said);
  else if (said === "") toast("聞き取れませんでした。もう一度言うか、入力してください。");
});
$("scSend").addEventListener("click", () => sceneSend($("scInput").value));
$("scInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); sceneSend($("scInput").value); } });
$("scHint").addEventListener("click", () => {
  if (L.sc && !L.sc.done) { toast(`答えの例: ${L.sc.data.steps[L.sc.step].model}`, 6000); return; }
  if (L.ai && L.ai.data) {
    const steps = L.ai.data.steps.filter((s) => !s.free);
    const k = L.ai.goals.findIndex((g) => !g.done);
    toast(k >= 0 ? `次は「${steps[k].task}」。例: ${steps[k].model}` : "最後にお礼を言って終わりにしましょう", 7000);
  }
});
$("scCustomStart").addEventListener("click", () => {
  const situation = $("scSituation").value.trim();
  if (!situation) { toast("場面を書いてください"); return; }
  startAi("", { situation, role: $("scRoleInput").value.trim() });
});

// ---------------------------------------------------------------------------
// カード
// ---------------------------------------------------------------------------
function renderDecks() {
  levelChips($("dkLevels"), L.dkLevel, (v) => { L.dkLevel = v; store.set("learn.dkLevel", v); renderDecks(); });
  const box = $("deckList");
  box.replaceChildren();
  for (const d of L.home.decks.filter((x) => !L.dkLevel || x.level === L.dkLevel)) {
    const li = el("li");
    const head = el("div", "pack-head");
    head.append(el("strong", "", d.title), el("span", "tag", d.level), el("span", "muted small", `${d.count} フレーズ`));
    const done = d.added >= d.count;
    const b = btn(done ? "✓ 追加済み" : d.added ? `残りを追加(${d.count - d.added})` : "追加する", "chip-btn", async () => {
      try {
        const j = await sendJSON("POST", `/api/learn/decks/${d.id}/add`, {});
        toast(`${j.added} 枚追加しました。1 日 ${L.home.summary.settings.new_per_day} 枚ずつ新しいカードとして出てきます。`, 5000);
        await loadHome();
        loadCards();
      } catch (e) { toast("追加できませんでした: " + e.message); }
    });
    b.disabled = done;
    head.appendChild(b);
    li.append(head, el("div", "pack-desc", d.desc));
    box.appendChild(li);
  }
}

async function loadCards() {
  if (!L.home) await loadHome();
  if (!L.home) return;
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
  for (const c of j.cards.slice(0, 200)) box.appendChild(cardRow(c));
  if (j.total > 200) box.appendChild(el("li", "empty", `ほか ${j.total - 200} 枚(さがすで絞り込めます)`));
}

function cardRow(c) {
  const li = el("li");
  const main = el("div", "c-main");
  main.append(el("span", "tag", SOURCE_LABEL[c.source.split(":")[0]] || c.source),
    el("span", "", c.kind === "repeat" ? "" : `${c.front} → `), el("strong", "en", c.back));
  const due = c.seen ? `次は ${new Date(c.due * 1000).toLocaleDateString("ja-JP", { month: "numeric", day: "numeric" })}` : "まだ出ていない";
  main.appendChild(el("span", "muted small", ` ・ ${due}` + (c.used ? ` ・ 🎯 ${c.used} 回` : "")));
  const edit = btn("✎", "act", () => {
    const old = li.querySelector(".edit-form");
    if (old) { old.remove(); return; }
    li.appendChild(cardEditor(c, (card) => { if (card) li.replaceWith(cardRow({ ...c, ...card })); else li.querySelector(".edit-form").remove(); }));
  }, "直す");
  const del = btn("削除", "act", async () => {
    if (!confirm(`カード「${c.back}」を削除します。よろしいですか?`)) return;
    try { await sendJSON("POST", `/api/learn/cards/${c.id}/delete`, {}); li.remove(); await loadHome(); renderDecks(); }
    catch (e) { toast(e.message); }
  });
  li.append(main, playBtn(c.back), btn("🎯", "act", () => makeTarget(c.id), "今日の会話で使ってみるフレーズにする"), edit, del);
  return li;
}
$("cdSource").addEventListener("change", loadCards);
let cdTimer = 0;
$("cdQuery").addEventListener("input", () => { clearTimeout(cdTimer); cdTimer = setTimeout(loadCards, 300); });
$("cdImportBtn").addEventListener("click", async () => {
  const text = $("cdImport").value;
  if (!text.trim()) { toast("読み込む文を貼り付けてください"); return; }
  try {
    const j = await sendJSON("POST", "/api/learn/import", { text });
    toast(`${j.added} 枚読み込みました` + (j.skipped ? `(${j.skipped} 行は同じカードがあるか、読めませんでした)` : ""), 5000);
    $("cdImport").value = "";
    await loadHome();
    loadCards();
  } catch (e) { toast("読み込めませんでした: " + e.message); }
});

function fillCardSettings() {
  const s = L.home.summary.settings;
  $("setXp").value = s.daily_xp;
  $("setReviews").value = s.daily_reviews;
  $("setNew").value = s.new_per_day;
  $("setShadow").value = s.daily_shadow;
  $("setScene").value = s.daily_scenario;
  $("setAuto").checked = !!s.auto_add;
  $("setTargets").checked = !!s.targets;
}
async function saveSettings() {
  try {
    await sendJSON("POST", "/api/learn/settings", {
      daily_xp: Number($("setXp").value), daily_reviews: Number($("setReviews").value), new_per_day: Number($("setNew").value),
      daily_shadow: Number($("setShadow").value), daily_scenario: Number($("setScene").value),
      auto_add: $("setAuto").checked, targets: $("setTargets").checked,
    });
    toast("保存しました");
    loadHome();
  } catch (e) { toast("保存できませんでした: " + e.message); }
}
for (const id of ["setXp", "setReviews", "setNew", "setShadow", "setScene", "setAuto", "setTargets"]) $(id).addEventListener("change", saveSettings);

// ---------------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", async () => {
  tts.init();
  $("cdExport").href = api("/api/learn/export");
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
  fillSources();
  if (L.home) renderScenes();
  const mode = store.get("learn.spMode", "shadow");
  for (const b of document.querySelectorAll("#spModes button")) b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  $("spShadow").hidden = mode !== "shadow";
  $("spPairs").hidden = mode === "shadow";
  showTab((location.hash || "#today").slice(1));
});
