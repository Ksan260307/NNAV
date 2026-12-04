"""ローカル版のナビ: LLM(Claude)を使わずに話す相手。LLM と同じメソッドを持つ。

    python talk_main.py --local

  stream_reply  決まりで返事を作る。ナビの指示文(成長段階・できること・口調・気分・親しさ・覚えていること・
                お祝い・予定・ほめること・時刻…)を読み(_context)、次の順に組み立てる:
                ゲームの途中 → 日本語 → 別れ → お祝い・あいさつ → 頼みごと(ジョーク・クイズ・しりとり・言い方・意味…)
                → 雑談(お礼・おわび・ほめ言葉…)→ ナビへの質問 → 発言への反応(気持ち・したこと・予定・好き嫌い…)
                → はい/いいえ → 言い直し・ヒント → ほめる・フレーズ・挑戦 → 質問(1 つ)
                文にはすべて日本語訳がつく(翻訳ボタンで訳せる)。成長段階に合わせて、できることを増やす
  reflect       間違いは grammar.py の決まりで見つける。名前・住まい・好きなもの・誕生日・できることなどは文の形から覚える
  sleep         今日の話を短くまとめ、話題に合った夢を見る
  translate     返事のキャッシュ・教材・決まった文・枠つきの文から訳す(local_ja.py)
  coach ほか    学習画面(英作文の添削・ロールプレイ・ふり返り)は local_teach.py

会話の流れ(聞いた質問・話題・ゲーム・訳)は attach したナビのフォルダの local_state.json に保存する。
Claude ほど自由には話せないが、インターネットもサブスクリプションもいらない。
"""

from __future__ import annotations

import os
import random
import re
import threading
import zlib
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from . import grammar
from . import learn_content as lc
from . import local_ja as lj
from . import local_talk as lt
from . import local_teach
from . import memory_rules as rules
from .journal import atomic_write_json, read_json
from .llm import (AskAnswer, CoachResult, Correction, DebriefResult, DrillSet, FactItem, FactRef, NaviStimulus,
                  ReadingPassage, Reflection, RetellResult, SleepResult)

Pair = Tuple[str, str]
FEELINGS = lt.FEELINGS                 # 前からの名前(気持ちへの返事)
STATE_FILE = "local_state.json"
STATE_VERSION = 1
PHRASE_EVERY = 4                       # フレーズを教える間隔(往復)
POSITIVE = ("fun", "great", "happy", "good", "love", "nice", "awesome", "amazing", "excited", "enjoy", "like",
            "wonderful", "glad", "best", "beautiful", "delicious", "relaxed", "proud", "lucky", "perfect")
NEGATIVE = ("sad", "tired", "bad", "terrible", "angry", "boring", "sick", "hate", "worried", "nervous", "stressed",
            "lonely", "upset", "awful", "hard", "difficult", "scared", "frustrated", "disappointed", "worst")

# 練習中のミスの形を正しく使えたか(決まりで見つけられるものだけ)
_PEOPLE = r"(?:he|she|my (?:mother|father|mom|dad|sister|brother|friend|wife|husband|son|daughter|boss))"
CORRECT_USES: List[Tuple[str, "re.Pattern[str]"]] = [
    ("third-person -s", re.compile(r"\b" + _PEOPLE + r" (?:likes|goes|plays|works|lives|has|does|watches|eats|wants|"
                                   r"loves|studies|makes)\b", re.I)),
    ("past tense", re.compile(r"\b(?:went|played|watched|ate|saw|did|had|made|bought|visited|enjoyed|studied|worked)\b"
                              r".*\b(?:yesterday|last (?:night|week|weekend|month|year)|ago)\b", re.I)),
    ("future (will / going to)", re.compile(r"\b(?:I'll|I will|I'm going to|I am going to) [a-z]+", re.I)),
    ("present perfect", re.compile(r"\b(?:I've|I have) (?:been|seen|visited|tried|eaten|done|had|never)\b", re.I)),
    ("comparatives", re.compile(r"\b(?:[a-z]+er|more [a-z]+) than\b", re.I)),
]
# 予定の結果を話した(「うまくいった」「受かった」など)
OUTCOME = re.compile(r"\b(?:went (?:well|great|ok|okay|badly|fine)|it was (?:great|good|fine|ok|okay|bad|terrible|fun)|"
                     r"I (?:passed|failed|got the job|won|lost)|(?:it|that) (?:didn't|did not) go well)\b", re.I)

# ---------------------------------------------------------------------------
# エンジンの言い回し(英語, 日本語)。{x} などの入る文は翻訳ボタンでも訳せるように local_ja に登録する
# ---------------------------------------------------------------------------
S: Dict[str, Pair] = {
    "how_today": ("How are you today?", "今日の調子はどう?"),
    "how_today_easy": ("Are you good today?", "今日は元気?"),
    "name_q": ("What's your name?", "あなたの名前は?"),
    "name_q_easy": ("What is your name?", "名前は何ていうの?"),
    "unsure": ("Sorry, I didn't catch that. Could you say it again?", "ごめんね、よく聞き取れなかった。もう一度言ってくれる?"),
    "simpler": ("Sorry about that! Let me say it more simply:", "ごめんね! もっと簡単に言うね:"),
    "try_easier": ("Sorry! Let's try something easier.", "ごめんね! もっと簡単なのにしよう。"),
    "easier_ok": ("Sure, I'll use easier words.", "わかった、簡単な言葉で話すね。"),
    "harder_ok": ("Okay! I'll use some richer words.", "わかった! 少し難しい言葉も使うね。"),
    "why": ("I'm just curious! I like learning about you.", "気になっただけだよ! あなたのことを知るのが好きなんだ。"),
    "mean_tip": ("Good question! Try the translate button under my message to see it in Japanese.",
                 "いい質問! わたしの発言の下の翻訳ボタンで、日本語が見られるよ。"),
    "mean_praise": ("Asking \"What does that mean?\" is a great way to learn, by the way.",
                    "ちなみに「What does that mean?」と聞くのは、とてもいい勉強法だよ。"),
    "look_forward": ("I look forward to talking again!", "また話せるのを楽しみにしてるね!"),
    "celebrate": ("Guess what? I feel like I've grown a little, thanks to our talks!",
                  "あのね、あなたと話してきたおかげで、少し成長できた気がするんだ!"),
    "star": ("I feel like our bond keeps getting deeper. Thank you for always being here!",
             "わたしたちのきずなが、どんどん深まってる気がする。いつもありがとう!"),
    "warm": ("It's always nice talking with you.", "あなたと話すのはいつも楽しいな。"),
    "bday_wish": ("I hope you have a wonderful day!", "すてきな一日になりますように!"),
    "bday_late": ("Sorry I'm a little late!", "ちょっと遅れてごめんね!"),
    "check_ok": ("That looks good to me! Nice job.", "いいと思うよ! よくできました。"),
    "check_note": ("I can only check common mistakes, though.", "よくある間違いしか確かめられないけどね。"),
    "check_none": ("Sure! Say something in English, and I'll check it.", "いいよ! 何か英語で言ってみて。確かめるね。"),
    "chain_start": ("Let's play word chain! I'll start.", "しりとりをしよう! わたしから始めるね。"),
    "chain_used": ("That word was already used! Try another one.", "その言葉はもう出たよ! ほかの言葉にしてね。"),
    "chain_lose": ("Hmm, I can't think of a word... You win! Great job.", "うーん、思いつかない… あなたの勝ち! すごいね。"),
    "chain_end": ("That was fun! Let's stop the game here.", "楽しかった! ゲームはここまでにしよう。"),
    "chain_need": ("Say one English word!", "英語の言葉を 1 つ言ってね!"),
    "game_stop": ("Okay, let's stop the game. That was fun!", "わかった、ゲームはおしまい。楽しかった!"),
    "quiz_more": ("Want another one?", "もう 1 問やる?"),
    "quiz_bye": ("Okay! That was a good quiz.", "わかった! いいクイズだったね。"),
    "nice": ("Nice!", "いいね!"),
    "try_say": ("Try saying it!", "言ってみて!"),
    "ja_unknown": ("Hmm, I don't know that one yet. Try saying it in English in your own words!",
                   "うーん、それはまだ知らないんだ。自分の言葉で英語にしてみて!"),
    "late": ("It's late! Don't stay up too late.", "もう遅いね! 夜ふかししすぎないでね。"),
    "yawn": ("*Yawn*... sorry, I'm a little sleepy.", "ふわぁ… ごめん、ちょっと眠いんだ。"),
    "me_chat": ("Me? I'm just happy to chat with you!", "わたし? あなたと話せるだけでうれしいよ!"),
    "and_you_how": ("I'm doing well too, thanks!", "わたしも元気だよ、ありがとう!"),
    "like_it": ("Me too! It's great, right?", "わたしも! いいよね?"),
    "yes_can": ("Yes, I can! Let's do it together.", "うん、できるよ! 一緒にやろう。"),
    "good_choice": ("Great choice!", "いいね!"),
    "tell_more": ("Tell me more!", "もっと聞かせて!"),
    "where_go": ("Where do you want to go?", "どこに行きたいの?"),
    "yum": ("Yum! That sounds good.", "おいしそう! いいね。"),
    "good_day": ("That sounds like a great day!", "いい一日だったみたいだね!"),
    "bad_day": ("Oh no, that sounds like a tough day.", "あら、大変な一日だったみたいだね。"),
    "what_do": ("What did you do?", "何をしたの?"),
    "what_happened": ("What happened?", "何があったの?"),
    "remember": ("Got it, I'll remember that.", "わかった、覚えておくね。"),
    "big_change": ("That's a big change!", "大きな変化だね!"),
    "thanks_tell": ("Thanks for telling me.", "教えてくれてありがとう。"),
    "ask_me": ("You can ask me anything, too!", "わたしに何か聞いてもいいよ!"),
    "great_job": ("Great job!", "すごいね!"),
    "proud": ("I'm proud of you!", "誇らしいよ!"),
    "hello_again": ("Hi again!", "また会えたね!"),
    "fun_today": ("It was fun talking today.", "今日は話せて楽しかった。"),
    "not_sure_q": ("No problem! Let's try another one.", "大丈夫! ほかの質問にしよう。"),
}
TEMPLATES: List[Pair] = [
    ("Oh, you live in {x}! Do you like living there?", "へえ、{x} に住んでるんだね! 住み心地はどう?"),
    ("Oh, you're from {x}! What's it like there?", "へえ、{x} 出身なんだね! どんな所?"),
    ("Oh, you don't like {x} anymore? Got it.", "{x} はもう好きじゃないんだね? わかった。"),
    ("Oh, you quit your {x}? That's a big change!", "{x} をやめたんだ? 大きな変化だね!"),
    ("Oh, you're {x} years old! Thanks for telling me.", "{x} 歳なんだね! 教えてくれてありがとう。"),
    ("Oh, your birthday is {x}! I'll remember that.", "誕生日は {x} なんだね! 覚えておくね。"),
    ("Oh, you have {x} {w}? Good luck! I'm sure you'll do great.", "{x} があるんだね? がんばって! きっとうまくいくよ。"),
    ("Oh, you have {x} {w}? Have fun!", "{x} があるんだね? 楽しんでね!"),
    ("Oh, you have {x} {w}? Tell me more!", "{x} があるんだね? もっと聞かせて!"),
    ("Oh, {x}?", "「{x}」ってこと?"),
    ("Hello, {n}!", "こんにちは、{n}!"),
    ("Shall we talk about {x}?", "{x} の話をしない?"),
    ("I was just thinking about {x}. Do you like {x} too?", "ちょうど {x} のことを考えてたんだ。あなたも {x} は好き?"),
    ("Hint: it starts with \"{x}\".", "ヒント:「{x}」で始まるよ。"),
    ("Wait, \"{w}\" doesn't start with \"{x}\"! Try again.", "あれ、「{w}」は「{x}」で始まってないよ! もう一度。"),
    ("Tip: say \"{x}\" instead of \"{w}\".", "ヒント:「{w}」ではなく「{x}」と言います。"),
    ("You can say \"{x}\" instead of \"{w}\".", "「{w}」ではなく「{x}」と言えるよ。"),
    ("It's {x} now.", "いまは {x} だよ。"),
    ("Today is {x}.", "今日は {x} だよ。"),
    ("How is your {x}?", "{x} は元気?"),
    ("Do you still like {x}?", "いまも {x} は好き?"),
    ("Have you had {x} lately?", "最近 {x} を食べた?"),
    ("How's work these days?", "最近、仕事はどう?"),
    ("How's the weather in {x} today?", "今日の {x} の天気はどう?"),
    ("Last time, we talked about {x}. Anything new?", "前回は {x} の話をしたね。何か新しいことはあった?"),
    ("By the way, \"{w}\" is \"{x}\" in English.", "ちなみに「{w}」は英語で「{x}」だよ。"),
    ("We've talked on {n} different days now. Your English is getting better!",
     "もう {n} 日も話したね。あなたの英語、上達してきてるよ!"),
    ("Here's a joke: {x}", "ジョークを 1 つ: {x}"),
    ("You could also say \"{x}\"", "「{x}」とも言えるよ"),
    ("Me? {x}", "わたし? {x}"),
]
lj.register(S.values())
lj.register_templates(TEMPLATES)

# 気持ち・調子の言葉(打ち消し・過去も)
_INTENS = r"(?:so |very |really |a little |a bit |kind of |pretty |super |quite |too |extremely |totally |a little bit )*"
_FEEL = re.compile(r"\bi(?:'m| am| feel| felt| was| got| get)\s+(not\s+)?" + _INTENS + r"(" + lt.FEEL_RX + r")\b(?! at\b| with\b| to\b)",
                   re.I)
_FEEL_NOT = re.compile(r"\bi (?:don't|do not|didn't) feel " + _INTENS + r"(" + lt.FEEL_RX + r")\b", re.I)
_SOSO = re.compile(r"\bso[- ]so\b", re.I)
_NOTBAD = re.compile(r"\bnot (?:too |so )?bad\b", re.I)
_OTHER_SICK = re.compile(r"\bmy ([a-z]+(?: [a-z]+)?) (?:is|was|got|has been|feels) (?:sick|ill|in the hospital|not feeling well|"
                         r"not well)\b", re.I)
_OTHER_LOSS = re.compile(r"\bmy ([a-z]+(?: [a-z]+)?) (?:died|passed away)\b", re.I)
_END = r"(?=[.!?,;]|$| yesterday| last | this | with | and | but | because | so | when | after | before | on | at the " \
       r"| for the | today| tonight| ago| every| again| all day| together)"
_PAST = re.compile(r"\b(?:i|we) (?:just |also |finally |really |actually |even )?(" + lt.PAST_RX + r") ([\w' -]{1,40}?)" + _END,
                   re.I)
_PAST_SKIP = re.compile(r"^(?:up|home|back|to bed|tired|sick|better|worse|married|lost|angry|ready|used|it|that|this|"
                        r"a mistake|mistakes|friends with|a lot|so|very|too|no|nothing|some sleep)\b", re.I)
_DAY_QUALITY = re.compile(r"^(?:a |an )?(?:really |very |so )?(great|good|nice|fun|wonderful|lovely|bad|hard|tough|busy|long|"
                          r"terrible|relaxing|quiet|lazy) (?:time|day|week|weekend|night|morning)$", re.I)
_PLAN = re.compile(r"\b(?:i|we)('m going to| am going to| are going to|'re going to| will|'ll| want to| plan to|'d like to|"
                   r" would like to| have to| need to| hope to|'m planning to| am planning to) ([\w' -]{2,40}?)"
                   r"(?=[.!?,;]|$| because| but| so | and | tomorrow| next | this | tonight| on | at | with | someday| soon)",
                   re.I)
_HAVE_EVENT = re.compile(r"\b(?:i|we) (?:have|'ve got|have got) (?:a |an |my |our )?([\w' -]{2,30}?) "
                         r"(tomorrow|tonight|next (?:week|month|weekend|year|monday|tuesday|wednesday|thursday|friday|"
                         r"saturday|sunday)|this (?:week|weekend|month|afternoon|evening)|on (?:mon|tues|wednes|thurs|fri|"
                         r"satur|sun)day|later today|soon)\b", re.I)
_NOW = re.compile(r"\bi(?:'m| am) (?:just |now |currently |still )?([a-z]+ing)\b([\w' -]{0,30}?)"
                  r"(?=[.!?,;]|$| because| but| and | with | right now| now)", re.I)
_NOT_ING = {"going", "boring", "interesting", "exciting", "amazing", "tiring", "relaxing", "annoying", "confusing",
            "surprising", "disappointing", "embarrassing", "frightening", "nothing", "something", "everything",
            "anything", "morning", "evening", "feeling", "being", "willing"}
_LIKE = re.compile(r"\b(?:i|we) (?:really |also |just |kind of |totally |still )?(like|love|enjoy|adore|am into|'m into|"
                   r"am a fan of|'m a fan of|am a big fan of|'m a big fan of) ([\w' -]{2,40}?)"
                   r"(?=[.!?,;]|$| because| but| and | so | when | with | too| a lot| very much| more)", re.I)
_DISLIKE = re.compile(r"\b(?:i|we) (?:really )?(?:don't|do not|didn't|did not) (?:really |much )?(?:like|love|enjoy) "
                      r"([\w' -]{2,40}?)(?=[.!?,;]|$| because| but| and | so | very much| anymore| any more)|"
                      r"\b(?:i|we) (?:hate|can't stand|dislike) ([\w' -]{2,40}?)(?=[.!?,;]|$| because| but| and )|"
                      r"\bi(?:'m| am) not (?:a (?:big )?fan of|into) ([\w' -]{2,40}?)(?=[.!?,;]|$| because| but| and )", re.I)
_FAV = re.compile(r"\bmy favou?rite ([a-z]+(?: [a-z]+)?) (?:is|are) ([\w' -]{2,40}?)(?=[.!?,;]|$| because| but| and )", re.I)
_OPINION = re.compile(r"^(?:i think|i believe|in my opinion|i feel like|personally|i guess)\b", re.I)
_CAN = re.compile(r"\bi can (?:also |really |even )?(?!not\b)([a-z][\w' -]{1,30}?)(?=[.!?,;]|$| well| very| a little| because| but| and )",
                  re.I)
_CANT = re.compile(r"\bi (?:can't|cannot|can not) ([a-z][\w' -]{1,30}?)(?=[.!?,;]|$| well| very| because| but| and )", re.I)
_BEEN = re.compile(r"\bi(?:'ve| have) (?:already |just )?been to ([\w' -]{2,40}?)(?=[.!?,;]|$| before| twice| once| many| "
                   r"\d| last| with| and )", re.I)
_NEVER = re.compile(r"\bi(?:'ve| have) never ([\w' -]{2,40}?)(?=[.!?,;]|$| before| but| and )", re.I)
_PET = re.compile(r"\b(?:i|we) (?:have|has|have got|'ve got) (?:a |an |one |two |three |four |\d+ |some )?(?:little |cute |small |"
                  r"big |pet |old )?(" + "|".join(lt.PET_WORDS) + r")(?:s|es)?\b", re.I)
_FAMILY = re.compile(r"\b(?:i|we) (?:have|'ve got|have got) ((?:a|an|one|two|three|four|\d+) (?:little |older |younger |big |baby "
                     r"|twin )?(?:brothers?|sisters?|sons?|daughters?|kids?|child|children|twins|grandchildren|grandchild|"
                     r"grandsons?|granddaughters?))\b", re.I)
_LIVE = re.compile(r"\b(?:i|we) live in ([A-Z][\w-]*(?: [A-Z][\w-]*)*)")
_FROM = re.compile(r"\bI(?:'m| am) from ([A-Z][\w-]*(?: [A-Z][\w-]*)*)")
_WORK_AT = re.compile(r"\b(?:i|we) work (?:at|for|in) ([\w&' -]{2,40}?)(?=[.!?,;]|$| as | and | but | because )", re.I)
_JOB = re.compile(r"\bi(?:'m| am) (?:a |an )(" + "|".join(sorted(lt.JOBS, key=len, reverse=True)) + r")\b|"
                  r"\bi work as (?:a |an )?([a-z][\w -]{2,30}?)(?=[.!?,;]|$| at | for | in | and )", re.I)
_STUDY = re.compile(r"\bi (?:study|am studying|'m studying|major in|majored in|learn|am learning|'m learning) "
                    r"([\w' -]{2,30}?)(?=[.!?,;]|$| at | in | because | and | every| now)", re.I)
_AGE = re.compile(r"\bi(?:'m| am) (\d{1,2}) (?:years old|years|yrs old)\b", re.I)
_BIRTHDAY = re.compile(r"\bmy birthday is (?:on )?([\w /-]{3,20}?)(?=[.!?,;]|$| and | but )", re.I)
_WEATHER = re.compile(r"\b(?:it(?:'s| is)|it was|it's been|it has been) (?:so |very |really |a little |kind of |pretty )?"
                      r"(hot|cold|raining|rainy|snowing|snowy|sunny|cloudy|windy|humid)\b", re.I)

# 頼みごと
_REQ_CHECK = re.compile(r"\b(?:correct|check|fix) my (?:english|sentence|grammar)\b|\bis (?:this|that|it|my english) "
                        r"(?:correct|right|okay|ok)\b|\bwas (?:that|it|my english) (?:correct|right|okay|ok)\b|"
                        r"\bdid i (?:make (?:a|any) mistakes?|say (?:it|that) right)\b", re.I)
_REQ_HOWSAY = re.compile(r"\bhow (?:do|can|would|should) (?:you|i) say [\"'「]?(.+?)[\"'」]?(?: in english)?\??$", re.I)
_REQ_MEAN = re.compile(r"\bwhat does [\"']?(.+?)[\"']? mean\b|\bwhat is the meaning of [\"']?([\w' -]+?)[\"']?\??$|"
                       r"\bwhat'?s [\"']?([\w' -]+?)[\"']? in japanese\b", re.I)
_REQ_SPELL = re.compile(r"\bhow (?:do you|do i|to) spell [\"']?([a-z'-]+)", re.I)
_REQ_JOKE = re.compile(r"\b(?:tell me a joke|tell me another joke|say something funny|make me laugh|know any jokes|"
                       r"another joke|one more joke)\b", re.I)
_REQ_CHAIN = re.compile(r"\b(?:word chain|shiritori|play a (?:word )?game|let's play a game|play shiritori)\b", re.I)
_REQ_QUIZ = re.compile(r"\b(?:quiz me|give me a quiz|vocabulary quiz|word quiz|let's do a quiz|a quiz)\b", re.I)
_REQ_ASKME = re.compile(r"\bask me (?:a question|something|anything|questions)\b|\bwould you rather\b", re.I)
_REQ_PHRASE = re.compile(r"\bteach me (?:a |some |an |one |another )?(?:new |useful |english )?(?:phrase|expression|word|"
                         r"idiom)s?\b|\bteach me (?:some )?english\b", re.I)
_REQ_TOPIC = re.compile(r"\b(?:let's|let us|can we|could we|i want to|i'd like to|shall we) talk about (.+?)[.!?]*$", re.I)
_REQ_CHANGE = re.compile(r"\b(?:change the (?:topic|subject)|another topic|something else|different topic|new topic|"
                         r"talk about something)\b", re.I)
_REQ_ABOUT = re.compile(r"\b(?:tell me about (?:yourself|you)|talk about yourself|introduce yourself)\b", re.I)
_REQ_CAN = re.compile(r"\bwhat can you do\b|\bwhat can i do (?:here|with you)\b|^help[.!?]*$", re.I)
_REQ_EASIER = re.compile(r"\b(?:(?:speak|talk|say it|use) (?:more )?(?:easier|easy|simpler|simply|slowly|slower)|"
                         r"easier (?:english|words)|too (?:difficult|hard|fast) for me|more simply)\b", re.I)
_REQ_HARDER = re.compile(r"\b(?:(?:speak|talk|use) (?:more )?(?:difficult|advanced|harder)|too easy for me|"
                         r"harder (?:english|words)|more difficult words)\b", re.I)
_REQ_TIME = re.compile(r"\bwhat time is it\b", re.I)
_REQ_DAY = re.compile(r"\bwhat (?:day|date) is (?:it|today)\b|\bwhat'?s (?:the date|today'?s date)\b", re.I)
_REQ_WHY = re.compile(r"^(?:why|why do you ask|why do you want to know|why not)\??[.!?]*$", re.I)
_REQ_STOP = re.compile(r"\b(?:stop|quit|end|finish) (?:the )?(?:game|quiz|shiritori)\b|^(?:stop|quit|enough)[.!]*$", re.I)
_DONT_UNDERSTAND = re.compile(r"\b(?:don't understand|didn't understand|do not understand|what do you mean|pardon|"
                              r"say that again|more slowly|didn't catch|not sure what you mean|one more time|"
                              r"can you repeat|could you repeat|repeat that|what did you say)\b", re.I)
_DONT_KNOW = re.compile(r"^(?:well,? |hmm,? |um,? )?(?:i )?(?:don't know|dunno|no idea|not sure|i'm not sure|i have no idea|"
                        r"i can't remember|i forgot)[.!?]*$", re.I)

# 雑談
_GREET = re.compile(r"^(?:hi|hello|hey|hiya|yo|howdy|good (morning|afternoon|evening)|morning|evening|hi there|"
                    r"hello there)\b", re.I)
_HOW_ARE_YOU = re.compile(r"\b(?:how are you|how's it going|how are you doing|how have you been|how(?:'s| is) your day|"
                          r"what's up|how are things|how do you feel)\b", re.I)
_THANKS = re.compile(r"\b(?:thank you|thanks|thx|thank u|appreciate it)\b", re.I)
_SORRY = re.compile(r"^(?:sorry|i'm sorry|i am sorry|my bad|excuse me)\b", re.I)
_COMPLIMENT = re.compile(r"\byou(?:'re| are) (?:so |very |really )?(?:cute|funny|smart|kind|nice|cool|great|awesome|sweet|"
                         r"the best|amazing|clever|helpful|lovely)\b|\bi (?:like|love) you\b|\bgood job\b|\bwell done\b",
                         re.I)
_LAUGH = re.compile(r"\b(?:ha(?:ha)+|lol|hehe+|lmao|that's funny|so funny)\b|😂|🤣", re.I)
_AGREE = re.compile(r"\b(?:i agree|me too|same here|exactly|definitely|absolutely|i think so too|you're right|"
                    r"that's right|that's true)\b", re.I)
_FILLER = re.compile(r"^(?:u+m+|u+h+|h+m+|well|let me think|let's see|er+|ah+)[.!?…\s]*$", re.I)
_YES = re.compile(r"^(?:yes|yeah|yep|yup|sure|of course|definitely|absolutely|i do|i did|i am|i have|i can|i will|"
                  r"right|correct|uh-huh|yes,? i do|yes,? i did)\b", re.I)
_NO = re.compile(r"^(?:no|nope|nah|not really|not yet|i don't|i didn't|i'm not|i am not|i haven't|i can't|i won't|never)\b",
                 re.I)
# ナビへの質問
_Q_NAME = re.compile(r"\bwhat(?:'s| is) your name\b|\bwho are you\b", re.I)
_Q_AGE = re.compile(r"\bhow old are you\b|\bwhen (?:is|was) your birthday\b", re.I)
_Q_LIKES = re.compile(r"\bwhat do you like\b|\bwhat(?:'s| is) your favou?rite thing\b|\bwhat are you into\b|"
                      r"\bwhat do you like to do\b", re.I)
_Q_FAV = re.compile(r"\bwhat(?:'s| is) your favou?rite ([a-z]+(?: [a-z]+)?)\b", re.I)
_Q_DOYOULIKE = re.compile(r"^(?:do|don't) you (?:like|love|enjoy) ([\w' -]{2,40}?)\??$", re.I)
_Q_THINK = re.compile(r"\bwhat do you think (?:about|of) ([\w' -]{2,40}?)\??$", re.I)
_Q_CAN = re.compile(r"^can you ([\w' -]{2,40}?)\??$", re.I)
_Q_KNOW = re.compile(r"^do you know (?:about )?([\w' -]{2,40}?)\??$", re.I)
_Q_ANDYOU = re.compile(r"(?:^|[.!?,]\s*)(?:and you|what about you|how about you|and yours|what about yours|how about yours|"
                       r"what's yours|you)\s*\?*[.!?]*$", re.I)
_Q_FACT = re.compile(r"^(?:what|who|when|where|how many|how much|how far|how long|which) (?:is|are|was|were|did|does) "
                     r"(?:the|a|an) ", re.I)
_YOU_ABLE = ("speak english", "help me", "chat", "talk", "teach me", "help", "practice", "talk with me", "chat with me")

# 名前: 「my name is」のあとの語(入力では小文字でも)。「call me」は大文字で始まる語だけ(call me later を名前にしない)
_NAME = re.compile(r"\b(?i:my name is) ([A-Za-z][a-z]+)\b|\b(?i:call me) ([A-Z][a-z]+)\b")
_NOT_NAMES = {"not", "just", "also", "really", "very", "so", "the", "a", "an", "maybe", "still", "too", "actually",
              "kind", "pretty", "quite", "secret", "long", "hard", "difficult", "unusual", "same"}
# 「Hi, I'm Ken.」: 短い文で、I'm / I am のあとの大文字で始まる 1 語(国・言葉・気持ち・ようすの語は名前にしない)
_IM_NAME = re.compile(r"(?:^|[,.!]\s*)(?i:i'm|i am) ([A-Z][a-z]+)(?=\s*[.!,]|\s+(?:and|from)\b|\s*$)")
_NOT_NAME_IM = {
    "japanese", "american", "chinese", "korean", "english", "french", "german", "italian", "spanish", "british",
    "canadian", "australian", "indian", "thai", "vietnamese", "filipino", "brazilian", "mexican", "russian",
    "taiwanese", "fine", "good", "great", "ok", "okay", "tired", "sorry", "happy", "sad", "hungry", "busy", "here",
    "back", "home", "ready", "done", "free", "sure", "well", "bored", "sleepy", "excited", "nervous", "sick", "cold",
    "hot", "late", "new", "single", "married", "alone", "full", "glad", "thirsty", "lost", "confused", "scared",
    "angry", "worried", "lonely", "stressed", "relaxed", "awesome", "perfect", "alright", "terrible", "exhausted",
    "curious", "interested", "retired", "working", "studying", "early", "right", "wrong", "fun", "nobody",
    "everyone", "someone", "nothing", "thankful", "grateful", "proud", "shy", "embarrassed", "surprised", "jealous",
}
# 言い直しの文の先頭で小文字にする語(Oh, he goes to school?)
_LOWER_FIRST = {"he", "she", "it", "they", "the", "this", "that", "there", "his", "her", "their", "its", "a", "an"}
_YOU = {"i": "you", "i'm": "you're", "am": "are", "my": "your", "me": "you", "mine": "yours", "myself": "yourself",
        "our": "your", "us": "you", "we": "you", "i've": "you've", "i'll": "you'll", "i'd": "you'd", "was": "were",
        "we're": "you're", "we've": "you've", "ours": "yours"}


def _listed(transcript: str, head: str) -> List[str]:
    """振り返りの文にある「見出し (for ...): a; b」の一覧。"""
    m = re.search(re.escape(head) + r"[^:]*: (.+)", transcript)
    return [x.strip() for x in m.group(1).split(";") if x.strip()] if m else []


def _find_name(text: str) -> str:
    m = _NAME.search(text)
    name = (m.group(1) or m.group(2)) if m else ""
    if not name and len(text.split()) <= 8:
        m2 = _IM_NAME.search(text)
        name = m2.group(1) if m2 and m2.group(1).lower() not in _NOT_NAME_IM else ""
    return "" if name.lower() in _NOT_NAMES else name.capitalize()


def _swap(text: str) -> str:
    """自分のことを言った文を、相手の立場に言い換える(I went to my house → you went to your house)。"""
    words = text.split()
    out = []
    for i, w in enumerate(words):
        core = w.strip(".,!?").lower()
        tail = w[len(w.rstrip(".,!?")):]
        if core == "was" and not (i and words[i - 1].lower() in ("i", "we")):
            out.append(w)
            continue
        if core == "you" and i and words[i - 1].lower() in ("with", "to", "for", "about", "like", "and"):
            out.append("me" + tail)
            continue
        if core == "your":
            out.append("my" + tail)
            continue
        out.append(_YOU[core] + tail if core in _YOU else w)
    return " ".join(out)


_THEY = {"i": "they", "i'm": "they're", "my": "their", "me": "them", "mine": "theirs", "myself": "themselves",
         "we": "they", "our": "their", "us": "them", "i've": "they've", "i'll": "they'll", "i'd": "they'd", "am": "are",
         "was": "were", "we're": "they're"}


def _they(text: str) -> str:
    """自分のことを言った文を「その人」の話に(I went to my school → they went to their school)。"""
    out = []
    for w in text.split():
        core = w.strip(".,!?").lower()
        tail = w[len(w.rstrip(".,!?")):]
        out.append(_THEY[core] + tail if core in _THEY else w)
    return " ".join(out)


def _clip(obj: str, n: int = 6) -> str:
    words = re.sub(r"[^\w' -]", " ", obj).split()
    return _swap(" ".join(words[:n]))


def _and(items: List[str]) -> str:
    items = [x for x in items if x]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _user_text(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return str(m.get("content", "")).strip()
    return ""


def _last_question(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages[:-1]):
        if m.get("role") == "assistant":
            return lt.last_question(str(m.get("content", "")))
    return ""


def _hash(s: str) -> int:
    return zlib.crc32(s.lower().encode("utf-8"))


# ---------------------------------------------------------------------------
# ナビの指示文を読む
# ---------------------------------------------------------------------------
_CTX_DEFAULTS: Dict[str, Any] = {
    "navi": "Navi", "user": "", "likes": "", "dislikes": "", "catch": [], "mood": "", "energy": "", "max": 3, "min": 1,
    "text": "", "targets": [], "used": False, "level": None, "stage": "", "recast": True, "teach": True,
    "topics_ok": True, "history_ok": True, "challenge": True, "ask_name": False, "grew": False, "star_bond": False,
    "close": "", "op_mood": "", "formality": "friendly", "relationship": "friend", "humor": "some", "questions": "normal",
    "praise": "normal", "correction": "recast", "japanese": "never", "talkative": "normal", "english_level": "auto",
    "topics_like": "", "topics_avoid": "", "goal": "", "cefr": "", "facts": {}, "fav_topics": [], "dull_topics": [],
    "episodes": [], "moments": [], "met_days": 0, "talk_days": 0, "mistakes": [], "focus": "", "due": [], "words_avg": 0.0,
    "often_ja": False, "rarely_ask": False, "vocab": 0, "adopted": [], "hour": None, "weekday": "", "date": "",
    "late": False, "days_since": 0, "usual": False, "first_today": "", "last_time": "", "ask_about": [],
    "special": {}, "praise_items": [], "farewell": False, "look_forward": False, "unsure": False, "maybe_ja": False,
    "traits_like": [], "traits_dislike": [],
}
_GOALS = {"everyday conversation": "daily", "travel abroad": "travel", "work and business situations": "business",
          "an English exam": "exam", "enjoying hobbies and media in English": "hobby"}


def _section(text: str, head: str) -> List[str]:
    """見出しの次の行から続く「- 」の行。"""
    i = text.find(head)
    if i < 0:
        return []
    out = []
    for ln in text[i + len(head):].split("\n")[1:]:
        if not ln.startswith("- "):
            break
        out.append(ln[2:].strip())
    return out


def _context(system: List[Dict[str, Any]]) -> Dict[str, Any]:
    text = "\n".join(b.get("text", "") for b in system if isinstance(b, dict))

    def find(rx: str) -> str:
        m = re.search(rx, text)
        return m.group(1).strip() if m else ""
    c: Dict[str, Any] = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
                         for k, v in _CTX_DEFAULTS.items()}
    c["text"] = text
    c["navi"] = find(r'You are (.+?), a (?:"Navi"|character)') or "Navi"
    lo_hi = re.search(r"Reply length: usually (\d+)-(\d+)", text)
    if lo_hi:
        c["min"], c["max"] = int(lo_hi.group(1)), int(lo_hi.group(2))
    catch = find(r"Catchphrases you like to use now and then \(not every reply\): (.+)")
    c["catch"] = [x.strip() for x in catch.split(",") if x.strip()]
    c["likes"] = find(r"Things you like: (.+)")
    c["dislikes"] = find(r"Things you are not fond of: (.+)")
    c["mood"] = find(r"# Your current mood: ([a-z ]+?) \(") or find(r"# Your current mood: ([a-z ]+)")
    c["energy"] = find(r"# Your current mood: [a-z ]+ \(([a-z ]+)")
    tm = re.search(r"# Phrases the operator is practicing today[^\n]*\n((?:- .+\n?)+)", text)
    c["targets"] = [ln[2:].strip() for ln in tm.group(1).splitlines() if ln.startswith("- ")] if tm else []
    c["used"] = bool(re.search(r"just used today's practice phrase", text))
    # 成長段階とできること(段階の書かれていない指示なら、全部できることにする)
    m = re.search(r"# Your growth stage: (\w+) \(level (\d+) of (\d+)\)", text)
    if m:
        c["stage"], c["level"] = m.group(1), int(m.group(2))
        c["recast"] = "(a recast)" in text
        c["topics_ok"] = "suggest a topic" in text
        c["teach"] = "introduce one natural expression" in text
        c["history_ok"] = "look back on your history together" in text
        c["challenge"] = "gently challenge them" in text
    c["ask_name"] = ("Your top priority is to learn your operator's name" in text
                     or "You do not know their name yet: ask for it once" in text)
    c["grew"] = "You grew recently, so now you can also" in text
    c["star_bond"] = "companions for a long time now" in text
    c["close"] = find(r"How close you are: ([^.]+)\.")
    c["op_mood"] = ("down" if "The operator has seemed a bit down recently" in text
                    else "up" if "The operator has been in a good mood recently" in text else "")
    # 口調・性格の設定
    c["formality"] = ("casual" if "very casual, like a close friend" in text
                      else "polite" if "polite and gentle, like a kind tutor" in text else "friendly")
    for key, needle in (("tutor", "kind private tutor"), ("sibling", "younger sibling"), ("buddy", "trusty partner"),
                        ("coworker", "friendly coworker")):
        if needle in text:
            c["relationship"] = key
    c["humor"] = ("none" if "Keep a sincere tone; avoid jokes." in text
                  else "lots" if "You love humor" in text else "some")
    c["questions"] = ("few" if "Ask questions only sometimes" in text
                      else "many" if "You are very curious: usually end with an easy question" in text else "normal")
    c["praise"] = ("low" if "Praise sparingly" in text else "high" if "Be generous with encouragement" in text
                   else "normal")
    c["correction"] = ("off" if "Do not correct the operator's English in your replies at all" in text
                       else "explicit" if "add one short, friendly tip about it" in text else "recast")
    c["japanese"] = ("stuck" if "you may add a very short Japanese hint in parentheses" in text
                     else "sometimes" if "occasionally add a short Japanese gloss" in text else "never")
    c["talkative"] = ("short" if "Keep replies on the short side." in text
                      else "chatty" if "You are talkative" in text else "normal")
    c["english_level"] = ("easier" if "Use noticeably easier words" in text
                          else "harder" if "Use slightly richer vocabulary" in text else "auto")
    c["topics_like"] = find(r"Topics the operator would like to talk about: (.+)")
    c["topics_avoid"] = find(r"Topics to avoid \([^)]*\): (.+)")
    goal = find(r"The operator is learning English mainly for (.+?); when natural")
    c["goal"] = next((v for k, v in _GOALS.items() if goal.startswith(k)), "")
    c["cefr"] = (find(r"\nLevel: (A1|A2|B1|B2|C1|C2) \(CEFR") or find(r"Estimated level: (A1|A2|B1|B2|C1|C2) \(CEFR")
                 or find(r"English level is about (A1|A2|B1|B2|C1|C2)"))
    # 覚えていること
    facts: Dict[str, List[str]] = {}
    for ln in _section(text, "# What you remember about the operator"):
        if ":" not in ln or ln.startswith("Nothing yet"):
            continue
        k, v = ln.split(":", 1)
        vals = []
        for x in re.sub(r" \(previously: [^)]*\)$", "", v).split(";"):
            x = x.strip()
            if not x or "(sensitive" in x or "(?)" in x:
                continue
            vals.append(re.sub(r" \(heard [^)]*\)$", "", x).strip())
        if vals:
            facts[k.strip().replace(" ", "_")] = vals
    c["facts"] = facts
    c["user"] = (find(r'Call the operator "([^"]+)"') or find(r"The operator's name is ([A-Za-z][\w-]*) \(set by")
                 or find(r"Call them ([A-Za-z][\w-]*) now and then\.")
                 or find(r"You already know your operator's name \(([^)]+)\)")
                 or (facts.get("name") or [""])[0] or find(r"User — name: ([A-Za-z][\w-]*)"))
    m = re.search(r"Topics they get chatty about: (.+)", text)
    if m:
        c["fav_topics"] = [x.strip(" .") for x in m.group(1).split(",") if x.strip(" .")]
    m = re.search(r"Topics that got short answers lately \(do not push them\): (.+)", text)
    if m:
        c["dull_topics"] = [x.strip(" .") for x in m.group(1).split(",") if x.strip(" .")]
    c["episodes"] = [x.split(": ", 1)[-1] for x in _section(text, "Memories of past conversations:")]
    c["moments"] = [x.split(": ", 1)[-1] for x in _section(text, "Shared moments you can call back to")]
    m = re.search(r"you first talked (\d+) days ago [^\n]*?have talked on (\d+) different days", text)
    if m:
        c["met_days"], c["talk_days"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"Recurring mistakes \([^)]*\): (.+)", text)
    if m:
        c["mistakes"] = [(a.strip(), b, d) for a, b, d in re.findall(r"([^;]+?) \(e\.g\. '(.*?)' -> '(.*?)'\)", m.group(1))]
    c["focus"] = find(r"Practice focus \(never mention it or explain grammar\): (.+?)\. They often say")
    m = re.search(r"Expressions you taught before that are due for review \([^)]*\): (.+)", text)
    if m:
        c["due"] = re.findall(r"'([^']+)'", m.group(1))
    m = re.search(r"Their messages are about (\d+) English words long on average", text)
    c["words_avg"] = float(m.group(1)) if m else 0.0
    c["often_ja"] = "They often write in Japanese" in text
    c["rarely_ask"] = "They rarely ask you questions" in text
    m = re.search(r"They have used about (\d+) different English words", text)
    c["vocab"] = int(m.group(1)) if m else 0
    m = re.search(r"just used an expression you taught them before: (.+?)\. Show that", text)
    c["adopted"] = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    m = re.search(r"Your traits and tastes: (.+)", text)
    if m:
        for part in m.group(1).rstrip(".").split("; "):
            kind, _, vals = part.partition(": ")
            items = [x.strip() for x in vals.split(",") if x.strip()]
            if kind == "likes":
                c["traits_like"] = items
            elif kind == "dislikes":
                c["traits_dislike"] = items
    # 時刻
    m = re.search(r"# Now: (\w+) (\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2}) \(conversation turn (\d+)\)", text)
    if m:
        c["weekday"], c["date"], c["hour"], c["minute"] = m.group(1), m.group(2), int(m.group(3)), int(m.group(4))
    c["late"] = "It is late at night for the operator" in text
    # 話し始めの指示
    m = re.search(r"It has been about (\d+) days since you last talked", text)
    if m:
        c["days_since"] = int(m.group(1))
        c["usual"] = "which is about their usual rhythm" in text
    c["first_today"] = find(r"This is your first chat with the operator today \(it is (\w+) for them\)")
    c["last_time"] = find(r"Last time you talked \([^)]*\): (.+?) You could connect to it briefly")
    asks = []
    for ln in _section(text, "# Things you could ask about (only if it fits; at most one)"):
        m = re.match(r"(.+) \(((?:coming up|it was|they mentioned it)[^()]*(?:\([^)]*\)[^()]*)*)\)$", ln)
        if m:
            how = m.group(2)
            asks.append({"text": m.group(1).strip(), "phase": "before" if how.startswith("coming up")
                         else "after" if how.startswith("it was") else ""})
    c["ask_about"] = asks
    # 特別なこと(1 つ)
    sp: Dict[str, Any] = {}
    m = re.search(r"you are now a ([^.]+?)\. Share that small joy", text)
    if m:
        sp = {"kind": "celebrate", "name": m.group(1), "can": find(r"hint that you can now (.+?)\. Never mention")}
    elif "you feel your bond has grown even deeper" in text:
        sp = {"kind": "star"}
    elif "Today is the operator's birthday!" in text:
        sp = {"kind": "birthday", "late": 0}
    elif "The operator's birthday was " in text:
        sp = {"kind": "birthday", "late": 1}
    else:
        m = re.search(r"It has been (.+?) since you first talked with the operator \(on", text)
        m2 = re.search(r"come to talk with you on about (\d+) different days", text)
        m3 = re.search(r"You have now talked with the operator (about|more than) (\d+) times", text)
        m4 = re.search(r"You feel closer to the operator than before \(([^)]+)\)", text)
        m5 = re.search(r'While you were asleep, you had this dream: "(.+?)"\. If it fits', text)
        if m:
            sp = {"kind": "anniv", "span": m.group(1)}
        elif m2:
            sp = {"kind": "days", "n": int(m2.group(1))}
        elif m3:
            sp = {"kind": "turns", "how": m3.group(1), "n": int(m3.group(2))}
        elif m4:
            sp = {"kind": "closer", "how": m4.group(1)}
        elif m5:
            sp = {"kind": "dream", "text": m5.group(1)}
    c["special"] = sp
    items = []
    for ln in _section(text, "# Progress you could praise"):
        m = re.match(r"They have mastered (.+?): they used it correctly (\d+) times in a row(?: \(for example: '(.+)'\))?",
                     ln)
        if m:
            items.append({"kind": "mastered", "pattern": m.group(1), "example": m.group(3) or ""})
            continue
        m = re.match(r"They have now used more than (\d+) different English words", ln)
        if m:
            items.append({"kind": "vocab", "n": int(m.group(1))})
            continue
        m = re.match(r"You have talked together (\d+) days in a row", ln)
        if m:
            items.append({"kind": "streak", "n": int(m.group(1))})
            continue
        m = re.match(r"Their messages are getting longer: about (\d+) words last week, (\d+) this week", ln)
        if m:
            items.append({"kind": "longer", "a": int(m.group(1)), "b": int(m.group(2))})
    c["praise_items"] = items
    c["farewell"] = "The operator is saying goodbye for now." in text
    c["look_forward"] = "You may say you look forward to talking again." in text
    c["unsure"] = "Speech recognition was unsure about the operator's last message" in text
    c["maybe_ja"] = "speech recognizer wrote as romanized Japanese" in text
    return c


def _fill_ctx(ctx: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(ctx)
    for k, v in _CTX_DEFAULTS.items():
        if k not in out:
            out[k] = list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v
    return out


# ---------------------------------------------------------------------------
# 返事の組み立て
# ---------------------------------------------------------------------------
class _Reply:
    """返事のまとまり(英語・日本語・置き場所・大事さ)。多すぎたら大事でないものから落とす。"""

    ORDER = {"lead": 0, "react": 1, "extra": 2, "q": 3}

    def __init__(self) -> None:
        self.units: List[Dict[str, Any]] = []
        self.no_question = False                  # 質問を足さない(考え中・お悔やみ…)
        self.gentle = False                       # そっと(ジョーク・フレーズ・口ぐせを足さない)

    def add(self, pair: Pair, slot: str = "react", pri: int = 50, tag: str = "") -> None:
        en, ja = pair
        if en:
            self.units.append({"en": en.strip(), "ja": ja or lj.sentence_ja(en), "slot": slot, "pri": pri, "tag": tag})

    def has(self, tag: str) -> bool:
        return any(u["tag"] == tag for u in self.units)

    def drop(self, tag: str) -> None:
        self.units = [u for u in self.units if u["tag"] != tag]

    def asks(self) -> bool:
        """もう質問している(言い直しは質問に数えない)。"""
        return any(u["en"].endswith("?") and u["tag"] not in ("recast",) for u in self.units)

    def build(self, cap: int) -> List[Dict[str, Any]]:
        units = list(self.units)
        qs = [u for u in units if u["slot"] == "q"]
        for u in qs[1:]:                                 # 質問は 1 つだけ
            units.remove(u)
        while len(units) > cap:
            low = min(range(len(units)), key=lambda i: (units[i]["pri"], -i))
            units.pop(low)
        idx = {id(u): i for i, u in enumerate(units)}
        # 最初に言うこと(lead)は大事な順、ほかは足した順
        return sorted(units, key=lambda u: (self.ORDER[u["slot"]], -u["pri"] if u["slot"] == "lead" else idx[id(u)]))


def P(en: str, ja: str = "") -> Pair:
    """英語の文と日本語訳(訳がなければ、決まった文・枠から探す)。"""
    return en, ja or lj.sentence_ja(en)


def F(pair: Pair, **kw: str) -> Pair:
    """{x} などを入れる(日本語訳の {x} は、単語なら意味に)。"""
    en, ja = pair
    for k, v in kw.items():
        en = en.replace("{" + k + "}", v)
    jv = {k: (lj.word_ja(v) if k in ("x", "o") and "「{" + k + "}」" not in ja else v) for k, v in kw.items()}
    for k, v in jv.items():
        ja = ja.replace("{" + k + "}", v)
    ja = re.sub(r"(?<=[぀-ヿ一-鿿ー]) (?=[぀-ヿ一-鿿])", "", ja)
    return en, ja


class LocalLLM:
    """LLM を使わない話し相手(ローカル版)。"""

    local = True

    def __init__(self, seed: Optional[int] = None) -> None:
        self.rng = random.Random(seed)
        self._lock = threading.RLock()
        self.path = ""
        self.topic = ""
        self.q_index = 0
        self.asked: List[str] = []
        self.turn = 0
        self.last_q: Tuple[str, str] = ("", "")   # 最後に聞いた質問(「わからない」と言われたら、やさしく言い直す)
        self.last_q_ja = ""
        self.recent: List[str] = []                # 最近の相づち(同じものを続けない)
        self.topics_done: List[str] = []
        self.game: Optional[Dict[str, Any]] = None
        self.easy = False
        self.short_streak = 0
        self.name_asks = 0
        self.taught: List[str] = []
        self.jokes = 0
        self.ja_cache: Dict[str, str] = {}
        self.read_titles: List[str] = []
        self.shared: List[str] = []                # ナビが話した自分のこと(くり返さない)
        self.heard_name = ""                       # 会話で聞いた名前(ふり返りで覚えるまでの間も、名前を聞き直さない)

    # --- 保存 ---------------------------------------------------------------
    def attach(self, navi: Any) -> None:
        """ナビのフォルダに会話の流れを保存する(TalkNavi が作られたときに呼ばれる)。"""
        try:
            self.path = navi.cfg.file(STATE_FILE)
        except Exception:  # noqa: BLE001 - 保存できなくても話せる
            self.path = ""
            return
        d = read_json(self.path) if os.path.exists(self.path) else {}
        if not isinstance(d, dict) or not d:
            return
        with self._lock:
            self.topic = str(d.get("topic", ""))
            self.q_index = int(d.get("q_index", 0) or 0)
            self.asked = [str(x) for x in d.get("asked", [])][-80:]
            self.turn = int(d.get("turn", 0) or 0)
            lq = d.get("last_q") or ["", ""]
            self.last_q = (str(lq[0]), str(lq[1])) if isinstance(lq, list) and len(lq) == 2 else ("", "")
            self.recent = [str(x) for x in d.get("recent", [])][-12:]
            self.topics_done = [str(x) for x in d.get("topics_done", [])][-30:]
            g = d.get("game")
            self.game = g if isinstance(g, dict) else None
            self.easy = bool(d.get("easy", False))
            self.name_asks = int(d.get("name_asks", 0) or 0)
            self.taught = [str(x) for x in d.get("taught", [])][-30:]
            self.jokes = int(d.get("jokes", 0) or 0)
            ja = d.get("ja_cache")
            self.ja_cache = {str(k): str(v) for k, v in ja.items()} if isinstance(ja, dict) else {}
            self.read_titles = [str(x) for x in d.get("read_titles", [])][-20:]
            self.shared = [str(x) for x in d.get("shared", [])][-30:]
            self.heard_name = str(d.get("heard_name", ""))[:40]

    def state(self) -> Dict[str, Any]:
        with self._lock:
            return {"version": STATE_VERSION, "topic": self.topic, "q_index": self.q_index, "asked": self.asked[-80:],
                    "turn": self.turn, "last_q": list(self.last_q), "recent": self.recent[-12:],
                    "topics_done": self.topics_done[-30:], "game": self.game, "easy": self.easy,
                    "name_asks": self.name_asks, "taught": self.taught[-30:], "jokes": self.jokes,
                    "ja_cache": dict(self.ja_cache), "read_titles": self.read_titles[-20:], "shared": self.shared[-30:],
                    "heard_name": self.heard_name}

    def forget(self, subject: str, key: str, value: Optional[str] = None) -> None:
        """覚えたことを忘れたとき(成長の画面): 会話で聞いた名前も忘れる。"""
        if subject == "user" and key == "name" and (not value or value.lower() == self.heard_name.lower()):
            with self._lock:
                self.heard_name = ""
                self.name_asks = 0
            self.save_state()

    def save_state(self) -> None:
        if self.path:
            try:
                atomic_write_json(self.state(), self.path)
            except Exception:  # noqa: BLE001 - 保存できなくても話せる
                pass

    def stats(self) -> Dict[str, Any]:
        """ローカル版の会話の流れ(ツール・画面用)。"""
        with self._lock:
            return {"turn": self.turn, "topic": self.topic, "asked": len(self.asked), "topics_done": self.topics_done[-8:],
                    "game": (self.game or {}).get("kind", ""), "easy": self.easy, "translations": len(self.ja_cache),
                    "taught": self.taught[-5:]}

    # --- 話題の質問 ---------------------------------------------------------
    def _avoid_words(self, ctx: Dict[str, Any]) -> List[str]:
        return [w.strip().lower() for w in re.split(r"[,、;]", ctx.get("topics_avoid") or "") if w.strip()]

    def _topic_ok(self, tid: str, ctx: Dict[str, Any]) -> bool:
        t = lt.TOPIC_BY_ID.get(tid)
        if not t:
            return False
        if any(tid == lt.find_topic(d) or d.lower() == tid for d in ctx.get("dull_topics", [])):
            return False
        for a in self._avoid_words(ctx):
            if a == tid or a in str(t["ja"]) or a in t["words"] or lt.find_topic(a) == tid:  # type: ignore[operator]
                return False
        return any(self._question_ok(q, ctx) for q in t["qs"])  # type: ignore[union-attr]

    def _question_ok(self, q: Tuple[str, ...], ctx: Dict[str, Any]) -> bool:
        if q[0] in self.asked:
            return False
        when = lt.WHEN.get(q[0])
        hour = ctx.get("hour")
        if when and hour is not None and ((when == "am") != (hour < 15)):
            return False
        known = ctx.get("facts") or {}
        return not any(k in known for k in lt.SKIP_IF.get(q[0], ()))

    def _pick_topic(self, ctx: Dict[str, Any], hint: str = "") -> str:
        if hint and hint != self.topic and self._topic_ok(hint, ctx):
            return hint
        pref: List[str] = []
        if ctx.get("topics_ok", True):
            pref += [lt.find_topic(t) or (t if t in lt.TOPIC_BY_ID else "") for t in ctx.get("fav_topics", [])]
        pref += [lt.find_topic(t) for t in re.split(r"[,、]", ctx.get("topics_like") or "") if t.strip()]
        pref += list(lt.GOAL_TOPICS.get(ctx.get("goal") or "", ()))
        if self._easy(ctx):
            pref += list(lt.EASY_TOPICS)
        recent = set(self.topics_done[-6:])
        for tid in pref:
            if tid and tid not in recent and self._topic_ok(tid, ctx):
                return tid
        rest = [tid for tid in lt.TOPIC_BY_ID if tid not in recent and self._topic_ok(tid, ctx)]
        if not rest:
            self.asked = self.asked[-12:]               # 一回りしたら、また聞いてよい
            rest = [tid for tid in lt.TOPIC_BY_ID if self._topic_ok(tid, ctx)] or list(lt.TOPIC_BY_ID)
        return self.rng.choice(rest)

    def _next_question(self, ctx: Optional[Dict[str, Any]] = None, hint: str = "") -> Tuple[str, str, str]:
        """次の話題の質問 (ふつうの言い方, やさしい言い方, 日本語訳)。"""
        ctx = ctx if ctx is not None else dict(_CTX_DEFAULTS)
        for _ in range(3):
            if not self.topic or (hint and hint != self.topic and self._topic_ok(hint, ctx)) \
                    or not self._topic_ok(self.topic, ctx):
                self.topic = self._pick_topic(ctx, hint)
                self.topics_done = (self.topics_done + [self.topic])[-30:]
                hint = ""
            t = lt.TOPIC_BY_ID[self.topic]
            for q in t["qs"]:  # type: ignore[union-attr]
                if self._question_ok(q, ctx):
                    self.asked = (self.asked + [q[0]])[-80:]
                    self.last_q = (q[0], q[1])
                    self.last_q_ja = q[2]
                    return q[0], q[1], q[2]
            self.topic = ""
        t = lt.TOPIC_BY_ID[self.rng.choice(list(lt.TOPIC_BY_ID))]
        q = t["qs"][0]  # type: ignore[index]
        self.last_q, self.last_q_ja = (q[0], q[1]), q[2]
        return q[0], q[1], q[2]

    def _simple(self, question: str) -> str:
        info = lt.question_info(question)
        return info[1][1] if info else question

    def _easy(self, ctx: Dict[str, Any]) -> bool:
        lv = ctx.get("level")
        return bool(self.easy or ctx.get("english_level") == "easier" or ctx.get("cefr") == "A1"
                    or (ctx.get("words_avg") and ctx["words_avg"] < 4) or (lv is not None and lv <= 0))

    def _set_q(self, en: str, easy: str, ja: str) -> None:
        self.last_q, self.last_q_ja = (en, easy or en), ja

    # --- 返事 ------------------------------------------------------------
    def respond(self, user: str, ctx: Dict[str, Any], messages: List[Dict[str, Any]]) -> str:
        with self._lock:
            ctx = _fill_ctx(ctx)
            r = self._respond(user, ctx, messages)
            cap = max(2, int(ctx.get("max") or 3) + 1)
            units = r.build(cap)
            en = " ".join(u["en"] for u in units)
            ja = lj._join([u["ja"] for u in units if u["ja"]])
            for u in units:
                if u["ja"]:
                    lj.remember(self.ja_cache, u["en"], u["ja"])
            if ja and len(units) > 1 and all(u["ja"] for u in units):
                lj.remember(self.ja_cache, en, ja)
            return en

    def _respond(self, user: str, ctx: Dict[str, Any], messages: List[Dict[str, Any]]) -> _Reply:
        self.turn += 1
        r = _Reply()
        name = ctx["user"]
        raw = " ".join(str(user or "").split())
        low = raw.lower().replace("’", "'")
        fixed = grammar.fix(raw) if re.search(r"[A-Za-z]", raw) else raw
        prev_q = self.last_q[0] or _last_question(messages)
        gentle = ctx["op_mood"] == "down"

        if ctx["unsure"]:
            r.add(S["unsure"], "react", 100)
            return r
        # 1. ゲームの途中
        if self.game:
            if self._game_turn(raw, low, r, ctx):
                return r
        # 2. 日本語・ローマ字
        if lj.has_japanese(raw) and not re.search(r"[A-Za-z]{3,}", raw):
            self._japanese(raw, r, ctx)
            return r
        if ctx["maybe_ja"] or len(raw.split()) <= 3:
            rom = lj.romaji_to_en(raw)
            if rom:
                r.add(F(lt.ROMAJI_SAY, r=rom[0], x=rom[1]), "react", 95)
                return r
        # 3. 別れ
        if ctx["farewell"] or rules.is_farewell(raw):
            self._farewell(low, r, ctx)
            return r
        # 4. お祝い・特別なこと・話し始めのあいさつ
        greeted = bool(_GREET.search(low))
        said_name = _find_name(raw)
        if not said_name and "your name" in prev_q.lower():
            m = re.search(r"^(?i:i'm|i am|it's|it is|my name's)? ?([A-Z][a-z]+)[.!]*$", raw) or \
                re.search(r"^(?i:i'm|i am|it's|it is) ([A-Z][a-z]+)\b", raw)
            said_name = m.group(1) if m and m.group(1).lower() not in _NOT_NAMES else ""
        self._special(r, ctx, name or said_name)
        self._session(r, ctx, name or said_name, greeted or bool(said_name))
        # 5. 名前・あいさつ
        echoed = False
        handled = False
        if said_name:
            if name and said_name.lower() == name.lower() and self.turn > 1:
                r.add(P(f"I know, {name}! I remember your name.", f"知ってるよ、{name}! ちゃんと覚えてる。"), "react", 90)
            else:
                r.add(P(f"Nice to meet you, {said_name}! I'm {ctx['navi']}.",
                        f"はじめまして、{said_name}! わたしは {ctx['navi']} だよ。"), "react", 95, "name")
                self.topic = ""                   # 自己紹介のあとは、新しい話題の最初の質問から
            name = said_name
            self.heard_name = said_name
            echoed = handled = True
        elif greeted and not self._rest_after_greeting(low):
            self._greet(low, r, ctx, name)
            handled = True
        elif greeted and not r.has("hello"):         # あいさつのあとに話の中身がある
            n = f", {name}" if name else ""
            r.add(P(f"Hi{n}!", f"こんにちは{('、' + name) if name else ''}!"), "lead", 70, "hello")
        # 6. 頼みごと
        if not handled:
            done = self._request(raw, low, fixed, r, ctx, messages)
            if done == "stop":
                self._finish(r, ctx, raw, fixed, echoed=True, ask=False)
                return r
            handled = bool(done)
        # 7〜9. 雑談・ナビへの質問・発言への反応
        if not handled:
            kind = self._react(raw, low, fixed, r, ctx, prev_q, gentle)
            echoed = kind in ("echo", "ask")
        self._finish(r, ctx, raw, fixed, echoed=echoed, ask=not r.no_question)
        return r

    # --- 仕上げ: 言い直し・ほめる・フレーズ・質問 ----------------------------------
    def _finish(self, r: _Reply, ctx: Dict[str, Any], raw: str, fixed: str, echoed: bool, ask: bool) -> None:
        gentle = ctx["op_mood"] == "down" or r.gentle
        # 言い直し(間違いのあった文を、正しい形でさりげなく。I → you のように相手の立場で)
        if fixed != raw and ctx["correction"] != "off":
            split = re.compile(r"(?<=[.!?])\s+")
            changed = next((f for f, w in zip(split.split(fixed), split.split(raw)) if f != w), "")
            if ctx["recast"] and not echoed and changed and len(changed.split()) <= 12 and not changed.endswith("?"):
                said = _swap(changed).rstrip(".!?")
                if said.split() and said.split()[0].lower() in _LOWER_FIRST:
                    said = said[:1].lower() + said[1:]
                if said:
                    if any(u["tag"] == "generic" for u in r.units):
                        r.drop("generic")             # 決まり文句の相づちの代わりに
                    r.add(P("Oh, " + said + "?", f"「{said}」ってこと?"), "lead", 85, "recast")
            if ctx["correction"] == "explicit":
                found = grammar.check(raw, limit=1)
                if found:
                    c = found[0]
                    en = f"Tip: say \"{c['corrected']}\" instead of \"{c['original']}\"."
                    ja = f"ヒント:「{c['original']}」ではなく「{c['corrected']}」と言います。{c['explanation']}"
                    r.add((en, ja), "extra", 64, "tip")
        # 教えた表現・今日の目標フレーズを使えた
        if ctx["used"]:
            r.add(P("Nice! You used today's phrase.", "いいね! 今日のフレーズを使えたね。"), "lead", 100, "used")
        elif ctx["adopted"]:
            r.add(F(("Nice! You used \"{x}\"!", "いいね!「{x}」を使えたね!"), x=ctx["adopted"][0]), "lead", 92, "adopted")
        # 伸びをほめる
        for it in ctx["praise_items"][:1]:
            p = self._praise(it, ctx)
            if p:
                r.add(p, "extra", 66, "praise")
                if ctx["praise"] == "high":
                    r.add(S["great_job"], "extra", 30)
        # 長く話せた
        words = len(raw.split())
        if words >= 20 and ctx["praise"] != "low" and not gentle and (ctx["praise"] == "high" or self.turn % 2 == 0):
            r.add(self.rng.choice(lt.SMALL["long"]), "extra", 40, "long")
        # フレーズ(段階が PARTNER から。段階のわからない指示なら、いつでも)
        if ctx["teach"] and not gentle and self.turn % PHRASE_EVERY == 0 and not r.has("phrase"):
            ph = self._phrase(ctx)
            if ph:
                r.add(ph, "extra", 62, "phrase")
        # 今日の目標フレーズを使うよう誘う
        if not ctx["used"] and ctx["targets"] and self.turn % 3 == 2 and self.turn % 4 != 0:
            t = self.rng.choice(ctx["targets"])
            r.add(F(("Here's a little challenge: try using \"{x}\" in our chat!", "ちょっとした挑戦: 会話で「{x}」を使ってみて!"),
                    x=t), "extra", 52, "challenge")
        # 使い直す時期の表現
        elif ctx["due"] and self.turn % 5 == 3 and not r.has("phrase"):
            r.add(F(("Remember this one? \"{x}\"", "これ、覚えてる?「{x}」"), x=ctx["due"][0]), "extra", 56, "review")
        # 少し背伸びした言い方(NAVI 段階の「挑戦」)
        if ctx["challenge"] and ctx["level"] is not None and ctx["level"] >= 4 and not gentle:
            up = self._upgrade(fixed)
            if up:
                r.add(up, "extra", 58, "upgrade")
        # 質問(1 つ)
        if ask and not r.asks():
            self._ask(r, ctx, raw)
        # 口ぐせ
        if ctx["catch"] and not gentle and self.rng.random() < 0.15:
            c = self.rng.choice(ctx["catch"])
            r.add(P(c, c), "lead", 20, "catch")

    def _praise(self, it: Dict[str, Any], ctx: Dict[str, Any]) -> Optional[Pair]:
        k = it["kind"]
        if ctx["praise"] == "low" and k in ("vocab", "longer"):
            return None
        if k == "mastered":
            return F(("You've really got the hang of \"{x}\"!", "「{x}」がすっかり身についたね!"),
                     x=it.get("example") or it["pattern"])
        if k == "vocab":
            return P(f"You've used more than {it['n']} different English words with me!")
        if k == "streak":
            return P(f"We've talked {it['n']} days in a row!")
        if k == "longer":
            return P(f"Your messages are getting longer, about {it['b']} words now!")
        return None

    def _phrase(self, ctx: Dict[str, Any]) -> Optional[Pair]:
        """教材のフレーズを 1 つ(いまの話題に近いもの・まだ教えていないもの・レベルに合うもの)。"""
        cefr = ctx.get("cefr") or ""
        decks = [d for d in lc.DECKS if not cefr or d.get("level", "A1") <= max(cefr, "A2")] or lc.DECKS
        pool = [(en, ja) for d in decks for en, ja, _ in lc.items(d) if en not in self.taught]
        if not pool:
            self.taught = []
            pool = [(en, ja) for d in decks for en, ja, _ in lc.items(d)]
        words = set(lt.TOPIC_BY_ID[self.topic]["words"]) if self.topic in lt.TOPIC_BY_ID else set()  # type: ignore[arg-type]
        near = [p for p in pool if words & set(re.findall(r"[a-z]+", p[0].lower()))]
        en, ja = self.rng.choice(near or pool)
        self.taught = (self.taught + [en])[-30:]
        return (f"By the way, here's a useful phrase: \"{en}\"", f"ところで、便利なフレーズを 1 つ:「{en}」({ja})")

    def _upgrade(self, text: str) -> Optional[Pair]:
        s = text.strip()
        for rx, better, why in lt.UPGRADES:
            m = re.match(rx, s, re.I)
            if m:
                b = better
                for i, g in enumerate(m.groups(), 1):
                    b = b.replace("{" + str(i) + "}", _swap(g))
                return (f"You could also say \"{b}\"", f"「{b}」とも言えるよ({why})")
        return None

    # --- 質問 -------------------------------------------------------------
    def _ask(self, r: _Reply, ctx: Dict[str, Any], raw: str) -> None:
        name = ctx["user"]
        # 名前を知らなければ、名前を聞く(EGG はいちばん大事。2 回まで)
        if ctx["ask_name"] and not name and self.name_asks < 2 and not r.has("name"):
            self.name_asks += 1
            self._set_q(S["name_q"][0], S["name_q_easy"][0], S["name_q"][1])
            r.add(S["name_q"], "q", 75, "q")
            return
        # 質問が少なめの設定: ときどき、質問の代わりに自分のことを話す
        if ctx["questions"] == "few" and self.rng.random() < 0.5:
            share = self._share(ctx)
            if share:
                r.add(share, "extra", 45, "share")
                return
        # 短い答えが続いたら、もう少し聞く(好きな話題を提案する)
        words = len(raw.split())
        if words <= 2 and not _YES.search(raw.lower()) and not _NO.search(raw.lower()):
            self.short_streak += 1
        else:
            self.short_streak = 0
        if self.short_streak >= 3 and ctx["topics_ok"] and ctx["fav_topics"]:
            fav = next((f for f in ctx["fav_topics"] if lt.find_topic(f) and lt.find_topic(f) != self.topic), "")
            if fav:
                self.short_streak = 0
                self.topic = ""
                q = self._next_question(ctx, lt.find_topic(fav))
                r.add(F(("Shall we talk about {x}?", "{x} の話をしない?"), x=fav), "extra", 60, "suggest")
                r.add(self._q_pair(q, ctx), "q", 70, "q")
                return
        if self.short_streak == 2:
            r.add(self.rng.choice(lt.SMALL["short"]), "q", 70, "q")
            return
        # 思い出・覚えていることから聞く(BUDDY から。ときどき)
        lv = ctx["level"]
        if (lv is None or lv >= 2) and ctx["facts"] and self.turn % 6 == 5:
            cb = self._callback(ctx)
            if cb:
                r.add(cb, "q", 70, "q")
                return
        # 練習の的を使う機会を作る
        if ctx["focus"] and self.turn % 3 == 1:
            qs = [q for q in lt.focus_questions(ctx["focus"]) if q[0] not in self.asked]
            if qs:
                q = self.rng.choice(qs)
                self.asked = (self.asked + [q[0]])[-80:]
                self._set_q(q[0], q[0], q[1])
                r.add(q, "q", 70, "q")
                return
        hint = lt.find_topic(raw)
        q = self._next_question(ctx, hint)
        r.add(self._q_pair(q, ctx), "q", 70, "q")

    def _q_pair(self, q: Tuple[str, str, str], ctx: Dict[str, Any]) -> Pair:
        en = q[1] if self._easy(ctx) else q[0]
        if ctx["japanese"] == "sometimes" and self._easy(ctx) and self.rng.random() < 0.3:
            return f"{en} ({q[2]})", q[2]
        return en, q[2]

    def _callback(self, ctx: Dict[str, Any]) -> Optional[Pair]:
        f = ctx["facts"]
        opts: List[Pair] = []
        for v in f.get("family_or_pets", []) + f.get("pets", []):
            pet = next((p for p in lt.PET_WORDS if p in v.lower()), "")
            if pet:
                opts.append(F(("How is your {x}?", "{x} は元気?"), x=pet))
        for v in f.get("likes", [])[:2]:
            opts.append(F(("Do you still like {x}?", "いまも {x} は好き?"), x=v))
        if f.get("job") or f.get("workplace"):
            opts.append(("How's work these days?", "最近、仕事はどう?"))
        if f.get("lives_in"):
            opts.append(F(("How's the weather in {x} today?", "今日の {x} の天気はどう?"), x=f["lives_in"][0]))
        if f.get("favorite_food"):
            opts.append(F(("Have you had {x} lately?", "最近 {x} を食べた?"), x=f["favorite_food"][0]))
        opts = [o for o in opts if o[0] not in self.asked]
        if not opts:
            return None
        o = self.rng.choice(opts)
        self.asked = (self.asked + [o[0]])[-80:]
        self._set_q(o[0], o[0], o[1])
        return o

    def _share(self, ctx: Dict[str, Any]) -> Optional[Pair]:
        """ナビ自身のこと(いまの話題の自分の答え・好きなもの)。"""
        t = lt.TOPIC_BY_ID.get(self.topic or "")
        if t:
            for q in t["qs"]:  # type: ignore[union-attr]
                if q[3] not in self.shared:
                    self.shared = (self.shared + [q[3]])[-30:]
                    return q[3], q[4]
        likes = [x.strip() for x in (ctx.get("likes") or "").split(",") if x.strip()]
        if likes:
            x = self.rng.choice(likes)
            return F(lt.NAVI_LIKES, x=x)
        return None

    # --- 特別なこと・話し始め ------------------------------------------------------
    def _special(self, r: _Reply, ctx: Dict[str, Any], name: str) -> None:
        sp = ctx["special"]
        k = sp.get("kind")
        if not k:
            return
        if k == "celebrate":
            r.add(S["celebrate"], "lead", 96, "special")
            can = (sp.get("can") or "").lower()
            extra = (("Now I can suggest fun topics, too!", "これからは話題も提案できるよ!") if "topic" in can else
                     ("I can teach you new phrases now!", "これからは新しいフレーズも教えられるよ!") if "expression" in can else
                     ("I can help with your English a little more now!", "これからは英語ももう少し手伝えるよ!")
                     if "recast" in can or "mistake" in can else None)
            if extra:
                r.add(extra, "extra", 60, "special")
        elif k == "star":
            r.add(S["star"], "lead", 96, "special")
        elif k == "birthday":
            who = f", {name}" if name else ""
            if sp.get("late"):
                r.add(P(f"Happy belated birthday{who}!", f"遅くなったけど、お誕生日おめでとう{('、' + name) if name else ''}!"),
                      "lead", 99, "special")
                r.add(S["bday_late"], "lead", 70, "special")
            else:
                r.add(P(f"Happy birthday{who}!", f"お誕生日おめでとう{('、' + name) if name else ''}!"), "lead", 99, "special")
                r.add(S["bday_wish"], "lead", 70, "special")
        elif k == "anniv":
            r.add(P(f"It's been {sp['span']} since we first talked. Thank you for all our chats!"), "lead", 96, "special")
        elif k == "days":
            r.add(P(f"You've come to talk with me on {sp['n']} different days. Thank you!"), "lead", 96, "special")
        elif k == "turns":
            en = (f"We've talked about {sp['n']} times now. Thank you!" if sp.get("how") == "about"
                  else f"We've talked more than {sp['n']} times now. Thank you!")
            r.add(P(en), "lead", 96, "special")
        elif k == "closer":
            r.add(S["warm"], "extra", 40, "special")
        elif k == "dream":
            d = sp["text"]
            r.add((f"I had a dream while you were away: {d}", f"あなたがいない間に夢を見たよ: {lj.sentence_ja(d) or d}"),
                  "extra", 61, "special")

    def _session(self, r: _Reply, ctx: Dict[str, Any], name: str, greeted: bool) -> None:
        """話し始め(久しぶり・その日はじめて・前回の話・気にかけている予定)。"""
        n = f", {name}" if name else ""
        nj = f"、{name}" if name else ""
        if ctx["days_since"] >= 2 and not greeted:
            if ctx["usual"]:
                r.add(P(f"Hi{n}! Good to see you.", f"こんにちは{nj}! 会えてうれしい。"), "lead", 90, "hello")
            else:
                r.add(P(f"Welcome back{n}!", f"おかえり{nj}!"), "lead", 90, "hello")
                d = ctx["days_since"]
                r.add(P(f"It's been {d} days! I missed you." if (ctx["level"] or 0) >= 2
                        else f"It's been {d} days. Good to see you!"), "lead", 80, "hello")
        elif ctx["first_today"] and not greeted:
            part = ctx["first_today"]
            hello = {"morning": ("Good morning", "おはよう"), "afternoon": ("Good afternoon", "こんにちは"),
                     "evening": ("Good evening", "こんばんは")}.get(part, ("Hi", "こんばんは"))
            r.add(P(f"{hello[0]}{n}!", f"{hello[1]}{nj}!"), "lead", 88, "hello")
        if ctx["level"] is not None and ctx["level"] >= 1 and ctx["mood"] == "sleepy" and (ctx["days_since"] or
                                                                                           ctx["first_today"]):
            if self.rng.random() < 0.3:
                r.add(S["yawn"], "lead", 35, "mood")
        if ctx["ask_about"]:
            a = ctx["ask_about"][0]
            how = {"before": ("Good luck!", "がんばってね!"), "after": ("How did it go?", "どうだった?")}.get(
                a["phase"], ("How is it going?", "その後どう?"))
            t = a["text"].rstrip(".")
            r.add((f"You told me, \"{t}.\" {how[0]}", f"「{t}」って話してくれたよね。{how[1]}"), "q", 88, "q")
        elif ctx["last_time"]:
            m = re.search(r"mostly about (.+?)\.", ctx["last_time"])
            if m and self.rng.random() < 0.5:
                r.add(F(("Last time, we talked about {x}. Anything new?", "前回は {x} の話をしたね。何か新しいことはあった?"),
                        x=m.group(1)), "q", 72, "q")

    @staticmethod
    def _rest_after_greeting(low: str) -> bool:
        """あいさつのあとに話の中身がある(「Hi! I went to Kyoto.」)。"""
        rest = _GREET.sub("", low, count=1)
        rest = re.sub(r"^[\s,.!?]*(?:there|again|everyone|guys)?[\s,.!?]*", "", rest)
        return len(rest.split()) >= 3

    def _greet(self, low: str, r: _Reply, ctx: Dict[str, Any], name: str) -> None:
        n = f", {name}" if name else ""
        nj = f"、{name}" if name else ""
        m = _GREET.search(low)
        part = (m.group(1) or "") if m else ""
        if r.has("hello"):
            r.drop("hello")
        if part:
            word = {"morning": ("Good morning", "おはよう"), "afternoon": ("Good afternoon", "こんにちは"),
                    "evening": ("Good evening", "こんばんは")}[part]
        else:
            word = {"casual": ("Hey", "やあ"), "polite": ("Hello", "こんにちは")}.get(ctx["formality"], ("Hi", "こんにちは"))
        if ctx["days_since"] >= 2 and not ctx["usual"]:
            r.add(P(f"Long time no see{n}!", f"久しぶり{nj}!"), "react", 95, "hello")
            d = ctx["days_since"]
            r.add(P(f"It's been {d} days! I missed you." if (ctx["level"] or 0) >= 2
                    else f"It's been {d} days. Good to see you!"), "react", 80, "hello")
        else:
            r.add(P(f"{word[0]}{n}!", f"{word[1]}{nj}!"), "react", 95, "hello")
        first = self.turn <= 1 or bool(ctx["first_today"]) or ctx["days_since"] >= 2
        if ctx["late"] and first:
            r.add(S["late"], "extra", 50)
        if first and not r.has("q"):
            self._set_q(S["how_today"][0], S["how_today_easy"][0], S["how_today"][1])
            r.add(S["how_today"], "q", 80, "q")

    def _farewell(self, low: str, r: _Reply, ctx: Dict[str, Any]) -> None:
        name = ctx["user"]
        n = f", {name}" if name else ""
        nj = f"、{name}" if name else ""
        hour = ctx["hour"]
        night = bool(re.search(r"good ?night|bed|sleep|おやすみ|寝", low)) or (hour is not None and (hour >= 22 or hour < 4))
        if night:
            r.add(P(f"Good night{n}! Sleep well.", f"おやすみ{nj}! ぐっすり眠ってね。"), "react", 100)
        else:
            r.add(P(f"Bye{n}! It was fun talking with you. See you next time!",
                    f"またね{nj}! 話せて楽しかったよ。また今度!"), "react", 100)
        if ctx["look_forward"]:
            r.add(S["look_forward"], "extra", 60)

    # --- 日本語 -------------------------------------------------------------
    def _japanese(self, raw: str, r: _Reply, ctx: Dict[str, Any]) -> None:
        m = re.search(r"(.+?)(?:って|は|を)?(?:英語|えいご)で(?:は)?(?:なんて|何て|なんと|何と|どう)(?:言う|いう|言います|いいます|"
                      r"言えば|いえば|言うの|いうの)", raw)
        if m:
            target = m.group(1).strip("「」『』 、。??")
            en = lj.ja_to_en(target) or lj.word_to_en(target)
            if en:
                r.add((f"In English, \"{target}\" is \"{en}\".", f"「{target}」は英語で「{en}」だよ。"), "react", 95)
                r.add(S["try_say"], "extra", 60)
            else:
                r.add(S["ja_unknown"], "react", 95)
            return
        if re.search(r"^(?:こんにちは|おはよう|こんばんは|やあ)", raw):
            n = ctx["user"]
            r.add(P(f"Hi, {n}!" if n else "Hi!", f"こんにちは、{n}!" if n else "こんにちは!"), "lead", 90)
        en = lj.ja_to_en(raw)
        if en:
            r.add(F(lt.JA_SAY, x=en), "react", 95)
        else:
            r.add(lt.JA_TRY, "react", 95)

    # --- 頼みごと -------------------------------------------------------------
    def _request(self, raw: str, low: str, fixed: str, r: _Reply, ctx: Dict[str, Any],
                 messages: List[Dict[str, Any]]) -> Any:
        """頼みごとに答える。答えたら True(質問を続けないなら "stop")。"""
        if _DONT_UNDERSTAND.search(low):
            if self.last_q[1]:
                en = S["simpler"][0] + " " + self.last_q[1]
                ja = S["simpler"][1] + " " + (self.last_q_ja or lj.sentence_ja(self.last_q[1]))
                if ctx["japanese"] in ("stuck", "sometimes") and self.last_q_ja:
                    en += f" ({self.last_q_ja})"
                r.add((en, ja), "react", 95)
            else:
                q = self._next_question(ctx)
                r.add((S["try_easier"][0] + " " + q[1], S["try_easier"][1] + " " + q[2]), "react", 95)
            return "stop"
        if _REQ_WHY.search(low):
            r.add(S["why"], "react", 90)
            if self.last_q[0]:
                r.add((self.last_q[1] or self.last_q[0], self.last_q_ja), "q", 70, "q")
            return "stop"
        if _REQ_CHECK.search(low):
            target = re.split(r"[:]", raw, maxsplit=1)[1].strip() if ":" in raw else ""
            if not target:
                prev = [str(m.get("content", "")) for m in messages[:-1] if m.get("role") == "user"]
                target = prev[-1] if prev else ""
            if not target or lj.has_japanese(target):
                r.add(S["check_none"], "react", 90)
                return "stop"
            found = grammar.check(target, limit=2)
            if found:
                for c in found:
                    r.add((f"You can say \"{c['corrected']}\" instead of \"{c['original']}\".",
                           f"「{c['original']}」ではなく「{c['corrected']}」と言えるよ。{c['explanation']}"), "react", 90)
            else:
                r.add(S["check_ok"], "react", 90)
            r.add(S["check_note"], "extra", 40)
            return "stop"
        m = _REQ_HOWSAY.search(raw)
        if m and m.group(1).strip().lower() not in ("this", "that", "it"):
            target = m.group(1).strip(" \"'「」?")
            en = lj.ja_to_en(target) if lj.has_japanese(target) else ""
            if en:
                r.add((f"In English, \"{target}\" is \"{en}\".", f"「{target}」は英語で「{en}」だよ。"), "react", 95)
                r.add(S["try_say"], "extra", 60)
            elif lj.has_japanese(target):
                r.add(S["ja_unknown"], "react", 95)
            else:
                r.add(P(f"You can say \"{target}\" just like that!", f"「{target}」とそのまま言えるよ!"), "react", 90)
            return "stop"
        m = _REQ_MEAN.search(raw)
        if m:
            w = next(g for g in m.groups() if g).strip(" \"'?")
            if w.lower() in ("that", "it", "this"):
                r.add(S["mean_tip"], "react", 90)
                r.add(S["mean_praise"], "extra", 50)
                return "stop"
            ja = lt.gloss(w) if " " not in w else lj.sentence_ja(w)
            if ja:
                r.add((f"\"{w}\" means \"{ja}\" in Japanese.", f"「{w}」は日本語で「{ja}」という意味だよ。"), "react", 95)
                r.add(S["mean_praise"], "extra", 40)
            else:
                r.add(F(lt.DONT_KNOW_X, x=w), "react", 90)
            return "stop"
        m = _REQ_SPELL.search(raw)
        if m:
            w = m.group(1).strip("'-")
            r.add((f"It's spelled {'-'.join(w.upper())}.", f"つづりは {'-'.join(w.upper())} だよ。"), "react", 95)
            return "stop"
        if _REQ_JOKE.search(low):
            if ctx["humor"] == "none":
                r.add(lt.JOKE_SERIOUS, "react", 80)
            j = lt.JOKES[self.jokes % len(lt.JOKES)]
            self.jokes += 1
            r.add(j, "react", 95)
            return "stop"
        if _REQ_CHAIN.search(low):
            self._chain_start(r)
            return "stop"
        if _REQ_QUIZ.search(low):
            self._quiz_new(r)
            return "stop"
        if _REQ_ASKME.search(low):
            q = self.rng.choice(lt.RATHER)
            self._set_q(q[0], q[0], q[1])
            r.add(q, "q", 90, "q")
            return "stop"
        if _REQ_PHRASE.search(low):
            ph = self._phrase(ctx)
            if ph:
                r.add((ph[0].replace("By the way, here", "Sure! Here"), ph[1].replace("ところで、", "いいよ! ")), "react", 95,
                      "phrase")
            return "stop"
        m = _REQ_TOPIC.search(raw)
        if m and not _REQ_CHANGE.search(low):
            what = m.group(1).strip(" .!?")
            tid = lt.find_topic(what)
            if tid:
                self.topic = ""
                q = self._next_question(ctx, tid)
                r.add(F(("Sure! Let's talk about {x}!", "いいよ! {x} の話をしよう!"), x=what), "react", 95)
                r.add(self._q_pair(q, ctx), "q", 80, "q")
            else:
                r.add(F(("Sure! Tell me about {x}.", "いいよ! {x} のことを教えて。"), x=_clip(what)), "react", 95)
            return "stop"
        if _REQ_CHANGE.search(low):
            self.topic = ""
            self.topics_done = (self.topics_done + [self.topic])[-30:]
            q = self._next_question(ctx)
            r.add(P("Sure! Let's change the topic.", "いいよ! 話題を変えよう。"), "react", 95)
            r.add(self._q_pair(q, ctx), "q", 80, "q")
            return "stop"
        if _REQ_ABOUT.search(low):
            self._about_me(r, ctx)
            return True
        if _REQ_CAN.search(low):
            r.add(lt.LOCAL_CAN, "react", 95)
            return "stop"
        if _REQ_EASIER.search(low):
            self.easy = True
            r.add(S["easier_ok"], "react", 95)
            if self.last_q[1]:
                r.add((self.last_q[1], self.last_q_ja), "q", 80, "q")
            return "stop"
        if _REQ_HARDER.search(low):
            self.easy = False
            r.add(S["harder_ok"], "react", 95)
            return True
        if _REQ_TIME.search(low) and ctx["hour"] is not None:
            r.add(P(f"It's {ctx['hour']}:{int(ctx.get('minute', 0)):02d} now."), "react", 95)
            return True
        if _REQ_DAY.search(low) and ctx["weekday"]:
            r.add(P(f"Today is {ctx['weekday']}, {ctx['date']}."), "react", 95)
            return True
        if _DONT_KNOW.search(low.strip()):
            r.add(self.rng.choice(lt.SMALL["dunno"]), "react", 90)
            return True
        return False

    def _about_me(self, r: _Reply, ctx: Dict[str, Any]) -> None:
        r.add(F(lt.NAVI_INTRO, n=ctx["navi"]), "react", 95)
        likes = [x.strip() for x in (ctx.get("likes") or "").split(",") if x.strip()] + ctx["traits_like"][:2]
        if likes:
            r.add(F(lt.NAVI_LIKES, x=_and(likes[:3])), "react", 80)
        if ctx["met_days"]:
            r.add(P(f"I was born the day we first talked, so I'm {ctx['met_days']} days old!"), "extra", 50)

    # --- 発言への反応 -----------------------------------------------------------
    def _react(self, raw: str, low: str, fixed: str, r: _Reply, ctx: Dict[str, Any], prev_q: str, gentle: bool) -> str:
        """雑談・ナビへの質問・発言の中身に反応する。反応の種類を返す(echo = 相手の言葉をくり返した)。"""
        flow = fixed.lower()
        # ナビの調子をたずねられた
        if _HOW_ARE_YOU.search(low):
            r.add(lt.HOW_ARE_YOU.get(ctx["mood"], lt.HOW_ARE_YOU[""]), "react", 95)
            self._set_q(lt.HOW_ABOUT_YOU[0], "Are you good?", lt.HOW_ABOUT_YOU[1])
            r.add(lt.HOW_ABOUT_YOU, "q", 85, "q")
            return "ask"
        if _FILLER.search(low):
            r.add(self.rng.choice(lt.SMALL["filler"]), "react", 90)
            r.no_question = True                   # 考え中: 新しい質問はしない
            return "small"
        # ナビへの質問
        if raw.rstrip().endswith("?") or re.match(r"^(?:what|who|where|when|why|how|do|does|did|are|is|can|could|would|will|"
                                                   r"have|which)\b", low):
            kind = self._navi_question(raw, low, r, ctx, prev_q)
            if kind:
                return kind
        # 雑談
        small = ""
        if _THANKS.search(low):
            small = "thanks"
        elif _COMPLIMENT.search(low):
            small = "compliment"
        elif _SORRY.search(low):
            small = "sorry"
        elif _LAUGH.search(low):
            small = "laugh"
        elif _AGREE.search(flow) and len(raw.split()) <= 8:
            small = "agree"
        # 発言の中身(いちばん前に出てきたものに反応する)
        kind = self._statement(raw, fixed, r, ctx, gentle)
        if small and kind in ("", "generic"):
            r.drop("generic")
            r.add(self.rng.choice(lt.SMALL[small]), "react", 88, "small")
            kind = "small"
        elif small == "thanks" and kind:
            r.add(self.rng.choice(lt.SMALL["thanks"]), "lead", 60, "small")
        # 最後に「あなたは?」と聞き返された
        if _Q_ANDYOU.search(low) and len(raw.split()) > 2:
            self._and_you(r, ctx, prev_q)
        # 日本語の言葉がまじっていたら、英語の言い方を添える
        for w in re.findall(r"[぀-ヿ一-鿿ー]+", raw)[:1]:
            en = lj.word_to_en(w) or lj.ja_to_en(w)
            if en:
                r.add(F(("By the way, \"{w}\" is \"{x}\" in English.", "ちなみに「{w}」は英語で「{x}」だよ。"), w=w, x=en),
                      "extra", 58, "ja_word")
        if kind:
            return kind
        # はい・いいえ(直前の質問の中身でくり返す)
        if _YES.search(low) or _NO.search(low):
            yes = bool(_YES.search(low))
            echo = lt.echo_answer(prev_q, yes) if len(raw.split()) <= 5 else None
            if echo:
                r.add(echo, "react", 85, "echo")
                if echo[0].endswith("?"):
                    self._set_q(echo[0].split(". ")[-1] if ". " in echo[0] else echo[0], "", echo[1])
                return "echo"
            r.add(self.rng.choice(lt.YES_WORDS if yes else lt.NO_WORDS), "react", 60, "generic")
            return "generic"
        if _DONT_KNOW.search(low):
            r.add(self.rng.choice(lt.SMALL["dunno"]), "react", 80)
            return "small"
        self._generic(raw, low, r, ctx, gentle)
        return "generic"

    def _generic(self, raw: str, low: str, r: _Reply, ctx: Dict[str, Any], gentle: bool) -> None:
        """決まり文句の相づち(口調・うれしい話かつらい話かに合わせる。同じものを続けない)。"""
        pos = sum(1 for w in POSITIVE if re.search(r"\b" + w, low))
        neg = sum(1 for w in NEGATIVE if re.search(r"\b" + w, low))
        if re.search(r"\bnot (?:very |so |really )?(?:" + "|".join(POSITIVE) + r")\b", low):
            pos, neg = 0, neg + 1
        pool = (lt.REACT_NEG if neg > pos else lt.REACT_POS if pos > neg and pos >= 1
                else lt.REACT.get(ctx["formality"], lt.REACT["friendly"]))
        fresh = [p for p in pool if p[0] not in self.recent[-4:]] or pool
        p = self.rng.choice(fresh)
        self.recent = (self.recent + [p[0]])[-12:]
        name = ctx["user"]
        if name and (ctx["level"] or 0) >= 1 and self.rng.random() < 0.2:
            p = (p[0].rstrip("!.") + f", {name}!", p[1].rstrip("!。") + f"、{name}!")
        r.add(p, "react", 60, "generic")

    def _and_you(self, r: _Reply, ctx: Dict[str, Any], prev_q: str) -> None:
        if re.search(r"how are you|how's it going|are you good|how about you", prev_q.lower()):
            r.add(lt.HOW_ARE_YOU.get(ctx["mood"], S["and_you_how"]), "extra", 70)
            return
        info = lt.question_info(prev_q)
        if info:
            r.add((info[1][3], info[1][4]), "extra", 70, "me")
        else:
            r.add(S["me_chat"], "extra", 60, "me")

    def _navi_question(self, raw: str, low: str, r: _Reply, ctx: Dict[str, Any], prev_q: str) -> str:
        q = low.strip()
        if _Q_ANDYOU.fullmatch(q) or re.fullmatch(r"(?:and you|what about you|how about you|you)\??", q):
            self._and_you(r, ctx, prev_q)
            r.units[-1]["slot"], r.units[-1]["pri"] = "react", 90
            return "ask"
        if _Q_NAME.search(q):
            r.add(F(lt.NAVI_INTRO, n=ctx["navi"]), "react", 95)
            return "ask"
        if _Q_AGE.search(q):
            r.add(P(f"I was born the day we first talked, so I'm {ctx['met_days']} days old!") if ctx["met_days"]
                  else lt.AGE_YOUNG, "react", 95)
            return "ask"
        for rx, pair in lt.SELF_ANSWERS:
            if re.search(rx, q):
                r.add(pair, "react", 95)
                return "ask"
        if _Q_LIKES.search(q):
            likes = [x.strip() for x in (ctx.get("likes") or "").split(",") if x.strip()] + ctx["traits_like"][:2]
            r.add(F(lt.NAVI_LIKES, x=_and(likes[:4])) if likes else lt.NAVI_CURIOUS, "react", 95)
            return "ask"
        m = _Q_FAV.search(q)
        if m:
            sim = lt.similar_question(raw, 0.5)
            if sim:
                r.add((sim[1][3], sim[1][4]), "react", 95)
                return "ask"
            likes = [x.strip() for x in (ctx.get("likes") or "").split(",") if x.strip()]
            if likes:
                r.add(F(("Hmm, maybe {x}!", "うーん、{x} かな!"), x=likes[0]), "react", 90)
            else:
                r.add(F(lt.DONT_KNOW_X, x="my favorite " + m.group(1)), "react", 85)
            return "ask"
        m = _Q_DOYOULIKE.search(q)
        if m:
            x = m.group(1).strip()
            likes = (ctx.get("likes") or "").lower() + " " + " ".join(ctx["traits_like"]).lower()
            dislikes = (ctx.get("dislikes") or "").lower() + " " + " ".join(ctx["traits_dislike"]).lower()
            if x.lower() == "me":
                r.add(SELF_LIKE_ME, "react", 95)
            elif x.lower() in likes:
                r.add(F(lt.DO_YOU_LIKE_YES, x=x), "react", 95)
            elif x.lower() in dislikes:
                r.add(F(lt.DO_YOU_LIKE_NO, x=x), "react", 95)
            else:                                  # 決まった好みがなければ、言葉で決める(いつも同じ答え)
                h = _hash(x) % 3
                r.add(F(lt.DO_YOU_LIKE_YES if h < 2 else lt.DO_YOU_LIKE_MAYBE, x=x), "react", 95)
            return "ask"
        m = _Q_THINK.search(q)
        if m:
            r.add(F(lt.THINK_ABOUT, x=m.group(1).strip()), "react", 95)
            return "ask"
        m = _Q_CAN.search(q)
        if m:
            x = m.group(1).strip()
            if any(x.startswith(a) for a in _YOU_ABLE):
                r.add(S["yes_can"], "react", 95)
            else:
                r.add(F(lt.CANT_DO, x=_clip(x)), "react", 90)
            return "ask"
        m = _Q_KNOW.search(q)
        if m and not re.search(r"\bwhat\b", m.group(1)):
            r.add(F(lt.DONT_KNOW_X, x=_clip(m.group(1))), "react", 90)
            return "ask"
        sim = lt.similar_question(raw)
        if sim:
            r.add((sim[1][3], sim[1][4]), "react", 92)
            self.topic = sim[0]
            return "ask"
        if _Q_FACT.search(q):
            r.add(lt.FACT_QUESTION, "react", 85)
            return "ask"
        if raw.rstrip().endswith("?") and len(raw.split()) >= 3 and not re.search(r"\bi\b|\bmy\b", q):
            r.add(lt.GOOD_QUESTION, "react", 70)
            return "ask"
        return ""

    def _statement(self, raw: str, fixed: str, r: _Reply, ctx: Dict[str, Any], gentle: bool) -> str:
        """発言の中身への反応。いちばん前に出てきたものに 1 つだけ反応する。"""
        cands: List[Tuple[int, int, Callable[[], str]]] = []

        def cand(order: int, m: Optional["re.Match[str]"], fn: Callable[["re.Match[str]"], str]) -> None:
            if m:
                cands.append((m.start(), order, lambda: fn(m)))
        f = fixed
        cand(0, _OTHER_LOSS.search(f), lambda m: self._loss(r))
        cand(1, _OTHER_SICK.search(f), lambda m: self._sick(m, r))
        cand(2, _FEEL.search(f) or _FEEL_NOT.search(f), lambda m: self._feel(m, f, r, ctx))
        cand(3, _SOSO.search(f), lambda m: self._add(r, lt.SO_SO, "echo"))
        cand(3, _NOTBAD.search(f), lambda m: self._add(r, lt.NOT_BAD, "small"))
        cand(4, _HAVE_EVENT.search(f), lambda m: self._event(m, r))
        cand(5, _PAST.search(f), lambda m: self._past(m, r, ctx))
        cand(6, _PLAN.search(f), lambda m: self._plan(m, r))
        cand(7, _NOW.search(f), lambda m: self._now(m, r))
        cand(8, _DISLIKE.search(f), lambda m: self._dislike(m, f, r))
        cand(9, _LIKE.search(f), lambda m: self._like(m, r, ctx))
        cand(10, _FAV.search(f), lambda m: self._fav(m, f, r))
        cand(11, _BEEN.search(f), lambda m: self._add(r, F(lt.BEEN_REACT, x=_clip(m.group(1))), "echo"))
        cand(11, _NEVER.search(f), lambda m: self._add(r, lt.NEVER_REACT, "echo"))
        cand(12, _CANT.search(f), lambda m: self._add(r, lt.CANT_REACT, "echo"))
        cand(12, _CAN.search(f), lambda m: self._can(m, r))
        cand(13, _PET.search(f), lambda m: self._add(r, F(lt.HAVE_PET, x=m.group(1).lower()), "echo"))
        cand(13, _FAMILY.search(f), lambda m: self._add(r, F(lt.HAVE_FAMILY, x=_clip(m.group(1))), "echo"))
        cand(14, _LIVE.search(f), lambda m: self._add(r, F(TEMPLATES[0], x=m.group(1)), "echo"))
        cand(14, _FROM.search(f), lambda m: self._add(r, F(TEMPLATES[1], x=m.group(1)), "echo"))
        cand(15, _JOB.search(f), lambda m: self._job(m, r))
        cand(15, _WORK_AT.search(f), lambda m: self._add(r, F(lt.WORK_AT, x=_clip(m.group(1))), "echo"))
        cand(16, _STUDY.search(f), lambda m: self._add(r, F(lt.STUDY_REACT, x=_clip(m.group(1))), "echo"))
        cand(17, _AGE.search(f), lambda m: self._add(r, F(TEMPLATES[4], x=m.group(1)), "echo"))
        cand(17, _BIRTHDAY.search(f), lambda m: self._add(r, F(TEMPLATES[5], x=m.group(1).strip()), "echo"))
        cand(18, _WEATHER.search(f), lambda m: self._add(r, lt.WEATHER[m.group(1).lower()], "echo"))
        cand(19, _OPINION.search(f), lambda m: self._opinion(f, r))
        for _start, _order, fn in sorted(cands, key=lambda c: (c[0], c[1])):
            kind = fn()
            if kind:
                if re.search(r"\bbecause\b", f, re.I) and kind != "loss":
                    r.add(self.rng.choice(lt.SMALL["because"]), "extra", 35)
                return kind
        if re.search(r"\bbecause\b", f, re.I):
            r.add(self.rng.choice(lt.SMALL["because"]), "react", 70, "small")
            return "small"
        return ""

    @staticmethod
    def _add(r: _Reply, pair: Pair, kind: str, pri: int = 90) -> str:
        r.add(pair, "react", pri, kind)
        return "echo" if kind == "echo" else kind

    @staticmethod
    def _loss(r: _Reply) -> str:
        r.add(lt.LOSS_OTHER, "react", 99, "gentle")
        r.no_question = r.gentle = True
        return "loss"

    def _sick(self, m: "re.Match[str]", r: _Reply) -> str:
        who = _swap("my " + m.group(1))
        r.add(F(lt.SICK_OTHER, x=who), "react", 95, "gentle")
        r.gentle = True
        return "echo"

    def _feel(self, m: "re.Match[str]", text: str, r: _Reply, ctx: Dict[str, Any]) -> str:
        groups = m.groups()
        neg = bool(groups[0]) if len(groups) == 2 else True
        word = (groups[-1] or "").lower()
        past = bool(re.search(r"\bi (?:was|felt)\b", m.group(0), re.I))
        good = word in lt.GOOD_FEELINGS
        if neg:
            r.add(lt.NOT_FEELING_BAD if not good else lt.NOT_FEELING_GOOD, "react", 92, "echo")
        elif past and word in ("happy", "sad", "upset", "angry", "excited", "proud", "disappointed", "lonely", "scared"):
            r.add(lt.PAST_FEELING_GOOD if good else lt.PAST_FEELING_BAD, "react", 92, "echo")
        else:
            r.add(lt.FEELINGS_PAIRS[word], "react", 92, "echo")
            if word in ("tired", "sleepy") and ctx["late"]:
                r.add(lt.LATE_REST, "extra", 70)
            if word in ("sad", "lonely", "upset", "stressed", "worried", "scared", "frustrated", "disappointed"):
                r.gentle = True
        if word in lt.FEELINGS_CALM and not neg:
            return "feel_calm"
        return "echo"

    def _event(self, m: "re.Match[str]", r: _Reply) -> str:
        what, when = m.group(1).strip(), m.group(2)
        art = "" if re.match(r"^(?:a|an|my|our|the)\b", what, re.I) else ("an " if what[:1].lower() in "aeiou" else "a ")
        x = _clip(art + what)
        low = what.lower()
        if any(w in low for w in lt.LUCK_WORDS):
            tpl = TEMPLATES[6]
        elif any(w in low for w in lt.FUN_WORDS + lt.TRIP_WORDS):
            tpl = TEMPLATES[7]
        else:
            tpl = TEMPLATES[8]
        r.add(F(tpl, x=x, w=when), "react", 92, "echo")
        return "echo"

    def _past(self, m: "re.Match[str]", r: _Reply, ctx: Dict[str, Any]) -> str:
        verb, obj = m.group(1).lower(), m.group(2).strip()
        dq = _DAY_QUALITY.match(obj) if verb == "had" else None
        if dq:
            good = dq.group(1).lower() in ("great", "good", "nice", "fun", "wonderful", "lovely", "relaxing", "quiet", "lazy")
            r.add(S["good_day"] if good else S["bad_day"], "react", 90, "echo")
            q = S["what_do"] if good else S["what_happened"]
            self._set_q(q[0], q[0], q[1])
            r.add(q, "q", 75, "q")
            return "echo"
        if _PAST_SKIP.match(obj):
            return ""
        kind = lt.PAST_KIND.get(verb, ("", "activity"))[1]
        pool = lt.PAST_REACT.get(kind) or lt.PAST_REACT["activity"]
        pair = self.rng.choice(pool)
        x = _clip(obj)
        r.add(F(pair, v=verb, o=x), "react", 92, "echo")
        follows = [f for f in lt.FOLLOW.get(kind, []) if f[0] != self.last_q[0]]
        if follows:
            f = self.rng.choice(follows)
            self._set_q(f[0], f[0], f[1])
            r.add(f, "q", 72, "q")
        if kind == "win":
            r.add(S["proud"], "extra", 45)
        return "echo"

    def _plan(self, m: "re.Match[str]", r: _Reply) -> str:
        key = m.group(1).lower()
        modal = lt.PLAN_MODAL.get(key) or "you're going to"        # we're going to / we are going to
        x = _clip(m.group(2))
        low = m.group(2).lower()
        r.add(F(lt.PLAN_REACT, m=modal, x=x), "react", 92, "echo")
        if any(w in low for w in lt.LUCK_WORDS):
            r.add(lt.PLAN_LUCK, "react", 80)
        elif any(w in low for w in lt.TRIP_WORDS) or low.startswith(("go to", "visit")):
            r.add(lt.PLAN_TRIP if "want" not in key and "hope" not in key and "like" not in key else S["where_go"]
                  if low.strip() in ("travel", "go abroad", "go somewhere") else lt.PLAN_TRIP, "react", 80)
        elif any(w in low for w in lt.FUN_WORDS):
            r.add(lt.PLAN_FUN, "react", 80)
        elif "have to" in key or "need to" in key:
            r.add(lt.PLAN_MUST, "react", 80)
        elif re.match(r"(?:eat|drink|have) ", low):
            r.add(S["yum"], "react", 80)
        elif "want" in key or "hope" in key or "like" in key:
            r.add(lt.PLAN_WISH, "react", 80)
        else:
            r.add(lt.PLAN_EXCITED, "react", 80)
        return "echo"

    def _now(self, m: "re.Match[str]", r: _Reply) -> str:
        verb = m.group(1).lower()
        if verb in _NOT_ING or verb.endswith("thing"):
            return ""
        x = _clip((m.group(1) + m.group(2)).strip())
        r.add(F(lt.NOW_DOING, x=x), "react", 90, "echo")
        return "echo"

    def _like(self, m: "re.Match[str]", r: _Reply, ctx: Dict[str, Any]) -> str:
        x = _clip(m.group(2))
        if x.lower() in ("it", "that", "this", "them", "him", "her", "you", "me"):
            r.add(S["like_it"], "react", 88, "echo")
            return "echo"
        mine = (ctx.get("likes") or "").lower() + " " + " ".join(ctx["traits_like"]).lower()
        if x.lower() in mine and len(x) > 2:
            r.add(F(lt.LIKE_TOO, x=x), "react", 92, "echo")
            r.add(lt.FAVORITE_WHY, "q", 72, "q")
            return "echo"
        r.add(F(self.rng.choice(lt.LIKE_REACT), x=x), "react", 92, "echo")
        return "echo"

    def _dislike(self, m: "re.Match[str]", text: str, r: _Reply) -> str:
        x = _clip(next(g for g in m.groups() if g))
        if re.search(r"\b(?:anymore|any more)\b", text, re.I):
            r.add(F(TEMPLATES[2], x=x), "react", 92, "echo")
        else:
            r.add(F(lt.DISLIKE_REACT, x=x), "react", 92, "echo")
        return "echo"

    def _fav(self, m: "re.Match[str]", text: str, r: _Reply) -> str:
        val = _clip(m.group(2))
        r.add(F(lt.FAVORITE_REACT, x=val[:1].upper() + val[1:]), "react", 92, "echo")
        if not re.search(r"\bbecause\b", text, re.I):
            self._set_q(lt.FAVORITE_WHY[0], lt.FAVORITE_WHY[0], lt.FAVORITE_WHY[1])
            r.add(lt.FAVORITE_WHY, "q", 72, "q")
        return "echo"

    def _can(self, m: "re.Match[str]", r: _Reply) -> str:
        x = _clip(m.group(1))
        if re.match(r"^(?:see|hear|do it|try|say|understand|go|come|tell)\b", x):
            return ""
        r.add(F(lt.CAN_REACT, x=x), "react", 90, "echo")
        self._set_q(lt.CAN_HOW[0], lt.CAN_HOW[0], lt.CAN_HOW[1])
        r.add(lt.CAN_HOW, "q", 72, "q")
        return "echo"

    def _job(self, m: "re.Match[str]", r: _Reply) -> str:
        job = (m.group(1) or m.group(2) or "").strip().lower()
        if job == "student":
            r.add(lt.STUDENT_REACT, "react", 90, "echo")
        else:
            r.add(F(lt.JOB_REACT, x=job), "react", 90, "echo")
        return "echo"

    def _opinion(self, text: str, r: _Reply) -> str:
        r.add(self.rng.choice(lt.OPINION), "react", 80, "small")
        if not re.search(r"\bbecause\b", text, re.I):
            self._set_q(lt.WHY_THINK[0], lt.WHY_THINK[0], lt.WHY_THINK[1])
            r.add(lt.WHY_THINK, "q", 72, "q")
        return "small"

    # --- ゲーム -------------------------------------------------------------
    def _chain_words(self) -> List[str]:
        return [w for w in lt.GLOSSARY if re.fullmatch(r"[a-z]{3,9}", w)]

    def _chain_start(self, r: _Reply) -> None:
        words = self._chain_words()
        w = self.rng.choice(words)
        self.game = {"kind": "chain", "need": w[-1], "used": [w], "rounds": 0}
        r.add(S["chain_start"], "react", 95)
        r.add((f"My word is \"{w}\". Your turn: a word that starts with \"{w[-1]}\"!",
               f"わたしの言葉は「{w}」。次は「{w[-1]}」で始まる言葉を!"), "react", 95)

    def _quiz_new(self, r: _Reply) -> None:
        pool = [(en, ja) for en, ja in lt.GLOSSARY.items() if re.fullmatch(r"[a-z]{3,8}", en)
                and not re.search(r"[・、〜(]", ja) and len(ja) <= 6]
        en, ja = self.rng.choice(pool)
        self.game = {"kind": "quiz", "answer": en, "ja": ja, "tries": 0, "more": False}
        r.add((f"Quiz time! What's \"{ja}\" in English?", f"クイズ!「{ja}」は英語で何て言う?"), "react", 95)

    def _game_turn(self, raw: str, low: str, r: _Reply, ctx: Dict[str, Any]) -> bool:
        """ゲームの途中なら答えて True。やめたい・関係のない話なら False(ゲームを終える)。"""
        g = self.game or {}
        if _REQ_STOP.search(low) or rules.is_farewell(raw):
            self.game = None
            if _REQ_STOP.search(low):
                r.add(S["game_stop"], "react", 95)
                return True
            return False
        if g.get("kind") == "quiz":
            if g.get("more"):
                if _YES.search(low):
                    self._quiz_new(r)
                    return True
                self.game = None
                if _NO.search(low):
                    r.add(S["quiz_bye"], "react", 95)
                    return True
                return False
            words = [lt.lemma_candidates(w) for w in re.findall(r"[a-zA-Z]+", low)]
            ans = g["answer"]
            if any(ans in c for c in words):
                r.add((f"Correct! \"{ans}\" is right!", f"正解!「{ans}」で合ってるよ!"), "react", 95)
                r.add(S["quiz_more"], "q", 80, "q")
                g["more"] = True
                return True
            g["tries"] = int(g.get("tries", 0)) + 1
            if g["tries"] >= 2 or _DONT_KNOW.search(low.strip()):
                r.add((f"Close! The answer is \"{ans}\".", f"おしい! 答えは「{ans}」だよ。"), "react", 95)
                r.add(S["quiz_more"], "q", 80, "q")
                g["more"] = True
            else:
                r.add((f"Hint: it starts with \"{ans[0]}\".", f"ヒント:「{ans[0]}」で始まるよ。"), "react", 95)
            return True
        if g.get("kind") == "chain":
            toks = re.findall(r"[a-zA-Z]+", raw)
            if not toks:
                r.add(S["chain_need"], "react", 95)
                return True
            if len(toks) > 3:                       # ゲームと関係のない話をしはじめた
                self.game = None
                return False
            w = toks[-1].lower() if len(toks) > 1 and toks[0].lower() in ("um", "my", "ok", "okay", "hmm") else toks[0].lower()
            need = g.get("need", "")
            if need and not w.startswith(need):
                r.add((f"Wait, \"{w}\" doesn't start with \"{need}\"! Try again.",
                       f"あれ、「{w}」は「{need}」で始まってないよ! もう一度。"), "react", 95)
                return True
            if w in g.get("used", []):
                r.add(S["chain_used"], "react", 95)
                return True
            g.setdefault("used", []).append(w)
            g["rounds"] = int(g.get("rounds", 0)) + 1
            if g["rounds"] >= 8:
                self.game = None
                r.add(S["nice"], "react", 90)
                r.add(S["chain_end"], "react", 90)
                return True
            nxt = [x for x in self._chain_words() if x.startswith(w[-1]) and x not in g["used"]]
            if not nxt:
                self.game = None
                r.add(S["chain_lose"], "react", 95)
                return True
            mine = self.rng.choice(nxt)
            g["used"].append(mine)
            g["need"] = mine[-1]
            r.add(S["nice"], "react", 80)
            r.add((f"My word is \"{mine}\". Your turn: a word that starts with \"{mine[-1]}\"!",
                   f"わたしの言葉は「{mine}」。次は「{mine[-1]}」で始まる言葉を!"), "react", 95)
            return True
        self.game = None
        return False

    # --- 話しかける・設定の試し ------------------------------------------------
    def _app_note(self, note: str, ctx: Dict[str, Any]) -> str:
        r = _Reply()
        name = ctx["user"]
        n = f", {name}" if name else ""
        nj = f"、{name}" if name else ""
        if "trying out your new settings" in note:
            r.add((f"Hi! I'm {ctx['navi']}.", f"こんにちは! わたしは {ctx['navi']}。"), "react", 99)
            r.add({"polite": ("It's very nice to meet you.", "お会いできてうれしいです。"),
                   "casual": ("Great to meet you!", "会えてうれしい!")}.get(ctx["formality"],
                                                                         ("Nice to meet you!", "よろしくね!")), "react", 95)
            likes = [x.strip() for x in (ctx.get("likes") or "").split(",") if x.strip()]
            if likes:
                r.add(F(lt.NAVI_LIKES, x=_and(likes[:2])), "react", 80)
            if ctx["catch"]:
                c = ctx["catch"][0]
                r.add((c, c), "react", 60)
            q = self._next_question(ctx)
            r.add((q[1], q[2]), "q", 90, "q")
            return self._emit(r, 4)
        avoid = self._avoid_words(ctx)
        m = re.search(r" You could bring this up \(((?:coming up|it was|they mentioned it)[^)]*(?:\([^)]*\))?[^)]*)\): (.+?)\."
                      r"(?= Topics they like| Never bring up)", note)
        if m:
            t = m.group(2).rstrip(".")
            how = m.group(1)
            ask = (("Good luck!", "がんばってね!") if how.startswith("coming up") else
                   ("How did it go?", "どうだった?") if how.startswith("it was") else ("How is it going?", "その後どう?"))
            r.add((f"Hi{n}! You told me, \"{t}.\" {ask[0]}", f"やあ{nj}!「{t}」って話してくれたよね。{ask[1]}"), "react", 99)
            return self._emit(r, 3)
        m = re.search(r'Tell them briefly about a dream you had while you were asleep: "(.+?)"\.', note)
        if m:
            d = m.group(1)
            r.add((f"Hey{n}! I had a dream while you were away: {d}",
                   f"ねえ{nj}! あなたがいない間に夢を見たよ: {lj.sentence_ja(d) or d}"), "react", 99)
            r.add(("What do you think it means?", "どういう意味だと思う?"), "q", 80)
            return self._emit(r, 3)
        if "Bring up something from your past conversations or a shared moment." in note:
            if ctx["moments"]:
                mo = self.rng.choice(ctx["moments"])
                r.add((f"Hey{n}! Do you remember? {mo}", f"ねえ{nj}! 覚えてる? {mo}"), "react", 99)
                r.add(("That was fun!", "楽しかったね!"), "react", 70)
                return self._emit(r, 3)
            if ctx["episodes"]:
                ep = ctx["episodes"][0]
                mm = re.search(r"mostly about (.+?)\.", ep)
                if mm:
                    r.add(F(("Last time, we talked about {x}. Anything new?", "前回は {x} の話をしたね。何か新しいことはあった?"),
                            x=mm.group(1)), "react", 99)
                    return self._emit(r, 3)
        m = re.search(r"Suggest one of the topics they enjoy \((.+?)\)\.", note)
        if m:
            topics = [t.strip() for t in m.group(1).split(",") if t.strip() and t.strip().lower() not in avoid]
            if topics:
                t = self.rng.choice(topics)
                self.topic = ""
                q = self._next_question(ctx, lt.find_topic(t))
                r.add((f"Hey{n}! Shall we talk about {t}?", f"ねえ{nj}! {lj.word_ja(t)} の話をしない?"), "react", 99)
                r.add((q[0], q[2]), "q", 80, "q")
                return self._emit(r, 3)
        if "Share a small thought or feeling of your own" in note:
            likes = [x.strip() for x in (ctx.get("likes") or "").split(",") if x.strip()] + ctx["traits_like"]
            likes = [x for x in likes if x.lower() not in avoid]
            if likes and self.rng.random() < 0.6:
                x = self.rng.choice(likes)
                r.add((f"Hey{n}! I was just thinking about {x}. Do you like {x} too?",
                       f"ねえ{nj}! ちょうど {lj.word_ja(x)} のことを考えてたんだ。あなたも {lj.word_ja(x)} は好き?"), "react", 99)
            else:
                t = self.rng.choice(lt.THOUGHTS)
                r.add((f"Hey{n}! " + t[0], f"ねえ{nj}! " + t[1]), "react", 99)
            return self._emit(r, 3)
        q = self._next_question(ctx)
        r.add(("Hey, are you still there?", "ねえ、まだそこにいる?"), "react", 90)
        r.add((q[0], q[2]), "q", 80, "q")
        return self._emit(r, 3)

    def _emit(self, r: _Reply, cap: int) -> str:
        units = r.build(cap)
        en = " ".join(u["en"] for u in units)
        for u in units:
            if u["ja"]:
                lj.remember(self.ja_cache, u["en"], u["ja"])
        if len(units) > 1 and all(u["ja"] for u in units):
            lj.remember(self.ja_cache, en, lj._join([u["ja"] for u in units]))
        return en

    def stream_reply(self, system: List[Dict[str, Any]], messages: List[Dict[str, Any]]) -> Iterator[str]:
        text = "\n".join(b.get("text", "") for b in system if isinstance(b, dict))
        user = _user_text(messages)
        if "practice a real-life situation by role-play" in text:
            reply = local_teach.roleplay_reply(text, messages, self.rng)
        else:
            ctx = _context(system)
            with self._lock:
                if not ctx["user"] and self.heard_name:     # ふり返りで覚える前でも、聞いた名前で呼ぶ
                    ctx["user"] = self.heard_name
                reply = self._app_note(user, ctx) if user.startswith("[app note") else self.respond(user, ctx, messages)
        for i, word in enumerate(reply.split(" ")):
            yield ("" if i == 0 else " ") + word

    # --- 振り返り ----------------------------------------------------------
    def reflect(self, system: str, transcript: str) -> Optional[Reflection]:
        user = transcript.rsplit("operator: ", 1)[-1].split("\nnavi:", 1)[0].strip()
        navi = transcript.rsplit("\nnavi: ", 1)[-1] if "\nnavi: " in transcript else ""
        corrections = [Correction(original=c["original"], corrected=c["corrected"], pattern=c["pattern"],
                                  explanation=c["explanation"]) for c in grammar.check(user)]
        fixed = grammar.fix(user)
        facts = self._facts(fixed)
        taught = re.findall(r'here\'s a useful phrase: "([^"]+)"', navi, re.I)
        taught += [x for x in re.findall(r'You could also say "([^"]+)"', navi) if x not in taught]
        sentiment = self._sentiment(user)
        words = user.split()
        pos = sentiment > 0
        stim = NaviStimulus(joy=0.6 if (pos or "!" in user) else 0.3 if sentiment >= 0 else 0.15,
                            evaluation=0.3 if _COMPLIMENT.search(user) else 0.1, meta=0.1,
                            social_pressure=0.0, noise=0.0, confidence=0.3, disengaged=len(words) <= 2,
                            evidence=[user[:40]] if user else [])
        watch = _listed(transcript, "Mistake patterns to watch")
        erred = {c.pattern for c in corrections}
        plans = _listed(transcript, "Things the Navi planned to ask about")
        done = plans[:1] if plans and OUTCOME.search(user) else []
        return Reflection(facts=facts, corrections=corrections, good_expressions=self._good_expressions(user),
                          taught_expressions=taught[:2], navi_traits=self._navi_traits(navi),
                          estimated_level=self._level(user, corrections), user_sentiment=sentiment,
                          new_topic=bool(facts), misheard=[], navi_stimulus=stim,
                          forget=self._forget(fixed), followups=self._followups(user),
                          correct_uses=[p for p, rx in CORRECT_USES if p in watch and p not in erred and rx.search(user)],
                          followups_done=done, topic=lt.find_topic(user), moment=self._moment(fixed))

    @staticmethod
    def _sentiment(text: str) -> float:
        low = text.lower()
        pos = sum(1 for w in POSITIVE if re.search(r"\b" + w, low))
        neg = sum(1 for w in NEGATIVE if re.search(r"\b" + w, low))
        flipped = len(re.findall(r"\b(?:not|don't|didn't|isn't|wasn't|never) (?:very |so |really )?(?:"
                                 + "|".join(POSITIVE) + r")\b", low))
        pos, neg = pos - flipped, neg + flipped
        if re.search(r"\b(?:died|passed away|lost my|broke up)\b", low):
            neg += 2
        return max(-1.0, min(1.0, 0.3 * (pos - neg) + (0.1 if "!" in text and pos > neg else 0.0)))

    @staticmethod
    def _good_expressions(text: str) -> List[str]:
        """会話で上手に使えた表現(教材のフレーズ・会話を広げる言い方)。"""
        out: List[str] = []
        low = " ".join(text.lower().replace("’", "'").split())
        for d in lc.DECKS:
            for en, _ja, _ in lc.items(d):
                core = en.lower().rstrip(".!?")
                if len(core.split()) >= 3 and core in low and en not in out:
                    out.append(en.rstrip(".!?"))
        for x in ("by the way", "to be honest", "actually", "it depends", "i'm into", "what about you", "how about you",
                  "i'm looking forward to", "sounds fun", "that makes sense", "no worries", "i guess"):
            if re.search(r"\b" + re.escape(x) + r"\b", low) and not any(x in o.lower() for o in out):
                out.append(x)
        return out[:2]

    @staticmethod
    def _navi_traits(navi: str) -> List[str]:
        """ナビが自分について言った好み(「Yes, I love X!」など。性格の設定の好みは除く)。"""
        out = []
        for m in re.finditer(r"\bYes, I love ([\w' -]{2,30}?)!|\bMe too! I love ([\w' -]{2,30}?) too\.", navi):
            out.append("loves " + (m.group(1) or m.group(2)).strip())
        for m in re.finditer(r"\bI'm not a big fan of ([\w' -]{2,30}?)\.", navi):
            out.append("not a big fan of " + m.group(1).strip())
        return out[:2]

    @staticmethod
    def _level(text: str, corrections: List[Any]) -> str:
        """とても大まかな CEFR(長さと文のつなぎ方から。短い発言は決めない)。"""
        words = re.findall(r"[A-Za-z']+", text)
        if len(words) < 6 or lj.has_japanese(text):
            return "unknown"
        low = text.lower()
        links = len(re.findall(r"\b(?:because|when|if|although|though|which|while|so that|since|however|unless|"
                               r"whether)\b", low))
        avg = len(words) / max(1, len(re.findall(r"[.!?]+", text)) or 1)
        many_errors = len(corrections) >= 2
        if len(words) >= 25 and links >= 2 and avg >= 12 and not many_errors:
            return "B2" if re.search(r"\b(?:although|however|whereas|unless|whether)\b", low) else "B1"
        if len(words) >= 12 and (links >= 1 or avg >= 10):
            return "A2" if many_errors else "B1"
        return "A1" if many_errors or avg < 6 else "A2"

    @staticmethod
    def _moment(text: str) -> str:
        """覚えておきたい大きなできごと(合格・勝った・就職など)。ほとんどは空。"""
        m = re.search(r"\bI (passed (?:the|my) [\w ]{2,20}?(?:exam|test)|got the job|got a new job|won (?:the|a) [\w ]{2,20}?"
                      r"(?:game|match|contest|tournament|prize)|got married|graduated(?: from [\w ]{2,25})?)(?=[.!?,]|$)",
                      text, re.I)
        if m:
            return f"They told me the big news: they {_they(m.group(1))}!"
        return ""

    @staticmethod
    def _forget(text: str) -> List[FactRef]:
        """「もう〜ではない」: I don't like / have X anymore、I quit my job。"""
        out: List[FactRef] = []
        for m in re.finditer(r"\bI (?:don't|do not|no longer) (like|love|have|own)s? (?:an? |my )?"
                             r"([a-z][\w' -]{1,30}?)(?: anymore| any more)?[.!?,]?(?:$| )", text, re.I):
            if "no longer" not in m.group(0).lower() and not re.search(r"any ?more", m.group(0), re.I):
                continue
            key = "likes" if m.group(1).lower() in ("like", "love") else ""
            out.append(FactRef(subject="user", key=key, value=m.group(2).strip()))
        m = re.search(r"\bI (?:quit|left) my (job|school)\b", text, re.I)
        if m:
            out.append(FactRef(subject="user", key=m.group(1).lower(), value=""))
        m = re.search(r"\bI (?:moved|have moved|'ve moved) (?:out of|away from) ([A-Z][\w]*(?: [A-Z][\w]*)*)", text)
        if m:
            out.append(FactRef(subject="user", key="lives_in", value=m.group(1)))
        return out[:4]

    @staticmethod
    def _followups(text: str) -> List[str]:
        """予定(tomorrow / next week / on Friday …)を言った文を、気にかけることにする。"""
        out = []
        for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
            if (re.search(r"\b(tomorrow|tonight|next (?:week|month|weekend|year)|this (?:weekend|week|month)|"
                          r"on (?:mon|tues|wednes|thurs|fri|satur|sun)day|in (?:two|three|\d+) days)\b", sent, re.I)
                    and re.search(r"\b(I|I'm|I am|I will|I'll|I have|we|we're|my)\b", sent)):
                out.append(sent.strip()[:100])
        return out[:2]

    @staticmethod
    def _facts(text: str) -> List[FactItem]:
        out: List[FactItem] = []

        def add(key: str, value: str, single: bool, sensitive: bool = False) -> None:
            value = value.strip(" .,!?")
            if value and len(value) <= 40 and not any(f.key == key and f.value == value for f in out):
                out.append(FactItem(subject="user", key=key, value=value, single_valued=single, sensitive=sensitive))
        name = _find_name(text)
        if name:
            add("name", name, True)
        m = re.search(r"\bI live in ([A-Z][\w]*(?: [A-Z][\w]*)*)", text)
        if m:
            add("lives_in", m.group(1), True)
        m = re.search(r"\bI(?:'m| am) from ([A-Z][\w]*(?: [A-Z][\w]*)*)", text) or \
            re.search(r"\bI grew up in ([A-Z][\w]*(?: [A-Z][\w]*)*)", text)
        if m:
            add("hometown", m.group(1), True)
        m = re.search(r"\bI (?:really )?(?:like|love|enjoy) ([a-z][\w' -]{1,30}?)(?:[.!?,]|$| because| but| and )", text)
        if m and m.group(1).strip().lower() not in ("it", "that", "this", "them", "you", "him", "her"):
            add("likes", m.group(1), False)
        m = re.search(r"\bI(?:'m| am) an? (" + "|".join(sorted(lt.JOBS, key=len, reverse=True)) + r")\b", text, re.I) or \
            re.search(r"\bI work as an? ([a-z][\w -]{2,30}?)(?=[.!?,]|$| at | for | in )", text, re.I)
        if m:
            add("job", m.group(1).lower(), True)
        m = re.search(r"\bI have an? (dog|cat|son|daughter|brother|sister|husband|wife)\b", text, re.I)
        if m:
            add("family_or_pets", m.group(1).lower(), False)
        m = re.search(r"\bI have (two|three|four|five|\d) (dogs|cats|sons|daughters|kids|children|brothers|sisters)\b",
                      text, re.I)
        if m:
            add("family_or_pets", f"{m.group(1).lower()} {m.group(2).lower()}", False)
        m = re.search(r"\bI(?:'m| am) (\d{1,2}) years old\b", text, re.I)
        if m:
            add("age", m.group(1), True)
        m = re.search(r"\bmy birthday is (?:on )?([\w /-]{3,20}?)(?=[.!?,;]|$| and | but )", text, re.I)
        if m and rules.parse_month_day(m.group(1)):
            add("birthday", m.group(1), True)
        m = re.search(r"\bmy favou?rite (food|color|colour|season|animal|movie|sport|song|band|singer|book|game|drink|place|"
                      r"subject|anime|fruit) is ([\w' -]{2,30}?)(?=[.!?,;]|$| because| but| and )", text, re.I)
        if m:
            add("favorite_" + m.group(1).lower().replace("colour", "color"), m.group(2), True)
        m = re.search(r"\bI (?:don't|do not) (?:really )?like ([a-z][\w' -]{1,30}?)(?=[.!?,]|$| because| but| and )", text)
        if m and not re.search(r"any ?more", text[m.end():m.end() + 12], re.I) and \
                m.group(1).lower() not in ("it", "that", "this", "them"):
            add("dislikes", m.group(1), False)
        m = re.search(r"\bI can (play|speak|cook|swim|ski|dance|sing|drive|ride|draw|make) ([\w' -]{1,25}?)"
                      r"(?=[.!?,]|$| well| a little| very| and )", text, re.I)
        if m and not re.search(r"\b(?:English|Japanese|Chinese|Korean|French|Spanish|German)\b", m.group(2)):
            add("skills", f"{m.group(1).lower()} {m.group(2)}", False)
        for lang in re.findall(r"\bI (?:can )?speak ((?:Japanese|English|Chinese|Korean|French|Spanish|German|Italian|"
                               r"Portuguese|Russian|Vietnamese|Thai))\b", text):
            add("languages", lang, False)
        m = re.search(r"\bmy hobb(?:y is|ies are) ([\w' ,-]{2,40}?)(?=[.!?]|$)", text, re.I)
        if m:
            add("hobbies", m.group(1), False)
        m = re.search(r"\bI work (?:at|for) ([A-Z][\w&'-]*(?: [A-Z][\w&'-]*)*)", text)
        if m:
            add("workplace", m.group(1), True)
        m = re.search(r"\bI(?:'m| am) (?:a student )?at ([A-Z][\w'-]*(?: [A-Z][\w'-]*)* (?:University|College|High School|"
                      r"School))", text)
        if m:
            add("school", m.group(1), True)
        m = re.search(r"\bmy (dog|cat|rabbit|hamster|bird|parrot)(?:'s name is| is called| is named) ([A-Z][a-z]+)", text)
        if m:
            add(f"{m.group(1).lower()}_name", m.group(2), True)
        m = re.search(r"\bmy (sister|brother|mother|father|mom|dad|wife|husband|son|daughter|best friend)(?:'s name is| is "
                      r"called| is named) ([A-Z][a-z]+)", text)
        if m:
            add(f"{m.group(1).lower().replace(' ', '_')}_name", m.group(2), True)
        m = re.search(r"\bmy (sister|brother|mother|father|mom|dad|wife|husband|son|daughter) is an? ("
                      + "|".join(sorted(lt.JOBS, key=len, reverse=True)) + r")\b", text, re.I)
        if m:
            add(f"{m.group(1).lower()}_job", m.group(2).lower(), True)
        return out

    # --- 学ぶ画面(英作文・ロールプレイ・読み物・リテリング・質問箱・ドリル・ふり返り)-----------
    def coach(self, system: str, text: str) -> Optional[CoachResult]:
        return local_teach.coach(system, text)

    def structured(self, system: str, text: str, schema: Any) -> Any:
        """Claude に渡すのと同じ指示・材料から、用意した教材と決まりで同じ形を作る(local_teach.py)。"""
        with self._lock:
            if schema is DebriefResult:
                return local_teach.debrief(text)
            if schema is ReadingPassage:
                r = local_teach.reading_from(system, text, self.read_titles, self.rng)
                self.read_titles = (self.read_titles + [r.title])[-20:]
                self.save_state()
                return r
            if schema is RetellResult:
                return local_teach.retell_from(text)
            if schema is AskAnswer:
                return local_teach.ask_from(text)
            if schema is DrillSet:
                return local_teach.drills_from(system, text, self.rng)
        return None

    # --- 睡眠・翻訳 ---------------------------------------------------------
    def sleep(self, system: str, material: str) -> Optional[SleepResult]:
        lines = [ln[len("operator: "):] for ln in material.splitlines() if ln.startswith("operator: ")]
        navi_lines = [ln[len("navi: "):] for ln in material.splitlines() if ln.startswith("navi: ")]
        topics: List[str] = []
        low = material.lower()
        for t in lt.TOPICS:
            if any(q[0].lower() in low or q[1].lower() in low for q in t["qs"]):  # type: ignore[union-attr]
                topics.append(str(t["id"]))
        for ln in lines:
            tid = lt.find_topic(ln)
            if tid and tid not in topics:
                topics.append(tid)
        about = ", ".join(topics[:3]) or "all sorts of things"
        summary = f"We chatted for {len(lines)} turns today, mostly about {about}."
        did: List[str] = []
        for ln in lines:
            m = _PAST.search(grammar.fix(ln))
            if m and not _PAST_SKIP.match(m.group(2).strip()) and len(did) < 2:
                did.append(_they(m.group(0)))
        plans = [f for ln in lines for f in self._followups(ln)][:2]
        if did:
            summary += " They told me " + _and(did) + "."
        if plans:
            summary += " They mentioned that " + _and([_they(p.rstrip(".!?")) for p in plans]) + "."
        m = re.search(r"Your current self-description: (.+)", material)
        desc = m.group(1).strip() if m and "none yet" not in m.group(1) else \
            "I'm a friendly Navi who practices English with my operator every day."
        note = (f"Today I talked about {about} and learned a little more about my operator." if lines else "")
        dream = self._dream(topics) if topics else ""
        return SleepResult(episode_summary=summary, self_description=desc, traits=self._navi_traits("\n".join(navi_lines)),
                           topics=topics[:4], followups=plans, growth_note=note, dream=dream)

    def _dream(self, topics: List[str]) -> str:
        pool = [d for t in topics[:2] for d in lt.DREAMS.get(t, [])] or lt.DREAMS[""]
        return self.rng.choice(pool)[0]

    def translate(self, text: str) -> str:
        with self._lock:
            return lj.translate(text, self.ja_cache)


SELF_LIKE_ME: Pair = ("Of course! I always enjoy talking with you.", "もちろん! あなたと話すのはいつも楽しいよ。")
