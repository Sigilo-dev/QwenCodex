param([Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference='Stop'
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
function Get-VerifiedVoiceAsset($url,$name,$hash) {
    $path=Join-Path $Destination $name
    if (!(Test-Path -LiteralPath $path) -or (Get-FileHash -LiteralPath $path).Hash -ne $hash) {
        Invoke-WebRequest -Uri $url -OutFile $path -UseBasicParsing
    }
    if ((Get-FileHash -LiteralPath $path).Hash -ne $hash) {throw "Invalid Whisper asset $name"}
    return $path
}
$archive=Get-VerifiedVoiceAsset 'https://github.com/ggml-org/whisper.cpp/releases/download/v1.9.2/whisper-bin-x64.zip' 'whisper.zip' '49dcc16de826f20bd53d44f947a1ae49dfa81f86cad67a64d80820cb192d674a'
$null=Get-VerifiedVoiceAsset 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny-q5_1.bin' 'tiny.bin' '818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip=[IO.Compression.ZipFile]::OpenRead($archive)
try {
    foreach($part in $zip.Entries){
        if($part.Name -match '^(whisper-cli\.exe|(?:whisper|ggml[-a-z0-9]*)\.dll)$'){
            [IO.Compression.ZipFileExtensions]::ExtractToFile($part,(Join-Path $Destination $part.Name),$true)
        }
    }
} finally { $zip.Dispose() }
Remove-Item -LiteralPath $archive
