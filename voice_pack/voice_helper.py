# -*- coding: utf-8 -*-
"""
Помощник голосового ввода (v2.9): отдельная программа voice.exe в скачиваемом пакете.

Пишет звук с микрофона и распознаёт его моделью GigaAM v4 (русский и английский) на процессоре, без интернета.
Основная программа (voice.py) запускает помощника и говорит с ним строками JSON:
  на входе  {"cmd": "start"} | {"cmd": "stop"} | {"cmd": "cancel"} | {"cmd": "quit"}; конец ввода — выход
  на выходе {"ev": "ready"}                     модель загружена
            {"ev": "recording"}                 микрофон открыт
            {"ev": "level", "v": 0..1}          громкость, ~10 раз в секунду
            {"ev": "text", "text": "..."}       распознан кусок (после паузы в речи)
            {"ev": "draft", "text": "..."}      черновик ещё не законченного куска, для показа
            {"ev": "done", "peak": 0..1}        после stop: всё распознано
            {"ev": "error", "text": "..."}      понятная причина
Проверка без микрофона: voice.exe --file запись.wav  (WAV, 16 бит).
"""

import json
import os
import queue
import sys
import threading
import time
import wave

import numpy as np

RATE = 16000
FRAME = 480                      # 30 мс
PAUSE_S = 1.2                    # пауза, после которой кусок уходит на распознавание
PREVIEW_S = 1.5                  # как часто обновлять черновик, пока человек говорит
MAX_S = 20.0                     # длиннее модель распознаёт хуже
PAD_S = 0.4                      # тишина, которую оставляем по краям куска
VOICED, MIN_VOICED = 0.6, 5      # похожесть кадра на голос; кадров с голосом (150 мс) в куске не меньше
MIN_RMS = 0.0015                 # тише — не речь при любом шуме


def here():
    return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


def send(**kw):
    with OUT_LOCK:
        sys.stdout.write(json.dumps(kw, ensure_ascii=True) + "\n")
        sys.stdout.flush()


OUT_LOCK = threading.Lock()


def voiced(x):
    """По кадрам FRAME: есть ли голос. У гласных есть основной тон (70–400 Гц) — сигнал похож на себя со сдвигом
    на период; у щелчков, шороха и шума этого нет. Без проверки модель слышит в них «Okay.» и «Да.»."""
    win, n = 1024, len(x) // FRAME
    if n == 0:
        return np.zeros(0, bool)
    pad = np.concatenate([x, np.zeros(win, np.float32)])
    f = np.stack([pad[i * FRAME:i * FRAME + win] for i in range(n)])
    f = f - f.mean(axis=1, keepdims=True)
    ac = np.fft.irfft(np.abs(np.fft.rfft(f, 2 * win)) ** 2)[:, :win]
    lags = np.arange(RATE // 400, RATE // 70)
    # делим на долю окна, которая перекрывается при этом сдвиге
    score = (ac[:, lags] / (ac[:, :1] + 1e-9) / (1 - lags / win)).max(axis=1)
    return (score > VOICED) & (np.sqrt((f * f).mean(axis=1)) > MIN_RMS)


def speech_part(x):
    """Кусок без шума по краям, голоса почти нет — None."""
    v = np.flatnonzero(voiced(x))
    if len(v) < MIN_VOICED:
        return None
    pad = int(PAD_S * RATE / FRAME)
    return x[max(0, v[0] - pad) * FRAME:(v[-1] + 1 + pad) * FRAME]


class Cutter:
    """Режет поток звука на куски по паузам. feed() и flush() возвращают готовые куски."""

    def __init__(self):
        self.buf = np.zeros(0, np.float32)
        self.rms = []                        # громкость каждого кадра buf
        self.noise = []                      # громкость последних ~10 с: по ней считается порог

    def threshold(self):
        if len(self.noise) < 10:
            return 0.01
        # тихая часть последних секунд — шум комнаты; в сплошной речи порог ограничен сверху
        return min(max(float(np.percentile(self.noise, 10)) * 3, MIN_RMS), 0.02)

    def feed(self, x):
        self.buf = np.concatenate([self.buf, x])
        n = len(self.buf) // FRAME
        for i in range(len(self.rms), n):
            f = self.buf[i * FRAME:(i + 1) * FRAME]
            r = float(np.sqrt(np.mean(f * f)))
            self.rms.append(r)
            self.noise.append(r)
        del self.noise[:-333]
        out = []
        while True:
            c = self._cut()
            if c is None:
                return out
            if len(c):
                out.append(c)

    def _cut(self):
        """Отрезать один кусок: массив (пустой — выброшена тишина) или None — резать пока нечего."""
        th = self.threshold()
        loud = [i for i, r in enumerate(self.rms) if r > th]
        pause, pad = int(PAUSE_S * RATE / FRAME), int(PAD_S * RATE / FRAME)
        if not loud:
            if len(self.rms) > pause * 2:              # одна тишина: оставить хвост
                self._drop(len(self.rms) - pad)
                return np.zeros(0, np.float32)
            return None
        prev = loud[0]
        for i in loud[1:] + [len(self.rms)]:
            if i - prev > pause:
                return self._take(max(0, loud[0] - pad), min(prev + pad, i))
            prev = i
        limit = int(MAX_S * RATE / FRAME)
        if len(self.rms) >= limit:                     # говорят без пауз: режем в самом тихом месте
            tail = self.rms[limit * 2 // 3:limit]
            sm = np.convolve(tail, np.ones(5) / 5, "same")
            return self._take(0, limit * 2 // 3 + int(np.argmin(sm[2:-2])) + 2)
        return None

    def _drop(self, frames):
        self.buf = self.buf[frames * FRAME:]
        del self.rms[:frames]

    def _take(self, a, b):
        x = self.buf[a * FRAME:b * FRAME].copy()
        self._drop(b)
        return x

    def draft(self):
        """Копия ещё не отрезанной речи для черновика; речи меньше 0,6 с — None."""
        th = self.threshold()
        loud = [i for i, r in enumerate(self.rms) if r > th]
        return self.buf[max(0, loud[0] - 13) * FRAME:].copy() if len(loud) > 20 else None

    def flush(self):
        th = self.threshold()
        loud = [i for i, r in enumerate(self.rms) if r > th]
        x = self.buf
        self.buf, self.rms = np.zeros(0, np.float32), []
        if len(loud) < 3:                              # меньше 0,1 с звука — не речь
            return []
        pad = int(PAD_S * RATE / FRAME)
        return [x[max(0, loud[0] - pad) * FRAME:(loud[-1] + pad) * FRAME]]


def load_model():
    import onnx_asr
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = max(1, min(6, (os.cpu_count() or 4) // 2))
    o.log_severity_level = 3
    # каталог модели — рядом с программой; onnx_asr ничего не скачивает, когда файлы на месте
    m = onnx_asr.load_model("gigaam-v4-e2e-rnnt", os.path.join(here(), "model"), quantization="int8",
                            sess_options=o, providers=["CPUExecutionProvider"])
    m.recognize(np.zeros(RATE, np.float32), sample_rate=RATE)          # прогрев
    return m


# это модель пишет на гул и стук; настоящие слова содержат больше голоса
FILLER = {"okay", "ok", "окей", "да", "yeah", "yes", "no", "нет", "угу", "ага", "мм", "hmm", "mm", "uh", "а", "и", "ну",
          "thank you", "спасибо", "bye"}


def recognize(m, x):
    """Текст куска; шум без голоса — пустая строка."""
    x = speech_part(x)
    if x is None:
        return ""
    text = _recognize(m, x)
    if text.lower().strip(" .,!?…") in FILLER and voiced(x).sum() < 25:
        return ""
    return text


def _recognize(m, x):
    if len(x) < RATE // 2:                             # очень короткое дополняем тишиной
        x = np.concatenate([x, np.zeros(RATE // 2 - len(x), np.float32)])
    return (m.recognize(x.astype(np.float32), sample_rate=RATE) or "").strip()


def read_wav(path):
    with wave.open(path) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        x, rate = x.reshape(-1, w.getnchannels()).mean(axis=1), w.getframerate()
    if rate != RATE:
        x = np.interp(np.arange(0, len(x), rate / RATE), np.arange(len(x)), x)
    return x.astype(np.float32)


class WavStream:
    """Запись вместо микрофона (PCB2STEP_VOICE_WAV)."""

    def __init__(self, path, callback):
        self.on = True

        def run():
            x = read_wav(path)
            for i in range(0, len(x) - 1600, 1600):
                time.sleep(0.1)
                if not self.on:
                    return
                callback(x[i:i + 1600, None], 1600, None, None)
        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        self.on = False

    close = stop


class Session:
    """Одна диктовка: микрофон -> Cutter -> очередь кусков."""

    def __init__(self, jobs):
        self.jobs, self.cut, self.peak, self.n, self.stopped = jobs, Cutter(), 0.0, 0, False
        self.lock = threading.Lock()
        import sounddevice as sd
        if os.environ.get("PCB2STEP_VOICE_WAV"):       # проверка: вместо микрофона — запись в реальном времени
            sd.query_devices()
            self.stream = WavStream(os.environ["PCB2STEP_VOICE_WAV"], self._block)
            return
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=1600,
                                     callback=self._block)
        self.stream.start()

    def _block(self, data, _frames, _time, _status):
        x = data[:, 0].copy()
        with self.lock:
            if self.stopped:
                return
            p = float(np.abs(x).max())
            self.peak = max(self.peak, p)
            for c in self.cut.feed(x):
                self.jobs.put(("part", self, c))
        send(ev="level", v=round(min(1.0, float(np.sqrt(np.mean(x * x))) * 8), 3))

    def close(self, keep):
        with self.lock:
            self.stopped = True
            tail = self.cut.flush() if keep else []
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass
        for c in tail:
            self.jobs.put(("part", self, c))
        self.jobs.put(("done" if keep else "dropped", self, None))


def mic_error(e):
    s = str(e)
    if "querying device" in s or "Invalid device" in s or "-9996" in s:
        return "Микрофон не найден. Подключите его и попробуйте ещё раз."
    return ("Микрофон не открылся. Проверьте, что он не занят и разрешён: Параметры Windows → Конфиденциальность → "
            "Микрофон.\n(%s)" % s.splitlines()[0])


def serve():
    jobs = queue.Queue()
    dropped = set()
    live = [None]                                      # идущая запись — для черновика

    def worker():
        try:
            m = load_model()
        except Exception as e:
            send(ev="error", fatal=True, text="Модель не загрузилась: %s" % e)
            return
        send(ev="ready")
        while True:
            try:
                kind, ses, x = jobs.get(timeout=PREVIEW_S)
            except queue.Empty:                        # свободны, а человек говорит — показать черновик
                ses = live[0]
                if ses is None:
                    continue
                with ses.lock:
                    x = None if ses.stopped else ses.cut.draft()
                kind = "draft"
                if x is None:
                    continue
            try:
                if kind == "part" and id(ses) not in dropped:
                    t = recognize(m, x)
                    if t and id(ses) not in dropped:
                        send(ev="text", text=t)
                elif kind == "draft":
                    t = recognize(m, x)
                    if t and live[0] is ses:
                        send(ev="draft", text=t)
                elif kind == "done":
                    send(ev="done", peak=round(ses.peak, 4))
                elif kind == "dropped":
                    dropped.discard(id(ses))
            except Exception as e:
                send(ev="error", text="Не удалось распознать: %s" % e)
    threading.Thread(target=worker, daemon=True).start()

    ses = None
    for line in sys.stdin:
        try:
            cmd = json.loads(line).get("cmd")
        except (ValueError, AttributeError):
            continue
        if cmd == "start" and ses is None:
            try:
                ses = live[0] = Session(jobs)
                send(ev="recording")
            except Exception as e:
                send(ev="error", text=mic_error(e))
        elif cmd in ("stop", "cancel") and ses is not None:
            if cmd == "cancel":
                dropped.add(id(ses))
            live[0] = None
            ses.close(cmd == "stop")
            ses = None
        elif cmd == "quit":
            break
    if ses is not None:
        ses.close(False)


def from_file(path):
    x = read_wav(path)
    m, cut = load_model(), Cutter()
    parts = [c for i in range(0, len(x), 1600) for c in cut.feed(x[i:i + 1600])] + cut.flush()
    for c in parts:
        send(ev="text", text=recognize(m, c), seconds=round(len(c) / RATE, 1))


if __name__ == "__main__":
    for s in (sys.stdin, sys.stdout):
        s.reconfigure(encoding="utf-8")
    if len(sys.argv) == 3 and sys.argv[1] == "--file":
        from_file(sys.argv[2])
    else:
        serve()
    os._exit(0)                                        # не ждать потоки распознавания
