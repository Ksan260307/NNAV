// 読み上げ (talk/web/assets/voice.js) の文の区切り・まとめ方・失敗の扱いを Node で確かめる。
//   node tools/voice_js_test.js
const fs = require("fs");
const vm = require("vm");
const src = fs.readFileSync(require("path").join(__dirname, "..", "talk", "web", "assets", "voice.js"), "utf8");
const sandbox = {
  window: {}, location: { pathname: "/" }, store: { get: (k, d) => d, set() {} },
  api: (p) => p, console,
};
vm.createContext(sandbox);
vm.runInContext(src + "\nthis.tts = tts;", sandbox);
const tts = sandbox.tts;
const said = [];
tts.say = (t) => said.push(t);
let ok = 0, ng = 0;
function check(name, cond, detail) { if (cond) ok++; else { ng++; console.log("FAIL", name, detail || ""); } }

// ブラウザの声: 文ごと
tts.server = null;
tts.feed("Hi! I met Mr. Smith yesterday. He said e.g. this works. ");
tts.feed("Really?");
tts.flush();
check("略語で切らない・文ごとに読む", JSON.stringify(said) === JSON.stringify(["Hi!", "I met Mr. Smith yesterday.", "He said e.g. this works.", "Really?"]), JSON.stringify(said));

// PC の声: 短い文は次とまとめる
said.length = 0;
tts.server = { id: "kokoro:af_heart" };
tts.ctx = null;
sandbox.window.AudioContext = function () {};
tts.feed("Oh! Wow. That sounds like a lot of fun. What did you do there? ");
tts.feed("Cool.");
tts.flush();
check("短い文は次の文とまとめる", JSON.stringify(said) === JSON.stringify(["Oh! Wow. That sounds like a lot of fun.", "What did you do there? Cool."]), JSON.stringify(said));

said.length = 0;
tts.feed("Yes! ");
tts.flush();
check("最後に残った短い文も読む", JSON.stringify(said) === JSON.stringify(["Yes!"]), JSON.stringify(said));

// 読み方の置き換え
tts.readings = [["Kyohei", "Kyo-hey"]];
check("読み方", tts.applyReadings("Hi Kyohei! Kyohei's turn.") === "Hi Kyo-hey! Kyo-hey's turn.", tts.applyReadings("Hi Kyohei! Kyohei's turn."));

// 失敗の扱い
tts.serverFail = "";
tts.setServerVoice({ id: "browser" });
check("ブラウザの声なら PC に頼まない", tts.server === null && tts.usingServer() === false);
tts.setServerVoice({ id: "piper:vctk:p239" });
tts.serverFail = "503"; tts.failUntil = Date.now() - 1;
check("一時的な失敗は時間がたつと PC の声に戻る", tts.usingServer() === true && tts.serverFail === "");
tts.serverFail = "not_downloaded"; tts.failUntil = 0;
check("モデルがないときは設定を変えるまで戻らない", tts.usingServer() === false);
tts.setServerVoice({ id: "piper:vctk:p240" });
check("声を変えたらもう一度 PC の声を試す", tts.usingServer() === true);
console.log(`${ok} ok, ${ng} failed`);
process.exit(ng ? 1 : 0);
