/* PC とつながるまでの案内。つながったら、PC の画面へ進む。
 * # の後ろ: why=もどり先(例 #away=/learn.html)。why は away(つながらない)か key(合言葉が変わった) */
"use strict";
(() => {
  const phone = window.NaviPhone;
  const $ = (id) => document.getElementById(id);
  const AGAIN = 5000;
  const info = JSON.parse(phone.info());
  const [, why, at] = /^#(\w+)=?(.*)$/.exec(location.hash) || ["", "", ""];
  let next = "/";
  try { next = decodeURIComponent(at || "/"); } catch { /* 読めない行き先なら、会話画面へ */ }
  if (!/^\/(?![/\\]|__app)/.test(next)) next = "/";
  let timer = 0, checking = false, asleep = false;

  const show = (name) => { for (const s of document.querySelectorAll("section")) s.hidden = s.id !== name; };

  function check(quiet) {
    clearTimeout(timer);
    if (checking || asleep) return;
    checking = true;
    if (!quiet) show("wait");
    phone.check();
  }
  function checked(result) {
    checking = false;
    if (!result) { location.replace(next); return; }
    if (result === "key") { show("key"); return; }
    show("away");
    timer = setTimeout(() => check(true), AGAIN);      // つながるようになったら、自動で開く
  }

  window.NaviApp = Object.freeze({
    on(ev, m) {
      if (ev === "check") checked(m.why);
      else if (ev === "search") {
        $("search").disabled = false;
        $("found").textContent = m.found ? "見つかりました。" : "見つかりませんでした。PC でナビが動いているか、確かめてください。";
        if (m.found) check();
      } else if (ev === "pause") { asleep = true; clearTimeout(timer); }
      else if (ev === "resume") { asleep = false; if (info.paired && $("key").hidden) check(!$("away").hidden); }
    },
    back: () => false,
  });

  for (const id of ["camera", "camera2"]) $(id).addEventListener("click", () => { if (!phone.camera()) alert("カメラのアプリを開いて、QR コードを読み取ってください。"); });
  for (const id of ["again", "again2"]) $(id).addEventListener("click", () => { checking = false; check(); });
  $("panel").hidden = !info.panel;
  $("panel").addEventListener("click", () => phone.panel());
  $("search").addEventListener("click", () => { $("search").disabled = true; $("found").textContent = "さがしています…(20 秒ほど)"; phone.search(); });
  $("unpair").addEventListener("click", () => {
    if (!confirm("この PC とのつながりを消しますか?(もう一度つなぐには、QR コードを読み取ります。会話の記録は PC に残ります)")) return;
    clearTimeout(timer);
    phone.unpair();
    location.replace("start.html");
    location.reload();
  });

  phone.begin("start");
  if (!info.paired) show("new");
  else if (why === "key") show("key");
  else if (why === "away") { show("away"); timer = setTimeout(() => check(true), 1000); }
  else check();
})();
