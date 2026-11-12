$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$qwenPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $qwenPython -m pip install -r BuildRequirements.txt
if ($LASTEXITCODE -ne 0) { throw 'No se pudo instalar PyInstaller.' }
& $qwenPython -c 'from ChatWindow import load_instructions; load_instructions()'
if ($LASTEXITCODE -ne 0) { throw 'Instructions.md no es válido.' }
$qwenBasePython = & $qwenPython -c 'import sys; print(sys.base_prefix)'
$qwenOriginalPath = $env:PATH
try {
    # Never resolve ICU/UCRT from Poppler, libheif or another developer toolchain.
    $env:PATH = "$PSScriptRoot\.venv\Scripts;$qwenBasePython;$qwenBasePython\DLLs;$env:SystemRoot\System32;$env:SystemRoot"
    & $qwenPython -m PyInstaller --noconfirm --clean --onedir --windowed --name QwenLocal --add-data 'Styles.qss:.' --add-data 'Instructions.md:.' Main.py
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo empaquetar la app.' }
} finally {
    $env:PATH = $qwenOriginalPath
}
if (Select-String -LiteralPath 'build\QwenLocal\Analysis-00.toc' -Pattern 'codex-runtimes' -Quiet) {
    throw 'El build contiene DLL de herramientas externas; no se publicará.'
}
$qwenBundle = Join-Path $PSScriptRoot 'dist\QwenLocal\_internal'
foreach ($qwenSystemDll in @('icuuc.dll','ucrtbase.dll')) {
    $qwenSystemCopy = Join-Path $qwenBundle $qwenSystemDll
    if (Test-Path -LiteralPath $qwenSystemCopy) { Remove-Item -LiteralPath $qwenSystemCopy }
}
foreach ($qwenVcDll in @('VCRUNTIME140.dll','VCRUNTIME140_1.dll','MSVCP140.dll')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ".venv\Lib\site-packages\shiboken6\$qwenVcDll") -Destination $qwenBundle -Force
}
foreach ($qwenVcDll in @('MSVCP140_1.dll','MSVCP140_2.dll')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ".venv\Lib\site-packages\PySide6\$qwenVcDll") -Destination $qwenBundle -Force
}
$qwenCheck = Join-Path $PSScriptRoot 'tools\runtime-check.json'
$qwenLicenseTarget = Join-Path $PSScriptRoot 'dist\QwenLocal\Licenses'
New-Item -ItemType Directory -Path $qwenLicenseTarget -Force | Out-Null
Copy-Item -Path 'Licenses\*.txt' -Destination $qwenLicenseTarget -Force
Copy-Item -LiteralPath (Join-Path $qwenBasePython 'LICENSE.txt') -Destination (Join-Path $qwenLicenseTarget 'Python.txt') -Force
Copy-Item -LiteralPath 'THIRD_PARTY_NOTICES.md' -Destination 'dist\QwenLocal' -Force
foreach ($qwenPackage in Get-ChildItem '.venv\Lib\site-packages' -Directory -Filter '*.dist-info') {
    if ($qwenPackage.Name -match '^(pyside6|shiboken6|pyinstaller)') {
        $qwenPackageLicenses = Join-Path $qwenPackage.FullName 'licenses'
        if (Test-Path -LiteralPath $qwenPackageLicenses) {
            Copy-Item -LiteralPath $qwenPackageLicenses -Destination (Join-Path $qwenLicenseTarget $qwenPackage.Name) -Recurse -Force
        }
    }
}
if (Test-Path -LiteralPath $qwenCheck) { Remove-Item -LiteralPath $qwenCheck }
$qwenProbe = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist\QwenLocal\QwenLocal.exe') -ArgumentList ('"--check-runtime=' + $qwenCheck + '"') -PassThru
if (-not $qwenProbe.WaitForExit(20000)) {
    Stop-Process -Id $qwenProbe.Id -Force
    throw 'El ejecutable no pudo cargar Qt dentro del plazo; no se creará el instalador.'
}
if ($qwenProbe.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $qwenCheck)) {
    throw 'Falló la comprobación real del ejecutable empaquetado.'
}
$qwenCompiler = Join-Path $PSScriptRoot 'tools\InnoSetup\ISCC.exe'
if (-not (Test-Path -LiteralPath $qwenCompiler)) {
    $qwenCompiler = (Get-Command ISCC.exe -ErrorAction Stop).Source
}
& $qwenCompiler 'Installer.iss'
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el instalador.' }
