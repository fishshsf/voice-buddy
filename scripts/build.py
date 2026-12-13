"""下载并校验离线模型，生成图标，打包独立的 Python 服务。"""

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw

BASE = Path(__file__).resolve().parents[1]
REPO = "https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09/resolve/63ddc3cd0f2810b68289a7b3876e62ef5d53d6df/"
VAD = "https://raw.githubusercontent.com/snakers4/silero-vad/master/src/silero_vad/data/"
KOKORO = "kokoro-int8-multi-lang-v1_1"
ARCHIVE = KOKORO + ".tar.bz2"
FILES = {
    ARCHIVE: (
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/",
        "259c9c8bc906d6078e4e0570421885dabb68b539c2f970fcbb890a58eeaf3e9c",
    ),
    "model.int8.onnx": (REPO, "3ef6c19369b912f7caf3cef8e545c5ccd1a33d9d7ec792a46668dc41c4b229ec"),
    "tokens.txt": (REPO, "4b2d964e18b9cf139b473003b6698fb2ed9a2a5ec55b93daa677b28f578897aa"),
    "silero_vad.onnx": (VAD, "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31"),
}


def models() -> None:
    Path("models").mkdir(exist_ok=True)
    for name, (url, digest) in FILES.items():
        dest = Path("models", name)
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest:
            continue
        for i in range(5):
            try:
                result = httpx.get(url + name, follow_redirects=True, timeout=90)
                result.raise_for_status()
                if hashlib.sha256(result.content).hexdigest() != digest:
                    raise ValueError(name + " 校验失败")
                dest.write_bytes(result.content)
                break
            except httpx.HTTPError:
                if i == 4:
                    raise
                time.sleep(2)
    # 只解压推理所需的中英词典、数字规则和模型，保留上游许可证。
    with tarfile.open(Path("models", ARCHIVE), "r:bz2") as archive:
        for member in archive:
            if member.isfile() and member.name in {
                f"{KOKORO}/{name}"
                for name in (
                    "LICENSE",
                    "tokens.txt",
                    "model.int8.onnx",
                    "voices.bin",
                    "lexicon-zh.txt",
                    "lexicon-us-en.txt",
                    "date-zh.fst",
                    "number-zh.fst",
                    "phone-zh.fst",
                )
            }:
                archive.extract(member, "models", filter="data")


def icon():
    Path("assets").mkdir(exist_ok=True)
    im = Image.new("RGBA", (512, 512))
    draw = ImageDraw.Draw(im)
    for y in range(512):
        t = y / 512
        draw.line((0, y, 512, y), (int(53 - 43 * t), int(222 - 59 * t), int(194 - 30 * t)))
    mask = Image.new("L", im.size)
    ImageDraw.Draw(mask).rounded_rectangle((12, 12, 500, 500), 136, fill=255)
    im.putalpha(mask)
    draw.arc((87, 76, 425, 422), 180, 360, "#d9fff5", 24)
    for x in (55, 397):
        draw.rounded_rectangle((x, 212, x + 60, 336), 28, "#aeffec")
    draw.rounded_rectangle((102, 133, 410, 385), 113, "white")
    draw.rounded_rectangle((133, 191, 379, 335), 70, "#103d45")
    for x in (186, 294):
        draw.rounded_rectangle((x, 232, x + 32, 292), 16, "#77ffe6")
    im.save("assets/icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


if __name__ == "__main__":
    os.chdir(BASE)
    icon()
    models()
    if "--models" not in sys.argv:
        import importlib.util

        driver = Path(importlib.util.find_spec("cua_driver").origin).parent / "bin"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--clean",
                "--noconfirm",
                "--onedir",
                "--name",
                "backend",
                "--distpath",
                "build",
                "--workpath",
                "build/freeze",
                "--specpath",
                "build",
                "--icon",
                str(BASE / "assets/icon.ico"),
                "--collect-all",
                "sherpa_onnx",
                "--collect-data",
                "certifi",
                "--hidden-import",
                "_cffi_backend",
                "--exclude-module",
                "cua_driver",
                "--exclude-module",
                "pytest",
                "--exclude-module",
                "PIL",
                "--add-data",
                f"{BASE / 'skills'};skills",
                "--add-data",
                f"{BASE / '.env.example'};.",
                "--paths",
                str(BASE),
                str(BASE / "main.py"),
            ],
            check=True,
        )
        shutil.copytree(driver, Path("build/backend/_internal/driver"), dirs_exist_ok=True)
        notices = Path("build/backend/licenses")
        notices.mkdir(exist_ok=True)
        for file in Path("assets").glob("*-LICENSE.txt"):
            shutil.copy(file, notices)
        for package in ["react", "react-dom", "lucide-react", "scheduler"]:
            shutil.copy(
                Path("frontend/node_modules", package, "LICENSE"), notices / (package + ".txt")
            )
        for folder in Path(sys.prefix, "Lib/site-packages").glob("*.dist-info"):
            for file in folder.rglob("LICENSE*"):
                if file.is_file():
                    shutil.copy(file, notices / (folder.name + "-" + file.name))
