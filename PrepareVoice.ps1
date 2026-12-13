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
$null=Get-VerifiedVoiceAsset 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin' 'small-q5_1.bin' 'ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb'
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
