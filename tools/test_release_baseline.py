"""Check the published 0.4.0 Studio32 inputs against two fresh revisions.

The hashes were read from Design-Dispatch-0.4.0-Lite.zip. Only temporary
directories are written. Costs are checked from independent quantities and
the sample unit rates, rather than copied from generated estimate files.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "design-dispatch/scripts"))
from preview_check import verify_preview

SCRIPT = ROOT / "design-dispatch/scripts/dispatch.py"
SOURCE = ROOT / "design-dispatch/assets/studio32.json"
R2_SOURCE = ROOT / "example/Studio32/input.json"
PUBLISHED_INPUT_SHA256 = "2ff2334fa26937dc9a4f2abc43fb34f7aef9878fc98d01619495eebb5a3bcd1f"
PUBLISHED_R2_SHA256 = "7733681b42df3f78302e8c371110e25e7a6f44b6a9f39296c3ce521a4820952f"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*args: object) -> dict:
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPT), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout)


def check_metrics(actual: dict, areas: dict, estimate: float) -> None:
    assert actual["areas"] == areas, actual
    assert actual["total_m2"] == 32.0, actual
    assert actual["paint_m2"] == 90.02, actual
    assert actual["doors"] == 2, actual
    assert actual["currency"] == "CNY", actual
    assert actual["estimate"] == round(estimate, 2), actual


def main() -> None:
    assert digest(SOURCE) == PUBLISHED_INPUT_SHA256, "Published R1 input changed"
    assert digest(R2_SOURCE) == PUBLISHED_R2_SHA256, "Published R2 input changed"
    legacy = R2_SOURCE.parent / "interiors"
    layouts = json.loads((legacy / "layouts.json").read_bytes())
    for index, variant in enumerate(layouts["variants"], 1):
        verify_preview(legacy / f"variant-{index}.svg", json.loads(R2_SOURCE.read_bytes()), variant)
    with tempfile.TemporaryDirectory(prefix="studio32-published-") as tmp:
        base = Path(tmp)
        r1, r2 = base / "R1", base / "R2"
        first = run("build", SOURCE, r1)
        check_metrics(first["metrics"], {"A": 12.0, "B": 20.0},
                      12.0 * 260 + 20.0 * 135 + 90.02 * 38)
        second = run("build", r1 / "input.json", r2,
                     "--previous", r1, "--move", "P", "400")
        check_metrics(second["metrics"], {"A": 13.6, "B": 18.4},
                      13.6 * 260 + 18.4 * 135 + 90.02 * 38)
        assert second["metrics"]["estimate"] - first["metrics"]["estimate"] == 200.0
        assert json.loads((r2 / "input.json").read_bytes()) == json.loads(R2_SOURCE.read_bytes())
        assert run("verify", r2)["metrics"] == second["metrics"]
    print("PASS published v0.4.0 Studio32 R1/R2 input, quantities and sample costs")


if __name__ == "__main__":
    main()
