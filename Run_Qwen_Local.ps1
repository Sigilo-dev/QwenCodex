$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$bundle = Join-Path $root "OllamaRuntime"
$ollama = Join-Path $bundle "ollama.exe"
$models = Join-Path $root "models"
$started = $false
$serverProcess = $null
$exitCode = 0

if (-not (Test-Path -LiteralPath $python)) {
    Write-Host "The project Python environment was not found. Install Requirements.txt into .venv." -ForegroundColor Red
    Read-Host "Press Enter to close"
    exit 1
}

try {
    $apiReady = $false
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 | Out-Null
        $apiReady = $true
    } catch {
        $apiReady = $false
    }

    if (-not $apiReady) {
        $env:OLLAMA_FLASH_ATTENTION = "1"
        $env:OLLAMA_KV_CACHE_TYPE = "q8_0"
        $env:OLLAMA_NUM_PARALLEL = "1"
        $env:OLLAMA_MAX_LOADED_MODELS = "1"
        if (Test-Path -LiteralPath $ollama) {
            New-Item -ItemType Directory -Path $models -Force | Out-Null
            $env:OLLAMA_MODELS = $models
            $serverProcess = Start-Process -FilePath $ollama -ArgumentList @("serve") `
                -WorkingDirectory $bundle -WindowStyle Hidden -PassThru
            $started = $true
        } else {
            $installed = Get-Command ollama.exe -ErrorAction SilentlyContinue
            if ($installed) {
                $serverProcess = Start-Process -FilePath $installed.Source -ArgumentList @("serve") `
                    -WindowStyle Hidden -PassThru
                $started = $true
            }
        }

        if ($started) {
            for ($attempt = 0; $attempt -lt 40; $attempt++) {
                Start-Sleep -Milliseconds 500
                try {
                    Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 | Out-Null
                    $apiReady = $true
                    break
                } catch {
                    if ($serverProcess.HasExited) { break }
                }
            }
            if (-not $apiReady) {
                Write-Host "Ollama did not respond. The app will open and show the service status." -ForegroundColor Yellow
            }
        }
    }

    & $python (Join-Path $root "Main.py")
    $exitCode = $LASTEXITCODE
} catch {
    Write-Host "Qwen Codex could not start: $_" -ForegroundColor Red
    Read-Host "Press Enter to close"
    $exitCode = 1
} finally {
    if ($started -and $serverProcess -and -not $serverProcess.HasExited) {
        Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
    }
}

exit $exitCode
