"""学習画面の教材(このアプリのために書いたもの): 文法レッスン・発音の聞き分け・英作文のお題。

LESSONS  文法レッスン。日本語を話す人がつまずきやすいところを 18 にまとめた。
         match    = 会話でよく間違える形(振り返りの pattern)と結びつけるための言葉(小文字)
         examples = 例文 [英語, 日本語]、mistakes = よくある間違い [✕, ○, 説明]
         drills   = 練習問題
           choice  q の ___ に入る語を選ぶ(options・answer = 正しい番号・why = 説明)
           order   日本語に合うように単語を並べる(answer)
           fix     間違いを直して書く・言う(q → answer。alts = ほかの正しい言い方)
           speak   日本語を見て英語で言う(瞬間英作文。answer・alts)
PAIRS    発音の聞き分け・言い分け(L と R など、日本語にない音の区別)
TOPICS   英作文のお題
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

LESSONS: List[Dict[str, Any]] = [
    {"id": "be-verb", "title": "be 動詞と一般動詞", "level": "A1", "match": ["be + agree", "be + verb", "be verb", "be-verb"],
     "summary": "am / are / is(be 動詞)と、like・live・want などの動詞(一般動詞)は、ふつう 1 つの文でいっしょに使いません。",
     "points": ["「私は〜です」は I am 〜(I'm a student. / I'm tired.)",
                "「〜する」は動詞だけ: I like 〜 / I live in 〜 / I agree.(I am like 〜 とは言わない)",
                "疑問文は be 動詞なら Are you 〜?、一般動詞なら Do you 〜? と使い分ける"],
     "examples": [["I'm a nurse.", "私は看護師です。"], ["I live in Nagoya.", "名古屋に住んでいます。"],
                  ["Are you busy now?", "いま忙しいですか?"], ["Do you like coffee?", "コーヒーは好きですか?"]],
     "mistakes": [["I am agree with you.", "I agree with you.", "agree は「賛成する」という動詞。am はいりません。"],
                  ["I'm live in Tokyo.", "I live in Tokyo.", "live は動詞なので I'm はいりません。"],
                  ["Are you like sushi?", "Do you like sushi?", "一般動詞の疑問文は Do で始めます。"]],
     "drills": [
         {"type": "choice", "q": "I ___ a teacher.", "options": ["am", "do", "have"], "answer": 0, "ja": "私は教師です。",
          "why": "「〜です」は be 動詞の am。"},
         {"type": "choice", "q": "___ you have any pets?", "options": ["Are", "Do", "Is"], "answer": 1, "ja": "ペットを飼っていますか?",
          "why": "have は一般動詞なので Do で聞きます。"},
         {"type": "choice", "q": "She ___ tired today.", "options": ["is", "does", "be"], "answer": 0, "ja": "彼女は今日疲れています。",
          "why": "tired は様子を表す語なので be 動詞(is)。"},
         {"type": "order", "ja": "私はあなたに賛成です。", "answer": "I agree with you."},
         {"type": "order", "ja": "あなたはどこに住んでいますか?", "answer": "Where do you live?"},
         {"type": "fix", "q": "I am want a new phone.", "answer": "I want a new phone."},
         {"type": "fix", "q": "Are you know her?", "answer": "Do you know her?"},
         {"type": "speak", "ja": "私は猫が好きです。", "answer": "I like cats.", "alts": ["I love cats."]},
         {"type": "speak", "ja": "あなたは学生ですか?", "answer": "Are you a student?"},
     ]},
    {"id": "third-s", "title": "三人称単数の -s", "level": "A1",
     "match": ["third-person", "third person", "3rd person", "subject-verb", "agreement"],
     "summary": "主語が he / she / it や「私の父」など 1 人・1 つのとき、いまのことを言う動詞の後ろに -s を付けます。",
     "points": ["He plays / She likes / My father works のように -s(-es)を付ける",
                "have → has、go → goes、watch → watches、study → studies のように形が変わるものに注意",
                "否定・疑問は doesn't / Does を使い、動詞は元の形に戻す(He doesn't play. / Does she like it?)"],
     "examples": [["My sister lives in Osaka.", "姉は大阪に住んでいます。"], ["He has two children.", "彼には子どもが 2 人います。"],
                  ["Does your brother play tennis?", "お兄さんはテニスをしますか?"], ["She doesn't eat meat.", "彼女は肉を食べません。"]],
     "mistakes": [["He like soccer.", "He likes soccer.", "主語が he なので like に -s。"],
                  ["She don't drink coffee.", "She doesn't drink coffee.", "he / she の否定は doesn't。"],
                  ["Does he plays golf?", "Does he play golf?", "Does のあとは動詞の元の形。"]],
     "drills": [
         {"type": "choice", "q": "My father ___ in a bank.", "options": ["work", "works", "working"], "answer": 1,
          "ja": "父は銀行で働いています。", "why": "主語が my father(1 人)なので works。"},
         {"type": "choice", "q": "She ___ two cats.", "options": ["have", "has", "haves"], "answer": 1, "ja": "彼女は猫を 2 匹飼っています。",
          "why": "have の三人称単数は has。"},
         {"type": "choice", "q": "Does he ___ English?", "options": ["speak", "speaks", "speaking"], "answer": 0, "ja": "彼は英語を話しますか?",
          "why": "Does のあとは元の形。"},
         {"type": "order", "ja": "彼女は毎朝コーヒーを飲みます。", "answer": "She drinks coffee every morning."},
         {"type": "order", "ja": "私の兄は車を持っていません。", "answer": "My brother doesn't have a car."},
         {"type": "fix", "q": "He go to school by bus.", "answer": "He goes to school by bus."},
         {"type": "fix", "q": "My mother don't like cold weather.", "answer": "My mother doesn't like cold weather."},
         {"type": "speak", "ja": "私の妹は東京に住んでいます。", "answer": "My sister lives in Tokyo.",
          "alts": ["My younger sister lives in Tokyo."]},
         {"type": "speak", "ja": "彼はギターを弾きます。", "answer": "He plays the guitar.", "alts": ["He plays guitar."]},
     ]},
    {"id": "articles", "title": "a / an / the", "level": "A1", "match": ["an", "article", "a/an", "a / an", "a/the"],
     "summary": "数えられる名詞が 1 つのときは a / an、話し手と聞き手が「どれのことか」わかっているときは the を付けます。",
     "points": ["母音の音で始まる語の前は an: an apple / an hour / an English class",
                "はじめて話に出すときは a、2 回目からや 1 つに決まるものは the(the sun / the station near my house)",
                "複数や数えられない名詞を「一般に」言うときは何も付けない: I like dogs. / I drink coffee."],
     "examples": [["I have a dog and a cat.", "犬と猫を飼っています。"], ["I ate an orange.", "オレンジを食べました。"],
                  ["The movie was really good.", "その映画は本当によかった。"], ["I like music.", "音楽が好きです。"]],
     "mistakes": [["I ate a apple.", "I ate an apple.", "apple は母音の音で始まるので an。"],
                  ["I'm student.", "I'm a student.", "数えられる名詞が 1 つなら a が必要。"],
                  ["I like the dogs.", "I like dogs.", "「犬というもの」一般なら the は付けない。"]],
     "drills": [
         {"type": "choice", "q": "It takes ___ hour.", "options": ["a", "an", "the"], "answer": 1, "ja": "1 時間かかります。",
          "why": "hour の h は読まないので母音の音 → an。"},
         {"type": "choice", "q": "I saw ___ good movie yesterday.", "options": ["a", "an", "the"], "answer": 0, "ja": "昨日いい映画を見ました。",
          "why": "はじめて話に出す 1 本の映画なので a。"},
         {"type": "choice", "q": "Could you close ___ door, please?", "options": ["a", "an", "the"], "answer": 2,
          "ja": "(その)ドアを閉めてもらえますか?", "why": "どのドアかお互いにわかっているので the。"},
         {"type": "order", "ja": "彼はエンジニアです。", "answer": "He is an engineer."},
         {"type": "order", "ja": "駅の近くにカフェがあります。", "answer": "There is a café near the station."},
         {"type": "fix", "q": "She is a English teacher.", "answer": "She is an English teacher."},
         {"type": "fix", "q": "I have a idea.", "answer": "I have an idea."},
         {"type": "speak", "ja": "私は会社員です。", "answer": "I'm an office worker.", "alts": ["I am an office worker."]},
         {"type": "speak", "ja": "ペンを持っていますか?", "answer": "Do you have a pen?"},
     ]},
    {"id": "past", "title": "過去形", "level": "A1", "match": ["past", "tense", "base form", "irregular"],
     "summary": "終わったことは過去形で言います。疑問・否定は did / didn't を使い、そのあとの動詞は元の形です。",
     "points": ["規則動詞は -ed: play → played、watch → watched",
                "不規則動詞は形を覚える: go → went、eat → ate、see → saw、buy → bought",
                "Did you 〜? / I didn't 〜 のあとは元の形(Did you go? / I didn't go.)"],
     "examples": [["I went to Kyoto last weekend.", "先週末、京都に行きました。"], ["We watched a movie at home.", "家で映画を見ました。"],
                  ["Did you sleep well?", "よく眠れましたか?"], ["I didn't have breakfast this morning.", "今朝は朝ごはんを食べませんでした。"]],
     "mistakes": [["I didn't went there.", "I didn't go there.", "didn't のあとは元の形。"],
                  ["Did you saw it?", "Did you see it?", "Did のあとは元の形。"],
                  ["Yesterday I go shopping.", "Yesterday I went shopping.", "昨日のことは過去形。"]],
     "drills": [
         {"type": "choice", "q": "I ___ sushi last night.", "options": ["eat", "ate", "eaten"], "answer": 1, "ja": "昨夜すしを食べました。",
          "why": "eat の過去形は ate。"},
         {"type": "choice", "q": "Did you ___ the news?", "options": ["hear", "heard", "hearing"], "answer": 0, "ja": "ニュースを聞きましたか?",
          "why": "Did のあとは元の形。"},
         {"type": "choice", "q": "We ___ a great time at the party.", "options": ["have", "had", "has"], "answer": 1,
          "ja": "パーティーはとても楽しかったです。", "why": "have の過去形は had。"},
         {"type": "order", "ja": "昨日は早く寝ました。", "answer": "I went to bed early yesterday."},
         {"type": "order", "ja": "週末は何をしましたか?", "answer": "What did you do on the weekend?"},
         {"type": "fix", "q": "I didn't saw him yesterday.", "answer": "I didn't see him yesterday."},
         {"type": "fix", "q": "Last week I buy a new bag.", "answer": "Last week I bought a new bag.",
          "alts": ["I bought a new bag last week."]},
         {"type": "speak", "ja": "先週、友だちに会いました。", "answer": "I met a friend last week.",
          "alts": ["I met my friend last week.", "Last week I met a friend.", "I met my friends last week."]},
         {"type": "speak", "ja": "昨日は雨でした。", "answer": "It rained yesterday.", "alts": ["It was rainy yesterday.", "Yesterday it rained."]},
     ]},
    {"id": "questions", "title": "疑問文の作り方", "level": "A1", "match": ["question", "word order", "interrogative"],
     "summary": "疑問文は、be 動詞なら前に出し、一般動詞なら Do / Does / Did を前に置きます。What・Where などの疑問詞は先頭です。",
     "points": ["be 動詞: You are busy. → Are you busy?",
                "一般動詞: You like jazz. → Do you like jazz?(he / she なら Does、過去は Did)",
                "疑問詞は先頭: Where do you live? / What time is it? / How long did it take?"],
     "examples": [["Is this seat taken?", "この席はふさがっていますか?"], ["Where did you buy it?", "それはどこで買いましたか?"],
                  ["How often do you exercise?", "どれくらいの頻度で運動しますか?"], ["What kind of food do you like?", "どんな食べ物が好きですか?"]],
     "mistakes": [["Where you live?", "Where do you live?", "一般動詞の疑問文には do が必要。"],
                  ["What time it is?", "What time is it?", "be 動詞は主語の前に出す。"],
                  ["Do you are hungry?", "Are you hungry?", "be 動詞の文に do は使わない。"]],
     "drills": [
         {"type": "choice", "q": "___ you like spicy food?", "options": ["Are", "Do", "Does"], "answer": 1, "ja": "辛い食べ物は好きですか?",
          "why": "you + 一般動詞 → Do。"},
         {"type": "choice", "q": "Where ___ she work?", "options": ["do", "does", "is"], "answer": 1, "ja": "彼女はどこで働いていますか?",
          "why": "主語が she で一般動詞 → does。"},
         {"type": "choice", "q": "How long ___ you been here?", "options": ["did", "are", "have"], "answer": 2, "ja": "ここにどれくらいいますか?",
          "why": "been と組むのは have(現在完了)。"},
         {"type": "order", "ja": "趣味は何ですか?", "answer": "What are your hobbies?"},
         {"type": "order", "ja": "駅までどれくらいかかりますか?", "answer": "How long does it take to get to the station?"},
         {"type": "fix", "q": "Why you are late?", "answer": "Why are you late?"},
         {"type": "fix", "q": "What you did yesterday?", "answer": "What did you do yesterday?"},
         {"type": "speak", "ja": "週末は何をしますか?", "answer": "What do you do on weekends?",
          "alts": ["What do you usually do on weekends?", "What do you do on the weekend?"]},
         {"type": "speak", "ja": "どこの出身ですか?", "answer": "Where are you from?", "alts": ["Where do you come from?"]},
     ]},
    {"id": "progressive", "title": "〜しているところ(進行形)", "level": "A1",
     "match": ["progressive", "continuous", "be + -ing", "present continuous"],
     "summary": "「いま〜しているところ」は be 動詞 + -ing。いつもの習慣は現在形で言います。",
     "points": ["いま進行中: I'm cooking now. / She's talking on the phone.",
                "習慣・いつものこと: I cook every day.(I'm cooking every day. とはふつう言わない)",
                "近い予定にも使える: I'm meeting him tomorrow.(明日彼と会う予定)",
                "know / like / want などの「状態」の動詞はふつう -ing にしない: I know him."],
     "examples": [["What are you doing?", "何してるの?"], ["I'm watching TV.", "テレビを見ています。"],
                  ["It's raining outside.", "外は雨が降っています。"], ["I'm having dinner with my family tonight.", "今夜は家族と夕食を食べる予定です。"]],
     "mistakes": [["I watching TV now.", "I'm watching TV now.", "-ing の前に be 動詞が必要。"],
                  ["I'm knowing the answer.", "I know the answer.", "know は状態の動詞なので -ing にしない。"],
                  ["She is work now.", "She is working now.", "進行形は be + -ing。"]],
     "drills": [
         {"type": "choice", "q": "Look! It ___.", "options": ["snows", "is snowing", "snowing"], "answer": 1, "ja": "見て! 雪が降ってる。",
          "why": "いま起きていることなので進行形。"},
         {"type": "choice", "q": "I usually ___ at seven.", "options": ["get up", "am getting up", "getting up"], "answer": 0,
          "ja": "たいてい 7 時に起きます。", "why": "習慣は現在形。"},
         {"type": "choice", "q": "I ___ what you mean.", "options": ["am knowing", "know", "knowing"], "answer": 1,
          "ja": "言いたいことはわかります。", "why": "know は進行形にしない。"},
         {"type": "order", "ja": "彼はいま電話中です。", "answer": "He is talking on the phone now."},
         {"type": "order", "ja": "何を読んでいるの?", "answer": "What are you reading?"},
         {"type": "fix", "q": "I cooking dinner now.", "answer": "I'm cooking dinner now.", "alts": ["I am cooking dinner now."]},
         {"type": "fix", "q": "Are you liking it?", "answer": "Do you like it?"},
         {"type": "speak", "ja": "いま、英語を勉強しています。", "answer": "I'm studying English now.",
          "alts": ["I am studying English now.", "I'm studying English right now."]},
         {"type": "speak", "ja": "子どもたちは公園で遊んでいます。", "answer": "The children are playing in the park.",
          "alts": ["The kids are playing in the park.", "My children are playing in the park."]},
     ]},
    {"id": "plural", "title": "数えられる名詞・数えられない名詞", "level": "A2",
     "match": ["plural", "countable", "uncountable", "many", "much", "people are", "singular"],
     "summary": "英語の名詞には 1 つ・2 つと数えられるものと、数えられないもの(水・情報・宿題など)があります。",
     "points": ["数えられる名詞は 2 つ以上で -s: two books / many friends",
                "数えられない名詞は -s も a も付けない: information / homework / advice / water",
                "たくさん: 数えられる → many、数えられない → much(会話では a lot of がどちらにも使える)",
                "people(人々)は複数として扱う: People are kind."],
     "examples": [["I have a lot of homework today.", "今日は宿題がたくさんあります。"], ["How many people came?", "何人来ましたか?"],
                  ["Could you give me some advice?", "アドバイスをもらえますか?"], ["There isn't much time.", "あまり時間がありません。"]],
     "mistakes": [["I have many homeworks.", "I have a lot of homework.", "homework は数えられないので -s なし。"],
                  ["There were much people.", "There were many people.", "people は数えられるので many。"],
                  ["Japanese people is kind.", "Japanese people are kind.", "people は複数なので are。"]],
     "drills": [
         {"type": "choice", "q": "How ___ money do you need?", "options": ["many", "much", "a"], "answer": 1, "ja": "お金はいくら必要ですか?",
          "why": "money は数えられないので much。"},
         {"type": "choice", "q": "I need some ___ about the trip.", "options": ["information", "informations", "an information"],
          "answer": 0, "ja": "旅行についての情報が必要です。", "why": "information は数えられない名詞。"},
         {"type": "choice", "q": "There ___ a lot of people at the station.", "options": ["was", "were", "is"], "answer": 1,
          "ja": "駅には人がたくさんいました。", "why": "people は複数なので were。"},
         {"type": "order", "ja": "部屋に椅子が 3 つあります。", "answer": "There are three chairs in the room."},
         {"type": "order", "ja": "アドバイスをありがとう。", "answer": "Thank you for your advice."},
         {"type": "fix", "q": "She gave me many advices.", "answer": "She gave me a lot of advice.",
          "alts": ["She gave me some advice.", "She gave me lots of advice.", "She gave me much advice."]},
         {"type": "fix", "q": "How many luggages do you have?", "answer": "How much luggage do you have?",
          "alts": ["How many bags do you have?", "How many pieces of luggage do you have?"]},
         {"type": "speak", "ja": "友だちがたくさんいます。", "answer": "I have a lot of friends.", "alts": ["I have many friends."]},
         {"type": "speak", "ja": "時間があまりありません。", "answer": "I don't have much time.",
          "alts": ["I don't have a lot of time.", "There isn't much time."]},
     ]},
    {"id": "future", "title": "will と be going to", "level": "A2", "match": ["future", "will", "going to"],
     "summary": "その場で決めたことや予想は will、前から決めている予定は be going to を使うことが多いです。",
     "points": ["その場で決めた: I'll get it.(私が出ます)/ I'll have the pasta.",
                "前から決めている予定: I'm going to visit my parents next week.",
                "予想: It will rain tomorrow. / It's going to rain.(空を見て、もうすぐ降りそう)",
                "will / going to のあとは動詞の元の形"],
     "examples": [["I'll call you tonight.", "今夜電話するね。"], ["We're going to move next month.", "来月引っ越す予定です。"],
                  ["Will you be home tomorrow?", "明日は家にいますか?"], ["It's going to be a busy week.", "忙しい週になりそうです。"]],
     "mistakes": [["I will went there.", "I will go there.", "will のあとは元の形。"],
                  ["I'm going to visiting Kyoto.", "I'm going to visit Kyoto.", "going to のあとは元の形。"],
                  ["She will comes soon.", "She will come soon.", "will のあとは -s を付けない元の形。"]],
     "drills": [
         {"type": "choice", "q": "The phone is ringing. I ___ answer it.", "options": ["will", "am", "going"], "answer": 0,
          "ja": "電話が鳴ってる。私が出ます。", "why": "その場で決めたことは will。"},
         {"type": "choice", "q": "We ___ to have a party next Saturday.", "options": ["will", "are going", "going"], "answer": 1,
          "ja": "次の土曜日にパーティーをする予定です。", "why": "前から決めている予定は be going to。"},
         {"type": "choice", "q": "I think it ___ rain tomorrow.", "options": ["will", "is", "going"], "answer": 0,
          "ja": "明日は雨が降ると思います。", "why": "予想は will(I think と相性がいい)。"},
         {"type": "order", "ja": "あとで手伝うよ。", "answer": "I'll help you later."},
         {"type": "order", "ja": "来年カナダに行く予定です。", "answer": "I'm going to go to Canada next year."},
         {"type": "fix", "q": "I will to call you tomorrow.", "answer": "I will call you tomorrow.", "alts": ["I'll call you tomorrow."]},
         {"type": "fix", "q": "He is going to buys a car.", "answer": "He is going to buy a car.", "alts": ["He's going to buy a car."]},
         {"type": "speak", "ja": "明日、電話します。", "answer": "I'll call you tomorrow.", "alts": ["I will call you tomorrow."]},
         {"type": "speak", "ja": "今週末は何をする予定ですか?", "answer": "What are you going to do this weekend?",
          "alts": ["What are you doing this weekend?"]},
     ]},
    {"id": "perfect", "title": "現在完了(経験・継続・完了)", "level": "A2", "match": ["present perfect", "perfect", "for + period", "since"],
     "summary": "have + 過去分詞で、「〜したことがある」「ずっと〜している」「もう〜した」を表します。",
     "points": ["経験: Have you ever been to Okinawa? / I've never seen it.",
                "継続: I've lived here for five years.(期間は for)/ since 2020(始まりは since)",
                "完了: I've just finished. / Have you eaten yet?",
                "yesterday・last year など、はっきり過去を指す語とはいっしょに使わない(→ 過去形)"],
     "examples": [["Have you ever tried natto?", "納豆を食べてみたことはありますか?"], ["I've worked here for three years.", "ここで 3 年働いています。"],
                  ["She has just left.", "彼女はちょうど出たところです。"], ["I haven't decided yet.", "まだ決めていません。"]],
     "mistakes": [["I have lived here since five years.", "I have lived here for five years.", "期間の長さは for。"],
                  ["I have seen him yesterday.", "I saw him yesterday.", "yesterday があるなら過去形。"],
                  ["Have you ever go to Hawaii?", "Have you ever been to Hawaii?", "have のあとは過去分詞(been)。"]],
     "drills": [
         {"type": "choice", "q": "I've known her ___ ten years.", "options": ["since", "for", "from"], "answer": 1,
          "ja": "彼女とは 10 年来の知り合いです。", "why": "期間の長さは for。"},
         {"type": "choice", "q": "Have you ever ___ to Okinawa?", "options": ["went", "been", "go"], "answer": 1,
          "ja": "沖縄に行ったことはありますか?", "why": "「行ったことがある」は have been to。"},
         {"type": "choice", "q": "I ___ that movie last week.", "options": ["have seen", "saw", "seen"], "answer": 1,
          "ja": "先週その映画を見ました。", "why": "last week があるので過去形。"},
         {"type": "order", "ja": "まだ昼ごはんを食べていません。", "answer": "I haven't had lunch yet."},
         {"type": "order", "ja": "ここにどれくらい住んでいますか?", "answer": "How long have you lived here?"},
         {"type": "fix", "q": "I have worked here since three years.", "answer": "I have worked here for three years.",
          "alts": ["I've worked here for three years."]},
         {"type": "fix", "q": "Have you ever eat sushi?", "answer": "Have you ever eaten sushi?"},
         {"type": "speak", "ja": "富士山に登ったことがあります。", "answer": "I've climbed Mount Fuji.",
          "alts": ["I have climbed Mount Fuji.", "I've climbed Mt. Fuji."]},
         {"type": "speak", "ja": "英語を 2 年勉強しています。", "answer": "I've studied English for two years.",
          "alts": ["I have studied English for two years.", "I've been studying English for two years."]},
     ]},
    {"id": "prepositions", "title": "時と場所の in / on / at", "level": "A2",
     "match": ["preposition", "in/on/at", "on + day", "born in", "at/in/on"],
     "summary": "時と場所の in / on / at は「広さ」で使い分けます。広い・長い → in、日・面 → on、点・時刻 → at。",
     "points": ["時: at 7:00 / on Monday・on May 5 / in April・in 2020・in the morning",
                "場所: at the station(地点)/ on the table・on the wall(面)/ in Tokyo・in the box(中)",
                "決まった言い方: at night / on the weekend / in the evening"],
     "examples": [["The meeting is at three.", "会議は 3 時です。"], ["I was born in 1995.", "1995 年に生まれました。"],
                  ["See you on Friday.", "金曜日に会おう。"], ["I'll meet you at the station.", "駅で会いましょう。"]],
     "mistakes": [["See you in Monday.", "See you on Monday.", "曜日は on。"],
                  ["I was born on 1990.", "I was born in 1990.", "年は in。"],
                  ["I get up on 6 o'clock.", "I get up at 6 o'clock.", "時刻は at。"]],
     "drills": [
         {"type": "choice", "q": "My birthday is ___ July.", "options": ["in", "on", "at"], "answer": 0, "ja": "誕生日は 7 月です。",
          "why": "月は in。"},
         {"type": "choice", "q": "The party is ___ Saturday night.", "options": ["in", "on", "at"], "answer": 1, "ja": "パーティーは土曜日の夜です。",
          "why": "曜日(+ 夜)は on。"},
         {"type": "choice", "q": "Let's meet ___ noon.", "options": ["in", "on", "at"], "answer": 2, "ja": "正午に会いましょう。",
          "why": "時刻・時点は at。"},
         {"type": "order", "ja": "朝はたいていコーヒーを飲みます。", "answer": "I usually drink coffee in the morning."},
         {"type": "order", "ja": "本はテーブルの上にあります。", "answer": "The book is on the table."},
         {"type": "fix", "q": "I'll call you in Sunday.", "answer": "I'll call you on Sunday."},
         {"type": "fix", "q": "The store opens on 10 a.m.", "answer": "The store opens at 10 a.m."},
         {"type": "speak", "ja": "夏に北海道へ行きました。", "answer": "I went to Hokkaido in the summer.",
          "alts": ["I went to Hokkaido in summer.", "I went to Hokkaido this summer."]},
         {"type": "speak", "ja": "日曜日は家にいます。", "answer": "I'm staying home on Sunday.",
          "alts": ["I'll be at home on Sunday.", "I stay home on Sundays.", "I'm at home on Sunday."]},
     ]},
    {"id": "verbs-to", "title": "動詞のあとの to と -ing", "level": "A2",
     "match": ["gerund", "infinitive", "enjoy -ing", "look forward to -ing", "let's + verb", "-ing form"],
     "summary": "動詞のあとに別の動作を続けるとき、to + 元の形を使う動詞と、-ing を使う動詞があります。",
     "points": ["to を使う: want to / need to / decide to / hope to / plan to",
                "-ing を使う: enjoy -ing / finish -ing / stop -ing / mind -ing",
                "look forward to のあとは -ing(この to は前置詞): I'm looking forward to seeing you.",
                "let's / can / must のあとは元の形: Let's go."],
     "examples": [["I want to learn Spanish.", "スペイン語を習いたいです。"], ["I enjoy walking in the park.", "公園を散歩するのが好きです。"],
                  ["Have you finished writing the report?", "報告書は書き終わりましたか?"],
                  ["I'm looking forward to hearing from you.", "お返事を楽しみにしています。"]],
     "mistakes": [["I enjoy to cook.", "I enjoy cooking.", "enjoy のあとは -ing。"],
                  ["I'm looking forward to see you.", "I'm looking forward to seeing you.", "look forward to のあとは -ing。"],
                  ["Let's going shopping.", "Let's go shopping.", "let's のあとは元の形。"]],
     "drills": [
         {"type": "choice", "q": "I'm planning ___ a new car.", "options": ["to buy", "buying", "buy"], "answer": 0,
          "ja": "新しい車を買うつもりです。", "why": "plan のあとは to + 元の形。"},
         {"type": "choice", "q": "Would you mind ___ the door?", "options": ["to close", "closing", "close"], "answer": 1,
          "ja": "ドアを閉めていただけますか?", "why": "mind のあとは -ing。"},
         {"type": "choice", "q": "We decided ___ home.", "options": ["staying", "to stay", "stay"], "answer": 1,
          "ja": "家にいることにしました。", "why": "decide のあとは to + 元の形。"},
         {"type": "order", "ja": "家族のために料理をするのが好きです。", "answer": "I enjoy cooking for my family."},
         {"type": "order", "ja": "また会えるのを楽しみにしています。", "answer": "I'm looking forward to seeing you again."},
         {"type": "fix", "q": "I want going to the beach.", "answer": "I want to go to the beach."},
         {"type": "fix", "q": "She finished to write the email.", "answer": "She finished writing the email."},
         {"type": "speak", "ja": "もっと英語を練習したいです。", "answer": "I want to practice English more.",
          "alts": ["I want to practice more English.", "I'd like to practice English more.", "I want to practice my English more."]},
         {"type": "speak", "ja": "雨がやみました。", "answer": "It stopped raining.",
          "alts": ["The rain stopped.", "It has stopped raining.", "It's stopped raining."]},
     ]},
    {"id": "feelings-ed", "title": "気持ちの -ed と -ing", "level": "A2",
     "match": ["feeling -ed", "interested in", "-ed/-ing", "participle adjective"],
     "summary": "気持ちを感じている人は -ed(bored・excited)、気持ちを起こさせるもの・ことは -ing(boring・exciting)です。",
     "points": ["I'm bored.(退屈している)/ The movie is boring.(映画が退屈だ)",
                "I'm interested in art.(興味がある)/ Art is interesting.(おもしろい)",
                "I'm boring. は「私はつまらない人間です」という意味になってしまう"],
     "examples": [["I'm so excited about the trip!", "旅行がすごく楽しみ!"], ["The game was really exciting.", "試合は本当にわくわくした。"],
                  ["I was surprised at the news.", "そのニュースに驚きました。"], ["I'm tired after work.", "仕事のあとで疲れています。"]],
     "mistakes": [["I'm boring today.", "I'm bored today.", "退屈しているのは自分なので bored。"],
                  ["I'm interesting in music.", "I'm interested in music.", "興味があるのは interested in。"],
                  ["The news was very surprised.", "The news was very surprising.", "驚かせるもの(ニュース)は -ing。"]],
     "drills": [
         {"type": "choice", "q": "I'm ___ in Japanese history.", "options": ["interesting", "interested", "interest"], "answer": 1,
          "ja": "日本の歴史に興味があります。", "why": "興味を持っている人 → interested。"},
         {"type": "choice", "q": "The lecture was so ___.", "options": ["bored", "boring", "bore"], "answer": 1, "ja": "講義はとても退屈だった。",
          "why": "退屈させるもの → boring。"},
         {"type": "choice", "q": "We were ___ by the ending.", "options": ["surprised", "surprising", "surprise"], "answer": 0,
          "ja": "結末に驚きました。", "why": "驚いた人 → surprised。"},
         {"type": "order", "ja": "その知らせにわくわくしています。", "answer": "I'm excited about the news."},
         {"type": "order", "ja": "その本はとてもおもしろかった。", "answer": "The book was very interesting."},
         {"type": "fix", "q": "I was very exciting at the concert.", "answer": "I was very excited at the concert."},
         {"type": "fix", "q": "This movie is bored.", "answer": "This movie is boring."},
         {"type": "speak", "ja": "長い一日で疲れました。", "answer": "I'm tired after a long day.",
          "alts": ["I'm tired because it was a long day.", "It was a long day, and I'm tired.", "I'm tired from a long day."]},
         {"type": "speak", "ja": "サッカーに興味があります。", "answer": "I'm interested in soccer.", "alts": ["I am interested in soccer."]},
     ]},
    {"id": "comparison", "title": "比べる(-er / more / the most)", "level": "A2",
     "match": ["comparative", "superlative", "double comparative", "comparison"],
     "summary": "2 つを比べるときは -er / more 〜 than、いちばんは the -est / the most。-er と more は重ねません。",
     "points": ["短い語は -er / -est: tall → taller → the tallest、big → bigger",
                "長い語は more / most: expensive → more expensive → the most expensive",
                "形が変わるもの: good → better → the best、bad → worse → the worst",
                "同じくらい: as 〜 as(This is as big as that.)"],
     "examples": [["Tokyo is bigger than Osaka.", "東京は大阪より大きいです。"], ["This one is more comfortable.", "こちらのほうが快適です。"],
                  ["It's the best ramen I've ever had.", "今まで食べた中でいちばんおいしいラーメンです。"],
                  ["My English is getting better.", "英語が上達してきています。"]],
     "mistakes": [["This is more bigger.", "This is bigger.", "-er と more は重ねない。"],
                  ["She is more tall than me.", "She is taller than me.", "短い語は -er。"],
                  ["It's the most good restaurant.", "It's the best restaurant.", "good のいちばんは best。"]],
     "drills": [
         {"type": "choice", "q": "My room is ___ than yours.", "options": ["small", "smaller", "more small"], "answer": 1,
          "ja": "私の部屋はあなたのより狭いです。", "why": "短い語は -er。"},
         {"type": "choice", "q": "This bag is ___ than that one.", "options": ["expensiver", "more expensive", "most expensive"],
          "answer": 1, "ja": "このかばんはあれより高いです。", "why": "長い語は more。"},
         {"type": "choice", "q": "It was the ___ day of my life.", "options": ["good", "better", "best"], "answer": 2,
          "ja": "人生でいちばんいい日でした。", "why": "good のいちばんは the best。"},
         {"type": "order", "ja": "今日は昨日より暖かい。", "answer": "Today is warmer than yesterday."},
         {"type": "order", "ja": "富士山は日本でいちばん高い山です。", "answer": "Mount Fuji is the highest mountain in Japan."},
         {"type": "fix", "q": "My brother is more older than me.", "answer": "My brother is older than me.",
          "alts": ["My brother is older than I am."]},
         {"type": "fix", "q": "This is the most cheap hotel.", "answer": "This is the cheapest hotel."},
         {"type": "speak", "ja": "電車はバスより速いです。", "answer": "The train is faster than the bus.",
          "alts": ["Trains are faster than buses.", "The train is quicker than the bus."]},
         {"type": "speak", "ja": "これがいちばん好きです。", "answer": "I like this one the best.",
          "alts": ["I like this the best.", "I like this one best.", "This is my favorite."]},
     ]},
    {"id": "polite", "title": "ていねいに頼む", "level": "A2", "match": ["polite", "request", "imperative", "politeness"],
     "summary": "please を付けた命令文より、Could you 〜? / Would you mind -ing? / I'd like 〜 のほうがていねいです。",
     "points": ["Can you 〜?(友だち)→ Could you 〜?(ていねい)→ Would you mind -ing?(もっとていねい)",
                "ほしいものは I want より I'd like 〜 がていねい",
                "許可をもらう: Can I 〜? / May I 〜?(より改まった言い方)",
                "Would you mind 〜? に「いいですよ」と答えるときは No, not at all.(「気にしない」なので No)"],
     "examples": [["Could you send me the details?", "詳細を送っていただけますか?"], ["Would you mind closing the window?", "窓を閉めていただけますか?"],
                  ["I'd like a glass of water, please.", "お水を 1 杯お願いします。"], ["May I use your phone?", "電話をお借りしてもいいですか?"]],
     "mistakes": [["Give me water.", "Could I have some water, please?", "命令文はぶっきらぼうに聞こえることがある。"],
                  ["I want a coffee.", "I'd like a coffee, please.", "お店では I'd like 〜 がていねい。"],
                  ["Would you mind to help me?", "Would you mind helping me?", "mind のあとは -ing。"]],
     "drills": [
         {"type": "choice", "q": "___ you help me with this box?", "options": ["Could", "Should", "Must"], "answer": 0,
          "ja": "この箱を運ぶのを手伝っていただけますか?", "why": "ていねいな頼み方は Could you 〜?"},
         {"type": "choice", "q": "Would you mind ___ a little slower?", "options": ["speak", "to speak", "speaking"], "answer": 2,
          "ja": "もう少しゆっくり話していただけますか?", "why": "Would you mind のあとは -ing。"},
         {"type": "choice", "q": "___ like a table for two, please.", "options": ["I", "I'd", "I'm"], "answer": 1,
          "ja": "2 名で席をお願いします。", "why": "I'd like = I would like(ていねいに「〜がほしい」)。"},
         {"type": "order", "ja": "窓を開けていただけますか?", "answer": "Could you open the window?"},
         {"type": "order", "ja": "ここに座ってもいいですか?", "answer": "May I sit here?"},
         {"type": "fix", "q": "Would you mind to wait a moment?", "answer": "Would you mind waiting a moment?"},
         {"type": "fix", "q": "Could you to send me the file?", "answer": "Could you send me the file?"},
         {"type": "speak", "ja": "メニューを見せていただけますか?", "answer": "Could I see the menu, please?",
          "alts": ["Could you show me the menu, please?", "May I see the menu, please?", "Can I see the menu, please?"]},
         {"type": "speak", "ja": "もう一度言っていただけますか?", "answer": "Could you say that again, please?",
          "alts": ["Could you repeat that, please?", "Could you say that again?", "Sorry, could you say that again?"]},
     ]},
    {"id": "transitive", "title": "前置詞がいる動詞・いらない動詞", "level": "A2",
     "match": ["discuss", "explain to", "listen to", "wait for", "married to", "go there", "go shopping", "verb + preposition"],
     "summary": "日本語の「〜に」「〜を」と英語の前置詞はずれることがあります。よく間違える動詞をまとめて覚えましょう。",
     "points": ["前置詞がいらない: discuss the plan / enter the room / marry him / call me",
                "前置詞がいる: listen to music / wait for you / explain it to me / look at this",
                "there / here / home / abroad の前に to は付けない: go home / go there / go abroad",
                "「〜しに行く」の一部は to なし: go shopping / go swimming / go camping"],
     "examples": [["We discussed the problem.", "その問題について話し合いました。"], ["I listen to podcasts on the train.", "電車でポッドキャストを聞きます。"],
                  ["Could you explain it to me?", "それを私に説明してもらえますか?"], ["Let's go home.", "家に帰ろう。"]],
     "mistakes": [["Let's discuss about it.", "Let's discuss it.", "discuss に about はいらない。"],
                  ["I'll wait you here.", "I'll wait for you here.", "「〜を待つ」は wait for。"],
                  ["I went to there by bus.", "I went there by bus.", "there の前に to はいらない。"]],
     "drills": [
         {"type": "choice", "q": "I like listening ___ jazz.", "options": ["to", "at", "(なし)"], "answer": 0, "ja": "ジャズを聞くのが好きです。",
          "why": "listen to + 聞くもの。"},
         {"type": "choice", "q": "We need to discuss ___ the schedule.", "options": ["about", "on", "(なし)"], "answer": 2,
          "ja": "スケジュールについて話し合う必要があります。", "why": "discuss に前置詞はいらない。"},
         {"type": "choice", "q": "I'm going ___ shopping this afternoon.", "options": ["to", "for", "(なし)"], "answer": 2,
          "ja": "午後、買い物に行きます。", "why": "go shopping に to はいらない。"},
         {"type": "order", "ja": "駅で待っていてもらえますか?", "answer": "Could you wait for me at the station?"},
         {"type": "order", "ja": "彼女は来年海外に行きます。", "answer": "She is going abroad next year."},
         {"type": "fix", "q": "Can you explain me the rules?", "answer": "Can you explain the rules to me?",
          "alts": ["Could you explain the rules to me?"]},
         {"type": "fix", "q": "I want to go to home early today.", "answer": "I want to go home early today."},
         {"type": "speak", "ja": "毎晩音楽を聞きます。", "answer": "I listen to music every night.", "alts": ["I listen to music every evening."]},
         {"type": "speak", "ja": "週末にキャンプに行きました。", "answer": "I went camping on the weekend.",
          "alts": ["I went camping last weekend.", "I went camping over the weekend.", "I went camping this weekend."]},
     ]},
    {"id": "relative", "title": "説明を足す who / that / which", "level": "B1", "match": ["relative", "who/which", "relative clause"],
     "summary": "名詞のあとに who / that / which を続けると、「〜する人」「〜なもの」と説明を足せます。",
     "points": ["人には who / that: a friend who lives in Paris",
                "物には that / which: the bag that I bought yesterday",
                "あとの文の目的語にあたるときは省略できる: the book (that) I read",
                "日本語と語順が逆: 「昨日買ったかばん」→ the bag I bought yesterday"],
     "examples": [["I have a friend who speaks five languages.", "5 か国語を話す友だちがいます。"],
                  ["This is the café that I told you about.", "これが前に話したカフェです。"],
                  ["The movie we saw last night was great.", "昨夜見た映画はすばらしかった。"],
                  ["Do you know anyone who can help?", "手伝ってくれる人を誰か知っていますか?"]],
     "mistakes": [["I have a friend which lives in Paris.", "I have a friend who lives in Paris.", "人には who。"],
                  ["This is the book I bought it.", "This is the book I bought.", "関係代名詞のあとに it を重ねない。"],
                  ["The man who he called me is my boss.", "The man who called me is my boss.", "who のあとに主語を重ねない。"]],
     "drills": [
         {"type": "choice", "q": "She's the woman ___ won the prize.", "options": ["who", "which", "what"], "answer": 0,
          "ja": "彼女が賞を取った女性です。", "why": "人の説明には who。"},
         {"type": "choice", "q": "This is the phone ___ I bought last week.", "options": ["who", "that", "what"], "answer": 1,
          "ja": "これが先週買った電話です。", "why": "物の説明には that / which。"},
         {"type": "choice", "q": "I lost the umbrella ___ my mother gave me.", "options": ["which", "who", "where"], "answer": 0,
          "ja": "母がくれた傘をなくしました。", "why": "物なので which(that でもよい)。"},
         {"type": "order", "ja": "京都に住んでいる友だちがいます。", "answer": "I have a friend who lives in Kyoto."},
         {"type": "order", "ja": "これは私が毎日使うかばんです。", "answer": "This is the bag I use every day."},
         {"type": "fix", "q": "The movie which I watched it was long.", "answer": "The movie which I watched was long.",
          "alts": ["The movie that I watched was long.", "The movie I watched was long."]},
         {"type": "fix", "q": "I met a man which works at the museum.", "answer": "I met a man who works at the museum.",
          "alts": ["I met a man that works at the museum."]},
         {"type": "speak", "ja": "昨日読んだ本はおもしろかった。", "answer": "The book I read yesterday was interesting.",
          "alts": ["The book that I read yesterday was interesting.", "The book which I read yesterday was interesting."]},
         {"type": "speak", "ja": "英語を教えている友だちがいます。", "answer": "I have a friend who teaches English.",
          "alts": ["I have a friend that teaches English."]},
     ]},
    {"id": "conditional", "title": "もし〜なら(if)", "level": "B1", "match": ["conditional", "if clause", "if-clause", "subjunctive", "hypothetical"],
     "summary": "実際に起こりそうなことは if + 現在形、現実とは違う想像は if + 過去形, would + 元の形 で言います。",
     "points": ["起こりそう: If it rains tomorrow, I'll stay home.(if の中は未来でも現在形)",
                "想像: If I had more time, I would travel more.(本当は時間がない)",
                "If I were you, I would 〜(私なら〜する)はアドバイスの決まり文句"],
     "examples": [["If you're free, let's have lunch.", "時間があれば、お昼を食べよう。"],
                  ["If it's sunny tomorrow, we'll go to the beach.", "明日晴れたら、ビーチに行きます。"],
                  ["If I won the lottery, I would buy a house.", "宝くじが当たったら、家を買うのに。"],
                  ["If I were you, I'd take the job.", "私があなたなら、その仕事を受けます。"]],
     "mistakes": [["If it will rain, I'll stay home.", "If it rains, I'll stay home.", "if の中では未来のことでも現在形。"],
                  ["If I have more money, I would buy it.", "If I had more money, I would buy it.", "想像の話は if + 過去形。"],
                  ["If I would have time, I would go.", "If I had time, I would go.", "if の中に would は使わない。"]],
     "drills": [
         {"type": "choice", "q": "If it ___ tomorrow, the game will be canceled.", "options": ["rains", "will rain", "rained"], "answer": 0,
          "ja": "明日雨が降ったら、試合は中止になります。", "why": "if の中は現在形。"},
         {"type": "choice", "q": "If I ___ a car, I would drive to work.", "options": ["have", "had", "will have"], "answer": 1,
          "ja": "車を持っていたら、車で通勤するのに。", "why": "現実と違う想像は if + 過去形。"},
         {"type": "choice", "q": "If I were you, I ___ see a doctor.", "options": ["will", "would", "am"], "answer": 1,
          "ja": "私があなたなら、医者に診てもらいます。", "why": "If I were you のあとは would。"},
         {"type": "order", "ja": "時間があれば、手伝います。", "answer": "If I have time, I'll help you."},
         {"type": "order", "ja": "鳥だったら、空を飛べるのに。", "answer": "If I were a bird, I could fly."},
         {"type": "fix", "q": "If you will come, I'll be happy.", "answer": "If you come, I'll be happy."},
         {"type": "fix", "q": "If I know her number, I would call her.", "answer": "If I knew her number, I would call her.",
          "alts": ["If I knew her number, I'd call her."]},
         {"type": "speak", "ja": "疲れていたら、休んでください。", "answer": "If you're tired, please take a rest.",
          "alts": ["If you are tired, please take a rest.", "If you're tired, please rest.", "If you're tired, take a break."]},
         {"type": "speak", "ja": "お金があったら、世界中を旅するのに。", "answer": "If I had money, I would travel around the world.",
          "alts": ["If I had money, I'd travel around the world.", "If I had more money, I would travel around the world."]},
     ]},
    {"id": "passive", "title": "〜される(受け身)", "level": "B1", "match": ["passive", "voice"],
     "summary": "「〜される」は be 動詞 + 過去分詞。だれがしたかより、何が起きたかを言いたいときに使います。",
     "points": ["be + 過去分詞: English is spoken in many countries.",
                "過去: The bridge was built in 1990. / My bag was stolen.",
                "だれがしたかを言うときは by: This book was written by a doctor."],
     "examples": [["This photo was taken in Hawaii.", "この写真はハワイで撮られました。"], ["The meeting has been canceled.", "会議は中止になりました。"],
                  ["I was born in Hiroshima.", "広島で生まれました。"], ["The store is closed on Mondays.", "その店は月曜日が定休日です。"]],
     "mistakes": [["My wallet was stole.", "My wallet was stolen.", "受け身は過去分詞(stolen)。"],
                  ["I born in 1990.", "I was born in 1990.", "「生まれる」は be born。"],
                  ["The window broken.", "The window was broken.", "受け身には be 動詞が必要。"]],
     "drills": [
         {"type": "choice", "q": "This temple ___ about 400 years ago.", "options": ["built", "was built", "is building"], "answer": 1,
          "ja": "この寺は約 400 年前に建てられました。", "why": "過去の受け身は was + 過去分詞。"},
         {"type": "choice", "q": "English is ___ all over the world.", "options": ["speak", "spoke", "spoken"], "answer": 2,
          "ja": "英語は世界中で話されています。", "why": "受け身は be + 過去分詞(spoken)。"},
         {"type": "choice", "q": "The song was written ___ my favorite singer.", "options": ["by", "from", "with"], "answer": 0,
          "ja": "その曲は私の好きな歌手が書きました。", "why": "だれがしたかは by。"},
         {"type": "order", "ja": "昨夜、自転車が盗まれました。", "answer": "My bike was stolen last night."},
         {"type": "order", "ja": "この部屋は毎日掃除されています。", "answer": "This room is cleaned every day."},
         {"type": "fix", "q": "The letter was wrote by my grandfather.", "answer": "The letter was written by my grandfather."},
         {"type": "fix", "q": "I was bite by a dog.", "answer": "I was bitten by a dog."},
         {"type": "speak", "ja": "この映画は日本で作られました。", "answer": "This movie was made in Japan.", "alts": ["This film was made in Japan."]},
         {"type": "speak", "ja": "パーティーに招待されました。", "answer": "I was invited to the party.",
          "alts": ["I got invited to the party.", "I was invited to a party."]},
     ]},
]

# 発音の聞き分け・言い分け: [語 1, 語 2, 語 1 の意味, 語 2 の意味]
PAIRS: List[Dict[str, Any]] = [
    {"id": "lr", "title": "L と R",
     "tip": "L は舌先を上の前歯の裏の歯ぐきにつけて出す。R は舌をどこにもつけず、少し奥に丸めて出す。",
     "pairs": [["light", "right", "光", "右・正しい"], ["glass", "grass", "ガラス", "草"], ["collect", "correct", "集める", "正しい"],
               ["fly", "fry", "飛ぶ", "揚げる"], ["long", "wrong", "長い", "間違った"], ["play", "pray", "遊ぶ", "祈る"],
               ["lock", "rock", "鍵(をかける)", "岩"], ["cloud", "crowd", "雲", "人ごみ"], ["lake", "rake", "湖", "熊手"],
               ["load", "road", "荷物", "道"], ["belly", "berry", "おなか", "ベリー"]]},
    {"id": "bv", "title": "B と V", "tip": "B は両くちびるを閉じてから開く。V は上の歯を下くちびるに軽く当てて、ふるわせる。",
     "pairs": [["best", "vest", "いちばん", "ベスト(服)"], ["berry", "very", "ベリー", "とても"], ["boat", "vote", "ボート", "投票"],
               ["ban", "van", "禁止する", "バン(車)"], ["base", "vase", "土台", "花びん"]]},
    {"id": "th", "title": "TH と S", "tip": "TH は舌先を上の前歯に軽く当てて息を出す。S は舌を歯に当てない。",
     "pairs": [["think", "sink", "考える", "沈む・流し"], ["thank", "sank", "感謝する", "沈んだ"], ["mouth", "mouse", "口", "ネズミ"],
               ["path", "pass", "小道", "通る"], ["thick", "sick", "厚い", "病気の"]]},
    {"id": "fh", "title": "F と H", "tip": "F は上の歯を下くちびるに当てて息を出す。H はのどの奥から息だけを出す(「フ」と言わない)。",
     "pairs": [["food", "hood", "食べ物", "フード"], ["fall", "hall", "落ちる", "ホール"], ["fat", "hat", "脂肪", "帽子"],
               ["feet", "heat", "足", "熱"], ["fire", "hire", "火", "雇う"]]},
    {"id": "ii", "title": "短い i と長い ee", "tip": "ship の i は短く、力を抜いて「イ」と「エ」の間。sheep の ee は口を横に引いて長く「イー」。",
     "pairs": [["ship", "sheep", "船", "羊"], ["live", "leave", "住む", "去る"], ["sit", "seat", "座る", "座席"],
               ["hit", "heat", "打つ", "熱"], ["fill", "feel", "満たす", "感じる"], ["it", "eat", "それ", "食べる"]]},
    {"id": "au", "title": "a(cat)と u(cut)", "tip": "cat の a は口を横に大きく開けて「ア」と「エ」の間。cut の u は口をあまり開けずに短く「ア」。",
     "pairs": [["hat", "hut", "帽子", "小屋"], ["cap", "cup", "帽子", "カップ"], ["bag", "bug", "かばん", "虫"],
               ["cat", "cut", "猫", "切る"], ["ran", "run", "走った", "走る"], ["match", "much", "試合", "たくさん"]]},
    {"id": "ssh", "title": "S と SH", "tip": "S は舌先を歯ぐきに近づけて細く出す。SH はくちびるを少し丸めて「シュ」。",
     "pairs": [["see", "she", "見る", "彼女"], ["sip", "ship", "すする", "船"], ["sell", "shell", "売る", "貝"],
               ["sort", "short", "種類", "短い"], ["seat", "sheet", "座席", "シーツ"]]},
]

# 英作文のお題
TOPICS: List[Dict[str, str]] = [
    {"id": "free", "title": "自由に書く(日記)", "level": "A1", "hint": "何でも OK。ナビが読んで、ひとこと返事をくれます。", "starter": ""},
    {"id": "today", "title": "今日あったこと", "level": "A1", "hint": "したこと・食べたもの・気持ちを 3 文くらいで。", "starter": "Today I"},
    {"id": "intro", "title": "自己紹介", "level": "A1", "hint": "名前・住んでいる所・仕事・趣味。", "starter": "Hi, my name is"},
    {"id": "food", "title": "好きな食べ物", "level": "A1", "hint": "何が好きか・なぜ好きか・おすすめの店。", "starter": "My favorite food is"},
    {"id": "weekend", "title": "週末にしたこと", "level": "A1", "hint": "どこで・だれと・何をしたか(過去形で)。", "starter": "Last weekend, I"},
    {"id": "hometown", "title": "地元の紹介", "level": "A2", "hint": "どこにあるか・有名なもの・おすすめの季節。", "starter": "I'm from"},
    {"id": "memory", "title": "子どものころの思い出", "level": "A2", "hint": "いつ・どこで・何があったか。", "starter": "When I was a child,"},
    {"id": "trip", "title": "行ってみたい国", "level": "A2", "hint": "どこへ・なぜ・何をしたいか。", "starter": "I want to visit"},
    {"id": "recommend", "title": "おすすめの映画・本", "level": "A2", "hint": "どんな話か・どこがいいか。", "starter": "I recommend"},
    {"id": "work", "title": "仕事・勉強のこと", "level": "A2", "hint": "何をしているか・好きなところ・大変なところ。", "starter": "I work as"},
    {"id": "english", "title": "英語を勉強する理由", "level": "A2", "hint": "なぜ・どうやって・目標。", "starter": "I'm studying English because"},
    {"id": "opinion", "title": "在宅勤務に賛成?反対?", "level": "B1", "hint": "自分の意見・理由を 2 つ・まとめ。", "starter": "In my opinion,"},
    {"id": "future", "title": "5 年後の自分", "level": "B1", "hint": "どうなっていたいか・そのために何をするか。", "starter": "In five years,"},
]

LEVELS = ("A1", "A2", "B1", "B2")


def lesson_by_id(lid: str) -> Dict[str, Any]:
    return next((x for x in LESSONS if x["id"] == lid), {})


def pair_group(gid: str) -> Dict[str, Any]:
    return next((g for g in PAIRS if g["id"] == gid), {})


def topic_by_id(tid: str) -> Dict[str, str]:
    return next((t for t in TOPICS if t["id"] == tid), {})


def drill_sentence(d: Dict[str, Any], option: Optional[int] = None) -> str:
    """穴埋め(choice)の文に答えを入れた文。「(なし)」なら空欄ごと消す。"""
    word = d["options"][d["answer"] if option is None else option]
    text = d["q"].replace("___", "" if word.startswith("(") else word)
    return " ".join(text.split()).replace(" .", ".").replace(" ?", "?").replace(" ,", ",")


def lessons_for_mistakes(patterns: List[str]) -> List[str]:
    """会話でよく間違える形(振り返りの pattern。多い順)に合うレッスンの ID(重なりなし)。"""
    out: List[str] = []
    for p in patterns:
        low = p.lower().strip()
        for lesson in LESSONS:
            for kw in lesson["match"]:
                if kw == low or (len(kw) >= 4 and kw in low):
                    if lesson["id"] not in out:
                        out.append(lesson["id"])
                    break
    return out


def placement_questions(rng: Optional[random.Random] = None) -> List[Dict[str, Any]]:
    """レベル診断: A1・A2・B1 から 6 問ずつ(レッスンの選択問題から)。"""
    rng = rng or random.Random()
    out: List[Dict[str, Any]] = []
    for lv in ("A1", "A2", "B1"):
        pool = [(lesson, i, d) for lesson in LESSONS if lesson["level"] == lv
                for i, d in enumerate(lesson["drills"]) if d["type"] == "choice"]
        # まずレッスンごとに 1 問ずつ、足りなければ残りから
        rng.shuffle(pool)
        picked, seen = [], set()
        for item in pool:
            if item[0]["id"] not in seen:
                picked.append(item)
                seen.add(item[0]["id"])
        for item in pool:
            if len(picked) >= 6:
                break
            if item not in picked:
                picked.append(item)
        for lesson, i, d in picked[:6]:
            out.append({"id": f"{lesson['id']}:{i}", "level": lv, "lesson": lesson["id"], "q": d["q"],
                        "options": d["options"]})
    return out


def grade_placement(answers: Dict[str, int]) -> Dict[str, Any]:
    """レベル診断の採点。そのレベルの問題の 2/3 以上(A1 は 5/6 以上)に正解したら、そのレベルはできている。"""
    scores: Dict[str, List[int]] = {lv: [0, 0] for lv in ("A1", "A2", "B1")}
    weak: List[str] = []
    for qid, choice in answers.items():
        lid, _, idx = str(qid).partition(":")
        lesson = lesson_by_id(lid)
        if not lesson or not idx.isdigit() or int(idx) >= len(lesson["drills"]):
            continue
        d = lesson["drills"][int(idx)]
        if d["type"] != "choice" or lesson["level"] not in scores:
            continue
        ok = choice == d["answer"]
        scores[lesson["level"]][0] += int(ok)
        scores[lesson["level"]][1] += 1
        if not ok and lid not in weak:
            weak.append(lid)
    need = {"A1": 5 / 6, "A2": 2 / 3, "B1": 2 / 3}
    level = "A1"
    for lv in ("A1", "A2", "B1"):
        right, total = scores[lv]
        if total and right / total >= need[lv] - 1e-9:
            level = lv
        else:
            break
    right = sum(s[0] for s in scores.values())
    total = sum(s[1] for s in scores.values())
    if level == "B1" and total and right == total:
        level = "B2"
    return {"level": level, "scores": {lv: {"right": s[0], "total": s[1]} for lv, s in scores.items()},
            "right": right, "total": total, "weak": weak}
