/* 3 画面で共通: 接続先・保存・小さな部品
 * 画面はローカルサーバからも GitHub Pages からも開ける。
 * Pages(や file://)から開いたときは、この PC で動くサーバ http://127.0.0.1:8765 に接続する。
 */
"use strict";

const $ = (id) => document.getElementById(id);

const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignore */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
};

const DEFAULT_LOCAL = "http://127.0.0.1:8765";
// この画面が必要とするサーバの API の版(talk/server.py の API_VERSION と同じ値)
const API_VERSION = 17;
const RESTART_HELP = "サーバのプログラムが古いままです。サーバを動かしているターミナルで Ctrl+C を押して止め、"
  + "もう一度 python talk_main.py(いつもの起動のしかた)で起動してから、この画面を再読み込みしてください。";
const isHosted = () => location.protocol === "file:" || /\.github\.io$/.test(location.hostname);

const API_BASE = (() => {
  const saved = store.get("apiBase", "");
  if (saved) return String(saved).replace(/\/+$/, "");
  return isHosted() ? DEFAULT_LOCAL : "";
})();

const api = (path) => API_BASE + path;
// スマホのアプリ(android/)の中で開いているか。通信・マイク・声は、アプリの shim.js が受け持つ
const IN_APP = !!window.NaviApp;

async function getJSON(path) {
  const r = await fetch(api(path));
  if (!r.ok) throw new Error(await errorText(r));
  return r.json();
}

async function sendJSON(method, path, body) {
  const r = await fetch(api(path), {
    method, headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(await errorText(r));
  return r.json();
}

async function errorText(r) {
  try { const j = await r.json(); return j.detail || r.statusText; } catch { return r.statusText || String(r.status); }
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

function toast(text, ms = 3500) {
  let t = $("toast");
  if (!t) { t = el("div", "toast"); t.id = "toast"; document.body.appendChild(t); }
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, ms);
}

/** サーバに繋がるか確かめ、繋がらなければ案内を出す。
 * サーバがこの画面より古い(コードを更新したのに起動し直していない)ときは j.outdated = true と案内。 */
async function checkServer() {
  const box = $("conn");
  try {
    const j = await getJSON("/api/health");
    j.outdated = !(Number(j.api) >= API_VERSION);
    if (box) {
      box.hidden = !j.outdated;
      if (j.outdated) box.replaceChildren(el("strong", "", "サーバを起動し直してください"), el("span", "conn-help", RESTART_HELP));
    }
    return j;
  } catch (e) {
    if (box) {
      box.hidden = false;
      if (IN_APP) {
        const again = el("button", "chip-btn", "つなぎ直す");
        again.type = "button";
        again.addEventListener("click", () => location.reload());
        box.replaceChildren(el("strong", "", "PC のナビとの通信が切れました "), again);
        clearTimeout(checkServer.again);               // 戻ったら、この知らせは自分で消える
        checkServer.again = setTimeout(checkServer, 5000);
        return null;
      }
      box.replaceChildren(
        el("strong", "", "ナビのサーバに接続できません"),
        el("span", "", ` 接続先: ${API_BASE || location.origin}`),
        el("span", "conn-help", isHosted()
          ? "この画面は、あなたの PC で動くサーバに接続します。PC で python talk_main.py --backend cli を起動してから再読み込みしてください。ブラウザが「ローカル ネットワークへのアクセス」の許可を求めたら許可してください。接続先は設定画面で変えられます。"
          : "talk_main.py が動いているか確認してください。"),
      );
    }
    return null;
  }
}
