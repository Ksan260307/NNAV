/* QR コードの行き先(pair.html)。# から後ろの合言葉は、サーバにも記録にも送られない。アプリに渡すだけ */
"use strict";
(() => {
  const m = /^#k=([\w-]{20,64})$/.exec(location.hash);
  const say = document.getElementById("say"), open = document.getElementById("open");
  history.replaceState(null, "", location.pathname);      // 履歴に合言葉を残さない
  if (!m) { say.textContent = "PC の会話画面の 📱 に出る QR コードを、もう一度読み取ってください。"; return; }
  if (!/Android/.test(navigator.userAgent)) { say.textContent = "ナビのアプリを入れた Android のスマホで開いてください。"; return; }
  say.textContent = "アプリを入れてから、下のボタンを押してください。";
  open.href = `intent://pair?k=${m[1]}&at=${location.host}#Intent;scheme=navitalk;package=io.github.ksan260307.nnav;end`;
  open.hidden = false;
})();
