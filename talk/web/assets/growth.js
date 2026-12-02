/* 成長画面: 段階・記憶・いまの気持ち */
"use strict";

const SERIES = [
  { key: "A", label: "ノリ", cls: "s1" },
  { key: "B", label: "こだわり", cls: "s2" },
  { key: "C", label: "冷静さ", cls: "s3" },
];
const STATE_ICON = { Normal: "●", Runaway: "▲", Zero: "■" };
const STATE_TEXT = { Normal: "ふつう", Runaway: "高ぶり", Zero: "ダウン" };
const LEVEL_TEXT = { Low: "低め", Mid: "ふつう", High: "高め" };
const SWING_TEXT = { Stable: "落ち着いている", Swing: "揺れている", Spike: "大きく揺れた" };
const R_TEXT = { R0: "落ち着いている", R1: "少しそわそわ", R2: "そわそわ", R3: "かなり乱れている" };
const EF_LABEL = { E0: "疲れ", E1: "まわりの状況", E2: "相手の反応", E3: "雑音" };
const stateText = (s) => STATE_TEXT[s] || s;
const pct = (v) => Math.round(v / 2 * 100) + "%";   // 0〜2 を 0〜100% で見せる

function fillList(ul, items, render) {
  ul.replaceChildren();
  if (!items || !items.length) { ul.appendChild(el("li", "empty", "まだありません")); return; }
  for (const it of items) { const li = document.createElement("li"); li.append(render(it)); ul.appendChild(li); }
}

// 覚えたことの項目名(よく使うもの)。ほかは英語の項目名をそのまま見せる
const KEY_JA = {
  name: "名前", nickname: "呼び名", age: "年齢", birthday: "誕生日", hometown: "出身", lives_in: "住んでいる所",
  job: "仕事", company: "会社", school: "学校", major: "専攻", goal: "目標", family: "家族", pets: "ペット",
  likes: "好きなもの", dislikes: "苦手なもの", hobbies: "趣味", languages: "話せる言葉", skills: "得意なこと",
};
const KEY_ORDER = Object.keys(KEY_JA);
const keyLabel = (k) => KEY_JA[k] || k.replace(/_/g, " ");
const SOURCE_MARK = { voice: ["🎤", "声から覚えました(聞き間違いなら直してください)"], you: ["✔", "あなたが直した値"],
  settings: ["✔", "設定画面で決めた値"] };

function shortDate(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

function daysAgo(ts) {
  if (!ts) return "";
  const start = (t) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };
  const days = Math.round((start(Date.now()) - start(ts * 1000)) / 86400000);
  return days <= 0 ? "今日" : days === 1 ? "昨日" : `${days} 日前`;
}

async function memoryEdit(path, body, done) {
  try {
    const j = await sendJSON("POST", path, body);
    render(j.status);
    if (done) toast(done);
  } catch (e) { toast("できませんでした: " + e.message); }
}

function renderFacts(ul, facts, subject) {
  ul.replaceChildren();
  const groups = new Map();
  for (const f of facts.filter((x) => x.subject === subject)) {
    if (!groups.has(f.key)) groups.set(f.key, []);
    groups.get(f.key).push(f);
  }
  const keys = [...groups.keys()].sort((a, b) => {
    const ia = KEY_ORDER.indexOf(a), ib = KEY_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  if (!keys.length) {
    ul.appendChild(el("li", "empty", subject === "user" ? "まだありません(名前や好きなことを話してみましょう)" : "まだありません"));
    return;
  }
  for (const k of keys) {
    const li = el("li", "fact-row");
    li.append(el("span", "k", keyLabel(k)));
    const vals = el("span", "fvals");
    for (const f of groups.get(k)) {
      const box = el("span", "fv" + (f.temporal ? " temporal" : ""));
      if (f.pinned) {
        box.append(el("span", "", f.value), " ");
        const a = el("a", "small", "設定で変える");
        a.href = "settings.html";
        box.append(a);
      } else {
        const edit = el("button", "fv-edit", f.value);
        edit.type = "button";
        edit.title = "直す";
        edit.addEventListener("click", () => {
          const v = prompt(`「${keyLabel(k)}」を直します(英語で)`, f.value);
          if (v === null || !v.trim() || v.trim() === f.value) return;
          memoryEdit("/api/memory/fact", { subject, key: k, value: v.trim(), old: f.value }, "直しました");
        });
        const x = el("button", "fv-x", "×");
        x.type = "button";
        x.title = "忘れる";
        x.setAttribute("aria-label", `${f.value} を忘れる`);
        x.addEventListener("click", () => {
          if (!confirm(`「${keyLabel(k)}: ${f.value}」を忘れさせますか?`)) return;
          memoryEdit("/api/memory/forget", { subject, key: k, value: f.value }, "忘れました");
        });
        box.append(edit, x);
      }
      const mark = SOURCE_MARK[f.source];
      if (mark && !(f.source === "voice" && f.count >= 2)) {
        const m = el("span", "mark", mark[0]);
        m.title = mark[1];
        box.append(m);
      }
      if (f.temporal) {
        const m = el("span", "mark", "📅");
        m.title = `予定など(${daysAgo(f.first_ts)}に聞きました。2 週間で忘れます)`;
        box.append(m);
      }
      vals.append(box);
    }
    li.append(vals);
    const first = groups.get(k)[0];
    if (first.previous && first.previous.length) li.append(" ", el("span", "prev", "(前: " + first.previous.slice(-1)[0] + ")"));
    ul.appendChild(li);
  }
}

function renderNext(s) {
  if (!s.next) { $("nextStage").textContent = "最終段階に到達しました。"; return; }
  const n = s.needs || {};
  const parts = [];
  if (n.turns > 0) parts.push(`会話 ${n.turns} 回`);
  if (n.memory > 0) parts.push(`覚えること ${n.memory}`);
  if (n.bond > 0) parts.push(`親密度 ${n.bond}`);
  $("nextStage").textContent = `次の段階 ${s.next.code}(${s.next.name})まで ${Math.round(s.progress * 100)}% — `
    + (parts.length ? "あと " + parts.join("・") : "もうすぐです");
}

function render(s) {
  $("naviName").textContent = s.name;
  document.title = `${s.name}の成長`;
  $("stageBadge").textContent = `Lv.${s.stage.level} ${s.stage.code}`;
  $("stageName").textContent = s.stage.name;
  $("stageNote").textContent = s.stage.note;
  $("progressBar").style.width = Math.round(s.progress * 100) + "%";
  renderNext(s);
  const reached = new Map((s.stage_history || []).map((h) => [h.level, h.ts]));
  const ladder = $("ladder");
  ladder.replaceChildren();
  for (const st of s.stages) {
    const li = el("li", st.level < s.stage.level ? "done" : st.level === s.stage.level ? "now" : "");
    li.append(el("strong", "", `Lv.${st.level} ${st.code}`), " ", el("span", "muted", st.note));
    if (reached.get(st.level)) li.append(" ", el("span", "muted small", `(${shortDate(reached.get(st.level))} に到達)`));
    ladder.appendChild(li);
  }
  $("statTurns").textContent = s.turns;
  $("statMemory").textContent = s.memory_size;
  $("statBond").textContent = Math.round(s.mood.bond);
  $("statMood").textContent = s.mood.label;
  $("statLevel").textContent = s.level === "unknown" ? "-" : s.level;

  renderAbc(s);

  $("selfDesc").textContent = s.self_description || "まだ何者でもない。話すほど個性が育ちます。";
  const hist = s.self_history || [];
  $("selfHistoryBox").hidden = !hist.length;
  fillList($("selfHistory"), hist.slice().reverse(), (h) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "ep-date", shortDate(h.ts)), h.text);
    return frag;
  });
  fillList($("traits"), s.traits, (t) => {
    const frag = document.createDocumentFragment();
    const x = el("button", "chip-x", "×");
    x.type = "button";
    x.title = "この個性を消す";
    x.setAttribute("aria-label", `${t} を消す`);
    x.addEventListener("click", () => {
      if (confirm(`ナビの個性「${t}」を消しますか?`)) memoryEdit("/api/memory/trait/forget", { text: t }, "消しました");
    });
    frag.append(t, x);
    return frag;
  });
  fillList($("taught"), s.taught, (t) => t);
  fillList($("adopted"), (s.adopted || []).map((a) => a.text), (t) => "🎉 " + t);
  fillList($("expressions"), s.expressions, (t) => t);
  renderFacts($("facts"), s.facts || [], "user");
  renderFacts($("naviFacts"), s.facts || [], "navi");
  fillList($("followups"), s.followups, (f) => {
    const frag = document.createDocumentFragment();
    const b = el("button", "link-btn", "もう聞かなくていい");
    b.type = "button";
    b.addEventListener("click", () => memoryEdit("/api/memory/followup/done", { id: f.id }, "わかりました"));
    frag.append(f.text, " ", el("span", "muted small", `(${daysAgo(f.ts)})`), " ", b);
    return frag;
  });
  fillList($("mistakes"), s.mistakes, (m) => {
    const frag = document.createDocumentFragment();
    const b = el("button", "link-btn act", "外す");
    b.type = "button";
    b.title = "このミスを一覧から外す(気にしなくていい・まちがった判定のとき)";
    b.addEventListener("click", () => {
      if (confirm(`「${m.pattern}」をよくあるミスから外しますか?`)) memoryEdit("/api/memory/mistake/forget", { text: m.pattern }, "外しました");
    });
    frag.append(el("strong", "", m.pattern), ` ×${Math.max(1, Math.round(m.count))}`, b);
    const ex = (m.examples && m.examples.length ? m.examples : [[m.wrong, m.right]]).slice(0, 3);
    for (const [w, r] of ex) {
      const line = el("div", "ex");
      line.append(el("span", "wrong", w), " → ", el("span", "right", r));
      frag.append(line);
    }
    return frag;
  });
  fillList($("resolved"), (s.resolved || []).slice().reverse(), (r) => {
    const frag = document.createDocumentFragment();
    frag.append("✅ " + r.pattern + " ", el("span", "muted small", `(前は「${r.wrong}」)`));
    return frag;
  });
  const lr = s.learner || {};
  const stats = [];
  if (lr.messages >= 3) stats.push(`発話の長さ: 平均 ${Math.round(lr.words)} 語`, `日本語で話す割合: ${Math.round((lr.ja || 0) * 100)}%`);
  if ((s.level_votes || []).length) stats.push(`最近のレベル判定: ${s.level_votes.slice(-5).join(" ")}(多数決)`);
  $("learnerStats").textContent = stats.join("・");
  fillList($("episodes"), (s.episodes || []).slice().reverse(), (e) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "ep-date", shortDate(e.ts)), e.summary);
    if (e.topics && e.topics.length) {
      const tags = el("span", "ep-topics");
      for (const t of e.topics) tags.append(el("span", "tag", t));
      frag.append(tags);
    }
    return frag;
  });
  const info = [];
  if (s.last_sleep) info.push(`最後に眠ったのは ${daysAgo(s.last_sleep)}(${shortDate(s.last_sleep)})です。`);
  if (s.sleep_error) info.push(`前回は整理に失敗しました(${s.sleep_error})。しばらくしてから自動で試し直します。`);
  if (s.unreflected) info.push(`振り返り待ちの会話が ${s.unreflected} 件あります(会話が途切れたときに自動でやり直します)。`);
  $("sleepInfo").textContent = info.join(" ");
}

// ---------------------------------------------------------------------------
// いまの気持ち
// ---------------------------------------------------------------------------
function renderAbc(s) {
  $("abcOff").hidden = s.abc_enabled;
  if (s.base_ja) $("baseJa").textContent = s.base_ja;
  const a = s.abc;
  const box = $("channels");
  box.replaceChildren();
  if (!a || !a.channels) {
    box.appendChild(el("p", "muted small", "まだ会話がありません。話すと気持ちが動き始めます。"));
    $("rLevel").textContent = "-";
    $("efList").replaceChildren();
  } else {
    a.channels.forEach((c, i) => {
      const row = el("div", "channel");
      const head = el("div", "ch-head");
      head.append(el("span", `swatch ${SERIES[i].cls}`), el("strong", "", SERIES[i].label));
      const badge = el("span", `state ${c.state.toLowerCase()}`, `${STATE_ICON[c.state]} ${stateText(c.state)}`);
      head.append(badge);
      const bar = el("div", "meter");
      const fill = el("div", `fill ${SERIES[i].cls}`);
      fill.style.width = (c.v / 2 * 100) + "%";
      bar.append(fill, el("span", "tick t1"), el("span", "tick t2"));
      const meta = el("div", "muted small", `${LEVEL_TEXT[c.band] || c.band} ・ ${SWING_TEXT[c.dband] || c.dband}`);
      row.append(head, bar, meta);
      box.appendChild(row);
    });
    $("rLevel").textContent = R_TEXT[a.r_level] || "-";
    const ef = $("efList");
    ef.replaceChildren();
    for (const [k, e] of Object.entries(a.ef)) {
      if (e.v < 0.5 && e.state === "Normal") continue;
      ef.appendChild(el("span", "chip", `${EF_LABEL[k] || k}の影響${e.v >= 1.5 || e.state !== "Normal" ? "(大)" : ""}`));
    }
    if (!ef.childElementCount) ef.appendChild(el("span", "muted small", "外からの影響は特になし"));
  }
  fillList($("evidence"), s.abc_evidence, (q) => "「" + q + "」");
  renderChart(s.abc_hist || []);
}

/** 気持ち 3 系列の推移。1 軸・2px の線・端に直接ラベル・ホバーで値。 */
function renderChart(hist) {
  const chart = $("chart");
  const legend = $("legend");
  legend.replaceChildren();
  for (const sr of SERIES) {
    const item = el("span", "legend-item");
    item.append(el("span", `swatch ${sr.cls}`), sr.label);
    legend.appendChild(item);
  }
  chart.replaceChildren();
  if (hist.length < 2) {
    chart.appendChild(el("p", "muted small", "2 回以上会話すると推移が表示されます。"));
    $("trendTable").replaceChildren();
    return;
  }
  const W = 640, H = 220, L = 34, R = 92, T = 12, B = 26;
  const iw = W - L - R, ih = H - T - B;
  const xs = (i) => L + (hist.length === 1 ? iw / 2 : (i / (hist.length - 1)) * iw);
  const ys = (v) => T + ih - (v / 2) * ih;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "ノリ・こだわり・冷静さの推移");
  const mk = (tag, attrs, text) => {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text !== undefined) n.textContent = text;
    svg.appendChild(n);
    return n;
  };
  for (const [v, lab] of [[0, ""], [0.5, "低"], [1.5, "高"], [2, ""]]) {
    mk("line", { x1: L, x2: L + iw, y1: ys(v), y2: ys(v), class: v === 0 ? "axis" : "grid" });
    if (lab) mk("text", { x: L - 6, y: ys(v) + 4, class: "tick-label", "text-anchor": "end" }, lab);
  }
  mk("text", { x: L, y: H - 6, class: "tick-label" }, `会話 ${hist[0].turn}`);
  mk("text", { x: L + iw, y: H - 6, class: "tick-label", "text-anchor": "end" }, `会話 ${hist[hist.length - 1].turn}`);
  const ends = [];
  for (const sr of SERIES) {
    const d = hist.map((h, i) => `${i ? "L" : "M"}${xs(i).toFixed(1)},${ys(h.v[sr.key]).toFixed(1)}`).join(" ");
    mk("path", { d, class: `line ${sr.cls}` });
    const last = hist[hist.length - 1];
    ends.push({ sr, y: ys(last.v[sr.key]), v: last.v[sr.key] });
  }
  // 直接ラベル(重ならないようにずらす)
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 13) ends[i].y = ends[i - 1].y + 13;
  for (const e of ends) mk("text", { x: L + iw + 8, y: e.y + 4, class: "end-label" }, `${e.sr.label} ${pct(e.v)}`);
  const cross = mk("line", { x1: 0, x2: 0, y1: T, y2: T + ih, class: "crosshair", visibility: "hidden" });
  const dots = SERIES.map((sr) => mk("circle", { r: 4, class: `dot ${sr.cls}`, visibility: "hidden" }));
  const hit = mk("rect", { x: L, y: T, width: iw, height: ih, fill: "transparent" });
  const tip = $("tooltip");
  const show = (evt) => {
    const rect = svg.getBoundingClientRect();
    const px = (evt.clientX - rect.left) / rect.width * W;
    const i = Math.max(0, Math.min(hist.length - 1, Math.round((px - L) / iw * (hist.length - 1))));
    const h = hist[i];
    cross.setAttribute("x1", xs(i)); cross.setAttribute("x2", xs(i));
    cross.setAttribute("visibility", "visible");
    SERIES.forEach((sr, k) => {
      dots[k].setAttribute("cx", xs(i)); dots[k].setAttribute("cy", ys(h.v[sr.key]));
      dots[k].setAttribute("visibility", "visible");
    });
    tip.replaceChildren(el("strong", "", `会話 ${h.turn}`));
    for (const sr of SERIES) {
      const line = el("div", "tip-row");
      line.append(el("span", `swatch ${sr.cls}`), `${sr.label}: ${pct(h.v[sr.key])}${h.state[sr.key] !== "Normal" ? " " + stateText(h.state[sr.key]) : ""}`);
      tip.appendChild(line);
    }
    tip.appendChild(el("div", "tip-row muted", `落ち着き: ${R_TEXT[h.r_level] || "-"}`));
    tip.hidden = false;
    const wrap = chart.getBoundingClientRect();
    const x = rect.left - wrap.left + xs(i) / W * rect.width;
    const left = x > wrap.width / 2 ? x - 212 : x + 12;     // 線の端のラベルを隠さない側に出す
    tip.style.left = Math.min(Math.max(8, left), wrap.width - 210) + "px";
    tip.style.top = "8px";
  };
  hit.addEventListener("mousemove", show);
  hit.addEventListener("touchstart", (e) => show(e.touches[0]), { passive: true });
  hit.addEventListener("mouseleave", () => {
    tip.hidden = true;
    cross.setAttribute("visibility", "hidden");
    dots.forEach((d) => d.setAttribute("visibility", "hidden"));
  });
  chart.appendChild(svg);

  // 表で見る
  const table = el("table", "data");
  const head = el("tr");
  for (const h of ["会話", ...SERIES.map((sr) => sr.label), "状態", "落ち着き"]) head.appendChild(el("th", "", h));
  table.appendChild(head);
  for (const h of hist.slice().reverse()) {
    const tr = el("tr");
    const st = SERIES.filter((sr) => h.state[sr.key] !== "Normal").map((sr) => `${sr.label}: ${stateText(h.state[sr.key])}`).join(" ") || "ふつう";
    for (const c of [h.turn, pct(h.v.A), pct(h.v.B), pct(h.v.C), st, R_TEXT[h.r_level] || "-"]) tr.appendChild(el("td", "", String(c)));
    table.appendChild(tr);
  }
  $("trendTable").replaceChildren(table);
}

// ---------------------------------------------------------------------------
async function load() {
  try { render(await getJSON("/api/growth")); } catch (e) { toast("読み込みに失敗しました: " + e.message); }
}

$("sleepBtn").addEventListener("click", async () => {
  const b = $("sleepBtn");
  b.disabled = true;
  b.textContent = "眠っています…";
  try {
    const j = await sendJSON("POST", "/api/sleep", {});
    if (j.ok) toast("記憶を整理しました");
    else toast(j.nothing ? "整理する新しい会話がまだありません。" : "整理できませんでした: " + (j.error || "もう眠っています"), 5000);
    await load();
  } catch (e) { toast("失敗しました: " + e.message); }
  b.disabled = false;
  b.textContent = "いま眠らせる(記憶を整理)";
});

$("factAdd").addEventListener("submit", (e) => {
  e.preventDefault();
  const key = $("factKey").value.trim().toLowerCase().replace(/\s+/g, "_");
  const value = $("factValue").value.trim();
  if (!key || !value) return;
  memoryEdit("/api/memory/fact", { subject: $("factSubject").value, key, value }, "覚えました").then(() => {
    $("factKey").value = "";
    $("factValue").value = "";
  });
});
for (const k of KEY_ORDER) {
  const o = el("option");
  o.value = k;
  o.label = KEY_JA[k];
  $("factKeys").appendChild(o);
}

$("resetAbc").addEventListener("click", async () => {
  if (!confirm("ナビの気持ちを、設定した性格どおりの状態に戻します。よろしいですか?")) return;
  try { await sendJSON("POST", "/api/abc/reset"); await load(); toast("気持ちを性格どおりの状態に戻しました"); } catch (e) { toast("失敗しました: " + e.message); }
});

(async () => {
  const health = await checkServer();
  if (!health || health.outdated) return;
  await load();
  naviPicker.mount($("naviPick"));
  const es = new EventSource(api("/api/events"));
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.type === "navi_switched") { location.reload(); return; }
    if (ev.type === "status") render(ev.status);
    if (ev.type === "stage_up") toast(`✨ 成長しました → Lv.${ev.level} ${ev.code}(${ev.name})`, 6000);
  };
})();
