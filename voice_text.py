# -*- coding: utf-8 -*-
"""
Текст после распознавания речи (v2.9): знаки препинания, сказанные вслух, и словарь терминов.

join(text, left) -> (сколько стереть слева, что вставить): left — текст поля слева от курсора (от него зависят
пробел и заглавная буква). Словарь — встроенный TERMS и файл пользователя terms_file(): строки
«как слышится, ещё вариант = как писать», строки с # — примечания. Правила пользователя важнее встроенных.
"""

import os
import re

TERMS = """
асси, айсай, ассай, ассей, асай, asi, assi = ASSI
симукс, симокс, симункс, cmox, cimux, simux, symux, simonx, cmux = CMUX
вцду, vcdu = VCDU
вцу, vcu = VCU
бспд, bspd = BSPD
асб, asb = ASB
брейк лайт, brake light = Brake Light
стм, stm = STM
стм 32, stm 32 = STM32
вдд, vdd = VDD
вcc, всс, vss = VSS
гнд, gnd = GND
лдо, ldo = LDO
кан хай, can hi, can high, kan hi = CAN High
кан лоу, can lo, can low, kan low = CAN Low
кан, can = CAN
усб, usb = USB
юарт, уарт, uart = UART
спи, spi = SPI
мгтф = МГТФ
дрц, дрси, drc = DRC
ерц, erc = ERC
пи си би, писиби, pcb = PCB
ди си ди си, диси диси, dcdc, dc dc, dc-dc = DC-DC
в альтиум, вальтиум, вальтим, valtium = в Altium
альтиум, altium = Altium
гербер, кербер, gerber, kerber = Gerber
стэп, step = STEP
гитхаб, github = GitHub
виа, via = via
термал пад, термал пэд, thermal pad = thermal pad
нет лейбл, нетлейбл, net label = net label
солдер маск, solder mask = Solder Mask
шокография, широкография = шелкография
нанофорат, нанофорад, нанофарат, нанофорада, нанофората = нанофарад
"""

HEADER = """# Словарь голосового ввода. Каждая строка:  как слышится, ещё вариант = как писать
# Регистр не важен. Строки с # программа пропускает. Эти правила важнее встроенных.
# Например:
#   пи эл си, плц = PLC
"""

# знак -> как его произносят. «Точка с запятой» раньше «точки»: длинные варианты проверяются первыми
SIGNS = [
    (";", "точка с запятой"), ("?", "знак вопроса|вопросительный знак"), ("!", "восклицательный знак"),
    ("\n\n", "новый абзац|с нового абзаца"), ("\n", "новая строка|с новой строки"),
    ("(", "открыть скобку|скобка открывается|открывающая скобка"),
    (")", "закрыть скобку|скобка закрывается|закрывающая скобка"),
    (":", "двоеточие"), (",", "запятая"), ("—", "тире"), ("-", "дефис"), ("/", "слэш|слеш|дробь"),
    (".", "точка"),
]
# «контрольная точка», «точка подключения» — это слово, а не знак
POINT_BEFORE = ("контрольная|тестовая|опорная|нулевая|общая|средняя|рабочая|крайняя|паяная|каждая|любая|одна|эта|та|"
                "первая|вторая|третья|последняя|следующая|вся|моя|ваша|наша|главная|начальная|конечная")
POINT_AFTER = "подключения|соединения|пайки|доступа|зрения|отсчёта|отсчета|измерения|привязки|росы|плавления|заземления"

_SIGN = {n: sign for sign, names in SIGNS for n in names.split("|")}
# сказанный знак вместе с пробелами и знаками, которые модель сама поставила вокруг него
_SIGN_RX = re.compile(r"[ \t]*[.,:;!?…—]*[ \t]*(?<!\w)(%s)(?!\w)[ \t]*[.,:;!?…]*"
                      % "|".join(sorted(_SIGN, key=len, reverse=True)), re.I)


def terms_file():
    return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "pcb_step_plus", "voice_terms.txt")


def parse_terms(text):
    """Строки словаря -> [(как слышится, как писать)]. Непонятные строки пропускаются."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        a, b = line.split("=", 1)
        out += [(v.strip(), b.strip()) for v in a.split(",") if v.strip() and b.strip()]
    return out


def bad_lines(text):
    """Номера строк, которые программа не поймёт."""
    return [i for i, s in enumerate(text.splitlines(), 1)
            if s.strip() and not s.strip().startswith("#") and not parse_terms(s)]


def load_user():
    try:
        with open(terms_file(), encoding="utf-8-sig") as f:
            return f.read()
    except OSError:
        return HEADER


def save_user(text):
    os.makedirs(os.path.dirname(terms_file()), exist_ok=True)
    tmp = terms_file() + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text.rstrip() + "\n")
    os.replace(tmp, terms_file())


def _key(s):
    return re.sub(r"[\s-]+", " ", s.lower().replace("ё", "е")).strip()


def apply_terms(text, user=""):
    rules = {}
    for src in (TERMS, user):                 # правило пользователя затирает встроенное с тем же словом
        for a, b in parse_terms(src):
            rules[_key(a)] = b
    if not rules:
        return text
    # одно выражение на все правила, длинные впереди: «стм 32» раньше «стм»
    alt = "|".join(r"[\s-]*".join(re.escape(w).replace("е", "[её]") for w in k.split(" "))
                   for k in sorted(rules, key=len, reverse=True))
    joined = {k.replace(" ", ""): v for k, v in rules.items()}
    return re.sub(r"(?<![\w.])(?:%s)(?!\w|\.\w)" % alt,
                  lambda m: joined.get(_key(m.group(0)).replace(" ", ""), m.group(0)), text, flags=re.I)


def apply_signs(text):
    # числа: «3 точка 3» -> 3.3; «0 запятая 6» -> 0,6
    text = re.sub(r"(\d) точка (\d)", r"\1.\2", text, flags=re.I)
    text = re.sub(r"(\d) запятая (\d)", r"\1,\2", text, flags=re.I)

    def put(m):
        sign = _SIGN[m.group(1).lower()]
        if sign == "." and (re.search(r"(?<!\w)(?:%s) $" % POINT_BEFORE, text[:m.start(1)], re.I)
                            or re.match(r" (?:%s)(?!\w)" % POINT_AFTER, text[m.end(1):], re.I)):
            return m.group(0)
        own = ""
        if sign in "\n\n(":                   # «…первый. Новая строка» — точку модели оставить
            own = re.match(r"[ \t]*([.:;!?…]?)", m.group(0)).group(1)
        # модель закончила предложение, а сказана запятая: продолжаем со строчной
        low = "\x03" if sign == ":" or sign in ",;—-/" and re.search(r"[.!?]", m.group(0)) else ""
        return "%s\x02%s\x02%s" % (own, sign, low)
    text = _spaces(_SIGN_RX.sub(put, text))
    text = re.sub(r"\x03(\s*)([А-ЯЁ])(?=[а-яё]*(?!\w))", lambda m: m.group(1) + m.group(2).lower(), text)
    return re.sub(r"[ \t]+\n", "\n", text.replace("\x03", ""))


def _spaces(text):
    """\x02знак\x02 -> знак с правильными пробелами."""
    text = re.sub(r"\s*\x02([.,:;!?)])\x02(\x03?)\s*", r"\1 \2", text)
    text = re.sub(r"\s*\x02—\x02(\x03?)\s*", r" — \1", text)
    text = re.sub(r"\s*\x02([-/])\x02(\x03?)\s*", r"\1\2", text)
    text = re.sub(r"\s*\x02\(\x02\s*", " (", text)
    text = re.sub(r"[ \t]*\x02(\n+)\x02[ \t]*", r"\1", text)
    text = re.sub(r"[ \t]+([.,:;!?)])", r"\1", text)
    text = re.sub(r"\([ \t]+", "(", text)
    return re.sub(r"[ \t]{2,}", " ", text)


def _capitals(text, left):
    """Заглавные после точки. Слово с заглавной посреди предложения не трогаем: это может быть имя."""
    s = left.rstrip(" \t")
    start = not s or s[-1] in ".!?\n"
    dot, out = bool(s) and s[-1] in ".!?", []
    for ch in text:
        if start and ch.isalpha():
            ch, start = ch.upper(), False
        elif start and ch.isdigit():
            start = False
        out.append(ch)
        if ch == "\n" or ch.isspace() and dot:   # точка внутри числа или имени файла — не конец предложения
            start = True
        dot = ch in ".!?"
    return "".join(out)


def join(text, left="", user=None):
    """(сколько символов убрать слева от курсора, что вставить). Убираются пробелы и знак, который модель
    поставила в конце прошлого куска, если следующий начинается со сказанного знака."""
    new = process(text, left, user)
    if not re.match(r"[.,:;!?]", new):
        return 0, new
    tail = re.search(r"[ \t]*[.,:;…]?[ \t]*$", left).group(0)
    return len(tail), new


def process(text, left="", user=None):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    text = apply_signs(text)
    text = apply_terms(text, load_user() if user is None else user)
    text = re.sub(r"(\d) ?ом(?!\w)", r"\1 Ом", text)
    text = text.strip(" \t")
    if left.rstrip(" \t")[-1:] not in tuple("\n.!?…") + ("",):   # продолжаем начатое предложение
        text = re.sub(r"^[А-ЯЁ](?=[а-яё]*(?!\w))", lambda m: m.group(0).lower(), text)
    text = _capitals(text, left)
    if left and not left[-1].isspace() and left[-1] not in "(/«" and not re.match(r"[.,:;!?)\n/-]", text):
        text = " " + text
    return text
