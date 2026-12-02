/* 学習画面(2): 練習問題の部品と、文法・クイズ・発音の聞き分け / 言い分け・英作文・レベル診断。
 *
 * 問題の形は talk/learn_quiz.py が作る(choice / order / fix / speak)。runDrills が 1 問ずつ出して、
 * 最後に onFinish({correct, total, wrong, answers}) を呼ぶ。learn.js の部品(speak・listenOnce・check・btn など)を使う。
 */
"use strict";

// ---------------------------------------------------------------------------
// 練習問題を順に出す
// ---------------------------------------------------------------------------
/** opts: progress = 「3 / 10」を出す要素 / onFinish(run) / blind = 正誤を出さずに次へ(レベル診断) */
function runDrills(box, qs, opts = {}) {
  const run = { i: 0, correct: 0, total: qs.length, wrong: [], answers: {} };
  const token = String(Date.now() + Math.random());
  box.dataset.run = token;
  const alive = () => box.dataset.run === token && box.offsetParent !== null;
  const setKeys = (handler) => { L.drillKeys = (e) => { if (alive()) handler(e); }; };

  function show() {
    if (box.dataset.run !== token) return;
    if (run.i >= qs.length) { L.drillKeys = null; if (opts.onFinish) opts.onFinish(run); return; }
    if (opts.progress) opts.progress.textContent = `${run.i + 1} / ${qs.length}` + (opts.blind ? "" : ` ・ 正解 ${run.correct}`);
    const q = qs[run.i];
    box.replaceChildren();
    if (q.label) box.appendChild(el("div", "q-kind", q.label));
    if (q.type === "order") renderOrder(q);
    else if (q.type === "fix" || q.type === "speak") renderText(q);
    else renderChoice(q);
  }

  function next() { run.i++; show(); }

  function settle(q, ok, extra = []) {
    if (ok) run.correct++; else run.wrong.push(q);
    const fb = el("div", "result drill-feedback");
    fb.appendChild(el("div", "verdict " + (ok ? "good" : "mid"), ok ? "✓ 正解!" : "✕ ざんねん"));
    for (const n of extra) if (n) fb.appendChild(n);
    const full = q.full || q.answer;
    if (full) {
      const a = el("div", "answer");
      a.append(el("span", "k", "答え"), el("strong", "en", full), playBtn(full));
      if (q.after_ja) a.append(el("span", "muted small", q.after_ja));
      fb.appendChild(a);
    }
    if (q.why) fb.appendChild(el("div", "why small", q.why));
    if (q.tip && !ok) fb.appendChild(el("div", "tip-box small", "コツ: " + q.tip));
    const nb = btn(run.i + 1 < qs.length ? "次へ →" : "結果を見る", "chip-btn primary-chip next-btn", next);
    fb.appendChild(nb);
    box.appendChild(fb);
    fb.scrollIntoView({ block: "nearest" });
    setKeys((e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); nb.click(); } });
  }

  function renderChoice(q) {
    if (q.say) {
      const row = el("div", "row-chips");
      row.append(btn("▶ もう一度聞く", "chip-btn", () => speak(q.say)), btn("🐢 ゆっくり", "chip-btn", () => speak(q.say, true)));
      box.appendChild(row);
      speak(q.say);
    }
    if (q.prompt && !q.hidden) {
      const p = el("div", "q-front" + (/[a-z]/i.test(q.prompt) ? " en" : ""), q.prompt);
      box.appendChild(p);
    }
    if (q.q) {
      const line = el("div", "q-front en cloze");
      const parts = q.q.split("___");
      parts.forEach((part, i) => { line.append(part); if (i < parts.length - 1) line.appendChild(el("span", "blank", "____")); });
      box.appendChild(line);
    }
    if (q.ja) box.appendChild(el("div", "muted small", q.ja));
    const list = el("div", "options" + (q.en_options ? " en" : ""));
    let answered = false;
    const buttons = q.options.map((o, i) => {
      const b = btn("", "opt", () => pick(i));
      b.append(el("span", "opt-n", String(i + 1)), el("span", "opt-t", o));
      if (q.meanings) b.appendChild(el("span", "opt-m muted small", ""));
      list.appendChild(b);
      return b;
    });
    box.appendChild(list);
    function pick(i) {
      if (answered) return;
      answered = true;
      if (opts.blind) { run.answers[q.id] = i; next(); return; }
      const ok = i === q.answer;
      buttons.forEach((b, k) => {
        b.disabled = true;
        if (k === q.answer) b.classList.add("right-opt");
        if (k === i && !ok) b.classList.add("wrong-opt");
        if (q.meanings) b.querySelector(".opt-m").textContent = q.meanings[k];
      });
      const extra = [];
      if (q.pair) {
        const row = el("div", "row-chips");
        q.options.forEach((w, k) => row.appendChild(btn(`▶ ${w}(${q.meanings[k]})`, "chip-btn", () => speak(w))));
        extra.push(row);
      }
      settle(q, ok, extra);
      if (!q.say && q.full) speak(q.full);
    }
    setKeys((e) => {
      if (/^[1-9]$/.test(e.key) && Number(e.key) <= q.options.length) { e.preventDefault(); pick(Number(e.key) - 1); }
      else if (q.say && e.key.toLowerCase() === "p") { e.preventDefault(); speak(q.say); }
    });
  }

  function renderOrder(q) {
    box.appendChild(el("div", "q-front", q.ja));
    const line = el("div", "order-line");
    const pool = el("div", "order-pool");
    const placed = [];
    let answered = false;
    const chips = q.tokens.map((t, i) => btn(t, "tok-chip", () => toggle(i)));
    const ok = btn("確かめる", "chip-btn primary-chip", judge);
    const reset = btn("やり直す", "link-btn", () => { if (!answered) { placed.length = 0; redraw(); } });
    function toggle(i) {
      if (answered) return;
      const k = placed.indexOf(i);
      if (k >= 0) placed.splice(k, 1); else placed.push(i);
      redraw();
    }
    function redraw() {
      line.replaceChildren(...placed.map((i) => chips[i]));
      if (q.end) line.appendChild(el("span", "order-end", q.end));
      if (!placed.length) line.prepend(el("span", "muted small order-hint", "下の単語を順に押してください"));
      pool.replaceChildren(...chips.filter((_, i) => !placed.includes(i)));
      ok.disabled = placed.length !== q.tokens.length;
    }
    function judge() {
      if (answered || placed.length !== q.tokens.length) return;
      answered = true;
      const built = placed.map((i) => q.tokens[i]).join(" ");
      const right = built === q.answer;
      line.classList.add(right ? "right-line" : "wrong-line");
      settle(q, right, right ? [] : [el("div", "muted small", "あなたの答え: " + built + (q.end || ""))]);
      speak(q.full);
    }
    redraw();
    const row = el("div", "row-chips");
    row.append(ok, reset);
    box.append(line, pool, row);
    setKeys((e) => {
      if (e.key === "Backspace" && placed.length && !answered) { e.preventDefault(); placed.pop(); redraw(); }
      else if (e.key === "Enter") { e.preventDefault(); judge(); }
    });
  }

  function renderText(q) {
    if (q.type === "fix") {
      const w = el("div", "q-front en wrong-line");
      w.append(el("span", "x-mark", "✕ "), q.q);
      box.append(w, el("div", "muted small", "正しい文に直して、言うか書いてください"));
    } else {
      box.appendChild(el("div", "q-front", q.ja));
    }
    let answered = false;
    let timer = 0;
    const clock = el("span", "timer", "");
    if (q.seconds) {
      let left = q.seconds;
      clock.textContent = `⏱ ${left} 秒`;
      timer = setInterval(() => {
        if (answered || !alive()) { clearInterval(timer); return; }
        left--;
        clock.textContent = left > 0 ? `⏱ ${left} 秒` : "⏰ 時間です(ゆっくりでも答えてみましょう)";
        if (left <= 0) { clock.classList.add("over"); clearInterval(timer); }
      }, 1000);
      box.appendChild(clock);
    }
    const row = el("div", "answer-row");
    const mic = btn("🎙 言う", "mic-btn");
    const input = el("input");
    input.type = "text";
    input.placeholder = "英語で入力してもOK";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("aria-label", "答え");
    const go = btn("確かめる", "chip-btn", () => submit(input.value));
    const reveal = btn("答えを見る", "link-btn", () => {
      if (answered) return;
      answered = true;
      clearInterval(timer);
      settle(q, false);
      speak(q.answer);
    });
    async function submit(said) {
      if (answered || !String(said || "").trim()) return;
      answered = true;
      clearInterval(timer);
      let res;
      try { res = await check(q.answer, said, q.alts || []); } catch (e) { answered = false; toast(e.message); return; }
      const same = q.type === "fix" && words(said).join(" ") === words(q.q).join(" ");
      const pass = !same && res.accuracy >= (q.type === "fix" ? 0.9 : 0.8);
      const d = el("div");
      renderDiff(d, res);
      settle({ ...q, full: res.target || q.answer }, pass, [d, same ? el("div", "why small", "間違えた文のままです。どこを直すか考えてみましょう") : null]);
      speak(res.target || q.answer);
    }
    mic.addEventListener("click", async () => {
      const said = await listenOnce(mic);
      if (said) { input.value = said; submit(said); } else if (said === "") toast("聞き取れませんでした。もう一度言うか、入力してください");
    });
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); submit(input.value); } });
    row.append(mic, input, go, reveal);
    box.appendChild(row);
    setKeys((e) => {
      const k = e.key.toLowerCase();
      if (k === "r") { e.preventDefault(); mic.click(); }
      else if (k === "enter") { e.preventDefault(); input.focus(); }
    });
  }

  show();
  return run;
}

/** 問題の結果: 正解数・間違えた問題(カードにできる)・もう一度 / 戻る */
function drillResult(box, run, opts = {}) {
  box.replaceChildren();
  const pct = Math.round((100 * run.correct) / Math.max(1, run.total));
  box.appendChild(el("div", "score big " + (pct >= 80 ? "good" : pct >= 50 ? "mid" : "low"), `${run.correct} / ${run.total} 正解(${pct}%)`));
  if (opts.note) box.appendChild(el("p", "small", opts.note));
  const cardable = run.wrong.filter((q) => !q.pair && !q.nocard && (q.full || q.answer));
  if (run.wrong.length) {
    box.appendChild(el("h4", "", "間違えた問題"));
    const ul = el("ul", "wrong-list");
    for (const q of run.wrong) {
      const en = q.full || q.answer || "";
      const li = el("li");
      if (q.nocard && q.prompt) li.appendChild(el("span", "small", q.prompt + " → "));
      li.append(el("strong", "en", q.pair ? `${en}(${q.meanings[q.answer]})` : en), playBtn(en));
      const ja = jaOf(q);
      if (ja && !q.pair && !q.nocard) li.append(el("span", "muted small", " " + ja));
      if (!q.pair && !q.nocard) li.appendChild(btn("カードに", "act", () => addCard(cardPayload(q))));
      ul.appendChild(li);
    }
    box.appendChild(ul);
    if (cardable.length > 1) {
      const all = btn("まとめてカードにする", "chip-btn", async () => {
        let n = 0;
        for (const q of cardable) if (await addCard(cardPayload(q), true)) n++;
        toast(`${n} 枚のカードを追加しました`);
        all.disabled = true;
      });
      box.appendChild(all);
    }
  } else {
    box.appendChild(el("p", "", "全問正解! 🎉"));
  }
  const row = el("div", "row-chips");
  if (opts.again) row.appendChild(btn("もう一度", "chip-btn primary-chip", opts.again));
  for (const b of opts.extra || []) row.appendChild(b);
  if (opts.back) row.appendChild(btn(opts.backLabel || "戻る", "chip-btn", opts.back));
  box.appendChild(row);
  box.scrollIntoView({ block: "nearest" });
}

function jaOf(q) {
  if (q.ja) return q.ja;
  if (q.after_ja) return q.after_ja;
  if (q.type === "choice" && !q.en_options && q.options) return q.options[q.answer];   // 英語 → 日本語の意味
  if (q.prompt && !/[a-z]/i.test(q.prompt)) return q.prompt;
  return "";
}

function cardPayload(q) {
  if (q.type === "fix") return { kind: "fix", front: q.q, back: q.answer, source: "lesson" };
  const en = q.full || q.answer;
  const ja = jaOf(q);
  return ja ? { kind: "phrase", front: ja, back: en, ja, source: "lesson" } : { kind: "repeat", back: en, source: "lesson" };
}

// ---------------------------------------------------------------------------
// 文法レッスン
// ---------------------------------------------------------------------------
const LS = { list: null, level: "A1" };
const LEVEL_NAME = { A1: "はじめて", A2: "初級", B1: "中級" };

function openLessonsTab() {
  if (!LS.list) loadLessons();
}

async function loadLessons() {
  try {
    const j = await getJSON("/api/learn/lessons");
    LS.list = j.lessons;
    LS.level = j.user_level;
  } catch (e) { toast("読み込めませんでした: " + e.message); return; }
  renderLessonList();
}

function renderLessonList() {
  const done = LS.list.filter((x) => (x.best || 0) >= 0.8).length;
  $("lsCount").textContent = `${done} / ${LS.list.length} クリア(8 割以上)`;
  const box = $("lessonList");
  box.replaceChildren();
  for (const lv of LEVELS) {
    box.appendChild(el("h3", "", `${lv} ${LEVEL_NAME[lv]}` + (lv === LS.level ? "(あなたの目安)" : "")));
    const ul = el("ul", "lesson-list");
    for (const x of LS.list.filter((l) => l.level === lv)) {
      const cleared = (x.best || 0) >= 0.8;
      const li = el("li", "lesson-item" + (cleared ? " cleared" : "") + (x.weak ? " weak" : ""));
      const head = el("div", "pack-head");
      head.append(el("strong", "", (cleared ? "✓ " : "") + x.title));
      if (x.weak) head.appendChild(el("span", "vtag dl", "会話でよく間違えています"));
      head.appendChild(btn(x.plays ? "もう一度" : "はじめる", "chip-btn", () => openLesson(x.id)));
      li.append(head, el("div", "pack-desc", x.summary),
        el("div", "muted small", x.plays ? `ベスト ${Math.round(x.best * 100)}% ・ ${x.plays} 回` : `練習 ${x.drills} 問`));
      ul.appendChild(li);
    }
    box.appendChild(ul);
  }
}

async function openLesson(id) {
  let j;
  try { j = await getJSON("/api/learn/lessons/" + encodeURIComponent(id)); } catch (e) { toast(e.message); return; }
  $("lessonList").hidden = true;
  $("lesson").hidden = false;
  $("lsTitle").textContent = j.title;
  $("lsLevel").textContent = j.level;
  const body = $("lsBody");
  body.replaceChildren(el("p", "lesson-summary", j.summary));
  const pts = el("ul", "points");
  for (const p of j.points) pts.appendChild(el("li", "", p));
  body.append(el("h4", "", "ポイント"), pts, el("h4", "", "例文"));
  const ex = el("ul", "examples");
  for (const [en, ja] of j.examples) {
    const li = el("li");
    li.append(playBtn(en), el("strong", "en", en), el("span", "muted small", ja));
    ex.appendChild(li);
  }
  body.appendChild(ex);
  body.appendChild(el("h4", "", "よくある間違い"));
  const ms = el("ul", "mistake-pairs");
  for (const [wrong, right, why] of j.mistakes) {
    const li = el("li");
    li.append(el("span", "wrong", "✕ " + wrong), el("span", "right", "○ " + right), playBtn(right), el("span", "why small", why));
    ms.appendChild(li);
  }
  body.appendChild(ms);
  $("tab-lessons").scrollIntoView({ block: "start" });
  runDrills($("lsDrill"), j.drills, {
    progress: $("lsProgress"),
    onFinish: async (run) => {
      try { afterSummary((await sendJSON("POST", `/api/learn/lessons/${encodeURIComponent(id)}/done`, { correct: run.correct, total: run.total })).summary); }
      catch { /* 記録できなくても続ける */ }
      LS.list = null;
      drillResult($("lsDrill"), run, {
        note: run.correct / run.total >= 0.8 ? "クリア!(8 割以上)会話でも使ってみましょう。" : "8 割以上でクリアです。もう一度やってみましょう。",
        again: () => openLesson(id), back: closeLesson, backLabel: "レッスンの一覧へ",
        extra: L.home && !L.home.local ? [btn("🤖 AI で新しい問題を作る", "chip-btn", () => {
          showTab("ai"); setAiMode("drill"); startAiDrill({ focus: "lesson", lesson: id });
        }, "このレッスンの内容で、毎回ちがう問題を作ります")] : [],
      });
    },
  });
}

function closeLesson() {
  $("lsDrill").dataset.run = "";
  L.drillKeys = null;
  $("lesson").hidden = true;
  $("lessonList").hidden = false;
  loadLessons();
}
$("lsBack").addEventListener("click", closeLesson);

// ---------------------------------------------------------------------------
// クイズ
// ---------------------------------------------------------------------------
const QZ_KINDS = [["mix", "おまかせ", "意味・聞き取り・並べ替え・穴埋めがまざります"],
  ["meaning", "意味", "英語の意味、日本語の英語を 4 つから選びます"],
  ["listen", "聞き取り", "ナビの声を聞いて、聞こえた文を選びます(文字は出ません)"],
  ["order", "並べ替え", "日本語に合うように、単語を正しい順に並べます"],
  ["cloze", "穴埋め", "空欄に入る語(前置詞など)を選びます"],
  ["instant", "瞬間英作文", "日本語を見て、すぐに英語で言います(時間の目安つき)"]];
const QZ = { kind: store.get("learn.qzKind", "mix"), source: store.get("learn.qzSource", "all") };

function openQuizTab() {
  if (!$("quizRun").hidden) return;
  const kinds = $("qzKinds");
  kinds.replaceChildren();
  for (const [k, name, help] of QZ_KINDS) {
    const b = btn(name, "", () => { QZ.kind = k; store.set("learn.qzKind", k); openQuizTab(); });
    b.setAttribute("aria-pressed", String(k === QZ.kind));
    b.title = help;
    kinds.appendChild(b);
  }
  $("qzKindHelp").textContent = (QZ_KINDS.find((x) => x[0] === QZ.kind) || QZ_KINDS[0])[2];
  const sel = $("qzSource");
  const decks = L.home ? L.home.decks.map((d) => [`deck:${d.id}`, `教材: ${d.title}(${d.level})`]) : [];
  const opts = [["all", "すべての教材"], ...LEVELS.map((lv) => [`level:${lv}`, `${lv} の教材ぜんぶ`]), ...decks,
    ["lessons", "文法レッスンの例文"], ["scenes", "ロールプレイの答え"], ["cards", "自分のカード(日本語訳のあるもの)"]];
  sel.replaceChildren(...opts.map(([v, t]) => { const o = el("option", "", t); o.value = v; return o; }));
  sel.value = QZ.source;
  if (!sel.value) sel.value = "all";
}
$("qzSource").addEventListener("change", () => { QZ.source = $("qzSource").value; store.set("learn.qzSource", QZ.source); });
$("qzStart").addEventListener("click", startQuiz);
$("qzQuit").addEventListener("click", quitQuiz);

async function startQuiz() {
  QZ.source = $("qzSource").value || "all";
  let j;
  try { j = await getJSON(`/api/learn/quiz?kind=${QZ.kind}&source=${encodeURIComponent(QZ.source)}&n=10`); }
  catch (e) { toast(e.message); return; }
  if (!j.questions.length) { toast("この組み合わせでは問題を作れません。ほかの文を選んでください", 5000); return; }
  $("quizSetup").hidden = true;
  $("quizRun").hidden = false;
  const kind = QZ.kind;
  runDrills($("qzDrill"), j.questions, {
    progress: $("qzProgress"),
    onFinish: async (run) => {
      try { afterSummary((await sendJSON("POST", "/api/learn/quiz/done", { kind, correct: run.correct, total: run.total })).summary); }
      catch { /* 続ける */ }
      drillResult($("qzDrill"), run, { again: startQuiz, back: quitQuiz, backLabel: "ほかのクイズ" });
    },
  });
}

function quitQuiz() {
  $("qzDrill").dataset.run = "";
  L.drillKeys = null;
  $("quizRun").hidden = true;
  $("quizSetup").hidden = false;
  openQuizTab();
}

// ---------------------------------------------------------------------------
// 発音: 聞き分け(どちらが聞こえた?)・言い分け(言った語がそう聞こえるか)
// ---------------------------------------------------------------------------
const PR = { groups: null, mode: "listen", group: store.get("learn.prGroup", "lr"), say: null };

async function startPairs(mode, group) {
  L.pairs = true;
  PR.mode = mode;
  if (group) PR.group = group;
  if (!PR.groups) {
    try { PR.groups = (await getJSON("/api/learn/pairs")).groups; } catch (e) { toast(e.message); return; }
  }
  const sel = $("prGroup");
  sel.replaceChildren(...[["all", "いろいろな音(まぜる)"], ...PR.groups.map((g) => [g.id, `${g.title}(${g.pairs.length} 組)`])]
    .map(([v, t]) => { const o = el("option", "", t); o.value = v; return o; }));
  sel.value = PR.group;
  if (!sel.value) { sel.value = "lr"; PR.group = "lr"; }
  const g = PR.groups.find((x) => x.id === PR.group);
  $("prTip").textContent = g ? "コツ: " + g.tip : "L と R・B と V・TH と S など、日本語にない音の区別をまぜて出します。";
  if (mode === "listen") startPairListen(); else startPairSay();
}
$("prGroup").addEventListener("change", () => {
  PR.group = $("prGroup").value;
  store.set("learn.prGroup", PR.group);
  startPairs(PR.mode);
});

async function startPairListen() {
  let j;
  try { j = await getJSON(`/api/learn/quiz?kind=pairs&source=${encodeURIComponent(PR.group)}&n=10`); } catch (e) { toast(e.message); return; }
  runDrills($("prDrill"), j.questions, {
    onFinish: async (run) => {
      try { afterSummary((await sendJSON("POST", "/api/learn/quiz/done", { kind: "pairs", correct: run.correct, total: run.total })).summary); }
      catch { /* 続ける */ }
      drillResult($("prDrill"), run, {
        note: "聞き分けられない音は、言い分け(自分で言ってみる)でも練習すると、耳が慣れてきます。",
        again: startPairListen, back: () => setSpeakMode("say"), backLabel: "言い分けへ",
      });
    },
  });
}

function startPairSay() {
  const groups = PR.group === "all" ? PR.groups : PR.groups.filter((g) => g.id === PR.group);
  const list = groups.flatMap((g) => g.pairs.map((p) => ({ p, g })));
  for (let i = list.length - 1; i > 0; i--) { const k = Math.floor(Math.random() * (i + 1)); [list[i], list[k]] = [list[k], list[i]]; }
  PR.say = { list, i: 0, right: 0, tries: 0 };
  showPairSay();
}

function showPairSay() {
  const st = PR.say;
  const box = $("prDrill");
  box.dataset.run = "";
  L.drillKeys = null;
  const { p, g } = st.list[st.i % st.list.length];
  const side = Math.random() < 0.5 ? 0 : 1;
  const target = p[side], other = p[1 - side], mean = p[2 + side], otherMean = p[3 - side];
  box.replaceChildren(el("div", "q-kind", `表示された語を言ってみましょう(${g.title})`));
  const word = el("div", "q-front en say-word");
  word.append(el("strong", "", target), el("span", "muted small", ` ${mean}`));
  const row = el("div", "row-chips");
  row.append(btn("▶ 手本", "chip-btn", () => speak(target)), btn("🐢 ゆっくり", "chip-btn", () => speak(target, true)));
  const mic = btn("🎙 言う", "mic-btn big");
  const res = el("div", "result");
  res.hidden = true;
  const nextB = btn("次の語 →", "wide-btn", () => { st.i++; showPairSay(); });
  box.append(word, row, mic, res, nextB, el("p", "muted small", `${st.right} / ${st.tries} 回、言い分けられました`));
  mic.addEventListener("click", async () => {
    const said = await listenOnce(mic);
    if (said === null) return;
    const ws = words(said);
    res.replaceChildren();
    let ok = null;
    if (ws.includes(target)) {
      ok = true;
      res.appendChild(el("div", "verdict good", `✓「${target}」と聞こえました!`));
    } else if (ws.includes(other)) {
      ok = false;
      res.append(el("div", "verdict mid", `✕「${other}」(${otherMean})に聞こえました`), el("div", "tip-box small", "コツ: " + g.tip));
    } else {
      res.appendChild(el("div", "verdict mid", `△「${said || "(聞き取れませんでした)"}」と聞こえました。もう一度どうぞ`));
    }
    const cmp = el("div", "row-chips");
    cmp.append(btn(`▶ ${target}(${mean})`, "chip-btn", () => speak(target)), btn(`▶ ${other}(${otherMean})`, "chip-btn", () => speak(other)));
    res.appendChild(cmp);
    res.hidden = false;
    if (ok !== null) {
      st.tries++;
      if (ok) st.right++;
      box.lastChild.textContent = `${st.right} / ${st.tries} 回、言い分けられました`;
      try { afterSummary((await sendJSON("POST", "/api/learn/practice", { kind: "shadow", accuracy: ok ? 1 : 0 })).summary); } catch { /* 続ける */ }
    }
  });
}

// ---------------------------------------------------------------------------
// 英作文
// ---------------------------------------------------------------------------
const WR = { topics: null, topic: store.get("learn.wrTopic", "free"), local: false, busy: false };

async function openWriteTab() {
  if (!WR.topics) {
    try { const j = await getJSON("/api/learn/topics"); WR.topics = j.topics; WR.local = j.local; }
    catch (e) { toast(e.message); return; }
  }
  $("wrLocal").hidden = !WR.local;
  $("wrSend").textContent = WR.local ? "決まりで確かめる" : "ナビに直してもらう";
  renderTopics();
  if (!$("wrText").value) $("wrText").value = store.get("learn.draft", "");
  countWords();
  loadWritings();
}

function renderTopics() {
  const box = $("wrTopics");
  box.replaceChildren();
  for (const t of WR.topics) {
    const b = btn(t.title, "", () => {
      WR.topic = t.id;
      store.set("learn.wrTopic", t.id);
      if (!$("wrText").value.trim() && t.starter) $("wrText").value = t.starter + " ";
      renderTopics();
      $("wrText").focus();
    }, `${t.level} ・ ${t.hint}`);
    b.setAttribute("aria-pressed", String(t.id === WR.topic));
    box.appendChild(b);
  }
  const t = WR.topics.find((x) => x.id === WR.topic) || WR.topics[0];
  $("wrHint").textContent = `${t.hint}` + (t.starter ? ` 書き出しの例: "${t.starter} ..."` : "");
}

function countWords() {
  const n = $("wrText").value.trim().split(/\s+/).filter(Boolean).length;
  $("wrCount").textContent = `${n} 語`;
}
let wrTimer = 0;
$("wrText").addEventListener("input", () => {
  countWords();
  clearTimeout(wrTimer);
  wrTimer = setTimeout(() => store.set("learn.draft", $("wrText").value), 500);
});
$("wrSend").addEventListener("click", async () => {
  const text = $("wrText").value.trim();
  if (text.split(/\s+/).length < 3) { toast("3 語以上書いてください"); return; }
  if (WR.busy) return;
  WR.busy = true;
  const b = $("wrSend");
  const label = b.textContent;
  b.disabled = true;
  b.textContent = WR.local ? "確かめています…" : "ナビが読んでいます…";
  try {
    const j = await sendJSON("POST", "/api/learn/write", { text, topic: WR.topic });
    renderCoach($("wrResult"), j.entry, { original: text, source: "writing" });
    store.del("learn.draft");
    afterSummary(j.summary);
    loadWritings();
  } catch (e) {
    toast("直してもらえませんでした: " + e.message, 6000);
  } finally {
    WR.busy = false;
    b.disabled = false;
    b.textContent = label;
  }
});

async function loadWritings() {
  let j;
  try { j = await getJSON("/api/learn/writings"); } catch { return; }
  const box = $("wrHistory");
  box.replaceChildren();
  if (!j.writings.length) { box.appendChild(el("li", "empty", "まだありません。")); return; }
  for (const w of j.writings.slice(0, 30)) {
    const li = el("li");
    const d = new Date(w.ts * 1000);
    const topic = (WR.topics || []).find((t) => t.id === w.topic);
    const main = el("div", "c-main");
    main.append(el("span", "muted small", `${d.getMonth() + 1}/${d.getDate()} ${topic ? topic.title : ""} ・ 直し ${w.corrections.length} か所 `),
      el("span", "en", w.text.length > 70 ? w.text.slice(0, 70) + "…" : w.text));
    li.append(main, btn("見る", "act", () => {
      $("wrText").value = w.text;
      countWords();
      renderCoach($("wrResult"), w, { original: w.text, source: "writing" });
      $("wrResult").scrollIntoView({ block: "nearest" });
    }), btn("削除", "act", async () => {
      if (!confirm("この英作文を削除します。よろしいですか?")) return;
      try { await sendJSON("POST", `/api/learn/writings/${w.id}/delete`, {}); li.remove(); } catch (e) { toast(e.message); }
    }));
    box.appendChild(li);
  }
}

// ---------------------------------------------------------------------------
// レベル診断
// ---------------------------------------------------------------------------
function startPlacement() {
  const box = $("plBody");
  box.dataset.run = "";
  $("plProgress").textContent = "";
  box.replaceChildren(
    el("p", "", "A1(はじめて)〜B1(中級)の文法の問題を 18 問出します。わからないときは、いちばん近いと思うものを選んでください。正解は最後にまとめてわかります(5 分ほど)。"),
    btn("はじめる", "primary", async () => {
      let j;
      try { j = await getJSON("/api/learn/placement"); } catch (e) { toast(e.message); return; }
      const qs = j.questions.map((q) => ({ ...q, type: "choice", en_options: true, label: "空欄に入る語は?" }));
      runDrills(box, qs, { blind: true, progress: $("plProgress"), onFinish: (run) => finishPlacement(run) });
    }),
  );
}

async function finishPlacement(run) {
  const box = $("plBody");
  let j;
  try { j = await sendJSON("POST", "/api/learn/placement", { answers: run.answers }); }
  catch (e) { box.replaceChildren(el("p", "", "採点できませんでした: " + e.message)); return; }
  afterSummary(j.summary);
  const r = j.result;
  box.replaceChildren(el("div", "placement-level", r.level), el("p", "", `あなたの英語は ${r.level}(${LEVEL_NAME[r.level] || "中上級"})くらいです。(${r.right} / ${r.total} 正解)`));
  const ul = el("ul", "goals");
  for (const [lv, sc] of Object.entries(r.scores)) {
    const li = el("li", "goal" + (sc.right / Math.max(1, sc.total) >= 0.67 ? " done" : ""));
    const bar = el("div", "bar");
    const fill = el("span");
    fill.style.width = `${Math.round((100 * sc.right) / Math.max(1, sc.total))}%`;
    bar.appendChild(fill);
    li.append(el("strong", "", lv), bar, el("span", "muted small count", `${sc.right} / ${sc.total}`));
    ul.appendChild(li);
  }
  box.appendChild(ul);
  if (j.lessons.length) {
    box.appendChild(el("h4", "", "まずはこのレッスンから"));
    const row = el("div", "row-chips");
    for (const x of j.lessons.slice(0, 5)) row.appendChild(btn(x.title, "chip-btn", () => { showTab("lessons"); openLesson(x.id); }));
    box.appendChild(row);
  }
  const row = el("div", "row-chips");
  row.appendChild(btn(`ナビに「${r.level}」に合わせて話してもらう`, "chip-btn primary-chip", async (e) => {
    try {
      await sendJSON("PUT", "/api/profile", { user_level: r.level });
      toast(`ナビは ${r.level} の人に合わせて話します(設定画面の「英語のレベル」で変えられます)`, 5000);
      e.target.disabled = true;
      loadHome();
    } catch (err) { toast("設定できませんでした: " + err.message); }
  }, "設定画面の「あなたの英語のレベル」をこの結果にします"));
  row.appendChild(btn("今日の画面へ", "chip-btn", () => showTab("today")));
  box.appendChild(row);
}
$("plQuit").addEventListener("click", () => { $("plBody").dataset.run = ""; L.drillKeys = null; showTab("today"); });
