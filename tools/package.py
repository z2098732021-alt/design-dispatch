"""Build Design Dispatch releases from tracked worktree files only."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "Design-Dispatch"
ROOT_FILES = {
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "Guide.html",
    "LICENSE",
    "NOTICE",
    "README.md",
    "THIRD_PARTY.txt",
    "VERSION",
    "setup.py",
    "prepare_offline.py",
    "win64-lock.json",
    "先读我.txt",
}
TREE_ROOTS = {"design-dispatch", "example"}
FORBIDDEN_PARTS = {
    ".git",
    ".github",
    "tools",
    "logs",
    "Studio",
    "__pycache__",
    ".agents",
    ".claude",
    ".gemini",
    ".design-dispatch",
    ".venv",
    "venv",
    "node_modules",
    "private",
    "secrets",
}
FORBIDDEN_NAMES = {"LOCAL.md", "detected.json", "report.json", "receipt.json", ".env"}
TEXT_EXT = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".html",
    ".csv",
    ".py",
    ".scr",
    ".svg",
    ".xml",
}
PRIVATE = [
    re.compile(
        rb"(?i)(?:[a-z]:\\users\\|[a-z]:/users/|[a-z]:\\agent\\|[a-z]:/agent/|/home/[^/\s]+/)"
    ),
    re.compile(rb"(?i)gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]


def fail(message: str) -> None:
    raise ValueError(message)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def version() -> str:
    value = (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        fail("VERSION must be a semantic version such as 0.4.1")
    return value


def safe_name(name: str) -> bool:
    p = PurePosixPath(name)
    return bool(
        name
        and not name.startswith("/")
        and "\\" not in name
        and all(x not in ("", ".", "..") for x in name.split("/"))
        and p.as_posix() == name
    )


def allowed(name: str) -> bool:
    if not safe_name(name):
        return False
    parts = name.split("/")
    if any(
        x in FORBIDDEN_PARTS or x in FORBIDDEN_NAMES or x.startswith(".env")
        for x in parts
    ):
        return False
    if len(parts) == 1:
        return name in ROOT_FILES
    return parts[0] in TREE_ROOTS


def check_private(name: str, data: bytes) -> None:
    # Text is scanned in UTF-8 and UTF-16LE without attempting to decode binaries.
    if Path(name).suffix.lower() not in TEXT_EXT:
        return
    for pattern in PRIVATE:
        if pattern.search(data) or pattern.search(data.replace(b"\x00", b"")):
            fail(f"Private-looking content in {name}; review source before release")


def tracked(root: Path) -> dict[str, bytes]:
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--cached", "-z"],
        capture_output=True,
        check=True,
    )
    names = [os.fsdecode(p) for p in result.stdout.split(b"\0") if p]
    files: dict[str, bytes] = {}
    for name in names:
        name = name.replace("\\", "/")
        if not allowed(name):
            continue
        p = root / name
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            fail(f"Link is not allowed: {name}")
        if not p.is_file():
            fail(f"Tracked file missing in worktree: {name}")
        data = p.read_bytes()
        check_private(name, data)
        files[name] = data
    required = ROOT_FILES | {"design-dispatch/SKILL.md", "example/Studio32/input.json"}
    missing = required - files.keys()
    if missing:
        fail("Required tracked files missing: " + ", ".join(sorted(missing)))
    return dict(sorted(files.items()))


def manifest(files: dict[str, bytes], edition: str) -> bytes:
    data = {
        "version": version(),
        "edition": edition,
        "files": {n: sha(d) for n, d in sorted(files.items())},
    }
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def verify_manifest(data: bytes, files: dict[str, bytes], edition: str) -> None:
    try:
        obj = json.loads(data)
    except (ValueError, UnicodeError) as exc:
        fail(f"Invalid manifest JSON: {exc}")
    if obj != json.loads(manifest(files, edition)):
        fail(f"Manifest does not match current {edition} source files")


def external_tree(
    source: Path, target: str, *, wheel_only: bool = False
) -> dict[str, bytes]:
    source = source.resolve(strict=True)
    if not source.is_dir():
        fail(f"Expected directory: {source}")
    out = {}
    for p in sorted(source.rglob("*")):
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            fail(f"Link is not allowed in {source}: {p}")
        if not p.is_file():
            continue
        name = p.relative_to(source).as_posix()
        if not safe_name(name) or any(
            x in FORBIDDEN_PARTS or x in FORBIDDEN_NAMES for x in name.split("/")
        ):
            fail(f"Unexpected external file: {p}")
        if wheel_only and ("/" in name or not name.lower().endswith(".whl")):
            fail(f"Wheels directory must contain only top-level .whl files: {p}")
        data = p.read_bytes()
        check_private(name, data)
        out[f"{target}/{name}"] = data
    if not out:
        fail(f"Empty external directory: {source}")
    return out


def license_files(source: Path) -> dict[str, bytes]:
    if source.is_file():
        if source.suffix.lower() not in {".txt", ".md", ".html"}:
            fail("License source file must be .txt, .md or .html")
        data = source.read_bytes()
        check_private(source.name, data)
        return {f"offline-licenses/{source.name}": data}
    return external_tree(source, "offline-licenses")


def write_zip(path: Path, files: dict[str, bytes], edition: str) -> None:
    payload = {**files, "manifest.json": manifest(files, edition)}
    with zipfile.ZipFile(
        path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True
    ) as z:
        for name, data in sorted(payload.items()):
            info = zipfile.ZipInfo(f"{PREFIX}/{name}", (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    # Validate archive names, ZIP CRC, manifest and every extracted byte.
    with tempfile.TemporaryDirectory(prefix="design-dispatch-verify-") as temp:
        dest = Path(temp)
        with zipfile.ZipFile(path) as z:
            if z.testzip() is not None:
                fail(f"ZIP CRC failed: {path}")
            expected = {f"{PREFIX}/{n}" for n in payload}
            if set(z.namelist()) != expected or len(z.namelist()) != len(expected):
                fail(f"ZIP entries differ from manifest: {path}")
            for member in z.infolist():
                if not member.filename.startswith(PREFIX + "/") or not safe_name(
                    member.filename
                ):
                    fail(f"Unsafe ZIP entry: {member.filename}")
                rel = member.filename[len(PREFIX) + 1 :]
                extracted = dest / member.filename
                extracted.parent.mkdir(parents=True, exist_ok=True)
                extracted.write_bytes(z.read(member))
                if sha(extracted.read_bytes()) != sha(payload[rel]):
                    fail(f"Extracted digest mismatch: {rel}")
        verify_manifest((dest / PREFIX / "manifest.json").read_bytes(), files, edition)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "manifest", help="Write root manifest.json from tracked worktree files"
    )
    sub.add_parser(
        "check", help="Check root manifest.json against tracked worktree files"
    )
    lite = sub.add_parser("lite", help="Build the public Lite edition only")
    lite.add_argument("--out", type=Path, required=True)
    build = sub.add_parser("build", help="Build versioned Lite and Win64-Offline ZIPs")
    build.add_argument(
        "--out", type=Path, required=True, help="New or empty release directory"
    )
    build.add_argument(
        "--runtime", type=Path, required=True, help="Trusted Windows runtime directory"
    )
    build.add_argument(
        "--wheels", type=Path, required=True, help="Trusted offline wheel directory"
    )
    build.add_argument(
        "--licenses",
        type=Path,
        required=True,
        help="Trusted offline third-party license directory",
    )
    args = ap.parse_args()
    files = tracked(ROOT)
    manifest_path = ROOT / "manifest.json"
    if args.command == "manifest":
        manifest_path.write_bytes(manifest(files, "lite"))
        print(f"Wrote {manifest_path} ({len(files)} files)")
    elif args.command == "check":
        verify_manifest(manifest_path.read_bytes(), files, "lite")
        print(f"Manifest OK: {len(files)} tracked files")
    else:
        verify_manifest(manifest_path.read_bytes(), files, "lite")
        out = args.out.resolve()
        if out == ROOT or out.is_relative_to(ROOT) or ROOT.is_relative_to(out):
            fail("Release output must be outside the source tree")
        if out.exists() and any(out.iterdir()):
            fail("Release output directory must be empty")
        if args.command == "lite":
            out.mkdir(parents=True, exist_ok=True)
            name = f"Design-Dispatch-{version()}-Lite.zip"
            write_zip(out / name, files, "lite")
            (out / "SHA256SUMS.txt").write_text(
                f"{sha((out / name).read_bytes())}  {name}\n",
                encoding="utf8",
                newline="\n",
            )
            print(f"Verified {out / name}")
            return
        runtime = external_tree(args.runtime, "runtime")
        if "runtime/python.exe" not in runtime:
            fail("Runtime must contain python.exe at its root")
        wheels = external_tree(args.wheels, "wheels", wheel_only=True)
        licenses = license_files(args.licenses)
        if not any(
            Path(n).suffix.lower() in {".txt", ".md", ".html"} for n in licenses
        ):
            fail("Offline licenses directory needs a readable notice or license file")
        out.mkdir(parents=True, exist_ok=True)
        release_version = version()
        archives = [
            (f"Design-Dispatch-{release_version}-Lite.zip", files, "lite"),
            (
                f"Design-Dispatch-{release_version}-Win64-Offline.zip",
                {**files, **runtime, **wheels, **licenses},
                "win64",
            ),
        ]
        sums = []
        for name, content, edition in archives:
            path = out / name
            write_zip(path, content, edition)
            sums.append(f"{sha(path.read_bytes())}  {name}")
            print(f"Verified {path} ({len(content)} files)")
        (out / "SHA256SUMS.txt").write_text(
            "\n".join(sums) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"Wrote {out / 'SHA256SUMS.txt'}")


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        OSError,
        subprocess.CalledProcessError,
        zipfile.BadZipFile,
    ) as exc:
        print(f"package: {exc}", file=sys.stderr)
        raise SystemExit(1)
