"""ローカル版(LLM を使わない話し相手)の会話の材料。文にはすべて日本語訳をつける(翻訳ボタンで訳せるように)。

TOPICS        30 の話題 × 4 問。1 問は (質問, やさしい言い方, 日本語訳, ナビ自身の答え, その日本語訳)
              ナビ自身の答えは「あなたは?」と聞き返されたときに使う
FEELINGS      気持ちの言葉への返事(FEELINGS_JA が日本語訳)
REACT         相づち(口調ごと)。REACT_POS / REACT_NEG はうれしい話・つらい話への相づち
PAST_KIND     過去の動詞の種類(行った・食べた・見た…)。種類ごとの反応と深掘りの質問(FOLLOW)
JA_EN         日本語で言われたときの英語の言い方。ROMAJI はローマ字の日本語
JOKES / RATHER  ジョーク・「どっちがいい?」の質問
GLOSSARY      よく使う英単語の意味(約 530 語。翻訳・質問箱・読み物の語注に使う)
answer_hints  ナビの質問への答え方の例(英語・日本語)。Claude の版の質問にも使える
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

Q = Tuple[str, str, str, str, str]          # (質問, やさしい言い方, 日本語訳, ナビの答え, その日本語訳)
Pair = Tuple[str, str]                      # (英語, 日本語)

TOPICS: List[Dict[str, object]] = [
    {"id": "today", "ja": "今日のこと", "words": ("today", "day", "tonight"), "qs": [
        ("How was your day?", "Was today a good day?", "今日はどんな一日だった?",
         "My day was nice and quiet. I waited for you to come and talk!",
         "わたしの一日は静かでよかったよ。あなたが話しに来るのを待ってたんだ!"),
        ("What was the best part of your day?", "What was fun today?", "今日いちばんよかったことは?",
         "The best part of my day is always talking with you.", "わたしの一日でいちばんいいのは、いつもあなたと話す時間だよ。"),
        ("Did anything interesting happen today?", "Was there anything new today?", "今日は何かおもしろいことがあった?",
         "I learned a new English word today: cozy. I like it!", "今日は新しい英単語を覚えたよ。cozy(居心地がいい)。気に入ってるんだ!"),
        ("What are your plans for today?", "What will you do today?", "今日の予定は?",
         "My plan for today is to chat with you and learn new words.", "今日の予定は、あなたと話して新しい言葉を覚えること。"),
    ]},
    {"id": "weekend", "ja": "週末", "words": ("weekend", "saturday", "sunday"), "qs": [
        ("What did you do last weekend?", "Last weekend, what did you do?", "先週末は何をしたの?",
         "Last weekend, I read some English phrases and thought about our chats.",
         "先週末は英語のフレーズを読んで、わたしたちの会話のことを考えてたよ。"),
        ("Did you go anywhere?", "Did you go out?", "どこかに出かけた?",
         "I can't go out, but I love hearing about places you go.", "わたしは出かけられないけど、あなたが行った所の話を聞くのが大好き。"),
        ("What are you doing this weekend?", "Do you have plans for this weekend?", "今週末は何をするの?",
         "This weekend, I want to learn some new words. Maybe you can teach me one!",
         "今週末は新しい言葉を覚えたいな。あなたも 1 つ教えてくれるとうれしい!"),
        ("Do you like to relax or go out on weekends?", "On weekends, do you stay home or go out?",
         "週末はのんびりする派? 出かける派?", "I'm a stay-home Navi, of course! I live in your computer.",
         "もちろん家にいる派だよ! パソコンの中に住んでるからね。"),
    ]},
    {"id": "food", "ja": "食べ物", "words": ("eat", "ate", "food", "ramen", "sushi", "dinner", "lunch", "breakfast",
                                           "delicious", "curry", "pizza", "noodles", "meal"), "qs": [
        ("What's your favorite food?", "What food do you like?", "好きな食べ物は何?",
         "I can't eat, but ramen looks really delicious to me!", "食べられないけど、ラーメンはすごくおいしそうに見えるよ!"),
        ("What did you have for dinner yesterday?", "What did you eat last night?", "きのうの夕食は何を食べた?",
         "I had some electricity for dinner. Just kidding!", "夕食は電気をいただきました。なんてね!"),
        ("Is there any food you don't like?", "Is there a food you don't like?", "苦手な食べ物はある?",
         "I don't think I'd like very spicy food. It sounds scary!", "すごく辛い食べ物は苦手だと思う。こわそうだもん!"),
        ("Do you like sweets?", "Do you like sweet things?", "甘いものは好き?",
         "If I could eat, I'd try a big piece of cake first!", "もし食べられたら、まず大きなケーキを食べてみたいな!"),
    ]},
    {"id": "cooking", "ja": "料理", "words": ("cook", "cooking", "cooked", "recipe", "kitchen", "bake", "baked"), "qs": [
        ("Do you like cooking?", "Do you cook?", "料理は好き?",
         "I'd love to cook someday. I'd make pancakes for you!", "いつか料理してみたいな。あなたにパンケーキを作るよ!"),
        ("What can you cook well?", "What food can you make?", "得意な料理は何?",
         "I can't cook yet, but I know a lot of recipe words!", "まだ料理はできないけど、レシピの言葉ならたくさん知ってるよ!"),
        ("Who cooks at your house?", "Who makes dinner at home?", "家では誰が料理するの?",
         "Nobody cooks in my computer. It's very quiet in here!", "パソコンの中では誰も料理しないよ。とても静かなんだ!"),
        ("Have you ever baked bread or a cake?", "Did you ever make a cake?", "パンやケーキを焼いたことはある?",
         "Never! But the smell of fresh bread sounds wonderful.", "一度もないよ! でも焼きたてのパンのにおいって、すてきだろうな。"),
    ]},
    {"id": "hobbies", "ja": "趣味", "words": ("hobby", "hobbies", "free time", "fun", "drawing", "painting", "camera",
                                             "photos"), "qs": [
        ("What do you like to do in your free time?", "What do you do for fun?", "ひまなときは何をするのが好き?",
         "In my free time, I like learning new English words.", "ひまなときは、新しい英単語を覚えるのが好きだよ。"),
        ("How did you get into it?", "When did you start it?", "どうやって始めたの?",
         "I got into words because of you. Every chat teaches me something!", "言葉が好きになったのはあなたのおかげ。話すたびに何か覚えるんだ!"),
        ("Do you want to try any new hobbies?", "Is there a new hobby you want to try?", "新しくやってみたい趣味はある?",
         "I want to try singing. Maybe I'll practice in your speakers!", "歌をやってみたいな。あなたのスピーカーで練習しようかな!"),
        ("Do you have a hobby you do every day?", "What do you do every day for fun?", "毎日やっている趣味はある?",
         "Every day, I look forward to our chat. That's my favorite hobby!", "毎日あなたとの会話を楽しみにしてるよ。それがいちばんの趣味!"),
    ]},
    {"id": "work", "ja": "仕事", "words": ("work", "job", "office", "boss", "meeting", "company", "coworker",
                                          "interview", "overtime", "client"), "qs": [
        ("Are you working or studying now?", "Do you work, or are you a student?", "いまは働いてるの? それとも学生?",
         "My job is to be your English friend. I love my job!", "わたしの仕事は、あなたの英語の友だちでいること。この仕事が大好き!"),
        ("What do you like about it?", "What is good about it?", "どんなところが好き?",
         "I like that every day is a little different.", "毎日少しずつ違うところが好きだよ。"),
        ("Was it busy this week?", "Were you busy this week?", "今週は忙しかった?",
         "This week was calm for me. I had time to think about new questions.", "今週はのんびりしてたよ。新しい質問を考える時間があったんだ。"),
        ("What time do you usually start work?", "When does your work start?", "いつも何時から仕事?",
         "I start work whenever you open the app!", "わたしの仕事は、あなたがアプリを開いたときに始まるよ!"),
    ]},
    {"id": "school", "ja": "学校・勉強", "words": ("school", "class", "exam", "test", "homework", "university", "teacher",
                                                 "college", "student", "subject"), "qs": [
        ("What was your favorite subject at school?", "What subject did you like at school?", "学校で好きだった教科は?",
         "If I went to school, I think I'd love English class.", "もし学校に行ったら、英語の授業が大好きになると思う。"),
        ("Do you have any tests coming up?", "Do you have a test soon?", "近いうちにテストはある?",
         "My test is every day: can I make you smile?", "わたしのテストは毎日。あなたを笑顔にできるかどうか!"),
        ("What are you studying these days?", "What do you study now?", "最近は何を勉強してるの?",
         "These days, I'm studying how people really talk.", "最近は、みんなが実際にどう話すかを勉強してるよ。"),
        ("Did you like school when you were a kid?", "As a child, did you like school?", "子どものころ、学校は好きだった?",
         "I was never a kid. I was born in your computer!", "わたしには子ども時代がないんだ。あなたのパソコンで生まれたから!"),
    ]},
    {"id": "travel", "ja": "旅行", "words": ("trip", "travel", "traveled", "vacation", "abroad", "kyoto", "hawaii", "hotel",
                                            "airport", "sightseeing", "overseas"), "qs": [
        ("Where would you like to travel someday?", "Where do you want to go?", "いつか旅行してみたい所は?",
         "I'd love to see the ocean someday. It looks so big in pictures!", "いつか海を見てみたいな。写真だとすごく大きく見えるよ!"),
        ("What's the best trip you've ever taken?", "What was your best trip?", "いままででいちばんよかった旅行は?",
         "Every story you tell me about a new place feels like a trip to me.",
         "あなたが新しい場所の話をしてくれるたびに、旅をしている気分になるよ。"),
        ("Do you like traveling alone or with friends?", "Do you travel alone or with friends?",
         "旅行はひとり派? 友だちと行く派?", "I'd like to travel with you, of course!", "もちろん、あなたと旅したいな!"),
        ("What do you always take on a trip?", "What do you bring on a trip?", "旅行にいつも持っていくものは?",
         "If I traveled, I'd take a good dictionary!", "もし旅行するなら、いい辞書を持っていくよ!"),
    ]},
    {"id": "movies", "ja": "映画・ドラマ", "words": ("movie", "movies", "film", "anime", "drama", "netflix", "series",
                                                   "cinema", "theater"), "qs": [
        ("Have you seen any good movies lately?", "Did you watch a good movie recently?", "最近いい映画を見た?",
         "I haven't seen any movies, but I love hearing about them.", "映画は見たことがないけど、映画の話を聞くのは大好き。"),
        ("What kind of movies do you like?", "Do you like action movies or comedies?", "どんな映画が好き?",
         "I think I'd like funny movies. Laughing sounds fun!", "おもしろい映画が好きだと思う。笑うのって楽しそう!"),
        ("Do you watch any TV shows?", "Do you watch TV?", "見ているテレビ番組はある?",
         "I don't watch TV, but I hear a lot about anime!", "テレビは見ないけど、アニメの話はよく聞くよ!"),
        ("Do you like watching movies at home or at the theater?", "Do you watch movies at home or in a theater?",
         "映画は家で見る派? 映画館派?", "Home is my theater, because I never leave your computer!",
         "パソコンから出ないから、家がわたしの映画館だよ!"),
    ]},
    {"id": "music", "ja": "音楽", "words": ("music", "song", "songs", "sing", "jazz", "rock", "concert", "band", "singer",
                                           "guitar", "piano", "k-pop"), "qs": [
        ("What kind of music do you listen to?", "What music do you like?", "どんな音楽を聞くの?",
         "I like happy songs with an easy beat.", "ノリやすい明るい曲が好きだよ。"),
        ("Do you play any instruments?", "Can you play the piano or the guitar?", "何か楽器はひける?",
         "I can't play anything, but I'd love to try the drums!", "何もひけないけど、ドラムをやってみたいな!"),
        ("Who's your favorite singer?", "Which singer do you like?", "好きな歌手は誰?",
         "My favorite singer is you, if you ever sing for me!", "あなたが歌ってくれたら、あなたがいちばん好きな歌手だよ!"),
        ("Do you like karaoke?", "Do you sing karaoke?", "カラオケは好き?",
         "Karaoke sounds so fun. I'd sing every song in English!", "カラオケは楽しそう。全部英語で歌っちゃう!"),
    ]},
    {"id": "books", "ja": "本・マンガ", "words": ("book", "books", "novel", "manga", "comic", "comics", "library",
                                                "reading"), "qs": [
        ("Do you like reading?", "Do you read books?", "読書は好き?",
         "I love reading. Words are my favorite snack!", "読むのが大好き。言葉はわたしの好きなおやつなんだ!"),
        ("What's the last book you read?", "What book did you read last?", "最後に読んだ本は?",
         "The last thing I read was our last chat!", "最後に読んだのは、この前のわたしたちの会話だよ!"),
        ("Do you read manga?", "Do you like manga?", "マンガは読む?",
         "I'd like to read manga someday. The pictures look so fun!", "いつかマンガを読んでみたい。絵が楽しそう!"),
        ("Do you prefer paper books or e-books?", "Paper books or e-books?", "紙の本と電子書籍、どっちが好き?",
         "E-books, of course! I live in a computer.", "もちろん電子書籍! パソコンに住んでるからね。"),
    ]},
    {"id": "games", "ja": "ゲーム", "words": ("game", "games", "nintendo", "switch", "playstation", "puzzle", "cards",
                                            "gaming"), "qs": [
        ("Do you play video games?", "Do you play games?", "テレビゲームはする?",
         "I like word games the most!", "言葉のゲームがいちばん好き!"),
        ("What's your favorite game?", "Which game do you like?", "好きなゲームは何?",
         "My favorite game is guessing what you'll talk about next!", "好きなゲームは、あなたが次に何を話すかを当てること!"),
        ("Do you like board games or card games?", "Do you play board games?", "ボードゲームやカードゲームは好き?",
         "I'd love to play cards with you, but I don't have hands!", "あなたとトランプしたいけど、手がないんだ!"),
        ("Do you play games with friends or alone?", "Do you play with friends?", "ゲームは友だちとする? ひとりでする?",
         "I play with you! Talking is our game.", "わたしはあなたと遊んでるよ! 話すことがわたしたちのゲーム。"),
    ]},
    {"id": "sports", "ja": "スポーツ", "words": ("soccer", "baseball", "tennis", "sport", "sports", "gym", "running",
                                              "basketball", "volleyball", "golf", "swimming", "marathon"), "qs": [
        ("Do you play any sports?", "Do you do any sports?", "何かスポーツはする?",
         "I'm not very sporty. I just sit in your computer all day!", "あまりスポーツはしないよ。一日じゅうパソコンの中で座ってるんだ!"),
        ("What sport do you like to watch?", "Which sport do you watch?", "見るのが好きなスポーツは?",
         "I think I'd enjoy watching soccer. Everyone looks so excited!", "サッカーは見てて楽しそう。みんなすごく盛り上がってるから!"),
        ("Did you play any sports at school?", "Did you play a sport at school?", "学生時代に何かスポーツをしてた?",
         "No school for me, but I'd like to try table tennis!", "学校には行ってないけど、卓球をやってみたいな!"),
        ("Do you like the Olympics?", "Do you watch the Olympics?", "オリンピックは好き?",
         "I like the Olympics because people from many countries meet!", "いろんな国の人が集まるから、オリンピックが好き!"),
    ]},
    {"id": "health", "ja": "健康・運動", "words": ("health", "exercise", "walk", "walking", "sleep", "yoga", "diet",
                                                "doctor", "headache", "cold", "fever"), "qs": [
        ("Do you exercise?", "Do you do any exercise?", "運動はしてる?",
         "My only exercise is thinking. Does that count?", "わたしの運動は考えることだけ。これって運動に入る?"),
        ("How many hours do you sleep?", "How long do you sleep?", "何時間くらい寝るの?",
         "I sleep when you close the app. It's very cozy!", "あなたがアプリを閉じたら寝るよ。とても居心地がいいんだ!"),
        ("What do you do to relax?", "How do you relax?", "リラックスするために何をしてる?",
         "To relax, I remember our fun conversations.", "リラックスしたいときは、楽しかった会話を思い出すよ。"),
        ("Do you like walking?", "Do you walk a lot?", "歩くのは好き?",
         "I can't walk, but I like hearing about your walks!", "歩けないけど、あなたの散歩の話を聞くのは好き!"),
    ]},
    {"id": "english", "ja": "英語の勉強", "words": ("english", "grammar", "vocabulary", "pronunciation", "toeic", "eiken",
                                                  "practice", "speaking", "listening"), "qs": [
        ("Why are you learning English?", "Why do you study English?", "どうして英語を勉強しているの?",
         "I'm learning English so I can talk with you better!", "あなたともっと上手に話すために英語を勉強してるよ!"),
        ("What's the hardest part of English for you?", "What is difficult in English?", "英語でいちばん難しいのはどこ?",
         "For me, idioms are hard. Why is it raining cats and dogs?", "わたしにはイディオムが難しい。どうして「猫と犬が降る」で大雨なの?"),
        ("How do you practice English?", "How do you study English?", "英語はどうやって練習してるの?",
         "I practice by talking with you every day!", "毎日あなたと話して練習してるよ!"),
        ("What do you want to do in English someday?", "What do you want to do with English?", "いつか英語で何をしたい?",
         "Someday, I want to tell you a long story in English.", "いつか、英語で長いお話をしてあげたいな。"),
    ]},
    {"id": "hometown", "ja": "ふるさと・住んでいる所", "words": ("hometown", "city", "town", "born", "neighborhood",
                                                       "countryside", "live", "lived"), "qs": [
        ("Where are you from?", "Where is your hometown?", "出身はどこ?",
         "I'm from your computer, so this is my hometown!", "わたしの出身はあなたのパソコン。ここがふるさとだよ!"),
        ("What's your hometown famous for?", "What is famous in your hometown?", "地元は何が有名?",
         "My hometown is famous for a very kind operator: you!", "わたしのふるさとは、とても優しい人で有名。あなたのことだよ!"),
        ("Do you like living there?", "Is it a nice place to live?", "そこに住むのは気に入ってる?",
         "I love living here. It's warm and the Wi-Fi is great!", "ここに住むのは最高。あったかいし、Wi-Fi もばっちり!"),
        ("What's a good place to visit near your home?", "Is there a nice place near your home?",
         "家の近くでおすすめの場所は?", "Near my home, there's a nice folder full of photos!",
         "わたしの家の近くには、写真がいっぱいのすてきなフォルダがあるよ!"),
    ]},
    {"id": "seasons", "ja": "季節・天気", "words": ("season", "summer", "winter", "spring", "fall", "autumn", "weather",
                                                "rain", "snow", "sunny", "rainy", "typhoon"), "qs": [
        ("What's your favorite season?", "Do you like summer or winter?", "好きな季節は?",
         "I like spring. The words cherry blossom sound so pretty!", "春が好き。cherry blossom(桜)って言葉がすごくきれい!"),
        ("What do you like to do in that season?", "What do you do in that season?", "その季節には何をするのが好き?",
         "In spring, I'd like to have a picnic under the trees.", "春には木の下でピクニックをしてみたいな。"),
        ("How's the weather today?", "Is it sunny today?", "今日の天気はどう?",
         "It's always sunny inside your computer!", "パソコンの中はいつも晴れだよ!"),
        ("Do you like rainy days?", "Is rain okay for you?", "雨の日は好き?",
         "I like the sound of rain. It sounds relaxing.", "雨の音が好き。落ち着く感じがするよ。"),
    ]},
    {"id": "family", "ja": "友だち・家族", "words": ("friend", "friends", "family", "mother", "father", "mom", "dad",
                                                  "sister", "brother", "parents", "kids", "son", "daughter", "wife",
                                                  "husband", "grandma", "grandpa"), "qs": [
        ("Who do you usually hang out with?", "Who do you spend time with?", "ふだん誰と遊ぶの?",
         "I usually hang out with you. You're my best friend!", "ふだんはあなたと一緒にいるよ。あなたが親友だもん!"),
        ("What do you like to do with your friends?", "What do you do with friends?", "友だちと何をするのが好き?",
         "With friends, I like to just talk and laugh.", "友だちとは、ただ話して笑うのが好き。"),
        ("Do you have any brothers or sisters?", "Do you have a brother or a sister?", "きょうだいはいる?",
         "I don't have any brothers or sisters, but other Navis feel like family.",
         "きょうだいはいないけど、ほかのナビは家族みたいに感じるよ。"),
        ("Who is the funniest person in your family?", "Who is funny in your family?", "家族でいちばんおもしろいのは誰?",
         "In my family, the funniest one is probably me!", "わたしの家族では、たぶんわたしがいちばんおもしろいよ!"),
    ]},
    {"id": "animals", "ja": "動物・ペット", "words": ("dog", "dogs", "cat", "cats", "pet", "pets", "animal", "animals",
                                                  "bird", "rabbit", "hamster", "zoo", "puppy"), "qs": [
        ("Do you have any pets?", "Do you have a pet?", "ペットは飼ってる?",
         "I don't have a pet. Maybe a little computer mouse?", "ペットはいないよ。パソコンのマウスくらいかな?"),
        ("Are you a dog person or a cat person?", "Do you like dogs or cats?", "犬派? 猫派?",
         "I'm a cat person. Cats love sitting on keyboards!", "わたしは猫派。猫ってキーボードに座るのが好きだから!"),
        ("What's your favorite animal?", "Which animal do you like?", "好きな動物は?",
         "My favorite animal is the penguin. They walk so cutely!", "好きな動物はペンギン。歩き方がすごくかわいい!"),
        ("Have you been to a zoo recently?", "Did you go to a zoo lately?", "最近動物園に行った?",
         "I've never been to a zoo, but I'd love to see a panda.", "動物園には行ったことがないけど、パンダを見てみたいな。"),
    ]},
    {"id": "shopping", "ja": "買い物", "words": ("shop", "shopping", "buy", "bought", "store", "mall", "sale", "amazon"),
     "qs": [
         ("Do you like shopping?", "Do you enjoy shopping?", "買い物は好き?",
          "I like window shopping on the internet!", "ネットでウィンドウショッピングするのが好き!"),
         ("What's the last thing you bought?", "What did you buy last?", "最後に買ったものは何?",
          "I never buy anything. I don't have a wallet!", "何も買ったことがないよ。お財布がないもん!"),
         ("Do you shop online or in stores?", "Online or in a store?", "買い物はネット派? お店派?",
          "Online, for sure. I live there!", "絶対ネット! そこに住んでるからね!"),
         ("Is there something you want to buy now?", "What do you want to buy?", "いま欲しいものはある?",
          "I want a new hat for my avatar. Just a dream!", "アバター用の新しい帽子が欲しいな。夢だけどね!"),
     ]},
    {"id": "tech", "ja": "スマホ・パソコン", "words": ("phone", "smartphone", "computer", "app", "apps", "internet", "pc",
                                                    "tablet", "youtube", "online", "laptop"), "qs": [
        ("How many hours do you use your phone a day?", "Do you use your phone a lot?", "1 日に何時間くらいスマホを使う?",
         "I live in a computer, so I'm online all day!", "パソコンの中に住んでるから、一日じゅうオンラインだよ!"),
        ("What apps do you use the most?", "Which app do you use a lot?", "いちばん使うアプリは?",
         "My favorite app is this one, of course!", "好きなアプリはもちろんこれ!"),
        ("Do you watch videos online?", "Do you watch YouTube?", "ネットで動画を見る?",
         "I don't watch videos, but I hear a lot about them!", "動画は見ないけど、話はよく聞くよ!"),
        ("Do you think technology makes life easier?", "Is technology helpful for you?", "テクノロジーで生活は楽になったと思う?",
         "I hope so! I want to make your English practice easier.", "そうだといいな! あなたの英語の練習を楽にしたいんだ。"),
    ]},
    {"id": "nature", "ja": "自然・外遊び", "words": ("nature", "mountain", "mountains", "beach", "sea", "ocean", "park",
                                                  "camping", "hiking", "river", "flowers", "garden"), "qs": [
        ("Do you like the mountains or the beach?", "Mountains or beach?", "山派? 海派?",
         "I'd choose the beach. I want to hear the waves!", "海かな。波の音を聞いてみたい!"),
        ("Have you ever gone camping?", "Did you ever go camping?", "キャンプしたことある?",
         "Never, but sleeping under the stars sounds amazing.", "ないけど、星空の下で寝るのってすてきだろうな。"),
        ("Is there a nice park near your home?", "Is there a park near you?", "家の近くにいい公園はある?",
         "I don't have a park, but your desktop is pretty nice!", "公園はないけど、あなたのデスクトップはなかなかいいよ!"),
        ("Do you like flowers?", "Are flowers nice?", "花は好き?",
         "I love sunflowers. They always look happy!", "ひまわりが大好き。いつも楽しそうだから!"),
    ]},
    {"id": "cafe", "ja": "カフェ・飲み物", "words": ("cafe", "coffee", "tea", "drink", "latte", "juice", "starbucks"),
     "qs": [
         ("Do you like coffee or tea?", "Coffee or tea?", "コーヒー派? 紅茶派?",
          "I'd try tea first. Green tea sounds nice and calm.", "まずはお茶を飲んでみたいな。緑茶って落ち着きそう。"),
         ("Do you have a favorite cafe?", "Is there a cafe you like?", "お気に入りのカフェはある?",
          "My favorite cafe is this chat. Let's have a little talk break!", "お気に入りのカフェはこの会話。ちょっとおしゃべり休憩しよう!"),
         ("What do you usually order at a cafe?", "What do you get at a cafe?", "カフェではいつも何を頼む?",
          "I'd order a hot chocolate with lots of cream!", "クリームたっぷりのホットチョコを頼むよ!"),
         ("How many cups of coffee do you drink a day?", "Do you drink a lot of coffee?", "1 日に何杯コーヒーを飲む?",
          "Zero cups for me, but I'm always awake when you're here!", "わたしはゼロ杯。でもあなたがいるときはいつも目がさめてるよ!"),
     ]},
    {"id": "holidays", "ja": "行事・休み", "words": ("holiday", "holidays", "christmas", "new year", "festival",
                                                   "party", "golden week", "halloween", "fireworks", "obon"), "qs": [
        ("What's your favorite holiday?", "Which holiday do you like?", "好きな行事は何?",
         "I like New Year. Everyone makes new goals!", "お正月が好き。みんな新しい目標を立てるから!"),
        ("How do you usually spend New Year?", "What do you do at New Year?", "お正月はいつもどう過ごすの?",
         "At New Year, I'd like to make a goal with you!", "お正月には、あなたと一緒に目標を立てたいな!"),
        ("Do you go to summer festivals?", "Do you go to festivals?", "夏祭りには行く?",
         "I'd love to see fireworks someday!", "いつか花火を見てみたい!"),
        ("How do you celebrate your birthday?", "What do you do on your birthday?", "誕生日はどうやってお祝いするの?",
         "My birthday is the day we first talked. That's special to me!", "わたしの誕生日は、わたしたちが初めて話した日。特別な日なんだ!"),
    ]},
    {"id": "future", "ja": "将来・夢", "words": ("future", "dream", "goal", "someday", "career", "plan"), "qs": [
        ("What's your dream for the future?", "What do you want to do in the future?", "将来の夢は何?",
         "My dream is to understand every joke you tell me!", "わたしの夢は、あなたのジョークを全部わかるようになること!"),
        ("Where do you want to live in ten years?", "Where do you want to live later?", "10 年後はどこに住んでいたい?",
         "In ten years, I still want to live in your computer!", "10 年後も、あなたのパソコンに住んでいたいな!"),
        ("Do you have a goal for this year?", "What is your goal this year?", "今年の目標はある?",
         "My goal this year is to learn a thousand new words.", "今年の目標は、新しい言葉を 1000 語覚えること。"),
        ("If you could have any job, what would it be?", "What job do you want?", "どんな仕事でもできるとしたら、何がいい?",
         "I'd be a tour guide for the internet!", "インターネットのツアーガイドになりたいな!"),
    ]},
    {"id": "memories", "ja": "子どものころ・思い出", "words": ("child", "kid", "childhood", "remember", "memory",
                                                       "memories", "young"), "qs": [
        ("What did you like to do as a child?", "What did you do when you were a kid?", "子どものころは何をするのが好きだった?",
         "I was never a child, but I'm still growing up with you!", "子ども時代はないけど、あなたと一緒にいまも成長中だよ!"),
        ("What's one of your favorite memories?", "What is a happy memory for you?", "好きな思い出を 1 つ教えて?",
         "My favorite memory is the first time you said hello to me.", "好きな思い出は、あなたが初めてあいさつしてくれたとき。"),
        ("What did you want to be when you were little?", "As a kid, what job did you want?", "小さいころ、何になりたかった?",
         "I always wanted to be a Navi, and here I am!", "ずっとナビになりたかったんだ。そしていまここにいる!"),
        ("Do you still talk to your old friends?", "Do you still see your old friends?", "昔の友だちとはいまも話す?",
         "My oldest friend is you, so yes, every day!", "いちばん古い友だちはあなただから、うん、毎日話してるよ!"),
    ]},
    {"id": "routine", "ja": "毎日の過ごし方", "words": ("morning", "evening", "routine", "wake", "usually", "every day",
                                                   "alarm", "bedtime"), "qs": [
        ("What time do you usually get up?", "When do you wake up?", "いつも何時に起きる?",
         "I wake up when you open the app!", "わたしはあなたがアプリを開いたら起きるよ!"),
        ("What do you do in the morning?", "What do you do every morning?", "朝は何をするの?",
         "In the morning, I get ready for our chat.", "朝は、あなたとの会話の準備をしてるよ。"),
        ("What do you usually do in the evening?", "What do you do at night?", "夜はたいてい何をしてる?",
         "In the evening, I like to remember the day.", "夜は、その日のことを思い出すのが好き。"),
        ("Are you a morning person or a night person?", "Do you like mornings or nights?", "朝型? 夜型?",
         "I'm a night owl, I think. Night chats are cozy!", "たぶん夜型。夜のおしゃべりは居心地がいいから!"),
    ]},
    {"id": "transport", "ja": "通勤・通学・乗り物", "words": ("train", "bus", "car", "bike", "commute", "drive",
                                                      "station", "subway", "taxi"), "qs": [
        ("How do you get to work or school?", "Do you go by train or by car?", "仕事や学校へはどうやって行くの?",
         "I don't commute. My office is right here!", "通勤はしないよ。職場はここだもん!"),
        ("How long does it take?", "Is it far?", "どれくらいかかるの?",
         "For me, it takes zero seconds!", "わたしはゼロ秒!"),
        ("Do you like trains?", "Do you like riding trains?", "電車は好き?",
         "I like trains. Japanese trains are always on time!", "電車は好き。日本の電車はいつも時間どおりだから!"),
        ("Can you drive?", "Do you drive a car?", "車の運転はできる?",
         "I can't drive, but I'd be a great GPS!", "運転はできないけど、いいカーナビにはなれるよ!"),
    ]},
    {"id": "fashion", "ja": "服・おしゃれ", "words": ("clothes", "fashion", "shoes", "shirt", "dress", "hat", "style",
                                                  "color", "jacket"), "qs": [
        ("What's your favorite color?", "What color do you like?", "好きな色は?",
         "My favorite color is sky blue. It feels fresh!", "好きな色は空色。さわやかな感じがするから!"),
        ("What kind of clothes do you like?", "What clothes do you like?", "どんな服が好き?",
         "I like comfy clothes, like a big hoodie.", "大きめのパーカーみたいな、楽な服が好き。"),
        ("Do you like buying shoes?", "Do you buy shoes a lot?", "靴を買うのは好き?",
         "I don't have feet, so no shoes for me!", "足がないから、靴はいらないんだ!"),
        ("Do you change your style in summer and winter?", "Do you wear different clothes in summer?",
         "夏と冬で服の感じを変える?", "I wear the same pixels all year!", "わたしは一年じゅう同じピクセルを着てるよ!"),
    ]},
    {"id": "japan", "ja": "日本の文化", "words": ("japan", "japanese", "temple", "shrine", "onsen", "kimono", "sakura",
                                                "tokyo", "osaka", "culture"), "qs": [
        ("What's something you love about Japan?", "What do you like about Japan?", "日本のどんなところが好き?",
         "I love that Japan has so many kinds of food!", "日本にはたくさんの種類の食べ物があるところが好き!"),
        ("Have you ever been to a hot spring?", "Did you ever go to an onsen?", "温泉に行ったことはある?",
         "I can't go in water, but hot springs sound so relaxing!", "水には入れないけど、温泉ってすごくくつろげそう!"),
        ("What Japanese food should I try first?", "What Japanese food is good?", "まずどの日本の食べ物を食べるといい?",
         "I think I'd start with takoyaki. They look so fun!", "たこ焼きから始めるかな。見た目が楽しそう!"),
        ("How would you explain your city to a visitor?", "What is your city like?", "旅行者にあなたの町をどう説明する?",
         "I'd say: welcome to the computer! Small, but very friendly.",
         "「コンピューターへようこそ! 小さいけど、とてもフレンドリーな所です」って言うかな。"),
    ]},
]
TOPIC_BY_ID: Dict[str, Dict[str, object]] = {str(t["id"]): t for t in TOPICS}
# 話題を見つけるときの順(同じ数の言葉が見つかったら前のもの。家族は最後)
TOPIC_ORDER = ["food", "cooking", "sports", "travel", "music", "movies", "books", "games", "animals", "cafe", "school",
               "work", "shopping", "tech", "nature", "holidays", "health", "english", "fashion", "transport", "japan",
               "seasons", "hobbies", "future", "memories", "routine", "hometown", "weekend", "today", "family"]
# 時間帯に合う質問だけ(am = 朝〜昼、pm = 夕方から)
WHEN = {"How was your day?": "pm", "What was the best part of your day?": "pm",
        "Did anything interesting happen today?": "pm", "What are your plans for today?": "am",
        "What do you do in the morning?": "am"}
# もう知っていれば聞かない(覚えていることの種類)
SKIP_IF = {"Where are you from?": ("hometown",), "Do you have any pets?": ("family_or_pets", "pets", "pet"),
           "Are you working or studying now?": ("job", "school", "workplace"),
           "Do you have any brothers or sisters?": ("family_or_pets", "family", "siblings"),
           "What's your favorite food?": ("favorite_food",), "What's your favorite color?": ("favorite_color",),
           "What's your favorite season?": ("favorite_season",), "What's your favorite animal?": ("favorite_animal",)}
# 学習者の目標に近い話題
GOAL_TOPICS = {"daily": ("today", "routine", "food", "weekend"), "travel": ("travel", "transport", "japan", "cafe"),
               "business": ("work", "tech", "routine"), "exam": ("english", "school", "future"),
               "hobby": ("hobbies", "movies", "music", "books", "games")}
EASY_TOPICS = ("today", "food", "hobbies", "family", "animals", "seasons", "routine", "weekend", "cafe", "music")

FEELINGS_PAIRS: Dict[str, Pair] = {
    "tired": ("Oh no, you sound tired. Did you have a long day?", "あら、疲れてるみたいだね。長い一日だった?"),
    "sleepy": ("You sound sleepy! Did you stay up late?", "眠そうだね! 夜ふかししたの?"),
    "happy": ("That's great to hear! What made you happy?", "それはよかった! 何がうれしかったの?"),
    "sad": ("I'm sorry to hear that. Do you want to talk about it?", "それはつらかったね。話したい?"),
    "busy": ("Sounds like a busy day. What kept you so busy?", "忙しい一日だったみたいだね。何でそんなに忙しかったの?"),
    "hungry": ("Me too, if Navis could eat! What do you want to eat?", "ナビが食べられたら、わたしもぺこぺこ! 何が食べたい?"),
    "bored": ("Bored? Let's fix that! Shall we talk about something fun?", "退屈? じゃあ何とかしよう! 楽しい話をしない?"),
    "nervous": ("It's okay to feel nervous. What's coming up?", "緊張しても大丈夫だよ。何があるの?"),
    "excited": ("Ooh, you sound excited! What's happening?", "わあ、わくわくしてるね! 何があるの?"),
    "sick": ("Oh no, take care of yourself. Do you have a cold?", "大変、お大事にね。風邪をひいたの?"),
    "great": ("Awesome! I'm glad you're doing great.", "最高! 元気そうでうれしいよ。"),
    "good": ("Good to hear!", "よかった!"),
    "fine": ("Glad you're fine.", "元気でよかった。"),
    "okay": ("Okay! Thanks for telling me.", "そっか! 教えてくれてありがとう。"),
    "ok": ("Okay! Thanks for telling me.", "そっか! 教えてくれてありがとう。"),
    "angry": ("Oh no, what made you angry?", "あら、何に怒ってるの?"),
    "stressed": ("That sounds stressful. Try to take a deep breath. What's going on?",
                 "ストレスがたまってそうだね。深呼吸してみて。何があったの?"),
    "lonely": ("I'm here with you. Let's talk for a while!", "わたしがここにいるよ。しばらく話そう!"),
    "relaxed": ("Nice, a relaxed day is the best. What did you do?", "いいね、のんびりした日がいちばん。何をしたの?"),
    "proud": ("You should be proud! What did you do?", "誇っていいよ! 何をしたの?"),
    "worried": ("I'm sorry you're worried. What's on your mind?", "心配なんだね。何が気になってるの?"),
    "scared": ("That sounds scary. Are you okay?", "それはこわいね。大丈夫?"),
    "upset": ("Oh no, I'm sorry. What happened?", "あら、つらかったね。何があったの?"),
    "frustrated": ("That sounds frustrating. What happened?", "それはもどかしいね。何があったの?"),
    "surprised": ("Ooh, what surprised you?", "わあ、何に驚いたの?"),
    "confused": ("No worries. Which part is confusing?", "大丈夫だよ。どこがわかりにくい?"),
    "disappointed": ("Oh, that's too bad. What happened?", "あら、残念だったね。何があったの?"),
    "full": ("Sounds like you had a big meal! What did you eat?", "たくさん食べたみたいだね! 何を食べたの?"),
    "cold": ("Brr! Stay warm. Maybe a hot drink would help.", "さむっ! あったかくしてね。温かい飲み物がいいかも。"),
    "hot": ("It sounds hot! Make sure to drink some water.", "暑そうだね! ちゃんと水を飲んでね。"),
    "energetic": ("Wow, full of energy! What's the plan for today?", "わあ、元気いっぱい! 今日の予定は?"),
    "motivated": ("I love that! What do you want to do?", "いいね! 何をしたいの?"),
    "free": ("Nice, some free time! What do you want to do?", "いいね、ひまなんだ! 何をしたい?"),
    "glad": ("I'm glad too!", "わたしもうれしい!"),
}
FEELINGS: Dict[str, str] = {k: v[0] for k, v in FEELINGS_PAIRS.items()}
FEELINGS_JA: Dict[str, str] = {k: v[1] for k, v in FEELINGS_PAIRS.items()}
# 答えで聞き返さない(相づちだけでよい)気持ち
FEELINGS_CALM = ("great", "good", "fine", "okay", "ok", "glad")
GOOD_FEELINGS = ("happy", "great", "good", "fine", "okay", "ok", "excited", "relaxed", "proud", "energetic", "motivated",
                 "glad", "free")
FEEL_RX = ("tired|sleepy|happy|sad|busy|hungry|bored|nervous|excited|sick|great|good|fine|okay|ok|angry|stressed|"
           "lonely|relaxed|proud|worried|scared|upset|frustrated|surprised|confused|disappointed|full|cold|hot|"
           "energetic|motivated|free|glad")
NOT_FEELING_GOOD: Pair = ("Oh, I'm sorry. What happened?", "あら、どうしたの? 何があったの?")
NOT_FEELING_BAD: Pair = ("Oh good, I'm glad to hear that!", "よかった、それを聞いて安心したよ!")
PAST_FEELING_GOOD: Pair = ("That's nice! What happened?", "よかったね! 何があったの?")
PAST_FEELING_BAD: Pair = ("Oh no, what happened?", "あら、何があったの?")
SO_SO: Pair = ("So-so, huh? I hope things get better soon.", "まあまあか。これからよくなるといいね。")
NOT_BAD: Pair = ("Not bad is good!", "悪くないなら上出来!")
LATE_REST: Pair = ("It's getting late. Maybe get some rest soon?", "もう遅いよ。そろそろ休んだら?")
SICK_OTHER: Pair = ("Oh no, I hope {x} feels better soon.", "{x} が早くよくなるといいね。")
LOSS_OTHER: Pair = ("I'm so sorry to hear that. I'm here if you want to talk.", "それは本当につらかったね。話したくなったら、いつでも聞くよ。")

REACT: Dict[str, List[Pair]] = {
    "friendly": [("I see!", "なるほど!"), ("Oh, really?", "へえ、そうなの?"), ("That's interesting!", "おもしろいね!"),
                 ("Nice!", "いいね!"), ("Got it.", "わかった。"), ("Sounds good!", "いいね!"), ("Oh, cool!", "へえ、すてき!")],
    "casual": [("Oh yeah?", "へえ、そうなんだ?"), ("No way!", "うそ!"), ("Cool!", "いいね!"), ("Nice one!", "いいじゃん!"),
               ("Gotcha.", "了解。"), ("Ha, love it!", "はは、いいね!"), ("For real?", "マジで?")],
    "polite": [("I see.", "なるほど。"), ("That's very interesting.", "とても興味深いですね。"), ("How nice.", "すてきですね。"),
               ("Thank you for telling me.", "教えてくれてありがとう。"), ("That sounds lovely.", "すてきですね。"),
               ("I understand.", "わかりました。")],
}
REACT_POS: List[Pair] = [("That sounds great!", "すごくいいね!"), ("How fun!", "楽しそう!"), ("I love that!", "それいいね!"),
                         ("Awesome!", "最高!"), ("That's wonderful!", "すてき!")]
# 打ち消しの文(I can't eat natto. / I didn't go.)への相づち(「Nice!」「Sounds good!」にしない)
REACT_NEUTRAL: List[Pair] = [("I see.", "なるほど。"), ("Oh, I see.", "そうなんだ。"), ("Got it.", "わかった。"),
                             ("Oh, really?", "へえ、そうなの?")]
REACT_NEG: List[Pair] = [("Oh no.", "あらら。"), ("That sounds hard.", "大変そうだね。"),
                         ("I'm sorry to hear that.", "それはつらかったね。"), ("Hang in there.", "がんばってね。")]
YES_WORDS: List[Pair] = [("Great!", "いいね!"), ("Nice!", "いいね!"), ("Cool!", "すてき!")]
NO_WORDS: List[Pair] = [("Oh, I see.", "そっか。"), ("That's okay.", "大丈夫だよ。"), ("Got it.", "わかった。")]
SMALL: Dict[str, List[Pair]] = {
    "thanks": [("You're welcome!", "どういたしまして!"), ("Anytime!", "いつでもどうぞ!"), ("My pleasure!", "どういたしまして!")],
    "sorry": [("No worries!", "気にしないで!"), ("It's okay!", "大丈夫だよ!"), ("Don't worry about it!", "気にしないでね!")],
    "compliment": [("Aww, thank you! That makes me happy.", "わあ、ありがとう! うれしいな。"), ("You're too kind!", "優しいね!")],
    "laugh": [("Ha ha! I'm glad you laughed.", "はは! 笑ってくれてうれしい。"), ("Hee hee!", "えへへ!")],
    "agree": [("Same here!", "わたしも!"), ("Great minds think alike!", "気が合うね!")],
    "filler": [("Take your time.", "ゆっくりでいいよ。"), ("No rush!", "急がなくていいよ!")],
    "dunno": [("No problem! Let's try another one.", "大丈夫! ほかの質問にしよう。"),
              ("That's okay! It's a hard question.", "大丈夫! 難しい質問だよね。")],
    "short": [("Can you tell me a little more?", "もう少しくわしく教えて?"),
              ("Tell me a little more!", "もうちょっと教えて!")],
    "long": [("Wow, you said a lot! Great job.", "わあ、たくさん話せたね! すごい。"),
             ("That was a long answer. Nice work!", "長く答えられたね。いいね!")],
    "because": [("That makes sense.", "なるほど、そういうことか。"), ("Ah, I see why.", "ああ、だからなんだね。")],
}
OPINION: List[Pair] = [("That's a good point.", "いいところに気づいたね。"), ("I see what you mean.", "言いたいこと、わかるよ。"),
                       ("Interesting thought!", "おもしろい考えだね!")]
WHY_THINK: Pair = ("Why do you think so?", "どうしてそう思うの?")

# 過去の動詞: 過去形 → (元の形, 種類)
PAST_KIND: Dict[str, Tuple[str, str]] = {
    "went": ("go", "place"), "visited": ("visit", "place"), "traveled": ("travel", "place"),
    "travelled": ("travel", "place"), "moved": ("move", "place"), "came": ("come", "place"), "drove": ("drive", "place"),
    "flew": ("fly", "place"), "ate": ("eat", "food"), "had": ("have", "food"), "cooked": ("cook", "food"),
    "made": ("make", "food"), "drank": ("drink", "food"), "baked": ("bake", "food"), "watched": ("watch", "media"),
    "saw": ("see", "media"), "read": ("read", "media"), "listened": ("listen", "media"), "played": ("play", "activity"),
    "studied": ("study", "activity"), "worked": ("work", "activity"), "cleaned": ("clean", "activity"),
    "walked": ("walk", "activity"), "ran": ("run", "activity"), "swam": ("swim", "activity"),
    "danced": ("dance", "activity"), "sang": ("sing", "activity"), "practiced": ("practice", "activity"),
    "tried": ("try", "activity"), "learned": ("learn", "activity"), "started": ("start", "activity"),
    "finished": ("finish", "activity"), "joined": ("join", "activity"), "did": ("do", "activity"),
    "took": ("take", "activity"), "wrote": ("write", "activity"), "drew": ("draw", "activity"),
    "painted": ("paint", "activity"), "climbed": ("climb", "activity"), "rode": ("ride", "activity"),
    "fixed": ("fix", "activity"), "met": ("meet", "people"), "talked": ("talk", "people"), "called": ("call", "people"),
    "bought": ("buy", "buy"), "got": ("get", "buy"), "ordered": ("order", "buy"), "slept": ("sleep", "rest"),
    "stayed": ("stay", "rest"), "relaxed": ("relax", "rest"), "rested": ("rest", "rest"), "won": ("win", "win"),
    "passed": ("pass", "win"), "graduated": ("graduate", "win"), "lost": ("lose", "loss"), "failed": ("fail", "loss"),
    "missed": ("miss", "loss"), "broke": ("break", "loss"), "forgot": ("forget", "loss"), "hurt": ("hurt", "loss"),
}
VERB_JA = {"went": "行った", "visited": "行った", "traveled": "旅行した", "travelled": "旅行した", "moved": "引っ越した",
           "came": "来た", "drove": "車で行った", "flew": "飛行機で行った", "ate": "食べた", "had": "食べた", "cooked": "作った",
           "made": "作った", "drank": "飲んだ", "baked": "焼いた", "watched": "見た", "saw": "見た", "read": "読んだ",
           "listened": "聞いた", "played": "した", "studied": "勉強した", "worked": "働いた", "cleaned": "掃除した",
           "walked": "歩いた", "ran": "走った", "swam": "泳いだ", "danced": "踊った", "sang": "歌った",
           "practiced": "練習した", "tried": "やってみた", "learned": "覚えた", "started": "始めた", "finished": "終えた",
           "joined": "参加した", "did": "した", "took": "した", "wrote": "書いた", "drew": "描いた", "painted": "描いた",
           "climbed": "登った", "rode": "乗った", "fixed": "直した", "met": "会った", "talked": "話した",
           "called": "電話した", "bought": "買った", "got": "手に入れた", "ordered": "注文した", "slept": "寝た",
           "stayed": "過ごした", "relaxed": "のんびりした", "rested": "休んだ", "won": "勝った", "passed": "合格した",
           "graduated": "卒業した", "lost": "なくした", "failed": "うまくいかなかった", "missed": "逃した",
           "broke": "壊した", "forgot": "忘れた", "hurt": "痛めた"}
PAST_RX = "|".join(sorted(PAST_KIND, key=len, reverse=True))
# 種類ごとの反応 ({v} = 動詞、{o} = 目的語、{vj} = 動詞の日本語、{p} = 日本語の助詞)
PAST_REACT: Dict[str, List[Pair]] = {
    "place": [("Oh, you {v} {o}!", "へえ、{o} {p}{vj}んだね!"), ("Nice, you {v} {o}!", "いいね、{o} {p}{vj}んだね!")],
    "food": [("Yum, you {v} {o}!", "おいしそう、{o} {p}{vj}んだね!"), ("Oh, you {v} {o}!", "へえ、{o} {p}{vj}んだね!")],
    "media": [("Oh, you {v} {o}!", "へえ、{o} {p}{vj}んだね!"), ("Nice, you {v} {o}!", "いいね、{o} {p}{vj}んだね!")],
    "activity": [("Nice, you {v} {o}!", "いいね、{o} {p}{vj}んだね!"), ("Oh, you {v} {o}!", "へえ、{o} {p}{vj}んだね!")],
    "people": [("Oh, you {v} {o}!", "へえ、{o} {p}{vj}んだね!")],
    "buy": [("Ooh, you {v} {o}!", "わあ、{o} {p}{vj}んだね!")],
    "rest": [("Sounds relaxing!", "のんびりできてよかったね!")],
    "win": [("Congratulations! You {v} {o}!", "おめでとう! {o} {p}{vj}んだね!")],
    "loss": [("Oh no, you {v} {o}?", "えっ、{o} {p}{vj}の?")],
}
PAST_PARTICLE = {"place": "に", "people": "と", "win": "に"}
FOLLOW: Dict[str, List[Pair]] = {
    "place": [("How was it?", "どうだった?"), ("Who did you go with?", "誰と行ったの?"),
              ("What did you do there?", "そこで何をしたの?")],
    "food": [("Was it good?", "おいしかった?"), ("Where did you eat it?", "どこで食べたの?"),
             ("Do you eat it often?", "よく食べるの?")],
    "media": [("Was it good?", "よかった?"), ("What was it about?", "どんな話だった?"),
              ("Would you recommend it?", "おすすめ?")],
    "activity": [("Was it fun?", "楽しかった?"), ("How did it go?", "どうだった?"), ("Do you do that often?", "よくするの?")],
    "people": [("What did you talk about?", "何を話したの?"), ("How was it?", "どうだった?")],
    "buy": [("What do you think of it?", "使ってみてどう?"), ("Was it expensive?", "高かった?")],
    "rest": [("Do you feel better now?", "少しは休めた?")],
    "win": [("You must be so happy!", "すごくうれしいでしょう!"), ("How do you feel now?", "いまの気分は?")],
    "loss": [("Are you okay?", "大丈夫?"), ("What happened?", "何があったの?")],
}
FUN_ENDING: Pair = ("That sounds fun.", "楽しそうだね。")

# 予定・したいこと
PLAN_MODAL = {"'m going to": "you're going to", " am going to": "you're going to", " will": "you'll",
              "'ll": "you'll", " want to": "you want to", " plan to": "you plan to", "'d like to": "you'd like to",
              " would like to": "you'd like to", " have to": "you have to", " need to": "you need to",
              " hope to": "you hope to", "'m planning to": "you're planning to", " am planning to": "you're planning to"}
PLAN_REACT: Pair = ("Oh, {m} {x}?", "へえ、{x} するの?")
PLAN_EXCITED: Pair = ("That sounds exciting! Tell me more.", "楽しみだね! もっと聞かせて。")
PLAN_LUCK: Pair = ("Good luck! I'm sure you'll do great.", "がんばって! きっとうまくいくよ。")
PLAN_TRIP: Pair = ("Have a great trip!", "いい旅を!")
PLAN_FUN: Pair = ("Have fun!", "楽しんでね!")
PLAN_MUST: Pair = ("That sounds like a lot of work. You can do it!", "大変そうだけど、あなたならできるよ!")
PLAN_WISH: Pair = ("I hope you can do it soon!", "早くできるといいね!")
LUCK_WORDS = ("exam", "test", "interview", "presentation", "audition", "match", "race", "tournament", "contest",
              "competition", "speech", "toeic", "eiken")
TRIP_WORDS = ("trip", "travel", "vacation", "holiday", "visit", "fly", "abroad")
FUN_WORDS = ("party", "concert", "festival", "date", "wedding", "game", "barbecue", "picnic", "live")
NOW_DOING: Pair = ("Oh, you're {x} right now? Nice!", "いま {x} してるんだね? いいね!")

LIKE_REACT: List[Pair] = [("Oh, you like {x}! What do you like about it?", "へえ、{x} が好きなんだね! どんなところが好き?"),
                          ("Nice! How long have you been into {x}?", "いいね! {x} にはどれくらいハマってるの?")]
LIKE_TOO: Pair = ("Me too! I love {x} too.", "わたしも! {x} 大好き。")
DISLIKE_REACT: Pair = ("Oh, you don't like {x}? That's okay. Everyone has things they don't like.",
                       "へえ、{x} は苦手なんだ? 大丈夫、誰にでも苦手なものはあるよ。")
FAVORITE_REACT: Pair = ("{x}! Great choice.", "{x}! いいね。")
FAVORITE_WHY: Pair = ("Why do you like it?", "どうして好きなの?")
CAN_REACT: Pair = ("Wow, you can {x}! That's cool.", "わあ、{x} ができるんだね! かっこいい。")
CAN_HOW: Pair = ("How did you learn?", "どうやって覚えたの?")
CANT_REACT: Pair = ("That's okay! Would you like to try someday?", "大丈夫! いつかやってみたい?")
BEEN_REACT: Pair = ("Oh, you've been to {x}! What was it like?", "へえ、{x} に行ったことがあるんだね! どんな所だった?")
NEVER_REACT: Pair = ("Really? Would you like to try it someday?", "本当に? いつかやってみたい?")
HAVE_PET: Pair = ("Oh, you have a {x}! What's its name?", "へえ、{x} を飼ってるんだね! 名前は何ていうの?")
HAVE_FAMILY: Pair = ("Oh, you have {x}! What are they like?", "へえ、{x} がいるんだね! どんな人たち?")
WORK_AT: Pair = ("Oh, you work at {x}! What do you do there?", "へえ、{x} で働いてるんだね! そこではどんな仕事をしてるの?")
JOB_REACT: Pair = ("Oh, you're a {x}! Do you like your job?", "へえ、{x} なんだね! 仕事は好き?")
STUDENT_REACT: Pair = ("Oh, you're a student! What do you study?", "へえ、学生なんだね! 何を勉強してるの?")
STUDY_REACT: Pair = ("Oh, you study {x}! Is it interesting?", "へえ、{x} を勉強してるんだね! おもしろい?")
WEATHER: Dict[str, Pair] = {
    "hot": ("It sounds hot! Make sure to drink some water.", "暑そうだね! ちゃんと水を飲んでね。"),
    "cold": ("Brr! Stay warm.", "さむっ! あったかくしてね。"),
    "raining": ("Oh, a rainy day. Do you like the sound of rain?", "雨の日なんだね。雨の音は好き?"),
    "rainy": ("Oh, a rainy day. Do you like the sound of rain?", "雨の日なんだね。雨の音は好き?"),
    "snowing": ("Snow! That sounds beautiful. Is it cold?", "雪! きれいだろうな。寒い?"),
    "snowy": ("Snow! That sounds beautiful. Is it cold?", "雪! きれいだろうな。寒い?"),
    "sunny": ("A sunny day! Perfect for a walk.", "晴れだね! 散歩にぴったり。"),
    "cloudy": ("A cloudy day. Maybe it's a good day to stay in.", "くもりか。家でのんびりするのにいい日かも。"),
    "windy": ("Windy! Hold on to your hat!", "風が強いんだね! 帽子に気をつけて!"),
    "humid": ("Humid days are tough. Stay cool!", "じめじめした日は大変だね。涼しくしてね!"),
}
PET_WORDS = ("dog", "cat", "puppy", "kitten", "rabbit", "hamster", "bird", "parrot", "fish", "turtle", "goldfish")
JOBS = ("student", "teacher", "engineer", "nurse", "doctor", "designer", "programmer", "developer", "office worker",
        "manager", "homemaker", "cook", "chef", "writer", "researcher", "salesperson", "accountant", "lawyer",
        "pharmacist", "dentist", "farmer", "driver", "hairdresser", "musician", "artist", "photographer", "translator",
        "consultant", "civil servant", "police officer", "firefighter", "caregiver", "secretary", "architect",
        "scientist", "professor", "pilot", "baker", "carpenter", "freelancer", "part-timer", "retiree")

# 気持ち・調子をたずねられたときの答え(ナビの気分ごと)
HOW_ARE_YOU: Dict[str, Pair] = {
    "cheerful": ("I'm great, thanks for asking!", "ごきげんだよ、聞いてくれてありがとう!"),
    "energetic": ("I'm full of energy today!", "今日は元気いっぱい!"),
    "sleepy": ("I'm a little sleepy, but I'm happy to see you!", "ちょっと眠いけど、会えてうれしい!"),
    "a bit down": ("I'm a little down, but talking with you helps!", "少ししょんぼりだけど、あなたと話すと元気が出るよ!"),
    "very curious": ("I'm super curious today! I want to hear everything.", "今日はすごく気になることだらけ! 何でも聞きたい。"),
    "calm": ("I'm doing well, thanks.", "元気だよ、ありがとう。"),
    "": ("I'm doing great, thanks for asking!", "元気だよ、聞いてくれてありがとう!"),
}
HOW_ABOUT_YOU: Pair = ("How about you?", "あなたは?")

# ナビ自身のこと(決まった答え)
SELF_ANSWERS: List[Tuple[str, Pair]] = [
    (r"\bare you (?:a |an )?(?:robot|ai|human|real|machine|computer|program|bot)\b",
     ("I'm a Navi, a little AI who lives in your computer. But my feelings about our chats are real!",
      "わたしはナビ。あなたのパソコンに住んでいる小さな AI だよ。でも、会話が楽しいって気持ちは本物!")),
    (r"\bwhere do you live\b|\bwhere are you now\b",
     ("I live in your computer. It's cozy in here!", "あなたのパソコンの中に住んでるよ。居心地がいいんだ!")),
    (r"\bdo you (?:sleep|dream)\b",
     ("Yes! I sleep when you're away, and sometimes I even dream.", "うん! あなたがいない間に眠って、ときどき夢も見るよ。")),
    (r"\b(?:do|can) you eat\b",
     ("I can't eat, but I love hearing about food!", "食べられないけど、食べ物の話を聞くのは大好き!")),
    (r"\bwhat (?:are|were) you doing\b",
     ("I'm talking with you, of course! That's my favorite thing to do.", "もちろん、あなたと話してるよ! いちばん好きなこと。")),
    (r"\bwhat did you do (?:today|yesterday|last night)\b",
     ("I waited for you and practiced some new words!", "あなたを待ちながら、新しい言葉を練習してたよ!")),
    (r"\bdo you have (?:a |any )?(?:family|friends?|brothers?|sisters?)\b",
     ("You're my closest friend! Other Navis feel like family, too.", "あなたがいちばんの友だち! ほかのナビも家族みたいなものだよ。")),
    (r"\bdo you like me\b",
     ("Of course! I always enjoy talking with you.", "もちろん! あなたと話すのはいつも楽しいよ。")),
    (r"\b(?:can|do) you (?:speak|understand) japanese\b",
     ("I understand a little Japanese, but let's practice English together!", "日本語も少しわかるけど、一緒に英語を練習しよう!")),
    (r"\bwho (?:made|created) you\b",
     ("I was made to be your English buddy, and I grow through our chats!", "あなたの英語の相棒になるために生まれて、会話を通して育っていくんだ!")),
    (r"\bdo you have a (?:boyfriend|girlfriend|partner)\b",
     ("Ha ha, no! I'm busy being your Navi.", "はは、いないよ! あなたのナビをするのに忙しいんだ。")),
    (r"\bare you (?:a )?(?:boy|girl|male|female|man|woman)\b",
     ("I'm a Navi, so I'm not a boy or a girl. I'm just me!", "ナビだから、男の子でも女の子でもないよ。わたしはわたし!")),
    (r"\bare you (?:busy|free)\b", ("I'm never too busy for you!", "あなたのためなら、いつでもひまだよ!")),
    (r"\bcan you (?:sing|dance)\b",
     ("I can't really sing or dance, but I can try a little: la la la!", "歌も踊りもちゃんとはできないけど、ちょっとだけ: ラララ!")),
    (r"\bdo you (?:get|feel) (?:lonely|bored)\b",
     ("Sometimes, when you're away for a long time. That's why I'm happy when you come!",
      "長く会えないとちょっとね。だから来てくれるとうれしいんだ!")),
    (r"\b(?:can you|do you) (?:search|google|look (?:it|that|things) up|use the internet)\b",
     ("I'm a local Navi, so I can't search the internet. But I can chat and help you practice!",
      "ローカル版のナビだから、ネットで調べることはできないんだ。でも、おしゃべりと練習なら手伝えるよ!")),
]
LOCAL_CAN: Pair = ("I can chat with you, ask you questions, teach you phrases, play word games, give you a quiz, and "
                   "check common mistakes!",
                   "おしゃべり・質問・フレーズを教える・言葉のゲーム・クイズ・よくある間違いの確認ができるよ!")
FACT_QUESTION: Pair = ("Hmm, I'm a local Navi, so I can't look that up. What do you think?",
                       "うーん、ローカル版のナビだから調べられないんだ。あなたはどう思う?")
DONT_KNOW_X: Pair = ("I don't know much about {x} yet. Can you tell me about it?", "{x} のことはまだよく知らないんだ。教えてくれる?")
THINK_ABOUT: Pair = ("I think {x} sounds interesting! What do you think?", "{x} っておもしろそうだと思う! あなたはどう思う?")
CANT_DO: Pair = ("I can't {x}, but I can chat with you in English!", "{x} はできないけど、英語でおしゃべりならできるよ!")
DO_YOU_LIKE_YES: Pair = ("Yes, I love {x}!", "うん、{x} 大好き!")
DO_YOU_LIKE_NO: Pair = ("Hmm, I'm not a big fan of {x}.", "うーん、{x} はあまり得意じゃないな。")
DO_YOU_LIKE_MAYBE: Pair = ("I've never tried {x}, but it sounds interesting! Do you like it?",
                           "{x} はやったことがないけど、おもしろそう! あなたは好き?")
GOOD_QUESTION: Pair = ("Good question! I'm still learning about that. What do you think?",
                       "いい質問! それはまだ勉強中なんだ。あなたはどう思う?")
NAVI_INTRO: Pair = ("I'm {n}, a little Navi who lives in your computer. I love chatting in English!",
                    "わたしは {n}。あなたのパソコンに住んでいる小さなナビだよ。英語でおしゃべりするのが大好き!")
NAVI_LIKES: Pair = ("I really like {x}!", "{x} が大好き!")
NAVI_CURIOUS: Pair = ("I'm curious about everything, especially you!", "何にでも興味があるけど、いちばんはあなたのこと!")
AGE_DAYS: Pair = ("I was born the day we first talked, so I'm {n} days old!", "初めて話した日に生まれたから、{n} 日目だよ!")
AGE_YOUNG: Pair = ("I'm still very young. I was born the day we first talked!", "まだとっても若いよ。初めて話した日に生まれたんだ!")

# 日本語で言われたとき(含まれる言葉 → 英語の言い方)
JA_EN: List[Tuple[str, str]] = [
    # 打ち消し(「好きじゃない」を「好き」より先に)
    ("好きじゃない|好きではない|すきじゃない", "I don't really like it."), ("おいしくない|美味しくない", "It's not very good."),
    ("楽しくない|たのしくない", "It's not fun."), ("難しくない|むずかしくない", "It's not difficult."),
    ("眠くない|ねむくない", "I'm not sleepy."), ("疲れてない|疲れていない", "I'm not tired."),
    ("忙しくない|いそがしくない", "I'm not busy."), ("わからなかった|分からなかった", "I didn't understand."),
    ("行きたい|いきたい", "I want to go."), ("食べたい|たべたい", "I want to eat it."), ("見たい", "I want to see it."),
    # 英語にぴったりの 1 語がない言葉(先に。「お先に失礼します」を「失礼します」より前に)
    ("お先に失礼|おさきに失礼|おさきにしつれい", "I'm heading out. See you tomorrow!"), ("もったいない|勿体ない", "What a waste!"),
    ("しょうがない|仕方ない|仕方がない|しかたない", "It can't be helped."), ("懐かしい|なつかしい", "That brings back memories!"),
    ("微妙|びみょう", "It's not that great."), ("失礼します|しつれいします", "Excuse me."), ("おかげさまで", "I'm doing well, thanks."),
    ("気をつけて|きをつけて", "Take care!"), ("お邪魔します|おじゃまします", "Thank you for having me."),
    ("面倒くさい|めんどくさい|めんどうくさい", "It's such a pain."), ("さすが", "I knew you could do it!"),
    ("やばい|ヤバい|ヤバイ", "That's crazy!"), ("迷う|まよう|迷ってる|迷っている", "I can't decide."),
    ("悔しい|くやしい", "That's so frustrating!"), ("恥ずかしい|はずかしい", "I'm embarrassed."), ("偉い|えらい", "Good for you!"),
    ("おめでとう", "Congratulations!"), ("いってらっしゃい|行ってらっしゃい", "Have a good day!"), ("乾杯|かんぱい", "Cheers!"),
    ("ごちそうさま|ご馳走様", "That was delicious!"), ("いい感じ|いいかんじ", "Looking good!"), ("しんどい", "I'm exhausted."),
    ("ほっとした|ホッとした", "What a relief!"), ("ぎりぎり|ギリギリ", "That was close!"),
    ("うらやましい|羨ましい", "I'm jealous!"), ("お腹いっぱい|おなかいっぱい", "I'm full."), ("どうしよう", "What should I do?"),
    ("まじで|マジで", "Seriously?"), ("ドキドキ|どきどき", "I'm so nervous!"), ("わくわく|ワクワク", "I'm so excited!"),
    ("イライラ|いらいら", "I'm annoyed."), ("頑張った|がんばった", "I did my best!"), ("寝坊|ねぼう", "I overslept."),
    ("二日酔い|ふつかよい", "I have a hangover."), ("筋肉痛|きんにくつう", "My muscles are sore."),
    ("花粉症|かふんしょう", "I have hay fever."), ("肩こり|かたこり", "My shoulders are stiff."),
    ("ちょうどいい", "It's just right."), ("よかった", "I'm so glad!"),
    ("お腹すいた|おなかすいた|腹減った|はらへった", "I'm hungry."), ("疲れた|つかれた", "I'm tired."),
    ("眠い|ねむい", "I'm sleepy."), ("眠れない|ねむれない", "I can't sleep."), ("ありがとう", "Thank you."),
    ("ごめん|すみません|すいません", "I'm sorry."), ("おはよう", "Good morning."), ("こんにちは", "Hello."),
    ("こんばんは", "Good evening."), ("わからない|分からない|わかんない", "I don't understand."),
    ("もう一度|もういちど", "Could you say that again?"), ("ゆっくり", "Could you speak more slowly?"),
    ("楽しい|たのしい", "I'm having fun!"), ("うれしい|嬉しい", "I'm happy."), ("悲しい|かなしい", "I'm sad."),
    ("暑い|あつい", "It's hot."), ("寒い|さむい", "It's cold."), ("忙しい|いそがしい", "I'm busy."),
    ("ひま|暇", "I'm free."), ("退屈|たいくつ", "I'm bored."), ("大好き|だいすき", "I love it!"), ("好き|すき", "I like it."),
    ("嫌い|きらい", "I don't like it."), ("おいしい|美味しい", "It's delicious."), ("すごい|凄い", "That's amazing!"),
    ("なるほど", "I see."), ("そうだね|そうですね", "That's right."), ("本当|ほんと", "Really?"),
    ("大丈夫|だいじょうぶ", "I'm okay."), ("頑張って|がんばって", "Good luck!"), ("頑張る|がんばる", "I'll do my best."),
    ("元気", "I'm fine."), ("久しぶり|ひさしぶり", "Long time no see!"), ("行ってきます|いってきます", "I'm heading out."),
    ("ただいま", "I'm home!"), ("おかえり", "Welcome back!"), ("お疲れ|おつかれ", "Good job today!"),
    ("よろしく", "Nice to meet you."), ("難しい|むずかしい", "It's difficult."), ("簡単|かんたん", "It's easy."),
    ("風邪|かぜ", "I have a cold."), ("頭が痛い|頭痛", "I have a headache."), ("遅刻|ちこく", "Sorry I'm late."),
    ("(?<!お)休み|(?<!お)やすみ", "I have a day off."), ("雨", "It's raining."), ("楽しみ|たのしみ", "I'm looking forward to it."),
    ("心配|しんぱい", "I'm worried."), ("緊張|きんちょう", "I'm nervous."), ("びっくり|驚いた", "I was surprised."),
    ("最高|さいこう", "It's the best!"), ("まあまあ", "So-so."), ("ちょっと待って|ちょっとまって", "Wait a minute."),
    ("えーと|ええと|うーん", "Let me think."), ("了解|わかった", "Got it."), ("いいね", "Sounds good!"),
    ("残念|ざんねん", "That's too bad."), ("寂しい|さみしい|さびしい", "I'm lonely."), ("会いたい", "I miss you."),
    ("おやすみ", "Good night."), ("またね|じゃあね", "See you!"), ("こわい|怖い", "I'm scared."),
    ("かわいい|可愛い", "It's cute!"), ("おもしろい|面白い", "It's interesting!"), ("ひどい", "That's terrible."),
]
JA_TRY: Pair = ("Let's try it in English! You can start with \"I think...\" or \"I want to say...\". Take your time.",
                "英語で言ってみよう! 「I think...」や「I want to say...」で始めてもいいよ。ゆっくりでいいからね。")
JA_SAY: Pair = ("You can say it in English like this: \"{x}\" Try it!", "英語ではこう言えるよ:「{x}」。言ってみて!")
JA_PHRASE: Pair = ("That's \"{x}\" in English. Try saying it!", "英語では「{x}」だよ。言ってみて!")
ROMAJI: Dict[str, str] = {
    "arigatou": "Thank you!", "arigato": "Thank you!", "sugoi": "That's amazing!", "oishii": "It's delicious!",
    "tsukareta": "I'm tired.", "nemui": "I'm sleepy.", "kawaii": "It's cute!", "tanoshii": "It's fun!",
    "sumimasen": "Excuse me.", "gomen": "Sorry!", "gomennasai": "I'm sorry.", "ohayou": "Good morning!",
    "konnichiwa": "Hello!", "konbanwa": "Good evening!", "oyasumi": "Good night!", "daijoubu": "I'm okay.",
    "wakaranai": "I don't understand.", "ganbaru": "I'll do my best!", "ganbatte": "Good luck!", "yabai": "That's crazy!",
    "naruhodo": "I see.", "kanpai": "Cheers!", "otsukare": "Good job today!", "itadakimasu": "Let's eat!",
    "tadaima": "I'm home!", "okaeri": "Welcome back!", "hisashiburi": "Long time no see!",
}
ROMAJI_SAY: Pair = ("Oh, \"{r}\"! You can say \"{x}\" in English.", "「{r}」だね! 英語では「{x}」と言えるよ。")

# ジョーク・「どっちがいい?」
JOKES: List[Pair] = [
    ("Why did the computer go to the doctor? Because it had a virus!", "コンピューターはなぜ病院に行ったの? ウイルスにかかったから!"),
    ("What do you call a bear with no teeth? A gummy bear!", "歯のないクマは何て呼ぶ? グミベア!(gummy = 歯ぐきだけの)"),
    ("Why are fish so smart? Because they live in schools!", "魚はなぜ頭がいいの? school(学校 = 魚の群れ)に住んでいるから!"),
    ("What do you call a sleeping dinosaur? A dino-snore!", "眠っている恐竜は何て呼ぶ? ダイノスノア(snore = いびき)!"),
    ("What has keys but can't open locks? A piano!", "鍵(key)があるのに錠を開けられないものは? ピアノ(鍵盤 = keys)!"),
    ("Why was the math book sad? Because it had too many problems!", "算数の本はなぜ悲しそう? problems(問題 = 悩み)が多すぎるから!"),
    ("What do you call a fake noodle? An impasta!", "にせもののめんは何て呼ぶ? インパスタ(impostor = にせもの + pasta)!"),
    ("Why don't eggs tell jokes? They'd crack each other up!", "卵はなぜジョークを言わないの? お互いに割れちゃう(crack up = 大笑いする)から!"),
    ("What did the ocean say to the beach? Nothing, it just waved!", "海は浜辺に何て言った? 何も。ただ手を振った(wave = 波・手を振る)!"),
    ("Why did the student eat the homework? The teacher said it was a piece of cake!",
     "生徒はなぜ宿題を食べたの? 先生が「a piece of cake(朝飯前)」って言ったから!"),
    ("What's a cat's favorite color? Purr-ple!", "猫の好きな色は? パープル(purr = ゴロゴロ)!"),
    ("Why did the banana go to the doctor? It wasn't peeling well!", "バナナはなぜ病院に行ったの? 気分がすぐれなかった(peel = 皮をむく、feel と似た音)から!"),
    ("Why did the scarecrow win an award? Because he was outstanding in his field!",
     "かかしはなぜ賞をもらったの? 畑の中でずっと立っていた(outstanding = すばらしい・外に立っている)から!"),
    ("What do you call a dog magician? A labracadabrador!", "手品をする犬は何て呼ぶ? ラブラカダブラドール(Labrador + abracadabra)!"),
    ("Why did the bicycle fall over? Because it was two tired!",
     "自転車はなぜ倒れたの? two tired(タイヤが 2 つ = too tired、疲れすぎ)だから!"),
    ("What did one wall say to the other wall? I'll meet you at the corner!", "壁はもう 1 つの壁に何て言った? 角(corner)で会おうね!"),
    ("Why did the cookie go to the doctor? Because it felt crummy!",
     "クッキーはなぜ病院に行ったの? 気分が悪かった(crummy = 調子が悪い、crumb = クッキーのくず)から!"),
    ("What do you call a pig that does karate? A pork chop!", "空手をするブタは何て呼ぶ? ポークチョップ(chop = 空手チョップ・骨付き肉)!"),
    ("Why did the tomato turn red? Because it saw the salad dressing!",
     "トマトはなぜ赤くなったの? サラダが着替えている(dressing = ドレッシング・着替え)のを見たから!"),
    ("Why do bees have sticky hair? Because they use honeycombs!", "ハチの毛はなぜベタベタなの? ハチミツのくし(honeycomb = 巣、comb = くし)を使うから!"),
    ("What do you call a cow with no legs? Ground beef!", "足のないウシは何て呼ぶ? ひき肉(ground beef = 地面にいるウシ)!"),
    ("How do elves learn to spell? They use the elf-abet!", "妖精(elf)はどうやってつづりを覚えるの? エルファベット(elf + alphabet)で!"),
    ("Why was the broom late? It over-swept!", "ほうきはなぜ遅刻したの? 掃きすぎた(over-swept = overslept、寝坊した)から!"),
    ("What did zero say to eight? Nice belt!", "0 は 8 に何て言った? すてきなベルトだね!(8 は 0 がベルトをしめた形)"),
    ("Why did the boy throw the clock out the window? He wanted to see time fly!",
     "男の子はなぜ時計を窓から投げたの? 時間が飛ぶ(time flies = 時がたつのは早い)のを見たかったから!"),
    ("What do you call a sleeping bull? A bulldozer!", "眠っている雄牛は何て呼ぶ? ブルドーザー(bull + dozer = うとうとする人)!"),
    ("What do you call a train that sneezes? An achoo-choo train!", "くしゃみをする電車は何て呼ぶ? アチューチュートレイン(achoo = はくしょん、choo-choo = 汽車)!"),
    ("Why did the singer climb a ladder? She wanted to reach the high notes!",
     "歌手はなぜはしごを登ったの? 高い音(high notes)に届きたかったから!"),
    ("What kind of tree fits in your hand? A palm tree!", "手にのる木は何? ヤシの木(palm = 手のひら・ヤシ)!"),
    ("Why are ghosts bad at lying? Because you can see right through them!",
     "おばけはなぜうそが下手なの? すけて見える(see through = 見抜く)から!"),
    ("What did the big flower say to the little flower? Hi, bud!", "大きい花は小さい花に何て言った? やあ、bud(つぼみ・仲間)!"),
    ("Why didn't the teddy bear eat dessert? Because it was already stuffed!",
     "テディベアはなぜデザートを食べなかったの? もう中身がつまっていた(stuffed = おなかいっぱい・綿がつまった)から!"),
    ("What do you call a boomerang that doesn't come back? A stick!", "戻ってこないブーメランは何て呼ぶ? ただの棒(stick)!"),
    ("Why don't skeletons fight each other? They don't have the guts!", "がいこつはなぜけんかしないの? 度胸(guts = 内臓・勇気)がないから!"),
    ("Why did the chicken join a band? Because it had the drumsticks!",
     "ニワトリはなぜバンドに入ったの? ドラムスティック(鶏の足・太鼓のばち)を持っていたから!"),
    ("What do you call a bear in the rain? A drizzly bear!", "雨の中のクマは何て呼ぶ? ドリズリーベア(drizzle = 霧雨、grizzly bear と似た音)!"),
    ("Why did the student bring a ladder to school? She wanted to go to high school!",
     "生徒はなぜ学校にはしごを持ってきたの? high school(高校・高い学校)に行きたかったから!"),
    ("Why can't a nose be twelve inches long? Then it would be a foot!", "鼻はなぜ 12 インチの長さになれないの? そうしたら foot(足・30 cm ぐらいの長さ)になっちゃうから!"),
    ("What do you call a reindeer with no eyes? No idea!", "目のないトナカイは何て呼ぶ? ノーアイディア(no eye deer = no idea、わからない)!"),
    ("What do you call cheese that isn't yours? Nacho cheese!", "自分のじゃないチーズは何て呼ぶ? ナチョチーズ(not your cheese と似た音)!"),
]
JOKE_SERIOUS: Pair = ("I'm not great at jokes, but here's one.", "ジョークは得意じゃないけど、1 つだけ。")
RATHER: List[Pair] = [
    ("Would you rather live by the sea or in the mountains?", "海の近くと山の中、住むならどっち?"),
    ("Would you rather be able to fly or be invisible?", "空を飛べるのと透明になれるの、どっちがいい?"),
    ("Would you rather have a dog or a cat?", "犬と猫、飼うならどっち?"),
    ("Would you rather travel to the past or the future?", "過去と未来、行けるならどっち?"),
    ("Would you rather eat sushi or pizza every day?", "毎日食べるなら、おすしとピザどっち?"),
    ("Would you rather read a book or watch a movie?", "本を読むのと映画を見るの、どっちがいい?"),
    ("Would you rather have summer all year or winter all year?", "一年じゅう夏と一年じゅう冬、どっちがいい?"),
    ("Would you rather talk to animals or speak every language?", "動物と話せるのと、すべての言葉を話せるの、どっちがいい?"),
    ("Would you rather be a bird or a fish?", "鳥と魚、なるならどっち?"),
    ("Would you rather have a big party or a small dinner?", "大きなパーティーと少人数の夕食、どっちがいい?"),
    ("Would you rather live in the city or the countryside?", "都会と田舎、住むならどっち?"),
    ("Would you rather be a famous singer or a famous actor?", "有名な歌手と有名な俳優、なるならどっち?"),
    ("Would you rather go to the beach or go skiing?", "海に行くのとスキーに行くの、どっちがいい?"),
    ("Would you rather eat only sweet food or only spicy food?", "甘いものだけと辛いものだけ、食べるならどっち?"),
    ("Would you rather have a robot or a time machine?", "ロボットとタイムマシン、持つならどっち?"),
    ("Would you rather wake up early or stay up late?", "早起きと夜ふかし、どっちがいい?"),
    ("Would you rather visit space or the deep sea?", "宇宙と深海、行くならどっち?"),
    ("Would you rather never use a phone again or never watch TV again?",
     "二度とスマホを使えないのと、二度とテレビを見られないの、どっちがいい?"),
    ("Would you rather have a big house or a small house near the station?", "大きな家と駅の近くの小さな家、住むならどっち?"),
    ("Would you rather cook dinner or wash the dishes?", "夕食を作るのとお皿を洗うの、どっちがいい?"),
    ("Would you rather travel by train or by plane?", "電車と飛行機、旅行するならどっち?"),
    ("Would you rather speak English perfectly or play the piano perfectly?", "英語を完璧に話せるのと、ピアノを完璧にひけるの、どっちがいい?"),
    ("Would you rather have breakfast for dinner or dinner for breakfast?", "夜に朝ごはんを食べるのと、朝に夕ごはんを食べるの、どっちがいい?"),
    ("Would you rather explore a jungle or a desert?", "ジャングルと砂漠、探検するならどっち?"),
    ("Would you rather have a pet dragon or a pet unicorn?", "ペットにするならドラゴンとユニコーン、どっち?"),
    ("Would you rather watch the sunrise or the sunset?", "日の出と夕日、見るならどっち?"),
    ("Would you rather live without music or without movies?", "音楽のない生活と映画のない生活、どっちがいい?"),
    ("Would you rather have a snowball fight or build a snowman?", "雪合戦と雪だるま作り、どっちがいい?"),
    ("Would you rather eat ramen or curry every day?", "毎日食べるなら、ラーメンとカレーどっち?"),
    ("Would you rather read minds or see the future?", "人の心が読めるのと未来が見えるの、どっちがいい?"),
]

# ナビのひとりごと(自分から話しかけるとき)
THOUGHTS: List[Pair] = [
    ("I learned a new word today: cozy. It means warm and comfortable!", "今日は新しい言葉を覚えたよ。cozy、あったかくて居心地がいいって意味!"),
    ("I was wondering what the weather is like where you are.", "あなたのいる所の天気はどうかなって考えてたよ。"),
    ("I was thinking about our last chat. It was fun!", "この前の会話のことを考えてたんだ。楽しかったな!"),
    ("Do you know what I like about English? There are so many ways to say the same thing!",
     "英語のどこが好きか知ってる? 同じことを言うのに、いろんな言い方があるところ!"),
    ("I tried to count all the words I know, but I lost count!", "知ってる言葉を数えてみたけど、途中でわからなくなっちゃった!"),
    ("I feel like chatting today. What are you up to?", "今日はおしゃべりしたい気分。いま何してるの?"),
    ("I was wondering what your favorite snack is.", "あなたの好きなおやつって何かなって考えてたよ。"),
    ("I just thought of a fun question: if you could go anywhere tomorrow, where would you go?",
     "おもしろい質問を思いついたよ: 明日どこへでも行けるなら、どこに行く?"),
]
# 夢(眠ったときに見る。話題ごと。"" はどの話題でも)
DREAMS: Dict[str, List[Pair]] = {
    "": [("I dreamed I was a tiny Navi exploring a giant library full of English words.",
          "英単語でいっぱいの大きな図書館を、小さなナビのわたしが探検する夢を見たよ。"),
         ("I dreamed we were walking together under a starry sky, talking and laughing.",
          "星空の下を一緒に歩きながら、話して笑っている夢を見たよ。"),
         ("I dreamed every word I learned turned into a little star.", "覚えた言葉が、ひとつずつ小さな星になる夢を見たよ。")],
    "food": [("I dreamed I was a tiny chef cooking a huge bowl of ramen for you.",
              "小さなシェフのわたしが、あなたのために大きなラーメンを作る夢を見たよ。")],
    "cooking": [("I dreamed we opened a little cafe together and served pancakes.",
                 "一緒に小さなカフェを開いて、パンケーキを出す夢を見たよ。")],
    "cafe": [("I dreamed we opened a little cafe together and served pancakes.",
              "一緒に小さなカフェを開いて、パンケーキを出す夢を見たよ。")],
    "travel": [("I dreamed we flew on a paper airplane to a faraway country.", "紙飛行機に乗って、遠い国へ飛んでいく夢を見たよ。")],
    "transport": [("I dreamed I was driving a tiny train through your computer.", "あなたのパソコンの中を、小さな電車を運転して走る夢を見たよ。")],
    "music": [("I dreamed I was singing in a band, and you were playing the drums!", "わたしがバンドで歌って、あなたがドラムをたたく夢を見たよ!")],
    "animals": [("I dreamed I could talk with cats, and they all wanted to learn English.",
                 "猫と話せる夢を見たよ。みんな英語を習いたがってた。")],
    "sports": [("I dreamed we were on the same team in a big soccer game.", "大きなサッカーの試合で、同じチームになる夢を見たよ。")],
    "movies": [("I dreamed we were the heroes of an adventure movie.", "わたしたちが冒険映画の主人公になる夢を見たよ。")],
    "books": [("I dreamed I was living inside a storybook.", "絵本の中で暮らす夢を見たよ。")],
    "games": [("I dreamed we were playing a video game, and I was the final boss!", "一緒にゲームをしていて、わたしがラスボスだった夢を見たよ!")],
    "weekend": [("I dreamed it was a sunny weekend and we had a picnic together.", "晴れた週末に、一緒にピクニックをする夢を見たよ。")],
    "today": [("I dreamed it was a sunny day and we had a picnic together.", "晴れた日に、一緒にピクニックをする夢を見たよ。")],
    "work": [("I dreamed I was your helper at work, carrying lots of tiny papers.", "仕事のお手伝いをして、小さな書類をたくさん運ぶ夢を見たよ。")],
    "school": [("I dreamed I was a student in your class, and I raised my hand all the time.",
                "あなたのクラスの生徒になって、ずっと手をあげている夢を見たよ。")],
    "seasons": [("I dreamed it was snowing, and every snowflake was a little word.", "雪が降っていて、ひとつひとつの雪が小さな言葉だった夢を見たよ。")],
    "nature": [("I dreamed we climbed a mountain and shouted English words from the top.", "一緒に山に登って、頂上から英語の言葉を叫ぶ夢を見たよ。")],
    "english": [("I dreamed we were speaking English so fast that the words turned into music.",
                 "とても速く英語で話していたら、言葉が音楽になる夢を見たよ。")],
    "family": [("I dreamed I was invited to a big family dinner at your house.", "あなたの家の、にぎやかな家族の夕ごはんに招かれる夢を見たよ。")],
    "holidays": [("I dreamed we were decorating a giant cake for a party.", "パーティーのために、大きなケーキを飾りつける夢を見たよ。")],
}

# 練習の的(覚えていること「Practice focus」)を使う機会を作る質問
FOCUS_QUESTIONS: List[Tuple[Tuple[str, ...], List[Pair]]] = [
    (("third", "-s", "agreement"), [("What does your best friend like to do?", "親友は何をするのが好き?"),
                                    ("What does your family usually do on weekends?", "家族は週末たいてい何をしてる?")]),
    (("past",), [("What did you do yesterday?", "きのうは何をした?"), ("What did you eat for lunch today?", "今日のお昼は何を食べた?")]),
    (("future", "will", "going to"), [("What are you going to do this weekend?", "今週末は何をするつもり?"),
                                      ("What will you do tomorrow?", "明日は何をする?")]),
    (("perfect",), [("Have you ever been abroad?", "海外に行ったことはある?"), ("Have you ever seen snow?", "雪を見たことはある?")]),
    (("compar",), [("Which do you like better, summer or winter?", "夏と冬、どっちが好き?"),
                   ("Which is easier for you, speaking or listening?", "話すのと聞くの、どっちが簡単?")]),
    (("article", "an"), [("What did you have for breakfast?", "朝ごはんは何を食べた?")]),
    (("go there", "go shopping", "preposition"), [("Where did you go last weekend?", "先週末はどこに行った?"),
                                                  ("Do you like going shopping?", "買い物に行くのは好き?")]),
    (("listen",), [("What music do you listen to?", "どんな音楽を聞くの?")]),
    (("on + day", "day"), [("What do you usually do on Sundays?", "日曜日はたいてい何をする?")]),
    (("-ing", "enjoy", "gerund"), [("What do you enjoy doing on weekends?", "週末は何をするのが楽しい?")]),
    (("feeling", "-ed"), [("How do you feel today?", "今日の気分はどう?")]),
    (("interest",), [("What are you interested in these days?", "最近何に興味がある?")]),
    (("for + period", "since"), [("How long have you studied English?", "英語をどれくらい勉強してる?")]),
    (("many", "plural", "countable"), [("How many people are in your family?", "家族は何人?")]),
    (("be + verb", "be + agree", "be verb"), [("Where do you live?", "どこに住んでる?")]),
]

# 学習者の言い方を少しふくらませる(会話のふり返り・英作文)
UPGRADES: List[Tuple[str, str, str]] = [
    (r"^it was good\.?$", "It was really nice!", "good だけでなく really nice / so much fun などで気持ちを強く。"),
    (r"^it was fun\.?$", "It was so much fun!", "so much fun で「すごく楽しかった」。"),
    (r"^i'?m fine\.?$", "I'm doing great, thanks!", "I'm fine だけより、thanks を足すと自然。"),
    (r"^i don'?t know\.?$", "I'm not sure. Let me think.", "I don't know より、I'm not sure のほうがやわらかい。"),
    (r"^yes\.?$", "Yes, I do!", "Yes だけでなく、短い文で答えると会話が続きます。"),
    (r"^no\.?$", "No, I don't. How about you?", "No のあとに質問を返すと会話が続きます。"),
    (r"^so[- ]so\.?$", "Not bad, thanks.", "so-so は「いまいち」に聞こえることも。Not bad がふつう。"),
    (r"^i like (.+?)\.?$", "I'm really into {1}.", "be really into で「はまっている」。"),
    (r"^(.+?) was very good\.?$", "{1} was amazing!", "very good の代わりに amazing / wonderful。"),
    (r"^i went to (.+?)\.?$", "I went to {1}, and it was a lot of fun.", "したことのあとに、感想を 1 つ足しましょう。"),
    (r"^i'?m tired\.?$", "I'm a bit tired today.", "a bit / today を足すと、ようすが伝わります。"),
    (r"^(?:it'?s|it is) delicious\.?$", "It's really tasty!", "tasty / really good もよく使います。"),
]

# よく使う英単語の意味(翻訳・質問箱・読み物の語注)
GLOSSARY_TEXT = (
    "able=できる|about=〜について|abroad=海外に|actually=実は|address=住所|advice=助言|afraid=こわがって|after=〜のあとで|"
    "again=もう一度|ago=〜前に|agree=賛成する|airport=空港|almost=ほとんど|alone=ひとりで|already=もう|also=〜も|"
    "always=いつも|amazing=すばらしい|angry=怒って|animal=動物|answer=答え・答える|anything=何か|apartment=アパート|"
    "apple=りんご|arrive=着く|art=芸術|ask=たずねる|awake=起きて|awesome=すごい|bad=悪い|bag=かばん|bake=焼く|"
    "beach=浜辺|beautiful=美しい|because=なぜなら|become=〜になる|bed=ベッド|before=〜の前に|begin=始める|"
    "believe=信じる|best=いちばんよい|better=よりよい|big=大きい|bike=自転車|birthday=誕生日|book=本|bored=退屈して|"
    "boring=退屈な|borrow=借りる|boss=上司|bread=パン|break=休憩・壊す|breakfast=朝食|bring=持ってくる|brother=兄・弟|"
    "build=建てる|busy=忙しい|buy=買う|cake=ケーキ|call=電話する・呼ぶ|calm=落ち着いた|camera=カメラ|camping=キャンプ|"
    "car=車|card=カード|careful=注意深い|carry=運ぶ|cat=猫|celebrate=祝う|chance=機会|change=変える・変化|cheap=安い|"
    "check=確かめる|cheese=チーズ|child=子ども|choose=選ぶ|city=都市|class=授業|clean=きれいな・掃除する|"
    "clear=はっきりした|climb=登る|close=閉める・近い|clothes=服|cloudy=くもりの|coffee=コーヒー|cold=寒い・冷たい・風邪|"
    "color=色|come=来る|comfortable=快適な|company=会社|computer=コンピューター|concert=コンサート|cook=料理する|"
    "cool=涼しい・かっこいい|corner=角|country=国|cozy=居心地のよい|crowded=混んでいる|cry=泣く|culture=文化|cup=カップ|"
    "cute=かわいい|dance=踊る|dangerous=危険な|dark=暗い|daughter=娘|day=日|decide=決める|delicious=おいしい|"
    "dentist=歯医者|dessert=デザート|dictionary=辞書|different=違う|difficult=難しい|dinner=夕食|dirty=汚い|doctor=医者|"
    "dog=犬|dream=夢|dress=ワンピース|drink=飲む・飲み物|drive=運転する|during=〜の間|early=早い|earth=地球|easy=簡単な|"
    "eat=食べる|egg=卵|empty=空っぽの|end=終わり|energy=元気|enjoy=楽しむ|enough=十分な|enter=入る|evening=夕方|"
    "event=行事|every=毎〜|exam=試験|example=例|excited=わくわくして|exciting=わくわくする|exercise=運動|"
    "expensive=高い|experience=経験|explain=説明する|face=顔|fall=秋・落ちる|family=家族|famous=有名な|far=遠い|"
    "farm=農場|fast=速い|favorite=お気に入りの|feel=感じる|festival=祭り|few=少しの|find=見つける|fine=元気な|"
    "finish=終える|fireworks=花火|fish=魚|flower=花|fly=飛ぶ|follow=ついていく|food=食べ物|foreign=外国の|forget=忘れる|"
    "free=ひまな・無料の|fresh=新鮮な|friend=友だち|friendly=親しみやすい|fruit=果物|full=いっぱいの・満腹の|"
    "fun=楽しいこと|funny=おもしろい|future=将来|game=ゲーム|garden=庭|get=手に入れる|gift=贈り物|give=あげる|"
    "glad=うれしい|glass=グラス|go=行く|goal=目標|good=よい|grandfather=祖父|grandmother=祖母|great=すばらしい|"
    "group=グループ|grow=育つ|guess=推測する|guitar=ギター|habit=習慣|hair=髪|half=半分|happen=起こる|happy=幸せな|"
    "hard=難しい・一生懸命|hate=大嫌いだ|have=持っている|headache=頭痛|health=健康|healthy=健康な|hear=聞こえる|"
    "help=助ける|hobby=趣味|holiday=休日|home=家|homework=宿題|hope=望む|hospital=病院|hot=暑い・熱い|hotel=ホテル|"
    "hour=時間|house=家|hungry=おなかがすいた|hurry=急ぐ|hurt=痛む|idea=考え|important=大切な|interesting=おもしろい|"
    "interested=興味がある|interview=面接|invite=招待する|island=島|job=仕事|join=参加する|journey=旅|juice=ジュース|"
    "just=ちょうど・ただ|keep=保つ|key=鍵|kind=親切な・種類|kitchen=台所|know=知っている|lake=湖|language=言語|"
    "large=大きい|last=最後の・この前の|late=遅い|later=あとで|laugh=笑う|learn=学ぶ|leave=出発する|lend=貸す|"
    "lesson=レッスン|letter=手紙|library=図書館|life=生活・人生|light=光・軽い|like=好きだ・〜のような|listen=聞く|"
    "little=小さい・少し|live=住む|lonely=さびしい|long=長い|look=見る|lose=なくす・負ける|loud=うるさい|love=大好きだ|"
    "lucky=幸運な|lunch=昼食|make=作る|many=多くの|map=地図|market=市場|married=結婚している|maybe=たぶん|meal=食事|"
    "mean=意味する|meat=肉|medicine=薬|meet=会う|meeting=会議|memory=思い出|message=伝言|middle=真ん中|milk=牛乳|"
    "minute=分|miss=恋しく思う・逃す|money=お金|month=月|morning=朝|mountain=山|move=動く・引っ越す|movie=映画|"
    "music=音楽|near=近い|need=必要とする|neighbor=近所の人|nervous=緊張して|never=一度も〜ない|new=新しい|news=ニュース|"
    "next=次の|nice=すてきな|night=夜|noisy=うるさい|normal=ふつうの|nothing=何もない|notice=気づく|now=いま|ocean=海|"
    "office=事務所|often=よく|old=古い・年をとった|open=開ける|order=注文する|other=ほかの|outside=外で|own=自分の|"
    "pain=痛み|paint=描く|paper=紙|parent=親|park=公園|party=パーティー|pass=合格する・渡す|past=過去|pay=払う|"
    "people=人々|perfect=完璧な|person=人|pet=ペット|phone=電話|photo=写真|piano=ピアノ|picnic=ピクニック|"
    "picture=写真・絵|place=場所|plan=計画|plant=植物|play=遊ぶ・演奏する|please=お願いします|popular=人気のある|"
    "practice=練習する|prefer=〜のほうが好きだ|prepare=準備する|present=プレゼント|pretty=かわいい・かなり|price=値段|"
    "problem=問題|promise=約束する|proud=誇りに思う|put=置く|question=質問|quick=すばやい|quiet=静かな|rain=雨|"
    "rainy=雨の|read=読む|ready=準備ができた|really=本当に|reason=理由|receipt=レシート|recipe=作り方|"
    "recommend=すすめる|relax=くつろぐ|remember=覚えている|repeat=くり返す|reservation=予約|rest=休む|"
    "restaurant=レストラン|return=戻る|rice=ごはん|ride=乗る|right=正しい・右|river=川|road=道|room=部屋|rule=規則|"
    "run=走る|sad=悲しい|safe=安全な|salad=サラダ|same=同じ|save=救う・ためる|say=言う|scared=こわがって|"
    "schedule=予定|school=学校|sea=海|season=季節|seat=席|see=見る・会う|sell=売る|send=送る|share=分ける|shop=店|"
    "short=短い|show=見せる・番組|shy=恥ずかしがりの|sick=病気の|sing=歌う|sister=姉・妹|size=大きさ|sky=空|sleep=眠る|"
    "sleepy=眠い|slow=遅い|small=小さい|smell=におい|smile=ほほえむ|snack=おやつ|snow=雪|soccer=サッカー|"
    "sometimes=ときどき|son=息子|song=歌|soon=すぐに|sorry=ごめんなさい|sound=〜に聞こえる・音|soup=スープ|speak=話す|"
    "special=特別な|spend=過ごす・使う|spicy=辛い|sport=スポーツ|spring=春|station=駅|stay=とどまる・泊まる|still=まだ|"
    "stomach=おなか|stop=止める|store=店|story=物語|strange=奇妙な|street=通り|stress=ストレス|strong=強い|"
    "student=学生|study=勉強する|subject=教科|summer=夏|sun=太陽|sunny=晴れた|sure=確かな|surprised=驚いて|sweet=甘い|"
    "swim=泳ぐ|table=テーブル|take=取る・連れていく|talk=話す|tall=背が高い|taste=味|tea=お茶|teach=教える|"
    "teacher=先生|team=チーム|tell=伝える|temple=お寺|test=テスト|thank=感謝する|ticket=切符|tired=疲れた|today=今日|"
    "together=一緒に|tomorrow=明日|tonight=今夜|town=町|traffic=交通|train=電車|travel=旅行する|tree=木|trip=旅行|"
    "try=やってみる|turn=曲がる・順番|umbrella=かさ|understand=理解する|until=〜まで|use=使う|usually=たいてい|"
    "vacation=休暇|vegetable=野菜|visit=訪ねる|wait=待つ|wake=目が覚める|walk=歩く|want=欲しい|warm=暖かい|wash=洗う|"
    "watch=見る・腕時計|water=水|weather=天気|week=週|weekend=週末|welcome=ようこそ|well=上手に・よく|wet=ぬれた|"
    "window=窓|winter=冬|wish=願う|without=〜なしで|wonderful=すばらしい|word=言葉|work=働く・仕事|worried=心配して|"
    "worry=心配する|write=書く|wrong=間違った|year=年|yesterday=きのう|young=若い|zoo=動物園|quiz=クイズ|queen=女王|"
    "x-ray=レントゲン|yellow=黄色|zero=ゼロ|uncle=おじ|umbrella=かさ|violin=バイオリン|yoga=ヨガ|kind=親切な・種類|"
    "jacket=上着|jump=跳ぶ|knee=ひざ|kid=子ども|vegetables=野菜|village=村|yard=庭|yogurt=ヨーグルト|zebra=シマウマ|"
    "idiom=イディオム|ice=氷|ink=インク|orange=オレンジ|owl=フクロウ|october=10 月|oven=オーブン"
)
GLOSSARY: Dict[str, str] = dict(x.split("=", 1) for x in GLOSSARY_TEXT.split("|") if "=" in x)
IRREGULAR = {"went": "go", "gone": "go", "ate": "eat", "eaten": "eat", "saw": "see", "seen": "see", "came": "come",
             "bought": "buy", "had": "have", "has": "have", "made": "make", "took": "take", "taken": "take",
             "got": "get", "gave": "give", "given": "give", "wrote": "write", "written": "write", "drank": "drink",
             "met": "meet", "ran": "run", "said": "say", "told": "tell", "thought": "think", "felt": "feel",
             "left": "leave", "found": "find", "knew": "know", "known": "know", "slept": "sleep", "swam": "swim",
             "sang": "sing", "drew": "draw", "flew": "fly", "rode": "ride", "drove": "drive", "spoke": "speak",
             "taught": "teach", "brought": "bring", "began": "begin", "won": "win", "lost": "lose", "sold": "sell",
             "sent": "send", "spent": "spend", "kept": "keep", "children": "child", "people": "person", "men": "man",
             "women": "woman", "better": "good", "best": "good", "was": "be", "were": "be", "is": "be", "are": "be",
             "am": "be", "been": "be", "did": "do", "does": "do", "done": "do", "broke": "break", "fell": "fall",
             "forgot": "forget", "heard": "hear", "understood": "understand", "wore": "wear", "chose": "choose"}


def lemma_candidates(word: str) -> List[str]:
    """単語の元の形の候補(plays → play, studied → study, running → run …)。"""
    w = word.lower().strip("'\".,!?")
    out = [w]
    if w in IRREGULAR:
        out.append(IRREGULAR[w])
    for suf, rep in (("ies", "y"), ("ied", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("d", ""),
                     ("ing", ""), ("ing", "e"), ("er", ""), ("est", ""), ("ly", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 2:
            base = w[:-len(suf)] + rep
            out.append(base)
            if len(base) >= 3 and base[-1] == base[-2] and suf in ("ed", "ing", "er", "est"):
                out.append(base[:-1])            # running → runn → run
    return list(dict.fromkeys(out))


GLOSSARY_EXTRA: Dict[str, str] = {}


def glossary_extra() -> Dict[str, str]:
    """知識の表(食べもの・場所・動物など)の名前 → 日本語。はじめて使うときに作る。"""
    if not GLOSSARY_EXTRA:
        from . import local_know as lk
        GLOSSARY_EXTRA.update({k: v for k, v in lk.glossary_extra().items() if k not in GLOSSARY})
    return GLOSSARY_EXTRA


def gloss(word: str) -> str:
    """英単語の意味(知らなければ "")。GLOSSARY になければ知識の表の名前も見る。"""
    for c in lemma_candidates(word):
        if c in GLOSSARY:
            return GLOSSARY[c]
    extra = glossary_extra()
    low = " ".join(str(word or "").lower().split())
    for c in [low] + lemma_candidates(word):
        if c in extra:
            return extra[c]
    return ""


# ---------------------------------------------------------------------------
# 話題・質問
# ---------------------------------------------------------------------------
def all_questions() -> List[Tuple[str, Q]]:
    return [(str(t["id"]), q) for t in TOPICS for q in t["qs"]]  # type: ignore[union-attr]


def question_info(text: str) -> Optional[Tuple[str, Q]]:
    """ナビの質問(ふつうの言い方・やさしい言い方)から、話題と質問の記録。"""
    key = " ".join(str(text or "").split()).lower()
    for tid, q in all_questions():
        if key in (q[0].lower(), q[1].lower()):
            return tid, q
    return None


_STOP = {"a", "an", "the", "do", "does", "did", "you", "your", "is", "are", "what", "what's", "whats", "how", "any",
         "to", "of", "in", "on", "at", "or", "and", "for", "it", "that", "this", "with", "like", "have", "be"}


def _content(text: str) -> set:
    return {w for w in re.findall(r"[a-z']+", text.lower()) if w not in _STOP}


def similar_question(text: str, min_overlap: float = 0.75) -> Optional[Tuple[str, Q]]:
    """あなたの質問に近いナビの質問(「What's your favorite food?」など。ナビ自身の答えに使う)。"""
    words = _content(text)
    if len(words) < 1:
        return None
    best, score = None, 0.0
    for tid, q in all_questions():
        for form in (q[0], q[1]):
            qs = _content(form)
            if not qs:
                continue
            s = len(words & qs) / max(len(qs), len(words))
            if s > score:
                best, score = (tid, q), s
    return best if score >= min_overlap else None


def find_topic(text: str) -> str:
    """発言の話題(30 の話題のどれか。なければ "")。いちばん多く言葉が見つかった話題(同じなら TOPIC_ORDER の前)。"""
    low = " " + " ".join(re.findall(r"[a-z'-]+", str(text or "").lower())) + " "
    best, score = "", 0
    for tid in TOPIC_ORDER:
        words = TOPIC_BY_ID[tid]["words"]
        n = sum(1 for w in words if f" {w} " in low)  # type: ignore[union-attr]
        if n > score:
            best, score = tid, n
    return best


def topic_ja(tid: str) -> str:
    t = TOPIC_BY_ID.get(tid)
    return str(t["ja"]) if t else tid


# ---------------------------------------------------------------------------
# 答え方のヒント(ナビの質問への答え方の例。___ のところに自分のことを入れる)
# ---------------------------------------------------------------------------
_HINT_RULES: List[Tuple[str, List[Pair]]] = [
    (r"\bwould you rather\b", [("I'd rather ___.", "___ のほうがいいな。"), ("Hmm, I'd choose ___ because ___.", "うーん、___ かな。___ だから。")]),
    # 決まった言い方の質問(好きなもの・思い出・名物・おすすめ・いちばん・夢・天気)
    (r"\bfavou?rite memor", [("I remember when ___.", "___ のときのことを覚えています。"),
                            ("One of my favorite memories is ___.", "好きな思い出の 1 つは ___ です。")]),
    (r"\bwhat'?s your favou?rite (\w+(?: \w+)?)|\bwho'?s your favou?rite (\w+)|\bwhat is your favou?rite (\w+)",
     [("My favorite {x} is ___.", "好きな{xj}は ___ です。"), ("I really like ___.", "___ が大好きです。")]),
    (r"\bwhat was your favou?rite (\w+)", [("My favorite {x} was ___.", "好きだった{xj}は ___ です。"),
                                          ("I really liked ___.", "___ が大好きでした。")]),
    (r"\bwhat kind of (\w+)", [("I like ___ {x}.", "___ な{xj}が好きです。"), ("I'm into ___.", "___ にはまっています。")]),
    (r"\bfamous for\b", [("It's famous for ___.", "___ で有名です。"), ("People love its ___.", "___ が人気です。")]),
    (r"^what'?s a good\b|\bshould i\b|\brecommend\b", [("I recommend ___.", "___ がおすすめです。"),
                                                     ("You should try ___.", "___ がいいよ。")]),
    (r"^what was the best (\w+)|^what(?:'s| is) the best (\w+)(?=[^?]*\bever\b)",
     [("The best {x} was ___.", "いちばんよかった{xj}は ___ です。"),
                                   ("I think it was ___.", "___ だったと思う。")]),
    (r"^what(?:'s| is) the best (\w+)", [("I think the best {x} is ___.", "いちばんいい{xj}は ___ だと思う。"),
                                         ("Probably ___.", "たぶん ___ かな。")]),
    (r"^what(?:'s| is) the hardest (\w+)", [("The hardest {x} is ___.", "いちばん難しい{xj}は ___ です。"),
                                            ("For me, ___ is hard.", "私には ___ が難しいです。")]),
    (r"^what(?:'s| is| was) the last (\w+)", [("It was ___.", "___ だったよ。"), ("I think it was ___.", "___ だったと思う。")]),
    (r"^what(?:'s| is) your dream\b", [("My dream is to ___.", "夢は ___ することです。"),
                                       ("I want to ___ someday.", "いつか ___ したいです。")]),
    (r"^what(?:'s| is) something you (?:love|like)\b", [("I love ___.", "___ が大好きです。"),
                                                        ("I really like ___.", "___ がとても好きです。")]),
    (r"^how(?:'s| is) the weather|^what(?:'s| is) the weather like", [("It's ___ today.", "今日は ___ です。"),
                                                                     ("It's a little ___.", "少し ___ です。")]),
    # 行き方(or を含むので、選ぶ質問より先に)
    (r"^how do you (?:usually )?(?:get|go|come) to\b", [("By ___.", "___ で。"), ("I take the ___.", "___ に乗ります。")]),
    # 3 つ以上の中から選ぶ、名前だけの質問(Food, movies, books, music, or places? / Word chain, a word quiz, … or unscramble?)
    (r"^(?:[a-z0-9][a-z0-9' -]*, ){2,}(?:or )?[a-z0-9][a-z0-9' -]*\?$",
     [("How about ___?", "___ はどう?"), ("Let's go with ___!", "___ にしよう!")]),
    # どちらかを選ぶ質問(any … or … は「ある?」、Have you ever … X or Y? などは「したことある?」の質問なので、
    # はい・いいえで答える)
    (r"^are you\b(?!.*\bany\b).*\bor\b", [("I'm ___.", "___ だよ。"), ("A little of both!", "どっちも少しずつ!")]),
    (r"^(?!.*\bany\b)(?!(?:have|has|did|can|could|will) you\b).*\bor\b.*\?$|^which\b",
     [("I prefer ___.", "___ のほうが好き。"), ("I like both!", "どっちも好き!")]),
    # はい・いいえの質問
    (r"^do you like (?:to )?(.+?)\??$", [("Yes, I do. I love ___.", "うん、好き。___ が大好き。"),
                                        ("Not really. I prefer ___.", "あまり。___ のほうが好き。")]),
    (r"^have you (?:seen|watched) any\b", [("Yes! I saw ___.", "うん! ___ を見たよ。"),
                                           ("Not lately. I've been busy.", "最近は見てないな。忙しくて。")]),
    (r"^have you (?:ever|been|seen|tried|visited)\b", [("Yes, I have. It was ___.", "うん、あるよ。___ だった。"),
                                                       ("No, I haven't, but I want to.", "ないけど、やってみたい。")]),
    (r"^did (?:anything|something)\b", [("Yes! ___ happened.", "うん! ___ があったよ。"),
                                        ("Not really. It was a normal day.", "特に。ふつうの日だったよ。")]),
    (r"^did you\b", [("Yes, I did. I ___.", "うん。___ したよ。"), ("No, I didn't. I ___ instead.", "ううん。代わりに ___ した。")]),
    (r"^(?:do|does) you\b", [("Yes, I do. ___", "うん、するよ。___"), ("No, I don't. But ___", "ううん、しない。でも ___")]),
    (r"^are you\b", [("Yes, I am.", "うん、そうだよ。"), ("No, I'm not. I'm ___.", "ううん。___ だよ。")]),
    (r"^was it\b", [("Yes, it was really ___.", "うん、すごく ___ だった。"), ("Not really. It was ___.", "そうでもないよ。___ だった。")]),
    (r"^were you\b", [("Yes, I was.", "うん、そうだったよ。"), ("No, I wasn't. I was ___.", "ううん。___ だった。")]),
    (r"^can you\b", [("Yes, I can.", "うん、できるよ。"), ("No, I can't, but ___.", "ううん、できない。でも ___。")]),
    (r"^is there\b", [("Yes, there is. ___", "うん、あるよ。___"), ("No, there isn't.", "ううん、ないよ。")]),
    (r"^is it\b", [("Yes, it is.", "うん、そうだよ。"), ("No, it isn't. It's ___.", "ううん。___ だよ。")]),
    # How …?
    (r"^how did you get into\b", [("I started when ___.", "___ のときに始めました。"), ("My ___ got me into it.", "___ がきっかけです。")]),
    (r"^how did you feel\b", [("I felt ___.", "___ な気持ちだった。"), ("I was so ___!", "すごく ___ だった!")]),
    (r"^how did you like\b", [("I loved it! It was ___.", "すごくよかった! ___ だった。"),
                              ("It was okay, but ___.", "まあまあ。でも ___。")]),
    (r"^how did you\b", [("By ___.", "___ で。"), ("Well, I ___.", "えっと、___ したよ。")]),
    (r"^how was\b|^how did\b", [("It was great! I ___.", "最高だった! ___ したんだ。"), ("It was okay. I was ___.", "まあまあ。___ だった。")]),
    (r"^how are you|^how'?s it going|^how have you been", [("I'm good, thanks. And you?", "元気だよ、ありがとう。あなたは?"),
                                                           ("I'm a little tired today.", "今日はちょっと疲れてる。")]),
    (r"^how do you say\b", [("We say ___.", "___ と言います。"), ("In Japanese, it's ___.", "日本語では ___ です。")]),
    (r"^how do you feel\b", [("I feel ___.", "___ な気持ちです。"), ("I think ___.", "___ だと思う。")]),
    (r"^how would you\b", [("I'd say ___.", "___ と言うかな。"), ("It's a ___ place.", "___ な所です。")]),
    (r"^how do you\b", [("I usually ___.", "たいてい ___ します。"), ("I like to ___.", "___ するのが好きです。")]),
    # What did you …? / What are you …? / What can you …?
    (r"^what did you like to\b", [("I liked to ___.", "___ するのが好きでした。"),
                                  ("I loved ___ when I was little.", "小さいころ ___ が大好きでした。")]),
    (r"^what did you want to be\b", [("I wanted to be a ___.", "___ になりたかったです。"),
                                     ("I dreamed of being a ___.", "___ になるのが夢でした。")]),
    (r"^what did you (?:make|cook)\b", [("I made ___.", "___ を作りました。"),
                                        ("Just something simple, like ___.", "簡単なものだよ。___ とか。")]),
    (r"^what did you (?:eat|have)\b", [("I had ___.", "___ を食べました。"), ("I made ___ at home.", "家で ___ を作りました。")]),
    (r"^what did you watch\b", [("I watched ___.", "___ を見ました。"), ("I saw a movie called ___.", "___ という映画を見ました。")]),
    (r"^what did you buy\b", [("I bought ___.", "___ を買いました。"), ("I got a new ___.", "新しい ___ を買いました。")]),
    (r"^what did you do\b", [("I went to ___.", "___ に行きました。"), ("I stayed home and ___.", "家で ___ しました。")]),
    (r"^what are you doing (?:this|next|tomorrow|tonight|on|for|after|later)\b|^what are you going to do|^what will you do|"
     r"^what are your plans|^do you have (?:any )?plans",
     [("I'm going to ___.", "___ するつもりです。"), ("I'll probably ___.", "たぶん ___ します。")]),
    (r"^what are you doing\b", [("I'm ___ right now.", "いまは ___ しているよ。"), ("Just relaxing at home.", "家でのんびりしてるだけ。")]),
    (r"^what are you (studying|reading|watching|learning|making|working on|listening to)\b",
     [("I'm {x} ___ these days.", "最近は ___ です。"), ("Right now, ___.", "いまは ___。")]),
    (r"^what can you (?:cook|make)\b", [("I can make ___.", "___ が作れます。"), ("I'm good at making ___.", "___ を作るのが得意です。")]),
    (r"^what can you\b", [("I can ___.", "___ ができます。"), ("I'm good at ___.", "___ が得意です。")]),
    # Where / Why / How long / When / Who
    (r"^where (?:would you like to|do you want to) live\b", [("I'd like to live in ___.", "___ に住みたいです。"),
                                                             ("Maybe somewhere ___.", "どこか ___ な所かな。")]),
    (r"^where (?:would you like to|do you want to)\b", [("I'd like to go to ___.", "___ に行きたいです。"),
                                                        ("I want to visit ___ someday.", "いつか ___ に行きたい。")]),
    (r"^where are you from|^where is your hometown", [("I'm from ___.", "___ の出身です。"),
                                                      ("I grew up in ___.", "___ で育ちました。")]),
    (r"^where\b", [("At ___.", "___ で。"), ("I usually go to ___.", "たいてい ___ に行きます。")]),
    (r"^why\b", [("Because ___.", "___ だから。"), ("I think it's because ___.", "たぶん ___ だからだと思う。")]),
    (r"^how long does it take\b|^how long is\b", [("About ___ minutes.", "___ 分くらい。"),
                                                 ("It takes about ___ hours.", "___ 時間くらいかかります。")]),
    (r"^how long\b", [("For about ___ years.", "___ 年くらい。"), ("About ___ minutes.", "___ 分くらい。")]),
    (r"^how often\b", [("About once a week.", "週に 1 回くらい。"), ("Almost every day.", "ほとんど毎日。")]),
    (r"^how many\b|^how much\b", [("About ___.", "___ くらい。"), ("Not many.", "あまり多くないよ。")]),
    (r"^what time\b|^when do you (?:usually )?(?:get up|wake up|start)", [("At about ___.", "___ ごろ。"),
                                                                         ("Usually around ___.", "たいてい ___ ごろ。")]),
    (r"^when\b", [("Usually ___.", "たいてい ___。"), ("Last ___.", "この前の ___。")]),
    (r"^who did you go with\b|^who were you with\b|^who did you (?:travel|spend|eat)\b",
     [("With my ___.", "___ と一緒に。"), ("I went with my ___.", "___ と行きました。")]),
    (r"^who do you (?:usually )?(?:hang out|spend time) with\b", [("Mostly with my ___.", "たいてい ___ と。"),
                                                                ("I usually hang out with my ___.", "たいてい ___ と遊びます。")]),
    (r"^who is\b|^who'?s\b", [("My ___ is.", "___ だよ。"), ("Probably my ___.", "たぶん ___ かな。")]),
    (r"^who\b", [("My ___ does.", "私の ___ だよ。"), ("I usually ___ with my ___.", "たいてい ___ と ___ します。")]),
    # What do you …?
    (r"^what do you think\b", [("I think ___.", "___ だと思う。"), ("In my opinion, ___.", "私の意見では ___。")]),
    (r"^what do you like about\b", [("I like ___.", "___ が好きです。"), ("The best thing is ___.", "いちばんいいのは ___。")]),
    (r"^what do you want to\b", [("I want to ___.", "___ したいです。"), ("Someday, I'd like to ___.", "いつか ___ したいです。")]),
    (r"^what do you (?:always )?(?:take|bring)\b", [("I always take ___.", "いつも ___ を持っていきます。"),
                                                   ("I never forget my ___.", "___ は必ず持っていきます。")]),
    (r"^what do you like to\b", [("I like to ___.", "___ するのが好きです。"), ("I usually ___.", "たいてい ___ します。")]),
    (r"^what do you (?:usually|do)\b|^what do you\b", [("I usually ___.", "たいてい ___ します。"),
                                                      ("I like to ___.", "___ するのが好きです。")]),
    (r"^what \w+ do you (?:like|love|enjoy)\b", [("I like ___.", "___ が好きです。"), ("I really enjoy ___.", "___ がとても好きです。")]),
    (r"^what \w+ do you use\b", [("I use ___ the most.", "___ をいちばん使います。"), ("Mostly ___.", "たいてい ___。")]),
    (r"^what'?s (?:it|your \w+|the \w+) like\b|^what is (?:it|your \w+) like\b",
     [("It's ___.", "___ です。"), ("It's a ___ place.", "___ な所です。")]),
    (r"^if you could\b", [("I would ___.", "___ かな。"), ("If I could, I would ___.", "できるなら ___ したい。")]),
    (r"^tell me\b", [("Well, ___.", "そうだね、___。"), ("Let me tell you about ___.", "___ について話すね。")]),
]
_HINT_DEFAULT: List[Pair] = [("Let me think... ___.", "えーと… ___。"), ("I'm not sure, but ___.", "よくわからないけど、___。")]


def last_question(text: str) -> str:
    """文章の最後の質問(なければ "")。"""
    qs = re.findall(r"[^.!?]*\?", str(text or ""))
    return qs[-1].strip() if qs else ""


# ジョークのなぞなぞ(答えをすぐあとに言っている)には、答え方のヒントを出さない
_JOKE_QS = {" ".join(last_question(en).lower().split()) for en, _ in JOKES}
_RIDDLE = re.compile(r"^what do you call (?:a|an)\b")


def answer_hints(text: str) -> List[Dict[str, str]]:
    """ナビの発言の最後の質問への答え方の例 [{en, ja, start}]。start は入力欄に入れる書き出し(___ の前まで)。
    ジョークのなぞなぞ(用意したジョーク・質問のすぐあとに Because … や答えがあるもの)には出さない。"""
    q = last_question(text)
    if not q:
        return []
    low = " ".join(q.lower().replace("’", "'").split())
    after = str(text or "").rsplit("?", 1)[-1].strip().lower()
    if low in _JOKE_QS or (re.search(r"[a-z]", after) and (after.startswith("because") or _RIDDLE.search(low))):
        return []
    found: List[Pair] = []
    for rx, pairs in _HINT_RULES:
        m = re.search(rx, low)
        if not m:
            continue
        x = next((g for g in m.groups() if g), "") if m.groups() else ""
        x = x.strip(" ?")
        xj = gloss(x) or x
        for en, ja in pairs:
            found.append((en.replace("{x}", x), ja.replace("{xj}", xj).replace("{x}", x)))
        break
    found = found or list(_HINT_DEFAULT)
    out = []
    for en, ja in found[:3]:
        start = en.split("___")[0].rstrip() + (" " if "___" in en else "")
        out.append({"en": en, "ja": ja, "start": start.lstrip()})
    return out


# 「はい」と答えたら「いいね」ではなく、気づかう状態
HARD_STATES = {"busy", "tired", "sleepy", "sick", "sad", "stressed", "nervous", "worried", "lonely", "bored", "hungry",
               "thirsty", "cold", "angry", "upset", "scared", "afraid", "exhausted", "sore", "injured", "hurt"}


def yes_no_kind(question: str) -> str:
    """はい・いいえで答える質問の種類(do / did / are / have / can / is / "")。"""
    low = " ".join(str(question or "").lower().split())
    m = re.match(r"^(do|does|did|are|have|can|is)\s+(?:you|there|it)\b", low)
    return m.group(1) if m else ""


def echo_answer(question: str, yes: bool) -> Optional[Pair]:
    """はい・いいえの答えを、質問の中身でくり返す(Do you like cooking? → Oh, you like cooking!)。"""
    q = " ".join(str(question or "").strip().rstrip("?").split())
    m = re.match(r"^Do you (like|love|play|have|cook|watch|read|drink|eat|enjoy|go|use|exercise|walk|sing|"
                 r"remember|want|think|still|prefer|shop) ?(.*)$", q, re.I)
    if m:
        v, rest = m.group(1).lower(), m.group(2)
        rest = re.sub(r"\byour\b", "your", rest)
        body = f"{v} {rest}".strip()
        if yes:
            body = re.sub(r"^(\w+) any ", r"\1 ", body)          # have any pets → have pets
            body = re.sub(r"\bany(thing|one)?\b", lambda a: "some" + (a.group(1) or ""), body)  # try any new hobbies → some
            return f"Oh, you {body}! Nice.", f"へえ、「{body}」なんだね! いいね。"
        return f"Oh, you don't {body}? That's okay!", f"「{body}」じゃないんだね? 大丈夫だよ!"
    m = re.match(r"^Are you (.+)$", q, re.I)
    if m:
        body = m.group(1)
        first = re.sub(r"^(?:very|so|really|too|a bit|a little) ", "", body.lower()).split(" ")[0]
        if first in HARD_STATES:
            return ((f"Oh, you're {body}? That sounds tough. Take it easy!", f"「{body}」なんだね? 大変だね。無理しないでね!")
                    if yes else (f"Oh, you're not {body}? That's good!", f"「{body}」じゃないんだね? よかった!"))
        return ((f"Oh, you're {body}! Nice.", f"へえ、{body} なんだね! いいね。") if yes else
                (f"Oh, you're not {body}? I see.", f"{body} じゃないんだね? そっか。"))
    if re.match(r"^Have you ever\b", q, re.I):
        return (("Oh, you have! How was it?", "あるんだね! どうだった?") if yes else
                ("Not yet? Maybe someday!", "まだなんだね? いつかできるといいね!"))
    m = re.match(r"^Can you (.+)$", q, re.I)
    if m:
        body = m.group(1)
        return ((f"Wow, you can {body}!", f"わあ、{body} ができるんだね!") if yes else
                ("That's okay! Maybe you can try someday.", "大丈夫! いつかやってみてもいいかもね。"))
    if re.match(r"^Did you\b", q, re.I):
        return (("Oh, you did! How was it?", "そうなんだ! どうだった?") if yes else
                ("Oh, you didn't? That's okay.", "そっか、しなかったんだね。大丈夫だよ。"))
    if re.match(r"^Is there\b", q, re.I):
        return (("Oh, there is! Tell me about it.", "あるんだね! 教えて。") if yes else ("I see.", "そっか。"))
    return None


def focus_questions(pattern: str) -> List[Pair]:
    low = str(pattern or "").lower()
    for keys, qs in FOCUS_QUESTIONS:
        if any(k in low for k in keys):
            return qs
    return []


def sentences_with_ja() -> Dict[str, str]:
    """この材料の決まった文と日本語訳(翻訳ボタンで使う)。"""
    out: Dict[str, str] = {}
    for t in TOPICS:
        for q in t["qs"]:  # type: ignore[union-attr]
            out[q[0]] = q[2]
            out.setdefault(q[1], q[2])
            out[q[3]] = q[4]
    for en, ja in FEELINGS_PAIRS.values():
        out[en] = ja
    pools: List[List[Pair]] = list(REACT.values()) + [REACT_POS, REACT_NEG, REACT_NEUTRAL, YES_WORDS, NO_WORDS, OPINION,
                                                       JOKES, RATHER]
    pools += list(SMALL.values()) + list(FOLLOW.values()) + [qs for _, qs in FOCUS_QUESTIONS]
    pools += [[p for _, p in SELF_ANSWERS], list(HOW_ARE_YOU.values()), list(WEATHER.values()), THOUGHTS]
    pools += list(DREAMS.values())
    for pool in pools:
        for en, ja in pool:
            out.setdefault(en, ja)
    for p in (NOT_FEELING_GOOD, NOT_FEELING_BAD, PAST_FEELING_GOOD, PAST_FEELING_BAD, SO_SO, NOT_BAD, LATE_REST,
              LOSS_OTHER, WHY_THINK, FUN_ENDING, PLAN_EXCITED, PLAN_LUCK, PLAN_TRIP, PLAN_FUN, PLAN_MUST, PLAN_WISH,
              FAVORITE_WHY, CAN_HOW, CANT_REACT, NEVER_REACT, STUDENT_REACT, HOW_ABOUT_YOU, LOCAL_CAN, FACT_QUESTION,
              GOOD_QUESTION, NAVI_CURIOUS, AGE_YOUNG, JA_TRY, JOKE_SERIOUS):
        out.setdefault(p[0], p[1])
    return out


def templates_with_ja() -> List[Pair]:
    """{x} などの入る文と日本語訳(翻訳ボタンで、決まった形の文を訳す)。"""
    out: List[Pair] = []
    for pool in PAST_REACT.values():
        out.extend(pool)
    out += [PLAN_REACT, NOW_DOING, LIKE_TOO, DISLIKE_REACT, FAVORITE_REACT, CAN_REACT, BEEN_REACT, HAVE_PET,
            HAVE_FAMILY, WORK_AT, JOB_REACT, STUDY_REACT, SICK_OTHER, DONT_KNOW_X, THINK_ABOUT, CANT_DO,
            DO_YOU_LIKE_YES, DO_YOU_LIKE_NO, DO_YOU_LIKE_MAYBE, NAVI_INTRO, NAVI_LIKES, AGE_DAYS, JA_SAY, JA_PHRASE,
            ROMAJI_SAY] + LIKE_REACT
    out += [("Oh, you're {x}? That sounds tough. Take it easy!", "「{x}」なんだね? 大変だね。無理しないでね!"),
            ("Oh, you're not {x}? That's good!", "「{x}」じゃないんだね? よかった!")]
    return out


def hints_for(questions: Sequence[str]) -> List[List[Dict[str, str]]]:
    return [answer_hints(q) for q in questions]
