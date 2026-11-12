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
    Write-Host "No encuentro el entorno Python del proyecto. Instala Requirements.txt en .venv." -ForegroundColor Red
    Read-Host "Presiona Enter para cerrar"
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
                Write-Host "Ollama no respondió; la app se abrirá y mostrará el estado del servicio." -ForegroundColor Yellow
            }
        }
    }

    & $python (Join-Path $root "Main.py")
    $exitCode = $LASTEXITCODE
} catch {
    Write-Host "Qwen Local no pudo iniciarse: $_" -ForegroundColor Red
    Read-Host "Presiona Enter para cerrar"
    $exitCode = 1
} finally {
    if ($started -and $serverProcess -and -not $serverProcess.HasExited) {
        Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
    }
}

exit $exitCode
