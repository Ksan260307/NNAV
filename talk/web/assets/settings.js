/* 設定画面: プロフィール・しゃべり方・性格はサーバへ、声・接続先はこのブラウザへ保存 */
"use strict";

const SLIDERS = ["a", "b", "b_inner", "c", "volatility", "social"];
const C_KEYS = ["c1", "c2", "c3", "c4"];
const TEXTS = ["name", "profile", "catchphrases", "speaking_notes", "user_name"];
const SELECTS = ["formality", "talkative", "english_level"];

const PRESETS = [
  { label: "元気な相棒", p: { a: 1.7, b: 0.6, b_inner: 0.5, c: 0.7, volatility: 1.2, social: 1.0, c_weights: [0.2, 0.3, 0.2, 0.3] }, formality: "casual" },
  { label: "まじめな先生", p: { a: 0.9, b: 1.4, b_inner: 0.8, c: 1.1, volatility: 0.5, social: 1.0, c_weights: [0.5, 0.3, 0.1, 0.1] }, formality: "polite" },
  { label: "物知りな観察者", p: { a: 1.0, b: 0.8, b_inner: 0.5, c: 1.6, volatility: 0.6, social: 1.0, c_weights: [0.7, 0.1, 0.1, 0.1] }, formality: "friendly" },
  { label: "気配り屋", p: { a: 1.2, b: 1.2, b_inner: 0.2, c: 1.1, volatility: 1.0, social: 1.6, c_weights: [0.1, 0.2, 0.2, 0.5] }, formality: "friendly" },
  { label: "マイペース", p: { a: 1.1, b: 0.3, b_inner: 0.5, c: 0.6, volatility: 0.3, social: 1.0, c_weights: [0.25, 0.25, 0.25, 0.25] }, formality: "casual" },
];

let dirty = false;
const markDirty = () => { dirty = true; $("saveState").textContent = "未保存の変更があります"; };

function showValues() {
  for (const k of SLIDERS) {
    const v = Number($(k).value);
    $(k + "_out").textContent = k === "b_inner"
      ? (v >= 0.6 ? "内向き寄り" : v <= 0.4 ? "外向き寄り" : "半々")
      : k === "social" ? (v < 1.3 ? "ふつう" : v < 1.7 ? "やや敏感" : "とても敏感")
      : (v < 0.5 ? "低め" : v < 1.5 ? "ふつう" : "高め");
  }
}

/** 聞き取りの辞書 [{word, heard}] ⇔ 「Kyohei = Kelly, Kyo hey」の行 */
function vocabToText(vocab) {
  return (vocab || []).map((e) => e.heard && e.heard.length ? `${e.word} = ${e.heard.join(", ")}` : e.word).join("\n");
}

function fill(p) {
  for (const k of TEXTS) $(k).value = p[k] || "";
  $("vocab_text").value = vocabToText(p.vocab);
  for (const k of SELECTS) $(k).value = p[k];
  $("abc_enabled").checked = !!p.abc_enabled;
  const q = p.personality;
  for (const k of SLIDERS) $(k).value = q[k];
  C_KEYS.forEach((k, i) => { $(k).value = q.c_weights[i]; });
  $("subtype_mod").checked = !!q.subtype_mod;
  $("notes").value = q.notes || "";
  showValues();
}

function collect() {
  const out = {};
  for (const k of TEXTS) out[k] = $(k).value;
  out.vocab_text = $("vocab_text").value;
  for (const k of SELECTS) out[k] = $(k).value;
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

function setupPresets() {
  const box = $("presets");
  for (const pr of PRESETS) {
    const b = el("button", "chip-btn", pr.label);
    b.type = "button";
    b.addEventListener("click", () => {
      for (const [k, v] of Object.entries(pr.p)) {
        if (k === "c_weights") C_KEYS.forEach((ck, i) => { $(ck).value = v[i]; });
        else $(k).value = v;
      }
      if (pr.formality) $("formality").value = pr.formality;
      showValues();
      markDirty();
      toast(`「${pr.label}」を当てはめました。保存すると反映されます。`);
    });
    box.appendChild(b);
  }
}

$("profileForm").addEventListener("input", () => { showValues(); markDirty(); });
$("profileForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("saveBtn").disabled = true;
  try {
    const j = await sendJSON("PUT", "/api/profile", collect());
    fill(j.profile);
    dirty = false;
    $("saveState").textContent = `保存しました(名前: ${j.effective_name})`;
    toast("保存しました。次の返事から反映されます。");
  } catch (err) {
    toast("保存に失敗しました: " + err.message);
  } finally {
    $("saveBtn").disabled = false;
  }
});
window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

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
  $("voiceSelect").addEventListener("change", (e) => { tts.setVoice(e.target.value); tts.cancel(); tts.say("Hi! This is how I sound now."); });
  $("rateInput").value = tts.rate;
  $("rateLabel").textContent = Number(tts.rate).toFixed(2);
  $("rateInput").addEventListener("input", (e) => { tts.setRate(Number(e.target.value)); $("rateLabel").textContent = tts.rate.toFixed(2); });
  $("ttsToggle").checked = tts.enabled;
  $("ttsToggle").addEventListener("change", (e) => tts.setEnabled(e.target.checked));
  $("autoTrToggle").checked = store.get("autoTr", false);
  $("autoTrToggle").addEventListener("change", (e) => store.set("autoTr", e.target.checked));
  $("voiceTest").addEventListener("click", () => { const was = tts.enabled; tts.enabled = true; tts.cancel(); tts.say("Hi! Nice to talk with you."); tts.enabled = was; });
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

(async () => {
  setupPresets();
  setupVoice();
  setupConnection();
  if (!(await checkServer())) return;
  try {
    const j = await getJSON("/api/profile");
    fill(j.profile);
    $("nameHint").textContent = j.learned_name ? `会話で付けた名前: ${j.learned_name}` : "";
  } catch (e) {
    toast("設定の読み込みに失敗しました: " + e.message);
  }
})();
