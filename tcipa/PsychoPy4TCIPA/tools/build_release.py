"""Build an exclusive, hashed source release without local data or environments."""
import hashlib
import json
from pathlib import Path
import re
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def build(output: Path) -> Path:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    paths = [ROOT / name for name in (
        "VERSION", "README.md", ".gitignore", "main.py", "start.sh", "start.bat", "pytest.ini",
        "requirements-runtime.txt", "requirements-runtime.linux.lock.txt",
        "requirements-dev.txt", "requirements-analysis.txt", "requirements-ftp.txt", "SZU-SymbolTable-3G808.txt",
    )]
    for directory, pattern in (("tcipa_psychopy", "*.py"), ("tools", "*.py"),
                               ("tests", "*.py"), ("docs", "*.md"), ("figure", "*.png"),
                               ("samples", "*.csv"), ("samples", "*.json"), ("samples", "*.md")):
        paths.extend(sorted((ROOT / directory).rglob(pattern)))
    paths.append(ROOT / "hurst_iter_experiment.py")
    contents = {path.relative_to(ROOT).as_posix(): path.read_bytes() for path in paths}
    # Ship defaults, never the experimenter's current configuration.
    contents["config.ini"] = (
        "[General]\nCOLUMN_VALUE=20\nDIFFICULTY=EASY\nQUIZ_MODE=TIME\n"
        "QUIZ_TYPE=SIMULATOR\nROW_VALUE=6\nTIME=900\nTYPE_VALUE=cauc\nFIG_NUM=8\nINPUT_MODE=KEYBOARD\n"
    ).encode()
    suspicious = re.compile(r'''(?im)^\s*(?:[\w.]*password|[\w.]*api_key|[\w.]*upload_token)\s*=\s*["']([^"']+)["']''')
    for name, content in contents.items():
        if name.endswith((".py", ".ini", ".txt", ".md")):
            if suspicious.search(content.decode("utf-8")):
                raise ValueError(f"Review possible literal credential in {name}")
    hashes = {name: hashlib.sha256(content).hexdigest() for name, content in sorted(contents.items())}
    contents["release-manifest.json"] = json.dumps({
        "version": version, "sha256": hashes,
        "credential_scan": "No nonempty literal password/api_key/upload_token assignments; allowlisted inputs only",
        "qualification": "Candidate only; target hardware and clean-machine acceptance pending",
    }, indent=2).encode()
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"PsychoPy4TCIPA-{version}-Linux-Win-x86_64-source.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, content in sorted(contents.items()):
            info = zipfile.ZipInfo(f"PsychoPy4TCIPA/{name}", date_time=(2026, 9, 10, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            if name == "start.sh":
                info.create_system = 3
                info.external_attr = 0o100755 << 16
            bundle.writestr(info, content)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(f"{archive}\nSHA256 {digest}\nBytes {archive.stat().st_size}")
    return archive


if __name__ == "__main__":
    build(ROOT / "releases")
