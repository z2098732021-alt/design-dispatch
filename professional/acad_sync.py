"""AutoCAD 2026 Core Console bridge for isolated DXF/DWG exchange.

Only fixed, locally generated .scr commands run. Source drawings are opened
without saving back to the source path; outputs must be new paths.
"""

from __future__ import annotations

import argparse
import os
import importlib
import importlib.util
import json
import subprocess
import tempfile
from pathlib import Path

ACCORE = Path(
    os.environ.get("DD_ACCORE")
    or r"C:\Program Files\Autodesk\AutoCAD 2026\accoreconsole.exe"
)


def _safe_path(value, suffix=None, must_exist=False):
    path = Path(value).resolve()
    if suffix and path.suffix.lower() != suffix:
        raise ValueError(f"expected {suffix} path: {path}")
    if any(c in str(path) for c in ('"', "\r", "\n")):
        raise ValueError("path contains a character unsafe for AutoCAD scripts")
    try:
        str(path).encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError(
            "non-ASCII paths are not validated with this Core Console script interface"
        ) from exc
    if must_exist and (not path.is_file() or path.stat().st_size == 0):
        raise FileNotFoundError(path)
    return path


def _console(source, target, kind, *, executable=ACCORE, timeout=60):
    exe = Path(executable).resolve()
    if not exe.is_file():
        raise FileNotFoundError(exe)
    source = _safe_path(source, ".dxf" if kind == "dwg" else ".dwg", True)
    target = _safe_path(target, ".dwg" if kind == "dwg" else ".dxf")
    if target.exists():
        raise FileExistsError(f"refusing to overwrite {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if kind == "dwg":
        lines = ["_FILEDIA", "0", "_CMDDIA", "0", "_.SAVEAS", "2018", f'"{target}"']
    else:
        lines = ["_FILEDIA", "0", "_CMDDIA", "0", "_.DXFOUT", f'"{target}"', "16"]
    # The script is generated from fixed commands and a validated path only.
    with tempfile.TemporaryDirectory(prefix="dd_acad_", dir=target.parent) as scratch:
        script = Path(scratch) / "convert.scr"
        script.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
        process = subprocess.run(
            [str(exe), "/i", str(source), "/s", str(script), "/l", "en-US"],
            cwd=scratch,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        log = process.stdout.decode("utf-16le", errors="replace")
        if (
            process.returncode != 0
            or not target.is_file()
            or target.stat().st_size == 0
        ):
            raise RuntimeError(
                f"Core Console conversion failed (exit {process.returncode}, target_exists={target.exists()}): {log[-1200:]}"
            )
    return {
        "source": str(source),
        "output": str(target),
        "bytes": target.stat().st_size,
        "core_console_exit": process.returncode,
    }


def dxf_to_dwg(source_dxf, output_dwg, *, executable=ACCORE, timeout=60):
    """Create a new 2018 DWG from DXF; never overwrite either file."""
    return _console(
        source_dxf, output_dwg, "dwg", executable=executable, timeout=timeout
    )


def dwg_to_dxf(source_dwg, output_dxf, *, executable=ACCORE, timeout=60):
    """Open a DWG in an isolated Core Console and export a new 2018 DXF."""
    return _console(
        source_dwg, output_dxf, "dxf", executable=executable, timeout=timeout
    )


def _dxf_module(path=None):
    if path is None:
        return importlib.import_module("dxf_io")
    spec = importlib.util.spec_from_file_location(
        "dd_dxf_io", _safe_path(path, ".py", True)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def reopen_dwg(
    source_dwg, new_dxf, *, dxf_io_path=None, doc=None, executable=ACCORE, timeout=60
):
    """Export a DWG to new DXF, then decode native entities and optionally verify doc."""
    conversion = dwg_to_dxf(source_dwg, new_dxf, executable=executable, timeout=timeout)
    dxf_io = _dxf_module(dxf_io_path)
    decoded = dxf_io.read_dxf(new_dxf)
    if doc is not None:
        dxf_io.verify_dxf(doc, new_dxf)
    conversion["decoded"] = decoded
    return conversion


def main(argv=None):
    parser = argparse.ArgumentParser(description="Core Console DXF/DWG bridge")
    parser.add_argument("command", choices=("to-dwg", "to-dxf", "reopen"))
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("--dxf-io", help="path to scripts/dxf_io.py for reopen")
    parser.add_argument("--doc-json", help="source JSON for strict verify_dxf")
    parser.add_argument("--report-json")
    args = parser.parse_args(argv)
    try:
        if args.command == "to-dwg":
            result = dxf_to_dwg(args.source, args.output)
        elif args.command == "to-dxf":
            result = dwg_to_dxf(args.source, args.output)
        else:
            doc = (
                json.loads(Path(args.doc_json).read_text(encoding="utf-8-sig"))
                if args.doc_json
                else None
            )
            result = reopen_dwg(
                args.source, args.output, dxf_io_path=args.dxf_io, doc=doc
            )
        result["status"] = "ok"
        code = 0
    except Exception as exc:
        result = {"status": "error", "error": str(exc)}
        code = 1
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report_json:
        with Path(args.report_json).open("x", encoding="utf8") as f:
            f.write(encoded + "\n")
    else:
        print(encoded)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
