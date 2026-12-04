/* 複数のナビ: 切り替える・作る・消す(会話・成長・設定の画面で使う。サーバは talk/navis.py)。
 *
 *   naviPicker.mount(button)        ボタンを押すと、ナビの一覧と「新しいナビ」を出す
 *   naviPicker.renderManager(box)   設定画面の「ナビ」の欄(一覧・作る・消す)
 *   naviPicker.paint(el, hue)       ナビの色(アバターの色合い)
 * ナビを切り替えたら、画面を読み込み直す(会話・記憶・設定・声がナビごとに違うので)。
 */
"use strict";

const naviPicker = {
  data: null,
  pop: null,

  async load() {
    this.data = await getJSON("/api/navis");
    return this.data;
  },

  paint(target, hue) {
    if (target) target.style.filter = hue ? `hue-rotate(${hue}deg)` : "";
  },

  dot(hue) {
    const d = el("span", "navi-dot");
    this.paint(d, hue);
    return d;
  },

  meta(n) {
    const parts = [`${n.stage_name || n.stage}${n.stars ? ` ★${n.stars}` : ""}・${n.turns} 往復`];
    if (n.closeness_ja) parts.push(`${n.closeness_ja}・話した日 ${n.days || 0} 日`);
    if (n.last) {
      const d = new Date(n.last * 1000);
      parts.push(`最後に話した日 ${d.getMonth() + 1}/${d.getDate()}`);
    }
    return parts.join(" ・ ");
  },

  async select(id) {
    try {
      await sendJSON("POST", `/api/navis/${encodeURIComponent(id)}/select`, {});
      location.reload();
    } catch (e) { toast("切り替えられませんでした: " + e.message, 5000); }
  },

  async create(form) {
    const name = form.querySelector("[name=name]").value.trim();
    if (!name) { toast("名前を書いてください"); return; }
    const preset = form.querySelector("[name=preset]").value;
    const copyUser = form.querySelector("[name=copy]").checked;
    const b = form.querySelector("button[type=submit]");
    b.disabled = true;
    try {
      await sendJSON("POST", "/api/navis", { name, preset, copy_user: copyUser });
      toast(`「${name}」を作りました`);
      location.reload();
    } catch (e) { toast("作れませんでした: " + e.message, 5000); b.disabled = false; }
  },

  /** 新しいナビの入力欄(名前・性格のプリセット・あなたのことを引き継ぐか) */
  createForm(presets) {
    const form = el("form", "navi-new");
    const name = el("input");
    name.name = "name";
    name.type = "text";
    name.maxLength = 40;
    name.placeholder = "新しいナビの名前(例: Luna)";
    name.setAttribute("aria-label", "新しいナビの名前");
    const sel = el("select");
    sel.name = "preset";
    sel.setAttribute("aria-label", "性格");
    sel.appendChild(Object.assign(el("option", "", "性格: ふつう(あとで設定画面で決める)"), { value: "" }));
    for (const p of presets) sel.appendChild(Object.assign(el("option", "", `性格: ${p.label} — ${p.desc}`), { value: p.id }));
    const copy = el("label", "check small");
    const cb = el("input");
    cb.type = "checkbox";
    cb.name = "copy";
    cb.checked = true;
    copy.append(cb, " あなたについて(名前・英語のレベルなど)と聞き取りの辞書を引き継ぐ");
    const go = el("button", "chip-btn primary-chip", "作って切り替える");
    go.type = "submit";
    form.append(name, sel, copy, go,
      el("p", "muted small", "ナビごとに、会話・記憶・成長・性格・声が別になります。学習(カード・XP)はどのナビとも共通です。"));
    form.addEventListener("submit", (e) => { e.preventDefault(); this.create(form); });
    return form;
  },

  list(data, onPick) {
    const ul = el("ul", "navi-list");
    for (const n of data.navis) {
      const li = el("li", "navi-item" + (n.current ? " current" : ""));
      const b = el("button", "navi-row");
      b.type = "button";
      const text = el("span", "navi-text");
      text.append(el("strong", "", n.name + (n.current ? "(いま話しているナビ)" : "")), el("span", "muted small", this.meta(n)));
      b.append(this.dot(n.hue), text);
      if (n.current) b.disabled = true;
      else b.addEventListener("click", () => onPick(n));
      li.appendChild(b);
      ul.appendChild(li);
    }
    return ul;
  },

  /** 一覧のポップアップ(会話・成長の画面の名前のボタン) */
  async mount(button) {
    if (!button) return;
    button.setAttribute("aria-haspopup", "true");
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (this.pop) { this.close(); return; }
      let data;
      try { data = await this.load(); } catch (err) { toast("ナビの一覧を読めませんでした: " + err.message); return; }
      const pop = el("div", "navi-pop");
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "ナビを切り替える");
      pop.append(el("div", "navi-pop-head", "ナビを切り替える"), this.list(data, (n) => this.select(n.id)));
      if (data.navis.length < data.max) {
        const det = el("details", "navi-add");
        det.appendChild(el("summary", "", "＋ 新しいナビを作る"));
        det.appendChild(this.createForm(data.presets));
        det.addEventListener("toggle", () => { if (det.open) det.querySelector("input").focus(); });
        pop.appendChild(det);
      }
      const manage = el("a", "small", "ナビの管理(消す・性格や声を変える)→");
      manage.href = "settings.html#sec-navis";
      pop.appendChild(manage);
      pop.addEventListener("click", (ev) => ev.stopPropagation());
      document.body.appendChild(pop);
      const r = button.getBoundingClientRect();
      pop.style.top = `${r.bottom + 6}px`;
      pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - pop.offsetWidth - 8))}px`;
      this.pop = pop;
      button.setAttribute("aria-expanded", "true");
      this.button = button;
    });
    document.addEventListener("click", () => this.close());
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") this.close(); });
  },

  close() {
    if (!this.pop) return;
    this.pop.remove();
    this.pop = null;
    if (this.button) this.button.setAttribute("aria-expanded", "false");
  },

  /** 設定画面の「ナビ」の欄 */
  async renderManager(box) {
    let data;
    try { data = await this.load(); } catch (e) { box.replaceChildren(el("p", "muted small", "読み込めませんでした: " + e.message)); return; }
    box.replaceChildren();
    const ul = el("ul", "navi-list manage");
    for (const n of data.navis) {
      const li = el("li", "navi-item" + (n.current ? " current" : ""));
      const text = el("div", "navi-text");
      text.append(el("strong", "", n.name + (n.current ? "(いま話しているナビ)" : "")),
        el("span", "muted small", this.meta(n) + (n.voice ? ` ・ 声: ${n.voice}` : "")));
      li.append(this.dot(n.hue), text);
      const row = el("div", "row-chips");
      if (!n.current) {
        const s = el("button", "chip-btn", "切り替える");
        s.type = "button";
        s.addEventListener("click", () => this.select(n.id));
        row.appendChild(s);
      }
      if (n.deletable) {
        const d = el("button", "chip-btn danger-chip", "消す");
        d.type = "button";
        d.addEventListener("click", async () => {
          if (!confirm(`「${n.name}」を消します。会話・記憶・成長はゴミ箱(talk_data/navis/.trash)に移ります。よろしいですか?`)) return;
          try { await sendJSON("POST", `/api/navis/${encodeURIComponent(n.id)}/delete`, {}); toast(`「${n.name}」を消しました`); this.renderManager(box); }
          catch (e) { toast("消せませんでした: " + e.message, 5000); }
        });
        row.appendChild(d);
      }
      li.appendChild(row);
      ul.appendChild(li);
    }
    box.appendChild(ul);
    if (data.navis.length < data.max) {
      box.append(el("h3", "", "新しいナビを作る"), this.createForm(data.presets));
    } else {
      box.appendChild(el("p", "muted small", `ナビは ${data.max} 体までです。`));
    }
  },
};
