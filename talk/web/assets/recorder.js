/* マイクの録音(会話画面・設定画面のマイクのテストで使う)。
 *
 *   * AudioWorklet で 16kHz の音をそのまま取り出し、WAV にして Whisper へ送る
 *     (以前の MediaRecorder は Opus に圧縮していた。圧縮の影響は tools/asr_eval で確認)
 *   * 聞き取りを始める少し前(0.5 秒)の音も残しておく。ナビが話し終えた直後に話し始めても、
 *     言葉の頭が欠けない(評価: 話し始めの 0.45 秒が欠けると誤り率が大きく上がった)
 *   * 音の大きさ(レベル)を測って、メーターと「声が小さい」「音が割れている」の知らせに使う
 *   * 使うマイク(deviceId)と、ブラウザの音の加工(エコー除去・雑音除去・自動音量)を選べる
 *   * AudioWorklet が動かないとき(画面に一度も触れていない等)は MediaRecorder で録る
 */
"use strict";

const micRec = {
  supported: !!(window.AudioContext && window.AudioWorkletNode && navigator.mediaDevices),
  prerollSec: 0.5,
  maxSec: 90,
  ctx: null,
  node: null,
  src: null,
  sink: null,
  stream: null,
  track: null,
  workletReady: null,
  chunks: [],          // Float32Array の列
  base: 0,             // chunks[0] の先頭が、通算で何サンプル目か
  total: 0,            // 通算のサンプル数
  rate: 16000,
  seg: null,           // 録音中の区間 { start, maxDb, clipped, samples }
  fallback: null,      // MediaRecorder で録っているとき { recorder, chunks, done }
  onLevel: null,       // (db, peak) => void  約 0.13 秒ごと
  floorDb: -60,        // まわりの雑音の大きさ(ゆっくり上がり、すぐ下がる)
  lastVoiceAt: 0,      // 最後に声らしい音があった時刻 (performance.now)
  ttsActive: false,    // ナビの声が流れている
  quietFrom: 0,        // ナビの声が終わった位置(これより前は録音に含めない: ナビの声の残りを拾わない)

  get device() { return store.get("micDevice", ""); },
  get raw() { return store.get("micRaw", false); },

  /** マイクを開く(開いていればそのまま)。使うトラックを返す。 */
  async open() {
    if (this.track && this.track.readyState === "live") return this.track;
    const audio = { channelCount: 1, echoCancellation: !this.raw, noiseSuppression: !this.raw,
      autoGainControl: !this.raw };
    if (this.device) audio.deviceId = { exact: this.device };
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio });
    } catch (e) {
      if (!this.device || !/Overconstrained|NotFound/.test(e.name)) throw e;
      delete audio.deviceId;                 // 選んだマイクが外されていたら、いつものマイクで
      stream = await navigator.mediaDevices.getUserMedia({ audio });
    }
    this.stream = stream;
    this.track = stream.getAudioTracks()[0];
    this.chunks = [];
    this.base = this.total;
    if (this.supported) {
      try {
        if (!this.ctx || this.ctx.state === "closed") {
          this.ctx = new AudioContext({ sampleRate: 16000 });
          this.workletReady = null;
        }
        if (!this.workletReady) this.workletReady = this.ctx.audioWorklet.addModule("assets/pcm-worklet.js");
        await this.workletReady;
        this.src = this.ctx.createMediaStreamSource(stream);
        this.node = new AudioWorkletNode(this.ctx, "pcm-capture");
        this.node.port.onmessage = (e) => this.push(e.data);
        this.sink = this.ctx.createGain();
        this.sink.gain.value = 0;              // 音は鳴らさない(処理を動かすためだけにつなぐ)
        this.src.connect(this.node).connect(this.sink).connect(this.ctx.destination);
        this.rate = this.ctx.sampleRate;
        if (this.ctx.state !== "running") await this.ctx.resume().catch(() => {});
      } catch (e) {
        console.warn("AudioWorklet を使えません。MediaRecorder で録音します", e);
        this.supported = false;
      }
    }
    return this.track;
  },

  /** 届いた音を貯める。録音していないときは、話し始めの前の分(+1 秒)だけ残す。 */
  push(buf) {
    this.chunks.push(buf);
    this.total += buf.length;
    let sum = 0, peak = 0;
    for (let i = 0; i < buf.length; i++) { const v = buf[i]; sum += v * v; const a = v < 0 ? -v : v; if (a > peak) peak = a; }
    const db = 10 * Math.log10(sum / buf.length + 1e-12);
    this.floorDb = Math.min(db, this.floorDb + 0.3);
    const voiced = db > Math.max(-50, this.floorDb + 12);
    if (voiced) this.lastVoiceAt = performance.now();
    if (this.seg) {
      if (voiced) this.seg.voiced++;
      this.seg.maxDb = Math.max(this.seg.maxDb, db);
      if (peak > 0.985) this.seg.clipped++;
      this.seg.blocks++;
    }
    if (this.onLevel) this.onLevel(db, peak);
    const keepFrom = this.seg ? Math.max(this.seg.start, this.total - this.maxSec * this.rate)
      : this.total - (this.prerollSec + 1) * this.rate;
    while (this.chunks.length && this.base + this.chunks[0].length <= keepFrom) {
      this.base += this.chunks.shift().length;
    }
    if (this.seg && this.seg.start < this.base) this.seg.start = this.base;
  },

  /** 直近 ms ミリ秒に声らしい音があったか(「話し終えた」の判断に使う) */
  voiceWithin(ms) { return this.live() && performance.now() - this.lastVoiceAt < ms; },

  /** 録音中の区間で、声らしい音があった秒数 */
  voicedSec() { return this.seg ? this.seg.voiced * 2048 / this.rate : 0; },

  /** 動いている(音が届いている)か */
  live() { return this.supported && this.ctx && this.ctx.state === "running" && !!this.node; },

  /** ナビの声が流れ始めた / 終わった(会話画面の tts.onState から) */
  noteTts(speaking) {
    this.ttsActive = speaking;
    if (!speaking) this.quietFrom = this.total + Math.round(0.15 * this.rate);
  },

  /** 録音を始める(0.5 秒前から。ただしナビの声が終わる前までは戻らない)。 */
  begin() {
    // 画面に触れる前に開いたときは止まっている。次の聞き取りから使えるよう、ここで動かしておく
    if (this.ctx && this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    if (this.live()) {
      const pre = this.ttsActive ? this.total
        : Math.max(this.base, this.total - Math.round(this.prerollSec * this.rate), this.quietFrom);
      this.seg = { start: Math.min(pre, this.total), maxDb: -120, clipped: 0, blocks: 0, voiced: 0 };
      return;
    }
    this.beginRecorder();
  },

  beginRecorder() {
    if (!this.stream || !window.MediaRecorder) return;
    const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "";
    const r = new MediaRecorder(this.stream, mime ? { mimeType: mime, audioBitsPerSecond: 64000 } : undefined);
    const fb = { recorder: r, chunks: [] };
    fb.done = new Promise((resolve) => {
      r.ondataavailable = (e) => { if (e.data.size) fb.chunks.push(e.data); };
      r.onstop = () => resolve(new Blob(fb.chunks, { type: r.mimeType || "audio/webm" }));
    });
    r.start(250);
    this.fallback = fb;
  },

  /** 録音を止めて { blob, maxDb, clipRatio, sec } を返す(録っていなければ null)。 */
  async end() {
    if (this.fallback) {
      const fb = this.fallback;
      this.fallback = null;
      if (fb.recorder.state === "recording") fb.recorder.stop();
      const blob = await fb.done;
      return { blob, maxDb: null, clipRatio: null, sec: null };
    }
    const seg = this.seg;
    this.seg = null;
    if (!seg) return null;
    const n = this.total - seg.start;
    if (n <= 0) return null;
    const pcm = new Float32Array(n);
    let pos = 0, idx = this.base;
    for (const c of this.chunks) {
      const from = Math.max(0, seg.start - idx);
      if (from < c.length) {
        const part = c.subarray(from);
        pcm.set(part.subarray(0, Math.min(part.length, n - pos)), pos);
        pos += Math.min(part.length, n - pos);
      }
      idx += c.length;
      if (pos >= n) break;
    }
    return { blob: this.wav(pcm.subarray(0, pos)), maxDb: seg.maxDb, clipRatio: seg.blocks ? seg.clipped / seg.blocks : 0,
      sec: pos / this.rate };
  },

  /** 録音を捨てる */
  cancel() {
    this.seg = null;
    if (this.fallback) {
      try { this.fallback.recorder.stop(); } catch { /* 停止済み */ }
      this.fallback = null;
    }
  },

  /** 16bit モノラルの WAV */
  wav(pcm) {
    const buf = new ArrayBuffer(44 + pcm.length * 2);
    const v = new DataView(buf);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    str(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE");
    str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, this.rate, true); v.setUint32(28, this.rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    str(36, "data"); v.setUint32(40, pcm.length * 2, true);
    for (let i = 0; i < pcm.length; i++) {
      const s = Math.max(-1, Math.min(1, pcm[i]));
      v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return new Blob([buf], { type: "audio/wav" });
  },

  /** マイクを手放す(録音中の表示も消える) */
  close() {
    this.cancel();
    try { if (this.src) this.src.disconnect(); } catch { /* 切断済み */ }
    try { if (this.node) this.node.disconnect(); } catch { /* 切断済み */ }
    this.src = this.node = null;
    if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
    this.stream = this.track = null;
    this.chunks = [];
    this.base = this.total;
  },

  /** 使えるマイクの一覧(名前はマイクを一度許可したあとでないと出ない) */
  async devices() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return [];
    const all = await navigator.mediaDevices.enumerateDevices();
    return all.filter((d) => d.kind === "audioinput");
  },
};
