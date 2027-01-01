package io.github.ksan260307.nnav;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** スマホに覚えておくもの。PC の番地と、PC とつなぐ合言葉だけ（会話や設定は PC にある）。合言葉は、端末の金庫（Android Keystore）の鍵で暗号にして置く */
final class Box {
  private static final String VAULT = "AndroidKeyStore", ALIAS = "nnav", WORD = "word", AT = "at";

  private Box() { }

  private static SharedPreferences prefs(Context c) { return c.getSharedPreferences("nnav", Context.MODE_PRIVATE); }

  static String places(Context c) { return prefs(c).getString(AT, ""); }
  static void places(Context c, String at) { prefs(c).edit().putString(AT, at).apply(); }

  static String word(Context c) {
    String s = prefs(c).getString(WORD, "");
    if (s.isEmpty()) return "";
    try {
      byte[] b = Base64.decode(s, Base64.NO_WRAP);
      Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
      x.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, b, 0, 12));
      return new String(x.doFinal(b, 12, b.length - 12), Link.UTF8);
    } catch (Exception e) { return ""; }                               // 金庫の鍵がなくなった。つなぎ直してもらう
  }
  static boolean pair(Context c, String word, String at) {
    try {
      Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
      x.init(Cipher.ENCRYPT_MODE, key());
      byte[] iv = x.getIV(), body = x.doFinal(word.getBytes(Link.UTF8)), all = new byte[iv.length + body.length];
      System.arraycopy(iv, 0, all, 0, iv.length);
      System.arraycopy(body, 0, all, iv.length, body.length);
      return prefs(c).edit().putString(WORD, Base64.encodeToString(all, Base64.NO_WRAP)).putString(AT, at).commit();
    } catch (Exception e) { return false; }
  }
  static void unpair(Context c) { prefs(c).edit().remove(WORD).remove(AT).apply(); }

  private static synchronized SecretKey key() throws Exception {
    KeyStore s = KeyStore.getInstance(VAULT);
    s.load(null);
    SecretKey k = (SecretKey) s.getKey(ALIAS, null);
    if (k != null) return k;
    KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, VAULT);
    g.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
        .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build());
    return g.generateKey();
  }
}
