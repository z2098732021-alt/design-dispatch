"""Prepare a local Win64 offline ZIP from a verified Lite directory.

Authorized local use only. This tool does not grant redistribution rights for
native dependencies or replace a third-party license audit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

PREFIX = "Design-Dispatch"
HOSTS = {"www.python.org", "files.pythonhosted.org", "raw.githubusercontent.com"}
MAX_BLOB = 200_000_000
PTH = b"python313.zip\n.\npackages\n"


def fail(message: str) -> None:
    raise ValueError(message)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name(value: str) -> bool:
    return bool(
        value
        and not value.startswith("/")
        and "\\" not in value
        and re.match(r"^[^\x00-\x1f:<>|?*]+$", value)
        and all(part not in ("", ".", "..") for part in value.split("/"))
        and PurePosixPath(value).as_posix() == value
    )


def validate_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in HOSTS
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        fail(f"Non-official or unsafe URL: {url}")


class RestrictedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def load_lock(path: Path) -> dict:
    lock = json.loads(path.read_text(encoding="utf-8-sig"))
    if lock.get("lock_version") != 1 or not re.fullmatch(
        r"4\.[0-9]+", lock.get("profile", "")
    ):
        fail("Unsupported lock format or profile")
    blobs = [lock["runtime"], *lock["wheels"], *lock["supplemental_licenses"], *lock.get("extensions",[])]
    if len(lock["wheels"]) != len({entry["filename"] for entry in lock["wheels"]}):
        fail("Duplicate wheel filename")
    for entry in blobs:
        if not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]):
            fail("Invalid SHA256 in lock")
        if not safe_name(entry["filename"]) or "/" in entry["filename"]:
            fail("Unsafe cache filename")
        validate_url(entry["url"])
    if not lock["runtime"]["filename"].endswith("-embed-amd64.zip"):
        fail("Runtime must be the official Windows x64 embeddable ZIP")
    for entry in lock["wheels"]:
        if (
            not entry["filename"].endswith(".whl")
            or urllib.parse.urlparse(entry["url"]).hostname != "files.pythonhosted.org"
        ):
            fail("Wheel must come from PyPI official files host")
    for entry in lock["supplemental_licenses"]:
        if not safe_name(entry["destination"]):
            fail("Unsafe supplemental license path")
    return lock


def cache_blob(cache: Path, entry: dict, seed_dirs: list[Path], fetch: bool) -> Path:
    if cache.is_symlink():
        fail("Cache may not be a symlink")
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / entry["sha256"]
    if target.exists():
        if (
            target.is_symlink()
            or not target.is_file()
            or sha(target.read_bytes()) != entry["sha256"]
        ):
            fail(f"Corrupt cached blob: {entry['filename']}")
        return target
    for directory in seed_dirs:
        candidate = directory / entry["filename"]
        if candidate.is_symlink():
            fail(f"Seed may not be a symlink: {candidate}")
        if candidate.is_file() and sha(candidate.read_bytes()) == entry["sha256"]:
            shutil.copyfile(candidate, target)
            return target
    if not fetch:
        fail(f"Missing verified cache blob: {entry['filename']}")
    opener = urllib.request.build_opener(RestrictedRedirect())
    request = urllib.request.Request(
        entry["url"], headers={"User-Agent": "DesignDispatch-local-offline-preparer/1"}
    )
    fd, temporary = tempfile.mkstemp(prefix=".incoming-", dir=cache)
    try:
        hasher = hashlib.sha256()
        size = 0
        with (
            os.fdopen(fd, "wb") as output,
            opener.open(request, timeout=60) as response,
        ):
            validate_url(response.url)
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BLOB:
                    fail(f"Download exceeds size limit: {entry['filename']}")
                output.write(chunk)
                hasher.update(chunk)
        if hasher.hexdigest() != entry["sha256"]:
            fail(f"Download SHA256 mismatch: {entry['filename']}")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def blob_entries(lock: dict) -> list[dict]:
    return [lock["runtime"], *lock["wheels"], *lock["supplemental_licenses"], *lock.get("extensions",[])]


def read_source(source: Path) -> tuple[dict, dict[str, bytes]]:
    source = source.resolve(strict=True)
    if not source.is_dir():
        fail("Lite source must be an extracted directory")
    manifest_path = source / "manifest.json"
    if manifest_path.is_symlink():
        fail("Source manifest may not be a symlink")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if manifest.get("edition") != "lite" or not re.fullmatch(
        r"[0-9]+\.[0-9]+\.[0-9]+", manifest.get("version", "")
    ):
        fail("Source must have a Lite manifest")
    index = manifest.get("files")
    if not isinstance(index, dict) or not index:
        fail("Invalid source manifest index")
    actual = {}
    for path in source.rglob("*"):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            fail(f"Source contains link: {path}")
        if path.is_file():
            name = path.relative_to(source).as_posix()
            if not safe_name(name):
                fail(f"Unsafe source name: {name}")
            actual[name] = path
    if set(actual) != set(index) | {"manifest.json"}:
        fail("Source has missing or unexpected files")
    files = {}
    for name, expected in index.items():
        if not safe_name(name) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            fail("Invalid source manifest entry")
        data = actual[name].read_bytes()
        if sha(data) != expected:
            fail(f"Source hash mismatch: {name}")
        files[name] = data
    if (source / "VERSION").read_text(encoding="utf-8-sig").strip() != manifest[
        "version"
    ]:
        fail("VERSION differs from source manifest")
    return manifest, files


def zip_files(
    blob: Path, expected_members: dict[str, str] | None = None
) -> dict[str, bytes]:
    result = {}
    with zipfile.ZipFile(blob) as archive:
        if archive.testzip() is not None:
            fail(f"ZIP CRC failed: {blob.name}")
        for member in archive.infolist():
            if member.is_dir():
                continue
            name = member.filename
            if not safe_name(name) or name in result or member.file_size > MAX_BLOB:
                fail(f"Unsafe or duplicate ZIP member: {name}")
            # Reject symlinks represented by Unix ZIP external attributes.
            if (
                member.create_system == 3
                and ((member.external_attr >> 16) & 0o170000) == 0o120000
            ):
                fail(f"ZIP link is not allowed: {name}")
            result[name] = archive.read(member)
    if expected_members is not None:
        if set(result) != set(expected_members):
            fail("Official runtime member inventory differs from lock")
        for name, data in result.items():
            if sha(data) != expected_members[name]:
                fail(f"Official runtime member hash mismatch: {name}")
    return result


def license_member(name: str) -> bool:
    lower = name.lower()
    if ".dist-info/licenses/" in lower:
        return True
    if ".dist-info/" not in lower:
        return False
    leaf = lower.rsplit("/", 1)[-1]
    return bool(re.match(r"^(license|copying|notice|authors|third[_-]party)", leaf))


def build_payload(
    lock: dict, cache: Path, source: Path
) -> tuple[str, dict[str, bytes]]:
    base_manifest, payload = read_source(source)
    if json.loads(payload["win64-lock.json"]) != lock:
        fail("Use the lock supplied with this exact Lite source")
    if lock.get("extensions")!=json.loads(payload["design-dispatch/assets/extensions.json"]):fail("Adapter lock differs")
    for item in lock["extensions"]:
        if item["filename"] not in {"acad_sync.py","skp_sync.py","blender_sync.py"}:fail("Unknown extension")
        data=(cache/item["sha256"]).read_bytes()
        if sha(data)!=item["sha256"]:fail("Extension changed")
        payload["design-dispatch/extensions/"+item["filename"]]=data
    runtime = zip_files(cache / lock["runtime"]["sha256"], lock["runtime"]["members"])
    if (
        runtime.get("python313._pth") is None
        or runtime.get("python.exe") is None
        or runtime.get("LICENSE.txt") is None
    ):
        fail("Python runtime is incomplete")
    runtime["python313._pth"] = PTH
    for name, data in runtime.items():
        payload["runtime/" + name] = data
    payload["offline-licenses/CPython-3.13.17-LICENSE.txt"] = runtime["LICENSE.txt"]
    for wheel in lock["wheels"]:
        name = wheel["filename"]
        data = (cache / wheel["sha256"]).read_bytes()
        payload["wheels/" + name] = data
        contents = zip_files(cache / wheel["sha256"])
        for member, text in contents.items():
            if license_member(member):
                payload[f"offline-licenses/{name[:-4]}/{member}"] = text
    for item in lock["supplemental_licenses"]:
        payload["offline-licenses/" + item["destination"]] = (
            cache / item["sha256"]
        ).read_bytes()
    payload["offline-licenses/READ-ME.txt"] = (
        "For authorized local preparation only. This package does not establish redistribution rights for bundled native components.\n"
        "Review all third-party notices, especially IfcOpenShell native DLLs, before wider distribution.\n"
    ).encode("utf-8")
    return base_manifest["version"], payload


def write_release(out: Path, version: str, files: dict[str, bytes]) -> None:
    if out.exists():
        fail("Output path already exists; choose a new directory")
    out.mkdir(parents=True)
    target = out / f"Design-Dispatch-{version}-Win64-Offline.zip"
    manifest = {
        "version": version,
        "edition": "win64",
        "files": {name: sha(data) for name, data in sorted(files.items())},
    }
    package = {
        **files,
        "manifest.json": (
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8"),
    }
    with zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True
    ) as archive:
        for name, data in sorted(package.items()):
            if not safe_name(name):
                fail(f"Unsafe output path: {name}")
            info = zipfile.ZipInfo(f"{PREFIX}/{name}", (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(
                info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6
            )
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None or len(archive.namelist()) != len(package):
            fail("Built ZIP CRC or inventory mismatch")
        for name, data in package.items():
            if sha(archive.read(f"{PREFIX}/{name}")) != sha(data):
                fail(f"Built ZIP hash mismatch: {name}")
        if json.loads(archive.read(f"{PREFIX}/manifest.json")) != manifest:
            fail("Built manifest mismatch")
    sums = f"{sha(target.read_bytes())}  {target.name}\n"
    (out / "SHA256SUMS.txt").write_text(sums, encoding="utf-8", newline="\n")
    print(f"Verified {target} ({len(files)} manifest files)")
    print(sums.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for action in ("fetch", "build"):
        p = sub.add_parser(action)
        p.add_argument("--lock", type=Path, required=True)
        p.add_argument("--cache", type=Path, required=True)
        if action == "fetch":
            p.add_argument("--seed-dir", type=Path, action="append", default=[])
        else:
            p.add_argument("--source", type=Path, required=True)
            p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    lock = load_lock(args.lock)
    cache = args.cache.resolve()
    if args.command == "fetch":
        seeds = [p.resolve(strict=True) for p in args.seed_dir]
        for entry in blob_entries(lock):
            path = cache_blob(cache, entry, seeds, fetch=True)
            print(f"Verified cache: {entry['filename']} ({path.name})")
    else:
        for entry in blob_entries(lock):
            cache_blob(cache, entry, [], fetch=False)
        source = args.source.resolve(strict=True)
        out = args.out.resolve()
        if out == source or out.is_relative_to(source) or source.is_relative_to(out):
            fail("Output must be separate from Lite source")
        version, payload = build_payload(lock, cache, source)
        write_release(out, version, payload)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        KeyError,
        OSError,
        zipfile.BadZipFile,
        urllib.error.URLError,
    ) as exc:
        print(f"prepare_offline: {exc}", file=sys.stderr)
        raise SystemExit(1)
