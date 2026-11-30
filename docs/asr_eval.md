# 聞き取りの評価(2026-11-30)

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
