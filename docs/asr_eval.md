# 聞き取りの評価

第 1 回(2026-11-30): Chrome と Whisper の比較(この下)。第 2 回(2026-12): 実際の使い方に近い条件で検証し直し、書き起こしの処理を改善した結果([下の第 2 回](#第-2-回-検証のやり直しと改善2026-12))。

## 第 1 回(2026-11-30)

`tools/asr_eval/` で、老若男女・母語の違う英語の音声 77 本を、会話画面と同じ設定の Chrome 音声認識と、
PC 上で動く Whisper (faster-whisper, CPU int8) に聞かせて比べた結果です。

| データ | 本数 | 内容 | ライセンス |
|---|---:|---|---|
| [Speech Accent Archive](https://accent.gmu.edu) | 47 | 全員が同じ英文を朗読。母語: 日本語 18・英語 18・韓国語/中国語/スペイン語 各 3・ヒンディー語 2。6〜65 歳以上、男女 | CC BY-NC-SA 4.0 |
| [LibriSpeech](https://www.openslr.org/12) test-clean | 12 | 英語話者の朗読(話者はすべて別) | CC BY 4.0 |
| Windows の音声合成 | 18 | 名前・地名・言いよどみを含む会話文。Zira(米国英語)と Haruka(日本語の声に英語を読ませた日本語なまり) | - |

音声そのものはリポジトリに入れていません(`fetch_saa.py` / `fetch_libri.py` / `make_tts.ps1` で取得・作成できます)。
「+名前」「+辞書」は、あなたの名前を Kyohei、聞き取りの辞書に Takumi / Hokkaido / Shibuya / Osaka を入れた場合です。
Whisper の「+辞書」はそれらの言葉を `initial_prompt` で先に教えたもの(会話文のみ。朗読は辞書なしと同じ)。
処理時間は Intel N100(4 コア)での値です。

## 1. 認識の正確さ(単語誤り率 WER・小さいほど良い)

| グループ | 本数 | chrome | chrome+名前 | chrome+名前+辞書 | chrome(best alt) | whisper base | whisper base+辞書 | whisper small | whisper small+辞書 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 全体 | 77 | 8.5% | 8.5% | 8.4% | 7.6% | 5.8% | 5.5% | 3.3% | 3.2% |
| 会話文(合成音声) | 18 | 6.5% | 5.3% | 3.5% | 3.5% | 5.9% | 0.0% | 2.4% | 0.0% |
| 朗読(LibriSpeech) | 12 | 12.5% | 12.5% | 12.5% | 6.0% | 3.8% | 3.8% | 2.7% | 2.7% |
| 朗読(Speech Accent Archive) | 47 | 8.4% | 8.4% | 8.4% | 7.9% | 5.9% | 5.9% | 3.4% | 3.4% |
| 合成音声: haruka | 9 | 8.2% | 5.9% | 3.5% | 3.5% | 5.9% | 0.0% | 2.4% | 0.0% |
| 合成音声: zira | 9 | 4.7% | 4.7% | 3.5% | 3.5% | 5.9% | 0.0% | 2.4% | 0.0% |
| 年齢: 18-29 | 20 | 11.4% | 11.4% | 11.4% | 10.9% | 6.7% | 6.7% | 4.0% | 4.0% |
| 年齢: 30-49 | 12 | 5.9% | 5.9% | 5.9% | 5.8% | 3.9% | 3.9% | 2.8% | 2.8% |
| 年齢: 50-64 | 8 | 4.7% | 4.7% | 4.7% | 4.2% | 3.4% | 3.4% | 2.0% | 2.0% |
| 年齢: 65~ | 5 | 7.2% | 7.2% | 7.2% | 6.7% | 6.1% | 6.1% | 3.8% | 3.8% |
| 年齢: ~17 | 2 | 10.9% | 10.9% | 10.9% | 9.4% | 18.8% | 18.8% | 5.1% | 5.1% |
| 性別: female | 27 | 6.4% | 6.4% | 6.4% | 6.1% | 5.1% | 5.1% | 3.0% | 3.0% |
| 性別: male | 20 | 11.2% | 11.2% | 11.2% | 10.4% | 6.9% | 6.9% | 3.9% | 3.9% |
| 母語: english | 18 | 3.4% | 3.4% | 3.4% | 2.8% | 4.0% | 4.0% | 1.9% | 1.9% |
| 母語: hindi | 2 | 3.6% | 3.6% | 3.6% | 3.6% | 1.4% | 1.4% | 2.9% | 2.9% |
| 母語: japanese | 18 | 7.9% | 7.9% | 7.9% | 7.7% | 5.2% | 5.2% | 3.8% | 3.8% |
| 母語: korean | 3 | 23.7% | 23.7% | 23.7% | 21.7% | 8.7% | 8.7% | 6.8% | 6.8% |
| 母語: mandarin | 3 | 22.7% | 22.7% | 22.7% | 21.3% | 19.3% | 19.3% | 7.7% | 7.7% |
| 母語: spanish | 3 | 15.5% | 15.5% | 15.5% | 15.5% | 7.7% | 7.7% | 2.4% | 2.4% |

whisper base: 処理時間は音声の長さの平均 0.17 倍(1 未満なら実時間より速い)

whisper base+辞書: 処理時間は音声の長さの平均 0.17 倍(1 未満なら実時間より速い)

whisper small: 処理時間は音声の長さの平均 0.44 倍(1 未満なら実時間より速い)

whisper small+辞書: 処理時間は音声の長さの平均 0.42 倍(1 未満なら実時間より速い)

## 2. 名前・固有名詞(合成音声の会話文)

| クリップ | 正解 | chrome | chrome+名前 | chrome+名前+辞書 | whisper base | whisper base+辞書 | whisper small | whisper small+辞書 |
|---|---|---|---|---|---|---|---|---|
| haruka_name1 | Hi, my name is Kyohei. Nice to meet you. | hi my name is Kim hey nice to meet you | hi my name is Kyohei nice to meet you | hi my name is Kyohei nice to meet you | Hi, my name is Kyo He. Nice to meet you | Hi, my name is Kyohei. Nice to meet you. | Hi, my name is Kyuhé. Nice to meet you. | Hi, my name is Kyohei. Nice to meet you. |
| haruka_name2 | I'm Kyohei, and I live in Tokyo. | thank you hey and I live in Tokyo | thank you hey and I live in Tokyo | thank you hey and I live in Tokyo | I'm Kyo Hei, and I live in Tokyo. | I'm Kyohei, and I live in Tokyo. | I'm Kyuhé, and I live in Tokyo. | I'm Kyohei, and I live in Tokyo. |
| haruka_pause1 | I think I want to travel to Hokkaido next winter. | I think I want to travel to Hawkeye next winter | I think I want to travel to Hawkeye next winter | I think I want to travel to Hokkaido next winter | I think. I want to travel to Hokkaido next winter. | I think I want to travel to Hokkaido next winter. | I think I want to travel to Hokkaido next winter | I think I want to travel to Hokkaido next winter. |
| haruka_place | Yesterday I went to Shibuya with my friend Takumi. | yesterday I went to Shibuya with my friend Tacoma | yesterday I went to Shibuya with my friend Tacoma | yesterday I went to Shibuya with my friend Takumi | Yesterday I went to Shibuya with my friend Takamai. | Yesterday I went to Shibuya with my friend Takumi. | Yesterday I went to Shibuya with my friend Takumi. | Yesterday I went to Shibuya with my friend Takumi. |
| haruka_work | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka | I work as an engineer at a small company in Osaka | I work as an engineer at a small company in Osaka | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka. |
| zira_name1 | Hi, my name is Kyohei. Nice to meet you. | hi my name is kyohei nice to meet you | hi my name is Kyohei nice to meet you | hi my name is Kyohei nice to meet you | Hi, my name is Kyo He. Nice to meet you | Hi, my name is Kyohei. Nice to meet you. | Hi, my name is Kyuhé. Nice to meet you. | Hi, my name is Kyohei. Nice to meet you. |
| zira_name2 | I'm Kyohei, and I live in Tokyo. | thank you hey and I live in Tokyo | thank you hey and I live in Tokyo | thank you hey and I live in Tokyo | I'm Kyo Hei, and I live in Tokyo. | I'm Kyohei, and I live in Tokyo. | I'm Kyuhé, and I live in Tokyo. | I'm Kyohei, and I live in Tokyo. |
| zira_pause1 | I think I want to travel to Hokkaido next winter. | I think I want to travel to Hokkaido next winter | I think I want to travel to Hokkaido next winter | I think I want to travel to Hokkaido next winter | I think. I want to travel to Hokkaido next winter. | I think I want to travel to Hokkaido next winter. | I think I want to travel to Hokkaido next winter | I think I want to travel to Hokkaido next winter. |
| zira_place | Yesterday I went to Shibuya with my friend Takumi. | yesterday I went to Shibuya with my friend Tacoma | yesterday I went to Shibuya with my friend Tacoma | yesterday I went to Shibuya with my friend Takumi | Yesterday I went to Shibuya with my friend Takamai. | Yesterday I went to Shibuya with my friend Takumi. | Yesterday I went to Shibuya with my friend Takumi. | Yesterday I went to Shibuya with my friend Takumi. |
| zira_work | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka | I work as an engineer at a small company in Osaka | I work as an engineer at a small company in Osaka | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka. | I work as an engineer at a small company in Osaka. |

## 3. 区切りの設定(話し終えたとみなすまでの無音)

| 設定(確定後 / 認識途中) | 途中で切れた率 | 送られた文の WER | 話し終えてから送るまで |
|---|---:|---:|---:|
| **会話文(合成音声・言いよどみあり)** | | | |
| 旧: continuous=false | 33% | 25.3% | すぐ |
| **採用: 1.4s(文の途中なら 3.0s) / 2.6s** | 0% | 6.5% | 1.4s |
| 0.8s / 1.6s | 11% | 12.4% | 0.8s |
| 1.0s / 2.0s | 0% | 6.5% | 1.0s |
| 1.4s / 2.6s | 0% | 6.5% | 1.4s |
| 1.8s / 3.0s | 0% | 6.5% | 1.8s |
| 2.2s / 3.2s | 0% | 6.5% | 2.2s |
| 2.6s / 3.6s | 0% | 6.5% | 2.6s |
| 3.0s / 4.0s | 0% | 6.5% | 3.0s |
| **朗読(SAA + LibriSpeech)** | | | |
| 旧: continuous=false | 64% | 54.0% | すぐ |
| **採用: 1.4s(文の途中なら 3.0s) / 2.6s** | 7% | 11.4% | 1.4s |
| 0.8s / 1.6s | 34% | 31.5% | 0.8s |
| 1.0s / 2.0s | 24% | 21.8% | 1.0s |
| 1.4s / 2.6s | 7% | 11.4% | 1.4s |
| 1.8s / 3.0s | 5% | 10.8% | 1.8s |
| 2.2s / 3.2s | 3% | 10.0% | 2.2s |
| 2.6s / 3.6s | 2% | 8.9% | 2.6s |
| 3.0s / 4.0s | 0% | 8.6% | 3.0s |

## 4. 誤りの多かったクリップ(Chrome)

- **saa_mandarin69** (mandarin 22 male) WER 49%: please call steina ask her to bring these things with her from the store 6 lb of rice is no peace 5 6 levels of blue cheese and maybe a snake for her brother Pa
- **tts_haruka_name2** (haruka  -) WER 43%: thank you hey and I live in Tokyo
- **tts_zira_name2** (zira  -) WER 43%: thank you hey and I live in Tokyo
- **libri_61-70968-0022** (native  -) WER 38%: just fine for you to talk old man answer the lien soul and Apprentice
- **saa_korean34** (korean 20 female) WER 33%: please call Stella ask her to bring these things with her from the store six splits of fresh snow peas five thick slaps of blue cheese and maybe a sec for her b
- **saa_korean1** (korean 29 male) WER 32%: please call Stella let's go to bring these things with her from the store it's expensive or fresh she's no Peace by the thick slaps of blue cheese and maybe a s
- **libri_5142-36377-0010** (native  -) WER 31%: just not well just come over the ocean for rest and change a scene
- **libri_260-123286-0022** (native  -) WER 25%: 2 hours afterwards a terrible shock I woke me

## 5. 会話 1 文あたりの書き起こし時間(採用時の追加測定)

Whisper は内部で常に 30 秒ぶんを処理するため、短い発話では「音声の長さ × 倍率」より時間がかかります。
会話文 4 本(3.6〜5 秒)を Intel N100 で測った値です(`chunk_length` を 8〜15 秒にしても変わりませんでした)。

| モデル | 1 文あたり |
|---|---:|
| small.en(既定) | 約 3.5〜3.8 秒 |
| base.en | 約 1.2 秒 |

どちらも、名前・辞書の言葉を先に教えると「I'm Kyohei」「my friend Takumi」「Hokkaido」を正しく聞き取りました。

---

# 第 2 回: 検証のやり直しと改善(2026-12)

第 1 回の評価は「Whisper のほうが正確」まででした。第 2 回は、実際の使い方に近い条件を足して検証し直し、
その結果で書き起こしの処理 (`talk/stt.py`)・録音 (`recorder.js`)・区切り方 (`chat.js`) を直しました。
改善の一覧は [hearing_improvements.md](hearing_improvements.md) にあります。

## 2-1. 足した評価用の音声

| データ | 本数 | 内容 |
|---|---:|---|
| 会話文(`make_conv.ps1`) | 132 | 33 文 × 4 声。短い返事・名前・数字・質問・学習者の文法の誤り・言いよどみ・「Thank you.」。各文に「直前のナビの発言」付き |
| 声 | | Zira(米国英語・女性)/ Haruka(日本語・女性)/ Ichiro(日本語・男性)/ Ayumi(日本語・女性)。日本語の声は英語を日本語なまりで読む。特に Ichiro は強いカタカナ英語(「Thank you」→「サンキュー」) |
| 日本語で話した声 | 18 | 6 文 × 3 声 |
| 話していない音 | 8 | 無音・小さな雑音・部屋の雑音・ファン・キーボード・音楽・遠くのテレビ・息 |
| 部屋の条件(`augment.py`) | | quiet = -28 dB(マイクから遠い)/ loud = +20 dB で割れる / white10 = ファンの雑音 SN 比 10 dB / babble10 = 周りの話し声 SN 比 10 dB / opus24 = ブラウザの圧縮 24 kbps / late = 話し始めの 0.45 秒が欠ける |

すべて Windows の音声合成で作った音声です(人の声ではありません)。合成音声は人より読み方が一定なので、
数値は「設定どうしの比べ方」として使ってください。あなたの声での正確さは、設定画面の「聞き取りの記録」で確かめられます。
処理時間は第 1 回と同じ Intel N100(4 コア)での値です。

## 2-2. 改善前と改善後(small.en・アプリの既定)

同じ音声を、以前のアプリの書き起こし方 (`LEGACY`) と改善後の既定 (`HearOptions()`) で書き起こしました(small.en)。
「静か」は会話文 132 本 + LibriSpeech 12 本、ほかの条件は Haruka と Ichiro(小さい声・周りの話し声)または Haruka だけです。
参考に、改善後でビーム幅だけ 1 にしたものも載せます(項目 90)。

| 条件 | 本数 | 以前 | **改善後(既定)** | 参考: ビーム幅 1 |
|---|---:|---:|---:|---:|
| 静か(会話文 + 朗読) | 144 | 12.4% | **8.3%** | 10.0% |
| 　うち会話文 | 132 | 14.3% | **9.6%** | 10.8% |
| 小さい声(マイクから遠い) | 66 | 29.5% | **10.0%** | 16.3% |
| 周りの話し声 | 66 | 47.6% | **27.1%** | 24.7% |
| 音割れ | 33 | 2.6% | **1.6%** | 2.6% |
| ファンの雑音 | 33 | 3.7% | 3.7% | 3.2% |
| ブラウザの圧縮 (Opus 24kbps) | 33 | 2.1% | **1.1%** | 2.6% |
| 話し始めが欠ける | 33 | 27.4% | 28.4% | 36.8% |

声ごと(静かな会話文): Zira 2.1% → 1.6%、Haruka 2.1% → 1.6%、Ayumi 22.6% → 17.9%、**Ichiro 30.5% → 17.4%**。
強い日本語なまりの Ichiro は、小さい声のとき 57.4% → 18.9%、周りの話し声のとき 91.1% → 52.1% でした。

| 会話文の内訳(静か) | 以前 | 改善後 |
|---|---:|---:|
| 短い返事 | 20.4% | 20.4% |
| 名前・地名 | 21.5% | **9.5%** |
| 数字 | 0.8% | 0.8% |
| 質問 | 16.9% | 15.3% |
| 学習者の文法の誤りを含む文 | 14.8% | **8.5%** |
| 言いよどみ(途中で 1.2 秒止まる) | 13.2% | **6.6%** |
| 名前を正しく書けた割合 | 75.0% | 77.3% |
| 学習者の誤りを直さずに書けた文 | 13 / 24 | 13 / 24 |

| そのほか | 以前 | 改善後 |
|---|---|---|
| 話していない音から言葉を書いた | 1 / 8(遠くのテレビの声) | 1 / 8(同じ) |
| 日本語で話したときに何か書いた | 18 / 18(「Thank you for watching.」など) | 13 / 18 |

**書き起こしの時間**(会話文と日本語の声 414 本。Intel N100)

| | 平均 | 上位 10% の境目 | 上位 1% の境目 | 最長 | 10 秒を超えた本数 |
|---|---:|---:|---:|---:|---:|
| 以前 | 4.40s | 5.02s | 22.17s | 44.44s | 14 |
| 改善後 | **3.90s** | **4.26s** | **5.18s** | **10.92s** | **1** |

以前は、雑音や強いなまりで Whisper が自信をなくすと、やり直しを 6 回まで重ねて 20〜40 秒かかることがありました
(会話画面は 20 秒で待つのをやめて Chrome の結果を使っていました)。改善後はほとんど 6 秒以内に収まります。
一方、静かな会話文だけを見ると、候補を 5 つ並べるぶんと前処理のぶん、1 文の平均は 3.48 秒 → 3.89 秒と少し延びています。

わかったこと:

- **圧縮の影響は小さかった**(以前 2.1%・改善後 1.1%)。録音を WAV にした主な理由は、0.5 秒前から録れること(下)。
- **話し始めが欠けると、どちらの設定でも大きく崩れる**(Haruka: 静か 1.6〜2.1% → 欠けると 27〜37%)。
  直前のナビの発言を教えていると、欠けた部分をその言葉で埋めることがあります(「What are you interested in in English movies?」)。
  アプリでは聞き取りの 0.5 秒前から録音するので、この条件はほぼ起きません。
- **短い返事** は変わりませんでした。どちらも先に教えた文に引っぱられる例があり、以前は prompt の「My name is …」に
  引っぱられて「Yeah, I think so.」を「My name is Shibuya.」と書き、改善後は直前のナビの発言に引っぱられて
  「Sure, why not?」を「I would like to play a word game.」と書きました。
- **周りの話し声** は、ビーム幅 5 にすると強いなまりの声で少し悪くなりました(24.7% → 27.1%)。静かな声・小さい声で
  良くなる幅のほうが大きいので、ビーム幅 5 を既定にしています。

## 2-3. 設定ごとの比較(base.en・Haruka と Ichiro の会話文)

設定を 1 つずつ変えて比べました。速く回すため base.en で、日本語なまりの 2 声(66 本)を使っています。
Ichiro の強いなまりは base.en にはとても難しく、誤り率の値そのものは高めです。

**第 1 段階**(以前の形からの変更点を確かめる)

| 設定 | 静か | 小さい声 | 周りの話し声 | 短い返事 | 名前を正しく | 学習者の誤りをそのまま |
|---|---:|---:|---:|---:|---:|---:|
| 以前のアプリ (legacy) | 27.9% | 31.3% | 54.2% | 33.3% | 63.6% | 6/12 |
| 改善後(この段階) | 24.7% | 31.3% | 41.8% | 29.6% | 68.2% | 5/12 |
| 直前のナビの発言を使わない | 27.9% | - | - | 38.9% | 68.2% | 6/12 |
| 以前の形の prompt(直前の発言なし) | 27.1% | - | - | 35.2% | 59.1% | 6/12 |
| やり直しを 2 段階に | 25.3% | 28.2% | 42.6% | 37.0% | 68.2% | 5/12 |

- **直前のナビの発言**を教えると、短い返事が良くなった(38.9% → 29.6%)。
- **自然な文の prompt** は、以前の「Words: …」の形より名前を正しく書けた(59.1% → 68.2%)。
- **やり直しを 2 段階**にすると、1 本の時間の外れ値がなくなった(下の表)。誤り率は条件によって上下し、差は揺れの範囲だった。

| やり直し | 平均 | 上位 10% の境目 | 上位 1% の境目 | 最長 | 10 秒を超えた本数 |
|---|---:|---:|---:|---:|---:|
| 6 段階(以前と同じ) | 2.43s | 4.45s | 12.52s | 18.64s | 4 / 210 |
| 2 段階(採用) | 1.49s | 2.07s | 3.80s | 5.17s | 0 / 210 |

(会話文・日本語の声・周りの話し声などを合わせた 210 本。small.en ではそれぞれ約 3 倍の時間になる。
会話画面は 20 秒で待つのをやめて Chrome の結果を使うので、以前は時間切れも起きていた)

**第 2 段階**(既定値を決めたあと、同じコードで 1 つずつ)

| 設定 | 静か | 小さい声 | 判断 |
|---|---:|---:|---|
| 既定 | 23.4% | 29.5% | |
| 時刻も出す (without_timestamps=False) | 26.3% | - | 時刻は出さない(既定のまま) |
| hotwords でも名前・辞書を渡す | 23.4% | - | 差がないので使わない |
| VAD のしきい値 0.35 | - | 28.7% | 差が揺れの範囲なので変えない |
| やり直し 6 段階 | 23.4% | 26.6% | 時間の外れ値が出るので 2 段階のまま |
| ビーム幅 5 | 20.3% | - | small.en でも確かめて採用(2-7) |

ほかに、第 1 段階で「書く言葉の上限」(音声 1 秒あたり 6 トークン)も試しましたが、誤り率の差が見えなかったので既定では使いません。

## 2-4. 「話し終えた」の区切り方(`endpoint_eval.py`)

Chrome の認識結果の時刻から、会話画面の区切り方を模擬しました。

| 規則 | 文の種類 | 本数 | 途中で切れた | 送った文の WER | 待ち時間 |
|---|---|---:|---:|---:|---:|
| 以前 | 会話文(新) | 132 | 3% | 35.4% | 1.65s |
| 以前 | 朗読 | 59 | 7% | 11.4% | 1.46s |
| つなぎ言葉(well / to be honest など)でも長く待つ | 会話文(新) | 132 | 3% | 35.4% | 1.66s |
| **マイクにまだ声があれば待つ(採用)** | 会話文(新) | 132 | 3% | 35.4% | 1.65s |
| **マイクにまだ声があれば待つ(採用)** | 朗読 | 59 | 2% | 9.7% | 1.46s |

途中で切れた例を調べると、話し方ではなく、Chrome の認識サービスの返事が数秒止まっていたのが原因でした
(話している最中に結果が来なくなり、無音とみなして送っていた)。マイクの音の大きさで「まだ話している」を
確かめるようにすると、長い発話で途中で切れる割合が 7% → 2% になり、待ち時間は変わりませんでした。
会話文で残った 3% は、話し終えたあとに結果が遅れて届いたもので、録音は最後まで残っているため Whisper の書き起こしには影響しません。
つなぎ言葉の規則は差が出なかったので入れていません。

## 2-5. Chrome の聞き取り(会話文・日本語)

| 声 | 本数 | Chrome の WER |
|---|---:|---:|
| 全体 | 132 | 33.4% |
| Zira(米国英語) | 33 | 20.5% |
| Haruka | 33 | 4.7% |
| Ichiro | 33 | 51.6% |
| Ayumi | 33 | 56.8% |

日本語で話すと、Chrome は関係のない英語を書きました(「今日はちょっと疲れました」→「kill yourself」、
「週末は家族と京都に行きました」→「too much suicide」など)。Chrome が付ける自信の値は、日本語のとき 0.75〜0.97、
英語のとき 0.49〜0.97 で、見分けられませんでした。そこで、Whisper が何も書かなかったときに Chrome の文を送る場合は、
Claude に「当てにならない(日本語や雑音かもしれない)。意味が通らなければ聞き直して」と伝えるようにしました。

## 2-6. Chrome と Whisper の組み合わせ(`combine.py`)

| 組み合わせ | WER(base.en・2 声の会話文) |
|---|---:|
| Whisper だけ | 24.7% |
| Chrome だけ(名前・辞書で直したもの) | 28.2% |
| Whisper が空なら Chrome(アプリの動き) | 24.5% |
| Whisper が先に教えた言葉に引っぱられたら Chrome | 25.3% |

「引っぱられたら Chrome」は、そういう声を Chrome も聞き間違えていて、かえって悪くなったので入れていません。

## 2-7. 前処理・ビーム幅・ウォームアップ(small.en)

| 前処理(80Hz 以下を除く・声の大きさをそろえる) | 静か(会話文) | 小さい声 | 音割れ |
|---|---:|---:|---:|
| あり(既定) | 10.8% | **16.3%** | 2.6% |
| なし | 10.7% | 19.7% | 2.6% |

(どちらもビーム幅 1 で比べたもの)

| 候補の数(ビーム幅) | 静か(会話文) | 小さい声 | 周りの話し声 | 1 文の時間(静か・平均) |
|---|---:|---:|---:|---:|
| 1 | 10.8% | 16.3% | 24.7% | 3.71s |
| **5(既定)** | **9.6%** | **10.0%** | 27.1% | 3.89s |

| モデルを読み込んだ直後の 1 回目 | small.en | base.en |
|---|---:|---:|
| ウォームアップなし | 3.93s | 1.39s |
| ウォームアップあり(既定) | 3.70s | 1.36s |
| その後の平均 | 3.78s | 1.17s |

ウォームアップの効果は small.en で 0.2 秒ほどと小さめでした(ウォームアップそのものは起動時に裏で約 4 秒かかります)。
1 文の時間は、既定の設定で small.en が約 3.8 秒、base.en が約 1.2 秒です。

## 2-8. まだ確かめていないこと

- 実際の人の声とマイク(この評価はすべて合成音声で、マイクを通していない)。設定画面の「聞き取りの記録」と
  `personal_eval.py` で、あなたの声で確かめられます。
- ブラウザ側の録音 (`recorder.js`) は、合成した音での動き(0.5 秒前からの録音・WAV の形式・ナビの声のあとの巻き戻し)だけを確かめています。
