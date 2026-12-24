# -*- coding: utf-8 -*-
"""Упаковка голосового ввода (вызывает build_voice.ps1): pack.py model <папка> — скачать модель с проверкой;
pack.py zip <папка voice> <папка модели> <архив> <voice_package.json> — собрать архив и записать его размер и SHA-256."""

import hashlib
import json
import os
import re
import shutil
import sys
import urllib.request
import zipfile
from importlib import metadata

URL = "https://huggingface.co/istupakov/gigaam-v4-onnx/resolve/8dc5855a691fb7f77081a46bf74c33980647c137/"
# None — маленький текстовый файл: Hugging Face не даёт для него SHA-256, версия закреплена в адресе
FILES = {
    "config.json": None, "LICENSE.txt": None, "v4_rnnt_e2e_vocab.txt": None,
    "v4_rnnt_encoder.int8.onnx": "2709bd3955d33d3f966e2ede092f957bf629010f48fbc120e3773343d8c7f922",
    "v4_rnnt_e2e_decoder.int8.onnx": "8a2c5bda3f593e74edca88a63fc1fc29925a78f37ca31ec4a1183ba6449d6612",
    "v4_rnnt_e2e_joint.int8.onnx": "b8a9206d22d64530a1ec8171f5a346da40da12f7af5d3a02d49c6fd0e4b19d03",
}


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def model(folder):
    os.makedirs(folder, exist_ok=True)
    for name, want in FILES.items():
        p = os.path.join(folder, name)
        if not os.path.exists(p) or want and sha(p) != want:
            print("Скачиваю", name, flush=True)
            urllib.request.urlretrieve(URL + name, p + ".part")
            if want and sha(p + ".part") != want:
                sys.exit("Контрольная сумма не совпала: " + name)
            os.replace(p + ".part", p)
    print("Модель на месте")


def make_zip(dist, folder, out, info):
    dst = os.path.join(dist, "model")
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    for name in FILES:
        shutil.copy2(os.path.join(folder, name), dst)
    lic = os.path.join(dist, "licenses")
    shutil.rmtree(lic, ignore_errors=True)
    os.makedirs(lic)
    shutil.copy2(os.path.join(folder, "LICENSE.txt"), os.path.join(lic, "GigaAM-v4.txt"))
    for pkg in ("onnx-asr", "onnxruntime", "numpy", "sounddevice", "cffi"):
        for f in metadata.files(pkg) or []:
            if re.search(r"licen[sc]e|notice|copying", f.name, re.I) and f.locate().is_file() and f.suffix != ".py":
                shutil.copy2(f.locate(), os.path.join(lic, pkg + "-" + re.sub(r"[^\w.-]", "_", f.name)))
    tmp = out + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for d, dirs, names in os.walk(dist):
            dirs.sort()
            for n in sorted(names):
                p = os.path.join(d, n)
                z.write(p, os.path.relpath(p, dist).replace("\\", "/"))
        unpacked = sum(i.file_size for i in z.infolist())
    os.replace(tmp, out)
    d = {"name": os.path.basename(out), "size": os.path.getsize(out), "unpacked": unpacked, "sha256": sha(out)}
    with open(info, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    print("Готово: %s, %.0f МБ (на диске %.0f МБ)" % (out, d["size"] / 1e6, unpacked / 1e6))


if __name__ == "__main__":
    {"model": model, "zip": make_zip}[sys.argv[1]](*sys.argv[2:])
