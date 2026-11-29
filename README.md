# pcb_step_plus — руководство разработчика

Программа «PCB → STEP BRT» (Bauman Racing Team). Берёт проект Altium Designer и выгружает
3D-модель платы в **один STEP AP214 одной деталью**: цвета компонентов как в Altium + белая
шелкография сверху и снизу (по желанию медь внешних слоёв). Результат открывается в NX, Компас,
Fusion, FreeCAD, AutoCAD и т. д.

Инструкция для пользователей — `Инструкция.txt`. Этот файл — для того, кто будет дорабатывать программу
(человек или Claude). Версия: **v1, 2026-11-29**.

---

## 1. На чём написано

| Что | Версия, на которой собрано и проверено | Зачем |
|---|---|---|
| Python | 3.14.6 (64 бит, python.org / Python install manager) | язык программы |
| cadquery-ocp | 8.0.1.1.0 | OpenCASCADE для Python: геометрия, булевы операции, запись/чтение STEP |
| PyInstaller | 6.22.3 | упаковка в exe (папка, без установки) |
| tkinter | входит в Python (Tk 8.6) | окно программы |
| Altium Designer | 25.8.1 | источник данных; программа запускает его сама |

FreeCAD **не нужен** (был в прототипе, убран). Других зависимостей нет.
Точные версии библиотек — в `requirements.txt`.

## 2. Как работает (цепочка)

```
.PrjPcb + .PcbDoc (+ библиотеки .PcbLib)
   │  altium_export.py: временный проект + 2 OutJob + DelphiScript, запуск X2.EXE.
   │  Порядок в Altium: Gerber с исходной платы -> обновление посадочных мест из
   │  библиотек (PCB:UpdateFootprints Mode=All, только в памяти) -> STEP -> выход без сохранения
   ▼
%TEMP%\...\out\ExportSTEP\<плата>.step  (Altium, режим Export As Single Part)
%TEMP%\...\out\Gerber\*.GTO *.GBO *.GTS *.GBS *.GM (+ GTL/GBL если медь)
   │  gerber.py: чтение Gerber -> плоские грани (через geo.py)
   │  pcb_step_plus.py: шелкография минус окна маски, обрезка по плате, выдавливание 0.03 мм
   ▼
временные STEP слоёв (Silk_Top, Silk_Bottom, Copper_*)
   │  step_merge.py: правка ТЕКСТА STEP — одна деталь, одно представление,
   │                 цвета (STYLED_ITEM), слои (PRESENTATION_LAYER_ASSIGNMENT), чистка
   ▼
<папка>\<плата>.step
```

### Почему так, а не иначе
- **Шелкография из Gerber, а не из API Altium.** Gerber уже содержит текст (включая TrueType),
  полигоны и дуги в виде контуров. Через DelphiScript достать геометрию текста надёжно нельзя.
- **STEP правится как текст.** OpenCASCADE в Python не даёт удобно сохранить цвета компонентов
  из STEP Altium. Поэтому исходный STEP Altium не пересобирается: геометрия и стили остаются как есть,
  меняется только «паспорт» деталей, а новые слои вливаются со своими цветами. Это быстро и не теряет цвета.
- **Временный проект Altium.** OutJob работает только внутри проекта. Добавлять его в проект пользователя
  нельзя (Altium спросит «сохранить?» и автоматика встанет), поэтому создаётся свой мини-проект в %TEMP%,
  который ссылается на `.PcbDoc` пользователя по полному пути. Проект пользователя не открывается и не меняется.

## 3. Файлы

| Файл | Что внутри |
|---|---|
| `app.py` | Точка входа exe. Окно (tkinter), настройки, запоминание последнего проекта. С параметрами `--project` работает без окна. |
| `altium_export.py` | Поиск Altium (реестр), список плат проекта, генерация OutJob/проекта/скрипта DelphiScript, запуск Altium и ожидание. |
| `pcb_step_plus.py` | Сборка: поиск платы в STEP, слои, совмещение по контуру, выдавливание, вызов merge. `DEFAULTS` — настройки по умолчанию. Можно запускать отдельно для отладки. |
| `gerber.py` | Разбор Gerber RS-274X и построение граней: штрихи, дуги, засветки, регионы, макросы, полярность. |
| `geo.py` | Тонкая обёртка над OCP (OpenCASCADE). Все вызовы OCC только здесь. |
| `step_merge.py` | Разбор и запись STEP как текста, слияние, цвета, слои, сборка мусора. |
| `settings.json` | Общие настройки команды (лежит рядом с exe). Ключи с `_` — комментарии. |
| `Инструкция.txt` | Для пользователей. |
| `requirements.txt` | Версии библиотек. |
| `build.ps1` | Окружение + сборка exe + архив, одной командой. |
| `CLAUDE.md` | Короткая памятка для Claude Code: прочитать этот README. |

## 4. Сборка с нуля

1. Python 3.14 (64 бит). Если нет: установить с python.org или `py install 3.14`.
   Другая версия Python возможна, если для неё есть колесо `cadquery-ocp` (`py -3.X -m pip index versions cadquery-ocp`).
2. В PowerShell в папке исходников:
   ```powershell
   .\build.ps1
   ```
   Скрипт сам создаст окружение `%LOCALAPPDATA%\pcb_step_plus_build\venv` (вне OneDrive — там сотни МБ),
   поставит библиотеки из `requirements.txt`, соберёт exe и положит архив в `release\`.
   Если PowerShell не даёт запускать скрипты: `powershell -ExecutionPolicy Bypass -File .\build.ps1`.
3. Ключи: `-Version v2` (имя архива), `-SkipInstall` (не трогать окружение).

Без build.ps1 вручную:
```powershell
py -3.14 -m venv "$env:LOCALAPPDATA\pcb_step_plus_build\venv"
& "$env:LOCALAPPDATA\pcb_step_plus_build\venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$env:LOCALAPPDATA\pcb_step_plus_build\venv\Scripts\pyinstaller.exe" --noconfirm --clean --onedir --windowed --name pcb_step_plus --paths . --exclude-module vtkmodules --exclude-module matplotlib --exclude-module PIL app.py
```
Потом скопировать `settings.json` и `Инструкция.txt` в `dist\pcb_step_plus` (PyInstaller очищает dist).

## 5. Отладка и проверка

Запуск из исходников (Altium должен быть закрыт):
```powershell
$py = "$env:LOCALAPPDATA\pcb_step_plus_build\venv\Scripts\python.exe"
& $py -X utf8 app.py                                       # окно
& $py -X utf8 pcb_step_plus.py --project "путь\плата.PrjPcb" --out "папка"   # без окна, журнал в консоль
& $py -X utf8 pcb_step_plus.py --step plata.step --gerber папка_gerber --out x.step  # без Altium
```
Exe без окна: `pcb_step_plus.exe --project ... --out папка` — журнал в `папка\pcb_step_plus.log`.
Быстрая проверка сборки: `pcb_step_plus.exe --bogus` должен завершиться с кодом 2 (значит, библиотеки загрузились).

Что смотреть в результате (проверено на VCU_2027: 102 МБ, ~1 мин 45 с):
- в CAD один объект/деталь, без дерева из сотен тел;
- шелкография белая, надписи целые, окружности (например у J3) без разрывов;
- нет белых каркасных рамок вокруг компонентов;
- внизу надписи стоят у своих компонентов.

## 6. Найденные особенности (важно, не наступать снова)

**Altium / DelphiScript**
- Запуск скрипта: `X2.EXE -RScriptingSystem:RunScript(ProjectName="...PrjScr"|ProcName="unit.pas>Proc")`.
- Имя процедуры `Export` зарезервировано → ошибка «Program name expected». Глобальные `Var` тоже избегать.
- Если Altium уже открыт, второй X2.EXE передаёт скрипт в него → программа требует закрыть Altium,
  иначе закрыла бы чужую сессию.
- Выход из Altium: `RunProcess('Client:QuitFromEDAClient')`.
- Запуск OutJob: `WorkspaceManager:GenerateReport` с `Action=Run|ObjectKind=OutputBatch|OutputMedium=<имя>`.
- OutJob без проекта генерирует 0 файлов (`Status Report.Txt: Files Generated: 0`) → нужен временный проект.
- Коды слоёв Gerber в OutJob (`Plot.Set`): TopOverlay 16973830, BottomOverlay 16973831, TopSolder 16973834,
  BottomSolder 16973835, TopLayer 16777217, BottomLayer 16842751. Профиль платы: `PlotBoardProfile=True` (.GM).
- Настройки STEP в OutJob: `Record=ExportSTEPView|...|ExportAsSinglePart=True`. Образцы конфигураций
  есть в `C:\Users\Public\Documents\Altium\AD25\OutputJobs\*.OutJob`.
- Путь установки: реестр `HKLM\SOFTWARE\Altium\Builds\<...>\ProgramsInstallPath`.
- Файлы для Altium пишутся в кодировке ANSI (`mbcs`), не UTF-8.
- Серые коробки вместо моделей: при открытии платы Altium пишет `Model (ID = {...}) wasn't loaded` —
  плата ссылается на модели, которых в ней нет. Лечится обновлением посадочных мест из библиотеки.
- `IPCB_Component.LoadFromLibrary` из DelphiScript падает с пустой ошибкой — не использовать.
- «Update From PCB Libraries» (`WorkspaceManager:DocumentOptions ... PCBLibrarySynch`) — диалог + ECO, не автоматизируется.
- Работает `PCB:UpdateFootprints` с `Mode=All`, вызванный при активной библиотеке (Client.ShowDocument(LibDoc)).
  Показывает окно «Component(s) Update Options» — его нажимает `handle_dialogs()` в altium_export.py
  (Win32 через ctypes: кнопки как отдельного окна нет, срабатывает Enter). Список окон-автонажатий — `AUTO_PRESS`.
  Обновляет все посадочные места с совпадающим именем, поэтому Gerber выгружается ДО обновления.
- Чтобы при выходе не было вопроса о сохранении: `PcbDoc.Modified := False` перед `Client:QuitFromEDAClient`.
- Окно ошибки скрипта (заголовок «Error») программа распознаёт и останавливается с его текстом.

**STEP**
- STEP Altium в режиме Single Part — это не одна деталь, а сотни независимых PRODUCT без сборки.
  step_merge удаляет их «паспорта» (SDR, PDS, PD, PDF, PRODUCT, PRODUCT_RELATED_PRODUCT_CATEGORY)
  и кладёт все тела в одно SHAPE_REPRESENTATION.
- Каркасные линии в моделях компонентов — `GEOMETRIC_CURVE_SET` (белые рамки в Компасе), удаляются.
- STEP писать с `write.surfacecurve.mode = 0` — в 2.4 раза меньше без потерь.
- FreeCAD всё равно раскладывает деталь на тела — это его настройка импорта (Compound merge / Reduce number of objects).

**Геометрия**
- Шрифт Altium рисует букву ломаной, проходящей по себе дважды → эквидистанта (offset) ломается.
  Поэтому каждый отрезок/дуга строится отдельно («стадион») и всё объединяется.
- После булевых операций грани раздроблены → сшить в оболочку и `ShapeUpgrade_UnifySameDomain`.
- Тонкие кольца большого радиуса рвутся при показе в CAD → дуги R ≥ 1 мм режутся по 10°.
  Мелкие дуги не трогать: файл раздувается в разы.
- OCP 8: списки — `OCP.collections.List_TopoDS_Shape`; `Bnd_Box.Get()` не работает → `CornerMin/Max`.
- Папку `_internal\vtk.libs` (~130 МБ) из сборки удалить нельзя: OCP без неё не загружается.

## 6а. Размер файла и форматы (v1.1)

**Откуда вес.** Замер на VCU_2027 (118 МБ): шелкография телом — 43 % файла. Вес не в числе букв, а в боковых
стенках: у тела каждое ребро контура — отдельная грань. Та же шелкография поверхностью: 10.7 МБ против 88.5 МБ.
- `silk_mode = "surface"` (по умолчанию): все надписи стороны — одна оболочка `SHELL_BASED_SURFACE_MODEL`
  ('Silk_Top' / 'Silk_Bottom') на 0.03 мм над платой; снизу нормаль вниз.
- Цвет поверхности дублируется STYLED_ITEM на каждую грань: цвет на SHELL_BASED_SURFACE_MODEL
  FreeCAD/OCC не читает (надписи были серыми).
- `round_numbers`: числа с ≥7 знаками после точки (без экспоненты) -> 1e-6 мм, ~ -8 %.
- Итог на VCU_2027: 118 -> 74.5 МБ (чистая выгрузка Altium с моделями — 69 МБ).

**Форматы** (`formats`, имена `{board}_214.step`, `{board}_242.step`, `{board}.prt`):
- 214 — основной (FILE_SCHEMA automotive_design).
- 242 — тот же файл с заголовком AP242 и APD `ap242_managed_model_based_3d_engineering` (`step_merge.to_ap242`).
  Экспериментально: проверено чтением OCC, в NX — не проверено.
- prt — `nx_export.py`: `STEP214UG\step214ug.exe <step> o=<prt> l=<log> d=step214ug.def` с переменными
  UGII_BASE_DIR, STEP214UG_DIR, ROSE_DB, ROSE (как в step214ug.cmd; сам .cmd не вызывать — при ошибке `pause`).
  Нужен NX и лицензия (адрес сервера — переменная окружения SPLM_LICENSE_SERVER); сервер проверяется TCP-подключением заранее.
  Скопировать транслятор без NX нельзя (библиотеки NX + лицензия Siemens).
- Почему в NX импорт 214 и 242 разный: журнал импорта 214 (`NX STEP AP214 V2212`) — 2585 тел, 0 ошибок,
  тела отдельные с цветами. Транслятор AP242 NX сделал из нашего файла одно тело без цветов — причина не
  выяснена (журнала 242 нет); для нашего файла правильный путь — 214.

## 7. Ограничения v1
- Windows; Altium Designer (проверено только 25.8.1). Exe без цифровой подписи.
- Gerber: не поддерживаются `%SR` и макросы с арифметикой (Altium их не выдаёт).
- Проверено на одном компьютере и плате VCU_2027.
- Выбор платы по умолчанию: с именем проекта, иначе первая.

## 8. Идеи на будущее
- Выбор цвета шелкографии (при белой маске белые надписи не видны).
- Показ толщины платы до выгрузки (нужно читать стек слоёв из .PcbDoc, это OLE-файл).
- Пакетная выгрузка нескольких проектов.
- Иконка и цифровая подпись exe.

## 9. История
- v1.1 (2026-11-30): шелкография поверхностью и округление чисел (VCU 118 -> 74.5 МБ), форматы STEP AP214 /
  AP242 / NX PRT с подписью формата в имени файла, проверка сервера лицензий NX. PRT ещё не проверен
  (сервер лицензий был недоступен).
  Окно: «Папка для выгрузки», значки «?» с подсказками у каждого пункта (тексты — словарь `HELP`
  в app.py, класс `Tooltip`), оранжевое напоминание про BRT VPN при отмеченном NX PRT.
- v1 (2026-11-29): окно, автозапуск Altium, шелкография, одна деталь, вопрос перед заменой файла,
  выбор цвета платы (`step_merge._recolor`: стили тела платы переводятся на новый цвет),
  толщина платы показывается после выгрузки (только информация; менять в Altium);
  вне `thickness_check_mm` (1.5–2.0 мм) — красное предупреждение в своём окне итога (`App.result_dialog`).
  Галочка меди убрана из окна (медь не нужна для сборок), осталась настройка `copper` в settings.json.
  Обновление 3D-моделей из библиотек (поле «Библиотека 3D-моделей», библиотеки проекта — автоматически),
  автонажатие окна «Component(s) Update Options». Проверено на VCU_2027 + BRT_Components: 2 мин 40 с, 118 МБ.
