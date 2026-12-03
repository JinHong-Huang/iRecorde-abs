"""Verify a freshly extracted release against its manifest, without third-party imports."""
import hashlib
import json
from pathlib import Path


root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / "release-manifest.json").read_text(encoding="utf-8"))
failures = [name for name, expected in manifest["sha256"].items()
            if not (root / name).is_file() or hashlib.sha256((root / name).read_bytes()).hexdigest() != expected]
if failures:
    raise SystemExit("Release files changed or missing: " + ", ".join(failures))
print(f"Verified {len(manifest['sha256'])} files, version {manifest['version']}")
