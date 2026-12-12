"""Exercise the legacy Bash archive script on disposable synthetic files only."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--script", type=Path, default=Path("scripts/backup.sh"))
    parser.add_argument("--expect-red", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tenantrag-legacy-archive-") as tmp:
        root = Path(tmp)
        (root / "scripts").mkdir()
        (root / "backups").mkdir()
        (root / "fixture.txt").write_text("synthetic archive fixture", encoding="utf-8")
        script = root / "scripts/backup.sh"
        script.write_bytes(args.script.read_bytes())
        for i in range(12):
            (root / "backups" / f"legacy-{i}.tar.gz").write_bytes(f"prior-{i}".encode())

        def hashes() -> dict[str, str]:
            return {
                f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                for f in (root / "backups").iterdir()
            }

        def run(name: str) -> subprocess.CompletedProcess[bytes]:
            return subprocess.run(
                ["bash", str(script), name],
                capture_output=True,
                timeout=30,
                check=False,
            )

        before = hashes()
        result = run("new")
        after = hashes()
        assert result.returncode == 0
        preserved = sum(after.get(k) == v for k, v in before.items())
        if args.expect_red:
            assert preserved < len(before)
            print(json.dumps({"status": "red_reproduced", "preserved": preserved, "original_count": len(before)}))
        else:
            assert preserved == len(before)
            assert run("new").returncode != 0 and hashes() == after
            assert run("../escape").returncode != 0 and hashes() == after
            print(json.dumps({"status": "pass", "preserved": preserved, "original_count": len(before), "duplicate_name_refused": True, "traversal_name_refused": True}))


if __name__ == "__main__":
    main()
