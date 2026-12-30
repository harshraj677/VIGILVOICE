# Speaks each line of script.json with a Windows voice, offline: 0.wav, 1.wav, ... (8 kHz, 16-bit, mono).
param([Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$script = [System.IO.File]::ReadAllText((Join-Path $PSScriptRoot "script.json")) | ConvertFrom-Json
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = @($synth.GetInstalledVoices() | Where-Object Enabled | ForEach-Object { $_.VoiceInfo.Name })
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    8000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
for ($i = 0; $i -lt $script.Count; $i++) {
    if ($script[$i].side -eq "inmate") { $synth.SelectVoice($voices[0]) } else { $synth.SelectVoice($voices[-1]) }
    $synth.SetOutputToWaveFile((Join-Path $Out "$i.wav"), $format)
    $synth.Speak($script[$i].text)
}
$synth.Dispose()
