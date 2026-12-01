/* 設定画面: プロフィール・しゃべり方・性格はサーバへ、声・接続先はこのブラウザへ保存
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

/** 画面の読み方の設定(保存前でも)で読み上げる */
function sayWith(text) {
  const nv = collect();
  const navi = nv.name || S.learnedName || "Navi";
  tts.readings = [[navi, nv.name_reading], [nv.user_name, nv.user_name_reading],
    [nv.user_nickname, nv.user_name ? "" : nv.user_name_reading]].filter(([a, b]) => a && b);
  const was = tts.enabled;
  tts.enabled = true;
  tts.cancel();
  tts.say(text);
  tts.enabled = was;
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
// 声(このブラウザ)
// ---------------------------------------------------------------------------
function setupVoice() {
  tts.init();
  if (!tts.available()) {
    $("voiceSelect").disabled = true;
    $("ttsToggle").disabled = true;
  }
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
  $("voiceSelect").addEventListener("change", (e) => { tts.setVoice(e.target.value); sayWith("Hi! This is how I sound now."); });
  $("rateInput").value = tts.rate;
  $("rateLabel").textContent = Number(tts.rate).toFixed(2);
  $("rateInput").addEventListener("input", (e) => { tts.setRate(Number(e.target.value)); $("rateLabel").textContent = tts.rate.toFixed(2); });
  $("ttsToggle").checked = tts.enabled;
  $("ttsToggle").addEventListener("change", (e) => tts.setEnabled(e.target.checked));
  $("autoTrToggle").checked = store.get("autoTr", false);
  $("autoTrToggle").addEventListener("change", (e) => store.set("autoTr", e.target.checked));
  $("voiceTest").addEventListener("click", () => sayWith("Hi! Nice to talk with you."));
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
  if (!(await checkServer())) { $("loading").textContent = "サーバに接続できないため、設定を読み込めません。"; return; }
  try {
    S.meta = await getJSON("/api/profile/meta");
    buildSelects();
    setupPresets();
    await load();
    listenOutside();
    loadHearing();
    loadHearList();
    if (location.hash) { const t = document.querySelector(location.hash); if (t) t.scrollIntoView(); }
  } catch (e) {
    $("loading").textContent = "設定の読み込みに失敗しました: " + e.message;
    toast("設定の読み込みに失敗しました: " + e.message);
  }
})();
