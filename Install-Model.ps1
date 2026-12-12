param([string]$Ollama = "ollama.exe")
$ErrorActionPreference = 'Stop'
$folder = Join-Path $PSScriptRoot 'downloads'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
$gguf = Join-Path $folder 'model.gguf'
$url = 'https://huggingface.co/mradermacher/DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic-GGUF/resolve/main/DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic.Q5_K_M.gguf'
if (!(Test-Path -LiteralPath $gguf) -or (Get-Item -LiteralPath $gguf).Length -lt 6642546528) {
    & curl.exe --fail --location --retry 3 --continue-at - --output $gguf $url
    if ($LASTEXITCODE) { throw "Download failed. Run again to resume." }
}
if ((Get-FileHash -LiteralPath $gguf -Algorithm SHA256).Hash -ne '8c2d1fe7840b2e684b00190cbe5223ee9cdc13dca0501bee5a50a04c73985ab0') {
    throw "Unexpected GGUF checksum. Inspect downloads/model.gguf before retrying."
}
$manifest = Join-Path $folder 'Modelfile'
'FROM ./model.gguf' | Set-Content -Encoding ascii -LiteralPath $manifest
$env:OLLAMA_HOST = "127.0.0.1:11434"
& $Ollama create qwencodex-deepseek:q5_k_m -f $manifest
if ($LASTEXITCODE) { throw "Import failed. Start local Ollama and retry." }
