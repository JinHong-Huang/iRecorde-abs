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
    parser = argparse.ArgumentParser(description="Build local eConEXG-Web PyInstaller bundle")
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Reuse existing web_app/backend/static build without running npm",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent.parent
    frontend_dir = repo_root / "web_app" / "frontend"
    static_index = repo_root / "web_app" / "backend" / "static" / "index.html"
    spec_path = repo_root / "web_app" / "packaging" / "econexg_web.spec"
    dist_dir = repo_root / "dist_out"
    work_dir = repo_root / "build_out"

    if platform.system() == "Linux":
        transform_c = repo_root / "src" / "eConEXG" / "iSensysS" / "transform.c"
        transform_so = repo_root / "src" / "eConEXG" / "iSensysS" / "transform.so"
        gcc = shutil.which("gcc")
        if gcc and transform_c.is_file():
            run(
                [gcc, "-O2", "-shared", "-fPIC", str(transform_c), "-o", str(transform_so)],
                cwd=repo_root,
            )

    npm = shutil.which("npm")
    if args.skip_frontend or (not npm and static_index.is_file()):
        if not static_index.is_file():
            raise FileNotFoundError(
                f"Prebuilt frontend not found at {static_index}. Build web_app/frontend first."
            )
        print(f">>> Reusing prebuilt frontend at {static_index.parent}", flush=True)
    else:
        if not npm:
            raise RuntimeError(
                "npm not found in PATH and no prebuilt web_app/backend/static/index.html found."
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
        dist_dir / "eConEXG-Web.app"
        if platform.system() == "Darwin"
        else dist_dir / "eConEXG-Web"
    )
    print(f"Build completed: {out_target}", flush=True)


if __name__ == "__main__":
    main()
