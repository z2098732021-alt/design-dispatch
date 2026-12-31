"""Exercise an installed Lite release across two independent CI runners.

Usage: python tools/test_handoff_ci.py produce transfer
       python tools/test_handoff_ci.py receive transfer

The GitHub artifact contains only the generic release and a synthetic project.
Each command unpacks and installs Lite in a fresh temporary directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def call(py: Path, *args: object) -> dict:
    command = [str(py), "-B", "-X", "utf8", *(str(x) for x in args)]
    p = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf8",
        timeout=600,
    )
    if p.returncode:
        raise RuntimeError(
            f"{args[:2]} failed ({p.returncode}): {(p.stdout + p.stderr)[-1800:]}"
        )
    try:
        parsed = json.loads(p.stdout)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    lines = [line for line in p.stdout.splitlines() if line.strip()]
    for line in reversed(lines):
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {"output": p.stdout.strip()}


def extract(archive: Path, target: Path) -> None:
    """Reject links, duplicate entries and path escapes before extracting."""
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError("Corrupt ZIP")
        names = z.namelist()
        if len(set(names)) != len(names):
            raise ValueError("Duplicate ZIP member")
        for member in z.infolist():
            name = PurePosixPath(member.filename)
            mode = (member.external_attr >> 16) & 0o170000
            if (
                name.is_absolute()
                or ".." in name.parts
                or "\\" in member.filename
                or member.filename.startswith("/")
                or not name.parts
                or ":" in member.filename
                or name.parts[0] != "Design-Dispatch"
                or mode == 0o120000
            ):
                raise ValueError(f"Unsafe ZIP member {member.filename!r}")
        z.extractall(target)


def install(archive: Path, scratch: Path) -> tuple[Path, Path]:
    extract(archive, scratch)
    root = scratch / "Design-Dispatch"
    if not (root / "setup.py").is_file():
        raise ValueError("Missing installer")
    for step in ("check", "plan", "install"):
        flags = ["--agent", "generic"]
        if step == "install":
            flags.append("--online")
        call(Path(sys.executable), root / "setup.py", step, *flags)
    report_path = root / "Studio/.design-dispatch/venv-v4/report.json"
    report = json.loads(report_path.read_text(encoding="utf8"))
    skill = (root / "Studio/.design-dispatch/skills/design-dispatch").resolve(
        strict=True
    )
    py = Path(report["python_executable"]).resolve(strict=True)
    if (
        report.get("tests") != "passed"
        or Path(report["skill"]).resolve(strict=True) != skill
        or not skill.is_relative_to(root.resolve())
        or not py.is_relative_to(root.resolve())
        or not (skill / "SKILL.md").is_file()
        or not (skill / "LOCAL.md").is_file()
    ):
        raise ValueError("Installed skill or runtime failed attestation")
    return skill, py


def check_result(result: dict, revision: str, amount: float) -> None:
    if (
        result.get("revision") != revision
        or result.get("status") != "ok"
        or result.get("metrics", {}).get("estimate") != amount
        or result.get("metrics", {}).get("doors") != 2
    ):
        raise AssertionError(f"Unexpected {revision} result: {result}")


def checked_plan(skill: Path, py: Path, out: Path) -> Path:
    source = skill / "assets/office-shell.json"
    plan = call(
        py,
        skill / "scripts/planning.py",
        "plan",
        source,
        out,
        "--seconds",
        30,
        "--count",
        4,
    )
    if plan.get("status") != "feasible":
        raise AssertionError(f"No tested plan: {plan}")
    for name in plan["candidates"]:
        project = out / f"{name}.json"
        item = json.loads(project.read_text(encoding="utf8"))
        wall = next((w for w in item["walls"] if w["id"] == "P"), None)
        if (
            wall
            and wall["a"][0] == wall["b"][0]
            and item["layout_solution"]["clearance_mm"] == 900
        ):
            return project
    raise AssertionError("No vertical wall candidate with verified 900 mm circulation")


def produce(folder: Path) -> None:
    if folder.exists():
        raise FileExistsError(folder)
    folder.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="dd-handoff-produce-") as temp:
        scratch = Path(temp)
        artifacts = scratch / "release"
        call(
            Path(sys.executable), ROOT / "tools/package.py", "lite", "--out", artifacts
        )
        archive = next(artifacts.glob("Design-Dispatch-*-Lite.zip"))
        shutil.copyfile(archive, folder / "Lite.zip")
        skill, py = install(folder / "Lite.zip", scratch / "installed")
        project = checked_plan(skill, py, scratch / "plans")
        result = call(
            py, skill / "scripts/dispatch.py", "build", project, scratch / "R1"
        )
        check_result(result, "R1", 17381.34)
        call(py, skill / "scripts/dispatch.py", "verify", scratch / "R1")
        call(
            py, skill / "scripts/dispatch.py", "pack", scratch / "R1", folder / "R1.zip"
        )
        digests = {name: sha(folder / name) for name in ("Lite.zip", "R1.zip")}
        (folder / "SHA256.json").write_text(
            json.dumps(digests, indent=2) + "\n", encoding="utf8"
        )
        print(
            json.dumps(
                {
                    "status": "produced",
                    "archives": digests,
                    "estimate": result["metrics"]["estimate"],
                }
            )
        )


def receive(folder: Path) -> None:
    digests = json.loads((folder / "SHA256.json").read_text(encoding="utf8"))
    if set(digests) != {"Lite.zip", "R1.zip"}:
        raise ValueError("Transfer manifest differs")
    for name, expected in digests.items():
        if sha(folder / name) != expected:
            raise ValueError(f"Transfer digest changed for {name}")
    with tempfile.TemporaryDirectory(prefix="dd-handoff-receive-") as temp:
        scratch = Path(temp)
        skill, py = install(folder / "Lite.zip", scratch / "installed")
        validated = call(
            py,
            skill / "scripts/handoff.py",
            folder / "R1.zip",
            "--sha256",
            digests["R1.zip"],
        )
        if validated.get("status") != "verified" or validated.get("revision") != "R1":
            raise AssertionError(f"Candidate not accepted: {validated}")
        with zipfile.ZipFile(folder / "R1.zip") as z:
            doc = json.loads(z.read("input.json"))
        if doc.get("revision") != "R1" or doc.get("project_id") != "court-office":
            raise AssertionError("Unexpected transferred project")
        project = scratch / "input.json"
        project.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf8")
        first = call(
            py, skill / "scripts/dispatch.py", "build", project, scratch / "R1"
        )
        check_result(first, "R1", 17381.34)
        second = call(
            py,
            skill / "scripts/dispatch.py",
            "build",
            scratch / "R1/input.json",
            scratch / "R2",
            "--previous",
            scratch / "R1",
            "--move",
            "P",
            300,
        )
        check_result(second, "R2", 17636.34)
        call(py, skill / "scripts/dispatch.py", "verify", scratch / "R2")
        call(
            py,
            skill / "scripts/dispatch.py",
            "pack",
            scratch / "R2",
            folder / "R2-received.zip",
        )
        reopened = call(
            py,
            skill / "scripts/handoff.py",
            folder / "R2-received.zip",
            "--previous",
            folder / "R1.zip",
            "--sha256",
            sha(folder / "R2-received.zip"),
        )
        if (
            reopened.get("status") != "verified"
            or reopened.get("previous") != "verified"
        ):
            raise AssertionError("Transferred R2 did not match Ubuntu R1")
        furniture = json.loads(
            (scratch / "R2/interiors/layouts.json").read_text(encoding="utf8")
        )
        chosen = next(
            v
            for v in furniture["variants"]
            if v["id"] == furniture["selected_variant_id"]
        )
        if chosen["metrics"]["placed_seats"] != 9 or len(chosen.get("paths", {})) != 9:
            raise AssertionError("Nine seat routes not verified")
        if (
            round(second["metrics"]["estimate"] - first["metrics"]["estimate"], 2)
            != 255
        ):
            raise AssertionError("Transferred cost delta differs")
        print(
            json.dumps(
                {
                    "status": "received",
                    "revision": "R2",
                    "R1": first["metrics"]["estimate"],
                    "R2": second["metrics"]["estimate"],
                    "routes": 9,
                    "archive": sha(folder / "R2-received.zip"),
                }
            )
        )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("produce", "receive"))
    p.add_argument("folder", type=Path)
    a = p.parse_args()
    if a.action == "produce":
        produce(a.folder.resolve())
    else:
        receive(a.folder.resolve(strict=True))


if __name__ == "__main__":
    main()
