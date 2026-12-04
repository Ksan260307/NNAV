# ローカル版の充実: 改善 500 項目

ローカル版(`python talk_main.py --local`・`backend: "local"`)は、Claude(LLM)を使わずに決まりで話すナビです。
インターネットもサブスクリプションもいらない代わりに、話せることとできることが限られていました。
会話・文法の決まり・翻訳・学ぶ画面を見直し、500 項目を改善しました。すべて実装済みです。
自己診断の確認は 987 → 1054 件。

見直す前に見つかった主な問題:

- 会話の話題は 12(質問 36)だけで、少し話すと同じ質問に戻った。起動し直すと、聞いた質問も話題も忘れていた。
- 反応できる気持ちの言葉は 15、過去の動詞は 12 だけ。ほかの発言には「I see!」のような決まり文句しか返せなかった。
- ナビの指示文(成長段階・できること・口調・お祝い・覚えていること・気にかけている予定)をほとんど読まず、
  どの段階・どの性格でも同じ話し方だった。
- 文法の決まりは 30 の形。英作文の添削も、その 30 の形しか確かめられなかった。
- 翻訳ボタンで訳せるのは教材にある文だけで、ナビ自身の返事の多くは訳せなかった。
- 「ジョークを言って」「クイズを出して」「〜ってどういう意味?」「つづりは?」などの頼みごとに答えられなかった。
- 学ぶ画面の AI ロールプレイ・読み物・質問箱・テーマを指定したドリルは「ローカル版では使えません」(409)だった。
- Claude Code CLI も API キーも見つからないと、自動(`auto`)の起動がそこで止まった。

材料の数:

| | 前 | 後 |
|---|---|---|
| 会話の話題 | 12(質問 36) | 30(質問 120。どれもやさしい言い方・日本語訳・ナビ自身の答えつき) |
| 反応できる気持ちの言葉 | 15 | 34 |
| 反応できる過去の動詞 | 12 | 60(9 つの種類) |
| 文法の決まり | 30 | 150 |
| 訳せる文 | 教材の文だけ | 決まった文 1384・枠つきの文 88・単語の意味 529 |
| 読み物 | なし | 38(書き下ろし 14・台本の会話 24) |
| 質問箱 | なし | よくある質問 34 + 文法レッスン・教材・単語の意味 |
| ロールプレイ(自由に答える) | なし | 台本 24 場面 + よくある流れ 3(自分で作る場面の手がかり 26 組) |
| ジョーク・「どっちがいい?」 | なし | 12・8 |

## 1. 起動(10)

1. 自動(`backend: "auto"`)で Claude Code CLI も API キーも見つからないときは、止まらずにローカル版で起動する
   (`talk_main.make_llm`)。
2. そのときは「Claude Code CLI も API キーも見つからないので、ローカル版で起動します」と理由を出し、Claude を使う方法
   (CLI を入れる・API キーを設定して起動し直す)も添える。
3. `--backend cli` / `api` をはっきり指定したときは、これまでどおり、見つからなければ止まる(勝手にローカル版にしない)。
4. ローカル版の起動の知らせを `talk_main.local_llm()` の 1 か所にまとめ、「学ぶ画面(ロールプレイ・読み物・質問箱・問題)も
   すべて使えます」と伝える。
5. ローカル版はナビごとに作る。ナビを切り替えると、そのナビのフォルダの会話の流れを読み込む。
6. `TalkNavi` が作られたときに `llm.attach(navi)` を呼び、ナビのフォルダに会話の流れを保存できるようにした
   (Claude の版には `attach` がないので何もしない)。
7. ナビを保存するとき(`TalkNavi.save`)に、ローカル版の会話の流れも保存する(`save_state`)。
8. 会話画面のはじめの知らせを、ローカル版でできること(30 の話題・言い直し・クイズ・しりとり・ジョーク・フレーズ・💡・📖・
   学ぶ画面)が伝わる文にした。
9. 会話画面は、ローカル版かどうかを 1 つの値(`state.local`)で見る。
10. API の版を 16 にした(`/api/hints` を足したため。画面とサーバの版がちがえば、これまでどおり起動し直しを案内する)。

## 2. ナビの指示文を読む(10)

11. ローカル版も Claude と同じ指示文を受け取り、そこから成長段階・できること・口調・気分・覚えていることなどを読む
    (`local_llm._context`)。読めないところは既定の値で話す(`_CTX_DEFAULTS`)。
12. 成長段階(EGG〜NAVI)と段階の番号を読み、その段階でできることだけをする: 言い直し・話題の提案・フレーズを教える・
    少し背伸びした言い方。
13. 段階の書かれていない指示では、すべてできることにする。
14. 「名前を知るのがいちばん大事」「名前をまだ知らない」という指示を読み、名前を聞く(2 回まで)。
15. ナビの気分(cheerful・energetic・sleepy・a bit down・very curious・calm)を読み、「How are you?」の答えや、
    眠いときのあくびに使う。
16. 最近のあなたの気分(落ち込みぎみ・ごきげん)を読み、落ち込みぎみなら、フレーズ・背伸びした言い方・口ぐせを足さずにそっと話す。
17. 覚えていること(名前・住まい・好きなもの・仕事・家族やペットなど)を読む。「(sensitive)」「(?)」のついたものは使わない。
18. 時刻(曜日・日付・時・分)と「夜遅い」を読み、時刻・日付の質問の答え、朝・夜に合う質問、おやすみのあいさつに使う。
19. 話し始めの指示(久しぶりの日数・ふだんのリズムか・その日はじめてか・前回の話・気にかけている予定)を読む。
20. ほめられること(身についた形・使った語の数・続けて話した日・発言が長くなった)と、今日の目標フレーズ・使い直す時期の
    表現・教えた表現を使えたことを読む。

## 3. 口調・性格の設定(10)

21. 口調(とてもくだけた・ていねい・ふつう)で、あいさつ(Hey / Hello / Hi)と決まり文句の相づちを変える。
22. ユーモア(なし・ふつう・多め)を読み、「ジョークなし」の設定では、頼まれたジョークの前に「I'm not great at jokes」とひとこと断る。
23. 質問の多さ(少なめ・ふつう・多め)を読み、少なめなら、ときどき質問の代わりにナビ自身のことを話す。
24. ほめる量(控えめ・ふつう・多め)を読み、多めなら伸びをほめたあとに「Great job!」を足す。控えめなら、使った語の数と
    発言の長さはほめない。
25. 直し方の設定(直さない・言い直す・ヒントを足す)を読む(23 章)。
26. 日本語の添え方(つまったら・ときどき・なし)を読み、やさしい質問に日本語を添えたり、聞き直しに日本語訳をつけたりする。
27. 返事の長さの目安(Reply length: usually N-M)を読み、返事に入れる文の数の上限にする。
28. 英語のやさしさ(やさしく・少しむずかしく・自動)と CEFR を読み、「やさしく」の設定・A1・発言が平均 4 語未満・EGG では、
    やさしい言い方の質問を使う。
29. 口ぐせを読み、15% くらいの返事で 1 つ使う(落ち込みぎみのとき・つらい話のときは使わない)。
30. 好きなもの・苦手なもの(性格の設定と、ナビが会話で言った好み)を読み、「Do you like X?」の答えや自己紹介に使う。

## 4. 返事の組み立て(10)

31. 返事を、置き場所(最初に言うこと・反応・添えること・質問)と大事さを持つ文のまとまりで組み立てる(`_Reply`)。
32. 質問は 1 つの返事に 1 つだけ(2 つ目からは落とす)。
33. 文が多すぎたら、大事でないものから落とす(上限は返事の長さの目安 + 1。少なくとも 2 文)。
34. 最初に言うこと(お祝い・あいさつ)は大事な順に、ほかは足した順に並べる。
35. 組み立ての順を決めた: ゲームの途中 → 日本語・ローマ字 → 別れ → お祝い・話し始め → 名前・あいさつ → 頼みごと →
    雑談・ナビへの質問・発言への反応 → 仕上げ(言い直し・ほめる・フレーズ・質問)。
36. 頼みごとに答えた返事には、新しい質問を足さないことがある(聞き直し・ジョーク・クイズ・つづりなど)。
37. 考え中(Um… / Let me think)とお悔やみの返事には、新しい質問を足さない。
38. つらい話(悲しい・さみしい・心配・家族の病気など)には「そっと」返し、フレーズ・背伸びした言い方・口ぐせを足さない。
39. すべての文に日本語訳をつけ、返事のまとまりの訳も覚える(翻訳ボタンですぐ訳せる)。
40. 言い直しをしたときは、決まり文句の相づちを言い直しに置きかえる(同じ返事に両方入れない)。

## 5. 30 の話題と 120 の質問(10)

41. 話題を 12 から 30 に増やした(今日・週末・食べ物・料理・趣味・仕事・学校・旅行・映画・音楽・本・ゲーム・スポーツ・健康・
    英語・ふるさと・季節・家族・動物・買い物・テクノロジー・自然・カフェ・休日・将来・思い出・毎日の生活・乗り物・
    ファッション・日本)。
42. 質問を 36 から 120 に増やした(話題ごとに 4 問)。
43. どの質問にも、やさしい言い方と日本語訳がある(「わからない」と言われたら、やさしい言い方で聞き直す)。
44. どの質問にも、ナビ自身の答えとその日本語訳がある(「あなたは?」と聞き返されたら、ナビが自分の答えを言う)。
45. 一度聞いた質問は、すべての話題を一回りするまで聞かない(聞いた質問は 80 まで覚える)。
46. 一回りしたら、また聞いてよいことにする(直近の 12 問は避ける)。
47. 朝の質問(今日の予定・朝にすること)は 15 時より前だけ、1 日のふり返りの質問(今日はどうだった?)は 15 時から聞く(`WHEN`)。
48. もう知っていることは聞かない(出身を知っていれば「Where are you from?」、仕事を知っていれば
    「Are you working or studying now?」など 8 問。`SKIP_IF`)。
49. 発言の言葉から話題を見つけ(30 の話題の言葉。いちばん多く見つかった話題。`find_topic`)、その話題の質問を次に聞く。
50. あなたの質問に近いナビの質問を探し(言葉の重なり。`similar_question`)、ナビ自身の答えで答える
    (「What's your favorite season?」など)。

## 6. 話題の選び方(10)

51. 最近の 6 つの話題は、続けて選ばない。
52. 話がはずむ話題(指示の「Topics they get chatty about」)を先に選ぶ(話題を提案できる段階から)。
53. 設定の「話したい話題」を先に選ぶ。
54. 学ぶ目的(日常・旅行・仕事・試験・趣味)に合う話題を先に選ぶ(`GOAL_TOPICS`)。
55. やさしく話すときは、答えやすい 10 の話題(今日・食べ物・趣味・家族・動物・季節・毎日の生活・週末・カフェ・音楽)を先に選ぶ。
56. 「避けたい話題」に当たる話題は選ばない(話題の名前・日本語の名前・話題の言葉で見る)。
57. 最近答えが短かった話題(指示の「Topics that got short answers lately」)は選ばない。
58. 短い答え(2 語以下)が 2 回続いたら「Can you tell me a little more?」と聞き、3 回続いたら、話がはずむ話題を
    「Shall we talk about …?」と提案する。
59. BUDDY の段階から、6 往復に 1 回くらい、覚えていることから聞く(「How is your dog?」「Do you still like …?」
    「How's work these days?」「How's the weather in …?」「Have you had … lately?」)。
60. 練習中の形(三単現・過去形・未来・現在完了・比較・冠詞・前置詞・-ing など 15 種類)を使う機会になる質問を、
    3 往復に 1 回くらい聞く(`FOCUS_QUESTIONS`)。

## 7. 名前(10)

61. 「my name is ken」のように、名前が小文字でも聞き取る。
62. 「Call me Ken.」は大文字で始まる語だけを名前にする(call me later を名前にしない)。
63. 「Hi, I'm Ken.」「I am Yuki!」のような短い自己紹介も名前として聞く(8 語までの文で、I'm / I am のあとの大文字で始まる 1 語)。
64. 「I'm Japanese.」「I'm Fine, thanks.」「I'm Tired.」のような国・言葉・気持ち・ようすの語は名前にしない。
    「I'm going to …」「I'm Ken's sister.」「I'm From Tokyo.」も名前にしない。
65. 「What's your name?」のあとなら、「Ken.」「It's Ken.」だけでも名前として聞く。
66. 名前を聞いたら「Nice to meet you, Ken! I'm Navi.」と返し、新しい話題の最初の質問から始める。
67. 同じ名前をもう一度言われたら「I know, Ken! I remember your name.」と返す。
68. 名前を知らなければ名前を聞く(2 回まで。EGG の段階ではいちばん大事なこと)。
69. 会話で聞いた名前を覚え(`heard_name`)、振り返りで記憶に入る前でも、その名前で呼んで名前を聞き直さない。
    聞いた名前はナビのフォルダに保存し、次に起動しても覚えている。
70. 成長画面で名前を忘れさせると、会話で聞いた名前も忘れ、名前を聞いた回数も 0 に戻す(`LocalLLM.forget`)。

## 8. あいさつと話し始め(10)

71. 「Good morning / afternoon / evening」には、同じ時間帯のあいさつで返す。
72. 「Hi! I went to Kyoto.」のように、あいさつのあとに話の中身があれば、あいさつは短く(Hi!)して中身に反応する。
73. 2 日以上あいだが空いたら「Welcome back!」「It's been N days.」と迎える(BUDDY の段階からは「I missed you.」)。
74. ふだんのリズムで来た人(週 1 回など)には、毎回「久しぶり」とは言わず「Good to see you.」と迎える。
75. その日はじめてなら、時間帯のあいさつ(Good morning など)から始める。
76. 眠い気分のナビは、話し始めにときどきあくびをする(*Yawn*... sorry, I'm a little sleepy.)。
77. 気にかけている予定があれば、話し始めに聞く(その前なら「Good luck!」、終わったあとなら「How did it go?」)。
78. 前回の話の題があれば、ときどき「Last time, we talked about X. Anything new?」と聞く。
79. 話し始めのあいさつのあとは「How are you today?」と聞く。
80. 「How are you?」には、ナビの気分に合わせて答え(7 通り)、「How about you?」と聞き返す。

## 9. 別れと時刻(10)

81. 「Bye」「See you」などの別れには、名前を呼んで「It was fun talking with you. See you next time!」と返す。
82. 「Good night」「bed」「おやすみ」や、22 時〜4 時の別れには「Good night! Sleep well.」と返す。
83. 指示に「また話すのを楽しみにしていると言ってよい」とあれば、「I look forward to talking again!」を足す。
84. 別れの返事には質問をつけない。
85. ゲームの途中でも、別れを言ったらゲームを終えて別れの返事をする。
86. 別れは、指示(「The operator is saying goodbye for now.」)と言葉の両方で見つける。
87. 「What time is it?」に、指示の時刻で答える。
88. 「What day is it?」「What's the date today?」に、曜日と日付で答える。
89. 夜遅いときは、話し始めに「It's late! Don't stay up too late.」と添える。
90. 夜遅いときに「tired」「sleepy」と言われたら、「It's getting late. Maybe get some rest soon?」と休むよう声をかける。

## 10. 気持ち(10)

91. 反応できる気持ちの言葉を 15 から 34 に増やした(angry・stressed・lonely・relaxed・proud・worried・scared・upset・
    frustrated・surprised・confused・disappointed・full・cold・hot・energetic・motivated・free・glad など)。
92. 気持ちの言葉の前に強める言葉(so / very / really / a little / kind of / super など)があっても見つける。
93. 「I'm not happy.」「I don't feel good.」のような打ち消しには、打ち消しの意味で返す。
94. 「I was sad.」「I felt proud.」のような過去の気持ちには、過去の気持ちとして返す。
95. 「so-so」には「I hope things get better soon.」、「not bad」には「Not bad is good!」と返す。
96. 「My mother is sick.」のように家族や友だちの具合が悪いときは、その人を気づかう(my → your に言い換えて)。
97. 「My grandfather passed away.」のようなお悔やみには「I'm here if you want to talk.」とそっと返し、質問も足さない。
98. 悲しい・さみしい・心配などの気持ちには「そっと」返す(フレーズ・背伸びした言い方・口ぐせを足さない)。
99. good / fine / great / okay のような落ち着いた答えには短く返し、言い直しと次の質問につなげる。
100. 気持ちの言葉への返事は、すべて日本語訳つき(`FEELINGS_JA`)。

## 11. したこと(10)

101. 反応できる過去の動詞を 12 から 60 に増やし、9 つの種類(出かけた・食べた・見た・買った・人と会った・休んだ・勝った・
     なくした・ほかのこと)に分けた(`PAST_KIND`)。
102. 種類ごとに、反応の言い方を用意した(`PAST_REACT`)。
103. 種類ごとに、もう一歩聞く質問を用意した(直前に聞いた質問はくり返さない。`FOLLOW`)。
104. 勝った・受かったなどの話には「I'm proud of you!」を足す。
105. 「I had a great day.」「I had a tough week.」のような 1 日の感想には、よい日か大変な日かで返し、
     「What did you do?」「What happened?」と聞く。
106. 「I went home / to bed」「I got up」「I got tired」のように、話の中身にならない過去の文には、過去の反応をしない(`_PAST_SKIP`)。
107. 過去の文は、間違いを直したあとの形から読む(「I go to Kyoto last week」も went として反応する)。
108. just / also / finally / really などがはさまっていても見つける(I just finished my homework.)。
109. 反応に入れる相手の言葉は短く切る(長い文をそのままくり返さない。`_clip`)。
110. because で理由を話してくれたら、「That makes sense.」のように軽く反応する。

## 12. 予定と、いましていること(10)

111. 「I'm going to / I will / I want to / I'd like to / I have to / I need to / I hope to / I'm planning to」などの予定・
     したいことに反応する(13 の言い方)。
112. 予定は「you're going to …」「you want to …」のように、相手の立場の言い方で返す(`PLAN_MODAL`)。
113. 試験・面接・試合などの予定には、がんばっての気持ちで返す(`LUCK_WORDS`)。
114. 旅行・お出かけの予定には旅の反応、楽しいことの予定には楽しみの反応をする。
115. have to / need to の予定には、がんばってねの反応をする。
116. eat / drink / have の予定には「Yum! That sounds good.」と返す。
117. 「I have a test tomorrow.」「I have a party next week.」のような予定の出来事に、がんばって・楽しんで・もっと聞かせての
     3 通りで返す(a / an も自然に付ける)。
118. 「I'm cooking dinner now.」のような、いましていることに反応する(boring・interesting・morning などの -ing の語は除く)。
119. 予定(tomorrow / next week / on Friday / in 3 days など)を言った文を、気にかける予定として記録する(次に話すときに聞く)。
120. 気にかけていた予定の結果(「It went well.」「I passed!」など)を話したら、その予定は聞き終えたことにする(`OUTCOME`)。

## 13. 好き嫌い・できること・意見(10)

121. 「I like / love / enjoy / I'm into / I'm a big fan of X」に反応する。
122. ナビも好きなもの(性格の設定・ナビが言った好み)なら「Me too!」と返し、どこが好きか聞く。
123. 「I like it.」のように指す言葉だけなら、「Me too! It's great, right?」と返す。
124. 「I don't like / I hate / I can't stand / I'm not a fan of X」に反応する。
125. 「I don't like X anymore.」には「もう好きじゃないんだね」と返す(覚えていた好きなものから外す。28 章)。
126. 「My favorite X is Y.」に反応し、理由を聞く(because があれば聞かない)。
127. 「I can X.」に反応し、どうやって覚えたか聞く(see / hear / try / understand などは除く)。
128. 「I can't X.」「I've never X.」に、はげます返事をする。
129. 「I've been to X.」に、行ったことのある所として反応する。
130. 「I think … / In my opinion …」の意見には相づちを打ち、理由を聞く(because があれば聞かない)。

## 14. 自分のこと(10)

131. 「I live in X.」「I'm from X.」に、住み心地やどんな所かを聞く。
132. 「I'm a teacher / nurse / student」などの仕事(42 種類)と「I work as …」に反応する(学生には学生の反応)。
133. 「I work at / for X.」に反応する。
134. 「I study / I'm learning / I major in X.」に反応する。
135. 「I'm 25 years old.」に「Thanks for telling me.」と返す。
136. 「My birthday is May 3.」に「I'll remember that.」と返す。
137. 「I have a dog / two cats」などのペット(11 種類)に反応する。
138. 「I have two brothers / a little sister」などの家族に反応する。
139. 「It's so hot / raining / windy today.」などの天気(10 通り)に反応する。
140. 1 つの発言に話の中身がいくつかあるときは、いちばん前に出てきたものに 1 つだけ反応する(同じ位置なら大事な順)。

## 15. 雑談と相づち(10)

141. お礼(Thank you / Thanks)に「You're welcome!」などと返す。中身のある発言のお礼なら、中身に反応したうえで短く返す。
142. ほめ言葉(You're so smart / I love you / Good job)に返す。
143. おわび(Sorry / My bad)に「No worries!」などと返す。
144. 笑い(haha / lol / 😂)に返す。
145. 同意(I agree / Me too / Exactly)に返す(8 語までの短い発言のとき)。
146. 考え中(Um… / Hmm / Let me think)には「Take your time.」「No rush!」と待ち、新しい質問をしない。
147. 「I don't know」「I'm not sure」「I forgot」には「That's okay! It's a hard question.」などと返し、ほかの質問にする。
148. 決まり文句の相づちを、口調(くだけた・ていねい・ふつう)と話の明るさ(うれしい話・つらい話)で選ぶ。
149. 同じ相づちを続けない(直近 4 つに使ったものは選ばない)。
150. ROOKIE の段階からは、相づちにときどき名前を添える(「Nice, Ken!」)。

## 16. はい・いいえ・聞き返し(10)

151. 「Yes」「No」の短い答えには、直前の質問の中身でくり返して返す(Do you like cooking? → Oh, you like cooking! Nice.)。
152. 質問の種類(do / did / are / have / can / is)ごとに、はい・いいえの返し方を用意した(`yes_no_kind`・`echo_answer`)。
153. 「No, I didn't.」には「That's okay.」のように、責めない返し方をする。
154. くり返しが質問で終わるときは、それを最後に聞いた質問にする(わからないと言われたら、それをやさしく言い直す)。
155. 6 語以上の答えは、くり返さずに中身に反応する。
156. くり返せないときは、はい・いいえの相づち(3 通りずつ)で返す。
157. 「Yes, I do」「I did」「Of course」「Sure」もはい、「Not really」「Not yet」「Never」もいいえとして聞く。
158. 20 語以上話せたら、ときどき「たくさん話せたね」とほめる(ほめる量が控えめなら言わない)。
159. 「What about you?」「And you?」と聞き返されたら、直前のナビの質問に、ナビ自身の答えで答える。
160. 「…, and you?」のように文の最後で聞き返されたときも、中身に反応したうえでナビ自身の答えを足す。

## 17. ナビへの質問(10)

161. 「What's your name?」「Who are you?」に、ナビの名前で自己紹介する。
162. 「How old are you?」に「出会った日に生まれたので N 日目」と答える。
163. 「What do you like?」に、性格の設定の好きなもの(とナビが言った好み)で答える。
164. 「What's your favorite X?」に、話題の質問のナビ自身の答えで答える(なければ好きなものから)。
165. 「Do you like X?」に、好きなもの・苦手なものの設定で答え、決まっていなければ言葉で決める(同じ言葉にはいつも同じ答え)。
166. 「Do you like me?」に「Of course! I always enjoy talking with you.」と答える。
167. 「What do you think about X?」に答え、あなたの考えを聞き返す。
168. 「Can you X?」に、話す・手伝う・練習することなら「Yes, I can!」、ほかは「できないけど、英語で話せるよ」と答える。
169. 「Do you know X?」に「まだよく知らないから教えて」と答える。
170. 「What is the capital of …?」のような物知りの質問には、ローカル版は調べられないと答えて考えを聞く。3 語以上のほかの質問には
     「Good question!」と返す。

## 18. ナビ自身のこと(10)

171. 「Where do you live?」に「I live in your computer.」と答える。
172. 「Do you sleep?」に、あなたがいない間は眠り、夢も見ると答える。
173. 「Can you eat?」に、食べられないけれど食べ物の話は好き、と答える。
174. 「What are you doing?」「What did you do?」に、あなたと話している・待っていた、と答える。
175. 「Are you a boy or a girl?」「Do you have a girlfriend?」に、ナビらしく答える。
176. 「Can you speak Japanese?」に、少しわかるけれど英語で練習しよう、と答える。
177. 「Can you search the internet?」に、ローカル版は調べられないけれど、話して練習できる、と答える。
178. 「Tell me about yourself.」に、ナビの名前・好きなもの・生まれて何日目かで自己紹介する。
179. 「Are you lonely?」「Are you busy?」「Can you sing?」など、合わせて 16 のナビ自身への質問に答える(`SELF_ANSWERS`)。
180. 質問が少なめの設定では、話題の質問の代わりに、その話題のナビ自身の答えを話す(同じことはくり返さない。30 まで覚える)。

## 19. 頼みごと: 英語の確かめ・言い方・意味・つづり(10)

181. 「Is this correct?」「Check my English」「Did I make a mistake?」で、直前の発言(または「:」のあとの文)を決まりで確かめる。
182. 見つかった間違いは「You can say X instead of Y.」と言い、日本語で理由も添える(2 つまで)。
183. 間違いがなければ「That looks good to me!」と言い、「よくある間違いしか確かめられない」と正直に添える。
184. 確かめる文がないとき・日本語のときは、何か英語で言ってみて、と頼む。
185. 「How do you say 猫 in English?」に、日本語の言い方の表と単語の意味表から答え、「Try saying it!」と添える。
186. 英語の言い方を聞かれたら(How do you say "see you"?)、そのまま言える、と答える。
187. 「What does X mean?」「What's X in Japanese?」に、単語の意味表(529 語)や決まった文の訳で答え、その聞き方はいい勉強法だとほめる。
188. 「What does that mean?」には、翻訳ボタンの使い方を教える。
189. 知らない言葉は、まだ知らないと正直に言い、教えてと頼む。
190. 「How do you spell beautiful?」に、1 文字ずつ(B-E-A-U-T-I-F-U-L)答える。

## 20. 頼みごと: 話題・やさしさ・できること(10)

191. 「Let's talk about X.」で、30 の話題のどれかなら、その話題の質問を始める。
192. 話題にない言葉なら「Sure! Tell me about X.」と聞く。
193. 「Change the topic」「Something else」で、話題を変えて新しい質問をする。
194. 「Speak more slowly / easier」「Too difficult for me」で、やさしい言い方に切りかえ、直前の質問をやさしく言い直す
     (会話の流れとして保存する)。
195. 「Use more difficult words」「Too easy for me」で、ふつうの言い方に戻す。
196. 「What can you do?」「Help」に、ローカル版でできること(話す・質問・フレーズ・言葉のゲーム・クイズ・よくある間違いの確かめ)を答える。
197. 「Teach me a phrase」「Teach me some English」で、教材のフレーズを 1 つ教える(日本語つき)。
198. 「Ask me a question」で、「Would you rather …?」の質問(8 問)をする。
199. 「Why?」「Why do you ask?」に「あなたのことを知りたいから」と答え、直前の質問をもう一度聞く。
200. 名前やあいさつに答えた発言は、頼みごととしては見ない(1 つの返事で 2 つの答えをまぜない)。

## 21. ゲーム: ジョーク・クイズ・しりとり(10)

201. 「Tell me a joke」「Make me laugh」「One more joke」でジョークを言う(12 本。日本語訳つき)。
202. ジョークは順番に言い、言った数を保存する(起動し直しても、同じジョークから始めない)。
203. 「Quiz me」「Give me a quiz」で、単語の意味表から日本語を見せて英語を聞くクイズを出す(3〜8 文字の語・短い意味だけ)。
204. クイズの答えは、元の形でも変化した形(plays・studied・running など)でも正解にする(`lemma_candidates`)。
205. まちがえたら最初の文字をヒントに出し、2 回目か「わからない」で答えを教える。
206. 正解・答えのあとは「Want another one?」と聞き、Yes なら次の問題、No なら終える。
207. 「Let's play word chain」「shiritori」で、英語のしりとりを始める(ナビから。単語の意味表の 3〜9 文字の語)。
208. しりとりで、前の語の最後の文字で始まらない語・もう出た語は言い直してもらう。「Um, apple」のような前置きの語は飛ばす。
209. 8 往復続いたら「楽しかった!」と終える。ナビが言える語がなくなったら「You win!」と負けを認める。
210. 「Stop the game」「Quit」でゲームを終える。ゲームと関係のない話(4 語以上)をしはじめたら、ゲームを終えてその話に答える。

## 22. わからないとき・日本語・ローマ字(10)

211. 「I don't understand」「Pardon?」「Could you repeat that?」には、最後の質問をやさしい言い方で言い直す
     (「Sorry about that! Let me say it more simply: …」)。
212. 日本語を添える設定なら、その言い直しに日本語訳もつける。
213. 最後の質問がなければ、やさしい質問に切りかえる(「Sorry! Let's try something easier.」)。
214. 音声の聞き取りが不確かだったとき(指示に書かれる)は、よく聞き取れなかったのでもう一度、と頼む。
215. 日本語だけの発言には、日本語の言い方の表(75 の言い方)で英語の言い方を教え、言ってみるよう促す。
     表になければ「I think...」「I want to say...」から英語で言ってみるよう促す。
216. 「〜は英語で何て言うの?」に、その語の英語で答える(言い方の表・単語の意味表を逆に引く)。
217. 「こんにちは」「おはよう」などには、英語であいさつを返してから英語の言い方を教える。
218. 英語の文に日本語の言葉がまじっていたら(I ate 寿司.)、その語の英語を「By the way, …」と添える。
219. ローマ字の日本語(arigatou・oishii・tsukareta・otsukare など 27 語)を、英語の言い方に直して教える。
220. 音声の聞き取りがローマ字の日本語を書いたかもしれないとき(指示に書かれる)と、3 語以下の短い発言で、ローマ字を探す。

## 23. 言い直しとヒント(10)

221. 言い直しができる段階から、間違いのあった文を正しい形でさりげなく言い直す(「Oh, you went to Kyoto last week?」)。
222. 言い直しは「I → you」「my → your」のように、相手の立場の言い方にする(`_swap`)。
223. was は I / we のあとのときだけ were にする(He was … はそのまま)。
224. 「with you」「to you」の you は me に言い換える(I talked with you → you talked with me)。
225. 文の先頭の he / she / the などは小文字にして「Oh, he goes …?」とつなぐ。
226. 言い直すのは、間違いのあった最初の 1 文(12 語まで)だけ。質問文は言い直さない。
227. 相手の言葉をくり返して反応したときは、言い直しを重ねない。
228. 「ヒントを足す」の設定なら、「Tip: say X instead of Y.」と日本語の理由を足す。
229. 「直さない」の設定では、言い直しもヒントも出さない。
230. 言い直しのもとは、決まり(150)で直した文。言い直しにも日本語訳(「…」ってこと?)をつける。

## 24. ほめる・フレーズ・挑戦(10)

231. 今日の目標フレーズを使えたら、「Nice! You used today's phrase.」とすぐ反応する。
232. 前に教えた表現を使えたら、「Nice! You used "X"!」と反応する。
233. 身についた形(練習中の形を続けて正しく使えた)を「You've really got the hang of "X"!」とほめる。
234. 使った英単語の数・続けて話した日数・発言が長くなったことを、数字を入れてほめる。
235. フレーズを教えられる段階から、4 往復に 1 回、教材のフレーズを 1 つ教える(いまの話題に近いもの・まだ教えていないもの・
     レベルに合うもの)。
236. 教えたフレーズは 30 まで覚え、くり返さない(全部教えたら最初から)。教えたフレーズは振り返りで「教えた表現」になる。
237. 今日の目標フレーズがあれば、ときどき「Here's a little challenge: try using "X" in our chat!」と誘う。
238. 使い直す時期の表現があれば、ときどき「Remember this one? "X"」と思い出させる。
239. NAVI の段階(挑戦ができる段階)では、正しい文に「You could also say "…"」と少し背伸びした言い方を教える(12 の形)。
240. 落ち込みぎみのとき・つらい話のときは、フレーズ・背伸びした言い方・長く話せたほめ言葉を足さない。

## 25. お祝い・特別なこと(10)

241. 成長段階が上がったら「少し成長できた気がする」と喜び、できるようになったこと(話題の提案・フレーズ・英語の手伝い)を 1 つ伝える。
242. NAVI のあとの ★ が増えたら、きずなが深まったことを伝える。
243. 誕生日には「Happy birthday, Ken!」と言い、すてきな一日を願う。
244. 誕生日を過ぎてから話したら「Happy belated birthday!」と言い、遅れたことをあやまる。
245. 出会ってからの記念日に、お礼を言う。
246. 話した日の節目(N 日)に、お礼を言う。
247. 会話の回数の節目(about / more than N times)に、お礼を言う。
248. 前より親しくなったときは「It's always nice talking with you.」と添える。
249. 眠っている間に見た夢を、日本語訳つきで話す。
250. お祝い・特別なことは、指示に書かれた 1 つだけを、あいさつより前に言う。

## 26. ナビから話しかける(10)

251. 設定画面の「試しに話す」では、新しい名前・口調で自己紹介し、好きなもの・口ぐせを入れて、やさしい質問で終える。
252. その自己紹介のあいさつを口調で変える(ていねい: It's very nice to meet you. / くだけた: Great to meet you!)。
253. 気にかけている予定があれば、それを話題に話しかける(その前なら Good luck!、終わったあとなら How did it go?)。
254. 眠っている間に見た夢を話し、「What do you think it means?」と聞く。
255. ふたりの思い出を「Do you remember? …」と話題にする。
256. 思い出がなければ、前回の話の題から「Anything new?」と聞く。
257. あなたの好きな話題(避けたい話題を除く)を「Shall we talk about X?」と提案し、その話題の質問をする。
258. ナビの好きなものを「ちょうど X のことを考えてたんだ。あなたも好き?」と話す(避けたい話題を除く)。
259. 好きなものがなければ、ナビの考えたこと(8 通り。新しく覚えた言葉・あなたの所の天気・前の話など)を話す。
260. どれにも当たらなければ「Hey, are you still there?」と話しかけ、話題の質問をする。話しかけもすべて日本語訳つき。

## 27. 日本語訳(翻訳ボタン)(10)

261. ナビの返事を作るとき、文ごとの日本語訳を覚えておき(800 まで)、翻訳ボタンですぐ訳す。返事のまとまりの訳も覚える。
262. 決まった文の訳の表を作った(会話の材料・フレーズ集・ロールプレイの台本・文法レッスンの例文・読み物・質問箱の例文。
     合わせて 1384 文。`local_ja.table`)。
263. {x} の入る文(88 の枠)も訳す。{x} が 1 語で意味がわかれば、意味に置きかえる。
264. 枠を読むとき、引用符の中の枠は引用符まで、ほかの枠は文の切れ目をまたがないようにする(取りちがえない)。
265. 決まった文字の多い枠から試す(短い枠に先に当たらない)。
266. 訳せない文は、知っている単語の意味だけを並べ、ローカル版では文として訳せないと正直に伝える(`word_notes`)。
267. 文ごとに訳し、訳せる文と訳せない文がまじっていても、訳せる文は訳す。
268. 大文字・小文字・引用符・空白のちがいを気にせずに表を引く。
269. 会話のエンジンの言い回し(決まった文・枠)は、読み込むときに表へ登録する(どの返事も翻訳ボタンで訳せる)。
270. 単語の意味表を逆に引いて、日本語の単語の英語を出す(「猫」→ cat。`word_to_en`)。

## 28. 振り返り: 覚えること(10)

271. 名前・住んでいる所・出身(I grew up in … も)を覚える。
272. 好きなもの・苦手なもの(it / that などは除く。「anymore」のときは苦手にしない)を覚える。
273. 仕事(42 種類と I work as …)・職場(I work at / for …)・学校(… University / College / High School)を覚える。
274. 家族やペット(a dog / two cats / a sister …)と、その名前(My dog's name is Pochi. / My sister is called Aya.)を覚える。
275. 家族の仕事(My mother is a nurse.)を覚える。
276. 年齢と誕生日(日付として読めるときだけ)を覚える。
277. お気に入り(食べ物・色・季節・動物・映画・スポーツ・歌・バンド・歌手・本・ゲーム・飲み物・場所・教科・アニメ・果物)を覚える。
278. できること(I can play the piano.)・話せる言葉(I speak Japanese and English.)・趣味(My hobby is …)を覚える。
279. 「I don't like X anymore」「I no longer have a car」「I quit my job」「I moved out of Osaka」で、覚えていたことを忘れる。
280. 「I passed the exam」「I got the job」「I won the game」「I got married」「I graduated」などの大きな出来事を、思い出として覚える。

## 29. 振り返り: 間違い・気分・レベル、眠る(10)

281. 間違いは grammar.py の決まり(150)で見つけ、元の形・直した形・種類・説明を記録する(よく間違える形・復習カードになる)。
282. 練習中の形(三単現・過去形・未来・現在完了・比較)を正しく使えたら、「正しく使えた」と記録する(その発言にその形の間違いがあれば除く)。
283. 話の明るさを、うれしい言葉・つらい言葉と打ち消し(not happy)から -1〜1 で決める(亡くなった・別れたは強くつらい話)。
284. 会話で上手に使えた表現(教材の 3 語以上のフレーズ・by the way・to be honest・it depends など 12 の言い方)を 2 つまで記録する。
285. ナビが言った自分の好み(Yes, I love X! / I'm not a big fan of X.)を、ナビの性格として覚える。
286. 英語のレベルの目安を、語数・文の長さ・つなぎの言葉(because / although など)・間違いの数から決める
     (6 語未満と日本語の発言では決めない)。
287. ナビの気持ちの動き(うれしさ・ほめられた・短すぎる答え)を、発言の明るさ・ほめ言葉・語数から決める。
288. 眠るとき、今日の話題(3 つまで)・話した回数・したこと・予定を、相手の立場の言い方(they went to …)で短くまとめる。
289. 眠るとき、話題に合う夢を見る(20 の話題の夢と、どの話題にも合う夢)。
290. 眠るとき、ナビの自己紹介を引き継ぎ(なければ決まった文)、その日にナビが言った好みも性格として残す。

## 30. 会話の流れの保存(10)

291. 会話の流れ(いまの話題・聞いた質問・最後の質問・最近の相づち・話した話題・ゲーム・やさしく話すか・名前を聞いた回数・
     教えたフレーズ・ジョークの数・訳・読んだ読み物・ナビが話した自分のこと・聞いた名前)を、ナビのフォルダの
     `local_state.json` に保存する。
292. 書きかけのファイルを残さない書き方で保存する(`atomic_write_json`)。保存できなくても話せる。
293. 保存の形に版の番号(1)をつけた。
294. 読み込むときに数の上限をかける(聞いた質問 80・相づち 12・話題 30・フレーズ 30・読み物 20・名前 40 文字)。
295. `local_state.json` を、ナビごとのファイルの一覧(`PER_NAVI_FILES`)に入れた。
296. 会話の流れの要約(往復の数・話題・聞いた質問の数・最近の話題・ゲーム・やさしく話すか・訳の数・教えたフレーズ)を
     `LocalLLM.stats()` で見られる。
297. 返事・振り返り・学ぶ画面の答えは 1 つずつ順に作り、同時に来ても会話の流れがこわれない。
298. 読み物を選んだら、その題をすぐ保存する(次は別の読み物を選ぶ)。
299. 古い形の保存や、項目の足りない保存でも、読めるところだけ読む。
300. Claude の版に切りかえても `local_state.json` は消さない(ローカル版に戻ったときに続きから話す)。

## 31. 文法: to + 動詞・助動詞・元の形(10)

301. 文法の決まりを 30 から 150 に増やした(日本語を話す人によくある間違いを 25 種類の見出しで足した)。
302. want / need / would like のあとの to 抜け: want go → want to go、'd like eat → 'd like to eat、
     Would you like go → Would you like to go、need buy → need to buy、want pay by card → want to pay by card
     (名詞にもなる pay は、払い方・払う物が続くときだけ。equal pay・live music・more sleep は直さない)。
303. want + 人 + to: want you come → want you to come。
304. 直したあとに見つかる間違いも直す(We want visit to Nara → We want to visit Nara)。
305. 助動詞のあとの to・-ing: You must to study → You must study、I can swimming → I can swim、I'll going → I'll go。
306. 助動詞の重なり: will can → will be able to、didn't can → couldn't、can't be able to → can't。
307. did / does のあとの元の形: Did you went → Did you go、didn't wanted → didn't want、doesn't likes → doesn't like、
     Does he likes → Does he like。
308. can のあとの元の形: I can played → I can play、He can speaks → He can speak。
309. to のあとの元の形: want to visited → want to visit。
310. 1 つの文に間違いがいくつあっても、決まりを 3 回まで見直して直す(`grammar.fix`)。

## 32. 文法: 過去形と「いまの形」(10)

311. まちがった過去形: teached → taught、buyed → bought など(よくまちがえる語)。
312. was + 過去形: I was went → I went。
313. 過去の時(yesterday / last week / two days ago)と一緒の「いまの形」を過去形に: I go to Kyoto last week → I went to Kyoto last week。
314. 主語は I / we / they / you / he / she と、my mother・my sister・my boss などの人(My sister go to Tokyo yesterday →
     My sister went to Tokyo yesterday)。
315. 「いまの形」と過去の時のあいだに 5 語まではさまっていても見つける(I go to the new cafe with my friend last week)。
316. この決まりを三人称の -s の決まりより先に見る(My sister go … yesterday を goes ではなく went に)。
317. 前に did・will・can・to・let's などがあるときは直さない(Did you go to Kyoto last week? / I want to go …)。
318. 間に別の主語・過去形・-ed の語・つなぎの言葉(and / but / because / when / every / usually など)があるときは直さない。
319. 現在完了と過去の時: I've been to Kyoto last year → I went to Kyoto last year、I have seen him two days ago → I saw him two days ago。
320. 過去の時の言い方: yesterday・last night / week / weekend / month / year / 季節 / 曜日・N days / weeks / months / years ago
     (two・three・a few・several も)。

## 33. 文法: -ing・疑問詞・語順・現在完了(10)

321. 前置詞のあとの -ing: before go → before going、Thank you for come → Thank you for coming、good at swim → good at swimming。
322. interested in to learn → interested in learning、I'm used to get → I'm used to getting。
323. How about go → How about going、finished to read → finished reading。
324. like / love のあとの動詞: like play → like playing、love read → love reading(would like / 'd like と、a / the の前は除く)。
325. 疑問詞: How do you think → What do you think、What means 'otsukare'? → What does 'otsukare' mean?
326. 文の中の疑問の語順: know where is the station → know where the station is、know what time is it → know what time it is。
327. know what should I do → know what I should do。
328. very much の位置: I like very much sushi → I like sushi very much。very looking forward → really looking forward。
329. 現在完了: I have ever been → I have been、I'm living in Tokyo since 2020 → I've been living in Tokyo since 2020、
     I know him since … → I've known him since …。
330. ago の位置: before two years → two years ago。

## 34. 文法: 冠詞・a / an・複数形・数と量(10)

331. 国の名前の the: the America → America。
332. 数えられない名詞の a: a homework → some homework、have a time → have time。
333. 仕事・立場の a / an: I'm student → I'm a student、He is engineer → He is an engineer。
334. 国籍の a: I'm a Japanese → I'm Japanese。a my → my。
335. a / an: an university → a university、a ice → an ice、an good → a good。
336. 不規則な複数形: childrens → children、childs → children。
337. One of my friend → One of my friends、two brother → two brothers。
338. every days → every day、this days → these days。
339. 数と量: How many money → How much money、many time → a lot of time、a lots of → a lot of。
340. most: Most of people → Most people、Almost people → Most people、the most of → most of。
     一致: There is many → There are many、news are → news is。

## 35. 文法: 前置詞・比較・while / during・年齢(10)

341. arrive: arrived to the station → arrived at the station、arrived to Tokyo → arrived in Tokyo(町・国の名前は in)。
342. by walk → on foot、near from → near、close from here → close to here。
343. 時の前置詞: at the morning → in the morning、in night → at night、in weekend → on the weekend。
344. 日付と月と年: in July 4th → on July 4th、on October → in October、born at 1990 → born in 1990。
345. agree: agree you → agree with you、with you opinion → with your opinion。
346. Sorry for late → Sorry for being late。
347. 比較: more easy → easier、the most cheap → the cheapest。
348. taller then → taller than。
349. while / during: during I was … → while I was …、While the summer vacation → During the summer vacation。
350. 年齢: I have 20 years old → I am 20 years old、I'm 25 years → I'm 25 years old。

## 36. 文法: いらない語・言葉の選び方・気持ち・つづり(10)

351. 動詞のあとのいらない前置詞: explain about → explain、mentioned about → mentioned、Please contact with → Please contact、
     marry with → marry。
352. attended to the meeting → attended the meeting、entered into the room → entered the room、joined to the club → joined the club。
353. approached to me → approached me、resembles to → resembles、We lack of → We lack。
354. 人を言う動詞: asked to him → asked him、told to me → told me、makes me to feel → makes me feel、Let's to go → Let's go。
355. 意味の重なり: returned back → returned、been to there → been there、back to home → back home、to visit to → to visit。
356. lend / borrow・tell / say: borrow me → lend me、said me → told me、teach me your email → tell me your email。
357. 組み合わせの動詞: made a photo → took a photo、did a mistake → made a mistake、made my homework → did my homework、
     did a party → had a party、open the TV → turn on the TV。
358. まぎらわしい書き方: to loose → to lose、Your welcome → You're welcome、should of → should have、Thanks God → Thank God、
     everyday → every day。
359. 気持ちの -ed と be: I'm so boring → I'm so bored、I'm worry → I'm worried、I'm enjoy → I enjoy、I'm not agree → I don't agree。
360. つづり: beautifull → beautiful、tommorow → tomorrow。

## 37. 文法: 正しい文を間違いと言わないために(10)

361. よくある間違い 131 文をすべて直すことを、自己診断で確かめる。
362. まぎらわしい正しい文 261 文を集め、どの決まりも間違いと言わないことを、自己診断で確かめる。
363. ローカル版の英語(読み物・大事な点・質問箱の例文・ロールプレイのよくある流れ・ジョーク・話題の質問。469 文)に指摘が出ないことを、
     自己診断で確かめる。
364. プロジェクトの英文 3,800 あまり(教材・レッスン・読み物・台本など)で、わざと書いた間違いの例のほかに指摘が出ないことを確かめた。
365. 決まりごとに、当ててはいけない形を見る条件(前の語・文の始め・決まった語のあと)をつけた(`_prev_not`・`_prev_in`・`_sentence_start` など)。
366. go shopping の決まりが「going to swimming lessons」のような正しい文に当たらないようにした
     (lessons・class・school・club・team などが続くときは直さない)。
367. a / an は、つづりではなく音で見る(an hour・a uniform・an honest mistake・a European city・an MRI は直さない)。
368. 助動詞のあとの過去形の決まり(can played)は、別の動詞の元の形にもなる語(saw・found・fell)と had を見ない。
369. 月の名前・場所の名前の決まりは、大文字のときだけ当てる(may・march などのほかの語に当てない)。
370. 決まりが重なったときは前の決まりが勝つ(同じところを 2 回直さない)。

## 38. ロールプレイ: 台本の場面(10)

371. 学ぶ画面の「自由に答える」ロールプレイを、ローカル版でも使えるようにした(前は「ローカル版では使えません」)。
372. 台本の 24 場面は、Claude に渡すのと同じ指示から題で場面を見つけ、台本の流れでナビが相手役をする(`local_teach.roleplay_reply`)。
373. ナビは相手役のせりふを言い、あなたの答えに決まった言葉(サイズ・人数・支払い方法など)が入っていれば次の段へ進む。
374. 自由に答える段は、英語が 1 語でもあれば次へ進む。
375. 1 つの答えで次の段にも答えていたら、その段は飛ばす。
376. 答えがわからなければ「Sorry, I didn't quite catch that.」と同じせりふで 1 回だけ聞き直し、2 回目は「Okay.」と次へ進む。
377. お礼を言われたら「You're welcome!」と添えてから、次のせりふを言う。
378. 最後の段のあとは答えに合わせて締めくくり(Thank you → You're welcome! Take care. / Sure → Great! See you soon.)、[END] で終える。
379. あなたから先に話しかけて、それが最初の段の答えになっていれば、次の段から始める。
380. 台本の行が見つからない会話(前の版の会話など)でも、最後に言った段から続ける。

## 39. ロールプレイ: 自分で作る場面(10)

381. 「自分で場面を作る」も、ローカル版で使えるようにした(書いた場面に近い台本か、よくある流れでナビが相手をする)。
382. 書いた場面の手がかりの言葉(日本語・英語)で、近い台本を探す(26 組。入国・空港・落とし物・道・ホテル・苦情・予約・病院・
     薬局・返品・職場・遅刻・面接・会議・誘い・週末・タクシー・駅・美容院・デリバリー・服・近所・自己紹介・カフェ・食事・買い物)。
383. 細かい場面から順に見る(入国 → 空港 → … → カフェ → 食事 → 買い物)。
384. 台本のない食事と買い物には、よくある流れ(食事の注文 6 段・買い物 5 段)で相手をする。
385. どれにも当たらなければ、ふつうの会話の流れ(あいさつ → 用件 → くわしく → ほかに → あいさつ)で相手をする。
386. 英語の手がかりは単語の区切りで見る(chocolate の late・chair の hair に当たらない。複数形の s / es は当たる)。
387. 「ラーメン屋で注文する」「寿司」「居酒屋」「ハンバーガー」は食事の流れにする。
388. 「お土産を買う」「プレゼント」「gift」は買い物の流れにする。
389. 書いた相手の役(You play: …)も手がかりにする(役をナビに任せたときは使わない)。
390. cafe と café のどちらでも、カフェの台本にする。

## 40. ロールプレイ: 聞き返し・日本語・沈黙・帰る(10)

391. 「Sorry?」「Pardon?」「Could you say that again?」には「Sure, no problem.」と同じせりふを言い直す(聞き直しの回数に数えない)。
392. 日本語だけの答えには「Sorry, I only speak English.」と英語で言うよう促す(2 回目は次の段へ)。
393. 黙っているという知らせが来たら「Take your time.」と待つ(2 回目は次の段へ)。
394. 「Bye」「I have to go」「I'm done」「Let's stop」と言えば、場面の途中でも締めくくって [END] で終える。
395. 「[…]」のような画面からの知らせは、答えの言葉として数えない。
396. 学ぶ画面の場面一覧に、ローカル版では「自由に答える」ボタンを出す(台本の画面なしで、ナビが場面の流れで相手をする)。
     やった回数は「自由 ✓ N 回」、実績「アドリブ上手」は台本なしのロールプレイ(どちらの版でも)で数える。
397. 場面を終えたあとの「自由に答えてみる」ボタンも、ローカル版で出す。
398. 「自分で場面を作る」の見出しとボタンを、ローカル版では「近い場面の流れで、ナビが相手をします」「始める」にした。
399. 始めの知らせを、ローカル版では「台本の画面なし。ナビは場面の流れで相手をし、答えは決まりで確かめます」という中身にした。
400. ロールプレイの相手役は、会話の流れ(聞いた質問・話題・往復の数)を変えない。

## 41. ロールプレイのふり返り(10)

401. ロールプレイのふり返りも、ローカル版で作る(Claude と同じ指示・同じ形 `CoachResult`)。
402. あなたの行ごとに決まりで確かめ、同じ直しは 1 回だけにする(8 つまで)。
403. ロールプレイでは、直した文全体は出さない(行ごとの直しだけ)。
404. すすめられて「No.」と答えたら「No, thank you.」、「Yes.」なら「Yes, please.」をすすめる(直前の相手の行が
     「Would you like …?」「Anything else?」などのとき)。
405. お店で「I want X」→「Could I get X, please?」、「I want to X」→「I'd like to X.」、「Give me X」→「Could I have X, please?」をすすめる
     (X が動詞のとき「Could I get pay …」にはしない)。
406. 「What?」→「Sorry, could you say that again?」、「Again.」→「Could you say that again, please?」、
     「I don't understand.」→「Sorry, I didn't catch that.」をすすめる。
407. 長い文・because などでつないだ文には、言い換えをすすめない(そのままがよい)。
408. よかったところ(ていねいな言い方・質問できた・最後まで英語で、など)を 2 つまで具体的に書く。
409. ひとことを日本語で書く: やりとりの回数・直しの数・次のコツ(please を使う・理由や数を足す・自分から質問する)。
410. レベルの目安も出す(短すぎるときは出さない)。

## 42. 英作文の添削(10)

411. 英作文で、決まり(150)で見つかる間違いを直し、行ごとに直した文を作る。
412. 直したところごとに、元の形・直した形・説明を出す(8 つまで)。
413. 正しいけれど、もっと自然な言い方を 9 の形ですすめる(I enjoyed. → I had a great time! / See you again → See you soon! /
     What's your hobby? → What do you like to do in your free time? など)。
414. 会話の「少し背伸びした言い方」(12 の形)も、英作文の言い換えに使う。
415. 間違いのある文には言い換えをすすめない(まず直す)。
416. よかったところを具体的に 2 つまで書く(he / she のあとの -s・過去形・because などのつなぎ・質問・I think・気持ちの言葉・量)。
     つなぎは文をつないだときだけ数える(Thank you so much の so・When is …? の when・after school の after は数えない)。
417. 間違えた形はほめない(三単現をまちがえた英作文では、-s をほめない)。
418. ナビのひとことを英語で 1〜2 文書く: うれしい話か大変な話かで変え、話題に合う一言(25 の話題)や、予定には
     「Good luck with your plans!」を添える。
419. レベルの目安を、文の長さ・つなぎの言葉・時制のはば・むずかしいつなぎ(although / however など)・語の種類・間違いの割合から、
     控えめに出す(6 語未満では出さない。C1 以上は出さない)。
420. Claude の版と同じ形(直した文・直し・もっと自然な言い方・よかったところ・ひとこと・レベル)で返すので、画面はそのまま使える。

## 43. 読み物: 選び方(10)

421. 学ぶ画面の読み物を、ローカル版でも使えるようにした(前は「ローカル版では使えません」)。
422. 書き下ろしの読み物を 14 本用意した(物語・日記・会話・記事・メール。A1〜B1。Mika's New Bike・A Rainy Sunday・
     A Café with Cats・The Lost Umbrella・Why Do We Yawn?・The Robot Who Wanted to Sing など)。
423. ロールプレイの台本 24 場面を、会話の読み物にした(相手のせりふとお手本の答え。英語の題と役の名前つき)。合わせて 38 本。
424. 種類(物語・日記・会話・記事・メール)・レベル・話題・興味・まだ読んでいないかで、いちばん合うものを選ぶ。
425. 話題は日本語でもよい(「猫」→ cat。単語の意味表と 30 の話題の名前から英語の言葉にする)。
426. 読んだ読み物(20 まで)は選ばない。読んだ題はナビのフォルダに保存する。
427. 「長めにする」と、頼まれた長さに近いものを少しだけ選びやすくする。
428. あなたのレベルに近いものを選ぶ(B2 以上なら、いちばん上の B1)。
429. Claude に渡すのと同じ指示と材料(種類・レベル・話題・興味・学習中の表現・長さ)から選ぶ(`reading_from`)。
430. 今日のおすすめに、ローカル版でも「読み物: 用意した物語・会話から」を出す。

## 44. 読み物: 中身・リテリング(10)

431. どの読み物にも、文ごとの日本語訳がある(読む・聞く・訳を見るがそのまま使える)。
432. どの読み物にも、内容の質問(選択肢と説明つき)がある。会話の読み物は「X のあとに何と言う?」の問題を台本から作る。
433. 選択肢の順番は毎回まぜる。
434. 語注(むずかしめの語と意味)をつける。会話の読み物は、単語の意味表から 6 語まで選ぶ。
435. リテリングで言えるとよい大事な点を用意した(会話の読み物はお手本の答え)。
436. 学習中の表現が読み物に入っていれば、「使った表現」として返す。
437. 読み物の文は翻訳の表に入れる(会話の翻訳ボタンでも訳せる)。
438. 38 本すべてが、画面に出す前の形の確かめ(`la.reading_out`)に通ることを自己診断で確かめる。
439. リテリングもローカル版で確かめる: 大事な点の言葉の半分以上が入っていれば「言えた点」にする
     (元の形と変化した形、café と cafe は同じ語に数える)。
440. リテリングの結果に、言えた点・抜けた点・決まりでの直し・お手本・言えた割合に合わせたひとことを返す。

## 45. 質問箱: よくある質問(10)

441. 質問箱を、ローカル版でも使えるようにした(前は「ローカル版では使えません」)。
442. よくある質問 34 個に、説明・例文(英語と日本語)・使えるフレーズ・次に聞くとよい質問を用意した。
443. 日本語の言い方: よろしくお願いします・お疲れさま・いただきます・がんばって・大丈夫・すみません・楽しみにしてる・〜してもいい?
444. 言葉の違い: for と to・in / on / at・a と the・say / tell / speak / talk・see / look / watch・hear と listen・borrow と lend・
     interested と interesting・fun と funny。
445. 数と量の違い: much / many / a lot of・some と any・few と a few。
446. 文法: 現在完了・will と be going to・過去形の作り方・三単現の s・比較級・to と -ing・have to と must。
447. 会話のコツ: ていねいなお願い・聞き取れなかったとき・相づち・How are you? への答え方・自己紹介。
448. 発音と数: L と R の発音のコツ・時刻や日付の言い方。
449. 聞き方の手がかりを質問ごとにいくつも用意し、言い方がちがっても同じ質問に当てる(「for と to ってどう使い分けるの?」も
     「for と to の違いは?」に)。
450. よくある質問の例文は、翻訳の表とドリルの問題にも使う。

## 46. 質問箱: 探し方(10)

451. 「この文は合ってる? I want go to Kyoto.」のような確かめは、質問の中のいちばん長い英文を決まりで確かめ、
     直した文・理由・もっと自然な言い方を返す。
452. 間違いがなければ、ローカル版の決まりでは見つからなかった(よくある間違いの形だけを確かめている)と正直に言う。
453. 「X ってどういう意味?」「What does X mean?」に、教材のフレーズ・よくある質問の例文・読み物の語注・単語の意味表から、
     意味と例文を返す。
454. 会話の文から調べたときは(📖 調べる)、その文の訳も添える。
455. 「〜は英語で?」に、日本語の言い方の表・教材のフレーズの日本語から英語を返し、教材の例文も添える。
456. ローマ字(arigatou)で聞いても、英語の言い方を返す。
457. 文法の呼び方(三単現・現在完了・前置詞・関係代名詞・仮定法・受け身など 26)で、文法レッスンの説明・ポイント・例文・
     よくある間違いを返す(学ぶ画面のレッスン名も添える)。
458. 1〜5 語の英語だけの質問は、意味を聞いたものとして答える。
459. どれにも当たらなければ、ローカル版の質問箱で答えられること(よくある質問 34・文法レッスン 18・教材のフレーズ・単語の意味)と、
     聞き方の例を案内する。
460. 探す順を決めた: 文の確かめ → 意味 → よくある質問 → 日本語の言い方 → 文法レッスン → 短い英語の意味 → 日本語の文。

## 47. ドリル(10)

461. テーマを指定したドリルを、ローカル版でも作れるようにした(前は「ローカル版では使えません」)。
462. テーマに合うよくある質問の例文から、違いを聞いた語を空欄にする選択問題と、日本語から言う問題を作る(「for と to」など)。
463. テーマに合う文法レッスン(2 つまで)の練習問題を入れる。
464. 問題が足りなければ、テーマに合う教材(題・説明・フレーズの言葉で探す)から、並べ替え・空欄・言う練習を作る。
465. 合う教材がなければ、よく使うひとことの教材から作り、題でそれを伝える。
466. 題に「(用意した教材から)」とつけ、用意した問題であることがわかるようにする。
467. Claude に渡すのと同じ指示から、問題の数とテーマを読む(`drills_from`)。
468. 弱点ドリル(自分の間違いから)では、会話の間違いと最近の英作文の直しを「直して言う・書く」問題にして、用意した問題の前に置く(3 問まで)。
469. どの問題も、画面に出す前の形の確かめ(`la.drills_out`)に通る。
470. 会話のふり返りの「この間違いから問題を作る」ボタンを、ローカル版でも出す。

## 48. 会話のふり返り(10)

471. 会話のふり返りに、話した話題(3 つまで)・発言の回数・語数をまとめる。
472. よかったところを 3 つまで書く(話した量・具体的な形・1 回の発言が長め)。
473. 直したいところを決まりで 5 つまで出す(同じ直しは 1 回)。
474. 正しいけれど、もっと自然な言い方を 5 つまで出す。
475. 話した話題に合う「使えると便利な表現」を、まだ使っていないものから 5 つまで出す(30 の話題ごとに合う教材から)。
476. 質問をしなかった会話には、会話を続けるひとことの教材を先にすすめる。
477. 次の目標を、いちばん大事な直しの種類から決める(22 の種類ごとの目標。例: 過去形 → 昨日のことを過去形で 3 文話す)。
478. 新しい種類の間違い(to + 動詞・助動詞・-ing・冠詞・複数形・前置詞・比較・語順・現在完了・数と量・いらない語・言葉の選び方・
     つづり)にも目標を用意した。
479. 直しがなければ、短い答えには「1 文つけ足す」、質問がなければ「ナビにも質問を返す」、ほかは「便利な表現を 1 つ使う」を目標にする。
480. レベルの目安も出す(短すぎるときは出さない)。

## 49. 画面: 答え方のヒント・調べる・学ぶ画面(10)

481. 会話画面で、ナビの返事に質問があれば、返事の下に 💡 答え方のヒントを 2 つまで出す(英語と日本語。押すと書き出しが入力欄に入る。
     答えまで言ったジョークのなぞなぞには出さない)。
482. ヒントは 76 の質問の形(What did you eat …? / Do you like X or Y? / What's your favorite …? / Have you ever …? / How do you get to …? / Who is …? など)から作る。
     ナビの 120 の質問は、どれも質問に合う答え方になる(選ぶ質問は I prefer、any … or … は Yes / No、行き方は By など)。
483. ヒントは Claude の版でも出す(LLM は使わない)。`GET /api/hints?text=` で、最後の 600 字の中の最後の質問から作る。
484. 新しい返事が来たら古いヒントを消す。ヒントの「×」で止め、設定画面の「ナビの質問の下に 💡 答え方のヒントを出す」で戻せる。
485. 会話画面の「📖 調べる」を、ローカル版でも出す(用意した説明・教材・単語の意味から調べる)。
486. 学ぶ画面のローカル版の知らせを「英作文・ロールプレイの答えは決まりで確かめ、読み物・質問箱・ドリルは用意した教材から作ります。
     すべての機能が使えます」にした。
487. AI 先生のタブで、ローカル版のボタンを「読み物を選ぶ」「このテーマで集める」、待ちの表示を「選んでいます…」にした。
     見出しの説明も「ナビが、用意した教材と決まりで、あなたに合う教材と直しを選びます」・「用意した物語・会話(38 本)から英文を選びます」に。
488. 読み物・質問箱が空のときの説明を、ローカル版の中身(用意した物語・会話から / 用意した答えから)に合わせた。
489. 質問箱の入力欄と送るボタンを、ローカル版でも使えるようにした。
490. 学ぶ API(AI ロールプレイ・読み物・リテリング・質問箱・テーマのドリル)の「ローカル版では使えません」(409)をなくした。

## 50. 道具と確認(10)

491. ローカル版のナビとターミナルで話す道具 `tools/talk_local_chat.py` を足した(サーバも Claude も使わない。ナビの成長・記憶は本物)。
492. 話している最中に `/ja`(直前の返事の訳)・`/hint`(答え方の例)・`/check 文`(文法の確かめ)・`/ask 質問`(質問箱)・
     `/stats`(会話の流れ)が使える。
493. `--data-dir` で、そのフォルダのナビと話す(記憶が残る)。省くと一時フォルダで話し、終わると消す。
494. `--demo` で、決まった会話・英作文の添削・カフェのロールプレイ・読み物・質問箱・文法の決まり・答え方のヒントを流して見せる。
495. `--stats` で、用意した材料の数(話題・質問・気持ち・ジョーク・単語・訳・決まり・読み物・質問箱・場面・教材)を出す。
496. 自己診断に `test_local_mode` を足した(文法 392 文・ロールプレイ・添削・読み物・リテリング・質問箱・ドリル・ふり返り・名前・
     ヒント・起動・画面・道具)。
497. 学ぶ画面の自己診断を、「ローカル版では使えない(409)」の確かめから、ローカル版で実際に動くことの確かめ
     (ロールプレイ・読み物・リテリング・質問箱・テーマのドリル)に変えた。
498. 自動(auto)で CLI も API キーもないときにローカル版になること、cli を指定したときは止まることを自己診断で確かめる。
499. 自己診断の確認は 987 → 1054 件。
500. ローカル版の説明(README・`docs/learning.md`)を新しい中身に合わせ、この一覧を足した。

## 関係するファイル

- `talk/local_llm.py`: 会話のエンジン(指示文を読む・返事の組み立て・名前・あいさつ・反応・頼みごと・ゲーム・言い直し・
  ほめる・お祝い・話しかけ・振り返り・眠る・会話の流れの保存)
- `talk/local_talk.py`(新): 会話の材料(30 の話題・気持ち・過去の動詞・反応・ナビ自身の答え・ジョーク・夢・単語の意味・
  答え方のヒント)
- `talk/local_ja.py`(新): 翻訳(決まった文・枠つきの文・単語の意味・日本語 → 英語・ローマ字)
- `talk/local_teach.py`(新): 学ぶ画面(添削・ロールプレイ・読み物・リテリング・質問箱・ドリル・ふり返り)
- `talk/grammar.py`: 文法の決まり(30 → 150)・直したあとの見直し
- `talk/learn.py`: 学ぶ API の 409 をなくした・ローカル版の弱点ドリル・読み物のおすすめ
- `talk/navi.py`・`talk/navis.py`: ローカル版の会話の流れの読み込み・保存・忘れる・ナビごとのファイル
- `talk/server.py`・`talk/web/assets/common.js`: `/api/hints`・API の版 16
- `talk_main.py`: 自動のときのローカル版・起動の知らせ
- `talk/web/assets/chat.js`・`talk/web/assets/style.css`: 💡 答え方のヒント・📖 調べる・ローカル版の知らせ
- `talk/web/settings.html`・`talk/web/assets/settings.js`: ヒントを出すかの設定
- `talk/web/learn.html`・`talk/web/assets/learn.js`・`talk/web/assets/learn-ai.js`: 学ぶ画面のローカル版(自由に答える・
  自分で作る場面・読み物・質問箱・ドリル)
- `tools/talk_local_chat.py`(新): ターミナルで話す・デモ・材料の数
- `tools/talk_selftest.py`: `test_local_mode` と、学ぶ画面のローカル版の確認
