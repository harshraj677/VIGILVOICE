# Makes a synthetic English test recording with a Windows voice, for
# tests/test_gemini_real.py. Synthetic speech only: no real call is used.
# Windows has no Hindi or Kannada voice by default; supply hi.wav/hi.txt and
# kn.wav/kn.txt yourself, recorded by consenting speakers reading a script or made
# with another text-to-speech tool.
param([string]$Out = (Join-Path $PSScriptRoot "..\var\test-speech"))

Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force $Out | Out-Null
$text = "Hello, this is a test call from the visitor room. " +
        "I will bring the documents on Monday at ten in the morning. " +
        "Please tell the lawyer to call my brother before the hearing."
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$synth.SetOutputToWaveFile((Join-Path $Out "en.wav"), $format)
$synth.Rate = 0
$synth.Speak($text)
$synth.Dispose()
[System.IO.File]::WriteAllText((Join-Path $Out "en.txt"), $text, (New-Object System.Text.UTF8Encoding $false))
Write-Output "wrote en.wav and en.txt in $Out"
