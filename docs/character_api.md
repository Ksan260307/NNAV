# キャラクター会話 API

ほかのアプリ(自作のアプリ・AITuber のツール・ゲーム・Discord のボットなど)から、ナビを
**キャラクター会話 AI** として使うための API です。ナビの性格・話し方・気分・声で返事をします。

- OpenAI 互換の API(`/v1/chat/completions`・`/v1/audio/speech`・`/v1/models`)があるので、
  接続先(Base URL)を変えられるアプリなら、そのまま使えます
- 返事にナビの声(設定画面の「声」で選んだ声)を付けられます
- API キーで守ります(設定画面の「API」で作る)

## はじめかた

1. いつもどおりサーバを起動する(`python talk_main.py --backend cli`)
2. 設定画面の「API」で名前を付けて **キーを作る**(キーはその時だけ表示されるので、コピーしておく)
3. アプリに次のように設定する

| 項目 | 値 |
|---|---|
| Base URL | `http://127.0.0.1:8765/v1`(ほかの端末からは `http://<PC の LAN アドレス>:8765/v1`) |
| API キー | 作ったキー(`nnav-` で始まる) |
| モデル | `navi-character`(キャラクター)/ `navi`(ナビ本人) |

ほかの端末(同じ Wi-Fi)から使うときは、設定画面の「API」で「同じ Wi-Fi(LAN)のほかの端末からも使えるようにする」を
オンにして起動し直すか、`python talk_main.py --api-lan` で起動します。

## 2 つの話し方

| | キャラクター | ナビ本人 |
|---|---|---|
| 指定 | model `navi-character` / session に好きな名前 | model `navi` / session `main` |
| 会話の流れ | session ごとに PC に保存(最大 100 個・各 30 往復)。OpenAI 互換ではアプリが送った流れを使う | このアプリの会話そのもの |
| ナビの記憶 | 使わない・残さない(あなたの名前や個人的なことは渡しません) | 使う・残る(成長・気持ちにも反映) |
| 会話画面 | 出ない | 出る(表示だけ。読み上げはアプリ側) |
| 返事の言語 | 相手に合わせる(`language`: `auto` / `en` / `ja`) | 英語(英会話の相手として) |
| キーの権限 | ふつうのキー | 「ナビ本人として話すことも許可する」を付けたキー |

キャラクターの返事には、ナビのプロフィール・しゃべり方・性格・口癖・好きなもの・避けたい話題と、いまの気分、
会話で育った個性(traits)を使います。あなたについての記憶・聞き取りの辞書・英語のレベルなどは渡しません。

## API

すべて `Authorization: Bearer <キー>`(または `X-API-Key: <キー>`)が必要です。
エラーは OpenAI と同じ形 `{"error": {"message", "type", "code"}}` で返します。

### POST /v1/chat

```json
{"message": "Hi! Who are you?", "session": "my-app", "speaker": "Taro",
 "language": "auto", "stream": false, "voice": false, "voice_id": ""}
```

| 項目 | 意味 |
|---|---|
| `message` | 話しかける文(4000 文字まで) |
| `session` | `main` = ナビ本人。それ以外 = キャラクターとしての会話の名前(英数字と `._:@-`、64 文字まで) |
| `speaker` | 話している人の名前(キャラクターのとき。次から省いても覚えています) |
| `language` | `auto`(相手に合わせる)/ `en` / `ja`(キャラクターのとき) |
| `voice` | `true` で返事にナビの声を付ける(WAV を base64 で) |
| `voice_id` | 声を指定(例: `kokoro:af_bella`、`piper:vctk:p234`)。空ならナビの声 |
| `stream` | `true` で少しずつ返す(Server-Sent Events) |

返事(`stream: false`):

```json
{"session": "my-app", "id": "c1a2b3c4d5", "reply": "Hi Taro! I'm Navi...",
 "mood": {"label": "cheerful", "label_ja": "ごきげん", "energy": 0.62, "valence": 0.48},
 "audio": {"format": "wav", "sample_rate": 24000, "base64": "UklGR...", "voice": "kokoro:af_heart"}}
```

`stream: true` のときは、次のイベントが `data: {...}` で届きます。

| type | 中身 |
|---|---|
| `start` | `session` |
| `delta` | `text`(返事の続き) |
| `sentence` | `voice: true` のとき、文ができるたびに `index`・`text`・`audio`(WAV の base64) |
| `done` | `reply`(返事の全文)・`mood` |
| `error` | `message` |

### POST /v1/chat/completions(OpenAI 互換)

OpenAI の Chat Completions と同じ形です(`stream` も使えます)。

- `model: "navi"` … ナビ本人。ナビが自分で会話の流れを持っているので、**最後の user の発言だけ** を使います
- それ以外(`navi-character` など)… キャラクター。送られてきた `messages` を会話の流れとして使います。
  `system` のメッセージは「アプリからの注意」として、ナビの性格より弱い指示として渡します
- `language`(独自): `auto` / `en` / `ja`
- 返事に `navi`(独自)として気分が付きます

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8765/v1", api_key="nnav-...")
r = client.chat.completions.create(model="navi-character",
                                   messages=[{"role": "user", "content": "Hello!"}])
print(r.choices[0].message.content)
```

### POST /v1/audio/speech(OpenAI 互換)

```json
{"input": "Hello there!", "voice": "", "speed": 1.0, "response_format": "mp3"}
```

- `voice`: カタログの ID(例: `kokoro:af_bella`)ならその声、それ以外(`alloy` など)はナビの声
  (ナビの声が「ブラウザの声」のときは、ダウンロード済みの PC の声)
- `response_format`: `mp3`(既定)/ `wav` / `opus` / `aac` / `flac` / `pcm`(24 kHz・16 bit)
- 使った声は応答のヘッダー `X-Navi-Voice` に入ります

### そのほか

| | |
|---|---|
| `GET /v1/models` | `navi` と `navi-character` |
| `GET /v1/character` | 名前・プロフィール・性格の説明(英語と日本語)・話し方・口癖・好きなもの・個性・気分・成長段階・声 |
| `GET /v1/sessions` | キャラクターの会話の一覧 |
| `GET /v1/sessions/{id}` | 会話の流れ(`main` は本人の権限が必要) |
| `DELETE /v1/sessions/{id}` | キャラクターの会話を消す(`main` は消せません) |

## 安全のために

- キーは作ったときに一度だけ表示し、PC にはハッシュ(SHA-256)だけを保存します(`talk_data/api_keys.json`)
- ふだんは **この PC からだけ** 使えます。LAN に公開しても、LAN の端末から開けるのは `/v1` だけで、
  設定画面・キーの管理・ほかの API は開けません
- `/v1` はどのサイトからでも呼べます(CORS)。Cookie ではなくキーで確かめるので、キーを知らないサイトは使えません
- 「ナビ本人」として話せるのは、その権限を付けたキーだけです(会話がナビの記憶に入るため)
- キャラクターの返事は同時に 2 本まで。使ったキーの名前と回数は日記(`journal.jsonl`)と設定画面に残ります
- いらなくなったキーは設定画面で削除してください

## 試す

```powershell
$key = "nnav-..."
curl.exe http://127.0.0.1:8765/v1/chat -H "Authorization: Bearer $key" -H "Content-Type: application/json" `
  -d '{\"message\": \"Hi! Who are you?\", \"session\": \"test\", \"speaker\": \"Taro\"}'
```
