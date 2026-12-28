# -*- coding: utf-8 -*-
"""
Окно программы pcb_step_plus: выбрать проект Altium -> получить STEP платы
одной деталью с шелкографией.

Настройки:
  settings.json рядом с exe — общие требования команды (цвета, толщины, медь, имя файла);
  %APPDATA%\\pcb_step_plus\\last.json — последний проект и папка (у каждого свои).
"""

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import traceback
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import altium_export
import nx_export
import pcb_step_plus as core
import proto_view
import report_ui
import ui_style
import updater
from ui_style import BRT

APP_TITLE = "PCB 2 STEP Converter"
APP_VERSION = "2.9.1"

# Типовые цвета паяльной маски (RGB 0..1). Значения подобраны на глаз, не по стандарту.
# режимы меди (core.COPPER_MODES) -> подписи в окне
COPPER_NAMES = {"none": "Нет", "open": "Открытая (без маски)", "all": "Вся (и под маской)"}
ORIGIN_NAMES = {"corner": "угол платы снизу", "altium": "как в Altium"}
AS_ALTIUM = "Как в Altium"
CUSTOM = "Свой цвет"
MIXED = "разные"                 # в поле «Цвет платы», когда у выделенных плат цвета разные
ALTIUM_CUSTOM = "Свой путь к X2.EXE"
BOARD_COLORS = {
    AS_ALTIUM: None,
    "Зелёный": [0.10, 0.45, 0.20],
    "Чёрный": [0.08, 0.08, 0.08],
    "Синий": [0.05, 0.20, 0.55],
    "Красный": [0.65, 0.08, 0.08],
    "Белый": [0.92, 0.92, 0.92],
    "Жёлтый": [0.85, 0.72, 0.10],
    "Фиолетовый": [0.35, 0.12, 0.50],
}


# Подсказки к пунктам окна (появляются при наведении на «?»)
HELP = {
    "boards": "Платы, которые нужно выгрузить. «Добавить проекты…» — выберите один или несколько "
              "файлов проекта Altium (.PrjPcb). Если в проекте несколько плат, программа спросит, какие взять.\n\n"
              "Платы выгружаются по очереди: Altium обрабатывает одну плату за раз, а пока он работает "
              "со следующей, программа уже собирает STEP предыдущей. Если одна плата не получилась, "
              "остальные всё равно выгрузятся.\n\n"
              "Программа сама откроет Altium, выгрузит данные и закроет его. Перед запуском "
              "сохраните работу и закройте Altium. Ваши проекты и платы не изменяются.",
    "altium": "Какой Altium Designer запускать для выгрузки.\n\n"
              "Выберите версию: путь к ней программа берёт из записей установщика Altium, даже если "
              "Altium стоит не в стандартной папке. Если версия не найдена, подставляется стандартный путь "
              "C:\\Program Files\\Altium\\ADxx\\X2.EXE.\n\n"
              "Если Altium стоит в другом месте, нажмите «Обзор…» и выберите файл X2.EXE в его папке.\n\n"
              "Справа от списка — версия выбранного Altium, при наведении на неё — полный путь. Программа проверена на AD 25; "
              "с AD 23 и AD 24 может не сработать — тогда пришлите журнал.",
    "out": "Куда сохранить результат. Если поле пустое — каждая плата в папку своего проекта.\n\n"
           "К имени файла дописывается формат: ПЛАТА_214.step, ПЛАТА_242.step, ПЛАТА.prt. С медью — ещё режим: "
           "ПЛАТА_Cu-open_214.step (открытая), ПЛАТА_Cu-all_214.step (вся).\n"
           "Если такой файл уже есть, программа спросит, заменить ли его.\n\n"
           "Раздел Gerber: у каждой платы своя папка ПЛАТА_Gerber — в указанной папке или, если поле "
           "пустое, в папке проекта в Production.\n\n"
           "Раздел Assembly: файл ПРОЕКТ_Assembly\\ПЛАТА_Assembly.html — в указанной папке или, если поле "
           "пустое, в папке проекта в Production.",
    "lib": "Библиотека посадочных мест BRT (обычно BRT_Components.PcbLib).\n\n"
           "Перед выгрузкой из неё подтягиваются актуальные 3D-модели компонентов — "
           "иначе вместо некоторых моделей могут оказаться серые коробки.\n\n"
           "Если к проекту в Altium подключены ещё какие-то библиотеки, программа тоже возьмёт "
           "из них модели. Если одна и та же деталь есть и там, и в библиотеке BRT, "
           "используется модель из BRT.\n\n"
           "Ваша плата в Altium при этом не меняется: новые модели попадают только в выгружаемый файл.",
    "color": "Цвет маски платы в модели. «Как в Altium» — цвет из проекта.\n"
             "Меняет только цвет модели, на проект не влияет.\n\n"
             "Цвет у каждой платы свой (колонка «Цвет» в списке). Выбор здесь применяется к выделенным "
             "в списке платам (несколько — с Ctrl или Shift) и к платам, которые вы добавите дальше. "
             "То же — правой кнопкой по строке списка.\n\n"
             "На белой плате белая шелкография будет плохо видна.",
    # подсказка из частей: строка — абзац; (картинка, текст) — картинка из assets слева, текст справа
    "copper": [
        "Медь на верхней и нижней стороне платы. Нужна, чтобы на модели были видны площадки, "
        "дорожки и отверстия. Медь ложится тонкой плёнкой поверх платы, поэтому файл растёт немного. "
        "Режим виден в имени файла: _Cu-open или _Cu-all (без меди — без приписки).",
        ("copper_none", "Нет\n"
                        "Плата одного цвета маски, меди не видно. Самый лёгкий файл."),
        ("copper_open", "Открытая (без маски)\n"
                        "Вся медь, которую не закрывает маска: площадки под компоненты, контакты разъёмов "
                        "и выводных деталей, кольца отверстий, тестовые точки, открытые полигоны. "
                        "Цвет золотистый, как у лужения. Для сборок обычно хватает. Файл больше примерно на 10 %."),
        ("copper_all", "Вся (и под маской)\n"
                       "Открытая медь и всё, что спрятано под маской: дорожки и полигоны. Они видны чуть "
                       "светлее платы, как на настоящей плате. Файл больше на 20–30 %."),
        "Переходные отверстия (via). Altium сам не вырезает их в модели. Программа вырезает в плате "
        "via диаметром от 1 мм — обычно это крепёжные отверстия — при любом режиме, даже «Нет». "
        "Мелкие via (0.3–0.6 мм) не вырезаются, чтобы не утяжелять файл: при включённой меди на их месте "
        "тёмная точка.",
    ],
    "one_body": "Делает модель платы легче для сборок в CAD.\n\n"
                "Без оптимизации в модели сотни отдельных тел: каждая надпись, дорожка и каждая часть "
                "компонента. С оптимизацией плата вместе с медью и надписями — одно тело, а каждый "
                "компонент — тоже одно тело. Сборка открывается быстрее, компонент выделяется целиком.\n\n"
                "Выгрузка при этом дольше: на 1–2 минуты, у большой платы с медью — до 5–6 минут.\n\n"
                "Начало координат: «угол платы снизу» — ноль в углу платы на нижней стороне; "
                "«как в Altium» — как в проекте Altium.",
    "thickness": "Толщина платы считается из стека слоёв Altium (Design » Layer Stack Manager) "
                 "сразу при добавлении платы в список: медь + диэлектрик + маска, как в 3D-модели Altium. "
                 "После выгрузки в списке остаётся толщина из готовой модели.\n\n"
                 "Если она вне 1.5–2.0 мм, строка красная, а перед выгрузкой программа переспросит: "
                 "часто это стек Altium по умолчанию (0.41 мм). Исправьте стек в Altium и выгрузите заново.",
    "formats": "STEP AP214 — рекомендуется всегда. Открывается в NX, Компас, Fusion, FreeCAD, "
               "AutoCAD и др. В NX импортируйте его транслятором STEP AP214: навигатор сборки пустой, "
               "а каждый компонент выделяется отдельно.\n\n"
               "STEP AP242 — по необходимости, если его требует заказчик или программа. "
               "Экспериментальный: в некоторых CAD (например, NX через транслятор 242) может прийти "
               "одним телом без цветов.\n\n"
               "NX PRT — только если на компьютере установлен Siemens NX. Получается готовая деталь NX, "
               "импорт не нужен. Нужен сервер лицензий NX: отключите сторонние VPN и подключитесь только "
               "через BRT VPN. Конвертация занимает несколько минут.\n\n"
               "Можно отметить несколько форматов сразу.",
    "gerber_files": "Что выгружается для производства (настройки — как в заказе плат BRT в Резоните, "
                    "Production-February-2026, и по инструкции Резонита):\n"
                    "- медь всех слоёв из стека (.GTL, .G1, .G2…, .GBL);\n"
                    "- паяльная маска (.GTS, .GBS) и маркировка (.GTO, .GBO);\n"
                    "- контур (.GM4), вырезы на Mechanical 3 (.GM3), профиль платы (.GM);\n"
                    "- программа сверления (.TXT) и отчёты (.EXTREP, .DRR).\n"
                    "Миллиметры, формат 4:4, встроенные апертуры, без зеркала.\n\n"
                    "Слои пасты нужны только для трафарета — Резонит советует согласовать это с ним, "
                    "обычно трафарет делают по слоям меди.\n\n"
                    "Результат: папка <плата>_Gerber с файлами, архив <плата>_gerber.zip (его загружать на сайт) и "
                    "<плата>_паспорт.txt — размер, слои, толщина, отверстия для формы заказа. "
                    "Отдельные платы и готовые панели выгружаются одинаково.",
    "gerber_bom": "Галочка «BOM (Excel)» — вместе с Gerber выгрузить перечень компонентов платы "
                  "<плата>_BOM.xlsx (в ту же папку <плата>_Gerber). Отдельного запуска Altium не нужно.\n\n"
                  "В таблице: обозначения, наименование (Comment), описание, корпус, SMD/THT, сторона, "
                  "количество на плату и на заказ, ссылки «Купить» и «Даташит», производитель и Part Number "
                  "(если заданы в схеме), колонка «Запаяно» — отмечать при пайке.\n\n"
                  "Ссылки берутся из параметров Link компонентов в схеме; магазин это или даташит, программа "
                  "определяет по адресу, порядок Link не важен. Оранжевые строки — замечания: нет ссылки на "
                  "магазин, нет описания, тот же Comment с другим корпусом.\n\n"
                  "«Комплектов» — сколько плат заказываете: на заказ = на плату × комплекты + запас на "
                  "пассивку (R, C, L, FB). Если в списке несколько плат — ещё общий лист BOM_закупка.xlsx: "
                  "одинаковые компоненты всех плат сложены.\n\n"
                  "Для панели BOM не делается (на ней нет компонентов) — выгружайте BOM для самих плат.",
    "gerber_outline":"Резонит ждёт контур платы на слое Mechanical 4, внутренние вырезы — на Mechanical 3.\n\n"
                      "Программа выгружает Mechanical 1, 3 и 4 и смотрит, где нарисован контур. "
                      "Если Mechanical 4 пуст, а на Mechanical 1 есть контур, файл Mechanical 1 отдаётся как "
                      "Mechanical 4 (.GM4). Проект в Altium при этом не меняется.\n\n"
                      "Если контура нет ни там, ни там, в паспорте и журнале будет предупреждение.",
    "gerber_rules": "Правила Резонита, две вкладки:\n"
                    "- выгрузка Gerber из Altium Designer — для тех, кто выгружает вручную или проверяет результат;\n"
                    "- требования к комплектам плат (несколько плат в одной заготовке): размер, зазоры, "
                    "перемычки, число плат.\n"
                    "На каждой вкладке — ссылка на страницу сайта.",
    "models": "Перед выгрузкой обновить 3D-модели компонентов из библиотеки "
              "(как Tools » Update From PCB Libraries в Altium). Плата в Altium не меняется.\n"
              "Для этого нужно указать библиотеку 3D-моделей.\n\n"
              "Снимите галочку, если нужны модели компонентов такими, какие используются в проекте, "
              "без обновления. Тогда библиотеку можно не указывать.",
    "proto_tech": [
        "Как будет перенесён рисунок на медь. От этого зависит, что на шаблоне чёрное.",
        ("proto_lut", "ЛУТ (утюг, тонер)\n"
                      "Печать лазерным принтером на глянцевой бумаге, перенос тонера утюгом или ламинатором. "
                      "Тонер защищает медь от травления, поэтому медь чёрная на белом."),
        ("proto_film", "Фоторезист плёночный (негативный)\n"
                       "Плёнка на плате, сверху фотошаблон на прозрачной плёнке. Засвеченный ультрафиолетом "
                       "резист остаётся, поэтому медь прозрачная (белая), а то, что стравится, — чёрное."),
        ("proto_positive", "Фоторезист позитивный\n"
                           "Аэрозоль (например, Positiv 20) или заводские засвеченные платы. Засвеченный резист "
                           "смывается, поэтому медь снова чёрная на белом, как у ЛУТ."),
        "Зеркалирование. Напечатанная сторона кладётся к меди, поэтому верхний слой печатается "
        "зеркально, нижний — НЕЗЕРКАЛЬНО. Для фоторезиста это можно поменять — пункт «Плёнка на плате».",
    ],
    "proto_sides": [
        "Какие слои меди положить в PDF. «Авто» смотрит, на каких слоях Top Layer и Bottom Layer есть "
        "рисунок: двухсторонняя плата — оба шаблона на одном листе рядом.",
        ("proto_top", "Верхний\nТолько Top Layer. Печатается зеркально: тонер ложится к меди, и рисунок "
                      "на плате получается таким, как в Altium сверху."),
        ("proto_bottom", "Нижний\nТолько Bottom Layer, НЕЗЕРКАЛЬНО. Так обычно делают односторонние платы "
                         "под выводные компоненты: детали сверху, медь снизу."),
        ("proto_both", "Оба\nДвухсторонняя плата: верх зеркально, низ НЕЗЕРКАЛЬНО. Совмещайте листы "
                       "по крестикам в углах (их можно проколоть иглой и вставить штифты)."),
        "Ручной выбор нужен, если «Авто» ошибся: например, на нижнем слое только надпись, а плата "
        "односторонняя.",
    ],
    "proto_mask": [
        "Только для фоторезиста. Шаблон для фотоотверждаемой паяльной маски (краска, которая твердеет "
        "под ультрафиолетом) — на отдельном листе после меди, для каждой стороны свой.",
        ("proto_cu", "Медь\nТот же участок платы: шаблон меди."),
        ("proto_mask", "Маска\nЧёрное — где маски не будет: площадки, отверстия, открытая медь (то, что в "
                       "Altium на слоях Top/Bottom Solder). Под чёрным краска не засветится и смоется. Белое "
                       "— маска останется."),
        "Шаблон маски зеркалится так же, как медь той же стороны. Совмещайте его с платой по площадкам "
        "и крестикам.",
    ],
    "proto_flip": [
        "Только для фоторезиста. Какой стороной вы положите прозрачную плёнку с напечатанным шаблоном на "
        "плату, когда будете засвечивать. От этого зависит, печатать шаблон зеркально или нет.",
        ("proto_flip_off", "Галочки нет — печатью к плате (обычно)\n"
                           "Тонер прижат прямо к резисту, свет не подтекает под края дорожек — рисунок "
                           "самый чёткий. Верх печатается зеркально, низ — НЕЗЕРКАЛЬНО."),
        ("proto_flip_on", "Галочка — печатью вверх, к лампе\n"
                          "Плёнка перевёрнута, поэтому и зеркалирование наоборот: верх НЕЗЕРКАЛЬНО, низ — "
                          "зеркально. Края чуть менее чёткие (между тонером и платой — толщина плёнки)."),
        "Как проверить: положите плёнку на плату так, как будете засвечивать, и посмотрите на эту "
        "сторону платы — надписи в меди должны читаться нормально, не задом наперёд. Для ЛУТ пункт "
        "недоступен: там тонер всегда переносится прямо на медь.",
    ],
    "proto_scale": [
        "По умолчанию 1:1 — шаблон в натуральную величину, поле заблокировано. Свой масштаб нужен "
        "редко: если принтер стабильно печатает чуть мельче или крупнее (например, 100,5 %), или для "
        "пробной печати крупнее, чтобы рассмотреть мелкие места.",
        ("proto_ruler", "Контрольная линейка\nВнизу каждого листа — отрезок ровно 50 мм (он не "
                        "масштабируется). Приложите линейку: если не 50 мм, в окне печати включен «По "
                        "размеру страницы» — нужен «Фактический размер» / 100 %."),
    ],
    "proto_print": [
        "Что ещё есть на шаблоне.",
        ("proto_drill", "Точки центров отверстий\nМаленькая точка без тонера (на негативе — тёмная) в "
                        "центре каждой площадки с отверстием. После травления в меди остаётся ямка, и "
                        "сверло не уходит в сторону. Для сверловки на станке можно выключить."),
        ("proto_marks", "Метки совмещения\nКрестики в четырёх углах вне платы. По ним совмещаются "
                        "верх с низом и маска с медью. Над шаблоном подпись: плата, сторона, медь или "
                        "маска, ЗЕРКАЛЬНО или НЕЗЕРКАЛЬНО."),
        "Копий — сколько раз повторить каждый шаблон (если перенос не удался, не нужно печатать "
        "заново). Не влезают на лист — переходят на следующий. Плата не влезает на A4 — лист "
        "поворачивается, затем A3.",
    ],
    "proto_view": "Листы готового PDF выбранной платы — то, что уйдёт на принтер. Стрелки листают "
                  "листы, «Открыть PDF» открывает файл для печати.\n\n"
                  "Печатайте с масштабом 100 % («Фактический размер»), без «По размеру страницы». "
                  "Проверьте линейкой контрольный отрезок 50 мм внизу листа.",
    "assembly": "Помощник ручной пайки: один HTML-файл, открывается в любом браузере без интернета.\n\n"
                "В нём плата сверху и снизу (2D и 3D, можно крутить) и вкладки: BOM — все позиции таблицей "
                "со ссылками, Guide — текущая позиция крупно, Parts — все компоненты по одному. Позиция одна "
                "на обе стороны (все резисторы одного номинала — за один подход), тип SMD/THT и сторона — "
                "рядом. Выбранная позиция подсвечивает площадки и места всех своих компонентов; отмеченный "
                "«Запаян» компонент появляется на плате. Настройки (⚙): светлая тема, порядок пайки.\n\n"
                "Прогресс хранится в браузере на этом компьютере и не теряется при закрытии. Чтобы передать "
                "его другому человеку или на другой компьютер — меню ⋯ » «Сохранить прогресс в файл» и «Загрузить».\n\n"
                "Несколько одинаковых плат — кнопка «+» в шапке файла («Плата 1 из 1»): у каждой свой прогресс.\n"
                "«3D-вид» — окно 3D с моделями компонентов; без него файл легче.\n\n"
                "Altium запускается один раз на плату: Gerber, сверловка, STEP и площадки компонентов. "
                "Ссылки «Купить» и «Даташит» — из параметров Link в схеме, как в BOM.\n\n"
                "В списке плат колонка «Сборка» показывает, собран ли файл. Открыть его — кнопка "
                "«Открыть в браузере» на панели «Сборка» справа или правая кнопка по строке.",
    "asm_view": "Готовый HTML выбранной платы: как плата выглядит в нём сверху и снизу, у каких компонентов "
                "нет 3D-модели (в файле они только подсвечиваются площадками, картинки нет).\n\n"
                "Если плату (.PcbDoc) меняли после выгрузки, сверху будет предупреждение — соберите HTML заново. "
                "Прогресс пайки после новой выгрузки сохраняется.\n\n"
                "Прогресс в окне не виден: он хранится в браузере.",
    "prt_files": "Готовые файлы STEP, которые нужно перевести в NX PRT: из этой программы, из Altium "
                 "или от поставщика компонента. Altium здесь не нужен.\n\n"
                 "Файлы переводятся по очереди транслятором NX (step214ug), как формат «NX PRT» в разделе "
                 "PCB → STEP. Сам STEP не меняется.",
    "prt_out": "Пусто — PRT кладётся рядом со своим STEP, с тем же именем (CMUX2027_214.step -> "
               "CMUX2027_214.prt). Если указана папка, все PRT попадут в неё.\n\n"
               "Если такой PRT уже есть, программа переспросит перед перезаписью.",
    "prt_nx": "Нужен установленный Siemens NX и доступ к серверу лицензий NX. Сервер доступен только "
              "через BRT VPN: сторонние VPN отключите.",
}


REZONIT_URL = ("https://www.rezonit.ru/directory/v-pomoshch-konstruktoru/instrukcii-po-eksportu-gerber-dannyh/"
               "eksport-iz-sapr-altium-designer/")
# Пересказ инструкции Резонита «Экспорт из Altium Designer» (страница REZONIT_URL, прочитана 2026-12-07)
REZONIT_RULES = (
    ("Контур платы", "Контур — на слое Mechanical 4, внутренние вырезы в плате — на Mechanical 3. "
                     "Если у платы контур на Mechanical 1, программа отдаёт его как Mechanical 4."),
    ("Единицы и формат (вкладка General)", "Миллиметры, формат 4:4 или 4:5 (дюймы — 2:4 или 2:5). "
                                           "Меньше 4 знаков после запятой — могут уменьшиться зазоры."),
    ("Слои (вкладка Layers)", "Медь всех слоёв (Top, Mid, Plane, Bottom), маска (Solder) и маркировка (Overlay) "
                              "тех сторон, где они нужны, механические слои с контуром. Не нужны: Paste (для "
                              "трафарета — согласовать с Резонитом), KeepOut, Pad Master. Колонки Mirror и Plot "
                              "справа не отмечать. Include unconnected mid-layer pads — включить."),
    ("Апертуры и Advanced", "Embedded apertures (RS274X) — включить. Остальное по умолчанию; если плата не "
                            "помещается на плёнку — Position on Film: Center on film."),
    ("Сверловка", "File » Fabrication Outputs » NC Drill Files: миллиметры, 4:4. Файл программы сверления — .TXT. "
                  "Вкладка Drill Drawing не нужна (сверлят на станках с ЧПУ)."),
    ("Что отправлять", "Gerber-файлы, .TXT и отчёты .EXTREP (о Gerber) и .DRR (о сверловке)."),
    ("Материалы", "Библиотека материалов Резонита для Layer Stack Manager: Tools » Material Library » "
                  "Load » Rezonit.xml (файл — на сайте Резонита)."),
)
REZONIT_KITS_URL = ("https://www.rezonit.ru/pcb/mnogosloynye-pechatnye-platy/urgent/"
                    "?active_tab=other#trebovaniya_k_komplektam")
# Требования Резонита к комплектам плат (несколько плат в одной заготовке, как панели PCB1–PCB4).
# Со страницы REZONIT_KITS_URL («Срочные многослойные печатные платы», вкладка «Требования к комплектам»),
# прочитана 2026-12-07; значения — как на сайте.
REZONIT_KITS = (
    ("Плат в комплекте", "не более 5"),
    ("Размер комплекта", "не более 160.0 × 190.0 мм"),
    ("Площадь комплекта", "не менее 0.3 дм²"),
    ("Зазор между платами", "не менее 2.0 мм"),
    ("Перемычки (mill tabs)", "не менее одной перемычки шириной 1.5 мм на каждой из сторон — для "
                              "жёсткости комплекта"),
    ("Материал и отделка", "толщина материала и фольги, цвет маски и маркировки, финишное покрытие — "
                           "одинаковые для всех плат комплекта"),
    ("Площадь трассировки", "отношение площади трассировки к площади платы у плат комплекта не должно "
                            "отличаться больше чем в 2 раза"),
    ("Форма и контур", "контур фрезеруется у комплектов в групповой заготовке независимо от площади; линия "
                       "скрайбирования проходит только через весь комплект. Стандартная форма — прямоугольник: "
                       "непрямоугольные комплекты, с вырезами или пазами по краю, круглые платы — с полями по 5 мм."),
)


class Tooltip:
    """Всплывающая подсказка при наведении мыши на виджет.
    text — строка или список частей: строка — абзац, (картинка, текст) — картинка из assets слева
    (ui_style.image; нет файла — только текст), текст справа, первая строка текста жирная;
    функция(рамка) — рисует свою часть сама (цветная легенда категорий в разделе «Отчёты»)."""

    def __init__(self, widget, text, delay_ms=300):
        self.widget, self.text, self.delay = widget, text, delay_ms
        self.tip = None
        self.job = None
        widget.tooltip = self          # чтобы подсказку можно было показать из кода (проверка)
        widget.bind("<Enter>", self._schedule)
        widget.bind("<Leave>", self._hide)

    def _schedule(self, _e=None):
        self.job = self.widget.after(self.delay, self._show)

    def _show(self):
        if self.tip:
            return
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.attributes("-topmost", True)     # подсказка всегда поверх окон
        self.tip.wm_geometry("+%d+%d" % (x, y))
        if isinstance(self.text, str):
            tk.Label(self.tip, text=self.text, justify="left", wraplength=420, bg="#FFFFFF", fg=BRT["text"],
                     relief="solid", borderwidth=1, padx=10, pady=8, font=(ui_style.FONT, 9)).pack()
        else:
            self._parts()
        # большая подсказка не должна уходить за край экрана: иначе — над значком / левее
        self.tip.update_idletasks()
        w, h = self.tip.winfo_reqwidth(), self.tip.winfo_reqheight()
        sw, sh = self.tip.winfo_screenwidth(), self.tip.winfo_screenheight()
        if y + h > sh - 40:
            y = max(0, self.widget.winfo_rooty() - h - 4)
        x = max(0, min(x, sw - w - 4))
        self.tip.wm_geometry("+%d+%d" % (x, y))

    def _parts(self):
        box = tk.Frame(self.tip, bg="#FFFFFF", highlightthickness=1, highlightbackground=BRT["text"],
                       padx=10, pady=8)
        box.pack()
        row = None                    # подряд идущие (картинка, текст) — колонки одного ряда
        for part in self.text:
            if isinstance(part, str):
                row = None
                tk.Label(box, text=part, justify="left", anchor="w", wraplength=760, bg="#FFFFFF",
                         fg=BRT["text"], font=(ui_style.FONT, 9)).pack(fill="x", pady=4)
                continue
            if callable(part):
                row = None
                part(box)
                continue
            if row is None:
                row = tk.Frame(box, bg="#FFFFFF")
                row.pack(fill="x", pady=4)
            img, txt = part
            col = tk.Frame(row, bg="#FFFFFF")
            col.pack(side="left", anchor="n", padx=(0, 12))
            width = 240
            if ui_style.image(img):
                tk.Label(col, image=ui_style.image(img), bg="#FFFFFF", bd=1, relief="solid").pack(anchor="w")
                width = ui_style.image(img).width()
            title, _, body = txt.partition("\n")
            tk.Label(col, text=title, justify="left", anchor="w", bg="#FFFFFF", fg=BRT["text"],
                     font=(ui_style.FONT, 9, "bold")).pack(fill="x", pady=(4, 0))
            tk.Label(col, text=body, justify="left", anchor="w", wraplength=width, bg="#FFFFFF",
                     fg=BRT["text"], font=(ui_style.FONT, 9)).pack(fill="x")

    def _hide(self, _e=None):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.tip:
            self.tip.destroy()
            self.tip = None


PROTO_TECHS = {"lut": "ЛУТ (утюг, тонер)", "film": "Фоторезист плёночный (негативный)",
               "positive": "Фоторезист позитивный (аэрозоль)"}
PROTO_SIDES = {"auto": "Авто (по рисунку меди)", "top": "Верхний", "bottom": "Нижний",
               "both": "Оба (двухсторонняя)"}


def proto_pngs(info, job):
    """Картинки листов PDF для панели «Шаблоны» — во временной папке (в папку пользователя не кладём)."""
    import hashlib
    import proto_pdf
    folder = os.path.join(tempfile.gettempdir(), "pcb_step_plus_proto")
    os.makedirs(folder, exist_ok=True)
    tag = hashlib.md5(os.path.normcase(info["pdf"]).encode("utf-8")).hexdigest()[:10]
    out = []
    for n, pg in enumerate(info["pages"], 1):
        p = os.path.join(folder, "%s_%d.png" % (tag, n))
        proto_pdf.render(pg, 5.0).save(p)
        out.append(p)
    return out


def help_icon(parent, text, size=15, bg=None):
    """Маленький голубой кружок «?» с подсказкой (сглаженная картинка из assets)."""
    bg = bg or BRT["card"]
    if ui_style.image("help"):
        c = tk.Label(parent, image=ui_style.image("help"), bg=bg, bd=0, cursor="question_arrow")
    else:
        c = tk.Canvas(parent, width=size, height=size, highlightthickness=0, bd=0, bg=bg,
                      cursor="question_arrow")
        c.create_oval(1, 1, size - 1, size - 1, fill=BRT["blue"], outline=BRT["blue"])
        c.create_text(size / 2, size / 2, text="?", fill="white", font=(ui_style.FONT, 8, "bold"))
    Tooltip(c, text)
    return c


def label_with_help(frm, row, text, help_text, pad):
    """Подпись пункта в первой колонке карточки + значок «?»."""
    f = ttk.Frame(frm, style="Card.TFrame")
    f.grid(row=row, column=0, sticky="w", **pad)
    ttk.Label(f, text=text, style="Card.TLabel").pack(side="left")
    help_icon(f, help_text).pack(side="left", padx=(4, 0))
    return f


def app_dir():
    """Папка exe (или скрипта при запуске из исходников)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource(name):
    """Файл, упакованный в exe (папка assets), или из исходников."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def load_settings():
    opt = json.loads(json.dumps(core.DEFAULTS))        # глубокая копия
    path = os.path.join(app_dir(), "settings.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if k.startswith("_"):
                continue                                # комментарии в файле
            if isinstance(v, dict) and isinstance(opt.get(k), dict):
                opt[k].update(v)
            else:
                opt[k] = v
    return opt


LAST = os.path.join(os.environ.get("APPDATA", app_dir()), "pcb_step_plus", "last.json")


def load_last():
    try:
        with open(LAST, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_last(d):
    try:
        os.makedirs(os.path.dirname(LAST), exist_ok=True)
        with open(LAST, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self, notice=""):
        """notice — чем закончилось обновление: "--updated", "--update-failed" или пусто."""
        super().__init__()
        self.title(APP_TITLE)
        try:
            self.iconbitmap(default=resource("icon.ico"))   # default= — и для всех дочерних окон
        except tk.TclError:
            pass                                             # без иконки программа тоже работает
        ui_style.apply_style(self, resource)
        self.geometry("1340x800")
        self.minsize(900, 560)
        self.opt = load_settings()
        last = load_last()
        self.q = queue.Queue()
        self.worker = None
        self.mode = "step"                   # раздел: "step", "gerber" или "assembly" (левая панель)
        self.jobs = []                     # [(проект, плата)] в порядке списка
        self.pre_thick = {}                  # плата -> толщина по стеку слоёв (мм) или None
        self.stacks = {}                     # плата -> результат altium_export.pcb_stack
        self.colors = {}                     # job_key -> (название цвета, [r, g, b] 0..1 или None)
        self.asm_html = dict(last.get("asm_html", {}))   # job_key -> путь к последнему HTML сборки

        ui_style.Header(self, resource("logo_header.png"), APP_TITLE,
                        "Bauman Racing Team  ·  проект Altium → STEP-модель, Gerber, помощник пайки и отчёты  ·  v"
                        + APP_VERSION).pack(fill="x")
        tk.Frame(self, height=4, bg=BRT["orange"]).pack(fill="x")      # оранжевая полоса под шапкой

        # слева — разделы программы; список плат и стек общие, меняются настройки и кнопка
        main = tk.Frame(self, bg=BRT["bg"])
        main.pack(fill="both", expand=True)
        self.nav = ui_style.NavBar(main, self.set_mode, on_toggle=self.on_nav_toggle)
        self.nav.pack(side="left", fill="y")
        self.init_update(notice)             # кнопка обновления внизу панели
        # подпункты спрятаны под стрелкой у раздела; какие разделы раскрыты — в last.json
        self.nav.add("step", "PCB → STEP", "3D-модель для CAD")
        self.nav.add_sub("prt", "STEP → PRT", "перевод в NX")
        self.nav.add("gerber", "Gerber", "файлы для производства")
        self.nav.add_sub("proto", "Prototype", "ЛУТ, фоторезист")
        self.nav.add("assembly", "Assembly", "помощник пайки")
        for k in last.get("nav_open", []):
            self.nav.expand(k, True)
        self.nav.add("report", "Отчёты", "ревью и отчёты в Word")
        body = ttk.Frame(main, padding=(16, 14, 16, 12))
        body.pack(side="left", fill="both", expand=True)
        pad = {"padx": 6, "pady": 4}
        # Области окна разделены перегородками, их тянут мышью (курсор — стрелка):
        #   vpaned (по вертикали): сверху платы, настройки и стек; снизу кнопка и журнал;
        #   paned (по горизонтали): слева платы и настройки, справа стек слоёв / сборка;
        #   lpaned (по вертикали): список плат и настройки.
        # У каждой области свой минимум; настройки, если не помещаются, листаются (ui_style.ScrollArea).
        # Положение перегородок и размер окна запоминаются в last.json при закрытии (save_layout).
        def pw(parent, orient):
            return tk.PanedWindow(parent, orient=orient, bg=BRT["bg"], bd=0, sashwidth=12, sashrelief="flat",
                                  opaqueresize=True, sashcursor="sb_h_double_arrow" if orient == "horizontal"
                                  else "sb_v_double_arrow")
        self.vpaned = pw(body, "vertical")
        self.vpaned.pack(fill="both", expand=True)
        self.paned = pw(self.vpaned, "horizontal")
        act = ttk.Frame(self.vpaned)
        self.vpaned.add(self.paned, minsize=260, stretch="always")
        self.vpaned.add(act, minsize=110, stretch="never")
        self.lpaned = pw(self.paned, "vertical")
        right = ttk.Frame(self.paned)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.paned.add(self.lpaned, minsize=420, stretch="always")
        self.paned.add(right, minsize=260, width=420, stretch="never")

        # ---- карточка «Платы»: список, выгружаются по очереди ----
        # в разделе STEP → PRT на том же месте — список файлов STEP (set_mode меняет карточки)
        slot = ttk.Frame(self.lpaned)
        slot.columnconfigure(0, weight=1)
        slot.rowconfigure(0, weight=1)
        self.lpaned.add(slot, minsize=110, stretch="always")
        c_boards, ib = ui_style.card(slot, "Платы", HELP["boards"], help_icon)
        c_boards.grid(row=0, column=0, sticky="nsew")
        self.c_boards = c_boards
        self.btn_clear = ttk.Button(ib.head, text="Очистить", command=self.clear_jobs)
        self.btn_clear.pack(side="right")
        self.btn_del = ttk.Button(ib.head, text="Убрать", command=self.remove_selected)
        self.btn_del.pack(side="right", padx=6)
        self.btn_add = ttk.Button(ib.head, text="+ Добавить проекты…", style="Blue.TButton",
                                  command=self.add_projects)
        self.btn_add.pack(side="right")
        tf = ttk.Frame(ib, style="Card.TFrame")
        tf.pack(fill="both", expand=True)
        tf.columnconfigure(0, weight=1)
        tf.rowconfigure(0, weight=1)
        # первая колонка (#0) — образец цвета и имя платы; колонки не растягиваются, «Проект» — по
        # длине самого длинного пути, лишнее листается горизонтальной полосой
        # «Сборка» (asm) видна только в разделе Assembly (displaycolumns в set_mode)
        self.tree = ttk.Treeview(tf, columns=("status", "thick", "color", "project", "asm"), show="tree headings",
                                 height=5, selectmode="extended",   # 5 строк: место под строку Altium
                                 displaycolumns=("status", "thick", "color", "project"))
        self.tree.heading("#0", text="Плата", anchor="w")
        self.tree.column("#0", width=170, minwidth=120, stretch=False, anchor="w")
        for col, title, w in (("status", "Состояние", 110), ("thick", "Толщина", 75),
                              ("color", "Цвет", 120), ("project", "Проект", 260), ("asm", "Сборка", 90)):
            self.tree.heading(col, text=title, anchor="w")
            self.tree.column(col, width=w, minwidth=60, stretch=False, anchor="w")
        self.tree.tag_configure("bad", foreground=BRT["red"])
        self.tree.tag_configure("ok", foreground=BRT["green"])
        self.tree.tag_configure("warn", foreground="#b35c00")
        self.tree.tag_configure("odd", background="#F5F9FD")
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.xsb = ttk.Scrollbar(tf, orient="horizontal", command=self.tree.xview)
        self.xsb.grid(row=1, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=sb.set, xscrollcommand=self.on_xscroll)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Configure>", lambda e: self.fit_project_column())
        self.tree.bind("<Button-3>", self.color_menu)
        self.project_font = tkfont.nametofont("TkDefaultFont")

        # ---- карточка «Стек слоёв»: предпросмотр выбранной платы ----
        c_stack, ist = ui_style.card(right, "Стек слоёв", HELP["thickness"], help_icon)
        c_stack.grid(row=0, column=0, sticky="nsew")
        self.stack_view = ui_style.StackView(ist, self.thickness_bad, width=390, height=300)
        self.stack_view.pack(fill="both", expand=True)
        # в разделе Assembly на том же месте — готовый HTML выбранной платы (set_mode меняет карточки)
        self.c_stack = c_stack
        self.c_asm, ia = ui_style.card(right, "Сборка", HELP["asm_view"], help_icon)
        self.c_asm.grid(row=0, column=0, sticky="nsew")
        self.asm_view = ui_style.AsmView(ia, on_open=lambda: self.open_selected(self.open_html),
                                         on_folder=lambda: self.open_selected(self.open_html_folder))
        self.asm_view.pack(fill="both", expand=True)
        self.c_asm.grid_remove()
        # в разделе Prototype на том же месте — листы готового PDF
        self.c_proto, ipv = ui_style.card(right, "Шаблоны", HELP["proto_view"], help_icon)
        self.c_proto.grid(row=0, column=0, sticky="nsew")
        self.proto_view = proto_view.ProtoPreview(ipv)
        self.proto_view.pack(fill="both", expand=True)
        self.c_proto.grid_remove()
        self.proto_res = last.get("proto_res", {})   # ключ платы -> {"pdf", "png", "info"}
        self.asm_cache = {}                  # путь HTML -> (время изменения, сводка assembly.read_summary)

        # ---- раздел STEP → PRT: список файлов STEP ----
        self.prt_files = []                  # пути STEP в порядке списка
        self.c_files, ifl = ui_style.card(slot, "Файлы STEP", HELP["prt_files"], help_icon)
        self.c_files.grid(row=0, column=0, sticky="nsew")
        self.btn_fclear = ttk.Button(ifl.head, text="Очистить", command=self.clear_prt_files)
        self.btn_fclear.pack(side="right")
        self.btn_fdel = ttk.Button(ifl.head, text="Убрать", command=self.remove_prt_files)
        self.btn_fdel.pack(side="right", padx=6)
        self.btn_fadd = ttk.Button(ifl.head, text="+ Добавить STEP…", style="Blue.TButton",
                                   command=self.add_prt_dialog)
        self.btn_fadd.pack(side="right")
        ff = ttk.Frame(ifl, style="Card.TFrame")
        ff.pack(fill="both", expand=True)
        ff.columnconfigure(0, weight=1)
        ff.rowconfigure(0, weight=1)
        self.ftree = ttk.Treeview(ff, columns=("status", "size", "folder"), show="tree headings",
                                  height=5, selectmode="extended")
        self.ftree.heading("#0", text="Файл", anchor="w")
        self.ftree.column("#0", width=230, minwidth=120, stretch=False, anchor="w")
        for col, title, w in (("status", "Состояние", 110), ("size", "Размер", 80), ("folder", "Папка", 400)):
            self.ftree.heading(col, text=title, anchor="w")
            self.ftree.column(col, width=w, minwidth=60, stretch=(col == "folder"), anchor="w")
        for tag, color in (("bad", BRT["red"]), ("ok", BRT["green"]), ("warn", "#b35c00")):
            self.ftree.tag_configure(tag, foreground=color)
        self.ftree.tag_configure("odd", background="#F5F9FD")
        self.ftree.grid(row=0, column=0, sticky="nsew")
        fsb = ttk.Scrollbar(ff, orient="vertical", command=self.ftree.yview)
        fsb.grid(row=0, column=1, sticky="ns")
        fxsb = ttk.Scrollbar(ff, orient="horizontal", command=self.ftree.xview)
        fxsb.grid(row=1, column=0, sticky="ew")
        self.ftree.configure(yscrollcommand=fsb.set, xscrollcommand=fxsb.set)
        self.c_files.grid_remove()

        # справа в разделе STEP → PRT — что делает перевод
        self.c_prt, ip = ui_style.card(right, "STEP → PRT")
        self.c_prt.grid(row=0, column=0, sticky="nsew")
        prt_info = ttk.Label(ip, style="Card.TLabel", justify="left", wraplength=360, text=(
            "Перевод готовых STEP в формат NX (.prt) без Altium.\n\n"
            "1. Добавьте файлы STEP: «+ Добавить STEP…».\n"
            "2. Подключитесь к BRT VPN — нужен сервер лицензий NX.\n"
            "3. Нажмите «Конвертировать в PRT».\n\n"
            "Файлы переводятся по очереди, на большую плату уходит несколько минут. "
            "Сам STEP не меняется. Кнопка ✕ останавливает перевод."))
        prt_info.pack(anchor="nw", fill="x")
        prt_info.bind("<Configure>", lambda e: prt_info.configure(wraplength=max(e.width - 4, 150)))
        self.c_prt.grid_remove()

        # ---- карточка «Настройки» ----
        c_set, set_area = ui_style.card(self.lpaned, "Настройки")
        self.lpaned.add(c_set, minsize=110, stretch="never")
        self.set_scroll = ui_style.ScrollArea(set_area)
        self.set_scroll.pack(fill="both", expand=True)
        frm = self.set_scroll.body
        frm.columnconfigure(1, weight=1)

        # версия Altium Designer: AD25/24/23 (путь из реестра или стандартный) или свой X2.EXE
        label_with_help(frm, 0, "Altium Designer:", HELP["altium"], pad)
        self.init_altium(last)
        arow = ttk.Frame(frm, style="Card.TFrame")
        arow.grid(row=0, column=1, sticky="w", **pad)
        self.cb_altium = ttk.Combobox(arow, textvariable=self.v_altium, state="readonly", width=22,
                                      values=list(self.altium_labels) + [ALTIUM_CUSTOM])
        self.cb_altium.pack(side="left")
        self.cb_altium.bind("<<ComboboxSelected>>", self.on_altium)
        ttk.Button(frm, text="Обзор…", command=self.pick_altium).grid(row=0, column=2, **pad)
        # версия — в той же строке (на экране 1920x1080 при 125 % лишняя строка съедает журнал),
        # полный путь — в подсказке при наведении и в журнале
        self.lbl_altium = tk.Label(arow, bg=BRT["card"], anchor="w", font=(ui_style.FONT, 9),
                                   cursor="question_arrow")
        self.lbl_altium.pack(side="left", padx=(10, 0))
        Tooltip(self.lbl_altium, "")
        self.update_altium_info()

        label_with_help(frm, 2, "Папка для выгрузки:", HELP["out"], pad)
        self.v_out = tk.StringVar(value=last.get("out", ""))
        ttk.Entry(frm, textvariable=self.v_out).grid(row=2, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Обзор…", command=self.pick_out).grid(row=2, column=2, **pad)
        # текст зависит от раздела; в узком окне переносится, а не обрезается
        self.lbl_out = ttk.Label(frm, style="Muted.TLabel", wraplength=300)
        self.lbl_out.grid(row=3, column=1, columnspan=2, sticky="ew", padx=6)
        # перенос по фактической ширине ячейки: при любом размере окна текст не уходит за край
        self.lbl_out.bind("<Configure>",
                          lambda e: self.lbl_out.configure(wraplength=max(e.width - 4, 100)))
        self.settings_frm = frm

        # библиотека 3D-моделей: применяется последней (приоритет), библиотеки проекта — сами
        label_with_help(frm, 4, "Библиотека 3D-моделей:", HELP["lib"], pad)
        self.v_lib = tk.StringVar(value=last.get("models_library", self.opt.get("models_library", "")))
        ttk.Entry(frm, textvariable=self.v_lib).grid(row=4, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Обзор…", command=self.pick_lib).grid(row=4, column=2, **pad)
        ttk.Label(frm, text="Файл BRT_Components.PcbLib — из него берутся 3D-модели компонентов",
                  style="Muted.TLabel").grid(row=5, column=1, columnspan=2, sticky="w", padx=6)

        # цвет платы: список типовых цветов маски + своя палитра. Применяется к выделенным платам;
        # board_rgb / v_color — последний выбор, его получают новые платы
        label_with_help(frm, 6, "Цвет платы:", HELP["color"], pad)
        crow = ttk.Frame(frm, style="Card.TFrame")
        crow.grid(row=6, column=1, columnspan=2, sticky="w", **pad)
        self.board_rgb = last.get("board_color_rgb", self.opt.get("board_color"))
        self.v_color = tk.StringVar(value=last.get("board_color_name",
                                                   AS_ALTIUM if self.board_rgb is None else CUSTOM))
        names = list(BOARD_COLORS.keys())
        self.cb_color = ttk.Combobox(crow, textvariable=self.v_color, state="readonly", width=22,
                                     values=names + [CUSTOM])
        self.cb_color.pack(side="left")
        self.cb_color.bind("<<ComboboxSelected>>", self.on_color)
        # образец цвета: плашка в рост поля ввода, тонкая рамка как у полей
        self.swatch = tk.Label(crow, width=9, relief="flat", bd=0, highlightthickness=1,
                               highlightbackground="#B9C8D8", highlightcolor="#B9C8D8",
                               font=(ui_style.FONT, 8), fg=BRT["muted"], pady=4)
        self.swatch.pack(side="left", padx=8)
        self.btn_color = ttk.Button(crow, text="Другой…", command=self.pick_color)
        self.btn_color.pack(side="left")
        self.board_color_name = self.v_color.get()
        if self.board_color_name not in BOARD_COLORS:
            self.board_color_name = CUSTOM if self.board_rgb else AS_ALTIUM

        # форматы: имя файла получает подпись формата (_214.step, _242.step, .prt)
        label_with_help(frm, 7, "Форматы:", HELP["formats"], pad)
        frow = ttk.Frame(frm, style="Card.TFrame")
        frow.grid(row=7, column=1, columnspan=2, sticky="w", **pad)
        fmts = last.get("formats", self.opt.get("formats", ["214"]))
        self.nx_dir = self.opt.get("nx_dir") or nx_export.find_nx()
        self.v_fmt = {}
        for key, text in (("214", "STEP AP214 (рекомендуется)"), ("242", "STEP AP242"),
                          ("prt", "NX PRT" if self.nx_dir else "NX PRT (NX не найден)")):
            self.v_fmt[key] = tk.BooleanVar(value=key in fmts and (key != "prt" or bool(self.nx_dir)))
            cb = ttk.Checkbutton(frow, text=text, variable=self.v_fmt[key], command=self.update_prt_hint,
                                 style="Card.TCheckbutton")
            if key == "prt" and not self.nx_dir:
                cb.state(["disabled"])
            cb.pack(side="left", padx=(0, 14))
        # напоминание про VPN — видно, только когда отмечен PRT
        self.lbl_prt = tk.Label(frm, fg="#b35c00", bg=BRT["card"], justify="left", anchor="w",
                                font=(ui_style.FONT, 9),
                                text="NX PRT: нужен сервер лицензий NX — подключитесь только через BRT VPN.")
        self.lbl_prt.grid(row=9, column=1, columnspan=2, sticky="w", padx=6)
        self.update_prt_hint()

        # медь внешних слоёв: режимы core.COPPER_MODES
        label_with_help(frm, 8, "Медь:", HELP["copper"], pad)
        cu_row = ttk.Frame(frm, style="Card.TFrame")
        cu_row.grid(row=8, column=1, columnspan=2, sticky="w", **pad)
        cu_mode = last.get("copper", core.copper_mode(self.opt))
        self.v_copper = tk.StringVar(value=COPPER_NAMES.get(cu_mode, COPPER_NAMES["none"]))
        ttk.Combobox(cu_row, textvariable=self.v_copper, state="readonly", width=22,
                     values=list(COPPER_NAMES.values())).pack(side="left")
        ttk.Label(cu_row, text="крепёжные via вырезаются всегда",
                  style="Muted.TLabel").pack(side="left", padx=8)

        opts_all = ttk.Frame(frm, style="Card.TFrame")
        opts_all.grid(row=10, column=0, columnspan=3, sticky="w", padx=6, pady=(8, 0))
        # «одно тело» и начало координат (v2.1)
        body_row = ttk.Frame(opts_all, style="Card.TFrame")
        body_row.pack(side="top", anchor="w", pady=(0, 6))
        self.v_one = tk.BooleanVar(value=last.get("one_body", bool(self.opt.get("one_body", True))))
        ttk.Checkbutton(body_row, text="Оптимизация платы и тел компонентов", variable=self.v_one,
                        command=self.update_origin_state, style="Card.TCheckbutton").pack(side="left")
        help_icon(body_row, HELP["one_body"], bg=BRT["card"]).pack(side="left", padx=(4, 18))
        ttk.Label(body_row, text="Начало координат:", style="Card.TLabel").pack(side="left")
        self.v_origin = tk.StringVar(value=ORIGIN_NAMES.get(last.get("origin", self.opt.get("origin", "corner")),
                                                            ORIGIN_NAMES["corner"]))
        self.cb_origin = ttk.Combobox(body_row, textvariable=self.v_origin, state="readonly", width=18,
                                      values=list(ORIGIN_NAMES.values()))
        self.cb_origin.pack(side="left", padx=(6, 0))
        # предупреждение о времени — видно, только когда оптимизация включена
        self.lbl_one = tk.Label(opts_all, fg="#b35c00", bg=BRT["card"], justify="left", anchor="w",
                                font=(ui_style.FONT, 9),
                                text="Выгрузка дольше: +1–2 мин на небольшую плату, до +5–6 мин на большую "
                                     "с медью «вся».")
        self.lbl_one.pack(side="top", anchor="w", pady=(0, 6))
        self.update_origin_state()
        opts = ttk.Frame(opts_all, style="Card.TFrame")
        opts.pack(side="top", anchor="w")
        self.v_models = tk.BooleanVar(value=last.get("update_models", bool(self.opt.get("update_models", True))))
        ttk.Checkbutton(opts, text="Обновить 3D-модели из библиотек", variable=self.v_models,
                        style="Card.TCheckbutton").pack(side="left")
        help_icon(opts, HELP["models"], bg=BRT["card"]).pack(side="left", padx=(4, 18))
        self.v_open = tk.BooleanVar(value=last.get("open_folder", True))
        ttk.Checkbutton(opts, text="Открыть папку после выгрузки", variable=self.v_open,
                        style="Card.TCheckbutton").pack(side="left")
        # строки 4–10 — только для STEP; строки раздела Gerber — с 10-й (показывается один набор,
        # поэтому совпадение номера строки 10 не мешает). Gerber-строк ещё нет, они ниже.
        self.step_rows = [w for w in frm.grid_slaves() if 4 <= int(w.grid_info()["row"]) <= 10]

        # ---- настройки раздела Gerber ----
        label_with_help(frm, 10, "Состав:", HELP["gerber_files"], pad)
        grow = ttk.Frame(frm, style="Card.TFrame")
        grow.grid(row=10, column=1, columnspan=2, sticky="w", **pad)
        self.v_paste = tk.BooleanVar(value=last.get("gerber_paste", bool(self.opt.get("gerber_paste"))))
        # строки короткие: в окне минимальной ширины на значения остаётся ~320 px, подробности — в «?»
        ttk.Checkbutton(grow, text="Слои пасты (трафарет)", variable=self.v_paste,
                        style="Card.TCheckbutton").pack(side="left", padx=(0, 14))
        self.v_bom = tk.BooleanVar(value=last.get("gerber_bom", bool(self.opt.get("gerber_bom"))))
        ttk.Checkbutton(grow, text="BOM (Excel)", variable=self.v_bom,
                        style="Card.TCheckbutton").pack(side="left")
        label_with_help(frm, 11, "Контур платы:", HELP["gerber_outline"], pad)
        ttk.Label(frm, style="Card.TLabel", text="Mechanical 4 (пуст — берётся Mechanical 1)"
                  ).grid(row=11, column=1, columnspan=2, sticky="w", **pad)
        label_with_help(frm, 12, "BOM:", HELP["gerber_bom"], pad)
        brow = ttk.Frame(frm, style="Card.TFrame")
        brow.grid(row=12, column=1, columnspan=2, sticky="w", **pad)
        ttk.Label(brow, text="Комплектов:", style="Card.TLabel").pack(side="left")
        self.v_kits = tk.StringVar(value=str(last.get("bom_kits", self.opt.get("bom_kits", 1))))
        ttk.Spinbox(brow, from_=1, to=999, width=5, textvariable=self.v_kits).pack(side="left", padx=(6, 10))
        # пояснение отдельной строкой под полем: переносится по ширине ячейки (как подпись под папкой)
        kits_hint = ttk.Label(frm, style="Muted.TLabel", wraplength=300,
                              text="На заказ = на плату × комплекты + запас %d %% (мин. %d шт.) "
                                   "на резисторы, конденсаторы, дроссели" % (self.opt.get("bom_reserve_pct", 10),
                                                                             self.opt.get("bom_reserve_min", 2)))
        kits_hint.grid(row=13, column=1, columnspan=2, sticky="ew", padx=6)
        kits_hint.bind("<Configure>", lambda e: kits_hint.configure(wraplength=max(e.width - 4, 100)))
        label_with_help(frm, 14, "Производство:", HELP["gerber_rules"], pad)
        rrow = ttk.Frame(frm, style="Card.TFrame")
        rrow.grid(row=14, column=1, columnspan=2, sticky="w", **pad)
        ttk.Button(rrow, text="Правила Резонита…", command=self.rezonit_rules).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(rrow, text="Открыть папку", variable=self.v_open,
                        style="Card.TCheckbutton").pack(side="left")
        self.gerber_rows = [w for w in frm.grid_slaves()
                            if int(w.grid_info()["row"]) >= 10 and w not in self.step_rows]

        # ---- настройки раздела Assembly (строки 15–17; библиотека и цвет — общие строки 4–6) ----
        label_with_help(frm, 15, "Сборка:", HELP["assembly"], pad)
        arow2 = ttk.Frame(frm, style="Card.TFrame")
        arow2.grid(row=15, column=1, columnspan=2, sticky="w", **pad)
        self.v_asm3d = tk.BooleanVar(value=last.get("assembly_3d", bool(self.opt.get("assembly_3d", True))))
        ttk.Checkbutton(arow2, text="3D-вид", variable=self.v_asm3d,
                        style="Card.TCheckbutton").pack(side="left")
        arow3 = ttk.Frame(frm, style="Card.TFrame")
        arow3.grid(row=16, column=0, columnspan=3, sticky="w", padx=6, pady=(8, 0))
        ttk.Checkbutton(arow3, text="Обновить 3D-модели из библиотек", variable=self.v_models,
                        style="Card.TCheckbutton").pack(side="left")
        help_icon(arow3, HELP["models"], bg=BRT["card"]).pack(side="left", padx=(4, 18))
        self.v_asm_open = tk.BooleanVar(value=last.get("asm_open", True))
        ttk.Checkbutton(arow3, text="Открыть в браузере после выгрузки", variable=self.v_asm_open,
                        style="Card.TCheckbutton").pack(side="left")
        self.asm_rows = [w for w in frm.grid_slaves() if int(w.grid_info()["row"]) >= 15]
        # библиотека 3D-моделей и цвет платы нужны и для сборки
        self.asm_rows += [w for w in self.step_rows if 4 <= int(w.grid_info()["row"]) <= 6]

        # ---- настройки раздела Gerber → Prototype (строки 30–35) ----
        label_with_help(frm, 30, "Технология:", HELP["proto_tech"], pad)
        self.v_ptech = tk.StringVar(value=PROTO_TECHS.get(last.get("proto_tech", self.opt.get("proto_tech")),
                                                          PROTO_TECHS["lut"]))
        cb_tech = ttk.Combobox(frm, textvariable=self.v_ptech, state="readonly", width=34,
                               values=list(PROTO_TECHS.values()))
        cb_tech.grid(row=30, column=1, columnspan=2, sticky="w", **pad)
        cb_tech.bind("<<ComboboxSelected>>", lambda e: self.update_proto_state())
        label_with_help(frm, 31, "Слои меди:", HELP["proto_sides"], pad)
        self.v_psides = tk.StringVar(value=PROTO_SIDES.get(last.get("proto_sides", "auto"), PROTO_SIDES["auto"]))
        ttk.Combobox(frm, textvariable=self.v_psides, state="readonly", width=34,
                     values=list(PROTO_SIDES.values())).grid(row=31, column=1, columnspan=2, sticky="w", **pad)
        label_with_help(frm, 32, "Паяльная маска:", HELP["proto_mask"], pad)
        mrow = ttk.Frame(frm, style="Card.TFrame")
        mrow.grid(row=32, column=1, columnspan=2, sticky="w", **pad)
        self.v_pmask = tk.BooleanVar(value=bool(last.get("proto_mask", False)))
        self.cb_pmask = ttk.Checkbutton(mrow, text="Лист шаблона маски", variable=self.v_pmask,
                                        style="Card.TCheckbutton")
        self.cb_pmask.pack(side="left")
        self.lbl_pmask = ttk.Label(mrow, text="только для фоторезиста", style="Muted.TLabel")
        self.lbl_pmask.pack(side="left", padx=8)
        label_with_help(frm, 33, "Масштаб:", HELP["proto_scale"], pad)
        srow = ttk.Frame(frm, style="Card.TFrame")
        srow.grid(row=33, column=1, columnspan=2, sticky="w", **pad)
        self.v_pscale = tk.StringVar(value=last.get("proto_scale_text", "100"))
        self.ent_pscale = ttk.Entry(srow, textvariable=self.v_pscale, width=8)
        self.ent_pscale.pack(side="left")
        ttk.Label(srow, text="%", style="Card.TLabel").pack(side="left", padx=(4, 14))
        self.v_pscale_on = tk.BooleanVar(value=bool(last.get("proto_scale_on", False)))
        ttk.Checkbutton(srow, text="Свой масштаб", variable=self.v_pscale_on, command=self.update_proto_state,
                        style="Card.TCheckbutton").pack(side="left")
        label_with_help(frm, 34, "На шаблоне:", HELP["proto_print"], pad)
        prow = ttk.Frame(frm, style="Card.TFrame")
        prow.grid(row=34, column=1, columnspan=2, sticky="w", **pad)
        self.v_pdrill = tk.BooleanVar(value=bool(last.get("proto_drill", True)))
        ttk.Checkbutton(prow, text="Центры отверстий", variable=self.v_pdrill,
                        style="Card.TCheckbutton").pack(side="left", padx=(0, 14))
        ttk.Label(prow, text="Копий:", style="Card.TLabel").pack(side="left")
        self.v_pcopies = tk.StringVar(value=str(last.get("proto_copies", 1)))
        ttk.Spinbox(prow, from_=1, to=6, width=4, textvariable=self.v_pcopies).pack(side="left", padx=(6, 0))
        label_with_help(frm, 35, "Плёнка на плате:", HELP["proto_flip"], pad)
        prow2 = ttk.Frame(frm, style="Card.TFrame")
        prow2.grid(row=35, column=1, columnspan=2, sticky="w", **pad)
        self.v_pflip = tk.BooleanVar(value=bool(last.get("proto_flip", False)))
        self.cb_pflip = ttk.Checkbutton(prow2, text="Печатью вверх, не к плате", variable=self.v_pflip,
                                        style="Card.TCheckbutton")
        self.cb_pflip.pack(side="left", padx=(0, 14))
        self.v_popen = tk.BooleanVar(value=bool(last.get("proto_open", True)))
        ttk.Checkbutton(prow2, text="Открыть PDF", variable=self.v_popen,
                        style="Card.TCheckbutton").pack(side="left")
        self.proto_rows = [w for w in frm.grid_slaves() if 30 <= int(w.grid_info()["row"]) <= 35]
        self.update_proto_state()

        # ---- настройки раздела STEP → PRT (строки 20–23); строки 0–3 (Altium, папка) в нём скрыты ----
        self.common_rows = [w for w in frm.grid_slaves() if int(w.grid_info()["row"]) <= 3]
        label_with_help(frm, 20, "Siemens NX:", HELP["prt_nx"], pad)
        nrow = ttk.Frame(frm, style="Card.TFrame")
        nrow.grid(row=20, column=1, columnspan=2, sticky="w", **pad)
        tk.Label(nrow, bg=BRT["card"], anchor="w", font=(ui_style.FONT, 9),
                 fg=BRT["text"] if self.nx_dir else BRT["red"],
                 text=self.nx_dir or "не найден — перевод в PRT возможен только на компьютере с NX"
                 ).pack(side="left")
        self.lbl_lic = tk.Label(frm, bg=BRT["card"], anchor="w", justify="left", font=(ui_style.FONT, 9))
        self.lbl_lic.grid(row=21, column=1, columnspan=2, sticky="w", padx=6)
        label_with_help(frm, 22, "Папка для PRT:", HELP["prt_out"], pad)
        self.v_prt_out = tk.StringVar(value=last.get("prt_out", ""))
        ttk.Entry(frm, textvariable=self.v_prt_out).grid(row=22, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Обзор…", command=self.pick_prt_out).grid(row=22, column=2, **pad)
        ttk.Label(frm, text="Пусто — рядом со своим STEP, с тем же именем",
                  style="Muted.TLabel").grid(row=23, column=1, columnspan=2, sticky="w", padx=6)
        prow = ttk.Frame(frm, style="Card.TFrame")
        prow.grid(row=24, column=0, columnspan=3, sticky="w", padx=6, pady=(8, 0))
        ttk.Checkbutton(prow, text="Открыть папку после перевода", variable=self.v_open,
                        style="Card.TCheckbutton").pack(side="left")
        self.prt_rows = [w for w in frm.grid_slaves() if 20 <= int(w.grid_info()["row"]) <= 24]

        # ---- кнопка, прогресс и журнал ----
        act.columnconfigure(1, weight=1)
        act.rowconfigure(1, weight=1)
        self.btn = ttk.Button(act, text="Выгрузить в STEP", style="Accent.TButton", command=self.start)
        self.btn.grid(row=0, column=0, sticky="w")
        self.bar = ttk.Progressbar(act, mode="determinate", value=0)   # в покое пустая
        self.bar.grid(row=0, column=1, sticky="ew", padx=(16, 0))
        # остановка выгрузки — справа, напротив кнопки выгрузки; активна только во время работы
        self.btn_stop = ttk.Button(act, text="✕", width=3, style="Stop.TButton", command=self.stop)
        self.btn_stop.grid(row=0, column=2, sticky="e", padx=(12, 0))
        self.btn_stop.state(["disabled"])
        Tooltip(self.btn_stop, "Остановить выгрузку")
        self.txt = tk.Text(act, height=8, wrap="word", state="disabled", font=("Consolas", 9),
                           bg=BRT["card"], relief="flat", highlightthickness=1,
                           highlightbackground=BRT["line"], highlightcolor=BRT["blue"], padx=8, pady=6)
        self.txt.grid(row=1, column=0, columnspan=3, sticky="nsew", pady=(10, 0))

        # ---- раздел «Отчёты»: свой редактор вместо списка плат и настроек (set_mode меняет области) ----
        self.report = report_ui.ReportEditor(self.vpaned, self, last, help_icon, resource)

        # платы из прошлого запуска — после того как созданы все виджеты (нужна панель стека)
        saved_colors = last.get("job_colors", {})
        for prj, pcb in last.get("jobs", []):
            if os.path.exists(prj) and os.path.exists(pcb):
                c = saved_colors.get(self.job_key(prj, pcb))
                self.add_job(prj, pcb, color=tuple(c) if c else None)
        if not self.jobs and last.get("project") and os.path.exists(last["project"]):
            # last.json старой версии (одна плата)
            try:
                self.add_job(last["project"], last.get("pcb") or altium_export.default_pcb(last["project"]))
            except Exception:
                pass
        if self.jobs:
            self.tree.selection_set(self.tree.get_children()[0])
        self.add_prt_files([f for f in last.get("prt_files", []) if os.path.isfile(f)])

        x2 = self.altium_path()
        self.log("Altium: " + x2 + ("" if os.path.isfile(x2) else
                                    " — НЕ НАЙДЕН: выберите версию или укажите X2.EXE («Обзор…»)"))
        self.set_mode(last.get("mode") if last.get("mode") in ("step", "prt", "gerber", "proto", "assembly", "report")
                      else "step")
        self.after(200, self.poll)
        # размер окна и перегородки — как при прошлом закрытии
        self.restore_layout(last.get("layout") or {})
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- размеры окна и перегородок (last.json, ключ layout) ----------
    def restore_layout(self, lay):
        g = lay.get("geometry")
        if g:
            try:
                self.geometry(g)
            except tk.TclError:
                pass
        if lay.get("zoomed"):
            self.state("zoomed")

        def place():
            # перегородки ставятся, когда окно уже нарисовано в своём размере
            self.update_idletasks()
            for pw, key, idx in ((self.vpaned, "v", 1), (self.paned, "h", 0), (self.lpaned, "l", 1)):
                v = (lay.get("sash") or {}).get(key)
                if isinstance(v, int):
                    if idx == 0:
                        pw.sash_place(0, v, 0)
                    else:
                        pw.sash_place(0, 0, v)
        # второй раз — после того как окно и раздел окончательно разложились (иначе съезжает на 10–20 px)
        self.after(150, place)
        self.after(500, place)

    def on_close(self):
        if self.busy() and not messagebox.askyesno(
                APP_TITLE, "Идёт выгрузка. Закрыть программу? Выгрузка прервётся.", icon="warning", default="no"):
            return
        if not self.busy() and not self.report.confirm_discard():
            return                           # «Отмена» в вопросе о несохранённом отчёте
        self.close_window()

    def close_window(self):
        """Запомнить размеры и выбор и закрыть окно без вопросов."""
        try:
            d = load_last()
            sash = {"v": self.vpaned.sash_coord(0)[1], "h": self.paned.sash_coord(0)[0],
                    "l": self.lpaned.sash_coord(0)[1]}
            zoomed = self.state() == "zoomed"
            if zoomed:
                self.state("normal")         # чтобы запомнить обычный размер окна, а не развёрнутый
                self.update_idletasks()
            d["layout"] = {"geometry": self.geometry(), "zoomed": zoomed, "sash": sash}
            d.update({"prt_files": self.prt_files, "prt_out": self.v_prt_out.get().strip(), "mode": self.mode})
            d.update(self.report.settings())
            save_last(d)
        except Exception:
            pass                             # размеры не запомнились — не мешать закрытию
        self.report.voice.close()
        altium_export.CANCEL.set()           # Altium и NX этой выгрузки не оставлять висеть
        self.destroy()

    # ---------- обновление программы (updater.py) ----------
    def init_update(self, notice):
        self.upd = updater.Updater(APP_VERSION, updater.installed_dir() is not None)
        self.upd_asked = False               # проверку начал пользователь: итог показать сообщением
        self.upd_note = ""                   # короткая надпись на кнопке вместо обычной
        self.updating = False
        self.nav.add_button(self.on_update)
        if notice == "--updated":
            self.show_note("Обновлено до v" + APP_VERSION)
        elif notice == "--update-failed":
            self.after(600, lambda: messagebox.showwarning(
                APP_TITLE, "Обновление не установилось, работает версия v%s.\n\nПопробуйте ещё раз или скачайте "
                "установщик вручную: %s\n\nЖурнал установки: %s" % (
                    APP_VERSION, updater.RELEASES_PAGE, os.path.join(updater.FOLDER, "install.log"))))
        threading.Thread(target=updater.clean, args=(APP_VERSION,), daemon=True).start()
        self.after(2000, self.hourly_update)
        self.poll_update()

    def hourly_update(self):
        self.upd.check()
        self.after(updater.CHECK_EVERY_S * 1000, self.hourly_update)

    def show_note(self, text):
        self.upd_note = text
        self.after(6000, lambda: setattr(self, "upd_note", ""))

    def poll_update(self):
        u, st = self.upd, self.upd.state
        if self.upd_asked and st not in ("checking", "loading"):
            self.upd_asked = False
            if st == "idle":
                self.show_note("У вас последняя версия")
            elif st == "error":
                self.after_idle(lambda: messagebox.showwarning(APP_TITLE, "Обновление: " + u.error))
        if self.updating:
            self.nav.set_button("Запускаю установщик…", active=False)
        elif st == "ready":
            self.nav.set_button("Обновить до v" + u.rel["version"], accent=True)
        elif st == "available":
            self.nav.set_button("Вышла v%s — скачать" % u.rel["version"], accent=True)
        elif self.upd_note:
            self.nav.set_button(self.upd_note, active=False)
        elif st == "loading":
            self.nav.set_button("Загрузка v%s: %d %%" % (u.rel["version"], u.percent), active=False)
        elif st == "checking":
            self.nav.set_button("Проверяю…", active=False)
        else:
            self.nav.set_button("Проверить обновления")
        self.after(300, self.poll_update)

    def on_update(self):
        """Кнопка внизу левой панели: проверить обновления, а если новая версия скачана — поставить её."""
        u = self.upd
        if self.updating or u.state in ("checking", "loading"):
            return
        if u.state == "available":           # программа из архива: установщик поставил бы вторую копию
            webbrowser.open(updater.RELEASES_PAGE)
            return
        if u.state != "ready":
            self.upd_asked, self.upd_note = True, ""
            u.check()
            return
        if self.busy():
            messagebox.showinfo(APP_TITLE, "Идёт выгрузка. Обновите программу, когда она закончится.")
            return
        if updater.other_instances():
            messagebox.showinfo(APP_TITLE, "Программа открыта ещё в одном окне или выполняет выгрузку. "
                                           "Закройте её там и нажмите «Обновить» снова.")
            return
        if not self.report.confirm_discard():
            return
        self.updating = True
        self.attributes("-disabled", True)   # пока запускается установщик, новую выгрузку не начать
        res = {}

        def work():
            try:
                updater.launch(u.path, u.rel, updater.installed_dir())
                res["ok"] = True
            except Exception as e:
                res["error"] = updater.error_text(e)

        def wait():
            if "ok" in res:
                self.close_window()          # установщик уже работает и ждёт закрытия
            elif "error" in res:
                self.updating = False
                self.attributes("-disabled", False)
                u.state = "idle"             # следующее нажатие проверит и скачает заново
                messagebox.showerror(APP_TITLE, "Обновление не установлено, программа работает как раньше.\n\n"
                                     + res["error"])
            else:
                self.after(100, wait)
        threading.Thread(target=work, daemon=True).start()
        wait()

    # ---------- версия Altium Designer ----------
    def init_altium(self, last):
        """Пункты списка версий и начальный выбор.
        Приоритет: выбор в окне (last.json) > altium_exe из settings.json > самая новая установленная."""
        installs = altium_export.altium_installs()
        majors = list(altium_export.ALTIUM_MAJORS)
        # установленные версии вне AD23–AD25 тоже показываем (например, более новая)
        majors += sorted({d["major"] for d in installs} - set(majors), key=int, reverse=True)
        majors.sort(key=int, reverse=True)
        self.altium_labels = {"Altium Designer " + m: m for m in majors}
        self.altium_custom = last.get("altium_custom") or ""
        choice = last.get("altium_choice")
        if not choice and self.opt.get("altium_exe"):
            choice, self.altium_custom = "custom", self.opt["altium_exe"]
        if choice != "custom" and choice not in majors:
            # по умолчанию — самая новая установленная, если ничего нет — AD25
            choice = installs[0]["major"] if installs and installs[0]["major"] in majors else "25"
        if choice == "custom" and not self.altium_custom:
            choice = "25"
        self.altium_choice = choice
        self.v_altium = tk.StringVar(value=self.altium_label())

    def altium_label(self):
        if self.altium_choice == "custom":
            return ALTIUM_CUSTOM
        return next(k for k, m in self.altium_labels.items() if m == self.altium_choice)

    def altium_path(self):
        """X2.EXE, который будет запущен."""
        if self.altium_choice == "custom":
            return self.altium_custom
        return altium_export.altium_for(self.altium_choice)

    def on_altium(self, _event=None):
        name = self.v_altium.get()
        if name == ALTIUM_CUSTOM:
            if self.altium_custom:
                self.altium_choice = "custom"
            else:
                self.pick_altium()
                return
        else:
            self.altium_choice = self.altium_labels[name]
        self.update_altium_info(log=True)

    def pick_altium(self):
        cur = self.altium_path()
        p = filedialog.askopenfilename(title="Altium Designer: файл X2.EXE в папке установки",
                                       filetypes=[("Altium Designer", "X2.EXE"), ("Программы", "*.exe")],
                                       initialdir=os.path.dirname(cur) if os.path.isdir(os.path.dirname(cur))
                                       else None)
        if p:
            p = os.path.normpath(p)
            if os.path.basename(p).upper() != "X2.EXE":
                messagebox.showerror(APP_TITLE, "Нужен файл X2.EXE из папки установки Altium Designer "
                                     "(например, C:\\Program Files\\Altium\\AD25\\X2.EXE).\n\nВыбран:\n" + p)
            else:
                self.altium_custom = p
                self.altium_choice = "custom"
        self.v_altium.set(self.altium_label())       # отмена — вернуть прежний пункт
        self.update_altium_info(log=bool(p))

    def update_altium_info(self, log=False):
        """Подпись справа от списка: версия из exe; красная, если файла нет; оранжевая, если версия
        с программой не проверялась. Полный путь — в подсказке (и в журнале при смене выбора)."""
        path = self.altium_path()
        if not os.path.isfile(path):
            text, fg = "не найден — укажите X2.EXE через «Обзор…»", BRT["red"]
            tip = "Не найден файл:\n%s\n\nAltium этой версии не установлен или стоит в другой папке." % path
        else:
            ver = altium_export.exe_version(path)
            text, fg, tip = "версия " + (ver or "не определена"), BRT["muted"], path
            if ver and ver.split(".")[0] not in altium_export.ALTIUM_TESTED:
                text += " · не проверена"
                fg = "#b35c00"
                tip += ("\n\nЭта версия с программой не проверялась (проверена AD 25). "
                        "Если выгрузка не получится, пришлите журнал.")
        self.lbl_altium.configure(fg=fg, text=text)
        self.lbl_altium.tooltip.text = tip
        if log:
            self.log("Altium: %s (%s)" % (path, text))

    def update_origin_state(self):
        # начало координат переносится только в режиме «одно тело»
        self.cb_origin.configure(state="readonly" if self.v_one.get() else "disabled")
        if self.v_one.get():
            self.lbl_one.pack(side="top", anchor="w", pady=(0, 6), after=self.lbl_one.master.winfo_children()[0])
        else:
            self.lbl_one.pack_forget()

    def update_prt_hint(self):
        if self.v_fmt["prt"].get() and self.mode == "step":
            self.lbl_prt.grid()
        else:
            self.lbl_prt.grid_remove()

    # ---------- разделы: PCB → STEP и Gerber ----------
    def set_mode(self, mode):
        """Показать настройки и кнопку раздела. Список плат, стек и журнал общие."""
        if self.busy():
            self.nav.select(self.mode)                   # во время выгрузки раздел не меняем
            return
        self.mode = mode
        self.nav.select(mode)
        # «Отчёты»: вместо плат, настроек и стека — редактор отчёта; кнопка и журнал внизу общие
        shown = self.vpaned.panes()
        want, other = (self.report, self.paned) if mode == "report" else (self.paned, self.report)
        if str(want) not in [str(x) for x in shown]:
            if str(other) in [str(x) for x in shown]:
                self.vpaned.forget(other)
            self.vpaned.add(want, before=self.vpaned.panes()[0], minsize=260, stretch="always")
        if mode == "report":
            self.btn.configure(text="Создать отчёт")
            return
        show = {"step": self.step_rows, "gerber": self.gerber_rows, "assembly": self.asm_rows,
                "prt": self.prt_rows, "proto": self.proto_rows}[mode]
        # раздел STEP → PRT: без Altium и папки выгрузки, вместо списка плат — файлы STEP
        show = show + ([] if mode == "prt" else self.common_rows)
        for w in self.step_rows + self.gerber_rows + self.asm_rows + self.prt_rows + self.proto_rows + \
                self.common_rows:
            if w not in show:
                w.grid_remove()
        for w in show:
            w.grid()
        # толщина в разделе Assembly не нужна, вместо неё — колонка «Сборка»
        self.tree.configure(displaycolumns=("status", "asm", "color", "project") if mode == "assembly"
                            else ("status", "thick", "color", "project"))
        # справа: стек слоёв или, в разделе Assembly, готовый HTML
        right_card = {"assembly": self.c_asm, "prt": self.c_prt, "proto": self.c_proto}.get(mode, self.c_stack)
        for c in (self.c_stack, self.c_asm, self.c_prt, self.c_proto):
            if c is not right_card:
                c.grid_remove()
        right_card.grid()
        if mode == "prt":
            self.c_boards.grid_remove()
            self.c_files.grid()
            self.check_license()
        else:
            self.c_files.grid_remove()
            self.c_boards.grid()
        self.fit_project_column()
        self.update_prt_hint()
        self.set_scroll.refresh()            # строки настроек сменились — нужна ли прокрутка
        # проверка толщины есть только в разделе STEP — перекрасить строки и стек
        for i, iid in enumerate(self.tree.get_children()):
            tags = [t for t in self.tree.item(iid, "tags") if t in ("ok", "warn")]
            if not tags:
                self.set_row(i)
        self.on_select()
        if mode == "prt":
            self.btn.configure(text="Конвертировать в PRT")
        elif mode == "step":
            self.btn.configure(text="Выгрузить в STEP")
            self.lbl_out.configure(text="Пусто — каждая плата сохранится в папку своего проекта")
        elif mode == "proto":
            self.btn.configure(text="Сделать шаблоны")
            self.lbl_out.configure(text="Пусто — в папку проекта, в Production\\<плата>_Prototype")
        elif mode == "assembly":
            self.btn.configure(text="Собрать HTML")
            self.lbl_out.configure(text="Пусто — в папку проекта, в Production\\<проект>_Assembly")
        else:
            self.btn.configure(text="Выгрузить Gerber")
            # коротко, чтобы влезло в одну строку; про указанную папку — в подсказке «?»
            self.lbl_out.configure(text="Пусто — в папку проекта, в Production\\<плата>_Gerber")

    def rezonit_rules(self):
        """Окно с правилами выгрузки Gerber из Altium по инструкции Резонита (своими словами) и ссылкой."""
        dlg = tk.Toplevel(self)
        dlg.title("Правила выгрузки Gerber — Резонит")
        dlg.transient(self)
        dlg.resizable(False, False)
        dlg.configure(bg=BRT["card"])
        body = ttk.Frame(dlg, padding=(22, 18), style="Card.TFrame")
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Производство плат в Резоните", style="CardTitle.TLabel",
                  font=(ui_style.FONT, 13, "bold")).pack(anchor="w", pady=(0, 8))
        import webbrowser
        F = ui_style.FONT
        tabs = ttk.Notebook(body, style="Card.TNotebook")
        tabs.pack(fill="both", expand=True)

        # вкладка 1: выгрузка из Altium
        t1 = ttk.Frame(tabs, padding=(14, 10), style="Card.TFrame")
        tabs.add(t1, text="  Выгрузка из Altium  ")
        ttk.Label(t1, style="Muted.TLabel", wraplength=640, justify="left",
                  text="Кратко по инструкции на сайте Резонита. Кнопка «Выгрузить Gerber» делает всё это сама; "
                       "правила нужны, если выгружаете вручную (File » Fabrication Outputs).").pack(anchor="w")
        for head, text in REZONIT_RULES:
            tk.Frame(t1, height=1, bg=BRT["line"]).pack(fill="x", pady=6)
            ttk.Label(t1, text=head, style="Card.TLabel", font=(F, 10, "bold")).pack(anchor="w")
            tk.Label(t1, text=text, bg=BRT["card"], fg=BRT["text"], justify="left", anchor="w",
                     wraplength=640, font=(F, 9)).pack(anchor="w")
        ttk.Button(t1, text="Открыть инструкцию на сайте",
                   command=lambda: webbrowser.open(REZONIT_URL)).pack(anchor="w", pady=(12, 0))

        # вкладка 2: требования к комплектам (панелям из нескольких плат)
        t2 = ttk.Frame(tabs, padding=(14, 10), style="Card.TFrame")
        tabs.add(t2, text="  Комплекты плат  ")
        ttk.Label(t2, style="Muted.TLabel", wraplength=640, justify="left",
                  text="Если несколько плат собраны в одну заготовку (панель, как PCB1–PCB4 в заказе февраля 2026). "
                       "Требования со страницы срочных многослойных плат Резонита.").pack(anchor="w", pady=(0, 6))
        grid = ttk.Frame(t2, style="Card.TFrame")
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for r, (head, text) in enumerate(REZONIT_KITS):
            bg = "#F5F9FD" if r % 2 else BRT["card"]      # чередование строк, как в списке плат
            tk.Label(grid, text=head, bg=bg, fg=BRT["text"], font=(F, 9, "bold"), anchor="nw", justify="left",
                     padx=8, pady=6).grid(row=r, column=0, sticky="nsew")
            tk.Label(grid, text=text, bg=bg, fg=BRT["text"], font=(F, 9), anchor="nw", justify="left",
                     wraplength=440, padx=8, pady=6).grid(row=r, column=1, sticky="nsew")
        ttk.Button(t2, text="Открыть требования на сайте",
                   command=lambda: webbrowser.open(REZONIT_KITS_URL)).pack(anchor="w", pady=(12, 0))

        ttk.Button(body, text="OK", style="Blue.TButton", width=10, command=dlg.destroy).pack(anchor="e",
                                                                                          pady=(14, 0))
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.bind("<Return>", lambda e: dlg.destroy())
        dlg.grab_set()
        dlg.focus_set()

    # ---------- цвет платы ----------
    @staticmethod
    def color_text(name, rgb):
        """Подпись цвета в колонке «Цвет»: своё — с кодом #RRGGBB."""
        if rgb is not None and name not in BOARD_COLORS:
            return "Свой " + "#%02X%02X%02X" % tuple(int(round(c * 255)) for c in rgb)
        return name

    def on_color(self, _event=None):
        name = self.v_color.get()
        if name == CUSTOM:
            self.pick_color()
            return
        self.set_color(name, BOARD_COLORS.get(name))

    def pick_color(self):
        from tkinter import colorchooser
        items = self.tree.get_children()
        sel = self.tree.selection()
        rgb = self.colors[self.job_key(*self.jobs[items.index(sel[0])])][1] if sel else self.board_rgb
        init = "#%02x%02x%02x" % tuple(int(c * 255) for c in rgb) if rgb else None
        res = colorchooser.askcolor(color=init, title="Цвет платы", parent=self)
        if res and res[0]:
            self.set_color(CUSTOM, [round(c / 255.0, 3) for c in res[0]])
        else:
            self.show_selected_color()                   # отмена — вернуть то, что было в поле

    def set_color(self, name, rgb, rows=None):
        """Цвет выделенным платам (или rows) и последний выбор — для новых плат."""
        self.board_rgb, self.board_color_name = rgb, name
        items = self.tree.get_children()
        for iid in (self.tree.selection() if rows is None else rows):
            prj, pcb = self.jobs[items.index(iid)]
            self.colors[self.job_key(prj, pcb)] = (name, rgb)
            self.draw_color(iid, name, rgb)
        self.show_selected_color()

    def draw_color(self, iid, name, rgb):
        self.tree.item(iid, image=ui_style.swatch(rgb))
        self.tree.set(iid, "color", self.color_text(name, rgb))

    def show_selected_color(self):
        """Поле «Цвет платы»: цвет выделенных плат, «разные» — если он у них разный;
        ничего не выделено — последний выбор (его получат новые платы)."""
        items = self.tree.get_children()
        sel = [self.colors[self.job_key(*self.jobs[items.index(i)])] for i in self.tree.selection()]
        if sel and any(c != sel[0] for c in sel):
            self.v_color.set(MIXED)
            self.swatch.configure(bg=BRT["card"], text="")
            return
        name, rgb = sel[0] if sel else (self.board_color_name, self.board_rgb)
        self.v_color.set(name if name in BOARD_COLORS else CUSTOM)
        if rgb:
            self.swatch.configure(bg="#%02x%02x%02x" % tuple(int(c * 255) for c in rgb), text="")
        else:
            self.swatch.configure(bg=BRT["card"], text="Altium")

    def color_menu(self, event):
        """Правая кнопка по строке: меню цветов для неё (или для всех выделенных, если она среди них)."""
        iid = self.tree.identify_row(event.y)
        if not iid or self.busy():
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
            self.on_select()
        m = tk.Menu(self, tearoff=False, bg=BRT["card"], activebackground=BRT["select"],
                    activeforeground=BRT["text"], font=(ui_style.FONT, 9))
        if self.mode == "assembly":
            i = self.tree.get_children().index(iid)
            st = "normal" if self.asm_file(i) else "disabled"
            m.add_command(label="Открыть в браузере", state=st, command=lambda: self.open_html(i))
            m.add_command(label="Открыть папку", state=st, command=lambda: self.open_html_folder(i))
            m.add_separator()
        for name, rgb in BOARD_COLORS.items():
            m.add_command(label=name, image=ui_style.swatch(rgb), compound="left",
                          command=lambda n=name, c=rgb: self.set_color(n, c))
        m.add_separator()
        m.add_command(label="Другой…", command=self.pick_color)
        m.tk_popup(event.x_root, event.y_root)

    # ---------- горизонтальная прокрутка списка ----------
    def on_xscroll(self, first, last):
        """Полоса прокрутки видна, только когда колонки не помещаются."""
        self.xsb.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.xsb.grid_remove()
        else:
            self.xsb.grid()

    def fit_project_column(self):
        """«Проект» — по длине самого длинного пути, но не уже свободного места в списке."""
        need = max([self.project_font.measure(prj) for prj, _ in self.jobs] + [0]) + 24
        shown = [c for c in self.tree["displaycolumns"] if c != "project"]
        others = sum(self.tree.column(c, "width") for c in ["#0"] + shown)
        free = self.tree.winfo_width() - others - 4
        width = max(need, free, 120)
        if width != self.tree.column("project", "width"):
            self.tree.column("project", width=width)

    # ---------- список плат ----------
    @staticmethod
    def job_key(prj, pcb):
        return os.path.normcase(prj) + "|" + os.path.normcase(pcb)

    def add_job(self, prj, pcb, color=None):
        """color — (название, rgb) из прошлого запуска; None — последний выбранный цвет."""
        key = (os.path.normcase(prj), os.path.normcase(pcb))
        if any((os.path.normcase(a), os.path.normcase(b)) == key for a, b in self.jobs):
            return                                       # такая плата уже в списке
        self.jobs.append((prj, pcb))
        name, rgb = color or (self.board_color_name, self.board_rgb)
        self.colors[self.job_key(prj, pcb)] = (name, rgb)
        self.tree.insert("", "end", text=core.board_name(pcb), image=ui_style.swatch(rgb),
                         values=("ждёт", "", self.color_text(name, rgb), prj, ""))
        self.show_asm(len(self.jobs) - 1)
        self.fit_project_column()
        self.show_pre_thick(len(self.jobs) - 1)

    # ---------- HTML сборки в списке ----------
    def asm_file(self, i):
        """HTML сборки платы i: запомненный после выгрузки или в папке проекта по умолчанию; None — нет."""
        prj, pcb = self.jobs[i]
        for p in (self.asm_html.get(self.job_key(prj, pcb)), core.assembly_path(prj, core.board_name(pcb), None)):
            if p and os.path.isfile(p):
                return p
        return None

    def show_asm(self, i):
        """Колонка «Сборка»: «собран», если файл есть; «нет файла», если выгружали, а файл пропал.
        Открывается файл только кнопкой на панели «Сборка» или через правую кнопку, не щелчком по строке."""
        prj, pcb = self.jobs[i]
        if self.asm_file(i):
            text = "собран"
        else:
            text = "нет файла" if self.job_key(prj, pcb) in self.asm_html else ""
        self.tree.set(self.tree.get_children()[i], "asm", text)

    def open_html(self, i):
        p = self.asm_file(i)
        if not p:
            self.show_asm(i)
            messagebox.showinfo(APP_TITLE, "Файла сборки нет — нажмите «Собрать HTML».")
            return
        os.startfile(p)                                   # браузер по умолчанию

    def open_html_folder(self, i):
        p = self.asm_file(i)
        if p:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])

    def show_pre_thick(self, i):
        """Толщина по стеку слоёв из .PcbDoc (без Altium) — в строку списка; вне допуска строка красная."""
        pcb = self.jobs[i][1]
        st = altium_export.pcb_stack(pcb)
        th = st.get("total_mm")
        self.stacks[os.path.normcase(pcb)] = st
        self.pre_thick[os.path.normcase(pcb)] = th
        self.set_row(i, thick="?" if th is None else "%.2f мм" % th)
        self.on_select()

    def on_select(self, _event=None):
        """Выбранная в списке плата -> картинка её стека слоёв и её цвет в поле «Цвет платы»."""
        sel = self.tree.selection()
        self.show_selected_color()
        if not sel:
            self.stack_view.show(None, None)
            self.asm_view.show(None)
            return
        i = self.tree.get_children().index(sel[0])
        pcb = self.jobs[i][1]
        self.stack_view.show(core.board_name(pcb), self.stacks.get(os.path.normcase(pcb)))
        if self.mode == "assembly":
            self.show_asm_view(i)
        if self.mode == "proto":
            self.show_proto_view(i)

    def show_proto_view(self, i):
        """Панель «Шаблоны»: листы PDF платы i, если шаблоны уже делали."""
        prj, pcb = self.jobs[i]
        item = self.proto_res.get(self.job_key(prj, pcb))
        self.proto_view.show(core.board_name(pcb), item,
                             "" if item else "Шаблонов этой платы ещё нет.\nНажмите «Сделать шаблоны».")

    def on_nav_toggle(self, key, on):
        d = load_last()
        opened = set(d.get("nav_open", []))
        (opened.add if on else opened.discard)(key)
        d["nav_open"] = sorted(opened)
        save_last(d)

    def update_proto_state(self):
        """Маска — только для фоторезиста; поле масштаба открыто, только с галочкой «Свой масштаб»."""
        lut = self.v_ptech.get() == PROTO_TECHS["lut"]
        self.cb_pmask.state(["disabled"] if lut else ["!disabled"])
        self.cb_pflip.state(["disabled"] if lut else ["!disabled"])   # у ЛУТ тонер всегда к меди
        if lut:
            self.lbl_pmask.pack(side="left", padx=8)
        else:
            self.lbl_pmask.pack_forget()
        if not self.v_pscale_on.get():
            self.v_pscale.set("100")
        self.ent_pscale.state(["!disabled"] if self.v_pscale_on.get() else ["disabled"])

    def show_asm_view(self, i):
        """Панель «Сборка»: сводка HTML платы i (из кэша, пока файл не изменился)."""
        prj, pcb = self.jobs[i]
        board = core.board_name(pcb)
        p = self.asm_file(i)
        if not p:
            gone = self.job_key(prj, pcb) in self.asm_html
            self.asm_view.show(board, text=("Файл сборки не найден:\n%s\n\nСоберите HTML заново."
                                            % self.asm_html[self.job_key(prj, pcb)]) if gone else
                               "HTML ещё не собран.\nНажмите «Собрать HTML».")
            return
        mt = os.path.getmtime(p)
        cached = self.asm_cache.get(p)
        if not cached or cached[0] != mt:
            try:
                import assembly
                cached = self.asm_cache[p] = (mt, assembly.read_summary(p))
            except Exception as e:
                self.asm_view.show(board, text="Не удалось прочитать файл:\n%s\n\n%s" % (p, e))
                return
        stale = os.path.exists(pcb) and os.path.getmtime(pcb) > mt
        self.asm_view.show(board, cached[1], warn="Плата изменена после выгрузки — соберите HTML заново."
                           if stale else "")

    def open_selected(self, action):
        sel = self.tree.selection()
        if sel:
            action(self.tree.get_children().index(sel[0]))

    def add_projects(self):
        start = os.path.dirname(self.jobs[-1][0]) if self.jobs else None
        files = filedialog.askopenfilenames(title="Проекты Altium (можно выбрать несколько)",
                                            filetypes=[("Проект PCB", "*.PrjPcb")], initialdir=start)
        for p in files:
            prj = os.path.normpath(p)
            pcbs = altium_export.project_pcbs(prj)
            if not pcbs:
                messagebox.showwarning(APP_TITLE, "В проекте нет плат .PcbDoc:\n" + prj)
                continue
            if len(pcbs) > 1:
                pcbs = self.choose_pcbs(prj, pcbs)
            for pcb in pcbs:
                if not os.path.exists(pcb):
                    messagebox.showwarning(APP_TITLE, "Файл платы не найден:\n" + pcb)
                    continue
                self.add_job(prj, pcb)
        if files and self.jobs:
            last_row = self.tree.get_children()[-1]          # показать стек последней добавленной
            self.tree.selection_set(last_row)
            self.tree.see(last_row)

    def choose_pcbs(self, prj, pcbs):
        """Окно выбора плат, если в проекте их несколько. По умолчанию отмечена плата с именем проекта."""
        default = altium_export.default_pcb(prj)
        dlg = tk.Toplevel(self)
        dlg.title(APP_TITLE)
        dlg.transient(self)
        dlg.resizable(False, False)
        dlg.configure(bg=BRT["card"])
        body = ttk.Frame(dlg, padding=(20, 16), style="Card.TFrame")
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="В проекте %s несколько плат" % os.path.basename(prj),
                  style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(body, text="Отметьте, какие выгрузить:", style="Card.TLabel").pack(anchor="w", pady=(2, 8))
        vars_ = []
        for pcb in pcbs:
            v = tk.BooleanVar(value=pcb == default)
            ttk.Checkbutton(body, text=os.path.basename(pcb), variable=v,
                            style="Card.TCheckbutton").pack(anchor="w", pady=1)
            vars_.append(v)
        chosen = []

        def ok():
            chosen.extend(p for p, v in zip(pcbs, vars_) if v.get())
            dlg.destroy()
        ttk.Button(body, text="OK", style="Blue.TButton", width=10, command=ok).pack(anchor="e", pady=(14, 0))
        dlg.bind("<Return>", lambda e: ok())
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.grab_set()
        dlg.focus_set()
        self.wait_window(dlg)
        return chosen

    def remove_selected(self):
        items = self.tree.get_children()
        for iid in self.tree.selection():
            self.jobs[items.index(iid)] = None
            self.tree.delete(iid)
        self.jobs = [j for j in self.jobs if j]
        self.restripe()
        self.fit_project_column()
        self.on_select()

    def clear_jobs(self):
        self.tree.delete(*self.tree.get_children())
        self.jobs = []
        self.fit_project_column()
        self.on_select()

    def set_row(self, i, status=None, thick=None, tag=None):
        iid = self.tree.get_children()[i]
        if tag is None:
            # без явного цвета строка красная, если толщина по стеку слоёв вне допуска
            th = self.pre_thick.get(os.path.normcase(self.jobs[i][1]))
            tag = "bad" if th is not None and self.thickness_bad(th) else None
        vals = list(self.tree.item(iid, "values"))         # состояние, толщина, цвет, проект, сборка
        if status is not None:
            vals[0] = status
        if thick is not None:
            vals[1] = thick
        self.tree.item(iid, values=vals, tags=((tag,) if tag else ()) + (self.zebra(i),))
        self.tree.see(iid)

    @staticmethod
    def zebra(i):
        """Чередование фона строк: каждая вторая строка чуть голубее."""
        return "odd" if i % 2 else "even"

    def restripe(self):
        """После удаления строк чередование сбивается — пересчитать."""
        for i, iid in enumerate(self.tree.get_children()):
            tags = [t for t in self.tree.item(iid, "tags") if t not in ("odd", "even")]
            self.tree.item(iid, tags=tuple(tags) + (self.zebra(i),))

    def pick_lib(self):
        p = filedialog.askopenfilename(title="Библиотека посадочных мест с 3D-моделями",
                                       filetypes=[("Библиотека PCB", "*.PcbLib")],
                                       initialdir=os.path.dirname(self.v_lib.get()) or None)
        if p:
            self.v_lib.set(os.path.normpath(p))

    def pick_out(self):
        p = filedialog.askdirectory(title="Папка для STEP", initialdir=self.v_out.get() or None)
        if p:
            self.v_out.set(os.path.normpath(p))

    # ---------- раздел STEP → PRT ----------
    def add_prt_dialog(self):
        start = os.path.dirname(self.prt_files[-1]) if self.prt_files else None
        files = filedialog.askopenfilenames(title="Файлы STEP для перевода в PRT", initialdir=start,
                                            filetypes=[("STEP", "*.step *.stp"), ("Все файлы", "*.*")])
        self.add_prt_files([os.path.normpath(f) for f in files])

    def add_prt_files(self, files):
        have = {os.path.normcase(f) for f in self.prt_files}
        for f in files:
            if os.path.normcase(f) in have:
                continue                                 # такой файл уже в списке
            have.add(os.path.normcase(f))
            self.prt_files.append(f)
            try:
                size = "%.1f МБ" % (os.path.getsize(f) / 1e6)
            except OSError:
                size = "?"
            i = len(self.prt_files) - 1
            self.ftree.insert("", "end", text=os.path.basename(f), values=("ждёт", size, os.path.dirname(f)),
                              tags=(self.zebra(i),))

    def remove_prt_files(self):
        items = self.ftree.get_children()
        drop = {items.index(iid) for iid in self.ftree.selection()}
        self.prt_files = [f for i, f in enumerate(self.prt_files) if i not in drop]
        self.ftree.delete(*self.ftree.selection())
        for i, iid in enumerate(self.ftree.get_children()):
            tags = [t for t in self.ftree.item(iid, "tags") if t not in ("odd", "even")]
            self.ftree.item(iid, tags=tuple(tags) + (self.zebra(i),))

    def clear_prt_files(self):
        self.ftree.delete(*self.ftree.get_children())
        self.prt_files = []

    def set_prt_row(self, i, status, tag=None):
        iid = self.ftree.get_children()[i]
        vals = list(self.ftree.item(iid, "values"))
        vals[0] = status
        self.ftree.item(iid, values=vals, tags=((tag,) if tag else ()) + (self.zebra(i),))
        self.ftree.see(iid)

    def pick_prt_out(self):
        p = filedialog.askdirectory(title="Папка для PRT", initialdir=self.v_prt_out.get() or None)
        if p:
            self.v_prt_out.set(os.path.normpath(p))

    def check_license(self):
        """Сервер лицензий NX — в фоне (до 3 с), ответ приходит в poll как ("lic", доступен)."""
        if not self.nx_dir:
            self.lbl_lic.configure(text="")
            return
        self.lbl_lic.configure(text="Сервер лицензий NX: проверяю…", fg=BRT["muted"])
        threading.Thread(target=lambda: self.q.put(("lic", nx_export.license_reachable())), daemon=True).start()

    def show_license(self, ok):
        if ok:
            self.lbl_lic.configure(text="Сервер лицензий NX доступен", fg=BRT["green"])
        else:
            self.lbl_lic.configure(fg="#b35c00", text="Сервер лицензий NX недоступен — подключитесь через "
                                                     "BRT VPN (сторонние VPN отключите)")

    def start_prt(self):
        if not self.prt_files:
            messagebox.showerror(APP_TITLE, "Добавьте хотя бы один файл STEP: «+ Добавить STEP…»")
            return
        missing = [f for f in self.prt_files if not os.path.isfile(f)]
        if missing:
            messagebox.showerror(APP_TITLE, "Файлы не найдены:\n" + "\n".join(missing))
            return
        if not self.nx_dir:
            messagebox.showerror(APP_TITLE, "Siemens NX не найден: перевод в PRT возможен только на "
                                 "компьютере с NX.")
            return
        if not nx_export.license_reachable():
            self.show_license(False)
            messagebox.showerror(APP_TITLE, "Сервер лицензий NX недоступен.\n\nОтключите сторонние VPN, "
                                 "подключитесь через BRT VPN и нажмите ещё раз.")
            return
        self.show_license(True)
        out = self.v_prt_out.get().strip()
        if out and not os.path.isdir(out):
            messagebox.showerror(APP_TITLE, "Папка для PRT не найдена:\n" + out)
            return
        files = list(self.prt_files)
        exist = [p for p in (core.prt_path_for(f, out) for f in files) if os.path.exists(p)]
        if exist and not messagebox.askyesno(APP_TITLE, "Эти файлы PRT уже есть и будут перезаписаны:\n\n"
                                             + "\n".join(exist[:10]) + ("\n…" if len(exist) > 10 else "")
                                             + "\n\nПродолжить?"):
            return
        d = load_last()
        d.update({"prt_files": files, "prt_out": out, "mode": self.mode, "open_folder": self.v_open.get()})
        save_last(d)
        opt = dict(self.opt)
        opt["nx_dir"] = self.nx_dir
        # (файл, файл): итоговое окно и launch ждут пары (проект, плата)
        self.launch([(f, f) for f in files], 1, lambda jobs, o, op, log, status:
                    core.run_prt_batch([j[0] for j in jobs], o, op, log, status), out, opt)

    # ---------- журнал ----------
    def log(self, msg):
        self.txt.configure(state="normal")
        self.txt.insert("end", msg + "\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.log(val)
                elif kind == "status":
                    self.on_status(*val)
                elif kind == "done":
                    self.finish(val, None)
                elif kind == "error":
                    self.finish(None, val)
                elif kind == "lic":
                    self.show_license(val)
                elif kind == "report":
                    self.report.on_done(val)
        except queue.Empty:
            pass
        self.after(200, self.poll)

    # ---------- запуск ----------
    def start(self):
        if self.mode == "report":
            self.report.build()
            return
        if self.mode == "prt":
            self.start_prt()
            return
        if not self.jobs:
            messagebox.showerror(APP_TITLE, "Добавьте хотя бы одну плату: «Добавить проекты…»")
            return
        jobs = list(self.jobs)
        missing = [p for prj, pcb in jobs for p in (prj, pcb) if not os.path.exists(p)]
        if missing:
            messagebox.showerror(APP_TITLE, "Файлы не найдены:\n" + "\n".join(missing))
            return
        if altium_export.altium_running():
            messagebox.showwarning(APP_TITLE, "Altium Designer сейчас открыт.\n\n"
                                   "Сохраните работу и закройте Altium: программа сама откроет его, "
                                   "выгрузит данные и закроет.")
            return
        x2 = self.altium_path()
        if not os.path.isfile(x2):
            messagebox.showerror(APP_TITLE, "Не найден Altium Designer:\n%s\n\nВыберите другую версию "
                                 "в поле «Altium Designer» или укажите файл X2.EXE через «Обзор…»." % x2)
            return
        out_user = self.v_out.get().strip()
        opt = dict(self.opt)
        opt["altium_exe"] = x2
        if self.mode == "gerber":
            self.start_gerber(jobs, out_user, opt)
            return
        if self.mode == "assembly":
            self.start_assembly(jobs, out_user, opt)
            return
        if self.mode == "proto":
            self.start_proto(jobs, out_user, opt)
            return
        opt["formats"] = [k for k in ("214", "242", "prt") if self.v_fmt[k].get()]
        opt["copper"] = next((k for k, n in COPPER_NAMES.items() if n == self.v_copper.get()), "none")
        opt["one_body"] = self.v_one.get()
        opt["origin"] = next((k for k, n in ORIGIN_NAMES.items() if n == self.v_origin.get()), "corner")
        if not opt["formats"]:
            messagebox.showerror(APP_TITLE, "Выберите хотя бы один формат")
            return
        # файлы результата всех плат; одинаковые имена в одной папке перезаписали бы друг друга
        targets = {}
        for prj, pcb in jobs:
            for p in core.output_paths(out_user or os.path.dirname(prj), core.board_name(pcb), opt).values():
                targets.setdefault(os.path.normcase(os.path.abspath(p)), []).append(p)
        dup = [v[0] for v in targets.values() if len(v) > 1]
        if dup:
            messagebox.showerror(APP_TITLE, "У нескольких плат совпадут файлы результата:\n%s\n\n"
                                 "Уберите лишнюю плату или выгрузите их в разные папки "
                                 "(оставьте поле «Папка для выгрузки» пустым — тогда каждая "
                                 "плата сохранится в папку своего проекта)." % "\n".join(dup))
            return
        exist = [v[0] for v in targets.values() if os.path.exists(v[0])]
        # толщина по стеку слоёв: перечитать (стек могли исправить в Altium после добавления)
        thin = []
        for i, (prj, pcb) in enumerate(jobs):
            self.show_pre_thick(i)
            th = self.pre_thick[os.path.normcase(pcb)]
            if th is not None and self.thickness_bad(th):
                thin.append("%s — %.2f мм" % (core.board_name(pcb), th))
        if thin:
            t_min, t_max = self.opt.get("thickness_check_mm", [1.5, 2.0])
            if not messagebox.askyesno(
                    APP_TITLE, "Толщина по стеку слоёв вне %.1f–%.1f мм:\n%s\n\n"
                    "Обычно это значит, что в Altium не настроен стек слоёв "
                    "(Design » Layer Stack Manager), и модель получится не той толщины.\n\n"
                    "Всё равно выгрузить?" % (t_min, t_max, "\n".join(thin)),
                    icon="warning", default="no"):
                return
        if exist and not messagebox.askyesno(
                APP_TITLE, "Файлы уже существуют:\n%s\n\nЗаменить их?" % "\n".join(exist),
                icon="warning", default="no"):
            return
        if "prt" in opt["formats"] and not nx_export.license_reachable():
            if not messagebox.askyesno(APP_TITLE, "Сервер лицензий NX сейчас недоступен — PRT не получится.\n\n"
                                       "Отключите сторонние VPN и подключитесь через BRT VPN, затем "
                                       "нажмите «Нет» и запустите выгрузку снова.\n\n"
                                       "Продолжить без PRT (выгрузить только STEP)?"):
                return
            opt["formats"] = [f for f in opt["formats"] if f != "prt"] or ["214"]
        # цвет у каждой платы свой: run_batch берёт board_colors[i] вместо board_color
        opt["board_colors"] = [self.colors[self.job_key(prj, pcb)][1] for prj, pcb in jobs]
        opt["update_models"] = self.v_models.get()
        opt["models_library"] = self.v_lib.get().strip()
        if opt["update_models"] and not opt["models_library"]:
            messagebox.showwarning(APP_TITLE, "Стоит галочка «Обновить 3D-модели из библиотек», "
                                   "но не указана библиотека 3D-моделей.\n\n"
                                   "Укажите файл BRT_Components.PcbLib в поле «Библиотека 3D-моделей» "
                                   "или снимите галочку, чтобы выгрузить модели как в проекте.")
            return
        if opt["models_library"] and not os.path.exists(opt["models_library"]):
            messagebox.showerror(APP_TITLE, "Библиотека 3D-моделей не найдена:\n" + opt["models_library"])
            return
        self.save_state(jobs, out_user, models_library=opt["models_library"], update_models=opt["update_models"],
                        formats=[k for k in ("214", "242", "prt") if self.v_fmt[k].get()], copper=opt["copper"],
                        one_body=opt["one_body"], origin=opt["origin"])
        # прогресс: у каждой платы два шага — Altium и сборка
        self.launch(jobs, 2, core.run_batch, out_user, opt)

    def start_gerber(self, jobs, out_user, opt):
        """Раздел Gerber: проверки и запуск выгрузки для производства."""
        opt["gerber_paste"] = self.v_paste.get()
        opt["gerber_bom"] = self.v_bom.get()
        try:
            opt["bom_kits"] = int(self.v_kits.get())
            if not 1 <= opt["bom_kits"] <= 999:
                raise ValueError
        except ValueError:
            messagebox.showerror(APP_TITLE, "«Комплектов» — целое число от 1 до 999.")
            return
        dirs = {}
        for prj, pcb in jobs:
            d = core.production_dir(prj, core.board_name(pcb), out_user or None)
            dirs.setdefault(os.path.normcase(os.path.abspath(d)), []).append(d)
        dup = [v[0] for v in dirs.values() if len(v) > 1]
        if dup:
            messagebox.showerror(APP_TITLE, "У нескольких плат совпадёт папка результата:\n%s\n\n"
                                 "Уберите лишнюю плату или оставьте поле «Папка для выгрузки» пустым — "
                                 "тогда каждая плата сохранится в папку своего проекта." % "\n".join(dup))
            return
        exist = [v[0] for v in dirs.values() if os.path.isdir(v[0]) and os.listdir(v[0])]
        if exist and not messagebox.askyesno(
                APP_TITLE, "Папки уже есть:\n%s\n\nФайлы Gerber (и BOM) этих плат будут заменены "
                "(другие файлы в папках не трогаются). Продолжить?" % "\n".join(exist),
                icon="warning", default="no"):
            return
        self.save_state(jobs, out_user, gerber_paste=opt["gerber_paste"], gerber_bom=opt["gerber_bom"],
                        bom_kits=opt["bom_kits"])
        self.launch(jobs, 1, core.run_production_batch, out_user, opt)

    def start_assembly(self, jobs, out_user, opt):
        """Раздел Assembly: проверки и запуск. Файл HTML заменяется без вопроса: прогресс пайки
        хранится в браузере по имени проекта и платы и после новой выгрузки остаётся.
        Комплекты (несколько одинаковых плат) добавляются в самом HTML кнопкой «+» — файл с одной платой."""
        opt["bom_kits"] = 1
        paths = {}
        for prj, pcb in jobs:
            p = core.assembly_path(prj, core.board_name(pcb), out_user or None)
            paths.setdefault(os.path.normcase(os.path.abspath(p)), []).append(p)
        dup = [v[0] for v in paths.values() if len(v) > 1]
        if dup:
            messagebox.showerror(APP_TITLE, "У нескольких плат совпадёт файл сборки:\n%s\n\n"
                                 "Уберите лишнюю плату из списка." % "\n".join(dup))
            return
        opt["assembly_3d"] = self.v_asm3d.get()
        opt["board_colors"] = [self.colors[self.job_key(prj, pcb)][1] for prj, pcb in jobs]
        opt["update_models"] = self.v_models.get()
        opt["models_library"] = self.v_lib.get().strip()
        if opt["models_library"] and not os.path.exists(opt["models_library"]):
            messagebox.showerror(APP_TITLE, "Библиотека 3D-моделей не найдена:\n" + opt["models_library"])
            return
        self.save_state(jobs, out_user, assembly_3d=opt["assembly_3d"],
                        asm_open=self.v_asm_open.get(), models_library=opt["models_library"],
                        update_models=opt["update_models"])
        # два шага на плату: Altium и сборка HTML
        self.launch(jobs, 2, core.run_assembly_batch, out_user, opt)

    def start_proto(self, jobs, out_user, opt):
        """Раздел Prototype: проверки и запуск. PDF платы заменяется без вопроса (это не исходные данные)."""
        try:
            scale = float(self.v_pscale.get().replace(",", ".")) if self.v_pscale_on.get() else 100.0
            if not 10 <= scale <= 400:
                raise ValueError
            copies = int(self.v_pcopies.get())
            if not 1 <= copies <= 6:
                raise ValueError
        except ValueError:
            messagebox.showerror(APP_TITLE, "Масштаб — число от 10 до 400 %, копий — от 1 до 6.")
            return
        opt.update({"proto_tech": next(k for k, n in PROTO_TECHS.items() if n == self.v_ptech.get()),
                    "proto_sides": next(k for k, n in PROTO_SIDES.items() if n == self.v_psides.get()),
                    "proto_scale": scale / 100.0, "proto_flip": self.v_pflip.get(),
                    "proto_drill": self.v_pdrill.get(), "proto_copies": copies})
        opt["proto_mask"] = self.v_pmask.get() and opt["proto_tech"] != "lut"
        opt["proto_flip"] = opt["proto_flip"] and opt["proto_tech"] != "lut"
        paths = {}
        for prj, pcb in jobs:
            p = core.proto_path(prj, core.board_name(pcb), out_user or None, opt["proto_tech"])
            paths.setdefault(os.path.normcase(os.path.abspath(p)), []).append(p)
        dup = [v[0] for v in paths.values() if len(v) > 1]
        if dup:
            messagebox.showerror(APP_TITLE, "У нескольких плат совпадёт файл шаблонов:\n%s\n\n"
                                 "Уберите лишнюю плату из списка." % "\n".join(dup))
            return
        self.save_state(jobs, out_user, proto_tech=opt["proto_tech"], proto_sides=opt["proto_sides"],
                        proto_mask=self.v_pmask.get(), proto_scale_on=self.v_pscale_on.get(),
                        proto_scale_text=self.v_pscale.get(), proto_flip=opt["proto_flip"],
                        proto_drill=opt["proto_drill"], proto_copies=copies, proto_open=self.v_popen.get())

        def batch(jobs_, out_, opt_, log, status):
            # картинки листов для панели «Шаблоны» рисуются здесь, в потоке выгрузки
            def st(i, state, info=None):
                if state == "done":
                    info["png"] = proto_pngs(info, jobs_[i])
                status(i, state, info)
            return core.run_proto_batch(jobs_, out_, opt_, log, st)
        # два шага на плату: Altium и PDF
        self.launch(jobs, 2, batch, out_user, opt)

    def save_state(self, jobs, out_user, **extra):
        """Запомнить список плат и настройки в last.json (дополняя то, что там уже есть)."""
        d = load_last()
        d.update({"jobs": [list(j) for j in jobs], "out": out_user, "open_folder": self.v_open.get(),
                  "mode": self.mode,
                  "board_color_name": self.board_color_name, "board_color_rgb": self.board_rgb,
                  "job_colors": {self.job_key(*j): list(self.colors[self.job_key(*j)]) for j in jobs},
                  "altium_choice": self.altium_choice, "altium_custom": self.altium_custom})
        d.update(extra)
        save_last(d)

    def launch(self, jobs, steps_per_job, batch, out_user, opt):
        """Запустить batch (core.run_batch или core.run_production_batch) в отдельном потоке."""
        self.run_jobs = jobs
        self.run_mode = self.mode
        for i in range(len(jobs)):
            if self.mode == "prt":
                self.set_prt_row(i, "ждёт")
            else:
                self.set_row(i, status="ждёт")
        altium_export.CANCEL.clear()
        self.set_busy(True)
        self.bar.configure(mode="determinate", maximum=steps_per_job * len(jobs), value=0)
        self.log("-" * 60)
        self.log(("Файлов в очереди: %d (STEP → PRT)" if self.mode == "prt" else "Плат в очереди: %d (%s)")
                 % ((len(jobs),) if self.mode == "prt" else
                    (len(jobs), {"gerber": "Gerber", "assembly": "Assembly",
                                 "proto": "Prototype"}.get(self.mode, "STEP"))))

        def work():
            try:
                res = batch(jobs, out_user or None, opt, core.Logger(lambda m: self.q.put(("log", m))),
                            status=lambda i, st, info=None: self.q.put(("status", (i, st, info))))
                self.q.put(("done", res))
            except Exception as e:
                self.q.put(("log", traceback.format_exc()))
                self.q.put(("error", str(e)))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def set_busy(self, busy):
        st = ["disabled"] if busy else ["!disabled"]
        # цвет во время выгрузки не меняем: очередь уже ушла с прежними цветами
        for b in (self.btn, self.btn_add, self.btn_del, self.btn_clear, self.cb_color, self.btn_color,
                  self.btn_fadd, self.btn_fdel, self.btn_fclear):
            b.state(st)
        self.btn_stop.state(["!disabled"] if busy else ["disabled"])
        self.nav.configure(cursor="watch" if busy else "")

    def stop(self):
        """Кнопка «✕»: после подтверждения остановить выгрузку. Altium и NX прерываются сразу,
        начатая сборка STEP текущей платы дорабатывает, остальные платы не выгружаются."""
        if not self.busy() or altium_export.CANCEL.is_set():
            return
        text = ("Остановить перевод в PRT?\n\nNX будет закрыт сразу, текущий файл и остальные файлы "
                "переведены не будут. Уже готовые PRT останутся." if self.run_mode == "prt" else
                "Остановить выгрузку?\n\nAltium и NX будут закрыты сразу. Если сейчас собирается STEP, "
                "сборка этой платы закончится (до нескольких минут), остальные платы выгружены не будут.")
        if not messagebox.askyesno(APP_TITLE, text, icon="warning", default="no"):
            return
        altium_export.CANCEL.set()
        self.btn_stop.state(["disabled"])
        self.log("Остановка выгрузки по кнопке «✕»…")

    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def thickness_bad(self, th):
        # в разделе Gerber толщину не проверяем: её задают при заказе, а у панелей стек часто
        # оставлен по умолчанию — красный цвет там только мешал бы
        if self.mode in ("gerber", "assembly", "proto"):
            return False
        t_min, t_max = self.opt.get("thickness_check_mm", [1.5, 2.0])
        return not (t_min - 1e-6 <= th <= t_max + 1e-6)

    def on_status(self, i, state, info):
        if self.run_mode == "prt":
            text, tag = {"nx": ("NX…", None), "done": ("готово", "ok"), "error": ("ошибка", "bad"),
                         "cancelled": ("остановлено", "warn")}[state]
            self.set_prt_row(i, text, tag)
            if state != "nx":
                self.bar.step(1)
            return
        if state == "altium":
            self.set_row(i, status="Altium…")
        elif state == "build":
            self.set_row(i, status={"assembly": "сборка HTML…", "proto": "PDF…"}.get(self.run_mode, "сборка STEP…"))
            self.bar.step(1)
        elif state == "done" and "html" in info:         # Assembly: файл запомнить, в колонке «Открыть»
            prj, pcb = self.run_jobs[i]
            self.asm_html[self.job_key(prj, pcb)] = info["html"]
            self.set_row(i, status="проверьте" if info["warnings"] else "готово",
                         tag="warn" if info["warnings"] else "ok")
            self.show_asm(i)
            self.on_select()                             # панель «Сборка» — по новому файлу
            self.bar.step(1)
        elif state == "done" and "pdf" in info:          # Prototype: листы — в панель «Шаблоны»
            prj, pcb = self.run_jobs[i]
            sides = {"both": "оба слоя", "top": "верхний слой", "bottom": "нижний слой"}
            self.proto_res[self.job_key(prj, pcb)] = {
                "pdf": info["pdf"], "png": info.get("png", []),
                "info": "%s, плата %.1f × %.1f мм, листов %d (%s). Печать — масштаб 100 %%." % (
                    sides[info["sides"]], info["size_mm"][0], info["size_mm"][1], len(info["pages"]),
                    info["paper"])}
            d = load_last()
            d["proto_res"] = self.proto_res
            save_last(d)
            self.set_row(i, status="проверьте" if info["warnings"] else "готово",
                         tag="warn" if info["warnings"] else "ok")
            sel = self.tree.selection()
            if not sel or self.tree.get_children().index(sel[0]) == self.jobs.index((prj, pcb)):
                self.proto_view.show(core.board_name(pcb), self.proto_res[self.job_key(prj, pcb)])
            self.bar.step(1)
        elif state == "done" and "zip" in info:          # Gerber: есть замечания — оранжевым
            self.set_row(i, status="проверьте" if info["warnings"] else "готово",
                         tag="warn" if info["warnings"] else "ok")
            self.bar.step(1)
        elif state == "done":
            th = info["thickness_mm"]
            warn = bool(info.get("warnings"))
            self.set_row(i, status="проверьте" if warn else "готово", thick="%.2f мм" % th,
                         tag="bad" if self.thickness_bad(th) else "warn" if warn else "ok")
            self.bar.step(1)
        elif state == "error":
            self.set_row(i, status="ошибка", tag="bad")
            self.bar.step(1)
        elif state == "cancelled":
            self.set_row(i, status="остановлено", tag="warn")
            self.bar.step(1)

    def finish(self, results, error):
        self.bar.configure(value=0)
        self.set_busy(False)
        if error:
            messagebox.showerror(APP_TITLE, "Не получилось:\n\n" + error)
            return
        if self.run_mode == "assembly":
            d = load_last()
            d["asm_html"] = self.asm_html
            save_last(d)
            if self.v_asm_open.get():
                for r in results:
                    if r and r.get("html"):
                        os.startfile(r["html"])
        elif self.run_mode == "proto":
            if self.v_popen.get():
                for r in results:
                    if r and r.get("pdf"):
                        os.startfile(r["pdf"])
        elif self.v_open.get():
            # открыть каждую папку с результатами один раз
            opened = set()
            for r in results:
                first = r and (r.get("zip") or (r.get("paths") or [None])[0])
                if first:
                    d = os.path.normcase(os.path.dirname(os.path.abspath(first)))
                    if d not in opened:
                        opened.add(d)
                        subprocess.Popen(["explorer", "/select,", os.path.normpath(first)])
        self.result_dialog(results)

    def result_dialog(self, results):
        """Окно итога по всем платам. messagebox не умеет красный текст, поэтому своё окно."""
        t_min, t_max = self.opt.get("thickness_check_mm", [1.5, 2.0])
        dlg = tk.Toplevel(self)
        dlg.title(APP_TITLE)
        dlg.transient(self)
        dlg.resizable(False, False)
        dlg.configure(bg=BRT["card"])
        body = ttk.Frame(dlg, padding=(22, 18), style="Card.TFrame")
        body.pack(fill="both", expand=True)
        ok = sum(1 for r in results if r and "error" not in r)
        stopped = any(r and r.get("cancelled") for r in results)
        ttk.Label(body, text=("Выгрузка остановлена, процессы не закончены. Готово: %d из %d" if stopped
                              else "Готово: %d из %d") % (ok, len(results)), style="CardTitle.TLabel",
                  font=(ui_style.FONT, 13, "bold")).pack(anchor="w", pady=(0, 6))
        F = ui_style.FONT
        any_bad = False
        for (prj, pcb), r in zip(self.run_jobs, results):
            if self.run_mode == "prt":
                pcb = os.path.basename(prj)             # в разделе STEP → PRT — имя файла STEP
            r = r or {"error": "не выполнено"}
            tk.Frame(body, height=1, bg=BRT["line"]).pack(fill="x", pady=8)
            ttk.Label(body, text=core.board_name(pcb), style="Card.TLabel",
                      font=(F, 10, "bold")).pack(anchor="w")
            if r.get("cancelled"):
                tk.Label(body, fg="#b35c00", bg=BRT["card"], justify="left", wraplength=540, anchor="w",
                         font=(F, 9), text=r["error"][:1].upper() + r["error"][1:]).pack(anchor="w")
                continue
            if "error" in r:
                tk.Label(body, fg=BRT["red"], bg=BRT["card"], justify="left", wraplength=540, anchor="w",
                         font=(F, 9), text="Ошибка: " + r["error"]).pack(anchor="w")
                continue
            if "html" in r:                              # Assembly: файл, позиции, замечания
                ttk.Label(body, text=r["html"], wraplength=540, style="Muted.TLabel").pack(anchor="w")
                tk.Label(body, bg=BRT["card"], fg=BRT["text"], justify="left", anchor="w", font=(F, 9),
                         text="Позиций %d, компонентов %d" % (r["lines"], r["count"])).pack(anchor="w", pady=(2, 0))
                for w in r["warnings"]:
                    tk.Label(body, fg="#b35c00", bg=BRT["card"], justify="left", wraplength=540, anchor="w",
                             font=(F, 9, "bold"), text="Внимание: " + w).pack(anchor="w", pady=(2, 0))
                continue
            if "pdf" in r:                               # Prototype: файл, слои, размер, листы
                ttk.Label(body, text=r["pdf"], wraplength=540, style="Muted.TLabel").pack(anchor="w")
                sides = {"both": "оба", "top": "верхний", "bottom": "нижний"}
                tk.Label(body, bg=BRT["card"], fg=BRT["text"], justify="left", anchor="w", font=(F, 9),
                         text="Слои меди: %s (по рисунку: %s), плата %.1f × %.1f мм, листов %d, %s"
                              % (sides[r["sides"]], sides[r["found"]], r["size_mm"][0], r["size_mm"][1],
                                 len(r["pages"]), r["paper"])).pack(anchor="w", pady=(2, 0))
                for w in r["warnings"]:
                    tk.Label(body, fg="#b35c00", bg=BRT["card"], justify="left", wraplength=540, anchor="w",
                             font=(F, 9, "bold"), text="Внимание: " + w).pack(anchor="w", pady=(2, 0))
                continue
            if "zip" in r:                               # Gerber: архив, главное из паспорта, замечания
                ttk.Label(body, text=r["zip"], wraplength=540, style="Muted.TLabel").pack(anchor="w")
                pas = dict(r["passport"])
                tk.Label(body, bg=BRT["card"], fg=BRT["text"], justify="left", anchor="w", font=(F, 9),
                         text="%s, слоёв меди %s, отверстий %s, минимальное %s\nКонтур: %s"
                              % (pas["Размер по контуру"], pas["Слоёв меди"], pas["Отверстий"].split(" ")[0],
                                 pas["Минимальное отверстие"], pas["Контур"])).pack(anchor="w", pady=(2, 0))
                b = r.get("bom") or {}
                if b.get("path"):
                    tk.Label(body, bg=BRT["card"], fg=BRT["text"], justify="left", anchor="w", font=(F, 9),
                             text="BOM: позиций %d, компонентов %d — %s"
                                  % (b["positions"], b["count"], os.path.basename(b["path"]))
                             ).pack(anchor="w", pady=(2, 0))
                for w in r["warnings"]:
                    tk.Label(body, fg="#b35c00", bg=BRT["card"], justify="left", wraplength=540, anchor="w",
                             font=(F, 9, "bold"), text="Внимание: " + w).pack(anchor="w", pady=(2, 0))
                continue
            ttk.Label(body, text="\n".join(r["paths"]), wraplength=540, style="Muted.TLabel").pack(anchor="w")
            if "thickness_mm" not in r:                  # STEP → PRT: толщины нет
                continue
            th = r["thickness_mm"]
            bad = self.thickness_bad(th)
            any_bad |= bad
            tk.Label(body, text="Толщина платы: %.2f мм" % th, bg=BRT["card"],
                     fg=BRT["red"] if bad else BRT["green"],
                     font=(F, 9, "bold")).pack(anchor="w", pady=(2, 0))
            for w in r.get("warnings", []):
                tk.Label(body, fg="#b35c00", bg=BRT["card"], justify="left", wraplength=540, anchor="w",
                         font=(F, 9, "bold"), text="Внимание: " + w).pack(anchor="w", pady=(2, 0))
        purchase = next((r["purchase"] for r in results if r and r.get("purchase")), None)
        if purchase:
            tk.Frame(body, height=1, bg=BRT["line"]).pack(fill="x", pady=8)
            ttk.Label(body, text="Закупка по всем платам", style="Card.TLabel",
                      font=(F, 10, "bold")).pack(anchor="w")
            ttk.Label(body, text=purchase, wraplength=540, style="Muted.TLabel").pack(anchor="w")
        if any_bad:
            tk.Label(body, fg=BRT["red"], bg=BRT["card"], justify="left", wraplength=540, font=(F, 9, "bold"),
                     text="\nТолщина отмеченных красным плат не соответствует реальной "
                          "(ожидается %.1f–%.1f мм).\nПоменяйте толщину в Altium: Design » Layer Stack "
                          "Manager, затем выгрузите эти платы заново." % (t_min, t_max)).pack(anchor="w")
        ttk.Button(body, text="OK", style="Blue.TButton", width=10, command=dlg.destroy).pack(anchor="e", pady=(16, 0))
        dlg.bind("<Return>", lambda e: dlg.destroy())
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.grab_set()
        dlg.focus_set()
        self.wait_window(dlg)


def main():
    # с параметрами (--project ...) работает без окна: для проверки и автоматизации;
    # журнал пишется в pcb_step_plus.log рядом с результатом
    if sys.argv[1:] in (["--updated"], ["--update-failed"]):     # окно открыл установщик обновления
        App(sys.argv[1]).mainloop()
        return
    if len(sys.argv) > 1:
        opt = load_settings()
        import argparse
        ap = argparse.ArgumentParser()
        # --project можно повторять: несколько плат выгружаются по очереди
        ap.add_argument("--project", required=True, action="append")
        ap.add_argument("--pcb", action="append", help="плата для каждого --project (по порядку)")
        ap.add_argument("--out")
        ap.add_argument("--copper", nargs="?", const="all", choices=core.COPPER_MODES,
                        help="медь: none, open (открытая), all (и под маской); без значения — all")
        ap.add_argument("--board-color", help="цвет платы r,g,b (0..1)")
        ap.add_argument("--lib", help="библиотека 3D-моделей .PcbLib (приоритетная)")
        ap.add_argument("--no-models", action="store_true", help="не обновлять 3D-модели из библиотек")
        ap.add_argument("--formats", help="через запятую: 214,242,prt (по умолчанию из settings.json)")
        ap.add_argument("--gerber", action="store_true",
                        help="Gerber и сверловка для производства вместо STEP (папка: --out\\плата_Gerber "
                             "или <проект>\\Production\\плата_Gerber)")
        ap.add_argument("--paste", action="store_true", help="с --gerber: добавить слои пасты")
        ap.add_argument("--bom", action="store_true", help="с --gerber: ещё BOM платы (xlsx)")
        ap.add_argument("--kits", type=int, help="с --bom или --assembly: сколько комплектов (по умолчанию 1)")
        ap.add_argument("--assembly", action="store_true",
                        help="HTML-помощник пайки вместо STEP (файл: --out\\<проект>_Assembly\\<плата>_Assembly.html "
                             "или <проект>\\Production\\<проект>_Assembly\\...)")
        ap.add_argument("--proto", choices=["lut", "film", "positive"],
                        help="PDF-шаблоны для ручного изготовления вместо STEP: lut — ЛУТ, film — фоторезист "
                             "плёночный, positive — позитивный (файл: --out\\плата_Prototype\\...)")
        ap.add_argument("--proto-sides", choices=["auto", "top", "bottom", "both"], help="с --proto: слои меди")
        ap.add_argument("--proto-mask", action="store_true", help="с --proto film/positive: страница маски")
        ap.add_argument("--proto-scale", type=float, help="с --proto: масштаб, %% (по умолчанию 100)")
        ap.add_argument("--layers", action="store_true",
                        help="как до v2.1: медь и шелкография отдельными поверхностями, компоненты по телам Altium")
        ap.add_argument("--origin", choices=["corner", "altium"],
                        help="начало координат: corner — угол платы снизу, altium — как в Altium")
        a = ap.parse_args()
        if a.proto:
            opt["proto_tech"] = a.proto
            opt["proto_mask"] = a.proto_mask
            if a.proto_sides:
                opt["proto_sides"] = a.proto_sides
            if a.proto_scale:
                opt["proto_scale"] = a.proto_scale / 100.0
        opt["copper"] = a.copper or core.copper_mode(opt)
        if a.layers:
            opt["one_body"] = False
        if a.origin:
            opt["origin"] = a.origin
        if a.formats:
            opt["formats"] = [f.strip().lower() for f in a.formats.split(",") if f.strip()]
        if a.lib:
            opt["models_library"] = a.lib
        if a.no_models:
            opt["update_models"] = False
        if a.board_color:
            opt["board_color"] = [float(x) for x in a.board_color.split(",")]
        if a.pcb and len(a.pcb) != len(a.project):
            ap.error("--pcb нужно указать для каждого --project или не указывать вовсе")
        jobs = [(prj, a.pcb[k] if a.pcb else altium_export.default_pcb(prj)) for k, prj in enumerate(a.project)]
        log_dir = a.out or os.path.dirname(os.path.abspath(a.project[0]))
        os.makedirs(log_dir, exist_ok=True)
        opt["gerber_paste"] = a.paste or opt.get("gerber_paste", False)
        opt["gerber_bom"] = a.bom or opt.get("gerber_bom", False)
        if a.kits:
            opt["bom_kits"] = a.kits
        with open(os.path.join(log_dir, "pcb_step_plus.log"), "w", encoding="utf-8") as lf:
            def sink(m):
                lf.write(m + "\n")
                lf.flush()
            try:
                if a.proto:
                    res = core.run_proto_batch(jobs, a.out, opt, core.Logger(sink))
                elif a.assembly:
                    res = core.run_assembly_batch(jobs, a.out, opt, core.Logger(sink))
                elif a.gerber:
                    res = core.run_production_batch(jobs, a.out, opt, core.Logger(sink))
                else:
                    res = core.run_batch(jobs, a.out, opt, core.Logger(sink))
            except Exception:
                lf.write(traceback.format_exc())
                sys.exit(1)
            for (prj, pcb), r in zip(jobs, res):
                done = r.get("zip") or r.get("html") or r.get("pdf") or ", ".join(r.get("paths", []))
                lf.write("ИТОГ %s: %s\n" % (core.board_name(pcb), r.get("error") or done))
            if any("error" in r for r in res):
                sys.exit(1)
        return
    App().mainloop()


if __name__ == "__main__":
    main()
