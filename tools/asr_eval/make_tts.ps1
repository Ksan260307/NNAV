# Make short conversational clips (names, places, hesitation pauses) with Windows speech synthesis.
#   powershell -File tools/asr_eval/make_tts.ps1 -Out <dir>
# Zira = US English voice. Haruka = Japanese voice (reading English gives a Japanese accent).
# Reference sentences are written to <dir>/meta_tts.json.
param([string]$Out)

Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force (Join-Path $Out "wav") | Out-Null

# {pause} = a 1.2 s hesitation, to check that a sentence is not cut in the middle
$lines = @(
  @{ id = "name1";  text = "Hi, my name is Kyohei. Nice to meet you." },
  @{ id = "name2";  text = "I'm Kyohei, and I live in Tokyo." },
  @{ id = "place";  text = "Yesterday I went to Shibuya with my friend Takumi." },
  @{ id = "hobby";  text = "I like playing tennis and watching movies on weekends." },
  @{ id = "ask";    text = "Can you tell me how to say this in English?" },
  @{ id = "food";   text = "My favorite food is ramen, but I also like sushi." },
  @{ id = "work";   text = "I work as an engineer at a small company in Osaka." },
  @{ id = "pause1"; text = "I think{pause}I want to travel to Hokkaido next winter." },
  @{ id = "pause2"; text = "When I was a student{pause}I played baseball every day." }
)
$voices = @(@{ tag = "zira"; name = "Microsoft Zira Desktop" }, @{ tag = "haruka"; name = "Microsoft Haruka Desktop" })
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$meta = @()
foreach ($v in $voices) {
  foreach ($l in $lines) {
    $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $s.SelectVoice($v.name)
    $file = Join-Path $Out ("wav\tts_{0}_{1}.wav" -f $v.tag, $l.id)
    $s.SetOutputToWaveFile($file, $fmt)
    $pb = New-Object System.Speech.Synthesis.PromptBuilder([System.Globalization.CultureInfo]::GetCultureInfo("en-US"))
    $pb.AppendBreak([TimeSpan]::FromMilliseconds(300))
    $parts = $l.text -split "\{pause\}"
    for ($i = 0; $i -lt $parts.Count; $i++) {
      if ($i -gt 0) { $pb.AppendBreak([TimeSpan]::FromMilliseconds(1200)) }
      $pb.AppendText($parts[$i])
    }
    $pb.AppendBreak([TimeSpan]::FromMilliseconds(300))
    $s.Speak($pb)
    $s.Dispose()
    $meta += @{ id = ("tts_{0}_{1}" -f $v.tag, $l.id); voice = $v.tag; ref = ($l.text -replace "\{pause\}", " "); pause = ($l.text -match "\{pause\}") }
  }
}
$meta | ConvertTo-Json | Out-File -Encoding utf8 (Join-Path $Out "meta_tts.json")
"made $($meta.Count) clips"
