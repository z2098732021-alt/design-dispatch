"""Install only the selected, pinned software adapter outside the skill. Never installs a host."""

from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, re, shutil, sys, tempfile, urllib.request
from pathlib import Path
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
NAMES = {"dwg": "acad_sync.py", "skp": "skp_sync.py", "blend": "blender_sync.py"}
HOSTS = {
    "dwg": ("DD_ACCORE", "accoreconsole.exe"),
    "skp": ("DD_SKETCHUP_API", "SketchUpAPI.dll"),
    "blend": ("DD_BLENDER", "blender"),
}


def records():
    items = json.loads((ROOT / "assets/extensions.json").read_bytes())
    if len(items) != len(NAMES) or {i["format"]: i["filename"] for i in items} != NAMES:
        raise ValueError("Invalid extension list")
    for r in items:
        if not re.fullmatch(r"[a-f0-9]{64}", r["sha256"]) or not re.fullmatch(
            r"https://raw\.githubusercontent\.com/z2098732021-alt/design-dispatch/v\d+\.\d+\.\d+/professional/"
            + re.escape(r["filename"]),
            r["url"],
        ):
            raise ValueError("Invalid extension record")
    return {i["format"]: i for i in items}


def checked(data, r):
    if hashlib.sha256(data).hexdigest() != r["sha256"]:
        raise ValueError("Adapter hash mismatch: " + r["filename"])
    return data


def adapter(fmt, cache=None, online=False):
    record = records()[fmt]
    name = record["filename"]
    dirs = [ROOT / "extensions", ROOT.parent / "professional"]
    if cache is not None:
        dirs.append(Path(cache) / record["sha256"])
    for folder in dirs:
        path = folder / name
        if path.exists():
            if path.is_symlink() or not path.is_file():
                raise ValueError("Unexpected link in adapter")
            checked(path.read_bytes(), record)
            return path.resolve()
    if not online or cache is None:
        raise FileNotFoundError(
            f"{fmt}: enable adapter in a separate cache with --online"
        )
    with urllib.request.urlopen(record["url"], timeout=45) as response:
        if response.url != record["url"]:
            raise ValueError("Unexpected adapter redirect")
        data = checked(response.read(1_000_001), record)
    dest = Path(cache) / record["sha256"] / name
    if dest.resolve().is_relative_to(ROOT):
        raise ValueError("Keep adapter cache outside skill")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as f:
        f.write(data)
    return dest.resolve()


def host(fmt):
    variable, exe = HOSTS[fmt]
    path = os.environ.get(variable) or shutil.which(exe)
    if not path and os.name == "nt":
        root = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        pattern = {
            "dwg": "Autodesk/AutoCAD */accoreconsole.exe",
            "skp": "SketchUp/SketchUp */SketchUp/SketchUpAPI.dll",
            "blend": "Blender Foundation/Blender */blender.exe",
        }[fmt]
        path = next(iter(sorted(root.glob(pattern), reverse=True)), None)
    if not path or not Path(path).is_file():
        raise FileNotFoundError(
            f"{fmt}: host not found, set {variable} to an authorized installation"
        )
    return Path(path).resolve(strict=True)


@contextmanager
def session(fmt, cache=None, binary=None):
    """One active writer per adapter per account, OS-released even after a process exit."""
    from review_policy import guard

    binary = Path(binary).resolve(strict=True) if binary else host(fmt)
    module_path = adapter(fmt, cache)
    with guard(Path(tempfile.gettempdir()) / ("design-dispatch-" + fmt + ".session")):
        if fmt == "blend":
            yield binary, module_path
        else:
            spec = importlib.util.spec_from_file_location("dd_" + fmt, module_path)
            module = importlib.util.module_from_spec(spec)
            data = checked(module_path.read_bytes(), records()[fmt])
            exec(compile(data, str(module_path), "exec"), module.__dict__)
            yield binary, module


def inventory(cache=None):
    result = {}
    for fmt in NAMES:
        status = {
            "connected": False,
            "verified": False,
            "discovered": False,
            "adapter_ready": False,
        }
        try:
            status["binary"] = str(host(fmt))
            status["discovered"] = True
        except OSError as exc:
            status["missing_host"] = str(exc)
        try:
            status["adapter"] = str(adapter(fmt, cache))
            status["adapter_ready"] = True
        except (ValueError, OSError) as exc:
            status["missing_adapter"] = str(exc)
        result[fmt] = status
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list", *NAMES])
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--online", action="store_true")
    a = parser.parse_args()
    try:
        if a.action == "list":
            print(json.dumps(inventory(a.cache), ensure_ascii=False, indent=2))
        else:
            print(adapter(a.action, a.cache, a.online))
    except (OSError, ValueError) as e:
        sys.exit("BLOCKED " + str(e))
