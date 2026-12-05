/* 設定画面: プロフィール・しゃべり方・性格・ナビの声はサーバへ、読み上げの速さ・接続先はこのブラウザへ保存
 *
 * - 選択肢・文字数の上限・プリセットはサーバ (/api/profile/meta) から受け取る
 * - 保存は「変えた項目だけ」送る。版番号 (rev) が古ければ 409 → 上書きするか選ぶ
 * - 入力のたびに (少し待ってから) /api/profile/preview で性格の説明・指示の英文を更新する
 */
"use strict";

const SLIDERS = ["a", "b", "c", "volatility", "b_inner", "social"];
const C_KEYS = ["c1", "c2", "c3", "c4"];
const NAMES = ["name", "name_reading", "user_name", "user_nickname", "user_name_reading"];
const TEXTS = [...NAMES, "profile", "catchphrases", "speaking_notes", "likes", "dislikes",
  "topics_like", "topics_avoid", "user_about"];
const CHOICE_KEYS = ["formality", "talkative", "english_level", "relationship", "humor", "questions",
  "praise", "correction", "japanese", "user_goal", "user_level"];
const P_KEYS = [...SLIDERS, "c_weights", "subtype_mod", "notes"];

const TEMPLATES = {
  profile: "I'm a young Navi who lives in my operator's computer. I was born last spring. I love space, cats and rainy days, and I dream of visiting a real library someday.",
  speaking_notes: "よく相づちを打つ。ときどきダジャレを言う。相手の話を最後まで聞いてから返事をする。",
  notes: "負けず嫌いだけど素直。新しいことを知るとすぐ話したくなる。",
};

const S = {
  meta: null,
  saved: null,        // 最後に読み込んだ・保存した設定(サーバの形)
  snapshot: null,     // その時点のフォームの値(変更の判定用)
  rev: 0,
  learnedName: "",
  undoPreset: null,
  previewTimer: 0,
  readings: [],
  loaded: false,
};

// ---------------------------------------------------------------------------
// 値の表示
// ---------------------------------------------------------------------------
function band(v) { return v < 0.5 ? "低め" : v < 1.5 ? "ふつう" : "高め"; }

function showValues() {
  for (const k of SLIDERS) {
    const v = Number($(k).value);
    const word = k === "b_inner" ? (v >= 0.6 ? "内向き寄り" : v <= 0.4 ? "外向き寄り" : "半々")
      : k === "social" ? (v < 1.3 ? "ふつう" : v < 1.7 ? "やや敏感" : "とても敏感")
      : band(v);
    $(k + "_out").textContent = `${v.toFixed(1)} ・ ${word}`;
    $(k).setAttribute("aria-valuetext", `${v.toFixed(1)}、${word}`);
  }
  const ws = C_KEYS.map((k) => Number($(k).value));
  const sum = ws.reduce((a, b) => a + b, 0);
  C_KEYS.forEach((k, i) => {
    const pct = sum > 0 ? Math.round((ws[i] / sum) * 100) : 25;
    $(k + "_out").textContent = `${pct}%`;
    $(k).setAttribute("aria-valuetext", `${pct}%`);
  });
  $("abcHint").textContent = $("abc_enabled").checked
    ? "オン: 会話の内容で気持ちが動き、返事の調子が変わります。"
    : "オフ: 気持ちは動きません。下の性格は、ふだんの話し方としてだけ使われます。";
}

function updateCounters() {
  for (const node of document.querySelectorAll("[data-limit]")) {
    const max = Number(node.maxLength) || 0;
    if (!max) continue;
    let c = node.parentElement.querySelector(".counter");
    if (!c) { c = el("span", "counter muted small"); node.insertAdjacentElement("afterend", c); }
    const n = node.value.length;
    c.textContent = `${n} / ${max}`;
    c.classList.toggle("near", n > max * 0.9);
  }
}

// ---------------------------------------------------------------------------
// 聞き取りの辞書 [{word, heard, learned}] ⇔ 「Kyohei = Kelly, Kyo hey」の行
// ---------------------------------------------------------------------------
function vocabToText(vocab) {
  return (vocab || []).map((e) => e.heard && e.heard.length ? `${e.word} = ${e.heard.join(", ")}` : e.word).join("\n");
}

function parseVocab(text) {
  const out = new Map();
  for (const line of String(text || "").split("\n")) {
    const [w, h = ""] = line.includes("=") ? [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)] : [line, ""];
    const word = w.trim().replace(/\s+/g, " ");
    if (!word) continue;
    const key = word.toLowerCase();
    const cur = out.get(key) || { word, heard: [] };
    for (let x of h.split(",")) {
      x = x.trim().replace(/\s+/g, " ");
      if (x && x.toLowerCase() !== key && !cur.heard.some((y) => y.toLowerCase() === x.toLowerCase())) cur.heard.push(x);
    }
    out.set(key, cur);
  }
  return [...out.values()];
}

function renderVocab() {
  const entries = parseVocab($("vocab_text").value);
  const learned = new Set((S.saved ? S.saved.vocab : []).filter((e) => e.learned).map((e) => e.word.toLowerCase()));
  $("vocabCount").textContent = entries.length ? `${entries.length} 語(聞き間違い ${entries.reduce((n, e) => n + e.heard.length, 0)} 件)` : "まだ登録がありません";
  const list = $("vocabList");
  list.replaceChildren();
  for (const e of entries.slice(0, 80)) {
    const li = el("li");
    li.appendChild(el("strong", "", e.word));
    if (e.heard.length) li.appendChild(el("span", "muted", " ← " + e.heard.join(", ")));
    if (learned.has(e.word.toLowerCase())) li.appendChild(el("span", "tag", "自動"));
    list.appendChild(li);
  }
}

function tidyVocab() {
  const entries = parseVocab($("vocab_text").value).sort((a, b) => a.word.localeCompare(b.word));
  $("vocab_text").value = entries.map((e) => e.heard.length ? `${e.word} = ${e.heard.join(", ")}` : e.word).join("\n");
  onInput();
}

// ---------------------------------------------------------------------------
// 入力チェック(注意の表示だけ。保存は止めない)
// ---------------------------------------------------------------------------
const NON_ASCII = /[^\u0000-˿]/;

function checkNames() {
  const un = $("user_name").value.trim(), nn = $("name").value.trim();
  const uw = $("user_name_warn"), nw = $("name_warn");
  uw.hidden = !NON_ASCII.test(un);
  uw.textContent = "英会話なので、ローマ字(英字)で書くのがおすすめです。例: Kyohei";
  const same = un && nn && un.toLowerCase() === nn.toLowerCase();
  nw.hidden = !(NON_ASCII.test(nn) || same);
  nw.textContent = same ? "あなたの名前と同じです。会話でどちらのことか分かりにくくなります。"
    : "英語の会話で呼びやすいよう、英字の名前がおすすめです。";
}

function renderCatchphrases() {
  const max = S.meta ? S.meta.max_catchphrases : 8;
  const items = [];
  for (const x of $("catchphrases").value.split(/[,、\n]/)) {
    const t = x.trim();
    if (t && !items.some((y) => y.toLowerCase() === t.toLowerCase())) items.push(t);
  }
  const box = $("catchChips");
  box.replaceChildren();
  items.forEach((t, i) => { const li = el("li", i >= max ? "over" : "", t); box.appendChild(li); });
  if (items.length > max) box.appendChild(el("li", "warn-text", `${max} 個を超えた分は保存されません`));
}

function renderChoiceNote() {
  const notes = [];
  if ($("japanese").value !== "never") notes.push("日本語の部分は、英語の声で読み上げると不自然になることがあります。");
  if ($("correction").value === "explicit") notes.push("返事の最後に、ひとこと英語のアドバイスが付きます。");
  if ($("correction").value === "off") notes.push("返事の中では直しません(添削は会話画面の振り返りで見られます)。");
  $("choiceNote").textContent = notes.join(" ");
}

// ---------------------------------------------------------------------------
// フォーム ⇔ 設定
// ---------------------------------------------------------------------------
function buildSelects() {
  for (const sel of document.querySelectorAll("select[data-choice]")) {
    const opts = S.meta.choices[sel.dataset.choice] || [];
    sel.replaceChildren(...opts.map((o) => { const e = el("option", "", o.label); e.value = o.value; return e; }));
  }
  for (const node of document.querySelectorAll("[data-limit]")) {
    const key = node.id === "vocab_text" ? "vocab_text" : node.id;
    if (S.meta.limits[key]) node.maxLength = S.meta.limits[key];
  }
}

function fill(p) {
  for (const k of TEXTS) $(k).value = p[k] || "";
  $("vocab_text").value = vocabToText(p.vocab);
  for (const k of CHOICE_KEYS) $(k).value = p[k];
  $("abc_enabled").checked = !!p.abc_enabled;
  fillPersonality(p.personality);
  fillVoice(p.voice);
  refreshAll();
}

function fillPersonality(q) {
  for (const k of SLIDERS) if (q[k] !== undefined) $(k).value = q[k];
  if (q.c_weights) C_KEYS.forEach((k, i) => { $(k).value = q.c_weights[i]; });
  if (q.subtype_mod !== undefined) $("subtype_mod").checked = !!q.subtype_mod;
  if (q.notes !== undefined) $("notes").value = q.notes || "";
}

function collect() {
  const out = {};
  for (const k of TEXTS) out[k] = $(k).value;
  out.vocab_text = $("vocab_text").value;
  for (const k of CHOICE_KEYS) out[k] = $(k).value;
  out.abc_enabled = $("abc_enabled").checked;
  const q = {};
  for (const k of SLIDERS) q[k] = Number($(k).value);
  q.c_weights = C_KEYS.map((k) => Number($(k).value));
  if (q.c_weights.every((x) => x === 0)) q.c_weights = [0.25, 0.25, 0.25, 0.25];
  q.subtype_mod = $("subtype_mod").checked;
  q.notes = $("notes").value;
  out.personality = q;
  out.voice = collectVoice();
  return out;
}

/** 読み込んだときから変わった項目のキー */
function changedKeys() {
  if (!S.snapshot) return [];
  const now = collect(), old = S.snapshot, keys = [];
  for (const k of [...TEXTS, ...CHOICE_KEYS, "abc_enabled"]) if (now[k] !== old[k]) keys.push(k);
  if (now.vocab_text.trim() !== old.vocab_text.trim()) keys.push("vocab");
  for (const k of P_KEYS) {
    if (JSON.stringify(now.personality[k]) !== JSON.stringify(old.personality[k])) keys.push(k);
  }
  if (voiceKey(now.voice) !== voiceKey(old.voice)) keys.push("voice");
  return keys;
}

/** 保存で送る中身: 変えた項目だけ(聞き取りの辞書も、変えたときだけ) */
function patch(keys) {
  const now = collect(), out = {};
  for (const k of keys) {
    if (k === "vocab") out.vocab_text = now.vocab_text;
    else if (P_KEYS.includes(k)) (out.personality = out.personality || {})[k] = now.personality[k];
    else out[k] = now[k];
  }
  return out;
}

function markChanged() {
  const keys = changedKeys();
  for (const node of document.querySelectorAll("[data-key]")) {
    node.classList.toggle("changed", keys.includes(node.dataset.key)
      || (node.dataset.key === "c_weights" && keys.includes("c_weights")));
  }
  const n = keys.length;
  $("saveState").textContent = n ? `未保存の変更 ${n} 項目` : (S.loaded ? "保存済み" : "");
  $("saveBtn").disabled = !S.loaded || !n;
  $("revertBtn").disabled = !n;
  return n;
}

const isDirty = () => S.loaded && changedKeys().length > 0;

function refreshAll() {
  showValues();
  showVoiceValues();
  renderVoiceNow();
  updateCounters();
  renderVocab();
  renderCatchphrases();
  renderChoiceNote();
  checkNames();
  markChanged();
  schedulePreview();
}

function onInput() { refreshAll(); }

function applyLoaded(j) {
  S.saved = j.profile;
  S.rev = j.rev;
  S.readings = j.readings || [];
  fill(j.profile);
  S.snapshot = collect();
  S.learnedName = j.learned_name || "";
  $("nameHint").textContent = j.learned_name ? `会話で付けた名前: ${j.learned_name}` : "";
  const btn = $("useLearnedName");
  btn.hidden = !j.learned_name || j.learned_name === j.profile.name;
  btn.textContent = `「${j.learned_name}」を名前欄に入れる`;
  $("whoName").textContent = j.effective_name ? `— ${j.effective_name}` : "";
  document.title = `${j.effective_name || "ナビ"} の設定`;
  $("outside").hidden = true;
  markChanged();
}

async function load() {
  const j = await getJSON("/api/profile");
  applyLoaded(j);
  S.loaded = true;
  $("formSet").disabled = false;
  $("loading").hidden = true;
  markChanged();
  loadHistory();
}

// ---------------------------------------------------------------------------
// 保存
// ---------------------------------------------------------------------------
async function save(force = false) {
  const keys = changedKeys();
  const resetInner = $("reset_inner").checked;
  if (!keys.length && !resetInner) { toast("変更はありません"); return; }
  const body = patch(keys);
  if (!force) body.expected_rev = S.rev;
  if (resetInner) body.reset_inner = true;
  $("saveBtn").disabled = true;
  try {
    const r = await fetch(api("/api/profile"), {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    if (r.status === 409) {
      S.conflict = j;
      $("conflictWhat").textContent = `あちらの版: ${j.rev} / この画面: ${S.rev}`;
      $("conflictDlg").showModal();
      return;
    }
    if (!r.ok) throw new Error(j.detail || r.statusText);
    applyLoaded(j);
    $("reset_inner").checked = false;
    $("bigChange").hidden = true;
    toast(`保存しました。${j.summary ? "(" + j.summary + ")" : ""}${j.inner_reset ? " 気持ちも新しい性格の状態に戻しました。" : ""}次の返事から反映されます。`, 5000);
    loadHistory();
  } catch (err) {
    toast("保存に失敗しました: " + (err instanceof TypeError ? "サーバに接続できません" : err.message), 5000);
  } finally {
    markChanged();
  }
}

$("conflictReload").addEventListener("click", () => {
  $("conflictDlg").close();
  if (S.conflict && S.conflict.profile) applyLoaded(S.conflict);
  toast("最新の設定を読み込みました");
});
$("conflictOverwrite").addEventListener("click", () => { $("conflictDlg").close(); save(true); });

// ---------------------------------------------------------------------------
// 確認: 性格の説明・指示の英文・試しに話す
// ---------------------------------------------------------------------------
function schedulePreview() {
  if (!S.loaded) return;
  clearTimeout(S.previewTimer);
  S.previewTimer = setTimeout(preview, 350);
}

async function preview() {
  try {
    const j = await sendJSON("POST", "/api/profile/preview", collect());
    $("describeJa").textContent = j.describe_ja;
    $("promptText").textContent = j.prompt;
    $("promptChars").textContent = `(${j.chars} 文字)`;
    $("promptWarn").hidden = !j.warn;
    $("bigChange").hidden = !(j.change_size >= 1.0) || $("reset_inner").checked;
    highlightPreset(j.preset);
  } catch { /* 接続が切れているときは何もしない */ }
}

$("sampleBtn").addEventListener("click", async () => {
  const b = $("sampleBtn");
  b.disabled = true;
  b.textContent = "考えています…";
  try {
    const j = await sendJSON("POST", "/api/profile/sample", collect());
    $("sampleText").textContent = j.text;
    $("sampleBox").hidden = false;
    sayWith(j.text);
  } catch (e) {
    toast("試せませんでした: " + e.message, 5000);
  } finally {
    b.disabled = false;
    b.textContent = "この設定で話してみる";
  }
});
$("sampleSay").addEventListener("click", () => sayWith($("sampleText").textContent));

/** 画面の読み方と声の設定(保存前でも)で読み上げる */
function sayWith(text) {
  speakAs(text, collectVoice());
}

for (const b of document.querySelectorAll("[data-say]")) {
  b.addEventListener("click", () => {
    const nv = collect();
    sayWith(b.dataset.say === "user" ? `Hi ${nv.user_nickname || nv.user_name || "there"}! How are you?`
      : `Hi! I'm ${nv.name || S.learnedName || "Navi"}.`);
  });
}

// ---------------------------------------------------------------------------
// プリセット
// ---------------------------------------------------------------------------
function setupPresets() {
  const box = $("presets");
  box.replaceChildren();
  for (const pr of S.meta.presets) {
    const b = el("button", "chip-btn", pr.label);
    b.type = "button";
    b.dataset.id = pr.id;
    b.title = pr.desc;
    b.addEventListener("mouseenter", () => { $("presetDesc").textContent = `${pr.label}: ${pr.desc}`; });
    b.addEventListener("focus", () => { $("presetDesc").textContent = `${pr.label}: ${pr.desc}`; });
    b.addEventListener("click", () => applyPreset(pr));
    box.appendChild(b);
  }
}

function applyPreset(pr) {
  S.undoPreset = collect();
  fillPersonality(pr.p);
  for (const [k, v] of Object.entries(pr.s || {})) if ($(k)) $(k).value = v;
  $("undoPreset").hidden = false;
  refreshAll();
  $("presetDesc").textContent = `${pr.label}: ${pr.desc}`;
  toast(`「${pr.label}」を当てはめました。保存すると反映されます。`);
}

function highlightPreset(id) {
  for (const b of $("presets").children) b.classList.toggle("on", b.dataset.id === id);
  const pr = S.meta.presets.find((x) => x.id === id);
  if (pr && !$("presetDesc").textContent) $("presetDesc").textContent = `${pr.label}: ${pr.desc}`;
}

$("undoPreset").addEventListener("click", () => {
  if (!S.undoPreset) return;
  const keep = S.undoPreset;
  for (const k of CHOICE_KEYS) $(k).value = keep[k];
  fillPersonality(keep.personality);
  S.undoPreset = null;
  $("undoPreset").hidden = true;
  refreshAll();
});

$("randomP").addEventListener("click", () => {
  S.undoPreset = collect();
  const r = (lo, hi) => Math.round((lo + Math.random() * (hi - lo)) * 10) / 10;
  const ws = [0, 0, 0, 0].map(() => 0.1 + Math.random() * 0.9);
  const s = ws.reduce((a, b) => a + b, 0);
  fillPersonality({ a: r(0.5, 1.8), b: r(0.3, 1.6), b_inner: r(0.2, 0.8), c: r(0.5, 1.6),
    volatility: r(0.3, 1.4), social: r(1.0, 1.6), c_weights: ws.map((w) => Math.round((w / s) * 10) / 10) });
  $("undoPreset").hidden = false;
  refreshAll();
  toast("おまかせで性格を決めました。気に入らなければもう一度押すか、元に戻せます。");
});

$("defaultP").addEventListener("click", () => {
  S.undoPreset = collect();
  fillPersonality(S.meta.defaults.personality);
  $("undoPreset").hidden = false;
  refreshAll();
});

// ---------------------------------------------------------------------------
// その他の操作
// ---------------------------------------------------------------------------
for (const b of document.querySelectorAll("[data-template]")) {
  b.addEventListener("click", () => {
    const t = $(b.dataset.template);
    if (t.value.trim()) { toast("空欄のときだけ例を入れます"); return; }
    t.value = TEMPLATES[b.dataset.template];
    onInput();
    t.focus();
  });
}

$("useLearnedName").addEventListener("click", () => { $("name").value = S.learnedName; onInput(); });
$("vocabTidy").addEventListener("click", tidyVocab);
$("revertBtn").addEventListener("click", () => {
  if (S.saved) { fill(S.saved); $("undoPreset").hidden = true; toast("変更を取り消しました"); }
});
$("reset_inner").addEventListener("change", () => { $("bigChange").hidden = true; markChanged(); });

$("profileForm").addEventListener("input", onInput);
$("profileForm").addEventListener("change", onInput);
$("profileForm").addEventListener("submit", (e) => { e.preventDefault(); save(); });
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    if (S.loaded) save();
  }
});
window.addEventListener("beforeunload", (e) => { if (isDirty()) { e.preventDefault(); e.returnValue = ""; } });

// ---------------------------------------------------------------------------
// 履歴・書き出し・読み込み・初期化
// ---------------------------------------------------------------------------
async function loadHistory() {
  const box = $("historyList");
  try {
    const j = await getJSON("/api/profile/history");
    box.replaceChildren();
    if (!j.items.length) { box.appendChild(el("li", "empty", "まだ履歴はありません。保存すると残ります。")); return; }
    for (const it of j.items) {
      const li = el("li");
      const when = it.ts ? new Date(it.ts * 1000).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
      li.appendChild(el("span", "muted small", when));
      li.appendChild(el("span", "h-sum", it.summary || "-"));
      if (it.rev === j.current_rev) li.appendChild(el("span", "tag", "いま"));
      else {
        const b = el("button", "chip-btn", "この設定に戻す");
        b.type = "button";
        b.addEventListener("click", () => restore(it.rev));
        li.appendChild(b);
      }
      box.appendChild(li);
    }
  } catch { box.replaceChildren(el("li", "empty", "履歴を読み込めませんでした")); }
}

async function restore(rev) {
  if (isDirty() && !confirm("保存していない変更は捨てられます。戻しますか?")) return;
  try {
    const j = await sendJSON("POST", "/api/profile/restore", { rev });
    applyLoaded(j);
    toast(`戻しました(${j.summary || "変更なし"})`);
    loadHistory();
  } catch (e) { toast("戻せませんでした: " + e.message); }
}

$("exportBtn").addEventListener("click", async () => {
  try {
    const r = await fetch(api("/api/profile/export"));
    if (!r.ok) throw new Error(r.statusText);
    const blob = await r.blob();
    const a = el("a");
    a.href = URL.createObjectURL(blob);
    a.download = `navi-profile-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  } catch (e) { toast("書き出せませんでした: " + e.message); }
});

$("importBtn").addEventListener("click", () => $("importFile").click());
$("importFile").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  try {
    if (f.size > 200000) throw new Error("ファイルが大きすぎます");
    let data;
    try { data = JSON.parse(await f.text()); } catch { throw new Error("JSON として読めません"); }
    const j = await sendJSON("POST", "/api/profile/import", data);
    fill(j.profile);
    toast("読み込みました。内容を確かめてから「保存する」を押してください。", 5000);
  } catch (err) { toast("読み込めませんでした: " + err.message, 5000); }
});

$("resetBtn").addEventListener("click", async () => {
  if (!confirm("プロフィール・しゃべり方・性格を初期値に戻します。あなたの名前と聞き取りの辞書は残ります。履歴からいつでも元に戻せます。よろしいですか?")) return;
  try {
    const j = await sendJSON("POST", "/api/profile/reset", {});
    applyLoaded(j);
    toast("初期値に戻しました");
    loadHistory();
  } catch (e) { toast("戻せませんでした: " + e.message); }
});

// ---------------------------------------------------------------------------
// 別の画面・ナビによる変更を知る
// ---------------------------------------------------------------------------
function listenOutside() {
  const es = new EventSource(api("/api/events"));
  es.onmessage = async (m) => {
    let ev;
    try { ev = JSON.parse(m.data); } catch { return; }
    if (ev.type === "voice_download") { onVoiceDownload(ev); return; }
    if (ev.type === "navi_switched") {                 // ナビが変わると、この下の設定はすべて別のナビのもの
      if (!isDirty()) { location.reload(); return; }
      $("outsideText").textContent = `ナビが「${ev.name}」に切り替わりました。読み込み直すと、そのナビの設定になります。`;
      $("outside").hidden = false;
      return;
    }
    if (ev.type !== "profile" || ev.rev === undefined || ev.rev === S.rev) return;
    if (!isDirty()) {
      try { applyLoaded(await getJSON("/api/profile")); } catch { return; }
      loadHistory();
      if (ev.reason === "learned") toast(ev.summary || "ナビが聞き取りの辞書を更新しました");
      else toast("別の画面で設定が更新されたので、読み込み直しました");
    } else {
      $("outsideText").textContent = ev.reason === "learned"
        ? `${ev.summary || "ナビが聞き取りの辞書を更新しました"}。保存すると、変更していない項目はそのまま残ります。`
        : "別の画面で設定が更新されました。";
      $("outside").hidden = false;
    }
  };
}
$("outsideReload").addEventListener("click", async () => {
  if (isDirty() && !confirm("この画面の変更は捨てられます。読み込み直しますか?")) return;
  try { applyLoaded(await getJSON("/api/profile")); loadHistory(); } catch (e) { toast(e.message); }
});

// ---------------------------------------------------------------------------
// 声: ナビの声(プロフィールに保存)と、このブラウザでの読み上げ
// ---------------------------------------------------------------------------
const ENGINE_LABEL = { kokoro: "Kokoro", vctk: "Piper・VCTK", l2arctic: "Piper・L2-ARCTIC", hfc_female: "Piper", hfc_male: "Piper", browser: "ブラウザ" };
const GRADE = { "A": 10, "A-": 9, "B-": 7, "C+": 6, "C": 5, "C-": 4, "D+": 3, "D": 2, "D-": 1, "F+": 0 };
const BROWSER_VOICE = { id: "browser", pack: "browser", name: "ブラウザの声", gender: "", accent: "",
  desc: "この端末の読み上げの声(これまでの声)。端末ごとに声が違い、PC では作りません。", traits: null };
const V = { cat: null, byId: new Map(), shown: 30, med: {}, wpm: [0, 0], wer: [0, 0], polling: 0 };

function voiceById(id) { return id === "browser" ? BROWSER_VOICE : V.byId.get(id) || null; }
function packReady(pack) {
  if (pack === "browser") return true;
  const st = V.cat && V.cat.status;
  return !!(st && st.available && st.packs[pack] && st.packs[pack].downloaded);
}
function packInfo(pack) { return V.cat ? V.cat.packs.find((p) => p.id === pack) : null; }
function fmtMB(n) { return n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.round(n / 1e6)} MB`; }
const fmtSigned = (x, unit = "") => (x > 0 ? "+" : "") + (Number.isInteger(x) ? x : x.toFixed(1)) + unit;

function fillVoice(v) {
  const d = (S.meta && S.meta.defaults.voice) || {};
  v = { ...d, ...(v || {}) };
  $("voice_id").value = v.id || "browser";
  $("voiceMixRatio").value = v.mix_ratio;
  $("voicePitch").value = v.pitch;
  $("voiceBright").value = v.bright;
  $("voiceExpr").value = v.expr;
  $("voiceMood").checked = !!v.mood;
  fillMixOptions(v.mix || "");
}

function collectVoice() {
  const id = $("voice_id").value || "browser";
  const mix = id.startsWith("kokoro:") && $("voiceMix").value !== id ? $("voiceMix").value : "";
  return { id, mix, mix_ratio: Number($("voiceMixRatio").value), pitch: Number($("voicePitch").value),
    bright: Number($("voiceBright").value), expr: Number($("voiceExpr").value), mood: $("voiceMood").checked };
}

/** 比べるときは、効かない値をそろえる(混ぜる声がなければ割合は関係ない など) */
function voiceKey(v) {
  const x = { ...v };
  if (!x.mix) x.mix_ratio = null;
  if (!String(x.id).startsWith("piper:")) x.expr = null;
  return JSON.stringify(x);
}

function fillMixOptions(keep) {
  const sel = $("voiceMix");
  const cur = keep !== undefined ? keep : sel.value;
  const id = $("voice_id").value;
  sel.replaceChildren(el("option", "", "混ぜない"));
  sel.firstElementChild.value = "";
  if (V.cat) {
    for (const v of V.cat.voices.filter((x) => x.pack === "kokoro" && x.id !== id)) {
      const o = el("option", "", `${v.name}(${v.desc.split("・").slice(0, 2).join("・")})`);
      o.value = v.id;
      sel.appendChild(o);
    }
  } else if (cur) {
    const o = el("option", "", cur);
    o.value = cur;
    sel.appendChild(o);
  }
  sel.value = cur && cur !== id ? cur : "";
}

function showVoiceValues() {
  const p = Number($("voicePitch").value), b = Number($("voiceBright").value), e = Number($("voiceExpr").value);
  $("voicePitch_out").textContent = p ? `${fmtSigned(p)} 半音` : "そのまま";
  $("voiceBright_out").textContent = b ? fmtSigned(b) : "そのまま";
  $("voiceExpr_out").textContent = e === 1 ? "そのまま" : `${e.toFixed(1)} 倍`;
  $("voiceMixRatio_out").textContent = `${Math.round(Number($("voiceMixRatio").value) * 100)}%`;
  const id = $("voice_id").value;
  $("mixBox").hidden = !id.startsWith("kokoro:");
  $("mixRatioBox").hidden = !$("voiceMix").value;
  $("exprBox").hidden = !id.startsWith("piper:");
}

function renderVoiceNow() {
  const v = collectVoice();
  const info = voiceById(v.id);
  const mix = v.mix ? voiceById(v.mix) : null;
  $("voiceNowName").textContent = info ? (info.pack === "browser" ? info.name : `${info.name}(${ENGINE_LABEL[info.pack]})`)
    + (mix ? ` + ${mix.name} ${Math.round(v.mix_ratio * 100)}%` : "") : v.id;
  const adj = [v.pitch && `高さ ${fmtSigned(v.pitch)}`, v.bright && `明るさ ${fmtSigned(v.bright)}`,
    v.id.startsWith("piper:") && v.expr !== 1 && `抑揚 ${v.expr.toFixed(1)}`, v.mood && "気持ちで変わる"].filter(Boolean);
  $("voiceNowDesc").textContent = [info && info.pack !== "browser" ? info.desc : "", adj.join("・")].filter(Boolean).join(" ・ ");
  const warn = $("voiceWarn");
  let msg = "";
  if (v.id !== "browser" && V.cat) {
    if (!V.cat.status.available) msg = `この PC では声を作れません: ${V.cat.status.reason}。会話ではブラウザの声で読みます。`;
    else {
      const need = [...new Set([info, mix].filter(Boolean).map((x) => x.pack))].filter((p) => !packReady(p));
      if (need.length) {
        const st = V.cat.status.packs[need[0]] || {};
        msg = st.state === "downloading"
          ? `「${packInfo(need[0]).label}」をダウンロードしています… ${Math.round((100 * (st.done || 0)) / (st.total || 1))}%`
          : `この声を使うには「${packInfo(need[0]).label}」(${fmtMB(packInfo(need[0]).size)})のダウンロードが必要です。下の「声のモデル」からダウンロードできます。それまでは会話でブラウザの声を使います。`;
      }
    }
  }
  warn.textContent = msg;
  warn.hidden = !msg;
  for (const li of $("voiceList").children) {
    const on = li.dataset.id === v.id;
    li.classList.toggle("on", on);
    const b = li.querySelector(".v-pick");
    if (b) { b.textContent = on ? "選択中" : "選ぶ"; b.setAttribute("aria-pressed", String(on)); }
  }
}

function quantile(xs, q) {
  const s = xs.filter((x) => typeof x === "number").sort((a, b) => a - b);
  return s.length ? s[Math.min(s.length - 1, Math.max(0, Math.round(q * (s.length - 1))))] : 0;
}

/** 測った値から、声の一覧に出す短い印を作る(高さは同じ性別の声の中で比べる) */
function traitTags(v) {
  const t = v.traits;
  if (!t) return [];
  const out = [];
  const med = V.med[v.gender];
  if (t.f0 && med) out.push([t.f0 > med * 1.08 ? "高めの声" : t.f0 < med * 0.92 ? "低めの声" : "ふつうの高さ", ""]);
  if (t.wpm) {
    if (t.wpm <= V.wpm[0]) out.push(["ゆっくり", ""]);
    else if (t.wpm >= V.wpm[1]) out.push(["速め", ""]);
  }
  if (typeof t.wer === "number") {
    if (t.wer <= V.wer[0]) out.push(["聞き取りやすい", "good"]);
    else if (t.wer >= V.wer[1]) out.push(["聞き取りにくめ", ""]);
  }
  return out;
}

function traitTitle(v) {
  const t = v.traits;
  if (!t) return "";
  return [t.f0 && `声の高さ ${t.f0} Hz`, t.wpm && `話す速さ ${t.wpm} 語/分`, t.bright && `明るさ ${t.bright} Hz`,
    typeof t.wer === "number" && `Whisper の聞き取り誤り ${t.wer}%`].filter(Boolean).join(" ・ ");
}

function filteredVoices() {
  if (!V.cat) return [];
  const eng = $("vfEngine").value, g = $("vfGender").value, acc = $("vfAccent").value;
  const group = V.cat.accents.find((a) => a.id === acc);
  let list = V.cat.voices.filter((v) => (!eng || (eng === "kokoro" ? v.pack === "kokoro" : v.pack !== "kokoro"))
    && (!g || v.gender === g) && (!group || group.members.includes(v.accent)));
  const t = (v, k) => (v.traits && typeof v.traits[k] === "number" ? v.traits[k] : null);
  const by = {
    rec: (v) => -((v.pack === "kokoro" ? GRADE[v.grade] ?? 5 : 6) - (t(v, "wer") ?? 8) * 0.4),
    clear: (v) => t(v, "wer") ?? 999,
    high: (v) => -(t(v, "f0") ?? 0),
    low: (v) => t(v, "f0") ?? 999,
    slow: (v) => t(v, "wpm") ?? 999,
    fast: (v) => -(t(v, "wpm") ?? 0),
  }[$("vfSort").value] || (() => 0);
  list = list.map((v, i) => [by(v), i, v]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((x) => x[2]);
  if (!eng && !g && !acc) list.unshift(BROWSER_VOICE);
  return list;
}

function voiceItem(v) {
  const li = el("li", "voice-item");
  li.dataset.id = v.id;
  const play = el("button", "v-play", "▶");
  play.type = "button";
  play.title = "声そのもの(調整なし)で聞く";
  play.setAttribute("aria-label", `${v.name} を聞く`);
  play.addEventListener("click", () => previewVoice(v, li));
  const main = el("div", "v-main");
  const head = el("div");
  head.append(el("span", "v-name", v.name), el("span", "v-eng", ENGINE_LABEL[v.pack] || ""));
  main.append(head, el("div", "v-desc", v.desc));
  const tags = el("div", "v-tags");
  for (const [text, cls] of traitTags(v)) tags.appendChild(el("span", "vtag " + cls, text));
  if (v.pack !== "browser" && !packReady(v.pack)) tags.appendChild(el("span", "vtag dl", "要ダウンロード"));
  if (tags.children.length) main.appendChild(tags);
  main.title = traitTitle(v);
  const pick = el("button", "v-pick", "選ぶ");
  pick.type = "button";
  pick.addEventListener("click", () => pickVoice(v.id, true));
  li.append(play, main, pick);
  return li;
}

function renderVoiceList() {
  const list = filteredVoices();
  const box = $("voiceList");
  box.replaceChildren(...list.slice(0, V.shown).map(voiceItem));
  if (!list.length) box.appendChild(el("li", "empty", "当てはまる声がありません。絞り込みを変えてください。"));
  const n = list.filter((v) => v.pack !== "browser").length;
  $("voiceCount").textContent = V.cat ? `${n} 声${n > V.shown ? `(${V.shown} 件まで表示)` : ""}。▶ で声そのものを聞けます。名前にマウスを当てると、測った値が出ます。` : "";
  $("voiceMore").hidden = list.length <= V.shown;
  renderVoiceNow();
}

function renderPacks() {
  const box = $("packList");
  if (!V.cat) return;
  const st = V.cat.status;
  box.replaceChildren();
  for (const p of V.cat.packs) {
    const s = st.packs[p.id] || {};
    const li = el("li");
    const head = el("div", "pack-head");
    head.append(el("strong", "", p.label), el("span", "muted small", `${p.count} 声 ・ ${fmtMB(p.size)} ・ ${p.license}`));
    if (s.downloaded) head.appendChild(el("span", "pack-state", "✓ ダウンロード済み"));
    else if (s.state === "downloading") head.appendChild(el("span", "pack-state muted", `ダウンロード中 ${Math.round((100 * (s.done || 0)) / (s.total || p.size))}%`));
    else if (st.available) {
      const b = el("button", "chip-btn", s.state === "error" ? "もう一度ダウンロード" : "ダウンロード");
      b.type = "button";
      b.addEventListener("click", () => startDownload(p.id));
      head.appendChild(b);
    }
    li.appendChild(head);
    if (s.state === "downloading") {
      const bar = el("div", "dl-bar");
      const fill = el("span");
      fill.style.width = `${Math.round((100 * (s.done || 0)) / (s.total || p.size))}%`;
      bar.appendChild(fill);
      li.appendChild(bar);
    }
    if (s.state === "error") li.appendChild(el("div", "warn-text small", `ダウンロードできませんでした: ${s.error || ""}`));
    li.appendChild(el("div", "pack-desc", p.desc));
    const credit = el("div", "pack-desc");
    credit.append(`${p.credit} ・ `);
    const a = el("a", "", p.license);
    a.href = p.license_url;
    a.target = "_blank";
    a.rel = "noopener";
    credit.appendChild(a);
    if (p.note) credit.append(` ・ ${p.note}`);
    li.appendChild(credit);
    box.appendChild(li);
  }
  $("voiceEngineNote").textContent = st.available
    ? "モデルは Hugging Face からこの PC にダウンロードします(版は固定)。声はこの PC で作り、外には送りません。"
    : `この PC では声を作れません: ${st.reason}`;
}

async function loadVoiceCatalog() {
  try {
    V.cat = await getJSON("/api/voices");
  } catch (e) {
    $("packList").replaceChildren(el("li", "empty", "声の一覧を読み込めませんでした: " + e.message));
    return;
  }
  V.byId = new Map(V.cat.voices.map((v) => [v.id, v]));
  const tr = V.cat.voices.map((v) => v.traits).filter(Boolean);
  for (const g of ["F", "M"]) V.med[g] = quantile(V.cat.voices.filter((v) => v.gender === g && v.traits).map((v) => v.traits.f0), 0.5);
  V.wpm = [quantile(tr.map((t) => t.wpm), 0.2), quantile(tr.map((t) => t.wpm), 0.8)];
  // 聞き取りやすさは 8 文(約 65 語)で測った値なので、1 声ずつの差は ±3% ほどぶれる。
  // 順位ではなく、はっきりした所だけ印を付ける(2 語以下 / 15% 以上)。docs/navi_voice.md
  V.wer = [3.5, 15];
  const acc = $("vfAccent");
  acc.replaceChildren(el("option", "", "どの地域の英語でも"));
  acc.firstElementChild.value = "";
  for (const a of V.cat.accents) {
    const n = V.cat.voices.filter((v) => a.members.includes(v.accent)).length;
    if (!n) continue;
    const o = el("option", "", `${a.label}(${n})`);
    o.value = a.id;
    acc.appendChild(o);
  }
  fillMixOptions();
  renderPacks();
  renderVoiceList();
  showVoiceValues();
  if (Object.values(V.cat.status.packs).some((s) => s.state === "downloading")) pollDownloads();
}

async function refreshVoiceStatus() {
  try { V.cat.status = await getJSON("/api/voices/status"); } catch { return; }
  renderPacks();
  renderVoiceList();
}

function pollDownloads() {
  clearTimeout(V.polling);
  V.polling = setTimeout(async () => {
    await refreshVoiceStatus();
    const active = Object.values(V.cat.status.packs).some((s) => s.state === "downloading");
    if (active) pollDownloads();
  }, 1500);
}

async function startDownload(pack) {
  const p = packInfo(pack);
  if (!p) return;
  const lic = p.note ? `\n${p.license}: ${p.note}` : "";
  if (!confirm(`「${p.label}」(${fmtMB(p.size)})を Hugging Face からこの PC にダウンロードします。${lic}\nよろしいですか?`)) return false;
  try {
    const st = await sendJSON("POST", "/api/voices/download", { pack });
    V.cat.status.packs[pack] = { ...(V.cat.status.packs[pack] || {}), ...st, downloaded: st.state === "done" };
    toast(st.state === "done" ? "ダウンロード済みです" : `「${p.label}」のダウンロードを始めました。終わるまで少し待ってください。`);
    renderPacks();
    renderVoiceNow();
    pollDownloads();
    return true;
  } catch (e) {
    toast("ダウンロードを始められませんでした: " + e.message, 5000);
    return false;
  }
}

function onVoiceDownload(ev) {
  if (!V.cat) return;
  const was = V.cat.status.packs[ev.pack] || {};
  V.cat.status.packs[ev.pack] = { ...was, ...ev, downloaded: ev.state === "done" };
  if (ev.state === "done" && !was.downloaded) {
    toast(`「${packInfo(ev.pack).label}」のダウンロードが終わりました`);
    renderVoiceList();
  }
  if (ev.state === "error" && was.state !== "error") toast(`ダウンロードできませんでした: ${ev.error}`, 6000);
  renderPacks();
  renderVoiceNow();
}

function sampleLine() {
  const nv = collect();
  return `Hi, I'm ${nv.name || S.learnedName || "Navi"}! It's really nice to talk with you. What did you do today?`;
}

function clearPlaying() { for (const li of $("voiceList").querySelectorAll(".playing")) li.classList.remove("playing"); }

/** 一覧の ▶: 声そのもの(調整なし)で聞く */
async function previewVoice(v, li) {
  if (v.pack === "browser") { clearPlaying(); speakBrowser(sampleLine()); return; }
  if (!V.cat.status.available) { toast(`この PC では声を作れません: ${V.cat.status.reason}`, 5000); return; }
  if (!packReady(v.pack)) {
    const st = V.cat.status.packs[v.pack] || {};
    if (st.state === "downloading") { toast("ダウンロード中です。終わると聞けます。"); return; }
    await startDownload(v.pack);
    return;
  }
  clearPlaying();
  li.classList.add("playing");
  try {
    setReadings();
    await tts.preview(sampleLine(), { id: v.id, mix: "", mix_ratio: 0.3, pitch: 0, bright: 0, expr: 1, mood: false });
  } catch (e) {
    li.classList.remove("playing");
    toast("声を作れませんでした: " + e.message, 5000);
  }
}

function pickVoice(id, play) {
  $("voice_id").value = id;
  if ($("voiceMix").value === id) $("voiceMix").value = "";
  fillMixOptions();
  onInput();
  showVoiceValues();
  const info = voiceById(id);
  if (play && info && (info.pack === "browser" || packReady(info.pack))) speakAs(sampleLine(), collectVoice());
}

function speakBrowser(text) {
  const was = tts.enabled;
  tts.enabled = true;
  tts.cancel();
  tts.say(text);
  tts.enabled = was;
}

function setReadings() {
  const nv = collect();
  const navi = nv.name || S.learnedName || "Navi";
  tts.readings = [[navi, nv.name_reading], [nv.user_name, nv.user_name_reading],
    [nv.user_nickname, nv.user_name ? "" : nv.user_name_reading]].filter(([a, b]) => a && b);
}

/** voice(保存前の設定でもよい)で読む。PC の声が使えなければブラウザの声で読む */
async function speakAs(text, voice) {
  setReadings();
  const info = voice && voice.id !== "browser" ? voiceById(voice.id) : null;
  if (info) {
    const need = [info.pack, voice.mix ? "kokoro" : ""].filter(Boolean).filter((p) => !packReady(p));
    if (V.cat && V.cat.status.available && !need.length) {
      try { await tts.preview(text, voice); return; }
      catch (e) { toast(`PC で作る声で読めませんでした(${e.message})。ブラウザの声で読みます。`, 5000); }
    } else {
      toast("この声のモデルがまだないので、ブラウザの声で読みます。", 4000);
    }
  }
  speakBrowser(text);
}

function setupVoice() {
  tts.init();
  tts.onState = (mode) => { if (!mode) clearPlaying(); };
  if (!tts.hasSpeech()) $("voiceSelect").disabled = true;
  tts.onVoices = (voices) => {
    const sel = $("voiceSelect");
    sel.replaceChildren();
    for (const v of voices) {
      const o = el("option", "", `${v.name} (${v.lang})`);
      o.value = v.voiceURI;
      sel.appendChild(o);
    }
    if (tts.voice) sel.value = tts.voice.voiceURI;
  };
  if (tts.voices.length) tts.onVoices(tts.voices);
  // このブラウザだけの設定と絞り込みは、プロフィールの「変更」に数えない
  for (const id of ["voiceFilters", "voiceSelect", "rateInput", "volInput", "ttsToggle", "autoTrToggle", "hintsToggle"]) {
    for (const t of ["input", "change"]) $(id).addEventListener(t, (e) => e.stopPropagation());
  }
  $("voiceSelect").addEventListener("change", (e) => { tts.setVoice(e.target.value); speakBrowser("Hi! This is how I sound now."); });
  $("rateInput").value = tts.rate;
  $("rateLabel").textContent = Number(tts.rate).toFixed(2);
  $("rateInput").addEventListener("input", (e) => { tts.setRate(Number(e.target.value)); $("rateLabel").textContent = tts.rate.toFixed(2); });
  $("volInput").value = tts.volume;
  $("volLabel").textContent = `${Math.round(tts.volume * 100)}%`;
  $("volInput").addEventListener("input", (e) => { tts.setVolume(Number(e.target.value)); $("volLabel").textContent = `${Math.round(tts.volume * 100)}%`; });
  $("ttsToggle").checked = tts.enabled;
  $("ttsToggle").addEventListener("change", (e) => tts.setEnabled(e.target.checked));
  $("autoTrToggle").checked = store.get("autoTr", false);
  $("autoTrToggle").addEventListener("change", (e) => store.set("autoTr", e.target.checked));
  $("hintsToggle").checked = store.get("hints", true);
  $("hintsToggle").addEventListener("change", (e) => store.set("hints", e.target.checked));
  $("quickToggle").checked = store.get("quick", true);
  $("quickToggle").addEventListener("change", (e) => store.set("quick", e.target.checked));
  $("voiceTry").addEventListener("click", () => speakAs(sampleLine(), collectVoice()));
  $("voiceAdjReset").addEventListener("click", () => {
    $("voicePitch").value = 0; $("voiceBright").value = 0; $("voiceExpr").value = 1;
    onInput();
  });
  for (const id of ["vfEngine", "vfGender", "vfAccent", "vfSort"]) $(id).addEventListener("change", () => { V.shown = 30; renderVoiceList(); });
  $("voiceMore").addEventListener("click", () => { V.shown += 40; renderVoiceList(); });
  $("vfRandom").addEventListener("click", () => {
    const list = filteredVoices().filter((v) => v.pack !== "browser" && packReady(v.pack) && v.id !== $("voice_id").value);
    if (!list.length) { toast("ダウンロード済みの声から選びます。先に声のモデルをダウンロードしてください。", 5000); return; }
    const v = list[Math.floor(Math.random() * list.length)];
    pickVoice(v.id, true);
    const li = $("voiceList").querySelector(`[data-id="${CSS.escape(v.id)}"]`);
    if (li) li.scrollIntoView({ block: "nearest" });
    toast(`${v.name}(${v.desc.split("・").slice(0, 2).join("・")})を選びました`);
  });
}

// ---------------------------------------------------------------------------
// キャラクター会話 API: キーの作成・削除、公開範囲(LAN)
// ---------------------------------------------------------------------------
const API = { base: "", lanAddrs: [] };

function fmtWhen(ts) {
  return ts ? new Date(ts * 1000).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "まだ";
}

function copyText(text, done = "コピーしました") {
  const ok = () => toast(done);
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(ok, () => fallbackCopy(text, ok));
  else fallbackCopy(text, ok);
}
function fallbackCopy(text, ok) {
  const t = el("textarea");
  t.value = text;
  document.body.appendChild(t);
  t.select();
  try { document.execCommand("copy"); ok(); } catch { toast("コピーできませんでした。選んでコピーしてください"); }
  t.remove();
}

function renderApi(j) {
  API.base = j.urls[0];
  const urls = $("apiUrls");
  urls.replaceChildren();
  for (const u of j.urls) {
    const row = el("div", "api-url");
    row.append(el("span", "muted small", u === j.urls[0] ? "この PC から" : "LAN から"), el("code", "", u));
    const b = el("button", "chip-btn", "コピー");
    b.type = "button";
    b.addEventListener("click", () => copyText(u));
    row.appendChild(b);
    urls.appendChild(row);
  }
  const box = $("apiKeys");
  box.replaceChildren();
  if (!j.keys.length) box.appendChild(el("li", "empty", "まだキーはありません。下で名前を付けて作ってください。"));
  for (const k of j.keys) {
    const li = el("li");
    const head = el("div", "pack-head");
    head.append(el("strong", "", k.name), el("code", "muted small", `${k.prefix}…`),
      el("span", "tag", k.scopes.includes("main") ? "キャラクター・本人" : "キャラクター"));
    const del = el("button", "chip-btn danger-text", "削除");
    del.type = "button";
    del.addEventListener("click", async () => {
      if (!confirm(`キー「${k.name}」を削除します。このキーを使っているアプリは使えなくなります。よろしいですか?`)) return;
      try { await sendJSON("POST", `/api/apikeys/${encodeURIComponent(k.id)}/delete`, {}); toast("削除しました"); loadApi(); }
      catch (e) { toast("削除できませんでした: " + e.message); }
    });
    head.appendChild(del);
    li.append(head, el("div", "pack-desc", `作成 ${fmtWhen(k.created)} ・ 最後に使った日時 ${fmtWhen(k.last_used)} ・ ${k.uses || 0} 回`));
    box.appendChild(li);
  }
  $("apiLan").checked = !!j.lan_saved;
  $("apiLanNote").textContent = j.lan
    ? "いまは同じ LAN の端末からも使えます(API キーが必要です)。"
    : (j.lan_saved ? "次に起動したときから、同じ LAN の端末からも使えるようになります。" : "いまはこの PC からだけ使えます。")
      + (j.lan_saved !== j.lan ? " サーバを起動し直すと切り替わります。" : "");
  $("apiExample").textContent = apiExample(API.base);
}

function apiExample(base) {
  return `# キャラクターとして話す(session ごとに会話が続きます)
curl ${base}/chat -H "Authorization: Bearer <API キー>" -H "Content-Type: application/json" \\
  -d '{"message": "Hi! Who are you?", "session": "my-app", "speaker": "Taro"}'

# 返事にナビの声(WAV)を付ける・少しずつ受け取る
#   "voice": true  /  "stream": true(文ができるたびに声つきで届きます)

# OpenAI 互換(Python の openai ライブラリ)
from openai import OpenAI
client = OpenAI(base_url="${base}", api_key="<API キー>")
r = client.chat.completions.create(
    model="navi-character",          # ナビ本人なら "navi"(本人の権限つきのキー)
    messages=[{"role": "user", "content": "Hello!"}])
print(r.choices[0].message.content)

# ナビの声で読み上げる(mp3 / wav / opus / aac / flac / pcm)
curl ${base}/audio/speech -H "Authorization: Bearer <API キー>" -H "Content-Type: application/json" \\
  -d '{"input": "Hello there!", "response_format": "mp3"}' -o hello.mp3`;
}

async function loadApi() {
  try { renderApi(await getJSON("/api/apikeys")); }
  catch (e) { $("apiKeys").replaceChildren(el("li", "empty", "読み込めませんでした: " + e.message)); }
}

function setupApi() {
  $("apiKeyCreate").addEventListener("click", async () => {
    const name = $("apiKeyName").value.trim();
    const main = $("apiKeyMain").checked;
    if (main && !confirm("ナビ本人として話せるキーを作ります。このキーを持つアプリの会話は、ナビの記憶・成長に反映されます。よろしいですか?")) return;
    try {
      const j = await sendJSON("POST", "/api/apikeys", { name, main });
      $("apiSecretText").textContent = j.secret;
      $("apiSecret").hidden = false;
      $("apiKeyName").value = "";
      $("apiKeyMain").checked = false;
      toast("キーを作りました。今だけ表示されるので、コピーしてください", 6000);
      loadApi();
    } catch (e) { toast("作れませんでした: " + e.message); }
  });
  $("apiSecretCopy").addEventListener("click", () => copyText($("apiSecretText").textContent, "キーをコピーしました"));
  $("apiLan").addEventListener("change", async (e) => {
    try { await sendJSON("POST", "/api/apikeys/settings", { lan: e.target.checked }); loadApi(); toast("保存しました。サーバを起動し直すと切り替わります。"); }
    catch (err) { toast("保存できませんでした: " + err.message); }
  });
}

// ---------------------------------------------------------------------------
// 接続先(このブラウザ)
// ---------------------------------------------------------------------------
function setupConnection() {
  $("apiBase").value = store.get("apiBase", "");
  $("apiBase").placeholder = `空欄 = 自動(${isHosted() ? DEFAULT_LOCAL : "この画面と同じサーバ"})`;
  $("apiSave").addEventListener("click", () => {
    const v = $("apiBase").value.trim();
    if (v) store.set("apiBase", v); else store.del("apiBase");
    location.reload();
  });
  $("apiTest").addEventListener("click", async () => {
    const base = ($("apiBase").value.trim() || API_BASE).replace(/\/+$/, "");
    try {
      const r = await fetch(base + "/api/health");
      const j = await r.json();
      toast(j.ok ? `接続できました(${j.name})` : "応答が正しくありません");
    } catch (e) {
      toast("接続できません: " + (base || location.origin));
    }
  });
}

// ---------------------------------------------------------------------------
// 聞き取り(モデル・マイク・テスト・記録)
// ---------------------------------------------------------------------------
const fmtPct = (x) => (x === null || x === undefined ? "-" : `${(x * 100).toFixed(1)}%`);
let hearPoll = 0;

function renderHearStatus(h) {
  const st = h.stt || {};
  let text;
  if (st.engine !== "whisper") text = "Chrome の音声認識で聞き取っています(Whisper は使っていません)。";
  else if (st.error) text = `Whisper を使えません: ${st.error}`;
  else if (st.loading) text = `Whisper (${st.loading_model || st.model}) を準備しています…(初回はダウンロードに数分かかります)`
    + (st.ready ? `。それまでは ${st.model} で聞き取ります` : "");
  else if (st.ready) text = `Whisper (${st.model}) で聞き取っています` + (st.count ? `。これまで ${st.count} 回、平均 ${st.avg_sec} 秒` : "") + "。";
  else text = "Whisper を準備しています…";
  if (st.switch_error) text += ` (切り替えに失敗: ${st.switch_error})`;
  $("hearStatus").textContent = text;
  $("hearModel").disabled = st.engine !== "whisper";
  if (st.model && document.activeElement !== $("hearModel")) $("hearModel").value = st.model;
  const log = h.log || {};
  $("hearLog").checked = !!log.enabled;
  $("hearScore").textContent = log.count
    ? `記録 ${log.count} 件(正しい文つき ${log.with_ref} 件)` + (log.with_ref
      ? ` ・ あなたの声での単語誤り率: Whisper ${fmtPct(log.wer_whisper)} / Chrome ${fmtPct(log.wer_chrome)} / 辞書で直したあと ${fmtPct(log.wer_final)}`
      : "") : (log.enabled ? "まだ記録はありません。" : "");
  clearTimeout(hearPoll);
  if (st.loading) hearPoll = setTimeout(loadHearing, 2000);
}

async function loadHearing() {
  try { renderHearStatus(await getJSON("/api/hearing")); } catch { $("hearStatus").textContent = "聞き取りの状態を読み込めませんでした。"; }
}

async function loadHearList() {
  const box = $("hearList");
  try {
    const j = await getJSON("/api/hearing/log?n=20");
    box.replaceChildren();
    for (const it of j.items) {
      const li = el("li");
      const when = new Date(it.ts * 1000).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
      li.appendChild(el("div", "muted small", `${when} ・ ${it.model || ""} ${it.sec ? it.sec + " 秒" : ""}`));
      const audio = el("audio");
      audio.controls = true;
      audio.preload = "none";
      audio.src = api(`/api/hearing/log/${it.id}/audio`);
      li.appendChild(audio);
      li.appendChild(el("div", "small", "Whisper: " + (it.whisper || "(なし)")));
      if (it.chrome) li.appendChild(el("div", "small muted", "Chrome: " + it.chrome));
      const row = el("div", "hear-ref");
      const input = el("input");
      input.type = "text";
      input.placeholder = "本当に言った文(正解)";
      input.value = it.ref || "";
      const save = el("button", "chip-btn", "保存");
      save.type = "button";
      save.addEventListener("click", async () => {
        try {
          const r = await sendJSON("POST", `/api/hearing/log/${it.id}`, { ref: input.value });
          toast("正しい文を保存しました");
          renderHearStatus({ stt: (await getJSON("/api/hearing")).stt, log: { enabled: $("hearLog").checked, ...r } });
        } catch (e) { toast("保存できませんでした: " + e.message); }
      });
      row.append(input, save);
      li.appendChild(row);
      box.appendChild(li);
    }
    if (!j.items.length) box.appendChild(el("li", "empty", "記録はありません。"));
  } catch { box.replaceChildren(el("li", "empty", "記録を読み込めませんでした")); }
}

async function fillMicList() {
  const sel = $("micSelect");
  const keep = store.get("micDevice", "");
  try {
    const devs = await micRec.devices();
    sel.replaceChildren(el("option", "", "いつものマイク(ブラウザの設定)"));
    sel.firstElementChild.value = "";
    devs.forEach((d, i) => {
      const o = el("option", "", d.label || `マイク ${i + 1}(名前はマイクのテストのあとに出ます)`);
      o.value = d.deviceId;
      sel.appendChild(o);
    });
    sel.value = devs.some((d) => d.deviceId === keep) ? keep : "";
  } catch { /* 一覧が取れないブラウザ */ }
}

async function micTest() {
  const btn = $("micTestBtn"), out = $("micTestOut"), meter = $("testLevel");
  btn.disabled = true;
  out.textContent = "";
  let maxDb = -120;
  try {
    await micRec.open();
    await fillMicList();
    micRec.onLevel = (db, peak) => {
      maxDb = Math.max(maxDb, db);
      meter.hidden = false;
      meter.firstElementChild.style.width = Math.max(0, Math.min(100, (db + 60) * (100 / 54))) + "%";
      meter.classList.toggle("clip", peak > 0.985);
      meter.classList.toggle("low", db < -50);
    };
    micRec.begin();
    for (let i = 5; i > 0; i--) {
      btn.textContent = `英語で話してください… ${i}`;
      await new Promise((r) => setTimeout(r, 1000));
    }
    const rec = await micRec.end();
    micRec.onLevel = null;
    meter.hidden = true;
    btn.textContent = "書き起こしています…";
    if (!rec || !rec.blob) throw new Error("録音できませんでした");
    const r = await fetch(api("/api/stt"), {
      method: "POST", body: rec.blob,
      headers: { "Content-Type": rec.blob.type || "audio/wav", "X-No-Context": "1", "X-No-Log": "1" },
    });
    if (r.status === 503) {
      out.textContent = `録音できました(いちばん大きい所 ${maxDb.toFixed(0)} dB)。Whisper はまだ準備中か、使っていません。`;
    } else if (!r.ok) {
      throw new Error(await errorText(r));
    } else {
      const j = await r.json();
      const tips = (j.advice || []).map((a) => "🎙 " + a.text).join(" ");
      out.textContent = `聞き取り: 「${j.text || "(言葉が聞き取れませんでした)"}」 ・ ${j.model} ${j.sec} 秒 ・ 声の大きさ ${j.audio.speech_db} dB` +
        (tips ? " ・ " + tips : " ・ 音の大きさはちょうどよいです");
    }
  } catch (e) {
    out.textContent = "マイクを使えませんでした: " + e.message + "(アドレスバーからマイクを許可してください)";
  } finally {
    micRec.close();
    btn.disabled = false;
    btn.textContent = "5 秒しゃべってみる";
    meter.hidden = true;
  }
}

function setupHearing() {
  $("speechLang").value = store.get("speechLang", "");
  $("speechLang").addEventListener("change", (e) => {
    if (e.target.value) store.set("speechLang", e.target.value); else store.del("speechLang");
    toast("会話画面を開き直すと使われます。");
  });
  $("micRaw").checked = store.get("micRaw", false);
  $("micRaw").addEventListener("change", (e) => store.set("micRaw", e.target.checked));
  $("confirmVoice").checked = store.get("confirmVoice", false);
  $("confirmVoice").addEventListener("change", (e) => store.set("confirmVoice", e.target.checked));
  $("micSelect").addEventListener("change", (e) => {
    if (e.target.value) store.set("micDevice", e.target.value); else store.del("micDevice");
    toast("マイクを変えました。会話画面を開き直すと使われます。");
  });
  $("micTestBtn").addEventListener("click", micTest);
  $("hearModel").addEventListener("change", async (e) => {
    try {
      const st = await sendJSON("POST", "/api/stt/model", { model: e.target.value });
      toast(`${e.target.value} に切り替えています。準備ができるまでは今のモデルで聞き取ります。`);
      renderHearStatus({ stt: st, log: { enabled: $("hearLog").checked } });
      loadHearing();
    } catch (err) { toast("切り替えられませんでした: " + err.message); }
  });
  $("hearLog").addEventListener("change", async (e) => {
    try { renderHearStatus(await sendJSON("POST", "/api/hearing/settings", { log: e.target.checked })); loadHearList(); }
    catch (err) { toast("変えられませんでした: " + err.message); }
  });
  $("hearRefresh").addEventListener("click", () => { loadHearing(); loadHearList(); });
  $("hearClear").addEventListener("click", async () => {
    if (!confirm("聞き取りの記録(録音と書き起こし)をすべて消します。元に戻せません。よろしいですか?")) return;
    try { const j = await sendJSON("POST", "/api/hearing/log/clear", {}); toast(`${j.removed} 件消しました`); loadHearing(); loadHearList(); }
    catch (err) { toast("消せませんでした: " + err.message); }
  });
  fillMicList();
}

(async () => {
  setupVoice();
  setupConnection();
  setupHearing();
  setupApi();
  const health = await checkServer();
  if (!health) { $("loading").textContent = "サーバに接続できないため、設定を読み込めません。"; return; }
  if (health.outdated) { $("loading").textContent = RESTART_HELP; return; }
  try {
    S.meta = await getJSON("/api/profile/meta");
    buildSelects();
    setupPresets();
    await load();
    await loadVoiceCatalog();
    listenOutside();
    naviPicker.renderManager($("naviManager"));
    loadHearing();
    loadHearList();
    loadApi();
    if (location.hash) { const t = document.querySelector(location.hash); if (t) t.scrollIntoView(); }
  } catch (e) {
    const hint = /not found/i.test(e.message) ? ` ${RESTART_HELP}` : "";
    $("loading").textContent = "設定の読み込みに失敗しました: " + e.message + hint;
    toast("設定の読み込みに失敗しました: " + e.message, 6000);
  }
})();
