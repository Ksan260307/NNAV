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

function fillList(ul, items, render, empty = "まだありません") {
  ul.replaceChildren();
  if (!items || !items.length) { ul.appendChild(el("li", "empty", empty)); return; }
  for (const it of items) { const li = document.createElement("li"); li.append(render(it)); ul.appendChild(li); }
}

/** 一覧の × ボタン(押すと確かめてから消す)。 */
function xButton(label, title, ask, run) {
  const x = el("button", "chip-x", "×");
  x.type = "button";
  x.title = title;
  x.setAttribute("aria-label", label);
  x.addEventListener("click", () => { if (confirm(ask)) run(); });
  return x;
}

function markEl(icon, title) {
  const m = el("span", "mark", icon);
  m.title = title;
  return m;
}

// 話し方の好み(👍/👎 から学んだもの): [好きなとき, 苦手なとき]
const STYLE_JA = {
  long: ["長めの、くわしい返事", "長すぎる返事(短めにします)"],
  short: ["短く、テンポのよい返事", "短すぎる返事(もう少し話します)"],
  question: ["最後に質問してくれる返事", "質問ばかりの返事(ナビの考えも話します)"],
  teach: ["新しい表現を教わること", "表現を教えすぎること(控えめにします)"],
  self: ["ナビ自身の考えや気持ちの話", "ナビの自分の話が多すぎること"],
};
const WEEKDAY_JA = "日月火水木金土";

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

const dayStart = (t) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };

function daysAgo(ts) {
  if (!ts) return "";
  const days = Math.round((dayStart(Date.now()) - dayStart(ts * 1000)) / 86400000);
  return days <= 0 ? "今日" : days === 1 ? "昨日" : `${days} 日前`;
}
/** 「今日」「昨日」「3 日前に」(後ろに「聞いた」などを続ける形) */
const whenAgo = (ts) => { const d = daysAgo(ts); return d.endsWith("前") ? d + "に" : d; };

/** 予定の日まであと何日か(暦の日で。過ぎていれば負) */
const daysUntil = (ts) => Math.round((dayStart(ts * 1000) - dayStart(Date.now())) / 86400000);

/** 記憶を直す・忘れる・足す。できたら true。 */
async function memoryEdit(path, body, done) {
  try {
    const j = await sendJSON("POST", path, body);
    render(j.status);
    if (done) toast(done);
    return true;
  } catch (e) { toast("できませんでした: " + e.message, 5000); return false; }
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
      if (f.temporal) box.append(markEl("📅", `予定など(${whenAgo(f.first_ts)}聞きました。2 週間で忘れます)`));
      if (f.sensitive) box.append(markEl("🔒", "デリケートな話(ナビからは持ち出しません)"));
      if (f.changed_ts && Date.now() / 1000 - f.changed_ts < 7 * 86400) {
        box.append(markEl("🔄", `${whenAgo(f.changed_ts)}変わりました(ナビが「その後どう?」と聞くことがあります)`));
      }
      vals.append(box);
    }
    li.append(vals);
    const first = groups.get(k)[0];
    if (first.previous && first.previous.length) li.append(" ", el("span", "prev", "(前: " + first.previous.slice(-1)[0] + ")"));
    ul.appendChild(li);
  }
}

// ---------------------------------------------------------------------------
// 成長の段階: 条件ごとの進み具合・いちばん足りないもの・見通し・できること
// ---------------------------------------------------------------------------
const GATE_UNIT = { turns: " 回", memory: "", bond: "", days: " 日" };
const GATE_HINT = {
  turns: "たくさん話しかけてみましょう。",
  memory: "あなたのこと(好きなこと・仕事・予定など)を話すと、ナビが覚えます。",
  bond: "毎日少しずつ話したり、いい返事に 👍 を押したりすると親しくなります。",
  days: "別の日にも話しかけてみましょう(1 日に何回話しても 1 日と数えます)。",
};
/** 親密度は小数 1 けた、ほかは整数で */
const num1 = (v) => (Math.round((+v || 0) * 10) / 10).toString();
const gateVal = (key, v) => (key === "bond" ? num1(v) : String(Math.round(+v || 0)));

function setMeter(meter, ratio, text) {
  const p = Math.round(Math.max(0, Math.min(1, ratio || 0)) * 100);
  meter.setAttribute("aria-valuenow", p);
  if (text) meter.setAttribute("aria-valuetext", text);
  return p;
}

/** 段階の条件(最終段階なら、次の ★ までの条件) */
function stageGates(s) {
  if (s.next || !s.star) return { gates: s.gates || [], bottleneck: s.bottleneck, progress: s.progress, eta: s.eta_days };
  return { gates: s.star.gates || [], bottleneck: s.star.bottleneck, progress: s.star.progress, eta: s.star.eta_days };
}

function renderNext(s) {
  const bn = $("bottleneck");
  const sg = stageGates(s);
  let t;
  if (s.next) {
    t = `次の段階 Lv.${s.stage.level + 1} ${s.next.code}(${s.next.name})まで ${Math.round(s.progress * 100)}%`;
  } else if (s.star && (s.star.gates || []).length) {
    t = `最終段階です。いまは ★${s.star.n}、次の ★${s.star.n + 1} まで ${Math.round(s.star.progress * 100)}%`
      + `(話した日 ${s.star.every_days} 日・会話 ${s.star.every_turns} 回ごとに ★ が増えます)`;
  } else {
    $("nextStage").textContent = s.star ? `★${s.star.n}。いちばん深くまで育ちました。これからも、話すほど思い出と個性が増えていきます。`
      : "最終段階に到達しました。これからも、話すほど思い出と個性が増えていきます。";
    bn.hidden = true;
    return;
  }
  if (sg.eta != null) t += sg.eta <= 1 ? "。このペースなら、もうすぐです" : `。このペースなら、あと約 ${sg.eta} 日`;
  $("nextStage").textContent = t + "。";
  const g = (sg.gates || []).find((x) => x.key === sg.bottleneck);
  bn.hidden = !g;
  if (g) bn.textContent = `💡 いちばん足りないのは「${g.label}」です。${GATE_HINT[g.key] || ""}`;
}

function renderGates(s) {
  const ul = $("gates");
  ul.replaceChildren();
  const sg = stageGates(s), week = (s.today || {}).week || {};
  for (const g of sg.gates || []) {
    const li = el("li", "gate" + (g.met ? " met" : "") + (g.key === sg.bottleneck ? " low" : ""));
    const head = el("div", "gate-head");
    const unit = GATE_UNIT[g.key] || "";
    head.append(el("span", "gate-k", (g.met ? "✔ " : "") + g.label),
      el("span", "gate-v", `${gateVal(g.key, g.have)} / ${gateVal(g.key, g.need)}${unit}`));
    const meter = el("div", "meter");
    meter.setAttribute("role", "progressbar");
    meter.setAttribute("aria-label", g.label);
    meter.setAttribute("aria-valuemin", "0");
    meter.setAttribute("aria-valuemax", "100");
    const fill = el("div", "fill " + (g.met ? "met" : "s1"));
    fill.style.width = setMeter(meter, g.ratio, g.met ? "達成" : `あと ${gateVal(g.key, g.left)}${unit}`) + "%";
    meter.append(fill);
    const wk = +week[g.key] > 0 ? `・この 7 日 +${gateVal(g.key, week[g.key])}${unit}` : "";
    li.append(head, meter, el("span", "gate-sub", (g.met ? "達成" : `あと ${gateVal(g.key, g.left)}${unit}`) + wk));
    ul.appendChild(li);
  }
}

/** 今日の伸び(前に話した日の終わりから) */
function renderToday(s) {
  const t = s.today || {}, d = t.delta, line = $("todayLine");
  const parts = [];
  if (d && t.talked) {
    if (d.turns > 0) parts.push(`会話 +${d.turns}`);
    if (d.memory > 0) parts.push(`覚えたこと +${d.memory}`);
    if (d.bond > 0) parts.push(`親密度 +${num1(d.bond)}`);
  }
  line.hidden = !parts.length;
  line.textContent = parts.length ? `📈 今日の伸び: ${parts.join("・")}(今日も話した日に数えました)` : "";
}

function renderAbilities(s) {
  const ul = $("abilities");
  ul.replaceChildren();
  const list = s.abilities || [];
  for (const a of list) {
    const li = el("li", a.off ? "off" : a.unlocked ? "on" : "locked");
    li.append(el("span", "ab-icon", a.off ? "⏸" : a.unlocked ? "✔" : "🔒"), el("span", "", a.ja));
    if (a.off) li.append(el("span", "ab-note", "設定でオフ"));
    else if (!a.unlocked) li.append(el("span", "ab-note", `Lv.${a.level} から`));
    else if (a.used_n > 0) li.append(el("span", "ab-note", `最近: ${daysAgo(a.used_ts)}・${a.used_n} 回`));
    ul.appendChild(li);
  }
  const on = list.filter((a) => a.unlocked && !a.off).length;
  $("abilitiesCount").textContent = list.length ? `(${on} / ${list.length})` : "";
}

function renderLadder(s) {
  const reached = new Map((s.stage_history || []).map((h) => [h.level, h.ts]));
  const ladder = $("ladder");
  ladder.replaceChildren();
  for (const st of s.stages) {
    const done = st.level < s.stage.level, now = st.level === s.stage.level;
    const li = el("li", done ? "done" : now ? "now" : "locked");
    const head = el("div", "ladder-head");
    head.append(el("span", "ab-icon", done || now ? "🔓" : "🔒"), el("strong", "", `Lv.${st.level} ${st.code}`), " ", st.name);
    if (reached.get(st.level)) head.append(" ", el("span", "muted small", `${shortDate(reached.get(st.level))} に到達`));
    else if (now) head.append(" ", el("span", "muted small", "いまここ"));
    li.append(head, el("div", "muted small", st.note));
    if (st.level > 0) {
      li.append(el("div", "ladder-sub", `条件: 会話 ${st.need_turns} 回・覚えたこと ${st.need_memory}・`
        + `親密度 ${st.need_bond}・話した日 ${st.need_days} 日`));
    }
    if ((st.abilities || []).length) li.append(el("div", "ladder-sub", "できるようになること: " + st.abilities.join("、")));
    ladder.appendChild(li);
  }
  const rule = s.star_rule || { days: 10, turns: 100, max: 10 };
  const li = el("li", s.star ? "now" : "locked");
  const head = el("div", "ladder-head");
  head.append(el("span", "ab-icon", s.star ? "⭐" : "🔒"), el("strong", "", `★1〜★${rule.max}`), " NAVI のあと");
  if (s.star) head.append(" ", el("span", "muted small", `いまは ★${s.star.n}`));
  li.append(head, el("div", "ladder-sub", `話した日 +${rule.days} 日・会話 +${rule.turns} 回ごとに ★ が 1 つ増えます(★${rule.max} まで)。`));
  ladder.appendChild(li);
}

function renderStage(s) {
  $("stageBadge").textContent = `Lv.${s.stage.level} ${s.stage.code}` + (s.star && s.star.n ? ` ★${s.star.n}` : "");
  $("stageName").textContent = s.stage.name;
  $("stageNote").textContent = s.stage.note + (s.stage.since && s.stage.level > 0
    ? `(${shortDate(s.stage.since)} にこの段階になりました)` : "");
  const sg = stageGates(s);
  $("progress").setAttribute("aria-label", s.next || !s.star ? "次の段階まで" : "次の ★ まで");
  $("progressBar").style.width = setMeter($("progress"), sg.progress, `${Math.round(sg.progress * 100)}%`) + "%";
  renderNext(s);
  renderGates(s);
  renderToday(s);
  renderAbilities(s);
  renderLadder(s);
}

// 覚えたことの内訳(タイルの小さい字と、カーソルを合わせたときの説明)
const MEMORY_PARTS_JA = { facts: ["あなた", "あなたについて知ったこと"], episodes: ["思い出", "思い出(日ごとの会話のまとめ)"],
  traits: ["個性", "ナビの個性・好み"], mistakes: ["ミス", "あなたのミスの記録(2 つで 1)"],
  expressions: ["表現", "教わった・使えた表現(3 つで 1)"], moments: ["名場面", "ふたりの名場面"] };
const partJa = (k, i) => (MEMORY_PARTS_JA[k] || [k, k])[i];

function renderTiles(s) {
  const box = $("statTiles");
  box.replaceChildren();
  const tile = (k, v, sub, title) => {
    const t = el("div", "tile");
    t.append(el("span", "k", k), el("span", "v", v));
    if (sub) t.append(el("span", "tile-sub", sub));
    if (title) t.title = title;
    box.appendChild(t);
  };
  const met = s.met || {};
  const parts = Object.entries(s.memory_parts || {}).filter(([, v]) => v > 0);
  tile("会話", `${s.turns} 回`, met.talk_days ? `${met.talk_days} 日話しました` : "");
  tile("覚えたこと", String(s.memory_size),
    parts.length ? parts.sort((a, b) => b[1] - a[1]).slice(0, 2).map(([k, v]) => `${partJa(k, 0)} ${v}`).join("・") : "",
    parts.length ? "内訳\n" + parts.map(([k, v]) => `${partJa(k, 1)}: ${v}`).join("\n") : "");
  tile("親密度", num1((s.bond || {}).value ?? s.mood.bond), (s.closeness || {}).ja || "");
  tile("出会って", `${met.days || 0} 日`, met.first_ts ? `${shortDate(met.first_ts)} から` : "まだ話していません");
  tile("気分", s.mood.label, s.mood.reason_ja || "");
  tile("あなたの英語", s.level === "unknown" ? "-" : s.level, s.level === "unknown" ? "話すとわかります" : "最近の会話から");
}

// ---------------------------------------------------------------------------
// ふたりの関係: 親しさ・出会ってから・記念日・誕生日・親密度の増え方
// ---------------------------------------------------------------------------
function longDate(ts) {
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`;
}

function renderRelation(s) {
  const c = s.closeness || {};
  $("closeName").textContent = c.ja ? `💞 ${c.ja}` : "-";
  const steps = c.max_index ? "●".repeat(c.index + 1) + "○".repeat(c.max_index - c.index) : "";
  $("closeSteps").textContent = steps;
  $("closeSteps").title = steps ? `親しさ ${c.index + 1} / ${c.max_index + 1}` : "";
  const need = [];
  if (c.left > 0) need.push(`親密度あと ${num1(c.left)}`);
  if (c.days_left > 0) need.push(`話した日あと ${c.days_left} 日`);
  const nextText = !c.next_ja ? "いちばん深い親しさです"
    : `次は「${c.next_ja}」` + (need.length ? `(${need.join("・")})` : "");
  $("closeBar").style.width = setMeter($("closeMeter"), c.next_ja ? c.ratio : 1, nextText) + "%";
  const eta = c.next_ja && c.eta_days != null ? (c.eta_days <= 1 ? "このペースなら、もうすぐです。" : `このペースなら、あと約 ${c.eta_days} 日。`) : "";
  $("closeNext").textContent = nextText + "。" + eta + (c.days_left > 0 && !(c.left > 0) ? "深い親しさは、日をまたいで話すうちに育ちます。" : "")
    + "親しさに合わせて、ナビの話し方が少しずつ打ち解けます(設定した関係・丁寧さの範囲で)。";
  const reachedC = new Map((s.timeline || []).filter((e) => e.kind === "closer").map((e) => [String(e.key).slice(7), e.ts]));
  const lad = $("closeLadder");
  lad.replaceChildren();
  (s.closeness_list || []).forEach((x, i) => {
    const li = el("li", i < c.index ? "done" : i === c.index ? "now" : "locked");
    const head = el("div", "ladder-head");
    head.append(el("span", "ab-icon", i <= c.index ? "💞" : "🔒"), el("strong", "", x.ja));
    if (reachedC.get(x.key)) head.append(" ", el("span", "muted small", `${shortDate(reachedC.get(x.key))} から`));
    else if (i === c.index) head.append(" ", el("span", "muted small", "いまここ"));
    li.append(head);
    if (i > 0) li.append(el("div", "ladder-sub", `条件: 親密度 ${x.at}・話した日 ${x.days} 日`));
    lad.appendChild(li);
  });

  const met = s.met || {}, rows = [];
  rows.push(["出会った日", met.first_ts ? `${longDate(met.first_ts)}(${met.days} 日前)・話した日 ${met.talk_days} 日` : "まだ話していません"]);
  const an = s.next_anniversary;
  if (an) rows.push(["次の記念日", `出会って ${an.days} 日(${an.in === 0 ? "今日" : `あと ${an.in} 日`})`]);
  const bd = s.birthday;
  rows.push(["あなたの誕生日", bd ? `${bd.month}/${bd.day}(${bd.in === 0 ? "今日です 🎂" : `あと ${bd.in} 日`})`
    : "まだ知りません(話すと覚えて、当日にお祝いします)"]);
  if (met.talk_days) {
    rows.push(["続けて話した日", `${met.streak || 0} 日(いちばん長く続いたのは ${met.best_streak || 0} 日)`]);
    const gap = met.usual_gap;
    rows.push(["この 30 日", `${met.recent_days || 0} 日話しました` + (gap == null ? ""
      : gap <= 1 ? "(ふだんは毎日のように)" : `(ふだんは ${num1(gap)} 日ごとくらい)`)]);
  }
  const wd = met.weekdays || [];
  if (wd.length) rows.push(["よく話す曜日", wd.map((i) => WEEKDAYS[i]).join("・") + " 曜日"]);
  const hours = s.usual_hours || [];
  if (hours.length) rows.push(["よく話す時間", hours.map((h) => `${h} 時台`).join("・")]);
  const ul = $("relFacts");
  ul.replaceChildren();
  for (const [k, v] of rows) {
    const li = el("li", "fact-row");
    li.append(el("span", "k", k), el("span", "", v));
    ul.appendChild(li);
  }
  renderCalendar(s);
  renderBond(s.bond || {});
}

const WEEKDAYS = ["月", "火", "水", "木", "金", "土", "日"];
/** 話した日のカレンダー(12 週・月曜はじまり。■ が話した日) */
function renderCalendar(s) {
  const cal = s.calendar || {}, box = $("talkCal");
  box.replaceChildren();
  if (!cal.start) { $("calNote").textContent = ""; return; }
  const on = new Set(cal.days || []);
  const start = new Date(cal.start + "T00:00:00");
  const pad = (v) => String(v).padStart(2, "0");
  let n = 0;
  for (let i = 0; i < 84; i++) {
    const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
    const key = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    const future = key > cal.today, talked = on.has(key);
    const c = el("span", "cal-day" + (talked ? " on" : "") + (key === cal.today ? " today" : "") + (future ? " future" : ""));
    if (!future) c.title = `${d.getMonth() + 1}/${d.getDate()}(${WEEKDAYS[(d.getDay() + 6) % 7]})` + (talked ? " 話しました" : "");
    if (talked) n++;
    box.appendChild(c);
  }
  box.setAttribute("aria-label", `話した日のカレンダー: この 12 週で ${n} 日話しました`);
  $("calNote").textContent = `この 12 週で ${n} 日話しました(■ が話した日、枠が今日)。`;
}

let lastBond = null;
function renderBond(b) {
  lastBond = b;
  const labels = b.labels || {};
  const lab = (k) => labels[k] || k;
  barChart({
    chart: $("bondChart"), tip: $("bondTip"), table: $("bondTable"), days: b.days || [],
    value: (d) => d.total, fmt: num1, aria: "この 14 日に増えた親密度",
    empty: "この 14 日の記録はまだありません。話すと、日ごとに積み上がります。",
    tipRows: (d) => (d.total > 0
      ? [`親密度 +${num1(d.total)}`, ...Object.entries(d.parts).sort((x, y) => y[1] - x[1]).map(([k, v]) => `${lab(k)} +${num1(v)}`),
        ...(d.capped ? ["(1 日の目安を超えた日)"] : [])]
      : ["増えていません"]),
    columns: [["増えた親密度", (d) => num1(d.total)],
      ["内訳", (d) => Object.entries(d.parts).sort((x, y) => y[1] - x[1]).map(([k, v]) => `${lab(k)} ${num1(v)}`).join("・") || "-"]],
  });
  const parts = Object.entries(b.parts || {});
  const ul = $("bondParts");
  ul.replaceChildren();
  if (!parts.length) ul.appendChild(el("li", "empty", "まだありません"));
  const max = Math.max(0.01, ...parts.map(([, v]) => v));
  for (const [k, v] of parts) {
    const li = el("li");
    const bar = el("span", "part-bar");
    const fill = el("span", "part-fill");
    fill.style.width = Math.max(2, Math.round(v / max * 100)) + "%";
    bar.append(fill);
    li.append(el("span", "part-k", lab(k)), bar, el("span", "part-v", `+${num1(v)}`));
    ul.appendChild(li);
  }
  const today = `今日は +${num1(b.today || 0)}。`;
  $("bondToday").textContent = b.max ? "親密度は上限(100)に届きました。ここからは、話した日を重ねるほど親しさが深まります。"
    : today + (b.capped
    ? `1 日の目安(${b.cap})を超えたので、今日はここからゆっくり増えます。毎日少しずつ話すのがいちばんです。`
    : `1 日に ${b.cap} を超えると、その日はゆっくり増えるようになります。`);
}

// ---------------------------------------------------------------------------
// ふたりの歩み・ナビの日記
// ---------------------------------------------------------------------------
const EVENT_ICON = { met: "🌱", stage: "✨", closer: "💞", anniv: "🎉", birthday: "🎂", mastered: "🏆", trait: "🌿",
  moment: "📸", name: "📛", turns: "💬", star: "⭐", days: "📅", first: "🎈", streak: "🔥", vocab: "📚", bondmax: "💯" };
// 歩みの絞り込み(出来事の種類 → まとまり)
const TL_GROUPS = [["all", "すべて"], ["grow", "成長"], ["anniv", "記念日・節目"], ["first", "はじめて"], ["english", "英語"]];
const TL_GROUP_OF = { stage: "grow", star: "grow", closer: "grow", trait: "grow", bondmax: "grow", met: "anniv", anniv: "anniv",
  birthday: "anniv", turns: "anniv", days: "anniv", streak: "anniv", first: "first", name: "first", moment: "first",
  mastered: "english", vocab: "english" };
const TIMELINE_SHOWN = 8;
let timelineAll = false, timelineGroup = "all";

function renderTimeline(s) {
  const all = (s.timeline || []).slice().reverse();
  const inGroup = (e, k) => k === "all" || TL_GROUP_OF[e.kind] === k;
  const bar = $("timelineFilter");
  bar.replaceChildren();
  for (const [k, ja] of TL_GROUPS) {
    const n = all.filter((e) => inGroup(e, k)).length;
    if (k !== "all" && !n) continue;
    const b = el("button", "chip-btn" + (k === timelineGroup ? " on" : ""), `${ja} ${n}`);
    b.type = "button";
    b.setAttribute("aria-pressed", k === timelineGroup ? "true" : "false");
    b.dataset.k = k;
    b.addEventListener("click", () => {     // 描き直しても、押したボタンにフォーカスを残す
      timelineGroup = k;
      if (lastStatus) renderTimeline(lastStatus);
      const nb = [...$("timelineFilter").children].find((x) => x.dataset.k === k);
      if (nb) nb.focus();
    });
    bar.appendChild(b);
  }
  bar.hidden = all.length < 2;
  const items = all.filter((e) => inGroup(e, timelineGroup));
  const ul = $("timeline");
  ul.replaceChildren();
  if (!items.length) ul.appendChild(el("li", "empty", "まだありません(話すうちに、ふたりの出来事がここに残ります)"));
  let month = "";
  for (const e of timelineAll ? items : items.slice(0, TIMELINE_SHOWN)) {
    const d = new Date(e.ts * 1000), m = `${d.getFullYear()} 年 ${d.getMonth() + 1} 月`;
    if (m !== month) { month = m; ul.appendChild(el("li", "tl-month", m)); }
    const li = el("li");
    li.append(el("span", "tl-icon", EVENT_ICON[e.kind] || "・"), el("span", "ep-date", shortDate(e.ts)));
    if (e.day_n) li.append(el("span", "tl-day", `${e.day_n} 日目`));
    li.append(e.ja);
    ul.appendChild(li);
  }
  const more = $("timelineMore");
  more.hidden = items.length <= TIMELINE_SHOWN;
  more.textContent = timelineAll ? "最近のものだけ見る" : `もっと見る(全 ${items.length} 件)`;
}

function renderDiary(s) {
  fillList($("growthNotes"), (s.growth_notes || []).slice().reverse(), (n) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "ep-date", shortDate(n.ts)));
    if (n.level != null) frag.append(el("span", "badge", `Lv.${n.level}`), " ");
    frag.append(n.text);
    return frag;
  }, "まだありません(眠って記憶を整理すると書きます)");
  const dreamsOn = (s.abilities || []).find((a) => a.key === "dreams");
  fillList($("dreams"), (s.dreams || []).slice().reverse(), (d) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "ep-date", shortDate(d.ts)), d.text);
    if (d.told) frag.append(markEl("💬", "この夢の話を、あなたにしました"));
    return frag;
  }, dreamsOn && !dreamsOn.unlocked ? `Lv.${dreamsOn.level} になると、眠ったときに夢を見ます` : "まだ見ていません(眠ると、ときどき夢を見ます)");
  fillList($("proactiveLog"), (s.proactive_log || []).slice().reverse(), (p) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "ep-date", shortDate(p.ts)));
    if (p.kind_ja) frag.append(el("span", "tag-kind", p.kind_ja), " ");
    frag.append(p.text);
    if (p.answered) frag.append(markEl("✔", "あなたが返事をしてくれました"));
    return frag;
  }, "まだありません(Lv.3 から予定を聞きに来て、Lv.4 からは自分から話しかけます)");
  const ps = s.proactive_stats || {};
  $("proactiveStats").textContent = ps.n ? `話しかけた ${ps.n} 回のうち ${ps.answered} 回に返事をくれました。`
    + "返事のないことが続くと間をあけ、「おやすみ」「またね」のあとは話しかけません。" : "";
}

// ---------------------------------------------------------------------------
// ナビの自己像と個性(種類ごと・育ち具合・固定・足す)
// ---------------------------------------------------------------------------
const TRAIT_CAT_JA = { nature: "性格", like: "好きなもの", dislike: "苦手なもの", habit: "口癖・くせ", opinion: "考え" };
const TRAIT_GRADE = { sprout: [1, "芽生えたばかり"], growing: [2, "育ってきた"], core: [3, "しっかり育った(薄れにくい)"] };
const TRAIT_SRC = { you: ["✍", "あなたが足した個性"], sleep: ["💤", "眠って記憶を整理したときに育った個性"] };

function renderSelf(s) {
  $("selfDesc").textContent = s.self_description || "まだ何者でもない。話すほど個性が育ちます。";
  const lv = $("selfLevel");
  lv.hidden = !s.self_description;
  lv.textContent = `Lv.${s.self_level || 0} のころに書いた自己像`;
  const hist = s.self_history || [];
  $("selfHistoryBox").hidden = !hist.length;
  fillList($("selfHistory"), hist.slice().reverse(), (h) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "ep-date", shortDate(h.ts)));
    if (h.level != null) frag.append(el("span", "badge", `Lv.${h.level}`), " ");
    frag.append(h.text);
    return frag;
  });
  renderTraits(s);
}

function traitChip(t, pinsFull) {
  const li = el("li", "trait" + (t.pin ? " pinned" : ""));
  const [n, gradeJa] = TRAIT_GRADE[t.grade] || TRAIT_GRADE.sprout;
  const dots = el("span", "mastery");
  dots.append(el("span", "on", "●".repeat(n)), "○".repeat(3 - n));
  dots.title = `${gradeJa}(強さ ${num1(t.v)}・${t.n} 回出てきました${t.first ? `・はじめは ${shortDate(t.first)}` : ""})`;
  dots.setAttribute("aria-label", dots.title);
  li.append(dots, el("span", "", t.text));
  const src = TRAIT_SRC[t.src];
  if (src) li.append(markEl(src[0], src[1]));
  const pin = el("button", "chip-x pin-btn" + (t.pin ? " on" : ""), "📌");
  pin.type = "button";
  pin.setAttribute("aria-pressed", t.pin ? "true" : "false");
  pin.setAttribute("aria-label", t.pin ? `${t.text} の固定を外す` : `${t.text} を固定する`);
  pin.title = t.pin ? "固定を外す(話さなければ薄れるようになります)" : pinsFull ? "固定できる数がいっぱいです" : "固定する(薄れず、消えません)";
  pin.disabled = !t.pin && pinsFull;
  pin.addEventListener("click", () => memoryEdit("/api/memory/trait/pin", { text: t.text, pinned: !t.pin },
    t.pin ? "固定を外しました" : "固定しました"));
  li.append(pin, xButton(`${t.text} を消す`, "この個性を消す", `ナビの個性「${t.text}」を消しますか?`,
    () => memoryEdit("/api/memory/trait/forget", { text: t.text }, "消しました")));
  return li;
}

function renderTraits(s) {
  const box = $("traitGroups");
  box.replaceChildren();
  const info = s.traits_info || [];
  const pins = info.filter((t) => t.pin).length, max = s.pins_max || 10;
  if (!info.length) box.appendChild(el("p", "empty", "まだありません(話すうちに、ナビの好みや口癖が芽生えます)"));
  for (const cat of Object.keys(TRAIT_CAT_JA)) {
    const items = info.filter((t) => (TRAIT_CAT_JA[t.cat] ? t.cat : "nature") === cat);
    if (!items.length) continue;
    const group = el("div", "trait-group");
    const ul = el("ul", "chips");
    for (const t of items) ul.appendChild(traitChip(t, pins >= max));
    group.append(el("h4", "", TRAIT_CAT_JA[cat]), ul);
    box.appendChild(group);
  }
  $("pinInfo").textContent = `📌 固定 ${pins} / ${max}。固定した個性は、話さなくても薄れず、新しい好みに置き換わりません。`;
}

let lastStatus = null;
function render(s) {
  lastStatus = s;
  $("naviName").textContent = s.name;
  document.title = `${s.name}の成長`;
  renderStage(s);
  renderTiles(s);
  renderRelation(s);
  renderTimeline(s);
  renderDiary(s);
  renderAbc(s);
  renderSelf(s);
  renderTaught(s);
  fillList($("adopted"), (s.adopted || []).map((a) => a.text), (t) => "🎉 " + t);
  fillList($("expressions"), s.expressions, (t) => t);
  renderFacts($("facts"), s.facts || [], "user");
  renderFacts($("naviFacts"), s.facts || [], "navi");
  fillList($("followups"), s.followups, (f) => {
    const frag = document.createDocumentFragment();
    const b = el("button", "link-btn", "もう聞かなくていい");
    b.type = "button";
    b.addEventListener("click", () => memoryEdit("/api/memory/followup/done", { id: f.id }, "わかりました"));
    frag.append(f.text, " ", el("span", "muted small", followupWhen(f)));
    if (f.wished) frag.append(markEl("📣", "予定の前に、応援の言葉をかけました"));
    frag.append(" ", b);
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
    if (m.focus) frag.append(markEl("🎯", "練習の的: ナビがこの形を使う機会を、さりげなく作ります"));
    frag.append(el("strong", "", m.pattern), ` ×${Math.max(1, Math.round(m.count))} `);
    const need = m.need || 3, streak = Math.min(m.streak || 0, need);
    const dots = el("span", "mastery");
    dots.append(el("span", "on", "●".repeat(streak)), "○".repeat(need - streak));
    dots.title = `続けて正しく使えた回数 ${streak}/${need}(${need} 回で克服)・正しく使えた合計 ${m.good || 0} 回`;
    dots.setAttribute("aria-label", dots.title);
    frag.append(dots, b);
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
    const mastered = r.how === "mastered";
    frag.append((mastered ? "🏆 " : "✅ ") + r.pattern + " ",
      el("span", "muted small", mastered ? `(克服: 続けて正しく使えました。前は「${r.wrong}」)`
        : `(しばらく出ていません。前は「${r.wrong}」)`));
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
  fillList($("moments"), (s.moments || []).slice().reverse(), (m) => {
    const frag = document.createDocumentFragment();
    frag.append(el("span", "ep-date", shortDate(m.ts)), m.text,
      xButton(`${m.text} を忘れる`, "この名場面を忘れる", "この名場面を忘れさせますか?",
        () => memoryEdit("/api/memory/moment/forget", { id: m.id }, "忘れました")));
    return frag;
  }, "まだありません(約束や、ふたりだけの冗談を覚えます)");
  renderEnglish(s);
  renderTopics(s);
  renderStyle(s.style || {});
  const info = [];
  if (s.last_sleep) info.push(`最後に眠ったのは ${daysAgo(s.last_sleep)}(${shortDate(s.last_sleep)})です。`);
  if (s.sleep_error) info.push(`前回は整理に失敗しました(${s.sleep_error})。しばらくしてから自動で試し直します。`);
  if (s.unreflected) info.push(`振り返り待ちの会話が ${s.unreflected} 件あります(会話が途切れたときに自動でやり直します)。`);
  $("sleepInfo").textContent = info.join(" ");
}

/** 予定の日付(わかれば)と、いつのことか。 */
function followupWhen(f) {
  if (!f.due) return `(${whenAgo(f.ts)}聞いた話)`;
  const n = daysUntil(f.due);
  const rel = n === 0 ? "今日" : n === 1 ? "明日" : n > 1 ? `あと ${n} 日` : n === -1 ? "昨日" : `${-n} 日前`;
  return `(${shortDate(f.due)}・${rel})`;
}

/** 教わった表現: ナビが間をあけて使い直す予定(1 日後 → 3 日後 → 1 週間後 → 2 週間後 → 1 か月後)と、やめる ×。 */
function renderTaught(s) {
  const now = Date.now() / 1000;
  fillList($("taught"), s.taught_items || [], (t) => {
    const frag = document.createDocumentFragment();
    let note, title;
    if (t.adopted) [note, title] = ["🎉", "あなたが使えました(使い直しは卒業)"];
    else if (!t.due) [note, title] = ["✔", "ナビが間をあけて使い直し終えました"];
    else {
      const n = daysUntil(t.due);
      note = t.due <= now ? "復習の時期" : "次は " + (n <= 0 ? "今日" : n === 1 ? "明日" : `${n} 日後`);
      title = (t.due <= now ? "いまが使い直しの時期です(ナビが会話でさりげなく使います)"
        : `次にナビが会話で使い直すのは ${shortDate(t.due)}`) + `。これまで ${t.seen || 0} 回使い直しました`;
    }
    const m = el("span", "muted", note);
    m.title = title;
    frag.append(t.text, " ", m, xButton(`${t.text} の使い直しをやめる`, "使い直しをやめる(一覧から外す)",
      `「${t.text}」の使い直しをやめて、一覧から外しますか?`,
      () => memoryEdit("/api/memory/taught/forget", { text: t.text }, "外しました")));
    return frag;
  });
}

/** よく話す話題(★ は話題を振るときの候補)と、短い返事が続いた話題。 */
function renderTopics(s) {
  const fav = new Set(s.favorite_topics || []);
  fillList($("topics"), s.topics, (t) => {
    const frag = document.createDocumentFragment();
    if (fav.has(t.text)) frag.append(markEl("★", "よく乗ってくる話題(ナビが話題を振るときの候補)"));
    const mood = t.s >= 0.3 ? "楽しそう" : t.s <= -0.3 ? "沈みがち" : "ふつう";
    const name = el("span", "", t.text);
    name.title = `話した回数 ${t.n}・1 回の発言 平均 ${t.w} 語・気持ち ${mood}`;
    frag.append(name, " ", el("span", "muted", `×${Math.max(1, Math.round(t.n))}`),
      xButton(`${t.text} を消す`, "この話題を消す", `話題「${t.text}」を消しますか?`,
        () => memoryEdit("/api/memory/topic/forget", { text: t.text }, "消しました")));
    return frag;
  }, "まだありません(話すと、話題ごとの乗り具合を覚えます)");
  const dull = s.dull_topics || [];
  $("dullTopics").textContent = dull.length ? `短い返事が続いた話題: ${dull.join("、")}(ナビからは深追いしません)` : "";
}

/** 話し方の好み(👍/👎 から)。 */
function renderStyle(st) {
  const ul = $("stylePrefs");
  ul.replaceChildren();
  const n = st.n || 0;
  if (n < 3) {
    ul.appendChild(el("li", "empty", `まだわかりません(👍 / 👎 が 3 回たまると学びます。いま ${n} 回)`));
    return;
  }
  const rows = [...(st.likes || []).map((k) => ["👍 好き", (STYLE_JA[k] || [k])[0]]),
    ...(st.dislikes || []).map((k) => ["👎 苦手", (STYLE_JA[k] || [k, k])[1]])];
  for (const [k, v] of rows) {
    const li = el("li", "fact-row");
    li.append(el("span", "k", k), el("span", "", v));
    ul.appendChild(li);
  }
  ul.appendChild(el("li", "empty", rows.length ? `👍 / 👎 ${n} 回から学びました` : `まだはっきりした好みはありません(👍 / 👎 ${n} 回)`));
}

// ---------------------------------------------------------------------------
// あなたの英語の伸び
// ---------------------------------------------------------------------------
function renderEnglish(s) {
  const eng = s.english || {};
  const days = eng.days || [];
  const box = $("engStats");
  box.replaceChildren();
  const tile = (k, v, sub) => {
    const t = el("div", "tile");
    t.append(el("span", "k", k), el("span", "v", v), el("span", "tile-sub", sub));
    box.appendChild(t);
  };
  const streak = eng.streak || 0;
  const talkedToday = days.length > 0 && days[days.length - 1].msgs > 0;
  tile("使った英単語", `${eng.vocab || 0} 語`, `今週 +${eng.vocab_week || 0}・今日 +${eng.vocab_today || 0}`);
  tile("続けて話した日", `${streak} 日`, talkedToday ? "今日も話しました" : `今日話すと ${streak + 1} 日目`);
  const w = eng.week_words, pw = eng.prev_week_words;
  tile("1 回の発言(今週)", w == null ? "-" : `${w} 語`,
    w == null ? "今週 3 回話すと出ます" : pw == null ? "英単語の数の平均" : `先週は ${pw} 語`);
  const msgs = (s.learner || {}).messages || 0, q = eng.q || 0;
  tile("質問した割合", msgs ? `${Math.round(q * 100)}%` : "-",
    msgs >= 10 && q < 0.1 ? "ナビにも質問してみましょう" : "あなたから聞いた発言");
  renderWordsChart(days);
  fillList($("newWords"), eng.recent_words, (x) => x, "基本の語(150 語)を超えると、新しく使った語がここに並びます");
}

/** 目盛りの間隔(1・2・5 × 10 の累乗で、4 本前後) */
function niceStep(max) {
  const raw = max / 4;
  const p = 10 ** Math.floor(Math.log10(Math.max(raw, 1)));
  return [1, 2, 5, 10].map((m) => m * p).find((v) => v >= raw);
}

/** 上の角だけ丸めた棒(下は基線にそろえる) */
function barPath(x, y, w, h, r) {
  r = Math.min(r, w / 2, h);
  const f = (v) => +v.toFixed(1);
  return `M${f(x)},${f(y + h)}V${f(y + r)}A${r},${r} 0 0 1 ${f(x + r)},${f(y)}H${f(x + w - r)}`
    + `A${r},${r} 0 0 1 ${f(x + w)},${f(y + r)}V${f(y + h)}Z`;
}

let lastDays = [];
/** この 14 日に英語で話した語数(1 系列の棒・ホバーで内訳・表でも見られる)。 */
function renderWordsChart(days) {
  lastDays = days;
  barChart({
    chart: $("wordsChart"), tip: $("wordsTip"), table: $("wordsTable"), days,
    value: (d) => d.words, has: (d) => d.msgs > 0, fmt: String, aria: "この 14 日に英語で話した語数",
    empty: "この 14 日の記録はまだありません。英語で話すと、日ごとに積み上がります。",
    tipRows: (d) => (d.msgs ? [`英語 ${d.words} 語・発言 ${d.msgs} 回`, `新しく使った語 ${d.new}`]
      .concat(d.errors || d.ok ? [`ミス ${d.errors}・正しく使えた ${d.ok}`] : []) : ["話していません"]),
    columns: [["語数", (d) => d.words], ["発言", (d) => d.msgs], ["新しい語", (d) => d.new], ["ミス", (d) => d.errors],
      ["正しく使えた", (d) => d.ok]],
  });
}

/**
 * 日ごとの 1 系列の棒グラフ(英語の語数・親密度で共用)。
 * 上の角だけ丸めた棒を基線にそろえ、数字は今日といちばん多かった日だけ。
 * ホバー(スマホはタップ)で内訳を出し、当たり判定は棒より広い「その日の列」全体。表でも見られる。
 * opt: { chart, tip, table, days: [{date, ...}], value(d), has(d)(記録のある日。省くと値 > 0), fmt(v), aria, empty,
 *        tipRows(d) → [文], columns: [[見出し, (d) → 値]] }
 */
function barChart(opt) {
  const { chart, tip, days } = opt;
  chart.replaceChildren();
  tip.hidden = true;
  if (!days.some(opt.has || ((d) => opt.value(d) > 0))) {
    chart.appendChild(el("p", "muted small", opt.empty));
    opt.table.replaceChildren();
    return;
  }
  // 画面の幅に合わせて描く(スマホでも文字が小さくならないように)
  const W = Math.max(300, Math.min(640, Math.round(chart.clientWidth || 640))), H = 190, L = 36, R = 6, T = 18, B = 24;
  const iw = W - L - R, ih = H - T - B, n = days.length, step = iw / n;
  const bw = Math.min(26, step * 0.6);
  const max = Math.max(1, ...days.map(opt.value));
  const tick = niceStep(max), top = Math.ceil(max / tick) * tick;
  const ys = (v) => T + ih - v / top * ih;
  const cx = (i) => L + step * i + step / 2;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", opt.aria);
  const mk = (tag, attrs, text, parent = svg) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    parent.appendChild(node);
    return node;
  };
  for (let v = 0; v <= top; v += tick) {
    if (v) mk("line", { x1: L, x2: L + iw, y1: ys(v), y2: ys(v), class: "grid" });
    mk("text", { x: L - 6, y: ys(v) + 4, class: "tick-label", "text-anchor": "end" }, v);
  }
  const dateOf = (d) => new Date(d.date + "T00:00:00");
  const vals = days.map(opt.value);
  const peak = vals.reduce((a, v, i) => (v > vals[a] ? i : a), 0);
  const bars = [];
  days.forEach((d, i) => {
    const dt = dateOf(d), v = vals[i];
    if ((n - 1 - i) % 2 === 0) {
      mk("text", { x: cx(i), y: H - 6, class: "tick-label", "text-anchor": "middle" },
        i === n - 1 ? "今日" : `${dt.getMonth() + 1}/${dt.getDate()}`);
    }
    if (v > 0) {
      bars[i] = mk("path", { d: barPath(cx(i) - bw / 2, ys(v), bw, ys(0) - ys(v), 4), class: "bar" });
      // 数字は今日と、いちばん多かった日だけ
      if (i === n - 1 || i === peak) mk("text", { x: cx(i), y: ys(v) - 5, class: "value-label", "text-anchor": "middle" }, opt.fmt(v));
    }
  });
  mk("line", { x1: L, x2: L + iw, y1: ys(0), y2: ys(0), class: "axis" });
  const hide = () => {
    tip.hidden = true;
    bars.forEach((b) => b && b.classList.remove("dim"));
  };
  const show = (i) => {
    const d = days[i], dt = dateOf(d);
    tip.replaceChildren(el("strong", "", `${dt.getMonth() + 1}/${dt.getDate()}(${WEEKDAY_JA[dt.getDay()]})${i === n - 1 ? " 今日" : ""}`));
    for (const r of opt.tipRows(d)) tip.appendChild(el("div", "tip-row", r));
    tip.hidden = false;
    bars.forEach((b, k) => b && b.classList.toggle("dim", k !== i));
    const rect = svg.getBoundingClientRect(), wrap = chart.getBoundingClientRect();
    const x = rect.left - wrap.left + cx(i) / W * rect.width;
    const tw = tip.offsetWidth || 200;
    tip.style.left = Math.min(Math.max(4, x > wrap.width / 2 ? x - tw - 14 : x + 14), wrap.width - tw - 4) + "px";
    tip.style.top = "4px";
  };
  // ホバーの当たり判定は、棒より広い「その日の列」全体
  days.forEach((d, i) => {
    const hit = mk("rect", { x: L + step * i, y: 0, width: step, height: H, fill: "transparent" });
    hit.addEventListener("mouseenter", () => show(i));
    hit.addEventListener("touchstart", () => show(i), { passive: true });
  });
  svg.addEventListener("mouseleave", hide);
  chart.appendChild(svg);

  // 表で見る
  const table = el("table", "data");
  const head = el("tr");
  for (const h of ["日付", ...opt.columns.map((c) => c[0])]) head.appendChild(el("th", "", h));
  table.appendChild(head);
  for (const d of days.slice().reverse()) {
    const tr = el("tr");
    const dt = dateOf(d);
    for (const c of [`${dt.getMonth() + 1}/${dt.getDate()}`, ...opt.columns.map((col) => col[1](d))]) tr.appendChild(el("td", "", String(c)));
    table.appendChild(tr);
  }
  opt.table.replaceChildren(table);
}

let resizeTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    renderWordsChart(lastDays);
    if (lastBond) renderBond(lastBond);
  }, 150);
});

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
  memoryEdit("/api/memory/fact", { subject: $("factSubject").value, key, value }, "覚えました").then((ok) => {
    if (!ok) return;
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

$("traitAdd").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("traitText").value.trim();
  if (!text) return;
  memoryEdit("/api/memory/trait/add", { text }, "📌 個性を足して固定しました").then((ok) => { if (ok) $("traitText").value = ""; });
});

$("timelineMore").addEventListener("click", () => {
  timelineAll = !timelineAll;
  if (lastStatus) renderTimeline(lastStatus);
});

/** ふたりの歩みを文字で書き出す(クリップボードへ。使えなければ選んでコピー) */
$("timelineCopy").addEventListener("click", async () => {
  if (!lastStatus) return;
  const lines = (lastStatus.timeline || []).map((e) => `${longDate(e.ts)}${e.day_n ? `(${e.day_n} 日目)` : ""} ${EVENT_ICON[e.kind] || "・"} ${e.ja}`);
  const text = `${lastStatus.name}とのふたりの歩み\n` + lines.join("\n");
  try {
    await navigator.clipboard.writeText(text);
    toast("ふたりの歩みをコピーしました");
  } catch {
    const ta = el("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand && document.execCommand("copy");
    ta.remove();
    toast(ok ? "ふたりの歩みをコピーしました" : "コピーできませんでした");
  }
});

/** ★ が増えたときの知らせ(段階のカードを光らせる) */
function celebrateStar(ev) {
  toast(`⭐ ★${ev.stars} になりました。長いお付き合いで、きずながもっと深まりました`, 8000);
  const card = $("stageCard");
  card.classList.remove("glow");
  void card.offsetWidth;
  card.classList.add("glow");
}

/** 成長した・親しくなったときの知らせ(段階のカードを少し光らせる)。 */
function celebrateStage(ev) {
  const ab = (ev.abilities || []).slice(0, 3);
  toast(`✨ 成長しました → Lv.${ev.level} ${ev.code}(${ev.name})` + (ab.length ? `。できるようになったこと: ${ab.join("、")}` : ""), 8000);
  const card = $("stageCard");
  card.classList.remove("glow");
  void card.offsetWidth;          // 続けて成長しても、もう一度光らせる
  card.classList.add("glow");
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
    if (ev.type === "stage_up") celebrateStage(ev);
    if (ev.type === "star_up") celebrateStar(ev);
    if (ev.type === "closer") toast(`💞 ナビとの親しさが「${ev.ja}」になりました`, 6000);
  };
})();
