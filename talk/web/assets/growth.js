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

function render(s) {
  $("naviName").textContent = s.name;
  document.title = `${s.name}の成長`;
  $("stageBadge").textContent = `Lv.${s.stage.level} ${s.stage.code}`;
  $("stageName").textContent = s.stage.name;
  $("stageNote").textContent = s.stage.note;
  $("progressBar").style.width = Math.round(s.progress * 100) + "%";
  $("nextStage").textContent = s.next
    ? `次の段階 ${s.next.code}(${s.next.name})まで ${Math.round(s.progress * 100)}% — 会話 ${s.next.need_turns} / 覚えたこと ${s.next.need_memory} / 親密度 ${s.next.need_bond}`
    : "最終段階に到達しました。";
  const ladder = $("ladder");
  ladder.replaceChildren();
  for (const st of s.stages) {
    const li = el("li", st.level < s.stage.level ? "done" : st.level === s.stage.level ? "now" : "");
    li.append(el("strong", "", `Lv.${st.level} ${st.code}`), " ", el("span", "muted", st.note));
    ladder.appendChild(li);
  }
  $("statTurns").textContent = s.turns;
  $("statMemory").textContent = s.memory_size;
  $("statBond").textContent = Math.round(s.mood.bond);
  $("statMood").textContent = s.mood.label;
  $("statLevel").textContent = s.level === "unknown" ? "-" : s.level;

  renderAbc(s);

  $("selfDesc").textContent = s.self_description || "まだ何者でもない。話すほど個性が育ちます。";
  fillList($("traits"), s.traits, (t) => t);
  fillList($("taught"), s.taught, (t) => t);
  fillList($("expressions"), s.expressions, (t) => t);
  fillList($("facts"), s.facts, (f) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "k", (f.subject === "navi" ? "ナビの" : "あなたの") + f.key.replace(/_/g, " ") + ": "), f.value);
    if (f.previous && f.previous.length) frag.append(" ", el("span", "prev", "(前: " + f.previous.slice(-1)[0] + ")"));
    return frag;
  });
  fillList($("mistakes"), s.mistakes, (m) => {
    const frag = document.createDocumentFragment();
    frag.append(m.pattern + " ×" + Math.round(m.count) + ": ", el("span", "wrong", m.wrong), " → ", el("span", "right", m.right));
    return frag;
  });
  fillList($("episodes"), (s.episodes || []).slice().reverse(), (e) => e.summary);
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
    const j = await sendJSON("POST", "/api/sleep");
    if (!j.ok) toast("整理する新しい会話がまだありません。");
    await load();
  } catch (e) { toast("失敗しました: " + e.message); }
  b.disabled = false;
  b.textContent = "いま眠らせる(記憶を整理)";
});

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
