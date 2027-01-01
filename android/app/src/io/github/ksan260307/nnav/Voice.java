package io.github.ksan260307.nnav;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * スマホの声と耳。PC で作る声と PC の聞き取り（Whisper）が使えないときに、画面（shim.js）がここを使う。
 * どれも画面の係（UI スレッド）から呼ぶ。
 */
final class Voice implements RecognitionListener {
  interface Out { void tell(String ev, Object... pairs); }

  private final Activity home;
  private final Out out;
  private TextToSpeech mouth;
  private boolean ready;
  private final List<Runnable> waiting = new ArrayList<Runnable>();
  private SpeechRecognizer ear;
  private String turn = "";

  Voice(Activity home, Out out) {
    this.home = home;
    this.out = out;
    mouth = new TextToSpeech(home.getApplicationContext(), status -> home.runOnUiThread(() -> begin(status)));
  }
  private void begin(int status) {
    if (mouth == null) return;
    ready = status == TextToSpeech.SUCCESS;
    if (ready) mouth.setOnUtteranceProgressListener(new UtteranceProgressListener() {
      @Override public void onStart(String id) { out.tell("say", "id", id, "what", "start"); }
      @Override public void onDone(String id) { out.tell("say", "id", id, "what", "end"); }
      @Override public void onError(String id) { out.tell("say", "id", id, "what", "error"); }
      @Override public void onStop(String id, boolean cut) { out.tell("say", "id", id, "what", "error"); }
    });
    for (Runnable r : waiting) r.run();
    waiting.clear();
    out.tell("voices");
  }

  // ───────── 読み上げ ─────────
  void say(String id, String text, String lang, String name, float rate, float pitch, float volume) {
    if (mouth == null) return;
    if (!ready) {
      if (waiting.size() < 50) waiting.add(() -> { if (ready) say(id, text, lang, name, rate, pitch, volume); else out.tell("say", "id", id, "what", "error"); });
      return;
    }
    android.speech.tts.Voice v = find(name);
    if (v != null) mouth.setVoice(v); else mouth.setLanguage(Locale.forLanguageTag(lang.isEmpty() ? "en-US" : lang));
    mouth.setSpeechRate(rate);
    mouth.setPitch(pitch);
    Bundle b = new Bundle();
    b.putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, volume);
    String t = text.length() > TextToSpeech.getMaxSpeechInputLength() ? text.substring(0, TextToSpeech.getMaxSpeechInputLength()) : text;
    if (mouth.speak(t, TextToSpeech.QUEUE_ADD, b, id) != TextToSpeech.SUCCESS) out.tell("say", "id", id, "what", "error");
  }
  void hush() { waiting.clear(); if (mouth != null) mouth.stop(); }
  private List<android.speech.tts.Voice> all() {
    List<android.speech.tts.Voice> r = new ArrayList<android.speech.tts.Voice>();
    try {
      Set<android.speech.tts.Voice> s = ready ? mouth.getVoices() : null;
      if (s != null) for (android.speech.tts.Voice v : s) if (v.getFeatures() == null || !v.getFeatures().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)) r.add(v);
    } catch (RuntimeException e) { /* 声の一覧を出せない読み上げもある */ }
    return r;
  }
  private android.speech.tts.Voice find(String name) { if (!name.isEmpty()) for (android.speech.tts.Voice v : all()) if (v.getName().equals(name)) return v; return null; }
  /** [{name, lang, local}]。英語の声だけ。一覧を出せない読み上げなら「標準の声」1 つ */
  String voices() {
    JSONArray a = new JSONArray();
    try {
      for (android.speech.tts.Voice v : all()) if (v.getLocale().getLanguage().equals("en")) a.put(new JSONObject().put("name", v.getName()).put("lang", v.getLocale().toLanguageTag()).put("local", !v.isNetworkConnectionRequired()));
      if (a.length() == 0 && ready && mouth.isLanguageAvailable(Locale.US) >= TextToSpeech.LANG_AVAILABLE) a.put(new JSONObject().put("name", "").put("lang", "en-US").put("local", true));
    } catch (JSONException e) { /* 出せない分は出さない */ }
    return a.toString();
  }

  // ───────── 聞き取り ─────────
  static boolean can(Activity a) { return SpeechRecognizer.isRecognitionAvailable(a); }
  void listen(String id, String lang) {
    drop();
    turn = id;
    if (!can(home)) { out.tell("ear", "id", id, "error", "service-not-allowed"); return; }
    ear = SpeechRecognizer.createSpeechRecognizer(home);
    ear.setRecognitionListener(this);
    ear.startListening(new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, lang).putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true).putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
        .putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1800L).putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 1800L)
        .putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, home.getPackageName()));
  }
  /** ここまでの分で終わる（結果は返ってくる） */
  void finish() { if (ear != null) ear.stopListening(); }
  /** 結果を使わずにやめる */
  void drop() { SpeechRecognizer e = ear; ear = null; if (e != null) { e.cancel(); e.destroy(); } }

  private static JSONArray texts(Bundle b) {
    JSONArray a = new JSONArray();
    ArrayList<String> r = b == null ? null : b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
    if (r != null) for (String s : r) if (s != null && !s.isEmpty()) a.put(s);
    return a;
  }
  @Override public void onPartialResults(Bundle b) { JSONArray a = texts(b); if (ear != null && a.length() > 0) out.tell("ear", "id", turn, "texts", a, "final", false); }
  @Override public void onResults(Bundle b) { if (ear == null) return; drop(); out.tell("ear", "id", turn, "texts", texts(b), "final", true); }
  @Override public void onError(int code) {
    if (ear == null) return;
    drop();
    String why = code == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ? "not-allowed"
        : code == SpeechRecognizer.ERROR_NETWORK || code == SpeechRecognizer.ERROR_NETWORK_TIMEOUT || code == SpeechRecognizer.ERROR_SERVER ? "network"
        : code == SpeechRecognizer.ERROR_NO_MATCH || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT ? "no-speech" : "audio-capture";
    out.tell("ear", "id", turn, "error", why);
  }
  @Override public void onRmsChanged(float db) { }
  @Override public void onReadyForSpeech(Bundle b) { }
  @Override public void onBeginningOfSpeech() { }
  @Override public void onBufferReceived(byte[] b) { }
  @Override public void onEndOfSpeech() { }
  @Override public void onEvent(int type, Bundle b) { }

  void close() { drop(); waiting.clear(); if (mouth != null) { mouth.stop(); mouth.shutdown(); mouth = null; } }
}
