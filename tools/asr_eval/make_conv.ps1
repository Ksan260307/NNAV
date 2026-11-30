# Make conversational test clips (short answers, names, numbers, learner mistakes, pauses)
# with four Windows voices: Zira (US English), Haruka (Japanese, SAPI), Ichiro (Japanese male, OneCore),
# Ayumi (Japanese female, OneCore). Japanese voices reading English give a Japanese accent.
#   powershell -NoProfile -File tools/asr_eval/make_conv.ps1 -Out <dir> [-Sentences tools/asr_eval/conv_sentences.json]
#   powershell -NoProfile -File tools/asr_eval/make_conv.ps1 -Out <dir> -Lang ja -Sentences tools/asr_eval/conv_sentences_ja.json
# Writes <dir>/raw/<prefix>_<voice>_<id>.wav and <dir>/meta_<prefix>.json (reference text and the Navi line before it).
# -Lang ja makes Japanese speech (to check what happens when the operator speaks Japanese); prefix "ja", no Zira.
# This file must stay ASCII (Windows PowerShell 5.1 reads BOM-less files as ANSI).
param([string]$Out, [string]$Sentences = "", [string]$Lang = "en")

if (-not $Sentences) { $Sentences = Join-Path $PSScriptRoot "conv_sentences.json" }
Add-Type -AssemblyName System.Speech
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime] | Out-Null
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  return $task.Result
}

$raw = Join-Path $Out "raw"
New-Item -ItemType Directory -Force $raw | Out-Null
$items = Get-Content -Raw -Encoding UTF8 $Sentences | ConvertFrom-Json

$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$prefix = "conv"
$culture = "en-US"
if ($Lang -eq "ja") { $prefix = "ja"; $culture = "ja-JP" }
$voices = @(
  @{ tag = "zira"; kind = "sapi"; name = "Microsoft Zira Desktop" },
  @{ tag = "haruka"; kind = "sapi"; name = "Microsoft Haruka Desktop" },
  @{ tag = "ichiro"; kind = "onecore"; name = "Microsoft Ichiro" },
  @{ tag = "ayumi"; kind = "onecore"; name = "Microsoft Ayumi" }
)
if ($Lang -eq "ja") { $voices = $voices | Where-Object { $_.tag -ne "zira" } }
$meta = @()
foreach ($v in $voices) {
  foreach ($it in $items) {
    $id = "{0}_{1}_{2}" -f $prefix, $v.tag, $it.id
    $file = Join-Path $raw ($id + ".wav")
    $parts = $it.text -split "\{pause\}"
    if ($v.kind -eq "sapi") {
      $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
      $s.SelectVoice($v.name)
      $s.SetOutputToWaveFile($file, $fmt)
      $pb = New-Object System.Speech.Synthesis.PromptBuilder([System.Globalization.CultureInfo]::GetCultureInfo($culture))
      $pb.AppendBreak([TimeSpan]::FromMilliseconds(300))
      for ($i = 0; $i -lt $parts.Count; $i++) {
        if ($i -gt 0) { $pb.AppendBreak([TimeSpan]::FromMilliseconds(1200)) }
        $pb.AppendText($parts[$i])
      }
      $pb.AppendBreak([TimeSpan]::FromMilliseconds(300))
      $s.Speak($pb)
      $s.Dispose()
    } else {
      $syn = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
      $syn.Voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.DisplayName -eq $v.name } | Select-Object -First 1
      $body = ($parts | ForEach-Object { [System.Security.SecurityElement]::Escape($_) }) -join "<break time='1200ms'/>"
      $ssml = "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='ja-JP'><break time='300ms'/>" + $body + "<break time='300ms'/></speak>"
      $stream = Wait-Op ($syn.SynthesizeSsmlToStreamAsync($ssml)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
      $in = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
      $fs = [System.IO.File]::Create($file)
      $in.CopyTo($fs)
      $fs.Close()
      $in.Dispose()
      $syn.Dispose()
    }
    $meta += @{ id = $id; voice = $v.tag; sid = $it.id; ref = ($it.text -replace "\{pause\}", " "); context = $it.context; tags = $it.tags }
  }
}
$meta | ConvertTo-Json -Depth 4 | Out-File -Encoding utf8 (Join-Path $Out ("meta_" + $prefix + ".json"))
"made $($meta.Count) clips"
