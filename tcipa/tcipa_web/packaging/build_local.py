from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path


def run(cmd: list[str], cwd: Path) -> None:
    print(f">>> {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=str(cwd), check=True)


def main() -> None:
    tcipa_web_root = Path(__file__).resolve().parent.parent
    repo_root = tcipa_web_root.parent.parent
    frontend_dir = tcipa_web_root / "frontend"
    spec_path = tcipa_web_root / "packaging" / "tcipa_web.spec"
    dist_dir = repo_root / "dist_out"
    work_dir = repo_root / "build_out"

    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("npm not found in PATH.")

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
