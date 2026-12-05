from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def run(cmd: list[str], cwd: Path) -> None:
    print(f">>> {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=str(cwd), check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build local TCIPA-Web PyInstaller bundle")
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Reuse existing tcipa/tcipa_web/backend/static build without running npm",
    )
    args = parser.parse_args()

    tcipa_web_root = Path(__file__).resolve().parent.parent
    repo_root = tcipa_web_root.parent.parent
    frontend_dir = tcipa_web_root / "frontend"
    static_index = tcipa_web_root / "backend" / "static" / "index.html"
    spec_path = tcipa_web_root / "packaging" / "tcipa_web.spec"
    dist_dir = repo_root / "dist_out"
    work_dir = repo_root / "build_out"

    npm = shutil.which("npm")
    if args.skip_frontend or (not npm and static_index.is_file()):
        if not static_index.is_file():
            raise FileNotFoundError(
                f"Prebuilt frontend not found at {static_index}. Build tcipa/tcipa_web/frontend first."
            )
        print(f">>> Reusing prebuilt frontend at {static_index.parent}", flush=True)
    else:
        if not npm:
            raise RuntimeError(
                "npm not found in PATH and no prebuilt tcipa/tcipa_web/backend/static/index.html found."
            )
        install_cmd = "ci" if (frontend_dir / "package-lock.json").is_file() else "install"
        run([npm, install_cmd], cwd=frontend_dir)
        run([npm, "run", "build"], cwd=frontend_dir)

    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(dist_dir),
            "--workpath",
            str(work_dir),
            str(spec_path),
        ],
        cwd=repo_root,
    )
    out_target = (
        dist_dir / "TCIPA-Web.app"
        if platform.system() == "Darwin"
        else dist_dir / "TCIPA-Web"
    )
    print(f"Build completed: {out_target}", flush=True)


if __name__ == "__main__":
    main()
