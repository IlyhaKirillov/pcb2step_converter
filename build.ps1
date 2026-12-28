# Сборка pcb_step_plus: окружение Python -> exe (PyInstaller) -> архив release\pcb_step_plus_<версия>.zip
#                       -> установщик release\pcb_step_plus_<версия>_setup.exe (если стоит Inno Setup 6)
# Запуск из папки исходников:  .\build.ps1 [-Version v2] [-SkipInstall]
# Если скрипты запрещены:      powershell -ExecutionPolicy Bypass -File .\build.ps1
# Совместимо с Windows PowerShell 5.1.

param(
    [string]$Version = "v2.9.1",
    [switch]$SkipInstall
)
$ErrorActionPreference = "Stop"

$src = $PSScriptRoot
# окружение и промежуточные файлы вне OneDrive: там сотни мегабайт
$b = Join-Path $env:LOCALAPPDATA "pcb_step_plus_build"
$venv = Join-Path $b "venv"
$py = Join-Path $venv "Scripts\python.exe"

# 1. Окружение
if (-not (Test-Path $py)) {
    Write-Host "Создаю окружение $venv (Python 3.14)..."
    New-Item -ItemType Directory -Force $b | Out-Null
    & py -3.14 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать venv. Нужен Python 3.14: 'py install 3.14' или python.org" }
}
if (-not $SkipInstall) {
    Write-Host "Ставлю библиотеки из requirements.txt..."
    & $py -m pip install --upgrade pip --quiet
    & $py -m pip install -r (Join-Path $src "requirements.txt") --quiet
    if ($LASTEXITCODE -ne 0) { throw "pip install не удался" }
}

# 2. Exe
Write-Host "Собираю exe..."
$pyi = Join-Path $venv "Scripts\pyinstaller.exe"
& $pyi --noconfirm --clean --onedir --windowed --name pcb_step_plus `
    --distpath (Join-Path $b "dist") --workpath (Join-Path $b "work") --specpath $b `
    --paths $src `
    --icon (Join-Path $src "assets\icon.ico") `
    --add-data ((Join-Path $src "assets\icon.ico") + ";assets") `
    --add-data ((Join-Path $src "assets\*.png") + ";assets") `
    --add-data ((Join-Path $src "assets\assembly.html") + ";assets") `
    --add-data ((Join-Path $src "assets\voice_package.json") + ";assets") `
    --exclude-module vtkmodules --exclude-module matplotlib `
    --exclude-module pytest --exclude-module IPython `
    (Join-Path $src "app.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с ошибкой" }

$dist = Join-Path $b "dist\pcb_step_plus"
Copy-Item (Join-Path $src "settings.json"), (Join-Path $src "Инструкция.txt") $dist -Force

# 3. Проверка: с неизвестным параметром exe должен загрузить библиотеки и выйти с кодом 2
$p = Start-Process -FilePath (Join-Path $dist "pcb_step_plus.exe") -ArgumentList "--bogus" -PassThru -Wait
if ($p.ExitCode -ne 2) { throw "Самопроверка exe не прошла (код $($p.ExitCode), ожидался 2)" }
Write-Host "Самопроверка exe: OK"

# 4. Архив: программа + исходники с руководством
$stage = Join-Path $b "stage"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $stage "source") | Out-Null
Copy-Item $dist (Join-Path $stage "pcb_step_plus") -Recurse
$srcFiles = @("*.py", "settings.json", "Инструкция.txt", "README.md", "CLAUDE.md", "requirements.txt", "build.ps1",
              "build_voice.ps1", "installer.iss")
foreach ($m in $srcFiles) { Copy-Item (Join-Path $src $m) (Join-Path $stage "source") }
Copy-Item (Join-Path $src "assets") (Join-Path $stage "source\assets") -Recurse
Copy-Item (Join-Path $src "voice_pack") (Join-Path $stage "source\voice_pack") -Recurse
Copy-Item (Join-Path $src "README.md") (Join-Path $stage "Для разработчика - README.md")

$rel = Join-Path $src "release"
New-Item -ItemType Directory -Force $rel | Out-Null
$zip = Join-Path $rel ("pcb_step_plus_" + $Version + ".zip")
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zip -CompressionLevel Optimal
Remove-Item $stage -Recurse -Force
Write-Host ("Готово: {0} ({1:N0} МБ)" -f $zip, ((Get-Item $zip).Length / 1MB))

# 5. Установщик (Inno Setup 6: winget install JRSoftware.InnoSetup). Нет Inno Setup — только архив.
$iscc = @((Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
          "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
    Write-Host "Собираю установщик..."
    & $iscc /Q ("/DAppVersion=" + $Version.TrimStart("v")) "/DDist=$dist" "/DOutDir=$rel" (Join-Path $src "installer.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup завершился с ошибкой" }
    $setup = Join-Path $rel ("pcb_step_plus_" + $Version + "_setup.exe")
    Write-Host ("Готово: {0} ({1:N0} МБ)" -f $setup, ((Get-Item $setup).Length / 1MB))
} else {
    Write-Host "Inno Setup 6 не найден — установщик не собран (winget install JRSoftware.InnoSetup)"
}
