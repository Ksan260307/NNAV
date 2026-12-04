/* 学習画面(3): AI 先生。ナビ(Claude)が、あなた専用の教材と直しを作る(talk/learn_ai.py)。
 *
 *   📖 読み物     レベルと好きなことに合わせた英文(学習中の表現を入れる)→ 聞く・訳・単語 → 内容の質問 → リテリング
 *   🎯 弱点ドリル 会話・英作文の間違いから、毎回新しい問題(runDrills で出す)
 *   ❓ 質問箱     英語のことを何でも聞く。例文はカードに
 *   📝 ふり返り   最近の会話の直し・言い換え・便利な表現・次の目標
 */
"use strict";

const AI = { mode: store.get("learn.aiMode", "read"), reading: null, readings: null, kinds: null, level: "A1",
  kind: store.get("learn.rdKind", "story"), playing: null, local: false, busy: false };

function openAiTab() {
  AI.local = !!(L.home && L.home.local);
  $("aiLocal").hidden = !AI.local;
  $("aiSub").textContent = AI.local ? "ナビが、用意した教材と決まりで、あなたに合う教材と直しを選びます"
    : "ナビ(Claude)が、あなた専用の教材と直しを作ります";
  $("rdHow").textContent = AI.local ? "用意した物語・会話(38 本)から英文を選びます(まだ読んでいないものから)。"
    : "少しだけ背伸びした英文を作ります。覚えている途中のカードや 🎯 のフレーズも、自然に入れます。";
  setAiMode(AI.mode);
}

function setAiMode(mode) {
  AI.mode = mode;
  store.set("learn.aiMode", mode);
  for (const b of document.querySelectorAll("#aiModes button")) b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  for (const [m, id] of [["read", "aiRead"], ["drill", "aiDrill"], ["ask", "aiAsk"], ["debrief", "aiDebrief"]]) $(id).hidden = m !== mode;
  if (mode !== "read") stopReading();
  if (mode === "read") openReading();
  if (mode === "drill") openAiDrill();
  if (mode === "ask") openAsk();
  if (mode === "debrief") openDebrief();
}
for (const b of document.querySelectorAll("#aiModes button")) b.addEventListener("click", () => setAiMode(b.dataset.mode));

/** 時間のかかる操作のあいだ、ボタンを「作っています…」にする */
async function busy(button, label, fn) {
  if (AI.busy) return;
  AI.busy = true;
  const old = button.textContent;
  button.disabled = true;
  button.textContent = label;
  try { await fn(); } catch (e) { toast(e.message, 6000); } finally {
    AI.busy = false;
    button.disabled = false;
    button.textContent = old;
  }
}

function exampleRow(x, source = "ask") {
  const li = el("li", "ex-row");
  li.append(playBtn(x.en), el("strong", "en", x.en));
  if (x.ja) li.appendChild(el("span", "muted small", x.ja));
  li.appendChild(btn("カードに", "act", () => addCard(x.ja ? { kind: "phrase", front: x.ja, back: x.en, ja: x.ja, source }
    : { kind: "repeat", back: x.en, source })));
  return li;
}

function dateLabel(ts) {
  const d = new Date(ts * 1000);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

// ---------------------------------------------------------------------------
// 📖 読み物
// ---------------------------------------------------------------------------
async function openReading() {
  if (AI.reading && !$("rdView").hidden) return;
  $("rdSetup").hidden = false;
  $("rdView").hidden = true;
  $("rdMake").textContent = AI.local ? "読み物を選ぶ" : "読み物を作る";
  let j;
  try { j = await getJSON("/api/learn/readings"); } catch (e) { toast(e.message); return; }
  AI.kinds = j.kinds;
  AI.level = j.level;
  $("rdLevel").textContent = j.level;
  const kinds = $("rdKinds");
  kinds.replaceChildren();
  for (const [k, name] of Object.entries(j.kinds)) {
    const b = btn(name, "", () => { AI.kind = k; store.set("learn.rdKind", k); openReading(); });
    b.setAttribute("aria-pressed", String(k === AI.kind));
    kinds.appendChild(b);
  }
  const box = $("rdHistory");
  box.replaceChildren();
  if (!j.readings.length) box.appendChild(el("li", "empty", AI.local ? "まだありません。ローカル版は、用意した物語・会話からレベルと話題に合うものを選びます。" : "まだありません。"));
  for (const r of j.readings) {
    const li = el("li");
    const main = el("div", "c-main");
    const done = [r.answers ? `質問 ${r.answers.correct}/${r.answers.total}` : "", r.retells ? `リテリング ${r.retells} 回` : ""].filter(Boolean).join("・");
    main.append(el("span", "muted small", `${dateLabel(r.ts)} ${j.kinds[r.kind] || ""} ${r.level} `), el("strong", "en", r.title),
      el("span", "muted small", done ? ` ・ ${done}` : ""));
    li.append(main, btn("読む", "act", () => showReading(r.id)), btn("削除", "act", async () => {
      if (!confirm(`「${r.title}」を削除します。よろしいですか?`)) return;
      try { await sendJSON("POST", `/api/learn/readings/${r.id}/delete`, {}); li.remove(); } catch (e) { toast(e.message); }
    }));
    box.appendChild(li);
  }
}

$("rdMake").addEventListener("click", () => busy($("rdMake"), AI.local ? "選んでいます…" : "ナビが書いています…(10〜30 秒)", async () => {
  const j = await sendJSON("POST", "/api/learn/reading", { topic: $("rdTopic").value.trim(), kind: AI.kind, longer: $("rdLonger").checked });
  afterSummary(j.summary);
  renderReading(j.reading);
}));

async function showReading(id) {
  try { renderReading(await getJSON("/api/learn/readings/" + encodeURIComponent(id))); } catch (e) { toast(e.message); }
}

function renderReading(r) {
  stopReading();
  AI.reading = r;
  $("rdSetup").hidden = true;
  $("rdView").hidden = false;
  $("rdTitle").textContent = r.title;
  $("rdMeta").textContent = `${(AI.kinds && AI.kinds[r.kind]) || ""} ${r.level}`;
  const box = $("rdText");
  box.replaceChildren();
  box.classList.toggle("blurred", $("rdBlur").getAttribute("aria-pressed") === "true");
  const targets = (r.used_targets || []).map((t) => t.toLowerCase());
  r.sentences.forEach((s, i) => {
    const wrap = el("p", "sent-wrap");
    const sp = el("span", "sent");
    sp.dataset.i = String(i);
    // 学習中の表現に下線(会話やカードで覚えた表現に、別の文脈で出会う)
    let rest = s;
    const hit = targets.find((t) => rest.toLowerCase().includes(t));
    if (hit) {
      const k = rest.toLowerCase().indexOf(hit);
      sp.append(rest.slice(0, k), el("mark", "target-hl", rest.slice(k, k + hit.length)), rest.slice(k + hit.length));
    } else {
      sp.textContent = rest;
    }
    sp.title = "押すと、この文を聞けます";
    sp.addEventListener("click", () => { if (!String(window.getSelection())) speak(s); });
    const tr = el("span", "tr", r.translations[i] || "");
    tr.hidden = $("rdTr").getAttribute("aria-pressed") !== "true";
    wrap.append(sp, btn("⭐", "act sent-card", () => addCard({ kind: "repeat", back: s, ja: r.translations[i] || "", source: "reading" }), "この文をカードにする"), tr);
    box.appendChild(wrap);
  });
  $("rdTargets").textContent = r.used_targets && r.used_targets.length
    ? "🎯 あなたが学習中の表現(下線): " + r.used_targets.join(" / ") : "";
  const gl = $("rdGloss");
  gl.replaceChildren();
  for (const g of r.glossary) {
    const li = el("li");
    li.append(playBtn(g.word), el("strong", "en", g.word), el("span", "muted small", g.meaning),
      btn("カードに", "act", () => addCard({ kind: "phrase", front: g.meaning, back: g.word, ja: g.meaning, note: r.title, source: "reading" })));
    gl.appendChild(li);
  }
  if (!r.glossary.length) gl.appendChild(el("li", "empty", "(なし)"));
  $("rdLookupBox").hidden = true;
  $("rtText").value = "";
  $("rtResult").hidden = true;
  if (r.retells && r.retells.length) renderRetell(r.retells[r.retells.length - 1], true);
  $("rdQuizNote").textContent = r.answers ? `前回 ${r.answers.correct} / ${r.answers.total} 正解` : "";
  startReadingQuiz();
  $("tab-ai").scrollIntoView({ block: "start" });
}

function startReadingQuiz() {
  const r = AI.reading;
  const box = $("rdQuiz");
  if (!r.questions.length) { box.replaceChildren(el("p", "muted small", "(質問はありません)")); return; }
  runDrills(box, r.questions, {
    onFinish: async (run) => {
      try { afterSummary((await sendJSON("POST", `/api/learn/readings/${r.id}/answers`, { correct: run.correct, total: run.total })).summary); }
      catch { /* 続ける */ }
      r.answers = { correct: run.correct, total: run.total };
      drillResult(box, run, { note: "次は、何も見ないで内容を英語で言ってみましょう(下のリテリング)。", again: startReadingQuiz });
    },
  });
}

/** 全部聞く: 1 文ずつ読み、いま読んでいる文に印を付ける */
async function readAll(slow) {
  const r = AI.reading;
  if (!r) return;
  stopReading();
  const token = {};
  AI.playing = token;
  const spans = [...$("rdText").querySelectorAll(".sent")];
  for (let i = 0; i < r.sentences.length; i++) {
    if (AI.playing !== token) break;
    spans.forEach((s, k) => s.classList.toggle("playing", k === i));
    await speakWait(r.sentences[i], slow);
  }
  spans.forEach((s) => s.classList.remove("playing"));
  if (AI.playing === token) AI.playing = null;
}

/** 1 文読んで、読み終えるまで待つ(声が出ないときもすぐ次へ。長くても 30 秒) */
function speakWait(text, slow) {
  return new Promise((resolve) => {
    speak(text, slow);
    const t0 = Date.now();
    const timer = setInterval(() => {
      const idle = !tts.isSpeaking() && !tts.pending;
      if ((idle && Date.now() - t0 > 400) || Date.now() - t0 > 30000 || !AI.playing) {
        clearInterval(timer);
        setTimeout(resolve, idle ? 250 : 0);
      }
    }, 200);
  });
}

function stopReading() {
  if (!AI.playing) return;
  AI.playing = null;
  tts.cancel();
  for (const s of document.querySelectorAll("#rdText .sent")) s.classList.remove("playing");
}

$("rdPlay").addEventListener("click", () => readAll(false));
$("rdSlow").addEventListener("click", () => readAll(true));
$("rdStop").addEventListener("click", stopReading);
$("rdBack").addEventListener("click", () => { stopReading(); AI.reading = null; openReading(); });
$("rdTr").addEventListener("click", () => {
  const on = $("rdTr").getAttribute("aria-pressed") !== "true";
  $("rdTr").setAttribute("aria-pressed", String(on));
  for (const t of document.querySelectorAll("#rdText .tr")) t.hidden = !on;
});
$("rdBlur").addEventListener("click", () => {
  const on = $("rdBlur").getAttribute("aria-pressed") !== "true";
  $("rdBlur").setAttribute("aria-pressed", String(on));
  $("rdText").classList.toggle("blurred", on);
});

/** 選んだ語を調べる(質問箱と同じしくみ。文脈つき) */
$("rdLookup").addEventListener("click", () => {
  const sel = String(window.getSelection() || "").trim();
  if (!sel || sel.length > 80) { toast("わからない語を、なぞって選んでから押してください"); return; }
  const sent = (AI.reading.sentences.find((s) => s.includes(sel)) || "");
  busy($("rdLookup"), "調べています…", async () => {
    const j = await sendJSON("POST", "/api/learn/ask", { question: `「${sel}」の意味と使い方`, context: sent });
    afterSummary(j.summary);
    const box = $("rdLookupBox");
    box.replaceChildren(renderAnswer(j.entry, false));
    box.hidden = false;
  });
});

// --- リテリング ---
$("rtMic").addEventListener("click", async () => {
  const said = await listenOnce($("rtMic"));
  if (said) $("rtText").value = ($("rtText").value.trim() + " " + said).trim();
  else if (said === "") toast("聞き取れませんでした。もう一度話すか、書いてください");
});
$("rtSend").addEventListener("click", () => {
  const text = $("rtText").value.trim();
  if (text.split(/\s+/).length < 3) { toast("3 語以上で言い直してください"); return; }
  busy($("rtSend"), "ナビが読んでいます…", async () => {
    const j = await sendJSON("POST", `/api/learn/readings/${AI.reading.id}/retell`, { text });
    afterSummary(j.summary);
    AI.reading.retells = [...(AI.reading.retells || []), j.result];
    renderRetell(j.result, false);
  });
});

function renderRetell(res, old) {
  const box = $("rtResult");
  box.replaceChildren();
  if (old) box.appendChild(el("p", "muted small", `前回のリテリング(${dateLabel(res.ts)}): ${res.text}`));
  const pct = Math.round((res.score || 0) * 100);
  box.appendChild(el("div", "score " + (pct >= 80 ? "good" : pct >= 50 ? "mid" : "low"), `内容 ${res.covered.length} / ${res.covered.length + res.missed.length} 点`));
  if (res.comment) box.appendChild(el("div", "verdict good", res.comment));
  const pts = el("ul", "points-check");
  for (const c of res.covered) pts.appendChild(el("li", "ok", "✓ " + c));
  for (const m of res.missed) pts.appendChild(el("li", "ng", "・" + m + "(言えていない)"));
  box.appendChild(pts);
  if (res.corrections.length) {
    box.appendChild(el("h4", "", "直したところ"));
    fixList(box, res.corrections, "reading");
  }
  if (res.model) {
    box.appendChild(el("h4", "", "お手本のリテリング"));
    const m = el("div", "answer");
    m.append(el("strong", "en", res.model), playBtn(res.model));
    box.append(m, btn("お手本をカードにする", "chip-btn", () => addCard({ kind: "repeat", back: res.model.split(/(?<=[.!?])\s+/)[0], source: "reading" })));
  }
  box.hidden = false;
}

// ---------------------------------------------------------------------------
// 🎯 弱点ドリル
// ---------------------------------------------------------------------------
async function openAiDrill() {
  if (!$("adRun").hidden) return;
  $("adSetup").hidden = false;
  $("adTopicBtn").textContent = AI.local ? "このテーマで集める" : "このテーマで作る";
  const box = $("adMistakes");
  box.replaceChildren();
  const list = (L.home && L.home.mistakes) || [];
  if (!list.length) box.appendChild(el("li", "empty", "まだ間違いの記録がありません。ナビと話したり、英作文を書いたりすると、ここに出てきます。"));
  for (const m of list) {
    const li = el("li");
    li.append(el("span", "wrong", m.wrong), " → ", el("span", "right", m.right), el("span", "muted small", ` (${m.pattern})`));
    box.appendChild(li);
  }
}

$("adMistakesBtn").addEventListener("click", () => startAiDrill({ focus: "mistakes" }));
$("adTopicBtn").addEventListener("click", () => {
  const text = $("adTopic").value.trim();
  if (!text) { toast("テーマを書いてください"); return; }
  startAiDrill({ focus: "topic", text });
});
$("adQuit").addEventListener("click", () => {
  $("adBox").dataset.run = "";
  L.drillKeys = null;
  $("adRun").hidden = true;
  openAiDrill();
});

async function startAiDrill(req) {
  const button = req.focus === "topic" ? $("adTopicBtn") : $("adMistakesBtn");
  await busy(button, "問題を作っています…", async () => {
    const j = await sendJSON("POST", "/api/learn/aidrills", { ...req, n: 8 });
    $("adSetup").hidden = true;
    $("adRun").hidden = false;
    $("adTitle").textContent = "🎯 " + j.title;
    runDrills($("adBox"), j.questions, {
      progress: $("adProgress"),
      onFinish: async (run) => {
        try { afterSummary((await sendJSON("POST", "/api/learn/quiz/done", { kind: "ai", correct: run.correct, total: run.total })).summary); }
        catch { /* 続ける */ }
        drillResult($("adBox"), run, {
          note: j.fallback ? "ローカル版なので、用意した問題から出しました。" : "AI が作った問題です。もう一度押すと、また新しい問題になります。",
          again: () => startAiDrill(req), back: () => $("adQuit").click(), backLabel: "戻る",
        });
      },
    });
  });
}

// ---------------------------------------------------------------------------
// ❓ 質問箱
// ---------------------------------------------------------------------------
const ASK_SUGGEST = ["look と see と watch の違いは?", "「お疲れさま」って英語でどう言う?", "I'm fine thank you, and you? は自然?",
  "make と do の使い分けは?", "「よろしくお願いします」は英語で?", "Could you と Would you の違いは?"];

async function openAsk() {
  const sug = $("akSuggest");
  sug.replaceChildren(...ASK_SUGGEST.map((q) => btn(q, "chip-btn", () => { $("akInput").value = q; askNow(); })));
  let j;
  try { j = await getJSON("/api/learn/asks"); } catch (e) { toast(e.message); return; }
  const box = $("akList");
  box.replaceChildren();
  if (!j.asks.length) box.appendChild(el("li", "empty", AI.local ? "まだ質問はありません。ローカル版は、用意した答え(よくある質問・文法レッスン・単語・言い方)から答えます。" : "まだ質問はありません。"));
  for (const a of j.asks) box.appendChild(askItem(a));
}

function askItem(a) {
  const li = el("li", "ask-item");
  li.append(el("div", "ask-q", "Q. " + a.question + (a.context ? `(「${a.context.slice(0, 60)}」の中で)` : "")), renderAnswer(a, true));
  return li;
}

/** 質問の答え(説明・例文・覚える表現・次の質問) */
function renderAnswer(a, withFollowups) {
  const box = el("div", "ask-a");
  box.appendChild(el("div", "ask-text", a.answer));
  if (a.examples.length) {
    box.appendChild(el("h4", "", "例文"));
    const ul = el("ul", "examples");
    for (const x of a.examples) ul.appendChild(exampleRow(x));
    box.appendChild(ul);
  }
  if (a.phrases.length) {
    box.appendChild(el("h4", "", "覚えておくと便利"));
    const ul = el("ul", "examples");
    for (const x of a.phrases) ul.appendChild(exampleRow(x));
    box.appendChild(ul);
  }
  if (withFollowups && a.followups && a.followups.length) {
    const row = el("div", "row-chips");
    for (const f of a.followups) row.appendChild(btn(f, "chip-btn", () => { $("akInput").value = f; askNow(); }));
    box.appendChild(row);
  }
  return box;
}

function askNow() {
  const q = $("akInput").value.trim();
  if (q.length < 2) { toast("質問を書いてください"); return; }
  busy($("akSend"), "考えています…", async () => {
    const j = await sendJSON("POST", "/api/learn/ask", { question: q });
    afterSummary(j.summary);
    $("akInput").value = "";
    const box = $("akList");
    const empty = box.querySelector(".empty");
    if (empty) empty.remove();
    box.prepend(askItem(j.entry));
  });
}
$("akSend").addEventListener("click", askNow);
$("akInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); askNow(); } });

// ---------------------------------------------------------------------------
// 📝 会話のふり返り
// ---------------------------------------------------------------------------
async function openDebrief() {
  let j;
  try { j = await getJSON("/api/learn/debriefs"); } catch (e) { toast(e.message); return; }
  $("dbPending").textContent = j.pending >= 3 ? `ふり返れる発言: ${j.pending} 回` : `ふり返れる発言: ${j.pending} 回(3 回以上話すと作れます)`;
  $("dbMake").disabled = j.pending < 3;
  const box = $("dbHistory");
  box.replaceChildren();
  if (!j.debriefs.length) box.appendChild(el("li", "empty", "まだありません。"));
  for (const d of j.debriefs) {
    const li = el("li");
    const main = el("div", "c-main");
    main.append(el("span", "muted small", `${dateLabel(d.ts)} ・ 発言 ${d.turns} 回 ・ 直し ${d.corrections.length} `), el("span", "", d.summary));
    li.append(main, btn("見る", "act", () => renderDebrief(d)));
    box.appendChild(li);
  }
}

$("dbMake").addEventListener("click", () => busy($("dbMake"), "ナビがふり返っています…", async () => {
  const j = await sendJSON("POST", "/api/learn/debrief", {});
  afterSummary(j.summary);
  renderDebrief(j.entry);
  openDebrief();
}));

function renderDebrief(d) {
  const box = $("dbResult");
  box.replaceChildren();
  box.appendChild(el("div", "verdict good", `${dateLabel(d.ts)} の会話(あなたの発言 ${d.turns} 回)` + (d.level && d.level !== "unknown" ? ` ・ 目安 ${d.level}` : "")));
  if (d.summary) box.appendChild(el("p", "", d.summary));
  if (d.strengths.length) {
    box.appendChild(el("h4", "", "よかったところ"));
    for (const s of d.strengths) box.appendChild(el("div", "good-point small", "👏 " + s));
  }
  if (d.corrections.length) {
    box.appendChild(el("h4", "", "直したいところ"));
    fixList(box, d.corrections, "review");
  }
  if (d.upgrades.length) {
    box.appendChild(el("h4", "", "あなたの文を、もっと自然に"));
    for (const u of d.upgrades) {
      const row = el("div", "fix small");
      row.append(el("span", "", u.original), " → ", el("span", "right", u.better), playBtn(u.better), el("span", "why", u.explanation),
        btn("カードに", "act", () => addCard({ kind: "fix", front: u.original, back: u.better, note: u.explanation, source: "review" })));
      box.appendChild(row);
    }
  }
  if (d.useful.length) {
    box.appendChild(el("h4", "", "この話題で使える表現"));
    const ul = el("ul", "examples");
    for (const x of d.useful) ul.appendChild(exampleRow(x, "review"));
    box.appendChild(ul);
  }
  if (d.next_goal) box.appendChild(el("div", "tip-box small", "🎯 次の目標: " + d.next_goal));
  const row = el("div", "row-chips");
  if (d.corrections.length) row.appendChild(btn("この間違いから問題を作る", "chip-btn primary-chip", () => { setAiMode("drill"); startAiDrill({ focus: "mistakes" }); }));
  row.appendChild(el("a", "chip-btn", "会話に戻る →"));
  row.lastChild.href = "index.html";
  box.appendChild(row);
  box.hidden = false;
  box.scrollIntoView({ block: "nearest" });
}
