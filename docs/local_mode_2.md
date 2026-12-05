# ローカル版の充実: 改善 500 項目(第 2 弾)

ローカル版(`python talk_main.py --local`・`backend: "local"`)は、Claude(LLM)を使わずに決まりで話すナビです。
第 1 弾([local_mode.md](local_mode.md))で 30 の話題・150 の文法の決まり・学ぶ画面のローカル版をそろえました。
第 2 弾では、学習者が言いそうな発言・短い答え・質問箱の質問・英作文を数百流して返事を一つずつ見直し、
見つかった問題をもとに 500 項目を改善しました。すべて実装済みです。自己診断の確認は 1054 → 1159 件。

見直す前に見つかった主な問題:

- ナビの質問への短い答え(「Sushi.」「At 7.」「By train.」「Osaka.」)には、ほとんど「Oh, really?」のような決まり文句しか
  返せなかった。答えの中身を読んでいなかった。
- 言ったばかりのことを聞き返した(「I usually get up at 6.」→「When do you wake up?」・「I work from home.」→
  「Do you work, or are you a student?」・「I'm reading Harry Potter.」→「Do you read books?」)。
- 調子の合わない反応があった(「I had a fight with my friend.」→「Yum, you had a fight!」・「I have a headache.」→
  「Oh, you exercise! Nice.」・「I want to live abroad.」→「Have a great trip!」・「My boss is so strict.」→「Sounds good!」・
  「Maybe.」→「Nice!」)。
- 「Do you remember my name?」「Merry Christmas!」「What's the past tense of go?」「Can you recommend something?」
  のような質問・あいさつ・頼みごとに、関係のない返事をした。
- ゲームはクイズとしりとりだけ。クイズの途中の「I'm hungry.」も答えとして採点し、20 の質問・なぞなぞ・早口言葉・
  ならべかえは「わからない」になった。
- 質問箱は、英語の質問の多くに冠詞のレッスンを返し(「How do you pronounce comfortable?」に in / on / at の説明)、
  「go の過去形」「hot の反対」「make と do」「もったいない」などに答えられなかった。
- 英作文の添削は「Yesterday I go」「We was」「its difficult」「so crowd」、小文字の i や english を直せず、
  見つからない間違いがあるとレベルを高く見積もった。
- 見直しの途中で見つかったバグ: 「おやすみ」を「I have a day off.」にした・したことへの反応の日本語に `{vj}` `{p}` が
  そのまま出た・「I am agree with you.」を「Oh, gree with you!」と言い直した・納豆の反応の日本語が英語のままだった・
  質問箱が「mean」の中の「an」で冠詞のレッスンを選んだ・「Yes.」へのくり返しが「you want to try any new hobbies!」に
  なった・「どっちがいい?」の答えに理由を 2 回聞いた・深掘りの質問の途中にフレーズを教えて話の流れを切った。

材料の数:

| | 第 1 弾のあと | 第 2 弾のあと |
|---|---|---|
| 短い答えの読み方 | なし | 43 種類(答えに合わせたひとこと 55・続きの質問 18) |
| ナビが知っていること | なし | 366(食べ物・飲み物 80・場所 81・動物 24・スポーツ 24・映画 24 …の 16 種類) |
| 季節の行事・体調・困ったこと・よい知らせ・うれしいこと | なし | 18・10・27・12・5 |
| ようすの言葉(よい・よくない) | なし | 70 |
| ゲーム | クイズ・しりとり | 6 種類(なぞなぞ 22・早口言葉 16・20 の質問 32・クイズ 4 種類・ならべかえ 371 語) |
| ジョーク・「どっちがいい?」 | 12・8 | 40・30 |
| 言葉の質問 | なし | 不規則動詞 122・反対の言葉 256・似た言葉 65・発音 83・例文 86・ちがい 34・言い回しの意味 53 |
| 文法の決まり | 150 | 168 + 大文字の決まり 5(添削と質問箱だけ) |
| 質問箱のよくある質問 | 34 | 54 |
| 読み物 | 38(書き下ろし 14) | 44(書き下ろし 20。季節の読み物 6) |

## 1. 短い答えを読む(10)

1. ナビの質問への短い答えを読む `talk/local_answer.py` を新しく作った。会話のエンジンは、答えを読めたときはこの反応を先に使う。
2. 直前のナビの質問から、答えの種類を 43 に分ける(`slot_of`: 食べ物・飲み物・場所・季節・時刻・睡眠・時間・回数・人・
   音楽・映画・本・ゲーム・楽器・スポーツ・動物・色・天気・理由・行き方・仕事・夢・選ぶ質問・はい/いいえ など)。
3. 答えから中身だけを取り出す(`value_of`): 「Um,」「Well,」「I think」の前置き、「My favorite is」「It's」「I'd say」の枠、
   a / the / my を外す。
4. 「, because …」「but …」「and you?」より後ろは中身に入れない。「too」「a lot」で終わっても中身だけにする。
5. 6 語より長い答えや「I work from home.」のような文は、短い答えとして扱わず、文として反応する。
6. 「I am agree」「I'm a little …」の a を冠詞と読まない(前は「Oh, gree with you!」になった)。
7. 数字だけの答え(「6」)は、時刻・年齢・回数・時間など数を聞いた質問のときだけ使い、食べ物や場所の答えにしない。
8. 「Nothing.」「Not much.」「None.」には、質問に合わせて言い方を変えて「That's okay!」(予定・したこと・買ったもの)。
9. 選ぶ質問の「Both!」「It depends.」「Neither.」、どの質問にも「Maybe.」「Kind of.」に答える。
10. 答えへの反応と続きの質問には、すべて日本語訳をつけた(翻訳ボタン・自動訳で読める)。

## 2. 食べ物・飲み物の答え(10)

11. 食べ物・飲み物 80 を「知っていること」の表にした(`talk/local_know.py`: すし・ラーメン・カレー・納豆・たこ焼き・
    抹茶・コーヒー・タピオカ …。英語の別名も)。
12. 答えに知っている食べ物があれば、そのひとことを返す(「Sushi.」→「Oh, sushi! Fresh sushi is the best!」)。
13. いくつか出てきたら、いちばん前に出てきたもの(同じ位置なら長い名前)を選ぶ(「Bread and coffee.」→ bread)。
14. 日本語の訳には、表の日本語の名前を使う(「おすし!」・「納豆!」)。
15. 「What did you have for dinner?」「What did you eat for lunch?」「What food don't you like?」も食べ物の答えとして読む。
16. 苦手な食べ物の答えには、その食べ物のひとことを返す(納豆 → 体にいいけど苦手な人もいるよね)。日本語も日本語の名前で。
17. コーヒーを 1 日何杯飲むか(`cups`)は、数に合わせて「たくさん」「ちょうどいい」「飲まない」で返す。
18. 食べ物の答えのあとは、ときどき続きの質問(いちばん好きな食べ物・よく食べるか)を 1 つ。
19. 「I had …」の文で、食べ物でないもの(a fight・a test・a good time)を食べ物にしない(→ 24 章)。
20. 季節に合わせた料理のおすすめ(→ 19 章)にも、同じ表の食べ物を使う。

## 3. 場所の答え(10)

21. 場所 81 を表にした: 47 都道府県すべてと、札幌・横浜・鎌倉・箱根・富士山などの町や山。
22. 世界の国と町(ハワイ・アメリカ・ニューヨーク・カナダ・イギリス・フランス・イタリア・韓国・台湾・タイ・
    オーストラリア・エジプト・ブラジル …)と「Europe」「abroad」も。
23. それぞれに、その場所のひとこと(「Osaka is famous for takoyaki and friendly people!」)と日本語の名前をつけた。
24. 「Where are you from?」の答え → 「Oh, you're from Osaka!」+ ひとこと(日本語は「大阪出身なんだね!」)。
25. 「Where do you want to go?」の答え → ひとこと + 「What would you like to do there?」。
26. 地名は大文字で出す(小文字の「osaka」「new york」でも Osaka・New York)。そのほかの答えは小文字のまま。
27. 「I live in Yokohama.」の文でも、知っている町ならひとこと(「Yokohama has a big Chinatown and a nice harbor.」)。
28. 「I live in …」が大文字の I では読めなかったバグを直した(前は反応しなかった)。
29. 小文字の地名(「i live in tokyo」)も、表にあれば住んでいる所・出身地として覚える。
30. 旅行のおすすめ(→ 19 章)は、季節ごとの場所の表から選ぶ。

## 4. 好きなものの答え(10)

31. 季節・色 16・動物 24・スポーツ 24・楽器 9・趣味 21・音楽 13・映画 24・本 9・ゲーム 12 を表にした。
32. 映画は作品名も知っている(千と千尋の神隠し・となりのトトロ・トイ・ストーリー・スター・ウォーズ・アナと雪の女王・
    ドラえもん・ワンピース・鬼滅の刃・ハリー・ポッター …)。
33. 好きな季節 → その季節のひとこと(「Spring is lovely with all the cherry blossoms.」)。
34. 好きな動物 → 「Cats! Good choice. Cats are cute …」。日本語は「猫! いいね。」のように日本語の名前で。
35. 好きな映画・本・ゲーム → ひとことと、続きの質問(どこが好きか など)。
36. 表にないものも、短い答えなら「Oh, 〜! That sounds fun.」で受け取る。文の始めの大文字は小文字に(「Food.」→ food)。
37. 音楽のジャンル・作品名・人の名前は、言われたとおりの大文字で出す(Taylor Swift・Harry Potter)。
38. 好きな人(歌手・俳優)は「it」でなく名前で聞き返す(「What do you like about Taylor Swift?」)。
39. 「Do you play any instruments?」「What sports do you like?」も、答えの種類で読み分ける。
40. 知っているものの答えには、決まり文句(「Oh, really?」)でなく、知っていることのひとことで返す。

## 5. 時刻・回数・時間・数の答え(10)

41. 時刻の答えを数で読む(`hour_in`: 「At 7.」「6:30」「seven」「around 11 p.m.」)。
42. 起きる時刻 → 早い(「You must be a morning person.」)・ふつう・ゆっくり(「you can sleep in a little!」)で言い分ける。
43. 寝る時刻 → 早い・ふつう・遅い(夜ふかし)で言い分ける。
44. 睡眠時間(`hours_in`) → 短い(「Try to rest a little more.」)・ちょうどいい・長い。
45. 時間(「How long does it take?」) → 近い・ふつう・遠い(「That's not too bad.」)。
46. スマホを使う時間 → 長いとき・ふつうのときで返す。
47. 回数(「Every day.」「Sometimes.」「Never.」) → 「Every day? Wow, that's great!」「Never? That's okay!」。
48. 家族の人数 → 少ない・多い(「Wow, a big family! It must be lively.」)。
49. 年齢 → 「Oh, 30! Thanks for telling me.」、誕生日 → 「Oh, your birthday is May 5th! I'll remember that.」。
50. 数の言葉(one〜twelve・twenty・half・a / an)も数として読む(`number_in`)。

## 6. 人・理由・行き方・天気・仕事の答え(10)

51. 一緒にいる人(「My friends.」) → 「Oh, your friends! Time with friends is the best.」(my を your にして言う)。
52. 人の答えの表(家族・友だち・同僚・ひとり …)11 種類に、それぞれのひとこと。
53. 理由(「Why are you learning English?」→「For my job.」) → 理由の表 10 種類で返す(「English is really useful at work.」)。
54. 行き方(「By train.」「I walk.」) → 乗り物の表 10 種類のひとこと。
55. 天気(「Sunny.」) → 「A sunny day! Perfect for a walk.」のように天気ごとに。
56. 子どものころの夢・なりたい仕事 → なりたい仕事の表 18 種類(宇宙飛行士・スポーツ選手 …)。
57. 「What's your hometown famous for?」の答え → 「Oh, 〜! I'd love to try it someday.」の形。
58. 「What did you buy?」の答え → 「Ooh, nice! Shopping is fun.」+「Where did you buy it?」。
59. ペットの質問への「Yes, a dog.」→「Oh, you have a dog! Dogs are so loyal …」+ 名前を聞く
    (前は「Oh, you have any pets! Nice.」になった)。日本語の「犬 を飼ってるんだね」のすき間もなくした。
60. 意見(「What do you think of it?」→「It's healthy.」) → ようすの言葉の表で「Yes, that's really healthy!」。

## 7. 深掘りの質問(10)

61. 答えを読めたら、話題の次の質問の代わりに、その答えに合う続きの質問を 1 つする(行きたい場所 → そこで何をしたいか)。
62. 続きの質問(深掘り)は 2 回まで(`self.depth`)。2 回続いたら話題の質問にもどる。
63. 新しい話題の質問をしたら、深掘りの数を 0 にもどす。
64. 続きの質問も、最近聞いた質問・直前の質問と同じなら聞かない。
65. 「How did you get into it?」「What do you like about it?」のような前の質問を受ける質問は、すぐ前にその話題の
    前の質問をしたときだけ聞く。
66. 前の質問を受ける質問は、答えが「ない・しない」のとき(「Nothing much.」)は聞かない(`self.neg`)。
67. 答えの中身に反応できなかったとき(相づちだけのとき)も、前の質問を受ける質問はしない(`self.content_turn`)。
68. 同じような質問を続けない: 中身の言葉の重なり(2 語以上・6 割以上)で、最近の 6 問と比べる(`_similar_asked`。
    「How often do you eat it?」のあとに「Do you eat it often?」と聞かない)。
69. 理由を聞く続きの質問は、答えに「because」が入っていれば聞かない。
70. 続きの質問の答えにも、同じ答えの読み方で反応する(深掘りの答えも読む)。

## 8. 言われたことは聞かない(10)

71. 発言から「もう話してくれたこと」の印を拾う(`covered_keys`: 起きる時刻・寝る時刻・仕事か学生か・通勤・運動・
    睡眠時間・読書・料理・ペット・きょうだい・出身・住んでいる所・音楽・楽器・スポーツ・ゲーム … 43 種類)。
72. ナビの話題の質問 43 問に、それぞれの印をつけた(`QUESTION_KEYS`)。印があればその質問はしない。
73. 「I usually get up at 6.」のあとに「When do you wake up?」と聞かない。
74. 「I work from home.」「I made a mistake at work.」「My boss is …」のあとに「Do you work, or are you a student?」と聞かない
    (「I want to work abroad.」は働いている印にしない)。
75. 「I'm reading Harry Potter.」のあとに「Do you read books?」と聞かない。
76. その日だけの印(週末の予定・今日の予定・天気・夕食)は、同じ日だけ守る。次の日はまた聞ける。
77. 印は会話の流れと一緒に保存し、起動し直しても覚えている(80 個まで)。
78. 印のある質問をとばしても、その話題のほかの質問は聞ける(話題ごと終わりにしない)。
79. 季節の行事の質問(→ 21 章)も、その年に 1 回だけにする。
80. 話してくれたことは、あとで「覚えてる?」に答えるのにも使う(→ 9 章)。

## 9. 覚えていることを聞かれたら(10)

81. 「Do you remember my name?」「What's my name?」「Who am I?」→「Of course! You're Ken.」。
82. 名前を知らなければ、知らないと言って名前を聞く。
83. 「Where do I live?」「Where am I from?」→ 覚えている所(「You live in Yokohama.」)。
84. 「How old am I?」「When's my birthday?」にも、覚えていれば答える。
85. 「What's my job?」「What do I do for a living?」→ 覚えている仕事。
86. 「What do I like?」「What's my favorite food?」→ 覚えている好きなもの。
87. 「What do you know about me?」「What have I told you?」→ 覚えていることを 2〜3 個まとめて。
88. 知らないことを聞かれたら「You haven't told me yet!」と言い、それを聞く質問をする。
89. 覚えていることは、この会話で聞いた新しいことを先に、ナビの記憶(覚えていること)をそのあとに使う。
90. 「What do you know about me?」で知っていることがなければ、まだあまり知らないと言って、話を聞く。

## 10. この会話で聞いたこと(10)

91. 会話の中で聞いたこと(住んでいる所・出身・仕事・好きなもの・ペットの名前・家族の名前や仕事)を
    会話の流れのメモ(`notes`)に残す。
92. 「My dog's name is Pochi.」「My sister is a nurse.」のような文から、名前と仕事を拾う。
93. 1 つしかないもの(住んでいる所・出身)は新しい答えで上書きし、好きなものは 5 つまで重ねる。
94. メモは会話の流れと一緒に保存する(版 2 → 48 章)。
95. 「覚えている?」の答え(→ 9 章)は、メモを先に見る。
96. 体調や気持ちのような、気をつけて扱うことはメモに入れない。
97. メモに入れた住んでいる所は、地名の表で正しい大文字にそろえる。
98. 覚えたことを忘れる操作(ナビの記憶を消す)をすると、ローカル版のメモも消える。
99. 同じ値は大文字・小文字がちがっても 1 つにまとめる。
100. メモは日本語の発言からは拾わない(英語の発言だけ)。

## 11. 2 つ目の文も読む(10)

101. 「I watched a movie yesterday. It was really boring.」のように、したことのあとの評価の文も読む(`EVAL_RX`)。
102. 評価がよくなければ「Nice,」のようなほめ言葉を外し、「Oh, it was boring? That's too bad.」と返す。
103. 評価を言ったときは「Was it good?」「How was it?」と聞き返さない。
104. 評価の言葉は、ようすの言葉の表(→ 16 章)で、よい・よくないを決める。
105. 「It was fun.」には「I'm glad it was fun!」と、評価そのものに反応する。
106. 2 つ目の文が質問(「And you?」)なら、ナビ自身のことで答える(→ 23 章)。
107. 1 つ目の文で反応できなかったときは、2 つ目以降の文の反応も探す(反応の候補は、文の中の位置で並べる)。
108. 「very」「really」「so」がついていても評価の言葉として読む。
109. 評価の文への反応にも日本語訳をつけた。
110. 映画・本・料理など、したことの種類に合う続きの質問(「What was it about?」)にする。

## 12. 習慣・頻度・得意(10)

111. 「I go jogging every morning.」のような習慣を読み、「That's a great habit.」とほめる(`_HABIT`)。
112. 習慣が運動でなく楽しみ(買い物・カラオケ …)なら「That sounds fun.」。
113. 知っている趣味やスポーツなら、ひとことを足す(「Running is a great way to clear your head.」)。
114. 場所を言っていなければ「Where do you usually go jogging?」と聞く(言っていれば聞かない)。
115. 「I usually get up at 6.」「I go to bed at 11.」のような毎日の時刻を読み、時刻に合わせて返す(`_ROUTINE_TIME`)。
116. 「I've been studying English for two years.」→「Oh, you've been studying English for two years! Keep it up!」
     (`_BEEN_ING`。続けていることだけ。for / since が必要)。
117. 「I'm learning to cook.」「I'm reading …」のような長く続けていることを、「いま」していることと分けて読む。
118. 「I play the guitar.」→ 楽器・スポーツ・ゲームで言い分け、「How long have you been playing?」。
119. 「I can play tennis.」のような、できること → 楽器・スポーツなら、ひとこと +「How long have you been playing?」。
120. 習慣と時刻の反応は、「もう話してくれたこと」の印(→ 8 章)も残す。

## 13. 具合が悪い・困ったこと(10)

121. 体調の表を作った(かぜ・頭痛・腹痛・歯痛・のど・鼻・花粉症・腰痛・二日酔い・時差ぼけ)。それぞれにいたわりのひとこと。
122. 「I have a headache.」→「Oh no, I hope your headache goes away soon.」(前は「はい」と読んで運動の話にした)。
123. 「I caught a cold.」→「Oh no, take care! Rest well and drink plenty of water.」。
124. 「I hurt my leg.」→「Ouch! I hope your leg gets better soon.」(けがの部位を言う)。
125. 「I can't sleep.」→ 眠るための工夫をひとつ(「Maybe try some warm milk or quiet music before bed.」)。
126. 困ったことの表 27(けんか・なくし物・乗り遅れ・遅刻・こわした・忘れ物・道に迷った・眠れない・悪い夢・別れ・
     違反切符・こぼした・電車の遅れ・間違えた・仕事や宿題がたくさん・遅くまで働いた・雨や雪ばかり・こわれた・悪い点・
     終わらなかった・友だちが遠くへ・満員電車・応援するチームが負けた・食べすぎ・ダイエット …)に、合う言葉をかける(「I made a mistake.」→「Everyone makes mistakes」・
     「My boss gave me a lot of work.」→「That sounds like a lot of work!」。前は「It rained all day.」→「Nice!」・
     「My computer crashed.」→「Oh, cool!」のように明るく返した)。
127. 大切なものをなくした・悲しいことは、やさしい調子で(「What happened?」は聞くが、明るくしない)。
128. 体調が悪いときは、その返事に話題の質問を足さない(やさしい返事だけにする)。
129. 「I'm tired of my job.」→「Oh, you're tired of your job? That sounds hard. What's the hardest part?」。
130. 体調の言葉(「I'm sick.」など)を、したことや好きなことと読みちがえないよう、体調を先に見る。

## 14. よい知らせ・お祝い(10)

131. よい知らせの表 12 を作った(昇進・新しい仕事・昇給・結婚・赤ちゃん・家や車を買った・ペットを飼った・いい点・
     免許・入学・マラソン完走・禁煙)。
132. 「I got a promotion!」→「Congratulations on your promotion! You worked hard for it.」+ どうお祝いするか。
133. 「Today is my birthday!」→「Happy birthday! I hope you have a wonderful day!」(前はお祝いしなかった)。
134. 「I passed the exam!」のような合格には、がんばりをほめる。
135. よい知らせには、ほめ言葉(「Nice!」)を重ねず、お祝いの言葉だけにする。
136. 誕生日は、言われた日付を覚える(→ 9 章)。
137. お祝いのあとの質問は「How are you going to celebrate?」のように、その知らせに合わせる。
138. 「My sister had a baby!」のような家族の知らせもお祝いする(「Congratulations on the baby!」)。
139. 「I quit smoking.」のような、やめたことのよい知らせもほめる。
140. よい知らせの反応にもすべて日本語訳をつけた。お祝いほどではないうれしいこと 5(新しい友だち・応援するチームが勝った・
     休みの日・休暇中・子どもの入学)は別の表(`HAPPY`)で受け、お祝いの質問はしない。

## 15. 家族や友だちの話(10)

141. 家族・友だちの言葉 30(息子・娘・夫・妻・母・父・姉妹・兄弟・友だち・上司・祖父母・先生・同僚・ペット …)を
     代名詞(he / she / they / it)と日本語つきで表にした。
142. 「My son likes soccer.」→「Oh, your son likes soccer! Do you like soccer, too?」。
143. 「My boss is so strict.」のような、人のよくない話 →「Oh no, that sounds tough. I hope things get better.」+
     「Do you want to talk about it?」(前は「Sounds good!」)。
144. 話を聞こうか?に「Yes.」→「Of course. I'm listening.」(質問を重ねない)。「No.」→「Okay. I'm here if you need me.」。
145. 「My cat is so cute.」→「Aww, that sounds so cute! What's its name?」。
146. 家族の人のよい話(「My mom is a great cook.」)には、その人をほめる。
147. 主語が I でない文(「My boss want me to …」)も、正しい形で言い直す(第 1 弾から)。家族の文でも同じ。
148. 家族の名前・仕事は覚える(→ 10 章)。
149. 人の話のあとの質問は、その人の代名詞で聞く(it でなく he / she)。
150. 家族の言葉の日本語訳は、表の日本語(「息子さん」など)を使う。

## 16. もの・ことの感想(10)

151. ようすの言葉 70 を、よい(33)・よくない(26)・どちらでもない に分けた表にした(`ADJ`)。
152. 「It was expensive.」→「Oh, it was expensive? Sometimes it's worth it, though!」。
153. 「It's so beautiful.」→ よい言葉には、よろこんで返す。
154. healthy・useful・convenient・popular・lively・peaceful・traditional のような説明の言葉も足した。
155. 感想の言葉の前に very・so・really がついていても、感想として読む。
156. 主語(it / that / the movie …)+ be 動詞 + ようすの言葉の文を、感想として読む(`EVAL_RX`)。
157. 感想への返事は、したこと(→ 11 章)・意見の答え(→ 6 章)にも使う。
158. よくない感想のときは、ほめ言葉を足さない。
159. 「It's healthy.」のように意見の答えなら「Yes, that's really healthy!」と同意する。
160. 感想の言葉の日本語訳を、表に入れた。

## 17. 英語の悩み・はげまし(10)

161. 「My English is bad.」「I'm not good at English.」→「Don't worry! I can understand you, and you're getting better every day.」
     (`_ENG_BAD`)。
162. そのあとは「What do you want to do with English?」のように、前向きな質問にする。
163. 「English is difficult.」のような英作文には、添削のひとことも「English can be hard, but you're making progress.
     Keep going!」にした(前は「つらいね」の調子だった)。
164. 趣味の答えの「Studying English.」には、ひとこと「English opens so many doors!」。
165. 「How can I improve my English?」→ 上達のコツを 2 つ(→ 30 章)。
166. 「Sorry, my English is not good.」と謝られても、同じようにはげます。
167. 「I'm nervous about speaking English.」→「It's okay to feel nervous.」。
168. 「I made a mistake.」→「That's okay! Everyone makes mistakes, and mistakes help you learn.」。
169. 「I'm studying English.」→「Oh, you're studying English! How's it going?」。
170. はげましの返事にもすべて日本語訳をつけた。

## 18. したいこと・迷い・相談(10)

171. 「I want to quit my job.」→「That's a big decision. Is everything okay?」(前は「I hope you can do it soon!」)。
     やめる・変える・離れる の言い方をまとめて読む(`_QUIT`)。
172. 「I'm thinking about moving to Tokyo.」→「That's exciting! What made you want to move?」
     (前は「right now? Nice!」)。「I'm moving next month.」「I'm going on a business trip next week.」のような
     近い予定の進行形も、いましていることにせず予定として受ける(「Oh, you're moving next month? That's a big change!」)。
173. 「I want to live abroad.」→「That's a big dream! I hope it comes true.」(前は旅行と読んで「Have a great trip!」)。
174. 住む・引っ越す・留学する・働く の夢と、旅行の予定を分けて読む(予定の反応の順番のバグを直した)。
175. 「Should I quit my job?」のような迷いの相談 →「I think you should go for it if it feels right!」+
     「Is there anything you're worried about?」。
176. 「I'm worried about my exam.」→「I'm sorry you're worried. What's on your mind?」。
177. 相談のあとは、質問を 1 つだけにする(話題の質問を重ねない)。
178. 「What should I do?」は、相談ではなくおすすめ(→ 19 章)として読む。
179. 「I want to try surfing.」→「Oh, you want to try surfing? I hope you can do it soon!」。
     「Would you like to try someday?」は「I can't swim.」のような、できないこと(泳ぐ・運転・料理・楽器 …)にだけ聞く
     (「I can't wait!」→「I can tell you're excited!」。前はどちらにも「Would you like to try someday?」)。
180. 夢・迷いの返事にもすべて日本語訳をつけた。

## 19. おすすめ・何をしたらいい?(10)

181. 「What should I eat?」→ 季節に合う料理をすすめる(春・夏・秋・冬で表を分けた)。
     「I can't decide what to eat.」「I don't know what to watch.」でもすすめる。
182. 「What should I watch?」「Can you recommend a good movie?」→ 映画・番組。
183. 「What should I read?」「What should I listen to?」→ 本・音楽(英語の学習に合うもの)。
184. 「Where should I go?」→ 季節に合う場所。
185. 「What should I do?」「I'm bored. Any ideas?」→ することのおすすめ。
186. 「Any other ideas?」「Something else?」→ 同じ種類で別のおすすめ。最近すすめたもの(12 個)は続けない。
187. 「Can you recommend something?」「Any recommendations?」「What do you recommend?」→ 何のおすすめかを聞く
     (「What kind of recommendations? Food, movies, books, music, or places?」)。前は「I can't recommend something」と言った。
188. その答え(「Food.」「Movies, please.」「How about movies?」)で、種類を決めてすすめる。答え方のヒントは
     「How about ___?」「Let's go with ___!」(3 つ以上から選ぶ質問に「I like both!」を出さない)。
189. 「Can you recommend a good restaurant?」→ 食べ物のおすすめ。
190. おすすめの返事には質問を足さない(すすめたものについて話せるように)。

## 20. 季節の行事とあいさつ(10)

191. 季節の行事 18 を、日付の窓つきで表にした(お正月・節分・バレンタイン・ひな祭り・ホワイトデー・お花見・新年度・
     ゴールデンウィーク・梅雨・七夕・夏休み・花火・お盆・お月見・ハロウィン・紅葉・クリスマス・年末)。
192. 「Merry Christmas!」「Happy New Year!」などのあいさつに、時期ならあいさつを返す
     (「Merry Christmas! I hope you have a warm and happy holiday.」)。
193. 時期でなければ「Ha ha, Christmas is still a long way off! But thank you!」。
194. 元日の「Happy new year!」→ あいさつ +「What's your goal for this year?」。
195. 「It's Christmas soon.」のように行事の話が出たら、ナビ自身の答え(「I'll spend Christmas with you, of course!」)を返す。
196. 行事のことを聞かれたら(「What do you do at Christmas?」)、ナビ自身の過ごし方で答える。
197. 行事の前と当日で言い方を変える(当日は「Are you doing anything special today?」)。
198. 行事の名前・あいさつ・質問・ナビの答えには、すべて日本語訳をつけた。
199. 行事の日付は、ナビの指示文の日付(今日)で決める(テストでは日付を決めて確かめる)。
200. 避けたい話題に入っている行事は話さない。

## 21. 日付に合う話題(10)

201. 行事の期間中や直前なら、話題の質問の代わりに行事の質問をする(「Christmas is coming! Do you have any plans?」)。
202. 行事の質問は、その年に 1 回だけ(`events_asked` を保存する)。
203. 話しはじめてすぐ(1 往復目)には聞かず、あいさつのあとにする。
204. 話題の設定で話題を出さない設定のときは、行事の質問もしない。
205. 行事の質問への答えも、答えの読み方(予定・したこと)で反応する。
206. 季節の言葉(cherry blossoms・fireworks・autumn leaves)が出たら、その季節の話として返す。
207. おすすめ(→ 19 章)と旅行の話も、今日の季節に合わせる。
208. 季節の読み物(→ 45 章)は、その季節に選ばれやすくした。
209. 行事の質問を聞いたことは、ナビを切り替えても、そのナビのフォルダに残る。
210. 日付がわからないとき(指示文に日付がない)は、行事の質問をしない。

## 22. はい・いいえ・たぶん・どっちも(10)

211. 「I have a headache.」「I can't sleep.」を「はい」「いいえ」と読まないよう、はい・いいえの言い方を文の終わりまでに限った。
212. 「Maybe.」→「Maybe? That's okay!」(前は「Nice!」)。
213. 「Yes, very busy.」のような「はい + ひとこと」に、「…! Nice.」のようなおかしなくり返しをしない。
214. 「Yes.」へのくり返しで、any を some にする(「Do you want to try any new hobbies?」→
     「Oh, you want to try some new hobbies!」)。「have any pets」は「have pets」のまま。
215. 「Do you want to talk about it?」への「Yes.」「No.」は、聞く・待つの返事にする(→ 15 章)。
216. 選ぶ質問への「Both!」「Neither.」「It depends.」に答える(→ 1 章)。
217. 「Is there …?」への「Yes.」→「Oh, there is! Tell me about it.」のように話をうながすときは、質問を重ねない。
218. 「I guess so.」「Probably.」も「たぶん」として読む。
219. 「Kind of.」「A little.」→「I see, a little bit!」。
220. はい・いいえのくり返しの日本語訳も、くり返しに合わせた。

## 23. 相づちの改善(10)

221. 「Hmm, let me think.」「Let me see.」→「Take your time.」(前は「Oh, really?」)。
222. 日本語の「えーと」「うーん」にも、待つ相づち。
223. 「I'm good, thanks. And you?」→「Good to hear! Me? I'm just happy to chat with you!」
     (前は直前の質問の答えを返した)。ナビ自身の調子は、ナビの気分で変える。
224. 答えの前の「Um,」「Well,」「Hmm,」は前置きとして外し、答えの中身だけを読む。
225. 「Oh, really?」のような決まり文句は、答えも文も読めなかったときだけにした。打ち消しの文(「I can't eat natto.」
     「I didn't go anywhere.」)の決まり文句は「I see.」「Got it.」の調子にする(「Nice!」「Sounds good!」にしない)。
226. 「Hmm.」だけのときは、待つ(質問を重ねない)。
227. 「Oh, I see.」「Okay.」のような相づちには、話題の質問を続ける。
228. 相づちの返事でほめ言葉を重ねない(ゲームを始めたときの返事にほめ言葉がついたバグを直した)。
229. 「Thank you!」には「You're welcome!」の調子で返す。
230. 相づちの返事にもすべて日本語訳をつけた。

## 24. 反応の改善(10)

231. 「I had …」で、食べ物でないもの(a fight・a bad day)は「Oh no, you had a fight?」+「Are you okay?」の調子、
     楽しいこと(a good time・fun)は「That sounds like a good time!」(前は「Yum, you had a fight! Do you eat it often?」)。
232. 「I had a meeting.」のような予定ごとは「Oh, you had a meeting! How did it go?」。「I made a new friend.」
     「I made a video.」は食べ物にしない(前は「Yum, you made a new friend! Where did you eat it?」)。
     「I cooked dinner for my family.」→「That's so nice! What did you make?」(答え方のヒントは「I made ___.」)。
233. 「I work from home.」→「Oh, you work from home! No commute sounds nice. Do you like working from home?」(`_WFH`)。
234. 「I'm a software engineer.」のような 2 語・3 語の仕事も仕事として読む(good・busy のようなようすの言葉は除く)。
235. 仕事を言ったあとは「Do you like your job?」。
236. 「I prefer cats to dogs.」→「Oh, you prefer cats to dogs!」+ ひとこと +「What do you like about cats?」。
237. 「I play the guitar / tennis / Minecraft.」を楽器・スポーツ・ゲームで言い分ける。
238. 「I stayed home.」→「Staying home sounds relaxing! What did you do at home?」(体調が悪くて家にいたときは除く)。
239. 「I'm reading Harry Potter.」→ 作品を知っていれば「Harry Potter is a classic! The movies are fun, too.」。
240. したことへの反応の日本語に `{vj}` `{p}` がそのまま出たバグを直した(動詞の日本語と助詞を入れる)。

## 25. 会話で英語の質問に答える(10)

241. 会話の中の英語の質問(ちがい・過去形・反対の言葉・例文・発音・複数形・似た言葉・上達のしかた)に、
     英語の短い説明で答える(前は「Good question!」だけだった)。
242. 「What's the difference between see and watch?」→ ちがいの説明 + 例文(34 組)。
243. 「What's the past tense of go?」→「The past tense of "go" is "went", and the past participle is "gone".」+ 例文。
244. 「What's the opposite of hot?」→「The opposite of "hot" is "cold".」。
245. 「How do you pronounce comfortable?」→「"comfortable" sounds like "KUMF-ter-bul".」(大文字が強いところ)。
246. 「How can I improve my English?」→ コツを 2 つ(「Another tip:」)。
247. 「What does awkward mean?」→ 言い回しの意味の表(→ 46 章)から日本語の意味。
248. 答えの例文は、答えの中にもう出ている文をくり返さない(前は同じ例文を 2 回言った)。
249. 言葉の質問の答えには、話題の質問を足さない(答えだけにして、続けて聞けるように)。
250. 言葉の質問の答えにも日本語訳をつけた(質問箱と同じ説明)。

## 26. 動詞の形・複数形(10)

251. 不規則動詞 122 の表を作った(過去形・過去分詞・日本語)。
252. 過去形の質問(英語・日本語「go の過去形」)に、過去形・過去分詞と例文で答える(例文つきの動詞 18)。
253. 規則動詞の過去形(-ed のつけ方: stop → stopped・study → studied)も作れる。
254. 知らない語(「xyzzy」)には、作った過去形を言わない(前は「xyzzied」と言った)。
255. -ing の形・三人称の -s の形も作れる(`ing_form`・`third_person`)。
256. 複数形の質問(「mouse の複数形」)に答える。不規則な複数形 37(mouse → mice・child → children …)。
257. 数えられない名詞 27(information・advice・homework …)は「複数形にしません」と説明する。
258. 複数形の作り方(-s・-es・-ies)も説明する。
259. 過去形・複数形の答えは、会話でも質問箱でも同じ表を使う。
260. 動詞の形の表は、過去形のクイズ(→ 35 章)にも使う。

## 27. 反対の言葉・似た言葉(10)

261. 反対の言葉 256 語の表を作った(hot ↔ cold・early ↔ late …。両方向に引ける)。
262. 「What's the opposite of …?」「hot の反対」「hot の対義語」に答える。
263. 似た言葉 65 の表を作った(happy → glad・pleased・cheerful …)。
264. 「another word for …」「synonym of …」「happy の類義語」「言いかえ」に答える。
265. 反対の言葉の表は、反対の言葉のクイズ(→ 35 章)にも使う。
266. 表にない語には、作った答えを言わない。
267. 似た言葉は「Some words similar to "happy" are "glad", "pleased", "cheerful".」の形で答える。
268. 反対の言葉・似た言葉の答えの日本語訳も、質問箱と同じ。
269. 英語・日本語のどちらの聞き方でも同じ答えにした。
270. 「What's the opposite of "hot"?」のように引用符がついていても読む。

## 28. 例文(10)

271. 例文の表 86 語を作った(although・already・yet・used to …)。
272. 「Example sentences with although?」「although の例文」「although の使い方」に、例文 2 つと日本語訳で答える。
273. 会話では、例文を「Example: "…"」の形で添える。
274. 例文は、文法の決まりに通る文だけにした(自己診断で確かめる)。
275. 会話の答えでは例文を 1 つ、質問箱では 2 つまで。
276. 例文の語が 2 語以上(used to)でも探せる。
277. 例文の日本語訳は、翻訳の表に入れた(翻訳ボタンでも訳せる)。
278. ちがい(→ 25 章)の答えにも、両方の語の例文をつける。
279. 例文は、答えの文と同じ文をくり返さない。
280. 日本語の「〜の例文」「〜の使い方」「〜の例」でも聞ける。

## 29. 発音(10)

281. 発音の表 83 語を作った(comfortable・vegetable・Wednesday・clothes …)。「聞こえ方」の書き方と日本語のこつ。
282. 「How do you pronounce …?」「comfortable の発音」「読み方」に答える。
283. 聞こえ方は、強く言うところを大文字で書く(KUMF-ter-bul)。
284. 日本語のこつ(「3 音節で、まん中の or はほとんど言いません」)を添える。
285. 発音の質問に、関係ない文法レッスン(in / on / at)を返さない(前は返した)。
286. 「How do you say …?」「How should I pronounce …?」の形でも、発音の質問として読む。
287. 発音の答えは、会話でも質問箱でも同じ表。
288. 早口言葉(→ 34 章)にも、発音のこつを日本語でつけた。
289. 発音の表は、まちがえやすい語(Wednesday・February・clothes・vegetable・chocolate・comfortable …)から選んだ。
290. 質問箱では、カタカナの目安と日本語のこつつきで答える(「カンフタブル。3 音節で …」)。

## 30. 勉強のコツ(10)

291. 勉強のコツ 10・単語の覚え方 4・試験(TOEIC・英検)のこつ 3 を表にした。
292. 「How can I improve my English?」「英語が上達するには」「勉強法」に、コツを答える。
293. 「単語の覚え方」「How can I remember words?」に、単語のコツを答える。
294. 「TOEIC のコツ」「英検の勉強は?」に、試験のコツを答える。
295. 会話の答えではコツを 2 つ、質問箱ではまとめて。
296. コツは「毎日少しずつ」「1 日のことを英語で言う」「フレーズで覚える」のように、すぐできることにした。
297. コツの日本語は、そのまま読める文にした(「いいよ!」のような会話の言葉を外した)。
298. 試験のこつは試験の名前で選ぶ(英検・TOEFL の質問に、TOEIC だけのこつを言わない)。
299. 勉強のコツの英語にも日本語訳をつけた。
300. コツの英語も、すべて文法の決まりに通り、日本語訳つき。

## 31. ゲームを選ぶ・進め方(10)

301. ゲームを 6 種類にした: しりとり・単語クイズ・20 の質問・なぞなぞ・早口言葉・ならべかえ(`talk/local_games.py`)。
302. 「Let's play a game!」→「Sure! Which game? Word chain, a word quiz, 20 questions, riddles, tongue twisters,
     or unscramble?」(前はすぐしりとりを始めた)。「Riddles, please!」「How about riddles?」でも選べる。
303. 「You choose!」「Anything!」→ ナビが選ぶ。日本語の「しりとりしよう」「なぞなぞ出して」でも始まる。
304. ゲームの途中の関係ない話(「I'm hungry.」「How are you?」「What should I eat?」)は答えにせず、
     「Okay, let's take a break from the game.」と言ってふつうに答える。
305. 答え・ヒント・あきらめる・わからない、と答えらしいもの(早口言葉の言い直し・クイズの答え)は、関係ない話にしない。
306. 「Stop the game.」「Let's change the topic.」でゲームを終える。終えるときは点数を言う。
307. 1 問終わったら「Want another one?」。はいで次の問題、いいえで終える。
308. ゲームの途中で別のゲームを頼まれたら、そのゲームを始める。
309. ゲームの途中で遊び方を聞かれたら(「What should I say?」「How do I play?」「What are the rules?」)、
     ゲームごとの遊び方を言って続ける(前は関係ない話と読んでゲームを終えた)。
310. ゲームの文はすべて日本語訳つき。

## 32. 20 の質問(10)

311. ナビが思いうかべたもの(動物・食べ物・もの 32)を、はい・いいえの質問で当てるゲームを作った。
312. 「Is it an animal?」「Can it fly?」「Is it big?」のような質問を、特徴の表で読む。
313. 答えるたびに「Yes! That's question 1.」のように何問目かを言う。
314. 当てたら「You got it! It's a penguin! You needed 3 questions.」。
315. 「Is it a cat?」のような当てずっぽうがちがえば「No, it's not a cat. That's question 4.」。
316. 「Hint, please.」→ そのもののヒント(日本語つき)。
317. 「I give up.」→ 答えを言う。20 問で当てられなければ答えを言う。
318. 読めない質問には「Hmm, I can't answer that one.」と言って、はい・いいえで答えられる質問の例を出す。
319. 「What should I ask?」「How do I play?」→ 遊び方の説明(ゲームは続ける)。
320. 当てたかどうかを点数に入れる。

## 33. なぞなぞ(10)

321. なぞなぞ 22 問を作った(「What has hands but can't clap?」→ A clock! …)。
322. 答えのゆれ(clock・watch・clocks)も正解にする。
323. 正解なら「That's right! Great thinking!」+ 答え +「Want another riddle?」。
324. ちがえば、もう 1 回考えてもらう。ヒント(日本語つき)も出せる。
325. 「I give up.」→ 答えを言う。
326. なぞなぞと答えにすべて日本語訳をつけた。
327. 同じなぞなぞを続けて出さない。
328. ジョークのなぞなぞ(答えを言ったあと)には、答え方のヒントを出さない。
329. 正解の数を点数に入れる。
330. なぞなぞの英語はすべて文法の決まりに通る。

## 34. 早口言葉・ならべかえ(10)

331. 早口言葉 16 本を作った(She sells seashells by the seashore. …)。それぞれに発音のこつ(日本語)。
332. 言えた割合(語の一致)で、完璧・おしい・もう一度 を言い分ける。
333. 3 回目でも言えなければ「Nice try!」で終える。
334. 「Skip」「Next」「Another one」で次の早口言葉。
335. 別の早口言葉を言ったら(「Fresh fried fish」の途中で「She sells seashells」)、ほめて今の早口言葉にもどる
     (前は関係ない話と読んでゲームを終えた)。
336. ならべかえ: 単語の意味の表の 371 語から、文字をならべかえた問題を出す。
337. ならべかえのヒントは、その語の日本語の意味(「Hint: it means "暗い" in Japanese.」)。
338. もとの語と同じならびにならないように混ぜる。
339. 「I give up.」→ 答えを言う。
340. 正解の数を点数に入れる。

## 35. クイズの種類と点数(10)

341. 単語クイズを 4 種類にした: 単語(日本語 → 英語)・過去形・反対の言葉・複数形。
342. 「Quiz me on irregular verbs!」「過去形のクイズ」→ 過去形のクイズ(前は単語のクイズになった)。
343. 「Quiz me on opposites / plurals」にも、それぞれのクイズ。
344. まちがえたら、最初の文字のヒント。2 回まちがえたら「Good try! The answer is …」。
345. 「I don't know.」→「No problem! The answer is "drive". Want another one?」。
346. 点数を数える(ゲームごとに [正解, 問題数])。2 問以上なら「Score: 3 out of 5.」と言う。
347. 点数は保存し、起動し直しても続く。
348. ターミナルの道具で、点数を見られる(`/games`)。
349. 前に出した問題は続けて出さない。
350. クイズの問題・答え・ヒントはすべて日本語訳つき。

## 36. ジョークと「どっちがいい?」(10)

351. ジョークを 12 → 40 にした。
352. ジョークは決まった順(混ぜた順)で、最後まで言ったら「That's all my jokes for now! Want to hear them again from the start?」。
353. 「Would you rather …?」の質問を 8 → 30 にした。
354. 「Would you rather?」「Ask me something fun!」で、まだ聞いていない「どっちがいい?」を聞く。
355. 「どっちがいい?」の答えに「Good choice! Why's that?」(前は理由を 2 回聞いた)。「Both!」「Neither.」にも答える。
356. 「どっちがいい?」の順番を保存する(同じ質問をくり返さない)。
357. ジョーク・「どっちがいい?」の英語はすべて文法の決まりに通り、日本語訳つき。
358. ユーモアを使わない口調の設定のときは、ジョークを控えめにする(第 1 弾から)。
359. ジョークのあとの答え方のヒントは出さない。
360. ジョークを言った数を会話の流れに残す。

## 37. 文法: be 動詞・have の一致(10)

361. we / they / you was → were(「We was happy.」→「We were happy.」)。
362. I / he / she / it were → was。ただし if・wish・as if・even if・if only・as it were のあとはそのまま
     (「If I were you」を間違いにしない)。
363. I has / you has / we has / they has → have。
364. I is / I are → am。
365. he / she / it are → is。
366. we / they is → are(「They is my friends.」→「They are my friends.」)。
367. you is → are(「you is a pronoun」のような言葉の説明は除く)。
368. 新しい決まりは、ローカル版の英語(読み物・質問箱・ジョーク・話題の質問 …)すべてで、間違いと言わないことを確かめた。
369. 一致の決まりは、言い直し(会話)・添削・ロールプレイのふり返りで使う。
370. 説明はすべて日本語(「we / they / you のあとは were です。」の形)。

## 38. 文法: 文頭の時・大文字・its(10)

371. 文の始めの過去の時 + いまの形 → 過去形(「Yesterday I go to the park.」→「Yesterday I went to the park.」)。
372. 文の始めの過去の時 + 現在完了 → 過去形(「Last year I have been to Kyoto.」→「Last year I went to Kyoto.」)。
373. its + very / so / really … → it's(「Its very cold today.」→「It's very cold today.」)。
374. it's + name / color / tail … → its(「The dog wagged it's tail.」→「its tail」)。
375. 大文字の決まり 5 つを足した: 「わたし」の i → I・言語の名前(english → English)・曜日・月(may・march はそのまま)・
     文の始め(But it's difficult.)。
376. 大文字の決まりは、添削と質問箱の「確かめて」だけで使い、会話の言い直しでは見ない(話すときの大文字は気にしない)。
377. 文の始めの大文字は、略語(e.g.・etc.・a.m.・p.m.)のあとを文の始めとしない。
378. 大文字の決まりは大文字・小文字を区別して確かめる(ほかの決まりは区別しない)。
379. 会話の言い直し・振り返りは、大文字・小文字だけのちがいを直しとして数えない。
380. 「i like english. but its difficult.」→「I like English. But it's difficult.」(添削)。

## 39. 文法: そのほか(10)

381. so / very / was crowd → crowded(「It was so crowd.」→「It was so crowded.」)。
382. I born → I was born(「born to be」「born again」は除く)。
383. Do you can → Can you(「Do you can swim?」→「Can you swim?」)。
384. Can / May I have a question → ask a question。
385. don't have no → don't have any(二重否定)。
386. during + 期間(three days)→ for。
387. I'm look forward → I'm looking forward。
388. 決まりは 150 → 168 + 大文字 5。どの決まりにも、まぎらわしい正しい文を間違いにしない確かめをつけた
     (hometown・home page・as it were …)。
389. 直したあとに見つかる間違いも直す(第 1 弾から)。新しい決まりもその流れに入れた。
390. ローカル版の新しい英語(ゲーム・知っていること・答え・季節の読み物・よくある質問の例文)すべてに、
     決まりの指摘が出ないことを確かめた。

## 40. 英作文の添削(10)

391. 添削で、新しい決まり(一致・文頭の時・its・大文字 …)も直す(「Yesterday I go」「We was」「its difficult」「so crowd」)。
392. 大文字だけの直しも直しに入れる(重ならないよう 3 つまで)。直した文は大文字も直した形。
393. レベルの目安は、大文字以外の間違いの数で見る(大文字だけでレベルを下げない)。
394. メールの形(宛名「Hi Lisa,」・結び「Best,」)を見分け、「Thanks for the email! It's clear and polite.」とほめる。
395. よかったところの最初に「メールの形(宛名と結びのあいさつ)がきちんと書けています。」。
396. 間違いの少ないメールは、A1 にしない(短くてもメールの形が書ければ A2)。
397. 英語のむずかしさを書いた英作文には「English can be hard, but you're making progress. Keep going!」。
398. メールの宛名・結びの行(「Hi Lisa,」「Best,」)を、文として間違いにしない。
399. 質問箱の「この英語を確かめて」も、大文字の決まりまで見る。
400. 添削のひとことを、メール・英語の悩み・ふつうの英作文で言い分ける。

## 41. 質問箱: 英語の質問の探し方(10)

401. 文法レッスンを探すとき、英語の題の語は単語として一致させる(「mean」の中の「an」で冠詞のレッスンを選ばない)。
402. 3 文字未満の語・よくある語(the・is …)では、レッスンを選ばない。
403. 探す順番を、確かめて → 意味 → 言葉の質問(過去形・発音 …)→ よくある質問 → 言葉の質問(広く)→ 日本語の言い方 →
     文法レッスン にした。
404. 「How do you pronounce …?」「What's the past tense of …?」のような英語の質問を、言葉の質問として先に見る。
405. 「Why is it 'an hour'?」→ a / an の説明(よくある質問の別の聞き方に入れた)。
406. 英語の言い回しの意味(「What does 'awkward' mean?」「awkward ってどういう意味?」)は、言い回しの意味の表も見る。
407. 「go の過去形」「hot の反対」「comfortable の発音」「mouse の複数形」「happy の類義語」「although の例文」に答える。
408. 「will と going to」「much と many」のように「違い」がなくても、2 つの語のちがいの質問として読む。
409. 「make と do の違いは?」→ ちがいの説明と例文(34 組)。
410. 言葉の質問の答えには、例文があれば例文をつける(過去形 → 「I went to Kyoto last week.」)。

## 42. 質問箱: よくある質問を増やす(10)

411. よくある質問を 34 → 54 にした。
412. 書き方: 「英語のメールの書き方は?」(宛名 → 用件 → 結び)・「お世話になっております」は英語で?。
413. 文法: 「used to の使い方は?」「can と be able to の違いは?」「make と let と have(〜させる)の違いは?」。
414. 言い方: 「〜すればよかった」「〜かもしれない」「〜すぎる」「〜みたい・〜そう」は英語で?。
415. 数: 「大きな数や値段はどう言う?」。
416. 場面: 「電話で使う表現は?」「道を聞く・教える表現は?」「ていねいに断るには?」「Hello 以外のあいさつは?」。
417. 日本語の言葉: 「もったいない」「しょうがない」「懐かしい」「微妙」「いってらっしゃい・ただいま」「どうぞ」は英語で?。
418. どの質問も、その問いそのもので見つかることを自己診断で確かめる。
419. 例文はすべて文法の決まりに通り、翻訳の表に入る。
420. 「〜は英語で?」は、かぎかっこがあってもなくても見つかる(「しょうがない」は英語で? / もったいないは英語で?)。

## 43. 質問箱: 日本語の言い方・単語の形(10)

421. 日本語 → 英語の言い方を約 45 足した(お先に失礼します・もったいない → What a waste!・しょうがない →
     It can't be helped.・懐かしい・微妙・失礼します・よかった → I'm so glad! …)。
422. 「おやすみ」を「I have a day off.」にしたバグを直した(→ Good night.)。「休み」は「お」がつかないときだけ。
423. 会話で日本語を言われたときも、同じ表で「You can say it in English like this: "What a waste!" Try it!」。
424. 言葉の質問(過去形・複数形・反対 …)は、日本語の聞き方(〜の過去形・〜の複数形・〜の反対・〜の発音・〜の例文)でも答える。
425. 「〜の使い方」は例文の質問として読む。
426. 「〜と〜の違い」「〜と〜の使い分け」はちがいの質問として読む。
427. 言葉の答えのコツ(勉強のコツ)は、日本語の文として読めるようにつなげた。
428. 「英語が上達するには」「単語の覚え方」「TOEIC」「英検」も日本語で聞ける。
429. 言葉の質問は、質問箱の最初のほう(よくある質問より先)で探す。
430. 「Go の過去形」のように、語の始めが大文字でも読む。

## 44. ロールプレイ(10)

431. ロールプレイの途中で「Help」「Hint」「Can you give me a hint?」「I need a hint.」「I'm stuck.」「What should I say?」
     「ヒント」「なんて言えばいい?」と言われたら、台本のお手本で言い方を教える(「Here's a hint: you can say "…"」)。
432. ヒントのあとに、相手のせりふをもう一度言う(続けて答えられるように)。
433. お手本がない段では「Take your time.」と言って、もう一度せりふを言う。
434. ヒントを頼んだことは、「答えを試した回数」に入れない(言い直し・聞き返しと同じ扱い)。
435. 「Can you help me?」のような、場面の中で言いそうな文はヒントの頼みとして読まない。
436. ロールプレイの英語の決まりにも、新しい文法の決まりを使う。
437. ふり返りのていねいな言い方の勧めも、新しい決まりで見直した。
438. ヒントのお手本は、いまの段のお手本(台本の model)を使う。
439. 「Hint, please.」「ヒントをください」のように、please や「ください」がついても読む。
440. ヒントの頼みは、日本語・英語のどちらでも読む。

## 45. 読み物を増やす(10)

441. 季節の読み物を 6 本書き下ろした(書き下ろしは 14 → 20、全部で 38 → 44 本)。
442. 「Cherry Blossoms in the Park」(日記・A1): 友だちとのお花見。
443. 「The Summer Festival」(物語・A2): 太郎とケンの夏祭り・金魚すくい・花火。
444. 「Autumn Leaves in Kyoto」(メール・A2): ユキからアンナへ。紅葉と茶屋の抹茶。
445. 「Christmas in Japan and Around the World」(記事・B1): 日本と世界のクリスマス。
446. 「Happy New Year!」(会話・A1): ミアとソウタのお正月・初詣・おみくじ。
447. 「Valentine's Day in Japan」(記事・A2): 友チョコとホワイトデー。
448. どれにも日本語訳・語注・内容の質問 3 問・リテリングの大事な点をつけ、すべての文が文法の決まりに通る。
449. 季節の行事の日本語(クリスマス・お正月・初詣・バレンタイン・花見・桜・夏祭り・花火・紅葉 …)で読み物を選べる。
450. 話題を指定しなければ、その月の季節の読み物を少し選びやすくした(レベルが 2 つ以上離れたものは除く)。

## 46. 翻訳(10)

451. 知っていることの表の名前 606 語(食べ物・場所・動物・映画 …の日本語の名前)を、単語の意味に足した。
452. 言い回しの意味の表 53(awkward・chill・vibe・literally・hang out・my bad・piece of cake・under the weather …)を作った。
453. 「What does … mean?」は、会話でも質問箱でも、言い回しの意味の表を先に見る。
454. 新しいモジュール(知っていること・ゲーム・答え・言葉)の文と枠つきの文を、すべて翻訳の表に入れた。
455. 季節の読み物の文も翻訳の表に入れた(翻訳ボタンで訳せる)。
456. 知っていることのひとことの日本語は、表の日本語の名前を使う。
457. 答えの反応の日本語で、英語のまま残っていたところ(納豆の反応など)を直した。
458. 地名・作品名は、日本語の訳でも表の日本語の名前にする。
459. 翻訳のすき間(「犬 を飼ってる」)をなくした。
460. ナビの新しい英語は、日本語訳がないものがないことを自己診断で確かめる。

## 47. 画面(10)

461. 会話画面の入力欄の上に、ローカル版のときだけ遊び・頼みごとのボタンを出した。
462. ボタン: 😂 ジョーク・❓ クイズ・🔤 しりとり・🤔 なぞなぞ・🎯 20 の質問・👅 早口言葉・🔀 ならべかえ・💬 フレーズ・
     🔄 話題を変える・🐢 やさしく。
463. 押すと英語の頼み方(「Tell me a joke!」「Let's play word chain!」…)をそのまま送る。英語での頼み方の見本になる。
464. ボタンにマウスを乗せると、送る英文が見える。
465. ボタンの列は横にスクロールでき、狭い画面でも 1 行に収まる。
466. 「×」でボタンの列を止められる。設定画面の「声」の欄の「遊び・頼みごとのボタンを出す」で戻せる(この PC に保存)。
467. 返事を待っている間に押しても、二重に送らない。
468. はじめの知らせ(ローカル版で動いています)に、ボタンのことを足した。
469. ボタンで送る 10 文すべてに、ローカル版がきちんと応えることを自己診断で確かめる。
470. Claude で動いているときは、ボタンを出さない。

## 48. 会話の流れの保存(版 2)(10)

471. 会話の流れの保存を版 2 にした(`STATE_VERSION = 2`)。
472. 話してくれたことの印(`covered`。その日だけの印は日付つき)を保存する。
473. 会話で聞いたことのメモ(`notes`)を保存する。
474. 深掘りの数(`depth`)を保存する。
475. ゲームの点数(`scores`)と、ゲームごとの問題の順番(`game_i`)を保存する。
476. 季節の行事の質問を聞いたこと(`events_asked`)を保存する。
477. 「どっちがいい?」の順番(`rather_i`)を保存する。
478. 版 1 のファイルも読み込める(足した値は空から始める)。
479. 保存するときは数を限る(印 80・メモは 1 つにつき 5・行事 20)。
480. 覚えたことを忘れる操作で、メモと名前も消える。

## 49. 道具(10)

481. `tools/talk_local_chat.py --probe ファイル`: 1 行 1 発言のファイルを流して、返事を一覧にする(問題さがし用)。
482. `--probe` のファイルは「#」の行を飛ばし、「---」で新しい会話(新しいナビ)にする。
483. `--answers`: ナビの話題の質問 120 問ごとに、答えの種類と答え方の例を一覧にする。
484. 話している最中の `/games`: 遊べるゲームと、ここまでの成績。
485. 話している最中の `/know 語`: その言葉について、ナビが知っていること(例: `/know sushi`)と言い回しの意味。
486. `--stats` に、ゲーム・知っていること・季節の行事・体調・困ったこと・よい知らせ・答えの種類・言葉の質問・
     ナビの決まり文句・枠つきの文の数を足した(訳の表の数も、サーバと同じくナビの返事を入れて数える)。
487. `--probe` は `--data-dir` を指定すると、そのナビのフォルダで流す。
488. 道具の説明(ファイルの最初の説明)を新しいオプションに合わせた。
489. 道具の新しいオプションも自己診断で確かめる。
490. `--probe` のファイルは、見直しに使った発言の一覧と同じ形(1 行 1 発言)。

## 50. 品質と確認(10)

491. 自己診断に `test_local_mode2` を足した(会話・答え・知っていること・季節の行事・おすすめ・言葉の質問・ゲーム・
     日本語・翻訳・文法・添削・質問箱・ロールプレイ・読み物・保存・画面・道具)。
492. 季節の行事に左右されないよう、テストの日付を決めて確かめる(行事のない 5 月 20 日。行事のテストは 12 月 5 日・1 月 1 日)。
493. 第 1 弾のテストのうち、フレーズを教える場面のテストを新しい動き(深掘りの途中にはフレーズをはさまず、次の機会に)に合わせた。
494. フレーズを教えるのは、ナビが答えを深掘りしている途中(質問・「Tell me」)をさけ、次の返事にまわす(`phrase_due`)。
495. 目標フレーズの挑戦も、深掘りの質問の途中ではしない。
496. 新しい英語(ゲーム・知っていること・答え・季節の読み物)は、すべて文法の決まりに通ることを確かめる。
497. pyflakes で、使っていない import などがないことを確かめた。
498. 自己診断の確認は 1054 → 1159 件。
499. 見直しの発言を流し、直す前と直したあとの返事を比べて、調子の合わない返事・聞き返し・決まり文句が減ったことを確かめた。
500. ローカル版の説明(README・`docs/learning.md`)を新しい中身に合わせ、この一覧を足した。

## 関係するファイル

- `talk/local_llm.py`: 会話のエンジン(答えを読む・深掘り・言われたことは聞かない・覚えている?・季節の行事・体調・
  よい知らせ・家族・感想・英語の悩み・相談・おすすめ・言葉の質問・6 つのゲーム・フレーズの時機・保存の版 2)
- `talk/local_answer.py`(新): 短い答えを読む(43 種類の答え・中身の取り出し・反応と続きの質問・話してくれたことの印)
- `talk/local_know.py`(新): ナビが知っていること(食べ物・場所・好きなもの 16 種類・季節の行事・体調・困ったこと・
  よい知らせ・ようすの言葉・家族・おすすめ)
- `talk/local_words.py`(新): 言葉の質問(不規則動詞・複数形・反対の言葉・似た言葉・発音・例文・ちがい・勉強のコツ・
  言い回しの意味)
- `talk/local_games.py`(新): ゲーム(選び方・なぞなぞ・20 の質問・早口言葉・ならべかえ・クイズの種類)
- `talk/local_talk.py`: ジョーク 40・「どっちがいい?」30・日本語 → 英語・単語の意味・はい/いいえのくり返し
- `talk/local_ja.py`: 翻訳(新しい文と枠つきの文・知っていることの名前)
- `talk/local_teach.py`: 質問箱(探し方・よくある質問 54・言葉の質問)・添削(メール・大文字)・ロールプレイのヒント・
  季節の読み物 6 本と選び方
- `talk/grammar.py`: 文法の決まり(150 → 168)・大文字の決まり 5(`case=True` のときだけ)
- `talk/web/index.html`・`talk/web/assets/chat.js`・`talk/web/assets/style.css`: ローカル版の遊び・頼みごとのボタン
- `talk/web/settings.html`・`talk/web/assets/settings.js`: ボタンを出すかの設定
- `tools/talk_local_chat.py`: `--probe`・`--answers`・`/games`・`/know`・材料の数
- `tools/talk_selftest.py`: `test_local_mode2`
