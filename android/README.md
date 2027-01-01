# スマホのアプリ（Android）

PC で動いているナビの画面（`talk/web`）を、暗号の通り道ごしに、そのまま開くアプリです。画面を直しても、アプリは作り直さなくてかまいません。Gradle もライブラリーも使いません。

| ファイル | 中身 |
| --- | --- |
| `app/src/.../MainActivity.java` | 画面を 1 枚置き、PC の画面の読み込み・マイクの許可・ファイルの保存を受け持つ |
| `app/src/.../Link.java` | PC（`talk/app_link.py`）との暗号のやりとり。Android の部品を使わないので、PC の Java でテストできる |
| `app/src/.../Voice.java` | スマホの読み上げと音声認識。PC の声と聞き取りが使えないときだけ使う |
| `app/src/.../Box.java` | 合言葉と PC の番地の保存 |
| `app/www/shim.js` | PC の画面の通信・聞き取り・読み上げ・保存を、アプリの道具につなぎ替える |
| `app/www/start.*` | PC とつながるまでの案内 |

しくみは [docs/phone_app.md](../docs/phone_app.md) にあります。

## 作る

JDK 17 以上と、Android SDK の build-tools と platforms が要ります。場所は `JAVA_HOME` と `ANDROID_HOME` で教えます。なければ、となりのフォルダの `tools/android` を探します。

```powershell
python android/build_apk.py
```

`android/out/nnav-1.0.apk` ができます。署名の鍵はこのリポジトリに入っていません（`E:\git\AndroidKeys\nnav`。`APK_KEYS` で変えられます）。はじめて作るときだけ `--new-key` を付けます。鍵をなくすと、入れてあるアプリを新しい版にできなくなります。

`--debug` を付けると、PC の Chrome（`chrome://inspect`）から中の画面を調べられる試験用のアプリ（`-debug.apk`）ができます。配らないでください。

## 配る

機器パネル（KikiPanel）の「アプリを配る」に載せます。

```powershell
cd E:\git\KikiPanel; python run.py --share E:\git\NNAV\android\out\nnav-1.0.apk
```

新しい版を出すときは、`AndroidManifest.xml` の `versionCode` を 1 つ増やし、`versionName` を変えてから作ります。もう一度載せると、同じ QR コードのまま新しい版に替わります。

## 試す

```powershell
node tools/app_shim_test.js
```

```powershell
python tools/app_link_test.py
```

Android 8 以上で動きます。iOS 版はありません（作るには、Apple の開発者登録、Mac でのビルド、入れる機器の登録が要ります）。
