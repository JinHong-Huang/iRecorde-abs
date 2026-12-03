"""Build a native Windows or Linux executable with its runtime directory."""

import argparse
from importlib.util import find_spec
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist", help="parent output directory")
    args = parser.parse_args()
    system = platform.system()
    if system not in {"Windows", "Linux"}:
        parser.error(f"Unsupported build platform: {system}")
    if sys.version_info[:2] != (3, 11):
        parser.error("Run this script with the project's Python 3.11 environment")
    missing = [name for name in ("PyInstaller", "psychopy", "pyftpdlib") if find_spec(name) is None]
    if missing:
        parser.error(f"Missing modules: {', '.join(missing)}. See README.md for build dependencies.")

    sys.path.insert(0, str(ROOT))
    from tcipa_psychopy.config import SessionConfig

    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    name = f"PsychoPy4TCIPA-{version}-{system}-{platform.machine().lower()}"
    output = args.output.resolve()
    destination = output / name
    if destination.exists():
        parser.error(f"{destination} already exists. Choose another --output directory.")
    output.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="tcipa-build-", dir=output) as temporary:
        work = Path(temporary)
        command = [sys.executable, "-m", "PyInstaller", "--onedir", "--name", name,
                   "--distpath", str(work / "dist"), "--workpath", str(work / "build"),
                   "--specpath", str(work), "--collect-data", "psychopy", "--copy-metadata", "psychopy",
                   "--add-data", f"{ROOT / 'figure'}:figure",
                   "--add-data", f"{ROOT / 'SZU-SymbolTable-3G808.txt'}:."]
        for module in ("psychopy.visual.backends.pygletbackend", "psychopy.visual.rect",
                       "psychopy.visual.line", "psychopy.visual.elementarray"):
            command.extend(("--hidden-import", module))
        subprocess.run([*command, str(ROOT / "main.py")], cwd=ROOT, check=True)

        bundle = work / "dist" / name
        executable = name + (".exe" if system == "Windows" else "")
        SessionConfig().save_ini(bundle / "config.ini")
        subprocess.run([str(bundle / executable), "--help"], cwd=work, check=True,
                       stdout=subprocess.DEVNULL, timeout=60)
        bundle.rename(destination)

    print(f"Executable: {destination / executable}")


if __name__ == "__main__":
    main()
