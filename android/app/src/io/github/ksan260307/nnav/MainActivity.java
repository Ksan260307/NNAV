package io.github.ksan260307.nnav;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.provider.Settings;
import android.util.Base64;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.JsPromptResult;
import android.webkit.JsResult;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.SocketException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 画面は、PC で動いているナビのもの（talk/web）を、暗号の通り道（Link.java）ごしに、そのまま開く。
 * アプリに入れてあるのは、つなぐまでの案内（www/start.html）と、画面とスマホの橋渡し（www/shim.js）だけ。
 * 通り道のほかの読み込みは全部断るので、画面がよそへ話しかけることはない。
 */
public class MainActivity extends Activity implements Voice.Out {
  static final String HOST = "appassets.androidplatform.net", ROOT = "https://" + HOST, OWN = "/__app/", START = ROOT + OWN + "start.html";
  private static final List<String> FILES = Arrays.asList("start.html", "start.css", "start.js", "shim.js", "icon.svg");
  private static final String RULE = "default-src 'self' blob: data:; script-src 'self' blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'";
  private static final String PANEL = "jp.kikipanel";
  private static final int MIC = 1, PICK = 2, SAVE = 3;
  private static final long AWAKE = 3 * 60_000, KEEP = 2 * 1024 * 1024;

  /** 画面の部品の控え。変わっていなければ、PC は「変わっていない」とだけ答える */
  private static final class Kept {
    final String tag; final Map<String, String> headers; final byte[] body;
    Kept(String tag, Map<String, String> headers, byte[] body) { this.tag = tag; this.headers = headers; this.body = body; }
  }

  private WebView web;
  private Voice voice;
  private volatile Link link;
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final ExecutorService line = Executors.newCachedThreadPool();
  private final Map<String, Link.Stop> calls = new ConcurrentHashMap<String, Link.Stop>();
  private final Map<String, Kept> kept = new ConcurrentHashMap<String, Kept>();
  private final List<String> askers = new ArrayList<String>();          // マイクの許可を待っている画面の頼み
  private final Runnable sleepy = () -> getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
  private PermissionRequest micAsk;
  private long refused;
  private ValueCallback<Uri[]> picked;
  private byte[] saving;

  @Override protected void onCreate(Bundle state) {
    super.onCreate(state);
    if (Target.DEBUG) WebView.setWebContentsDebuggingEnabled(true);
    web = new WebView(this);
    web.setBackgroundColor(getColor(R.color.back));
    WebSettings s = web.getSettings();
    s.setJavaScriptEnabled(true);
    s.setDomStorageEnabled(true);                                       // 声・速さ・マイクなど、端末ごとの設定
    s.setAllowFileAccess(false);
    s.setAllowContentAccess(false);
    s.setGeolocationEnabled(false);
    s.setMediaPlaybackRequiresUserGesture(false);                       // ナビの声
    s.setTextZoom(100);
    voice = new Voice(this, this);
    web.setWebViewClient(new Client());
    web.setWebChromeClient(new Chrome());
    web.addJavascriptInterface(new Bridge(), "NaviPhone");
    setContentView(web);
    join();
    web.loadUrl(START);
    if (state == null) take(getIntent());
  }
  /** 覚えている PC とつなぐ用意をする */
  private void join() {
    String word = Box.word(this);
    link = word.isEmpty() ? null : new Link(word, Box.places(this), Build.MODEL, list -> Box.places(this, list));
  }

  @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); take(i); }
  /** PC の QR コード → 案内ページの「アプリを開いてつなぐ」から来た。よそのページからも開けるので、つなぐ前にたずねる */
  private void take(Intent i) {
    if (i == null || (i.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return;
    setIntent(new Intent(this, MainActivity.class));
    Uri u = Intent.ACTION_VIEW.equals(i.getAction()) ? i.getData() : null;
    if (u == null || !"navitalk".equals(u.getScheme()) || !"pair".equals(u.getHost())) return;
    String k = u.getQueryParameter("k"), at = String.join(",", Link.places(u.getQueryParameter("at")));
    if (!Link.good(k) || at.isEmpty()) return;
    boolean other = link != null && !k.equals(Box.word(this));
    new AlertDialog.Builder(this).setTitle("この PC のナビとつなぎますか?")
        .setMessage("PC の番地: " + at + (other ? "\n\nいまつないでいる PC から切り替えます。" : "") + "\n\n自分の PC の画面に出ている QR コードを読み取ったときだけ、つないでください。")
        .setPositiveButton("つなぐ", (d, w) -> {
          if (!Box.pair(this, k, at)) { Toast.makeText(this, "スマホに保存できませんでした。", Toast.LENGTH_LONG).show(); return; }
          kept.clear();
          join();
          web.loadUrl(START);
        }).setNegativeButton("やめる", null).show();
  }

  @Override protected void onStart() { super.onStart(); web.onResume(); tell("resume"); }
  @Override protected void onStop() { tell("pause"); voice.drop(); voice.hush(); ui.post(sleepy); web.onPause(); super.onStop(); }
  @Override protected void onDestroy() {
    ui.removeCallbacksAndMessages(null);
    for (Link.Stop s : calls.values()) line.execute(s::stop);
    line.shutdown();
    voice.close();
    web.removeJavascriptInterface("NaviPhone");
    web.destroy();
    super.onDestroy();
  }
  @Override public void onBackPressed() {
    web.evaluateJavascript("!!window.NaviApp&&NaviApp.back()", done -> {
      if ("true".equals(done)) return;
      if (web.canGoBack()) web.goBack(); else moveTaskToBack(true);
    });
  }

  /** 画面の NaviApp.on(ev, 中身) を呼ぶ */
  @Override public void tell(String ev, Object... pairs) {
    JSONObject o = new JSONObject();
    try { for (int i = 0; i + 1 < pairs.length; i += 2) o.put((String) pairs[i], pairs[i + 1]); } catch (JSONException e) { return; }
    String s = "window.NaviApp&&NaviApp.on(" + JSONObject.quote(ev) + "," + o.toString().replace("\u2028", "\\u2028").replace("\u2029", "\\u2029") + ")";
    ui.post(() -> web.evaluateJavascript(s, null));
  }

  // ───────── マイクの許可 ─────────
  private boolean mic() { return checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED; }
  /** 許可があれば true。なければたずねる（断られたばかりなら、続けてはたずねない） */
  private boolean askMic() {
    if (!mic() && System.currentTimeMillis() - refused > 10_000) { requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, MIC); return false; }
    answerMic();
    return mic();
  }
  private void answerMic() {
    boolean yes = mic();
    PermissionRequest r = micAsk;
    micAsk = null;
    if (r != null) { if (yes) r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE}); else r.deny(); }
    for (String id : askers) tell("mic", "id", id, "ok", yes);
    askers.clear();
  }
  @Override public void onRequestPermissionsResult(int code, String[] names, int[] given) {
    if (code != MIC) return;
    if (!mic()) refused = System.currentTimeMillis();
    answerMic();
  }

  // ───────── ファイル ─────────
  @Override protected void onActivityResult(int code, int result, Intent data) {
    if (code == PICK && picked != null) {
      picked.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
      picked = null;
    }
    if (code == SAVE) {
      byte[] b = saving;
      saving = null;
      Uri u = result == RESULT_OK && data != null ? data.getData() : null;
      if (u == null || b == null) return;
      line.execute(() -> {
        String say = "保存しました";
        try (OutputStream o = getContentResolver().openOutputStream(u, "wt")) { o.write(b); } catch (IOException | RuntimeException e) { say = "保存できませんでした"; }
        String said = say;
        ui.post(() -> Toast.makeText(this, said, Toast.LENGTH_SHORT).show());
      });
    }
  }
  private boolean open(Intent i) {
    try { startActivity(i); return true; } catch (ActivityNotFoundException | SecurityException e) { return false; }
  }

  // ───────── 画面から呼ぶ道具（window.NaviPhone） ─────────
  class Bridge {
    /** 新しい画面が開いた。前の画面の頼みを片付ける */
    @JavascriptInterface public void begin(String page) {
      for (Iterator<Map.Entry<String, Link.Stop>> i = calls.entrySet().iterator(); i.hasNext(); ) {
        Map.Entry<String, Link.Stop> e = i.next();
        if (!e.getKey().startsWith(page + "-")) { i.remove(); line.execute(e.getValue()::stop); }
      }
      ui.post(() -> { voice.drop(); voice.hush(); });
    }
    @JavascriptInterface public String info() {
      JSONObject o = new JSONObject();
      try {
        o.put("paired", link != null).put("panel", getPackageManager().getLaunchIntentForPackage(PANEL) != null);
        o.put("version", getPackageManager().getPackageInfo(getPackageName(), 0).versionName);
      } catch (JSONException | PackageManager.NameNotFoundException e) { /* 出せない分は出さない */ }
      return o.toString();
    }

    /** PC に 1 つ頼む。返事は head → data（いくつか）→ end。だめなら fail */
    @JavascriptInterface public void call(String id, String method, String path, String headers, String body) {
      Link.Stop stop = new Link.Stop();
      calls.put(id, stop);
      line.execute(() -> {
        try {
          Link l = link;
          if (l == null) throw new Link.Trouble(Link.KEY);
          Map<String, String> h = new HashMap<String, String>();
          JSONObject o = new JSONObject(headers);
          for (Iterator<String> i = o.keys(); i.hasNext(); ) { String k = i.next(); h.put(k, o.getString(k)); }
          Link.Reply r = l.call(method, path, h, body.isEmpty() ? new byte[0] : Base64.decode(body, Base64.NO_WRAP), stop);
          tell("head", "id", id, "status", r.status, "headers", new JSONObject(r.headers));
          for (byte[] b; (b = r.data()) != null; ) tell("data", "id", id, "b", Base64.encodeToString(b, Base64.NO_WRAP));
          tell("end", "id", id);
        } catch (Link.Trouble t) { tell("fail", "id", id, "why", t.kind); }
        catch (IOException | JSONException | IllegalArgumentException e) { tell("fail", "id", id, "why", stop.stopped() ? Link.STOPPED : Link.BROKEN); }
        finally { calls.remove(id, stop); }
      });
    }
    @JavascriptInterface public void cancel(String id) { Link.Stop s = calls.remove(id); if (s != null) line.execute(s::stop); }

    // 案内の画面（start.js）
    @JavascriptInterface public void check() {
      line.execute(() -> {
        Link l = link;
        String why = "";
        try {
          if (l == null) throw new Link.Trouble(Link.KEY);
          l.call("GET", "/api/health", Link.NONE, new byte[0], new Link.Stop()).close();
        } catch (Link.Trouble t) { why = t.kind; }
        tell("check", "why", why);
      });
    }
    @JavascriptInterface public void search() {
      line.execute(() -> {
        Link l = link;
        boolean found = false;
        List<String> known = Link.places(Box.places(MainActivity.this));
        List<String> where = new ArrayList<String>();
        if (!known.isEmpty()) for (String me : addresses()) where.addAll(Link.around(me, Integer.parseInt(known.get(0).substring(known.get(0).indexOf(':') + 1))));
        if (l != null) found = l.search(where);
        tell("search", "found", found);
      });
    }
    @JavascriptInterface public void unpair() { Box.unpair(MainActivity.this); link = null; kept.clear(); }
    @JavascriptInterface public boolean panel() { Intent i = getPackageManager().getLaunchIntentForPackage(PANEL); return i != null && open(i); }
    @JavascriptInterface public boolean camera() { return open(new Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA)); }
    @JavascriptInterface public void settings() { open(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName()))); }

    // 声と耳
    @JavascriptInterface public void say(String id, String text, String lang, String name, double rate, double pitch, double volume) { ui.post(() -> voice.say(id, text, lang, name, (float) rate, (float) pitch, (float) volume)); }
    @JavascriptInterface public void hush() { ui.post(() -> voice.hush()); }
    @JavascriptInterface public String voices() { return voice.voices(); }
    @JavascriptInterface public void listen(String id, String lang) { ui.post(() -> voice.listen(id, lang)); }
    @JavascriptInterface public void finish() { ui.post(() -> voice.finish()); }
    @JavascriptInterface public void drop() { ui.post(() -> voice.drop()); }
    @JavascriptInterface public void askMic(String id) { ui.post(() -> { askers.add(id); MainActivity.this.askMic(); }); }
    /** 話しているあいだは画面を消さない（最後に呼ばれてから 3 分） */
    @JavascriptInterface public void awake() {
      ui.post(() -> { getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); ui.removeCallbacks(sleepy); ui.postDelayed(sleepy, AWAKE); });
    }

    @JavascriptInterface public void copy(String text) { ui.post(() -> ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("Navi", text))); }
    @JavascriptInterface public void save(String name, String type, String body) {
      ui.post(() -> {
        saving = Base64.decode(body, Base64.NO_WRAP);
        Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(type.isEmpty() ? "application/octet-stream" : type).putExtra(Intent.EXTRA_TITLE, name);
        try { startActivityForResult(i, SAVE); } catch (ActivityNotFoundException e) { saving = null; Toast.makeText(MainActivity.this, "保存先を選べませんでした", Toast.LENGTH_SHORT).show(); }
      });
    }
  }

  /** このスマホの、Wi-Fi での番地 */
  private static List<String> addresses() {
    List<String> r = new ArrayList<String>();
    try {
      for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
        if (!n.isUp() || n.isLoopback() || n.isPointToPoint()) continue;
        for (InetAddress a : Collections.list(n.getInetAddresses())) if (a instanceof Inet4Address && a.isSiteLocalAddress()) r.add(a.getHostAddress());
      }
    } catch (SocketException | NullPointerException e) { /* ネットワークがない */ }
    return r;
  }

  // ───────── 画面の読み込み ─────────
  private static WebResourceResponse answer(int status, String why, String type, Map<String, String> headers, byte[] body) {
    String mime = type.split(";")[0].trim();
    boolean text = mime.startsWith("text/") || mime.endsWith("json") || mime.endsWith("javascript") || mime.endsWith("xml");
    return new WebResourceResponse(mime, text ? "UTF-8" : null, status, why, headers, new ByteArrayInputStream(body));
  }
  private static WebResourceResponse none(int status) { return answer(status, "None", "text/plain", new HashMap<String, String>(), new byte[0]); }
  /** 画面の代わりに、つなぐ案内へ回す */
  private static WebResourceResponse guide(String why, String path) {
    String to = OWN + "start.html#" + why + "=" + Uri.encode(path, "/");
    return answer(200, "OK", "text/html", new HashMap<String, String>(), ("<!doctype html><meta charset=\"utf-8\"><script>location.replace(" + JSONObject.quote(to) + ")</script>").getBytes(Link.UTF8));
  }

  private WebResourceResponse fetch(WebResourceRequest r) {
    Uri u = r.getUrl();
    if (!"https".equals(u.getScheme()) || !HOST.equals(u.getHost()) || !"GET".equals(r.getMethod()) || u.getEncodedPath() == null) return none(403);
    String path = u.getEncodedPath();
    if (path.startsWith(OWN)) {
      String f = path.substring(OWN.length());
      if (!FILES.contains(f)) return none(404);
      String type = f.endsWith(".js") ? "text/javascript" : f.endsWith(".css") ? "text/css" : f.endsWith(".svg") ? "image/svg+xml" : "text/html";
      try { return new WebResourceResponse(type, "UTF-8", getAssets().open("www/" + f)); } catch (IOException e) { return none(404); }
    }
    if (path.equals("/favicon.ico")) return none(404);
    String ask = u.getEncodedQuery() == null ? path : path + "?" + u.getEncodedQuery();
    Link l = link;
    String why;
    try {
      if (l == null) throw new Link.Trouble(Link.KEY);
      Kept k = kept.get(ask);
      Link.Reply p = l.call("GET", ask, k == null ? Link.NONE : Collections.singletonMap("if-none-match", k.tag), new byte[0], new Link.Stop());
      byte[] body = p.all();
      int status = p.status;
      Map<String, String> h = p.headers;
      if (status == 304 && k != null) { status = 200; h = k.headers; body = k.body; }
      else if (status == 200 && path.startsWith("/assets/") && h.get("etag") != null && body.length < KEEP) kept.put(ask, new Kept(h.get("etag"), h, body));
      if (status < 200 || status >= 300 && status < 400) return none(502);
      h = new HashMap<String, String>(h);
      String type = h.remove("content-type");
      h.remove("content-length");
      if (type == null) type = "application/octet-stream";
      if (type.startsWith("text/html")) {
        String html = new String(body, Link.UTF8);
        int at = html.indexOf("<head>");
        String shim = "<script src=\"" + OWN + "shim.js\"></script>";
        body = (at < 0 ? shim + html : html.substring(0, at + 6) + shim + html.substring(at + 6)).getBytes(Link.UTF8);
        h.put("content-security-policy", RULE);
      }
      return answer(status, status == 200 ? "OK" : "Error", type, h, body);
    } catch (Link.Trouble t) { why = t.kind; } catch (IOException e) { why = Link.BROKEN; }
    if (!why.equals(Link.KEY)) why = Link.AWAY;
    if (r.isForMainFrame()) return guide(why, ask);
    if (path.startsWith("/assets/")) {                                  // 部品が欠けた画面は使えない。案内へ
      String to = START + "#" + why;
      ui.post(() -> { String now = web.getUrl(); if (now == null || !now.startsWith(START)) web.loadUrl(to); });
    }
    return none(504);
  }

  class Client extends WebViewClient {
    @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) { return fetch(r); }
    @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
      Uri u = r.getUrl();
      if ("https".equals(u.getScheme()) && HOST.equals(u.getHost())) return false;
      if (r.hasGesture() && ("https".equals(u.getScheme()) || "http".equals(u.getScheme()))) open(new Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE));
      return true;
    }
    @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) { if (!isFinishing()) recreate(); return true; }
  }

  class Chrome extends WebChromeClient {
    @Override public void onPermissionRequest(PermissionRequest r) {
      if (!HOST.equals(r.getOrigin().getHost()) || !Arrays.asList(r.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) { r.deny(); return; }
      if (micAsk != null) micAsk.deny();
      micAsk = r;
      askMic();
    }
    @Override public void onPermissionRequestCanceled(PermissionRequest r) { if (r == micAsk) micAsk = null; }
    @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> to, FileChooserParams p) {
      if (picked != null) picked.onReceiveValue(null);
      picked = to;
      try { startActivityForResult(p.createIntent().setType("*/*"), PICK); } catch (ActivityNotFoundException e) { picked = null; return false; }
      return true;
    }
    private AlertDialog.Builder box(String text, JsResult r) {
      return new AlertDialog.Builder(MainActivity.this).setMessage(text).setOnCancelListener(d -> r.cancel());
    }
    @Override public boolean onJsAlert(WebView v, String url, String text, JsResult r) {
      box(text, r).setPositiveButton("OK", (d, w) -> r.confirm()).show();
      return true;
    }
    @Override public boolean onJsConfirm(WebView v, String url, String text, JsResult r) {
      DialogInterface.OnClickListener no = (d, w) -> r.cancel();
      box(text, r).setPositiveButton("OK", (d, w) -> r.confirm()).setNegativeButton("キャンセル", no).show();
      return true;
    }
    @Override public boolean onJsPrompt(WebView v, String url, String text, String first, JsPromptResult r) {
      EditText in = new EditText(MainActivity.this);
      in.setText(first);
      FrameLayout f = new FrameLayout(MainActivity.this);
      int pad = (int) (20 * getResources().getDisplayMetrics().density);
      f.setPadding(pad, 0, pad, 0);
      f.addView(in);
      box(text, r).setView(f).setPositiveButton("OK", (d, w) -> r.confirm(in.getText().toString())).setNegativeButton("キャンセル", (d, w) -> r.cancel()).show();
      return true;
    }
  }
}
