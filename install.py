"""Install the extension and a locally assembled, version-pinned upstream package."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
PIN = "d2d88e755d1e478187cc5cb2b0dd335b6c7462c6"
URL = f"https://codeload.github.com/tianyuxingfan/SP_plugin_NanoBanana/zip/{PIN}"
NAME = "sp_ai_view_tools"


def install(plugins, source=None):
    target = plugins / NAME
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite {target}. Move the previous copy out of plugins first.")
    files = json.loads((ROOT / "upstream.json").read_text())
    if source:
        read = lambda name: (source / name).read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=60) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read(16 << 20)))
        read = lambda name: z.read(f"SP_plugin_NanoBanana-{PIN}/{name}")
    modules = {}
    for name, digest in files.items():
        raw = read(name).replace(b"\r\n", b"\n")
        if sha256(raw).hexdigest() != digest:
            raise ValueError("Upstream checksum mismatch: " + name)
        text = raw.decode("utf-8-sig").replace("from ai_view_to_paint.", "from .")
        text = text.replace("from ai_view_to_paint import ", "from . import ")
        modules[name] = text
    plugins.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=plugins.parent) as tmp:
        stage = Path(tmp) / NAME
        vendor = stage / "upstream"
        vendor.mkdir(parents=True)
        for name, text in modules.items():
            (vendor / name).write_text(text, encoding="utf-8")
        for file in (ROOT / NAME).glob("*.py"):
            shutil.copyfile(file, stage / file.name)
        for file in stage.rglob("*.py"):
            compile(file.read_bytes(), str(file), "exec")
        stage.rename(target)
    print("Installed:", target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--plugins", type=Path, required=True)
    parser.add_argument("--source", type=Path, help="Optional offline checkout of the pinned revision")
    args = parser.parse_args()
    install(args.plugins.resolve(), args.source)
