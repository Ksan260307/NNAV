package io.github.ksan260307.nnav;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.Socket;
import java.nio.charset.Charset;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * PC で動いているナビ（talk/app_link.py）とのやりとり。
 * 合言葉は送らない。合言葉から作った鍵で中身を暗号にするので、本物の PC でなければ読めず、返事も作れない。
 * Android の部品を使わないので、テスト（tools/app_link_test.py）では PC の Java でそのまま動かす。
 */
final class Link {
  static final Charset UTF8 = Charset.forName("UTF-8");
  /** つながらない / 合言葉が違う / 途中で切れた / 大きすぎる / こちらからやめた */
  static final String AWAY = "away", KEY = "key", BROKEN = "broken", BIG = "big", STOPPED = "stopped";
  private static final Pattern PLACE = Pattern.compile("(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3}):(\\d{2,5})");
  private static final Pattern HELLO = Pattern.compile("^\\{\"app\": ?\"nnav\", ?\"tickets\": ?\\[([^\\]]*)\\]");
  private static final Pattern TICKET = Pattern.compile("[0-9a-f]{50}"), ERROR = Pattern.compile("^\\{\"error\": ?\"(\\w+)\"");
  private static final int CONNECT = 2500, HELLO_WAIT = 4000, WAIT = 240000, EVENTS = 45000, FRAME = 32 * 1024 * 1024, MOST = 12_000_000, MOST_PLACES = 6;
  static final Map<String, String> NONE = Collections.emptyMap();
  private static final long TICKET_LIFE = 500_000, SURE = 15_000;          // 整理券は 10 分で切れる。15 秒以内に話せた番地は、確かめずに使う

  static final class Trouble extends Exception {
    final String kind;
    Trouble(String kind) { super(kind); this.kind = kind; }
  }
  /** やめるための取っ手。ほかの係からも呼べる。返事を待っている・読んでいる途中なら、そこで終わる */
  static final class Stop {
    private Wire c;
    private boolean on;
    private synchronized boolean hold(Wire next) { c = next; return !on; }
    synchronized boolean stopped() { return on; }
    void stop() {
      Wire now;
      synchronized (this) { on = true; now = c; c = null; }
      if (now != null) now.close();
    }
  }
  /** 番地の並び（通じた順）が変わったとき。覚えておいてもらう */
  interface Moved { void places(String list); }

  private final String word, device;
  private final Moved moved;
  private final List<String> places = new ArrayList<String>();
  private final Map<String, ArrayDeque<String[]>> tickets = new HashMap<String, ArrayDeque<String[]>>();   // 番地 → {整理券, もらった時刻}
  private final ExecutorService line = Executors.newCachedThreadPool(r -> { Thread t = new Thread(r, "link"); t.setDaemon(true); return t; });
  private long sure;

  Link(String word, String places, String device, Moved moved) {
    this.word = word;
    this.device = device.replaceAll("[\\x00-\\x1f]", " ");
    this.moved = moved;
    this.places.addAll(places(places));
  }

  // ───────── 番地 ─────────
  /** 家の中か Tailscale の番地だけを通す。ほかは空にする */
  static String clean(String place) {
    Matcher m = PLACE.matcher(place == null ? "" : place.trim());
    if (!m.matches()) return "";
    int[] n = new int[5];
    for (int i = 0; i < 5; i++) n[i] = Integer.parseInt(m.group(i + 1));
    boolean home = n[0] == 10 || n[0] == 172 && n[1] >= 16 && n[1] < 32 || n[0] == 192 && n[1] == 168, tail = n[0] == 100 && n[1] >= 64 && n[1] < 128;
    if (n[1] > 255 || n[2] > 255 || n[3] > 255 || n[4] > 65535 || !home && !tail) return "";
    return n[0] + "." + n[1] + "." + n[2] + "." + n[3] + ":" + n[4];
  }
  static List<String> places(String s) {
    List<String> r = new ArrayList<String>();
    for (String p : (s == null ? "" : s).split(",")) { String c = clean(p); if (!c.isEmpty() && !r.contains(c) && r.size() < MOST_PLACES) r.add(c); }
    return r;
  }
  static boolean good(String word) { return word != null && word.matches("[\\w-]{20,64}"); }
  synchronized String places() { return String.join(",", places); }

  /** 通じた番地を先頭へ。PC が知らせてきた番地（Wi-Fi と Tailscale）も足す */
  private void met(String place, String list) {
    String now;
    synchronized (this) {
      String before = places();
      List<String> next = new ArrayList<String>();
      next.add(place);
      for (String p : places(list)) if (!next.contains(p)) next.add(p);
      for (String p : places) if (!next.contains(p) && next.size() < MOST_PLACES) next.add(p);
      places.clear();
      places.addAll(next);
      sure = System.currentTimeMillis();
      now = places();
      if (now.equals(before)) return;
    }
    moved.places(now);
  }
  private synchronized void lost() { sure = 0; }

  /** いま通じる番地。さっき話せたならそのまま。久しぶりなら、知っている番地へ一度に声をかけて、先に答えたところ */
  private String find(List<String> skip) throws Trouble {
    List<String> left;
    synchronized (this) {
      left = new ArrayList<String>(places);
      left.removeAll(skip);
      if (!left.isEmpty() && left.get(0).equals(places.get(0)) && System.currentTimeMillis() - sure < SURE && has(left.get(0))) return left.get(0);
    }
    if (left.isEmpty()) throw new Trouble(skip.isEmpty() ? AWAY : KEY);
    List<Callable<String>> calls = new ArrayList<Callable<String>>();
    for (String p : left) calls.add(() -> { keep(p, hello(p, CONNECT)); return p; });
    try { return line.invokeAny(calls, CONNECT + HELLO_WAIT, TimeUnit.MILLISECONDS); }
    catch (ExecutionException | TimeoutException e) { throw new Trouble(skip.isEmpty() ? AWAY : KEY); }
    catch (InterruptedException e) { throw new Trouble(AWAY); }
  }

  // ───────── 整理券 ─────────
  private synchronized void keep(String place, List<String> fresh) {
    ArrayDeque<String[]> q = tickets.get(place);
    if (q == null) tickets.put(place, q = new ArrayDeque<String[]>());
    for (String t : fresh) q.add(new String[]{t, String.valueOf(System.currentTimeMillis())});
    while (q.size() > 24) q.poll();
  }
  private synchronized boolean has(String place) {
    ArrayDeque<String[]> q = tickets.get(place);
    while (q != null && !q.isEmpty() && System.currentTimeMillis() - Long.parseLong(q.peek()[1]) > TICKET_LIFE) q.poll();
    return q != null && !q.isEmpty();
  }
  private synchronized String spare(String place) { return has(place) ? tickets.get(place).poll()[0] : null; }
  private synchronized void forget(String place) { tickets.remove(place); }

  private static List<String> hello(String place, int connect) throws IOException {
    try (Wire c = new Wire(place, connect, HELLO_WAIT)) {
      if (c.ask("GET", "/api/hello", "", new byte[0]) != 200) throw new IOException("not here");
      Matcher m = HELLO.matcher(c.text());
      List<String> r = new ArrayList<String>();
      if (m.find()) for (Matcher t = TICKET.matcher(m.group(1)); t.find(); ) r.add(t.group());
      if (r.isEmpty()) throw new IOException("not navi");
      return r;
    }
  }

  // ───────── 1 回きりの HTTP ─────────
  /**
   * 1 つ送って、1 つ受けて、閉じる。HttpURLConnection は、前のつながりを使い回したり、だまって送り直したり、
   * 読んでいる途中で閉じられなかったりするので、使わない。
   */
  private static final class Wire implements Closeable {
    private final Socket s = new Socket(Proxy.NO_PROXY);
    private final String place;
    InputStream in;

    Wire(String place, int connect, int wait) throws IOException {
      this.place = place;
      int k = place.indexOf(':');
      try {
        s.connect(new InetSocketAddress(place.substring(0, k), Integer.parseInt(place.substring(k + 1))), connect);
        s.setSoTimeout(wait);
        s.setTcpNoDelay(true);
      } catch (IOException | RuntimeException e) { close(); throw e; }
    }
    /** 送って、返事の番号を受け取る。本文は in から読む */
    int ask(String method, String path, String more, byte[] body) throws IOException {
      OutputStream out = s.getOutputStream();
      out.write((method + " " + path + " HTTP/1.1\r\nHost: " + place + "\r\nConnection: close\r\n" + more
          + (body.length > 0 ? "Content-Type: application/octet-stream\r\nContent-Length: " + body.length + "\r\n" : "") + "\r\n").getBytes(UTF8));
      out.write(body);
      out.flush();
      InputStream raw = new BufferedInputStream(s.getInputStream(), 16384);
      String[] first = line(raw).split(" ");
      if (first.length < 2 || !first[0].startsWith("HTTP/1.")) throw new IOException("not http");
      boolean parts = false;
      for (String h; !(h = line(raw).toLowerCase(Locale.ROOT)).isEmpty(); ) if (h.startsWith("transfer-encoding:") && h.contains("chunked")) parts = true;
      in = parts ? new Parts(raw) : raw;                                // 長さは見なくてよい。1 回ごとに閉じるので、終わりは「閉じたところ」
      try { return Integer.parseInt(first[1]); } catch (NumberFormatException e) { throw new IOException("status"); }
    }
    /** 短い返事を文にする */
    String text() throws IOException {
      byte[] b = new byte[4096];
      int n = 0;
      for (int k; n < b.length && (k = in.read(b, n, b.length - n)) > 0; ) n += k;
      return new String(b, 0, n, UTF8);
    }
    static String line(InputStream in) throws IOException {
      StringBuilder r = new StringBuilder();
      for (int c; (c = in.read()) != '\n'; ) {
        if (c < 0 || r.length() > 8192) throw new EOFException();
        if (c != '\r') r.append((char) c);
      }
      return r.toString();
    }
    /** ほかの係からも呼べる。読んでいる途中なら、すぐ終わる */
    @Override public void close() { try { s.close(); } catch (IOException e) { /* もう閉じている */ } }
  }
  /** 「長さ、中身」をくり返す形（chunked）をほどく */
  private static final class Parts extends InputStream {
    private final InputStream in;
    private int left;
    private boolean begun, over;
    Parts(InputStream in) { this.in = in; }
    @Override public int read() throws IOException { byte[] b = new byte[1]; return read(b, 0, 1) < 0 ? -1 : b[0] & 255; }
    @Override public int read(byte[] b, int at, int n) throws IOException {
      if (over) return -1;
      if (n == 0) return 0;
      if (left == 0) {
        if (begun) Wire.line(in);
        begun = true;
        try { left = Integer.parseInt(Wire.line(in).split(";")[0].trim(), 16); } catch (NumberFormatException e) { throw new IOException("chunk"); }
        if (left <= 0) { over = true; return -1; }
      }
      int k = in.read(b, at, Math.min(n, left));
      if (k < 0) throw new EOFException();
      left -= k;
      return k;
    }
  }

  // ───────── 頼む ─────────
  /** PC からの返事。data() を、null（おしまい）まで読む */
  final class Reply implements Closeable {
    final int status;
    final Map<String, String> headers = new LinkedHashMap<String, String>();
    private final Stop stop;
    private final DataInputStream in;
    private final byte[] key;
    private final String ticket;
    private int n;

    private Reply(Wire c, Stop stop, String ticket, String place) throws IOException, Trouble {
      this.stop = stop;
      this.ticket = ticket;
      key = key(word, "pc");
      in = new DataInputStream(c.in);
      byte[] b = frame();
      if (b == null) throw new Trouble(KEY);                            // 返事を開けられない。合言葉の違う PC か、なりすまし
      String[] lines = new String(b, 1, b.length - 1, UTF8).split("\n");
      if (b[0] != 'H' || lines.length < 3) throw new IOException("head");
      status = Integer.parseInt(lines[0]);
      for (int i = 3; i < lines.length; i++) { int k = lines[i].indexOf(": "); if (k > 0) headers.put(lines[i].substring(0, k).toLowerCase(Locale.ROOT), lines[i].substring(k + 2)); }
      keep(place, Collections.singletonList(lines[2]));
      met(place, lines[1]);
    }
    /** 次のかたまり。開けられなければ null */
    private byte[] frame() throws IOException {
      int size = in.readInt();
      if (size < 29 || size > FRAME) throw new IOException("size");
      byte[] b = new byte[size];
      in.readFully(b);
      return unseal(key, ticket + "/" + n++, b);
    }
    /** 本文の続き。終わりなら null。終わりのしるしの前に切れたら例外 */
    byte[] data() throws IOException {
      byte[] b = frame();
      if (b == null) throw new IOException("changed");
      if (b[0] == 'E') { close(); return null; }
      if (b[0] != 'D') throw new IOException("kind");
      return java.util.Arrays.copyOfRange(b, 1, b.length);
    }
    byte[] all() throws IOException {
      ByteArrayOutputStream o = new ByteArrayOutputStream();
      for (byte[] b; (b = data()) != null; ) { o.write(b); if (o.size() > FRAME) throw new IOException("big"); }
      return o.toByteArray();
    }
    @Override public void close() { stop.stop(); }
  }

  /**
   * 1 つ頼む。返事の頭が届いたら戻る。
   * 返事の前に切れたときは、同じもの（同じ整理券）をもう一度だけ送る。PC は同じ整理券を 2 度は受けないので、同じ発言が 2 度入ることはない。
   */
  Reply call(String method, String path, Map<String, String> headers, byte[] body, Stop stop) throws Trouble {
    StringBuilder h = new StringBuilder(method).append(' ').append(path).append("\nx-navi-device: ").append(device).append('\n');
    for (Map.Entry<String, String> e : headers.entrySet()) h.append(one(e.getKey())).append(": ").append(one(e.getValue())).append('\n');
    byte[] head = h.append('\n').toString().getBytes(UTF8), ask = new byte[head.length + body.length];
    System.arraycopy(head, 0, ask, 0, head.length);
    System.arraycopy(body, 0, ask, head.length, body.length);

    List<String> strangers = new ArrayList<String>();                   // 合言葉の合わなかった番地（別の PC かもしれない）
    String ticket = null;                                               // null でなければ、もう一度送っているところ
    byte[] sealed = null;
    for (int cuts = 0, stale = 0; ; ) {
      String place = find(strangers);
      boolean again = ticket != null, sent = again;
      if (!again) {
        ticket = spare(place);
        if (ticket == null) { lost(); if (++stale > 4) throw new Trouble(AWAY); continue; }
        sealed = seal(key(word, "app"), ticket + "/ask", ask);
        if (sealed.length > MOST) throw new Trouble(BIG);
      }
      Wire c = null;
      try {
        c = new Wire(place, CONNECT, path.startsWith("/api/events") ? EVENTS : WAIT);
        if (!stop.hold(c)) throw new Trouble(STOPPED);
        sent = true;                                                    // ここまでの失敗なら、まだ何も送っていない
        int status = c.ask("POST", "/api/call", "X-Navi-Ticket: " + ticket + "\r\n", sealed);
        if (status == 200) return new Reply(c, stop, ticket, place);
        Matcher m = ERROR.matcher(c.text());
        String why = m.find() ? m.group(1) : "";
        c.close();
        if (why.equals("big")) throw new Trouble(BIG);
        if (why.equals("key") || why.equals("host")) throw new Trouble(KEY);
        if (why.equals("ticket")) forget(place);                        // 整理券が古い（PC が起動し直した）。取り直す
        else if (!why.equals("used") && status != 503) throw new Trouble(BROKEN);
        if (again && !method.equals("GET") || ++stale > 4) throw new Trouble(BROKEN);     // 前に送った分が届いていたかもしれない。2 度は頼まない
        ticket = null;
      } catch (Trouble t) {
        if (c != null) c.close();
        if (!t.kind.equals(KEY)) throw t;
        strangers.add(place);
        ticket = null;
      } catch (IOException e) {
        if (c != null) c.close();
        if (stop.stopped()) throw new Trouble(STOPPED);
        lost();
        if (++cuts > 2) throw new Trouble(sent ? BROKEN : AWAY);
        if (!sent) ticket = null;
      }
    }
  }
  private static String one(String s) { return s.replaceAll("[\\x00-\\x1f]", " "); }
  /** 同じ Wi-Fi の中の番地を全部（192.168.0.5 なら 192.168.0.1〜254）。Tailscale の中は探さない */
  static List<String> around(String me, int port) {
    List<String> r = new ArrayList<String>();
    if (clean(me + ":" + port).isEmpty() || me.startsWith("100.")) return r;
    for (int i = 1; i < 255; i++) r.add(me.substring(0, me.lastIndexOf('.') + 1) + i + ":" + port);
    return r;
  }
  /** この中から、合言葉の合う PC を探す（PC の番地が変わったとき。押されたときだけ使う）。見つかった番地を足す */
  boolean search(List<String> where) {
    List<Callable<String>> calls = new ArrayList<Callable<String>>();
    for (String p : where) calls.add(() -> {
      hello(p, 700);
      Link one = new Link(word, "", device, list -> { });
      one.places.add(p);
      try { one.call("GET", "/api/health", NONE, new byte[0], new Stop()).close(); } catch (Trouble t) { throw new IOException(t.kind); } finally { one.line.shutdownNow(); }
      return p;
    });
    if (calls.isEmpty()) return false;
    ExecutorService many = Executors.newFixedThreadPool(48, r -> { Thread t = new Thread(r, "search"); t.setDaemon(true); return t; });
    try { met(many.invokeAny(calls, 20, TimeUnit.SECONDS), places()); return true; }
    catch (ExecutionException | TimeoutException | InterruptedException e) { return false; }
    finally { many.shutdownNow(); }
  }

  // ───────── 暗号（talk/app_link.py と同じ形） ─────────
  static byte[] key(String word, String way) {
    try {
      Mac m = Mac.getInstance("HmacSHA256");
      m.init(new SecretKeySpec(word.getBytes(UTF8), "HmacSHA256"));
      return m.doFinal(("nnav/" + way).getBytes(UTF8));
    } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
  }
  static byte[] seal(byte[] key, String mark, byte[] data) {
    try {
      byte[] iv = new byte[12];
      new SecureRandom().nextBytes(iv);
      Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
      x.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, iv));
      x.updateAAD(mark.getBytes(UTF8));
      byte[] all = new byte[12 + x.getOutputSize(data.length)];
      System.arraycopy(iv, 0, all, 0, 12);
      x.doFinal(data, 0, data.length, all, 12);
      return all;
    } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
  }
  /** 鍵か順番が違う、または書きかえられていれば null */
  static byte[] unseal(byte[] key, String mark, byte[] b) {
    if (b.length < 28) return null;
    try {
      Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
      x.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, b, 0, 12));
      x.updateAAD(mark.getBytes(UTF8));
      return x.doFinal(b, 12, b.length - 12);
    } catch (GeneralSecurityException e) { return null; }
  }
}
