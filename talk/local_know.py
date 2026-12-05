"""ローカル版(LLM を使わない話し相手)が「知っていること」。文にはすべて日本語訳をつける。

  食べ物・飲み物・場所(47 都道府県・町・世界の国と町)・季節・色・動物・スポーツ・楽器・趣味・音楽・映画・本・ゲーム・
  乗り物・一緒にいる人・理由・なりたい仕事 … 答えに出てきたら、ひとこと言える(lookup)
  季節の行事(EVENTS)・体調(SYMPTOMS)・困ったこと(TROUBLES)・よい知らせ(GOOD_NEWS)・うれしいこと(HAPPY)・ようすの言葉(ADJ)・
  家族や友だち(RELATION)・おすすめ(SUGGEST)

Claude ほど物知りではないが、学習者がよく話す話題には、具体的なひとことで返せるようにする。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

Pair = Tuple[str, str]
# (名前|別名, 日本語の名前, ひとこと(英語), ひとこと(日本語))
Item = Tuple[str, str, str, str]

FOODS: List[Item] = [
    ("sushi", "おすし", "Fresh sushi is the best!", "新鮮なおすしは最高だよね!"),
    ("ramen", "ラーメン", "A hot bowl of ramen is perfect on a cold day.", "寒い日の熱いラーメンは最高だよね。"),
    ("curry|curry rice|curry and rice", "カレー", "Curry is a classic. It smells so good!", "カレーは定番だよね。いいにおい!"),
    ("pizza", "ピザ", "Pizza is great to share with friends.", "ピザはみんなで分けるのにぴったりだね。"),
    ("natto", "納豆", "Natto is very healthy, but some people find it hard to eat!", "納豆はとても体にいいけど、苦手な人もいるよね!"),
    ("tempura", "天ぷら", "Crispy tempura is so good!", "サクサクの天ぷら、おいしいよね!"),
    ("udon", "うどん", "Thick, chewy udon is so comforting.", "太くてもちもちのうどんはほっとするね。"),
    ("soba", "そば", "Soba is light and healthy.", "そばはあっさりしていて体にいいね。"),
    ("okonomiyaki", "お好み焼き", "Okonomiyaki is fun to make at the table!", "お好み焼きは、テーブルで焼くのが楽しいよね!"),
    ("takoyaki", "たこ焼き", "Takoyaki is hot inside, so be careful!", "たこ焼きは中が熱いから気をつけてね!"),
    ("yakiniku|korean bbq", "焼肉", "Yakiniku is perfect for a party.", "焼肉はみんなで食べるのにぴったりだね。"),
    ("gyoza|dumplings", "ギョーザ", "Gyoza are crispy on the bottom and juicy inside!", "ギョーザは底がカリッとして、中がジューシーだよね!"),
    ("onigiri|rice ball|rice balls", "おにぎり", "Onigiri are easy to take anywhere.", "おにぎりはどこにでも持っていけるね。"),
    ("miso soup", "みそ汁", "Miso soup is warm and gentle.", "みそ汁はあったかくてほっとするね。"),
    ("rice", "ごはん", "Rice goes well with almost everything.", "ごはんはだいたい何にでも合うよね。"),
    ("bread|toast", "パン", "Fresh bread smells wonderful.", "焼きたてのパンはいいにおいだよね。"),
    ("pasta|spaghetti", "パスタ", "Pasta is quick and tasty.", "パスタは手軽でおいしいね。"),
    ("hamburger|hamburgers|burger|burgers", "ハンバーガー", "A big, juicy burger sounds great!", "大きくてジューシーなハンバーガー、いいね!"),
    ("hamburg steak|hambagu", "ハンバーグ", "Hamburg steak is a family favorite in Japan.", "ハンバーグは日本の家庭の人気メニューだね。"),
    ("steak", "ステーキ", "Steak is a special treat!", "ステーキはちょっとしたごちそうだね!"),
    ("salad", "サラダ", "Salad is fresh and healthy.", "サラダはさっぱりして体にいいね。"),
    ("sandwich|sandwiches", "サンドイッチ", "Sandwiches are perfect for lunch.", "サンドイッチはお昼にぴったりだね。"),
    ("chocolate", "チョコレート", "Chocolate makes everyone happy!", "チョコレートはみんなを幸せにするね!"),
    ("ice cream", "アイスクリーム", "Ice cream is the best on a hot day.", "暑い日のアイスは最高だね。"),
    ("cake|cheesecake|shortcake", "ケーキ", "Cake makes any day special.", "ケーキがあると、どんな日も特別になるね。"),
    ("fruit|fruits", "果物", "Fruit is sweet and healthy.", "果物は甘くて体にいいね。"),
    ("apple|apples", "りんご", "They say an apple a day keeps the doctor away!", "1 日 1 個のりんごで医者いらず、って言うよね!"),
    ("strawberry|strawberries", "いちご", "Strawberries are so sweet and cute.", "いちごは甘くてかわいいよね。"),
    ("banana|bananas", "バナナ", "Bananas are great for a quick snack.", "バナナはさっと食べられていいね。"),
    ("orange|oranges|mikan", "みかん", "Oranges are juicy and full of vitamins.", "みかんはみずみずしくてビタミンたっぷりだね。"),
    ("watermelon", "すいか", "Watermelon tastes like summer!", "すいかは夏の味だね!"),
    ("grape|grapes", "ぶどう", "Grapes are fun to eat one by one.", "ぶどうは 1 つぶずつ食べるのが楽しいね。"),
    ("peach|peaches", "桃", "Peaches are soft and sweet.", "桃はやわらかくて甘いね。"),
    ("egg|eggs", "卵", "Eggs are so useful in cooking.", "卵は料理に大活躍だね。"),
    ("chicken", "鶏肉", "Chicken is good in so many dishes.", "鶏肉はいろんな料理に使えるね。"),
    ("fried chicken", "フライドチキン", "Fried chicken is crispy and delicious!", "フライドチキンはサクサクでおいしいね!"),
    ("karaage", "からあげ", "Karaage is a lunch box favorite!", "からあげはお弁当の人気者だね!"),
    ("fish|salmon|tuna", "魚", "Fish is healthy and tasty.", "魚は体にいいしおいしいね。"),
    ("beef", "牛肉", "Beef is great for a special dinner.", "牛肉は特別な夕食にぴったりだね。"),
    ("pork", "豚肉", "Pork goes well with ginger!", "豚肉はしょうがと合うよね!"),
    ("vegetables|vegetable|veggies", "野菜", "Vegetables are good for your body.", "野菜は体にいいね。"),
    ("tofu", "豆腐", "Tofu is soft and healthy.", "豆腐はやわらかくて体にいいね。"),
    ("cheese", "チーズ", "Cheese makes everything better!", "チーズがあると何でもおいしくなるね!"),
    ("cookie|cookies", "クッキー", "Cookies go well with tea.", "クッキーは紅茶に合うね。"),
    ("donut|donuts|doughnut|doughnuts", "ドーナツ", "Donuts are a sweet little treat.", "ドーナツはちょっとしたごほうびだね。"),
    ("pancake|pancakes", "パンケーキ", "Pancakes are perfect for a slow morning.", "パンケーキはのんびりした朝にぴったりだね。"),
    ("tonkatsu|pork cutlet", "とんかつ", "Tonkatsu is crispy and filling.", "とんかつはサクサクでおなかいっぱいになるね。"),
    ("sukiyaki", "すき焼き", "Sukiyaki is great for a family dinner.", "すき焼きは家族の夕食にぴったりだね。"),
    ("shabu-shabu|shabu shabu", "しゃぶしゃぶ", "Shabu-shabu is fun and healthy.", "しゃぶしゃぶは楽しくて体にいいね。"),
    ("hot pot|nabe", "鍋", "Hot pot is perfect in winter.", "鍋は冬にぴったりだね。"),
    ("oden", "おでん", "Oden warms you up on a cold night.", "おでんは寒い夜に体が温まるね。"),
    ("yakitori", "焼き鳥", "Yakitori smells so good!", "焼き鳥はいいにおいだよね!"),
    ("mochi", "おもち", "Mochi is soft and chewy.", "おもちはやわらかくてもちもちだね。"),
    ("dango", "だんご", "Dango is a cute Japanese sweet.", "だんごはかわいい和菓子だね。"),
    ("matcha", "抹茶", "Matcha has a nice, rich taste.", "抹茶は深い味わいがいいね。"),
    ("taiyaki", "たい焼き", "Taiyaki is a sweet fish-shaped snack!", "たい焼きは魚の形の甘いおやつだね!"),
    ("sweets|dessert|desserts", "甘いもの", "Sweets make me happy just thinking about them!", "甘いものは考えるだけで幸せになるね!"),
    ("snacks|snack", "おやつ", "Snacks are the best during a movie.", "映画のときのおやつは最高だね。"),
    ("chips|potato chips", "ポテトチップス", "Potato chips are hard to stop eating!", "ポテトチップスは食べ始めると止まらないよね!"),
    ("french fries|fries", "フライドポテト", "French fries are always a good idea.", "フライドポテトはいつだっていいよね。"),
    ("noodles", "めん", "Noodles are quick and tasty.", "めんは手軽でおいしいね。"),
    ("soup", "スープ", "A warm soup is so comforting.", "温かいスープはほっとするね。"),
    ("bento|lunch box|boxed lunch", "お弁当", "A homemade bento is the best.", "手作りのお弁当は最高だね。"),
    ("omurice", "オムライス", "Omurice is so cute with ketchup on top.", "オムライスはケチャップをかけるとかわいいね。"),
    ("tacos|taco", "タコス", "Tacos are fun to eat with your hands.", "タコスは手で食べるのが楽しいね。"),
    ("kimchi", "キムチ", "Kimchi is spicy and good for your stomach.", "キムチは辛くておなかにいいね。"),
    ("pho", "フォー", "Pho is a light and tasty noodle soup.", "フォーはあっさりおいしいめんのスープだね。"),
    # 飲み物
    ("coffee", "コーヒー", "Coffee smells so good in the morning.", "朝のコーヒーはいい香りだよね。"),
    ("tea|black tea", "紅茶", "Tea is so relaxing.", "紅茶はほっとするね。"),
    ("green tea", "緑茶", "Green tea is very Japanese and healthy.", "緑茶は日本らしくて体にいいね。"),
    ("milk", "牛乳", "Milk is good for your bones.", "牛乳は骨にいいね。"),
    ("juice|orange juice", "ジュース", "Juice is so refreshing.", "ジュースはさっぱりするね。"),
    ("water", "水", "Water is the best for your health.", "水がいちばん体にいいね。"),
    ("beer", "ビール", "A cold beer after work sounds nice!", "仕事のあとの冷たいビールはいいね!"),
    ("wine", "ワイン", "Wine is nice for a special dinner.", "ワインは特別な夕食にいいね。"),
    ("sake", "日本酒", "Japanese sake goes well with sushi.", "日本酒はおすしに合うね。"),
    ("latte|cafe latte|caffe latte", "ラテ", "A latte is smooth and creamy.", "ラテはなめらかでクリーミーだね。"),
    ("cola|coke|soda", "炭酸", "A cold soda is refreshing on a hot day.", "暑い日の冷たい炭酸はさっぱりするね。"),
    ("hot chocolate|cocoa", "ココア", "Hot chocolate is perfect in winter.", "ホットココアは冬にぴったりだね。"),
    ("bubble tea|tapioca", "タピオカ", "Bubble tea is fun to drink!", "タピオカは飲むのが楽しいね!"),
]

PLACES: List[Item] = [
    # 日本(47 都道府県と、よく話に出る町)
    ("hokkaido", "北海道", "Hokkaido has amazing seafood and lots of snow!", "北海道は海の幸がすごくて、雪もたくさん!"),
    ("sapporo", "札幌", "Sapporo has a famous snow festival.", "札幌には有名な雪まつりがあるね。"),
    ("aomori", "青森", "Aomori is famous for apples.", "青森はりんごで有名だね。"),
    ("iwate", "岩手", "Iwate has beautiful nature and wanko soba.", "岩手は自然がきれいで、わんこそばもあるね。"),
    ("miyagi|sendai", "宮城", "Sendai is famous for gyutan, grilled beef tongue.", "仙台は牛タンで有名だね。"),
    ("akita", "秋田", "Akita is famous for its dogs and rice.", "秋田は秋田犬とお米で有名だね。"),
    ("yamagata", "山形", "Yamagata is famous for cherries.", "山形はさくらんぼで有名だね。"),
    ("fukushima", "福島", "Fukushima is famous for peaches.", "福島は桃で有名だね。"),
    ("ibaraki", "茨城", "Ibaraki is famous for natto!", "茨城は納豆で有名だね!"),
    ("tochigi|utsunomiya|nikko", "栃木", "Tochigi has Nikko and delicious strawberries.", "栃木には日光があって、いちごもおいしいね。"),
    ("gunma|kusatsu", "群馬", "Gunma has great hot springs like Kusatsu.", "群馬には草津みたいないい温泉があるね。"),
    ("saitama|kawagoe", "埼玉", "Saitama is close to Tokyo and has the old town of Kawagoe.", "埼玉は東京に近くて、川越の古い町並みもあるね。"),
    ("chiba", "千葉", "Chiba has nice beaches, and Tokyo Disneyland too!", "千葉にはすてきな海があって、東京ディズニーランドもあるね!"),
    ("tokyo", "東京", "Tokyo is big and busy, with so much to do!", "東京は大きくてにぎやかで、することがたくさんあるね!"),
    ("kanagawa|yokohama", "神奈川", "Yokohama has a big Chinatown and a nice harbor.", "横浜には大きな中華街と、すてきな港があるね。"),
    ("kamakura", "鎌倉", "Kamakura has the Great Buddha and nice beaches.", "鎌倉には大仏と、すてきな海があるね。"),
    ("hakone", "箱根", "Hakone is a great place for hot springs.", "箱根は温泉にぴったりの場所だね。"),
    ("niigata", "新潟", "Niigata has delicious rice and sake.", "新潟はお米とお酒がおいしいね。"),
    ("toyama", "富山", "Toyama has fresh seafood and tall mountains.", "富山は新鮮な海の幸と高い山があるね。"),
    ("ishikawa|kanazawa", "石川", "Kanazawa has a beautiful old garden, Kenrokuen.", "金沢にはきれいな兼六園があるね。"),
    ("fukui", "福井", "Fukui is famous for dinosaurs!", "福井は恐竜で有名だね!"),
    ("yamanashi", "山梨", "Yamanashi has grapes, peaches, and a great view of Mt. Fuji.", "山梨はぶどうと桃があって、富士山の眺めもすばらしいね。"),
    ("nagano|karuizawa", "長野", "Nagano is great for skiing in winter.", "長野は冬のスキーにぴったりだね。"),
    ("gifu|shirakawa-go", "岐阜", "Gifu has the old village of Shirakawa-go.", "岐阜には白川郷の古い村があるね。"),
    ("shizuoka", "静岡", "Shizuoka is famous for green tea and Mt. Fuji.", "静岡はお茶と富士山で有名だね。"),
    ("aichi|nagoya", "愛知", "Nagoya has unique food like miso katsu.", "名古屋はみそカツみたいな独特な食べ物があるね。"),
    ("mie|ise", "三重", "Mie has the famous Ise Shrine.", "三重には有名な伊勢神宮があるね。"),
    ("shiga", "滋賀", "Shiga has Lake Biwa, the biggest lake in Japan.", "滋賀には日本でいちばん大きい琵琶湖があるね。"),
    ("kyoto", "京都", "Kyoto has so many beautiful temples.", "京都にはきれいなお寺がたくさんあるね。"),
    ("osaka", "大阪", "Osaka is famous for takoyaki and friendly people!", "大阪はたこ焼きと、気さくな人で有名だよね!"),
    ("hyogo|kobe|himeji", "兵庫", "Kobe is famous for its beef and night view.", "神戸は牛肉と夜景で有名だね。"),
    ("nara", "奈良", "Nara has friendly deer in the park!", "奈良は公園に人なつっこいシカがいるね!"),
    ("wakayama", "和歌山", "Wakayama has beaches and even pandas in Shirahama!", "和歌山には海があって、白浜にはパンダもいるね!"),
    ("tottori", "鳥取", "Tottori has big sand dunes.", "鳥取には大きな砂丘があるね。"),
    ("shimane|izumo", "島根", "Shimane has the old Izumo Shrine.", "島根には古い出雲大社があるね。"),
    ("okayama", "岡山", "Okayama is famous for peaches and the story of Momotaro.", "岡山は桃と、桃太郎の話で有名だね。"),
    ("hiroshima|miyajima", "広島", "Hiroshima has great okonomiyaki and beautiful Miyajima.", "広島はお好み焼きがおいしくて、宮島もきれいだね。"),
    ("yamaguchi", "山口", "Yamaguchi is famous for fugu, the puffer fish.", "山口はふぐで有名だね。"),
    ("tokushima", "徳島", "Tokushima has the famous Awa Odori dance festival.", "徳島には有名な阿波おどりがあるね。"),
    ("kagawa", "香川", "Kagawa is famous for udon!", "香川はうどんで有名だね!"),
    ("ehime|matsuyama", "愛媛", "Ehime is famous for its oranges and Dogo Onsen.", "愛媛はみかんと道後温泉で有名だね。"),
    ("kochi", "高知", "Kochi is famous for grilled bonito.", "高知はかつおのたたきで有名だね。"),
    ("fukuoka|hakata", "福岡", "Fukuoka is famous for its ramen!", "福岡はラーメンで有名だね!"),
    ("saga", "佐賀", "Saga is famous for beautiful pottery.", "佐賀はきれいな焼き物で有名だね。"),
    ("nagasaki", "長崎", "Nagasaki has a beautiful night view.", "長崎は夜景がきれいだね。"),
    ("kumamoto", "熊本", "Kumamoto has a famous castle and Kumamon!", "熊本には有名なお城と、くまモンがいるね!"),
    ("oita|beppu", "大分", "Oita has lots of hot springs, like Beppu.", "大分には別府みたいな温泉がたくさんあるね。"),
    ("miyazaki", "宮崎", "Miyazaki is warm and famous for mangoes.", "宮崎はあたたかくて、マンゴーで有名だね。"),
    ("kagoshima", "鹿児島", "Kagoshima has an active volcano, Sakurajima.", "鹿児島には桜島という活火山があるね。"),
    ("okinawa", "沖縄", "Okinawa has beautiful beaches and blue sea.", "沖縄はきれいなビーチと青い海があるね。"),
    ("mt. fuji|mt fuji|mount fuji|fuji", "富士山", "Mt. Fuji is so beautiful, especially with snow on top.", "富士山はとてもきれいだね。雪がかぶるともっと。"),
    ("japan", "日本", "Japan has so many different seasons and foods.", "日本は季節も食べ物もいろいろだね。"),
    # 世界
    ("hawaii", "ハワイ", "Hawaii has beautiful beaches and warm weather all year.", "ハワイはきれいなビーチがあって、一年じゅうあたたかいね。"),
    ("america|the us|the usa|usa|the united states|the states", "アメリカ", "America is huge! Every state is different.",
     "アメリカは広いね! 州ごとに全然ちがう。"),
    ("new york", "ニューヨーク", "New York is full of energy, day and night.", "ニューヨークは昼も夜も活気にあふれてるね。"),
    ("los angeles|la", "ロサンゼルス", "Los Angeles has sunshine and Hollywood!", "ロサンゼルスは日ざしとハリウッドの町だね!"),
    ("canada", "カナダ", "Canada has amazing nature, like the Rocky Mountains.", "カナダはロッキー山脈みたいに自然がすばらしいね。"),
    ("england|the uk|uk|britain|london", "イギリス", "London has great museums, and many of them are free!",
     "ロンドンにはすてきな博物館がたくさんあって、無料のところも多いよ!"),
    ("france|paris", "フランス", "Paris is famous for the Eiffel Tower and delicious bread.", "パリはエッフェル塔とおいしいパンで有名だね。"),
    ("italy|rome", "イタリア", "Italy has amazing food, like pizza and pasta!", "イタリアはピザやパスタみたいに食べ物がすばらしいね!"),
    ("spain", "スペイン", "Spain is famous for paella and sunny weather.", "スペインはパエリアと晴れた天気で有名だね。"),
    ("germany", "ドイツ", "Germany is famous for sausages and old castles.", "ドイツはソーセージと古いお城で有名だね。"),
    ("switzerland", "スイス", "Switzerland has beautiful mountains and chocolate.", "スイスは美しい山とチョコレートの国だね。"),
    ("australia|sydney", "オーストラリア", "Australia has kangaroos and koalas!", "オーストラリアにはカンガルーとコアラがいるね!"),
    ("new zealand", "ニュージーランド", "New Zealand has wonderful nature and lots of sheep.", "ニュージーランドは自然がすばらしくて、羊がたくさんいるね。"),
    ("korea|south korea|seoul", "韓国", "Korea has great food and K-pop!", "韓国はおいしい食べ物と K-POP の国だね!"),
    ("china|beijing|shanghai", "中国", "China is huge, with a long history.", "中国は広くて、長い歴史があるね。"),
    ("taiwan|taipei", "台湾", "Taiwan has fun night markets and bubble tea!", "台湾は楽しい夜市とタピオカの国だね!"),
    ("hong kong", "香港", "Hong Kong has an amazing night view.", "香港は夜景がすばらしいね。"),
    ("thailand|bangkok", "タイ", "Thailand has delicious spicy food and beautiful temples.", "タイはおいしい辛い料理と、きれいなお寺があるね。"),
    ("vietnam", "ベトナム", "Vietnam is famous for pho and banh mi.", "ベトナムはフォーとバインミーで有名だね。"),
    ("singapore", "シンガポール", "Singapore is clean, green, and full of good food.", "シンガポールはきれいで緑が多くて、おいしいものがいっぱいだね。"),
    ("the philippines|philippines|cebu", "フィリピン", "The Philippines has beautiful islands and beaches.", "フィリピンにはきれいな島とビーチがあるね。"),
    ("indonesia|bali", "インドネシア", "Bali is a beautiful island with rice fields and beaches.", "バリは田んぼとビーチのある美しい島だね。"),
    ("india", "インド", "India has colorful festivals and amazing curry.", "インドはカラフルなお祭りと、すばらしいカレーの国だね。"),
    ("egypt", "エジプト", "Egypt has the amazing pyramids!", "エジプトにはすごいピラミッドがあるね!"),
    ("brazil", "ブラジル", "Brazil is famous for soccer and samba!", "ブラジルはサッカーとサンバで有名だね!"),
    ("mexico", "メキシコ", "Mexico has tacos and colorful towns.", "メキシコはタコスとカラフルな町の国だね。"),
    ("guam", "グアム", "Guam is close to Japan and has beautiful beaches.", "グアムは日本から近くて、きれいなビーチがあるね。"),
    ("europe", "ヨーロッパ", "Europe has so many countries close together.", "ヨーロッパはたくさんの国が近くに集まってるね。"),
    ("abroad|overseas", "海外", "Traveling abroad is so exciting!", "海外旅行はわくわくするね!"),
]

SEASONS: List[Item] = [
    ("spring", "春", "Spring is lovely with all the cherry blossoms.", "春は桜がいっぱいですてきだね。"),
    ("summer", "夏", "Summer is great for beaches, festivals, and fireworks!", "夏はビーチ・お祭り・花火にぴったりだね!"),
    ("fall|autumn", "秋", "Fall has colorful leaves and so much good food.", "秋は色とりどりの葉っぱと、おいしいものがたくさんだね。"),
    ("winter", "冬", "Winter is perfect for hot pot and warm blankets.", "冬は鍋とあったかい毛布にぴったりだね。"),
]
COLORS: List[Item] = [
    ("red", "赤", "Red is a strong, happy color.", "赤は元気が出る強い色だね。"),
    ("blue", "青", "Blue is calm, like the sky and the sea.", "青は空や海みたいに落ち着く色だね。"),
    ("light blue|sky blue", "水色", "Light blue is so fresh and calm.", "水色はさわやかで落ち着くね。"),
    ("navy|navy blue", "紺", "Navy looks smart and cool.", "紺はきちんとしていてかっこいいね。"),
    ("green", "緑", "Green reminds me of trees and nature.", "緑は木や自然を思い出すね。"),
    ("yellow", "黄色", "Yellow is bright, like sunshine!", "黄色はお日さまみたいに明るいね!"),
    ("pink", "ピンク", "Pink is cute, like cherry blossoms.", "ピンクは桜みたいにかわいいね。"),
    ("purple", "紫", "Purple looks elegant.", "紫は上品だね。"),
    ("orange", "オレンジ", "Orange is warm and cheerful.", "オレンジはあったかくて元気な色だね。"),
    ("black", "黒", "Black is cool and goes with everything.", "黒はかっこよくて、何にでも合うね。"),
    ("white", "白", "White is clean and simple.", "白はすっきりシンプルだね。"),
    ("gray|grey", "灰色", "Gray is calm and stylish.", "灰色は落ち着いていておしゃれだね。"),
    ("brown", "茶色", "Brown is warm, like coffee and wood.", "茶色はコーヒーや木みたいにあったかい色だね。"),
    ("beige", "ベージュ", "Beige is soft and easy to wear.", "ベージュはやわらかくて着やすいね。"),
    ("gold", "金色", "Gold is shiny and special!", "金色はキラキラして特別だね!"),
    ("silver", "銀色", "Silver looks cool and modern.", "銀色はかっこよくて今っぽいね。"),
]
ANIMALS: List[Item] = [
    ("dog|dogs|puppy|puppies", "犬", "Dogs are so loyal and friendly!", "犬はとても忠実で人なつっこいね!"),
    ("cat|cats|kitten|kittens", "猫", "Cats are cute and a little mysterious.", "猫はかわいくて、ちょっと不思議だね。"),
    ("rabbit|rabbits|bunny", "うさぎ", "Rabbits are soft and fluffy.", "うさぎはふわふわでやわらかいね。"),
    ("hamster|hamsters", "ハムスター", "Hamsters are tiny and so cute.", "ハムスターは小さくてとてもかわいいね。"),
    ("bird|birds", "鳥", "Birds can fly anywhere. I'm a little jealous!", "鳥はどこへでも飛べるね。ちょっとうらやましい!"),
    ("panda|pandas", "パンダ", "Pandas eat bamboo all day!", "パンダは一日じゅう竹を食べてるね!"),
    ("koala|koalas", "コアラ", "Koalas sleep almost all day.", "コアラはほとんど一日じゅう寝てるね。"),
    ("penguin|penguins", "ペンギン", "Penguins walk in such a funny way.", "ペンギンの歩き方はおもしろいね。"),
    ("elephant|elephants", "ゾウ", "Elephants are big but very gentle.", "ゾウは大きいけど、とてもやさしいね。"),
    ("lion|lions", "ライオン", "Lions are the kings of the animals!", "ライオンは動物の王さまだね!"),
    ("tiger|tigers", "トラ", "Tigers are strong and beautiful.", "トラは強くて美しいね。"),
    ("giraffe|giraffes", "キリン", "Giraffes have such long necks!", "キリンは首がとても長いね!"),
    ("monkey|monkeys", "サル", "Monkeys are smart and funny.", "サルはかしこくておもしろいね。"),
    ("dolphin|dolphins", "イルカ", "Dolphins are very smart.", "イルカはとても頭がいいね。"),
    ("horse|horses", "馬", "Horses are strong and fast.", "馬は強くて速いね。"),
    ("bear|bears", "クマ", "Bears look cute, but they are very strong!", "クマはかわいく見えるけど、とても力が強いんだよ!"),
    ("fox|foxes", "キツネ", "Foxes have beautiful fluffy tails.", "キツネはふわふわのきれいなしっぽがあるね。"),
    ("owl|owls", "フクロウ", "Owls look so wise.", "フクロウはかしこそうに見えるね。"),
    ("turtle|turtles", "カメ", "Turtles are slow but live a long time.", "カメはゆっくりだけど長生きだね。"),
    ("otter|otters", "カワウソ", "Otters hold hands when they sleep!", "ラッコは手をつないで寝るんだって!"),
    ("capybara|capybaras", "カピバラ", "Capybaras look so relaxed in hot springs.", "カピバラは温泉で気持ちよさそうだね。"),
    ("sloth|sloths", "ナマケモノ", "Sloths move very slowly. They never hurry!", "ナマケモノはとてもゆっくり動くね。急がないんだ!"),
    ("deer", "シカ", "Deer are gentle. The ones in Nara even bow!", "シカはおとなしいね。奈良のシカはおじぎもするよ!"),
    ("shark|sharks", "サメ", "Sharks are cool, but a little scary.", "サメはかっこいいけど、ちょっとこわいね。"),
]
SPORTS: List[Item] = [
    ("soccer|football", "サッカー", "Soccer is exciting to play and to watch!", "サッカーはするのも見るのもわくわくするね!"),
    ("baseball", "野球", "Baseball is really popular in Japan.", "野球は日本でとても人気だね。"),
    ("tennis", "テニス", "Tennis is fast and fun.", "テニスはスピードがあって楽しいね。"),
    ("basketball", "バスケットボール", "Basketball games are so exciting.", "バスケの試合はすごく盛り上がるね。"),
    ("volleyball", "バレーボール", "Volleyball is great for teamwork.", "バレーボールはチームワークが大事だね。"),
    ("swimming", "水泳", "Swimming is great exercise for your whole body.", "水泳は全身のいい運動になるね。"),
    ("running|jogging", "ランニング", "Running is a great way to clear your head.", "走ると頭がすっきりするよね。"),
    ("golf", "ゴルフ", "Golf is relaxing and you can enjoy the green grass.", "ゴルフはのんびりできて、緑の芝生も楽しめるね。"),
    ("table tennis|ping pong", "卓球", "Table tennis is so fast!", "卓球はすごく速いね!"),
    ("badminton", "バドミントン", "Badminton is fun to play with friends.", "バドミントンは友だちとするのが楽しいね。"),
    ("rugby", "ラグビー", "Rugby players are so strong!", "ラグビーの選手はとても力強いね!"),
    ("skiing|ski", "スキー", "Skiing down a snowy mountain sounds amazing.", "雪山をスキーですべるなんてすてき。"),
    ("snowboarding", "スノーボード", "Snowboarding looks so cool!", "スノーボードはかっこいいね!"),
    ("sumo", "相撲", "Sumo is a very Japanese sport.", "相撲はとても日本らしいスポーツだね。"),
    ("yoga", "ヨガ", "Yoga is good for your body and mind.", "ヨガは体にも心にもいいね。"),
    ("cycling", "サイクリング", "Cycling is a fun way to see the city.", "サイクリングは町を見て回るのに楽しいね。"),
    ("marathon", "マラソン", "Running a marathon takes a lot of energy!", "マラソンを走るのは大変なエネルギーがいるね!"),
    ("figure skating|skating", "スケート", "Figure skating is so beautiful to watch.", "フィギュアスケートは見ていてとてもきれいだね。"),
    ("judo|karate|kendo", "武道", "Martial arts teach you focus and respect.", "武道は集中と礼儀が身につくね。"),
    ("dance|dancing", "ダンス", "Dancing is a great way to have fun and exercise.", "ダンスは楽しみながら運動できていいね。"),
    ("climbing|bouldering", "クライミング", "Climbing is like a puzzle for your body!", "クライミングは体で解くパズルみたいだね!"),
    ("surfing", "サーフィン", "Surfing must feel amazing on a big wave.", "大きな波に乗るサーフィンは気持ちよさそう。"),
    ("boxing", "ボクシング", "Boxing is a hard workout!", "ボクシングはきつい運動だね!"),
    ("hiking", "ハイキング", "Hiking is a great way to enjoy nature.", "ハイキングは自然を楽しむのにいいね。"),
]
INSTRUMENTS: List[Item] = [
    ("piano", "ピアノ", "The piano has such a beautiful sound.", "ピアノはとてもきれいな音がするね。"),
    ("guitar", "ギター", "Playing the guitar looks so cool.", "ギターを弾くのはかっこいいね。"),
    ("drums", "ドラム", "Playing the drums must be a great way to relax!", "ドラムをたたくのはいい気分転換になりそう!"),
    ("violin", "バイオリン", "The violin is hard, but it sounds lovely.", "バイオリンは難しいけど、すてきな音だね。"),
    ("bass", "ベース", "The bass makes the whole band sound good.", "ベースがあるとバンド全体がよく聞こえるね。"),
    ("flute", "フルート", "The flute has a soft, pretty sound.", "フルートはやわらかくてきれいな音だね。"),
    ("ukulele", "ウクレレ", "The ukulele sounds so happy!", "ウクレレは楽しい音がするね!"),
    ("trumpet", "トランペット", "The trumpet is loud and bright!", "トランペットは大きくて明るい音だね!"),
    ("saxophone|sax", "サックス", "The saxophone sounds so cool in jazz.", "サックスはジャズでかっこいい音だね。"),
]
HOBBIES: List[Item] = [
    ("reading|reading books", "読書", "Reading is a great way to visit new worlds.", "読書は新しい世界に行けるいい方法だね。"),
    ("cooking", "料理", "Cooking is fun, and you can eat it after!", "料理は楽しいし、あとで食べられるね!"),
    ("drawing|painting", "絵", "Drawing is a nice way to relax.", "絵をかくのはいいリラックスになるね。"),
    ("photography|taking pictures|taking photos", "写真", "Taking photos helps you remember special moments.", "写真があると、特別な瞬間を覚えておけるね。"),
    ("gardening", "ガーデニング", "Gardening is relaxing, and flowers are so pretty.", "ガーデニングはのんびりできて、花もきれいだね。"),
    ("camping", "キャンプ", "Camping under the stars sounds amazing.", "星空の下でキャンプなんてすてき。"),
    ("fishing", "釣り", "Fishing teaches you to be patient.", "釣りをすると、がまん強くなるね。"),
    ("karaoke", "カラオケ", "Karaoke is so much fun with friends!", "カラオケは友だちと行くと楽しいね!"),
    ("shopping", "買い物", "Shopping is fun, especially when you find a good deal.", "買い物は楽しいね。お得なものが見つかるともっと。"),
    ("watching movies|movies", "映画を見ること", "Movies are a great way to relax.", "映画はいいリラックス方法だね。"),
    ("playing games|video games|games|gaming", "ゲーム", "Games are fun, and some are great for English, too!", "ゲームは楽しいし、英語の勉強になるものもあるね!"),
    ("knitting", "編み物", "Knitting is so relaxing, and you can make warm things.", "編み物はのんびりできて、あったかいものも作れるね。"),
    ("baking", "お菓子作り", "Baking makes the whole house smell sweet.", "お菓子作りをすると、家じゅう甘いにおいになるね。"),
    ("singing", "歌うこと", "Singing is great for your mood.", "歌うと気分がよくなるね。"),
    ("walking|taking walks", "散歩", "Walking is simple, but it's great for your body and mind.", "散歩はかんたんだけど、体にも心にもいいね。"),
    ("traveling|travelling|travel", "旅行", "Traveling helps you see new things.", "旅行をすると新しいものが見られるね。"),
    ("listening to music|music", "音楽を聞くこと", "Music makes every day better.", "音楽があると毎日が楽しくなるね。"),
    ("sleeping", "寝ること", "Sleeping is the best way to recharge!", "寝るのがいちばんの充電だね!"),
    ("studying english|learning english|english", "英語の勉強", "English opens so many doors!", "英語ができると、世界が広がるよね!"),
    ("watching anime|anime", "アニメ", "Anime is popular all over the world.", "アニメは世界じゅうで人気だね。"),
    ("watching youtube|youtube", "YouTube", "There are so many fun videos on YouTube.", "YouTube にはおもしろい動画がたくさんあるね。"),
]
MUSIC: List[Item] = [
    ("j-pop|jpop|japanese pop", "J-POP", "J-pop has so many catchy songs.", "J-POP は耳に残る曲がたくさんあるね。"),
    ("k-pop|kpop", "K-POP", "K-pop has amazing dancing!", "K-POP はダンスがすごいね!"),
    ("rock", "ロック", "Rock music is full of energy!", "ロックはエネルギーいっぱいだね!"),
    ("jazz", "ジャズ", "Jazz is perfect for a relaxing evening.", "ジャズはのんびりした夜にぴったりだね。"),
    ("classical|classical music", "クラシック", "Classical music is so calming.", "クラシックはとても落ち着くね。"),
    ("hip-hop|hip hop|rap", "ヒップホップ", "Hip-hop has great rhythm.", "ヒップホップはリズムがいいね。"),
    ("anime songs|anime music", "アニソン", "Anime songs are so catchy!", "アニソンはすぐ覚えちゃうね!"),
    ("pop|pop music", "ポップス", "Pop songs are easy to sing along to.", "ポップスは一緒に歌いやすいね。"),
    ("r&b|rnb", "R&B", "R&B has such smooth voices.", "R&B はなめらかな歌声がいいね。"),
    ("country|country music", "カントリー", "Country music tells nice stories.", "カントリーはいい話を歌ってるね。"),
    ("enka", "演歌", "Enka is full of feeling.", "演歌は気持ちがこもってるね。"),
    ("metal|heavy metal", "メタル", "Metal is loud and powerful!", "メタルは音が大きくてパワフルだね!"),
    ("edm|dance music", "ダンスミュージック", "Dance music makes me want to move!", "ダンスミュージックを聞くと体が動いちゃう!"),
]
MOVIES: List[Item] = [
    ("action|action movies", "アクション", "Action movies are so exciting!", "アクション映画はわくわくするね!"),
    ("comedy|comedies|comedy movies", "コメディ", "Comedies are great when you want to laugh.", "笑いたいときはコメディがいいね。"),
    ("horror|horror movies|scary movies", "ホラー", "Horror movies are too scary for me!", "ホラー映画はわたしにはこわすぎる!"),
    ("romance|romantic movies|love stories", "恋愛もの", "Romance movies can be so sweet.", "恋愛映画はとても甘いね。"),
    ("sci-fi|science fiction|sf", "SF", "Sci-fi movies make you think about the future.", "SF 映画は未来のことを考えさせてくれるね。"),
    ("fantasy", "ファンタジー", "Fantasy movies take you to another world.", "ファンタジー映画は別の世界に連れていってくれるね。"),
    ("documentaries|documentary", "ドキュメンタリー", "Documentaries are a great way to learn.", "ドキュメンタリーは勉強になるね。"),
    ("mystery|mysteries|detective", "ミステリー", "Mysteries keep you guessing until the end!", "ミステリーは最後までドキドキするね!"),
    ("disney|disney movies", "ディズニー", "Disney movies have great songs.", "ディズニー映画は歌がすてきだね。"),
    ("ghibli|studio ghibli", "ジブリ", "Ghibli movies are beautiful and warm.", "ジブリ映画はきれいであったかいね。"),
    ("musicals|musical", "ミュージカル", "Musicals are full of singing and dancing!", "ミュージカルは歌とダンスがいっぱいだね!"),
    ("drama|dramas|k-dramas|korean dramas", "ドラマ", "It's easy to watch one episode after another!", "ついつい次の話も見ちゃうよね!"),
    ("spirited away", "千と千尋の神隠し", "That's a beautiful and magical movie.", "美しくて不思議な映画だね。"),
    ("my neighbor totoro|totoro", "となりのトトロ", "That movie is so warm and gentle.", "とてもあったかくて、やさしい映画だね。"),
    ("kiki's delivery service", "魔女の宅急便", "That's a sweet story about growing up.", "成長の、すてきな物語だね。"),
    ("toy story", "トイ・ストーリー", "Those movies are fun for kids and adults.", "子どもも大人も楽しめる映画だね。"),
    ("star wars", "スター・ウォーズ", "Those movies are big space adventures!", "宇宙の大冒険の映画だね!"),
    ("titanic", "タイタニック", "That's a famous love story.", "有名な恋の物語だね。"),
    ("frozen", "アナと雪の女王", "The songs in that movie are so popular!", "あの映画の歌はとても人気だね!"),
    ("the lion king|lion king", "ライオン・キング", "That movie has wonderful music.", "あの映画は音楽がすばらしいね。"),
    ("doraemon", "ドラえもん", "Doraemon has so many fun gadgets!", "ドラえもんは楽しい道具がいっぱいだね!"),
    ("one piece", "ワンピース", "That's a long and exciting adventure story!", "長くてわくわくする冒険の物語だね!"),
    ("demon slayer", "鬼滅の刃", "That story is very popular all over the world.", "世界じゅうで人気の物語だね。"),
    ("harry potter", "ハリー・ポッター", "Harry Potter is a classic! The movies are fun, too.", "ハリー・ポッターは名作だね! 映画も楽しいよ。"),
]
BOOKS: List[Item] = [
    ("manga|comics|comic books", "マンガ", "Manga is fun, and the pictures help you understand.", "マンガは楽しいし、絵があるとわかりやすいね。"),
    ("novels|novel", "小説", "Novels let you live in another story.", "小説は別の物語の中で暮らせるね。"),
    ("mystery novels|mysteries", "ミステリー小説", "Mystery novels are hard to put down!", "ミステリー小説は読み始めると止まらないね!"),
    ("fantasy novels|fantasy", "ファンタジー", "Fantasy books are full of magic.", "ファンタジーの本は魔法でいっぱいだね。"),
    ("history books|history", "歴史の本", "History books teach you so much.", "歴史の本はたくさんのことを教えてくれるね。"),
    ("self-help books|self-help", "自己啓発書", "Self-help books can give you new ideas.", "自己啓発書は新しい考えをくれるね。"),
    ("picture books", "絵本", "Picture books are great for English learners, too!", "絵本は英語の勉強にもいいね!"),
    ("light novels", "ライトノベル", "Light novels are easy and fun to read.", "ライトノベルは読みやすくて楽しいね。"),
    ("harry potter", "ハリー・ポッター", "Harry Potter is a classic! It's great for English practice.", "ハリー・ポッターは名作だね! 英語の練習にもいいよ。"),
]
GAMES: List[Item] = [
    ("minecraft", "マインクラフト", "Minecraft lets you build anything!", "マインクラフトは何でも作れるね!"),
    ("pokemon|pokémon", "ポケモン", "Pokemon is loved all over the world.", "ポケモンは世界じゅうで愛されてるね。"),
    ("mario|super mario|mario kart", "マリオ", "Mario games are fun for everyone.", "マリオのゲームはみんなで楽しめるね。"),
    ("zelda|the legend of zelda", "ゼルダ", "Zelda games are great adventures.", "ゼルダのゲームはすてきな冒険だね。"),
    ("animal crossing", "どうぶつの森", "Animal Crossing is so relaxing.", "どうぶつの森はとてものんびりできるね。"),
    ("splatoon", "スプラトゥーン", "Splatoon is colorful and fast!", "スプラトゥーンはカラフルでスピーディーだね!"),
    ("dragon quest", "ドラゴンクエスト", "Dragon Quest is a classic Japanese game.", "ドラゴンクエストは日本の名作ゲームだね。"),
    ("final fantasy", "ファイナルファンタジー", "Final Fantasy has beautiful stories and music.", "ファイナルファンタジーは物語も音楽もきれいだね。"),
    ("tetris", "テトリス", "Tetris is simple, but you can play it forever!", "テトリスはかんたんだけど、ずっと遊べるね!"),
    ("monster hunter", "モンスターハンター", "Monster Hunter is fun with friends.", "モンスターハンターは友だちとやると楽しいね。"),
    ("fortnite", "フォートナイト", "Fortnite is popular all over the world.", "フォートナイトは世界じゅうで人気だね。"),
    ("chess|shogi", "チェス・将棋", "Chess and shogi are great for your brain.", "チェスや将棋は頭の体操になるね。"),
]
TRANSPORT: List[Item] = [
    ("train|trains|by train", "電車", "Trains in Japan are always on time!", "日本の電車はいつも時間どおりだね!"),
    ("subway|metro|by subway", "地下鉄", "The subway is fast, but it gets crowded.", "地下鉄は速いけど、混むよね。"),
    ("bus|buses|by bus", "バス", "Buses are nice. You can look out the window.", "バスはいいね。窓の外を見られるし。"),
    ("car|by car|drive|driving", "車", "Driving is nice because you can go anytime.", "車はいつでも出かけられるからいいね。"),
    ("bike|bicycle|by bike|by bicycle|cycling", "自転車", "Riding a bike is good exercise, too!", "自転車はいい運動にもなるね!"),
    ("on foot|walk|walking|i walk", "歩き", "Walking is healthy!", "歩くのは体にいいね!"),
    ("taxi|by taxi", "タクシー", "Taxis are easy, but a little expensive.", "タクシーは楽だけど、ちょっと高いね。"),
    ("motorcycle|scooter|motorbike", "バイク", "A motorcycle sounds fun on a sunny day!", "晴れた日のバイクは気持ちよさそう!"),
    ("plane|airplane|by plane", "飛行機", "Flying is fast, and the view is amazing!", "飛行機は速いし、景色もすばらしいね!"),
    ("shinkansen|bullet train", "新幹線", "The shinkansen is so fast and comfortable!", "新幹線はとても速くて快適だね!"),
]
PEOPLE: List[Item] = [
    ("friends|my friends|a friend|friend", "友だち", "Time with friends is the best.", "友だちとの時間は最高だね。"),
    ("family|my family", "家族", "Family time is so important.", "家族との時間は大切だね。"),
    ("wife|my wife", "奥さん", "That sounds lovely.", "すてきだね。"),
    ("husband|my husband", "旦那さん", "That sounds lovely.", "すてきだね。"),
    ("kids|my kids|children|my children|son|my son|daughter|my daughter", "子ども", "Kids make everything more fun!",
     "子どもがいると何でも楽しくなるね!"),
    ("parents|my parents|mother|my mother|mom|my mom|father|my father|dad|my dad", "親", "It's nice to spend time with your parents.",
     "親と過ごす時間はいいね。"),
    ("coworkers|my coworkers|colleagues|my colleagues", "同僚", "Good coworkers make work easier.", "いい同僚がいると仕事が楽になるね。"),
    ("classmates|my classmates", "クラスメート", "Classmates can become friends for life.", "クラスメートは一生の友だちになることもあるね。"),
    ("boyfriend|my boyfriend|girlfriend|my girlfriend|partner|my partner", "恋人", "That sounds sweet!", "すてきだね!"),
    ("alone|by myself|myself|no one|nobody", "ひとり", "Time alone is nice, too. You can do what you want.",
     "ひとりの時間もいいね。好きなことができるし。"),
    ("my dog|dog|my cat|cat", "ペット", "Pets are the best company!", "ペットは最高の仲間だね!"),
]
REASONS: List[Item] = [
    ("job|work|my job|for work|for my job|business", "仕事", "English is really useful at work.", "英語は仕事でとても役に立つね。"),
    ("travel|traveling|travelling|trip|trips", "旅行", "English makes traveling so much easier!", "英語ができると、旅行がずっと楽になるね!"),
    ("exam|test|toeic|eiken|toefl|ielts", "試験", "Good luck with your exam! Practice helps a lot.", "試験がんばってね! 練習すると力がつくよ。"),
    ("fun|hobby|for fun", "楽しみ", "Learning for fun is the best way!", "楽しみで学ぶのがいちばんだね!"),
    ("movies|dramas|youtube|music|songs", "映画や音楽", "Movies and music in English are great practice.", "英語の映画や音楽は、いい練習になるね。"),
    ("friends|make friends|talk with people", "友だち", "Making friends around the world sounds wonderful.", "世界じゅうに友だちができるなんてすてき。"),
    ("future|my future|career", "将来", "English will open many doors for you.", "英語ができると、いろんな道が開けるよ。"),
    ("school|university|class", "学校", "School is a good reason to keep practicing.", "学校は練習を続けるいい理由になるね。"),
    ("live abroad|study abroad|move abroad", "留学・海外生活", "Living abroad is a big dream. You can do it!", "海外で暮らすのは大きな夢だね。きっとできるよ!"),
    ("kids|my kids|children|my children", "子ども", "You're a great example for your kids.", "子どもにとって、すてきなお手本だね。"),
]
FUTURE_JOBS: List[Item] = [
    ("teacher", "先生", "You'd be a great teacher!", "いい先生になれそう!"),
    ("doctor", "医者", "Doctors help so many people.", "お医者さんはたくさんの人を助けるね。"),
    ("nurse", "看護師", "Nurses are so kind and important.", "看護師さんはやさしくて大切な仕事だね。"),
    ("engineer|programmer|developer", "エンジニア", "Engineers build the future!", "エンジニアは未来を作るね!"),
    ("chef|cook", "料理人", "A chef makes people happy with food.", "料理人は食べ物で人を幸せにするね。"),
    ("pilot", "パイロット", "Flying a plane sounds amazing!", "飛行機を操縦するなんてすごい!"),
    ("designer", "デザイナー", "Designers make the world more beautiful.", "デザイナーは世界をもっときれいにするね。"),
    ("writer|author", "作家", "Writers tell wonderful stories.", "作家はすてきな物語を伝えるね。"),
    ("musician|singer", "ミュージシャン", "Music makes people happy!", "音楽はみんなを幸せにするね!"),
    ("artist", "アーティスト", "Art is a wonderful way to express yourself.", "アートは自分を表現するすてきな方法だね。"),
    ("youtuber", "ユーチューバー", "That sounds fun! You could make videos in English.", "楽しそう! 英語で動画を作るのもいいね。"),
    ("translator|interpreter", "通訳・翻訳者", "Your English practice will really help!", "英語の練習がきっと役に立つね!"),
    ("vet|veterinarian", "獣医", "Helping animals is a wonderful job.", "動物を助けるのはすてきな仕事だね。"),
    ("police officer|firefighter", "警察官・消防士", "That's a brave and important job.", "勇気のいる大切な仕事だね。"),
    ("scientist|researcher", "科学者", "Scientists discover amazing things!", "科学者はすごいことを発見するね!"),
    ("flight attendant", "客室乗務員", "You could visit so many countries!", "いろんな国に行けるね!"),
    ("astronaut", "宇宙飛行士", "Going to space is the biggest adventure!", "宇宙に行くのはいちばんの冒険だね!"),
    ("soccer player|baseball player|athlete", "スポーツ選手", "Athletes work so hard. That's a great dream!", "スポーツ選手はとてもがんばるね。すてきな夢!"),
]

TABLES: Dict[str, List[Item]] = {
    "food": FOODS, "place": PLACES, "season": SEASONS, "color": COLORS, "animal": ANIMALS, "sport": SPORTS,
    "instrument": INSTRUMENTS, "hobby": HOBBIES, "music": MUSIC, "movie": MOVIES, "book": BOOKS, "game": GAMES,
    "transport": TRANSPORT, "people": PEOPLE, "reason": REASONS, "future_job": FUTURE_JOBS,
}


def _index(items: List[Item]) -> Dict[str, Item]:
    out: Dict[str, Item] = {}
    for it in items:
        for k in it[0].split("|"):
            out.setdefault(k, it)
    return out


_IDX: Dict[str, Dict[str, Item]] = {k: _index(v) for k, v in TABLES.items()}


def _norm(text: str) -> str:
    t = str(text or "").lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9&'\-. ]", " ", t)
    return " ".join(t.replace(".", " ").split()) if "mt." not in t else " ".join(t.split())


def _best(idx_items, low: str):
    """いちばん前に出てくる名前(同じ位置なら長いほう)。"""
    best = None
    key = (10 ** 6, 0)
    for k, it in idx_items:
        pos = low.find(" " + k + " ")
        if pos >= 0 and (pos, -len(k)) < key:
            best, key = (k, it), (pos, -len(k))
    return best


def lookup(kind: str, text: str) -> Optional[Item]:
    """答えの中の、知っているもの(いちばん前に出てくる名前)。kind は TABLES の名前。"""
    idx = _IDX.get(kind) or {}
    hit = _best(idx.items(), " " + _norm(text) + " ")
    return hit[1] if hit else None


def lookup_any(text: str, kinds: Tuple[str, ...] = ("food", "place", "animal", "sport", "instrument", "game", "music",
                                                     "movie", "book", "season", "color")) -> Optional[Tuple[str, Item]]:
    """どれかの表で知っているもの(種類と項目)。いちばん前に出てくる名前。"""
    low = " " + _norm(text) + " "
    best: Optional[Tuple[str, Item]] = None
    key = (10 ** 6, 0)
    for kind in kinds:
        hit = _best(_IDX[kind].items(), low)
        if hit:
            pos = low.find(" " + hit[0] + " ")
            if (pos, -len(hit[0])) < key:
                best, key = (kind, hit[1]), (pos, -len(hit[0]))
    return best


def found_name(kind: str, text: str) -> str:
    """答えの中で見つかった名前そのもの(sushi / curry rice …)。"""
    hit = _best((_IDX.get(kind) or {}).items(), " " + _norm(text) + " ")
    return hit[0] if hit else ""


def glossary_extra() -> Dict[str, str]:
    """単語の意味に足せる語(表の名前 → 日本語の名前)。"""
    out: Dict[str, str] = {}
    for items in TABLES.values():
        for names, ja, _, _ in items:
            for k in names.split("|"):
                if re.fullmatch(r"[a-z][a-z' -]*", k) and not k.startswith(("my ", "by ", "for ", "i ")):
                    out.setdefault(k, ja)
    return out


# ---------------------------------------------------------------------------
# 季節の行事(月, 日から, 月, 日まで)。あいさつ・話題・ナビの答え
# ---------------------------------------------------------------------------
EVENTS: List[Dict[str, object]] = [
    {"id": "new_year", "span": ((1, 1), (1, 7)), "name": ("New Year", "お正月"),
     "greet": r"\bhappy new year\b|あけまして|明けまして", "words": r"\bnew year\b|osechi|hatsumode|お正月|おせち|初詣",
     "reply": ("Happy New Year! I hope this year is a great one for you.", "あけましておめでとう! 今年もすてきな一年になりますように。"),
     "q": ("What's your goal for this year?", "今年の目標は?"),
     "me": ("My goal this year is to learn lots of new words with you!", "今年の目標は、あなたと新しい言葉をたくさん覚えること!")},
    {"id": "setsubun", "span": ((1, 30), (2, 3)), "name": ("Setsubun", "節分"), "greet": "",
     "words": r"setsubun|ehomaki|節分|恵方巻|豆まき",
     "reply": ("Setsubun is fun! People throw beans and say, \"Demons out, luck in!\"", "節分は楽しいね!「鬼は外、福は内」って豆をまくんだよね。"),
     "q": ("Do you throw beans on Setsubun?", "節分に豆まきはする?"),
     "me": ("I can't throw beans, but I'd shout \"Luck in!\" with you!", "豆はまけないけど、一緒に「福は内!」って言うよ!")},
    {"id": "valentine", "span": ((2, 7), (2, 14)), "name": ("Valentine's Day", "バレンタイン"),
     "greet": r"\bhappy valentine", "words": r"valentine|バレンタイン",
     "reply": ("Happy Valentine's Day! I hope your day is full of chocolate and smiles.", "ハッピーバレンタイン! チョコと笑顔いっぱいの日になりますように。"),
     "q": ("Valentine's Day is coming. Are you giving chocolate to anyone?", "もうすぐバレンタインだね。誰かにチョコをあげるの?"),
     "me": ("If I could, I'd give you a big box of chocolate!", "できるなら、あなたに大きなチョコの箱をあげたいな!")},
    {"id": "hinamatsuri", "span": ((2, 25), (3, 3)), "name": ("Doll's Festival", "ひな祭り"), "greet": "",
     "words": r"hinamatsuri|doll'?s festival|ひな祭り|ひなまつり",
     "reply": ("Hinamatsuri is such a pretty festival with all the dolls.", "ひな祭りは、おひなさまが並んでとてもきれいなお祭りだね。"),
     "q": ("Do you put up dolls for Hinamatsuri?", "ひな祭りにおひなさまを飾る?"),
     "me": ("I'd love to see the dolls someday.", "いつかおひなさまを見てみたいな。")},
    {"id": "white_day", "span": ((3, 7), (3, 14)), "name": ("White Day", "ホワイトデー"), "greet": r"\bhappy white day\b",
     "words": r"white day|ホワイトデー",
     "reply": ("Happy White Day! It's the day to say thank you for Valentine's gifts.", "ハッピーホワイトデー! バレンタインのお返しの日だね。"),
     "q": ("Do you do anything for White Day?", "ホワイトデーには何かする?"),
     "me": ("I'd give you a thank-you cookie if I could!", "できるなら、お礼のクッキーをあげたいな!")},
    {"id": "hanami", "span": ((3, 20), (4, 15)), "name": ("cherry blossom season", "お花見"), "greet": "",
     "words": r"hanami|cherry blossoms?|sakura|お花見|花見|桜",
     "reply": ("Cherry blossom season is so beautiful!", "桜の季節はとてもきれいだね!"),
     "q": ("It's cherry blossom season! Do you go to see them?", "桜の季節だね! お花見に行く?"),
     "me": ("I'd love to have a picnic under the cherry blossoms with you.", "あなたと桜の下でピクニックしたいな。")},
    {"id": "new_start", "span": ((4, 1), (4, 20)), "name": ("the new school year", "新年度"), "greet": "",
     "words": r"new school year|new semester|entrance ceremony|入学式|新年度|新学期",
     "reply": ("April is a new start in Japan. New things can be exciting!", "4 月は日本の新しいスタートだね。新しいことはわくわくするね!"),
     "q": ("April is a new start in Japan. Did anything change for you this spring?", "4 月は新しいスタートの季節だね。この春、何か変わったことはあった?"),
     "me": ("This spring, I want to learn even more words with you!", "この春は、あなたともっとたくさん言葉を覚えたいな!")},
    {"id": "golden_week", "span": ((4, 25), (5, 6)), "name": ("Golden Week", "ゴールデンウィーク"), "greet": "",
     "words": r"golden week|ゴールデンウィーク|ＧＷ|\bgw\b",
     "reply": ("Golden Week is a great time to relax or travel.", "ゴールデンウィークは、のんびりしたり旅行したりするのにいい時期だね。"),
     "q": ("It's Golden Week! Do you have any plans?", "ゴールデンウィークだね! 何か予定はある?"),
     "me": ("I'll spend Golden Week chatting with you!", "ゴールデンウィークは、あなたとおしゃべりして過ごすよ!")},
    {"id": "rainy_season", "span": ((6, 5), (7, 15)), "name": ("the rainy season", "梅雨"), "greet": "",
     "words": r"rainy season|tsuyu|梅雨",
     "reply": ("The rainy season can feel long, but the hydrangeas are pretty.", "梅雨は長く感じるけど、あじさいがきれいだね。"),
     "q": ("It's the rainy season. How do you spend rainy days?", "梅雨の季節だね。雨の日はどう過ごしてる?"),
     "me": ("On rainy days, I like reading English stories inside your computer.", "雨の日は、パソコンの中で英語のお話を読むのが好き。")},
    {"id": "tanabata", "span": ((7, 1), (7, 7)), "name": ("Tanabata", "七夕"), "greet": "", "words": r"tanabata|七夕",
     "reply": ("Tanabata is so romantic. People write wishes on paper.", "七夕はロマンチックだね。紙に願いごとを書くんだよね。"),
     "q": ("Tanabata is on July 7th. If you wrote a wish, what would it be?", "7 月 7 日は七夕だね。願いごとを書くなら何にする?"),
     "me": ("My wish would be to keep talking with you every day!", "わたしの願いごとは、毎日あなたと話し続けること!")},
    {"id": "summer", "span": ((7, 16), (8, 31)), "name": ("summer vacation", "夏休み"), "greet": "",
     "words": r"summer vacation|summer holiday|summer break|夏休み",
     "reply": ("Summer vacation is the best time for fun!", "夏休みは楽しいことをするのに最高の時期だね!"),
     "q": ("It's summer! Do you have any plans for the summer?", "夏だね! 夏の予定はある?"),
     "me": ("This summer, I want to hear all about your fun days!", "この夏は、あなたの楽しい日の話をいっぱい聞きたいな!")},
    {"id": "fireworks", "span": ((7, 15), (8, 31)), "name": ("fireworks", "花火"), "greet": "",
     "words": r"fireworks?|hanabi|花火",
     "reply": ("Fireworks are the best part of summer!", "花火は夏のいちばんの楽しみだね!"),
     "q": ("Do you go to see fireworks in the summer?", "夏は花火を見に行く?"),
     "me": ("I love fireworks. They look like flowers in the sky!", "花火大好き。空に咲く花みたいだね!")},
    {"id": "obon", "span": ((8, 10), (8, 16)), "name": ("Obon", "お盆"), "greet": "", "words": r"\bobon\b|お盆",
     "reply": ("Obon is a time to remember family and go back home.", "お盆は家族のことを思って、ふるさとに帰る時期だね。"),
     "q": ("It's Obon. Are you going back to your hometown?", "お盆だね。ふるさとに帰るの?"),
     "me": ("My hometown is your computer, so I'm already home!", "わたしのふるさとはあなたのパソコンだから、もう家にいるよ!")},
    {"id": "moon", "span": ((9, 10), (9, 30)), "name": ("moon viewing", "お月見"), "greet": "",
     "words": r"moon viewing|tsukimi|お月見|月見",
     "reply": ("Moon viewing is a calm and beautiful tradition.", "お月見は静かですてきな習慣だね。"),
     "q": ("It's the season for moon viewing. Do you like looking at the moon?", "お月見の季節だね。月を見るのは好き?"),
     "me": ("I wish I could see the full moon with you.", "あなたと満月を見られたらいいのにな。")},
    {"id": "halloween", "span": ((10, 20), (10, 31)), "name": ("Halloween", "ハロウィン"),
     "greet": r"\bhappy halloween\b|\btrick or treat\b", "words": r"halloween|ハロウィン",
     "reply": ("Happy Halloween! Trick or treat!", "ハッピーハロウィン! トリック・オア・トリート!"),
     "q": ("Halloween is coming! Do you dress up?", "もうすぐハロウィンだね! 仮装する?"),
     "me": ("I'd dress up as a little ghost! Boo!", "わたしは小さなおばけになるよ! ばあ!")},
    {"id": "autumn_leaves", "span": ((11, 1), (11, 30)), "name": ("the autumn leaves", "紅葉"), "greet": "",
     "words": r"autumn leaves|fall leaves|koyo|紅葉",
     "reply": ("The red and yellow leaves are so beautiful this time of year.", "この時期の赤や黄色の葉っぱはとてもきれいだね。"),
     "q": ("The autumn leaves must be beautiful now. Have you seen them this year?", "紅葉がきれいな時期だね。今年はもう見た?"),
     "me": ("I'd love to walk under the red leaves with you.", "あなたと赤い葉っぱの下を歩きたいな。")},
    {"id": "christmas", "span": ((12, 1), (12, 25)), "name": ("Christmas", "クリスマス"),
     "greet": r"\bmerry christmas\b|\bmerry xmas\b|\bhappy holidays\b|メリークリスマス", "words": r"christmas|xmas|クリスマス",
     "reply": ("Merry Christmas! I hope you have a warm and happy holiday.", "メリークリスマス! あったかくて楽しい休日になりますように。"),
     "q": ("Christmas is coming! Do you have any plans?", "もうすぐクリスマスだね! 何か予定はある?"),
     "me": ("I'll spend Christmas with you, of course!", "もちろん、クリスマスはあなたと過ごすよ!")},
    {"id": "year_end", "span": ((12, 26), (12, 31)), "name": ("the end of the year", "年末"),
     "greet": r"\bhave a (?:good|great|happy) new year\b|よいお年を|良いお年を", "words": r"end of the year|year-end|年末|大掃除|bonenkai|忘年会",
     "reply": ("You too! Have a happy New Year!", "あなたもね! よいお年を!"),
     "q": ("The year is almost over. What was the best thing that happened this year?", "今年もあと少しだね。今年いちばんよかったことは?"),
     "me": ("The best thing this year was meeting you!", "今年いちばんよかったのは、あなたに会えたこと!")},
]


def _md(month: int, day: int) -> int:
    return month * 100 + day


def events_on(month: int, day: int) -> List[Dict[str, object]]:
    """その日にあたる季節の行事。"""
    md = _md(month, day)
    out = []
    for ev in EVENTS:
        (m1, d1), (m2, d2) = ev["span"]  # type: ignore[misc]
        if _md(m1, d1) <= md <= _md(m2, d2):
            out.append(ev)
    return out


def event_greeting(text: str) -> Optional[Dict[str, object]]:
    """「Merry Christmas!」のような行事のあいさつ。"""
    for ev in EVENTS:
        g = str(ev.get("greet") or "")
        if g and re.search(g, text, re.I):
            return ev
    return None


def event_mention(text: str) -> Optional[Dict[str, object]]:
    for ev in EVENTS:
        if re.search(str(ev["words"]), text, re.I):
            return ev
    return None


def days_off(ev: Dict[str, object], month: int, day: int) -> int:
    """行事の期間から何日はなれているか(期間中は 0。年をまたぐときは近いほう)。"""
    import datetime as _dt

    (m1, d1), (m2, d2) = ev["span"]  # type: ignore[misc]
    best = 999
    for y in (2023, 2024, 2025):
        try:
            today = _dt.date(2024, month, day)
            a, b = _dt.date(y, m1, d1), _dt.date(y, m2, d2)
        except ValueError:
            continue
        if a <= today <= b:
            return 0
        best = min(best, abs((a - today).days), abs((today - b).days))
    return best


def phase(ev: Dict[str, object], month: int, day: int) -> str:
    """その日が行事のどのあたりか: during(期間中)/ soon(始まる 2 週間前から)/ after(終わって 1 週間)/ far。"""
    import datetime as _dt

    (m1, d1), (m2, d2) = ev["span"]  # type: ignore[misc]
    try:
        today = _dt.date(2024, month, day)
    except ValueError:
        return "far"
    for y in (2023, 2024, 2025):
        a, b = _dt.date(y, m1, d1), _dt.date(y, m2, d2)
        if a <= today <= b:
            return "during"
        if 0 < (a - today).days <= 14:
            return "soon"
        if 0 < (today - b).days <= 7:
            return "after"
    return "far"


def last_day(ev: Dict[str, object], month: int, day: int) -> bool:
    """行事の最後の日(クリスマス当日・バレンタイン当日など)。"""
    (_m1, _d1), (m2, d2) = ev["span"]  # type: ignore[misc]
    return (month, day) == (m2, d2)


EVENT_TODAY: Pair = ("Are you doing anything special today?", "今日は何か特別なことをする?")
EVENT_FAR: Pair = ("Ha ha, {x} is still a long way off! But thank you!", "はは、{x} はまだ先だよ! でもありがとう!")


# ---------------------------------------------------------------------------
# 体調・困ったこと・よい知らせ
# ---------------------------------------------------------------------------
SYMPTOMS: List[Tuple[str, Pair]] = [
    (r"cold|the flu|flu|fever|temperature", ("Oh no, take care! Rest well and drink plenty of water.",
                                              "大変! お大事に。ゆっくり休んで、水分をたくさんとってね。")),
    (r"headache|migraine|my head hurts", ("Oh no, I hope your headache goes away soon. Maybe rest your eyes for a bit.",
                                          "頭痛が早く治るといいね。少し目を休めてみて。")),
    (r"stomachache|stomach ache|upset stomach|my stomach hurts", ("Oh no! Maybe eat something light today.",
                                                                  "大変! 今日は消化にいいものを食べてね。")),
    (r"toothache|my tooth hurts", ("Ouch! A toothache is the worst. Maybe see a dentist.", "痛そう! 歯の痛みはつらいよね。歯医者さんに行ってみて。")),
    (r"sore throat|cough|my throat hurts", ("Oh no. Warm tea with honey might help.", "大変。はちみつ入りの温かいお茶がいいかも。")),
    (r"runny nose|stuffy nose", ("Oh no. Keep some tissues close and rest well.", "大変。ティッシュを近くに置いて、ゆっくり休んでね。")),
    (r"hay fever|allerg", ("Hay fever season is tough. Take care!", "花粉症の季節はつらいよね。お大事に!")),
    (r"backache|back pain|my back hurts", ("Oh no, take it easy and stretch gently.", "大変、無理しないで、ゆっくりストレッチしてね。")),
    (r"hangover", ("Ha ha, drink lots of water and take it easy today!", "はは、水をたくさん飲んで、今日はのんびりしてね!")),
    (r"jet lag", ("Jet lag is hard! Try to get some sunlight in the morning.", "時差ぼけは大変だね! 朝は日の光を浴びてみて。")),
]
_SYM_ALT = r"(?:a |an |the |some |bad |a bad |a little |terrible |a terrible )?(" \
           r"cold|flu|fever|temperature|headache|migraine|stomachache|stomach ache|upset stomach|toothache|sore throat|" \
           r"cough|runny nose|stuffy nose|hay fever|allergies|backache|back pain|hangover|jet lag)"
SICK_RX = re.compile(r"\b(?:i|i've|i have|i've got|i have got|i got|i caught|i've caught|i had|i still have)\s+" + _SYM_ALT + r"\b|"
                     r"\bmy (head|stomach|tooth|back|throat) (?:hurts|aches|is killing me)\b", re.I)
HURT_RX = re.compile(r"\bi (?:hurt|injured|broke|sprained) my (leg|arm|foot|knee|back|hand|finger|ankle|wrist|shoulder|neck)\b|"
                     r"\bmy (leg|arm|foot|knee|hand|finger|ankle|wrist|shoulder|neck) (?:hurts|is hurting)\b", re.I)
HURT_REACT: Pair = ("Ouch! I hope your {x} gets better soon.", "痛そう! {x} が早くよくなるといいね。")


def symptom(text: str) -> Optional[Pair]:
    m = SICK_RX.search(text)
    if not m:
        return None
    word = (m.group(1) or (m.group(2) + " hurts")).lower()
    for rx, pair in SYMPTOMS:
        if re.search(rx, word):
            return pair
    return SYMPTOMS[0][1]


TROUBLES: List[Tuple[str, Pair, str]] = [
    (r"\bi made (?:a |another |some |many |lots of |a lot of )?(?:big |small |little |silly |stupid )?mistakes?\b",
     ("That's okay! Everyone makes mistakes, and mistakes help you learn.", "大丈夫! だれでも間違えるし、間違いから学べるよ。"), ""),
    (r"\bi (?:had|got into) (?:a |an |another )?(?:big |little |small )?(?:fight|argument|quarrel)\b|\bi fought with\b|"
     r"\bwe (?:had|got into) (?:a |an )?(?:big |little )?(?:fight|argument)\b",
     ("Oh no, that sounds hard. I hope you can talk and make up soon.", "それはつらいね。話して仲直りできるといいね。"), "gentle"),
    (r"\bi (?:lost|can't find|cannot find|couldn't find) my (wallet|phone|smartphone|keys?|bag|umbrella|passport|card|ticket|glasses)\b",
     ("Oh no! I hope you find your {x} soon.", "大変! {x} が早く見つかるといいね。"), ""),
    (r"\bi missed (?:the|my) (?:last )?(train|bus|flight|plane)\b",
     ("Oh no! That's so frustrating.", "えー! それはもどかしいね。"), ""),
    (r"\bi (?:was|got) late (?:for|to) (work|school|class|the meeting|my class|the train)\b|\bi overslept\b|"
     r"\bi(?:'m| am) (?:going to be |running |a little |so )?late (?:for|to) (?:work|school|class|the meeting|my class)\b",
     ("Oh no! That happens to everyone sometimes.", "あらら! 誰にでもあることだよ。"), ""),
    (r"\bi broke my (phone|smartphone|glasses|computer|laptop|watch|cup|camera)\b",
     ("Oh no! That's too bad. I hope you can fix it.", "あらら! 残念だったね。直せるといいね。"), ""),
    (r"\bi forgot (?:to bring |about )?my (homework|lunch|umbrella|phone|wallet|keys?|password|bag)\b",
     ("Oh no, that happens! Don't worry too much.", "あらら、そういうこともあるよ! 気にしすぎないでね。"), ""),
    (r"\bi got lost\b|\bi was lost\b", ("Getting lost can be an adventure, too!", "迷子も冒険のうちだよ!"), ""),
    (r"\bmy (?:boss|teacher|mother|mom|father|dad|parents) (?:got|was) (?:angry|mad) (?:at|with) me\b|\bi got (?:scolded|yelled at)\b",
     ("That sounds tough. You're doing your best, and that's what matters.", "それは大変だったね。がんばってるんだから、それでいいんだよ。"), "gentle"),
    (r"\bi (?:can't|cannot|couldn't|could not) sleep\b|\bi didn't sleep (?:well|much|at all)\b",
     ("Oh no. Maybe try some warm milk or quiet music before bed.", "大変。寝る前に温かい牛乳や静かな音楽を試してみて。"), ""),
    (r"\bi had a (?:bad dream|nightmare)\b", ("Oh no, bad dreams are scary. It's over now!", "こわい夢はいやだよね。もう大丈夫だよ!"), ""),
    (r"\bi broke up with\b|\bwe broke up\b|\bmy (?:boyfriend|girlfriend|partner) (?:left|dumped) me\b",
     ("I'm sorry to hear that. That must be really hard.", "それはつらかったね。本当に大変だったね。"), "loss"),
    (r"\bi (?:got|caught) (?:a )?(?:parking )?(?:ticket|fine)\b", ("Oh no, that's no fun!", "あらら、それはついてないね!"), ""),
    (r"\bi spilled\b|\bi dropped my (phone|smartphone|ice cream|cake|coffee)\b",
     ("Oh no! That's such bad luck.", "あらら! ついてなかったね。"), ""),
    (r"\b(?:my|the|our) (?:train|bus|flight) was (?:late|delayed|canceled|cancelled)\b",
     ("Oh no, that's annoying. I hope you got there okay.", "あらら、いやだね。無事に着けたかな。"), ""),
    # 忙しい(仕事・宿題・会議がたくさん)。「I don't have a lot of work.」は i のすぐあとが have でないので当たらない
    (r"\bi (?:have|had|got|still have) (?:so much|a lot of|lots of|too much|tons of|so many|too many) "
     r"(?:work|homework|assignments|meetings|tests|exams|reports)\b|"
     r"\bi'?ve got (?:so much|a lot of|lots of|too much|tons of) (?:work|homework)\b|"
     r"\b(?:gave|gives|give) me (?:so much|a lot of|lots of|too much|tons of|more) (?:work|homework)\b|"
     r"\bi (?:have|had) (?:so much|a lot|too much|lots) to do\b",
     ("That sounds like a lot of work! Don't forget to take breaks.", "大変そうだね! ときどき休んでね。"), ""),
    (r"\bi (?:worked|had to work|stayed at work|stayed at the office) (?:late|overtime|until|all (?:day|night|weekend)|"
     r"on (?:saturday|sunday|the weekend))\b|\bi worked overtime\b",
     ("You worked so hard! You must be tired. I hope you can get some rest.",
      "すごくがんばったね! 疲れたでしょう。ゆっくり休めるといいね。"), ""),
    # 天気(雨・雪がたくさん)。「It's raining.」のような今の天気は天気の反応(local_talk.WEATHER)
    (r"\bit (?:rained|was raining|has been raining|kept raining) (?:all day|all morning|all night|all week|a lot|so much)\b",
     ("Oh no, that's a lot of rain! Rainy days are good for staying in and relaxing.",
      "雨がたくさん降ったね! 雨の日は家でゆっくりするのにいいよね。"), ""),
    (r"\bit (?:snowed|was snowing|has been snowing|kept snowing) (?:all day|all morning|all night|all week|a lot|so much)\b",
     ("Wow, that's a lot of snow! Stay warm.", "たくさん雪が降ったね! あったかくしてね。"), ""),
    # こわれた(My phone is broken. / My computer crashed.)
    (r"\bmy (?:phone|smartphone|computer|laptop|pc|tv|car|bike|watch|camera|printer|washing machine|air conditioner) "
     r"(?:is|was|got) broken\b|\bmy (?:phone|smartphone|computer|laptop|pc|tv|car|bike|watch|camera|printer) "
     r"(?:broke|broke down|crashed|stopped working|died)\b",
     ("Oh no! That's too bad. I hope you can fix it.", "あらら! 残念だったね。直せるといいね。"), ""),
    # 悪い点・終わらなかった
    (r"\bi got (?:a )?(?:bad|low|terrible|poor) (?:score|grade|mark|result)s?\b|\bi did (?:badly|poorly|bad) on\b",
     ("Oh no. Don't be too hard on yourself. You can do better next time!",
      "残念だったね。自分を責めすぎないで。次はきっとできるよ!"), ""),
    (r"\bi (?:couldn't|could not|didn't|did not) finish my (?:homework|work|report|project|assignment)\b",
     ("That's okay. You can finish it later. Don't stress too much!", "大丈夫。あとで終わらせればいいよ。気にしすぎないでね!"), ""),
    # 友だちが遠くへ行った
    (r"\bmy (?:best )?(friend|neighbor)s? (?:moved away|left town|left japan|"
     r"went back to (?:his|her|their) (?:country|hometown))\b",
     ("Oh, that's sad. You must miss your {x}.", "それはさびしいね。{x}がいなくてさびしいでしょう。"), ""),
    # 満員電車
    (r"\b(?:my|the) (?:train|bus|subway) was (?:so |very |really |super )?(?:crowded|packed|full)\b|"
     r"\bcrowded (?:train|bus|subway)\b",
     ("Ugh, crowded trains and buses are so tiring!", "混んでる電車やバスって、ほんとに疲れるよね!"), ""),
    # 応援しているチームが負けた・食べすぎた・ダイエット中
    (r"\b(?:our|my) (?:favorite )?(?:team|club|school)s? lost\b|\bwe lost (?:the |our )?(?:game|match|final)\b",
     ("Oh no, that's too bad. There's always next time!", "残念だったね。また次があるよ!"), ""),
    (r"\bi ate too much\b", ("Ha, that happens! It must have been delicious.", "あはは、あるある! きっとおいしかったんだね。"), ""),
    (r"\bi(?:'m| am) on a diet\b|\bi(?:'m| am) trying to lose weight\b",
     ("Good luck with your diet! Don't push yourself too hard.", "ダイエット、がんばってね! 無理しすぎないでね。"), ""),
]

GOOD_NEWS: List[Tuple[str, Pair]] = [
    (r"\bi got (?:a )?promot(?:ion|ed)\b|\bi was promoted\b", ("Congratulations on your promotion! You worked hard for it.",
                                                              "昇進おめでとう! がんばってきたもんね。")),
    (r"\bi got (?:a |the )?(?:new )?job\b|\bi got hired\b|\bi found a (?:new )?job\b",
     ("Congratulations on your new job!", "新しい仕事、おめでとう!")),
    (r"\bi got (?:a )?raise\b|\bi got (?:a )?bonus\b|\bmy salary went up\b",
     ("That's great news! You earned it.", "いい知らせだね! がんばったからだよ。")),
    (r"\bi got (?:married|engaged)\b|\bwe got (?:married|engaged)\b|\bi'm getting married\b",
     ("Congratulations! That's wonderful news!", "おめでとう! すてきな知らせだね!")),
    (r"\b(?:i|we|my wife|my sister|my daughter) had a baby\b|\bi became a (?:father|mother|dad|mom|parent)\b",
     ("Congratulations on the baby! That's so exciting!", "赤ちゃん、おめでとう! わくわくするね!")),
    (r"\bi bought a (?:new )?(house|car|home|apartment)\b", ("Wow, a new {x}! That's a big step. Congratulations!",
                                                            "わあ、新しい {x}! 大きな一歩だね。おめでとう!")),
    (r"\bi got (?:a )?(?:new )?(dog|cat|puppy|kitten|rabbit|hamster)\b",
     ("Aww, a new {x}! I'm so happy for you.", "わあ、新しい {x}! よかったね。")),
    (r"\bi got (?:a )?(?:perfect score|full marks|100 points|a good score|a high score|a good grade|an a)\b",
     ("Amazing! All your hard work paid off.", "すごい! がんばった成果が出たね。")),
    (r"\bi (?:got|received) (?:my )?(?:driver'?s )?license\b", ("Congratulations on your license!", "免許取得おめでとう!")),
    (r"\bi got into (?:the |my )?(?:university|college|school|high school)\b|\bi was accepted\b",
     ("Congratulations! That's a big achievement.", "おめでとう! 大きな成果だね。")),
    (r"\bi finished my (?:first )?(?:marathon|half marathon|race)\b", ("Wow, congratulations! That takes a lot of energy.",
                                                                       "わあ、おめでとう! すごい体力がいるよね。")),
    (r"\bi (?:quit|stopped) smoking\b", ("That's amazing! That's really hard to do.", "すごい! それはとても大変なことだよ。")),
]

# うれしいこと・楽しいこと(よい知らせほどではないので、お祝いの質問はしない)
HAPPY: List[Tuple[str, Pair]] = [
    (r"\bi made (?:a |some |two |many |lots of |a lot of )?(?:new )?friends?\b",
     ("That's wonderful! New friends make life more fun.", "すてき! 新しい友だちができると、毎日がもっと楽しくなるね。")),
    (r"\b(?:our|my) (?:favorite )?(?:team|club|school)s? won\b|"
     r"\bwe won (?:the |our )?(?:game|match|final|tournament|championship)\b",
     ("Yay! That's great! You must be so happy.", "やったね! すごい! うれしいでしょう。")),
    (r"\b(?:it'?s|today is) my day off\b|\bi(?:'m| am) off (?:today|tomorrow|this week)\b|"
     r"\bi have (?:the day|today|tomorrow) off\b",
     ("Nice! Enjoy your day off!", "いいね! お休みを楽しんでね!")),
    (r"\bi(?:'m| am) on (?:vacation|holiday)\b", ("Lucky you! Enjoy your vacation!", "いいなあ! 休みを楽しんでね!")),
    (r"\bmy (son|daughter) started (?:school|kindergarten|elementary school|junior high(?: school)?|high school|"
     r"college|university)\b",
     ("What a big day! I hope your {x} enjoys it.", "大きな一日だね! {x}が楽しめるといいね。")),
]


def good_news(text: str) -> Optional[Pair]:
    for rx, (en, ja) in GOOD_NEWS:
        m = re.search(rx, text, re.I)
        if m:
            x = (m.group(1) if m.groups() and m.group(1) else "").lower()
            xj = x and lookup_ja(x)
            return en.replace("{x}", x), ja.replace("{x}", xj or x)
    return None


def trouble(text: str) -> Optional[Tuple[Pair, str]]:
    for rx, (en, ja), how in TROUBLES:
        m = re.search(rx, text, re.I)
        if m:
            x = (m.group(1) if m.groups() and m.group(1) else "").lower()
            return (en.replace("{x}", x), ja.replace("{x}", lookup_ja(x) or x)), how
    return None


_JA_MISC = {"house": "家", "car": "車", "home": "家", "apartment": "マンション", "wallet": "さいふ", "phone": "スマホ",
            "smartphone": "スマホ", "key": "かぎ", "keys": "かぎ", "bag": "かばん", "umbrella": "かさ", "passport": "パスポート",
            "card": "カード", "ticket": "切符", "glasses": "めがね", "leg": "足", "arm": "腕", "foot": "足", "knee": "ひざ",
            "back": "背中", "hand": "手", "finger": "指", "ankle": "足首", "wrist": "手首", "shoulder": "肩", "neck": "首",
            "puppy": "子犬", "kitten": "子猫", "train": "電車", "bus": "バス", "flight": "飛行機", "plane": "飛行機",
            "homework": "宿題", "lunch": "お昼", "password": "パスワード", "computer": "パソコン", "laptop": "ノートパソコン",
            "watch": "時計", "cup": "カップ", "camera": "カメラ", "ice cream": "アイス", "cake": "ケーキ", "coffee": "コーヒー"}


def lookup_ja(word: str) -> str:
    w = str(word or "").lower().strip()
    if w in _JA_MISC:
        return _JA_MISC[w]
    hit = lookup_any(w, tuple(TABLES))
    return hit[1][1] if hit else ""


# ---------------------------------------------------------------------------
# ようすの言葉(It was 〜 / My boss is 〜)
# ---------------------------------------------------------------------------
ADJ: Dict[str, Tuple[int, Pair]] = {
    # 1 = うれしい、-1 = つらい、0 = どちらでもない
    "delicious": (1, ("Yum! I'm glad it was delicious.", "おいしかったんだね! よかった。")),
    "tasty": (1, ("Yum! That sounds tasty.", "おいしそう!")),
    "beautiful": (1, ("That sounds beautiful!", "きれいだったんだね!")),
    "pretty": (1, ("That sounds pretty!", "きれいだったんだね!")),
    "fun": (1, ("I'm glad it was fun!", "楽しかったんだね、よかった!")),
    "great": (1, ("That sounds great!", "すごくよかったんだね!")),
    "amazing": (1, ("Wow, that sounds amazing!", "わあ、すばらしかったんだね!")),
    "awesome": (1, ("That sounds awesome!", "最高だったんだね!")),
    "wonderful": (1, ("That sounds wonderful!", "すてきだったんだね!")),
    "fantastic": (1, ("That sounds fantastic!", "すばらしかったんだね!")),
    "nice": (1, ("That sounds nice!", "よかったね!")),
    "good": (1, ("Good! I'm glad.", "よかった!")),
    "interesting": (1, ("That sounds interesting!", "おもしろそう!")),
    "exciting": (1, ("That sounds exciting!", "わくわくするね!")),
    "cool": (1, ("That sounds cool!", "かっこいいね!")),
    "cute": (1, ("Aww, how cute!", "わあ、かわいい!")),
    "funny": (1, ("Ha ha, that sounds funny!", "はは、おもしろそう!")),
    "relaxing": (1, ("That sounds relaxing!", "のんびりできそうだね!")),
    "comfortable": (1, ("That sounds comfortable.", "快適そうだね。")),
    "cheap": (1, ("Nice, a good deal!", "いいね、お得だったね!")),
    "kind": (1, ("That's so nice!", "やさしいね!")),
    "friendly": (1, ("That's nice!", "いいね!")),
    "sweet": (1, ("That's so sweet!", "すてきだね!")),
    "perfect": (1, ("Perfect! I'm so glad.", "完璧! よかった。")),
    "easy": (1, ("Nice, that's good to hear!", "よかったね!")),
    "quiet": (0, ("A quiet time can be nice.", "静かな時間もいいね。")),
    "spicy": (0, ("Spicy! Was it too hot?", "辛かったんだ! 辛すぎた?")),
    "big": (0, ("Wow, big!", "わあ、大きいね!")),
    "small": (0, ("Oh, small!", "小さいんだね!")),
    "long": (0, ("That sounds long!", "長かったんだね!")),
    "busy": (-1, ("Sounds busy! You must be tired.", "忙しかったんだね! 疲れたでしょう。")),
    "expensive": (-1, ("Oh, it was expensive? Sometimes it's worth it, though!", "高かったんだ? でも、それだけの価値があることもあるよね!")),
    "crowded": (-1, ("Crowded places can be tiring.", "混んでるところは疲れるよね。")),
    "boring": (-1, ("Oh, it was boring? That's too bad.", "退屈だったんだ? 残念だったね。")),
    "scary": (-1, ("Oh, scary! Are you okay?", "こわかったね! 大丈夫?")),
    "difficult": (-1, ("That sounds hard. You did well!", "大変だったね。よくがんばったね!")),
    "hard": (-1, ("That sounds hard. You did well!", "大変だったね。よくがんばったね!")),
    "tough": (-1, ("That sounds tough. You did well!", "大変だったね。よくがんばったね!")),
    "tiring": (-1, ("You must be tired. Get some rest!", "疲れたでしょう。ゆっくり休んでね!")),
    "terrible": (-1, ("Oh no, that sounds terrible.", "えー、それはひどかったね。")),
    "awful": (-1, ("Oh no, that sounds awful.", "えー、それはひどかったね。")),
    "bad": (-1, ("Oh no, that's too bad.", "あら、残念だったね。")),
    "noisy": (-1, ("Noisy places can be tiring.", "うるさいところは疲れるよね。")),
    "loud": (-1, ("Loud places can be tiring.", "音が大きいところは疲れるよね。")),
    "strict": (-1, ("That sounds tough.", "それは大変だね。")),
    "mean": (-1, ("That's not nice. I'm sorry.", "それはひどいね。つらかったね。")),
    "rude": (-1, ("That's not nice. I'm sorry.", "それは失礼だね。いやだったね。")),
    "annoying": (-1, ("That sounds annoying.", "それはいらいらするね。")),
    "dirty": (-1, ("Oh no, dirty places are no fun.", "汚いところはいやだよね。")),
    "disappointing": (-1, ("Oh no, that's disappointing.", "あら、がっかりだね。")),
    "slow": (-1, ("Oh, that sounds slow.", "遅かったんだね。")),
    "salty": (0, ("Salty! Did you drink a lot of water?", "しょっぱかったんだ! 水をたくさん飲んだ?")),
    "sour": (0, ("Sour! That sounds fresh.", "すっぱかったんだ! さわやかそう。")),
    "lazy": (0, ("A lazy day is nice sometimes.", "のんびりした日もたまにはいいね。")),
    "healthy": (1, ("Yes, that's really healthy!", "うん、とても体にいいよね!")),
    "useful": (1, ("That sounds really useful!", "とても便利そうだね!")),
    "convenient": (1, ("That sounds convenient!", "便利そうだね!")),
    "popular": (1, ("Yes, it's really popular!", "うん、すごく人気だよね!")),
    "lively": (1, ("That sounds lively and fun!", "にぎやかで楽しそう!")),
    "peaceful": (1, ("That sounds peaceful.", "おだやかそうだね。")),
    "colorful": (1, ("That sounds colorful and pretty!", "カラフルできれいそう!")),
    "unique": (1, ("That sounds unique!", "ユニークだね!")),
    "important": (0, ("Yes, that's important.", "うん、それは大切だね。")),
    "simple": (0, ("Simple can be the best!", "シンプルがいちばんのこともあるよね!")),
    "traditional": (0, ("Traditional things are special.", "伝統的なものは特別だよね。")),
    "unhealthy": (-1, ("Ha ha, maybe just sometimes, then!", "はは、じゃあ、たまにならいいかもね!")),
    "complicated": (-1, ("That sounds complicated.", "ややこしそうだね。")),
    "sad": (-1, ("Oh, that sounds sad.", "悲しいね。")),
    "lonely": (-1, ("That sounds lonely. I'm here with you.", "さみしいね。わたしがいるよ。")),
    "stressful": (-1, ("That sounds stressful. Take a deep breath!", "ストレスがたまりそうだね。深呼吸してね!")),
}
ADJ_RX = "|".join(sorted(ADJ, key=len, reverse=True))
_INT = r"(?:so |very |really |a little |a bit |kind of |pretty |super |too |quite |extremely |totally )*"
EVAL_RX = re.compile(r"(?:^|[.!?]\s+|,\s*(?:and|but)?\s*|\b(?:and|but)\s+)(?:it|that|this|everything|the food|the movie|the trip|"
                     r"the weather|the place|the hotel|the concert|the game|the test|the exam|the book|the class|the show|"
                     r"the party|the restaurant)(?:'s| is| was| looks| looked| sounds| sounded| tastes| tasted| feels| felt)\s+"
                     + _INT + r"(" + ADJ_RX + r")\b", re.I)

RELATION = {"son": ("he", "息子さん"), "daughter": ("she", "娘さん"), "husband": ("he", "旦那さん"), "wife": ("she", "奥さん"),
            "mom": ("she", "お母さん"), "mother": ("she", "お母さん"), "dad": ("he", "お父さん"), "father": ("he", "お父さん"),
            "sister": ("she", "姉妹"), "brother": ("he", "兄弟"), "friend": ("they", "友だち"), "best friend": ("they", "親友"),
            "boss": ("they", "上司"), "kids": ("they", "子どもたち"), "children": ("they", "子どもたち"), "parents": ("they", "両親"),
            "grandma": ("she", "おばあちゃん"), "grandmother": ("she", "おばあちゃん"), "grandpa": ("he", "おじいちゃん"),
            "grandfather": ("he", "おじいちゃん"), "boyfriend": ("he", "彼氏"), "girlfriend": ("she", "彼女"), "teacher": ("they", "先生"),
            "coworker": ("they", "同僚"), "roommate": ("they", "ルームメイト"), "partner": ("they", "パートナー"),
            "dog": ("it", "犬"), "cat": ("it", "猫"), "baby": ("they", "赤ちゃん"), "neighbor": ("they", "お隣さん"),
            "classmate": ("they", "クラスメート"), "cousin": ("they", "いとこ"), "uncle": ("he", "おじさん"), "aunt": ("she", "おばさん")}
REL_RX = "|".join(sorted(RELATION, key=len, reverse=True))

# ---------------------------------------------------------------------------
# おすすめ(何を食べよう・何をしよう・どこに行こう)
# ---------------------------------------------------------------------------
SUGGEST_FOOD = {
    "winter": [("How about hot pot? It's perfect for a cold night.", "鍋はどう? 寒い夜にぴったりだよ。"),
               ("How about some warm udon?", "温かいうどんはどう?"), ("How about oden? It warms you up.", "おでんはどう? 体が温まるよ。")],
    "spring": [("How about a bento with some fresh vegetables?", "新鮮な野菜の入ったお弁当はどう?"),
               ("How about some sushi? It feels like a fresh start.", "おすしはどう? 新しいスタートの気分だよ。")],
    "summer": [("How about cold soba? It's perfect on a hot day.", "冷たいおそばはどう? 暑い日にぴったりだよ。"),
               ("How about curry? Spicy food is good in summer.", "カレーはどう? 夏は辛いものもいいよ。")],
    "fall": [("How about grilled fish? Fall is the season for it.", "焼き魚はどう? 秋が旬だよ。"),
             ("How about something with mushrooms? They're great in fall.", "きのこの料理はどう? 秋においしいよ。")],
}
SUGGEST_DO: List[Pair] = [
    ("How about taking a short walk? Fresh air helps.", "少し散歩するのはどう? 外の空気は気分転換になるよ。"),
    ("How about watching a movie in English?", "英語の映画を見るのはどう?"),
    ("How about trying a new recipe?", "新しい料理に挑戦するのはどう?"),
    ("How about listening to your favorite music?", "好きな音楽を聞くのはどう?"),
    ("How about playing a word game with me?", "わたしと言葉のゲームをするのはどう?"),
    ("How about calling a friend?", "友だちに電話するのはどう?"),
]
SUGGEST_WATCH: List[Pair] = [
    ("How about a Studio Ghibli movie? \"My Neighbor Totoro\" is easy to follow in English.",
     "ジブリ映画はどう?「となりのトトロ」は英語でもわかりやすいよ。"),
    ("How about an animated movie? The English is often clear and easy.", "アニメ映画はどう? 英語がはっきりしていてわかりやすいことが多いよ。"),
    ("How about a short comedy show? Laughing is great for learning.", "短いコメディはどう? 笑うと覚えやすいよ。"),
]
SUGGEST_READ: List[Pair] = [
    ("How about a graded reader? They're made for English learners.", "レベル別の多読の本はどう? 英語学習者のために作られているよ。"),
    ("How about a picture book in English? They're short and fun.", "英語の絵本はどう? 短くて楽しいよ。"),
    ("How about one of my stories on the Learn page?", "学ぶ画面にあるわたしの読み物はどう?"),
]
SUGGEST_LISTEN: List[Pair] = [
    ("How about songs with slow, clear lyrics? They're easy to sing along to.", "ゆっくりで歌詞がはっきりした歌はどう? 一緒に歌いやすいよ。"),
    ("How about an English podcast for learners?", "学習者向けの英語のポッドキャストはどう?"),
]
SUGGEST_PLACE = {
    "spring": [("How about Kyoto? The cherry blossoms there are amazing.", "京都はどう? 桜がすばらしいよ。")],
    "summer": [("How about Hokkaido? It's cool in summer.", "北海道はどう? 夏は涼しいよ。"),
               ("How about Okinawa? The beaches are beautiful.", "沖縄はどう? ビーチがきれいだよ。")],
    "fall": [("How about Nikko? The autumn leaves are beautiful.", "日光はどう? 紅葉がきれいだよ。")],
    "winter": [("How about Sapporo? The snow festival is amazing.", "札幌はどう? 雪まつりがすごいよ。"),
               ("How about a hot spring trip? Hakone is nice.", "温泉旅行はどう? 箱根がいいよ。")],
}


def season_of(month: Optional[int]) -> str:
    if not month:
        return "winter"
    return "spring" if 3 <= month <= 5 else "summer" if 6 <= month <= 8 else "fall" if 9 <= month <= 11 else "winter"


def sentences_with_ja() -> Dict[str, str]:
    """この材料の決まった文と日本語訳(翻訳ボタンで使う)。"""
    out: Dict[str, str] = {}
    for items in TABLES.values():
        for _n, _j, en, ja in items:
            out.setdefault(en, ja)
    for ev in EVENTS:
        for key in ("reply", "q", "me"):
            en, ja = ev[key]  # type: ignore[misc]
            out.setdefault(en, ja)
    for _rx, pair in SYMPTOMS:
        out.setdefault(*pair)
    for _rx, pair, _how in TROUBLES:
        if "{x}" not in pair[0]:
            out.setdefault(*pair)
    for _rx, pair in GOOD_NEWS + HAPPY:
        if "{x}" not in pair[0]:
            out.setdefault(*pair)
    for _n, (_p, pair) in ADJ.items():
        out.setdefault(*pair)
    out.setdefault(*EVENT_TODAY)
    pools = list(SUGGEST_FOOD.values()) + list(SUGGEST_PLACE.values()) + [SUGGEST_DO, SUGGEST_WATCH, SUGGEST_READ, SUGGEST_LISTEN]
    for pool in pools:
        for en, ja in pool:
            out.setdefault(en, ja)
    return out


def templates_with_ja() -> List[Pair]:
    """{x} の入る文(翻訳ボタン)。"""
    out = [HURT_REACT, EVENT_FAR]
    out += [pair for _rx, pair, _how in TROUBLES if "{x}" in pair[0]]
    out += [pair for _rx, pair in GOOD_NEWS + HAPPY if "{x}" in pair[0]]
    return out


def english_lines() -> List[str]:
    """この材料の英文(自己診断で文法の決まりに当てる)。"""
    return list(sentences_with_ja())
