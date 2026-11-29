# pcb_step_plus — памятка для Claude Code

Программа «PCB → STEP BRT»: проект Altium -> один STEP AP214 с шелкографией. Python + OpenCASCADE (cadquery-ocp) + PyInstaller.

Перед любой правкой прочитай `README.md` целиком: там устройство, сборка и раздел 6 «Найденные особенности»
(ошибки Altium/DelphiScript/STEP, которые уже решены — не повторять).

Правила:
- Проект пользователя в Altium не открывать и не менять: только временный проект в %TEMP%.
- Если Altium открыт — не запускать выгрузку (скрипт попадёт в чужую сессию и закроет её).
- Все вызовы OpenCASCADE — только в `geo.py`.
- Результат должен открываться в NX, Компас, Fusion, FreeCAD, AutoCAD: STEP AP214, без форматов конкретного CAD.
- Сборка: `.\build.ps1` (окружение в %LOCALAPPDATA%\pcb_step_plus_build, вне OneDrive).
- После изменений: собрать, проверить `pcb_step_plus.exe --bogus` (код 2) и прогнать реальную плату
  (`--project ... --out ...`), обновить раздел «История» в README.md.
