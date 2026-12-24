# Сборка пакета голосового ввода: release\pcb2step_voice_<N>.zip и assets\voice_package.json (размер и SHA-256).
# Собирать только когда меняется папка voice_pack: любая пересборка даёт другую контрольную сумму,
# и пакет надо заново выложить в релиз voice-<N> (номер поднять, иначе старые версии программы его не примут).
# Запуск: .\build_voice.ps1 [-Number 1]     Совместимо с Windows PowerShell 5.1.

param([int]$Number = 1)
$ErrorActionPreference = "Stop"
$src = $PSScriptRoot
$pack = Join-Path $src "voice_pack"
$b = Join-Path $env:LOCALAPPDATA "pcb_step_plus_build"
$venv = Join-Path $b "venv_voice"
$py = Join-Path $venv "Scripts\python.exe"
$model = Join-Path $b "voice_model"
$env:PYTHONUTF8 = "1"

if (-not (Test-Path $py)) {
    New-Item -ItemType Directory -Force $b | Out-Null
    & py -3.14 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать venv. Нужен Python 3.14" }
}
& $py -m pip install --only-binary=:all: -r (Join-Path $pack "requirements.txt") --quiet --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw "pip install не удался" }
& $py (Join-Path $pack "pack.py") model $model
if ($LASTEXITCODE -ne 0) { throw "Модель не скачалась" }

# консольная программа: у оконной нет stdin/stdout. Окно консоли прячет основная программа (CREATE_NO_WINDOW)
& (Join-Path $venv "Scripts\pyinstaller.exe") --noconfirm --clean --onedir --console --name voice `
    --distpath (Join-Path $b "dist_voice") --workpath (Join-Path $b "work_voice") --specpath $b `
    --icon (Join-Path $src "assets\icon.ico") --collect-data onnx_asr --copy-metadata onnx-asr `
    (Join-Path $pack "voice_helper.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с ошибкой" }

$rel = Join-Path $src "release"
New-Item -ItemType Directory -Force $rel | Out-Null
& $py (Join-Path $pack "pack.py") zip (Join-Path $b "dist_voice\voice") $model `
    (Join-Path $rel "pcb2step_voice_$Number.zip") (Join-Path $src "assets\voice_package.json")
if ($LASTEXITCODE -ne 0) { throw "Архив не собран" }
