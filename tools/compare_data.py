"""Evidence-backed, read-only project summary for compare_project.py."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path


_PROJECT_CODE = Path(__file__).resolve().parents[1] / "design-dispatch" / "scripts" / "preview_check.py"
_SPEC = importlib.util.spec_from_file_location("design_dispatch_preview_check", _PROJECT_CODE)
_PREVIEW = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_PREVIEW)
verify_preview = _PREVIEW.verify_preview


FILES = (
    "input.json", "receipt.json", "architecture/checks.json", "interiors/layouts.json",
    "studio/materials.json", "technical/revision.json", "technical/readback.json",
    "authoring/plan.dxf", "authoring/geometry.json", "qa.json",
    "release/summary.json", "release/presentation.pptx", "release/blender-readback.json",
)


def project_path(root: Path, relative: str) -> Path:
    """Return an in-project target, including when the input contains a symlink."""
    if not isinstance(relative, str) or not relative or any(c in relative for c in ("\\", ":", "\0")):
        raise ValueError(f"无效项目路径：{relative!r}")
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(f"越界项目路径：{relative}")
    result = (root / candidate).resolve()
    if result != root and root not in result.parents:
        raise ValueError(f"越界项目路径：{relative}")
    return result


def read_json(root: Path, relative: str) -> dict | None:
    path = project_path(root, relative)
    if not path.is_file():
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON 顶层必须是对象：{relative}")
    return value


def file_state(root: Path, relative: str, revision: str,
               expected_sha256: str | None = None, required: bool = False) -> dict:
    result = {"path": relative, "present": False, "revision": None,
              "revision_matches": None, "sha256": None, "state": "未提供（可选）",
              "required": required, "receipt_matches": None}
    try:
        path = project_path(root, relative)
    except ValueError:
        result["state"] = "路径越界或无效"
        return result
    if not path.is_file():
        result["state"] = "缺失（应提供）" if required else "未提供（可选）"
        return result
    data = path.read_bytes()
    result["present"] = True
    result["sha256"] = hashlib.sha256(data).hexdigest()
    if path.suffix.lower() == ".json":
        try:
            value = json.loads(data)
            if isinstance(value, dict):
                result["revision"] = value.get("revision")
        except (UnicodeDecodeError, json.JSONDecodeError):
            result["state"] = "JSON 无法解析"
            return result
    if result["revision"] is not None:
        embedded = result["revision"]
        result["revision_matches"] = (embedded == revision or
                                      isinstance(embedded, int) and revision == f"R{embedded}")
    if expected_sha256 is not None:
        result["receipt_matches"] = result["sha256"] == expected_sha256
    result["state"] = ("摘要与 receipt 不符" if result["receipt_matches"] is False else
                       "版次不符" if result["revision_matches"] is False else
                       "摘要已核对，版次一致" if result["receipt_matches"] and result["revision_matches"] else
                       "摘要已核对，未内嵌版次" if result["receipt_matches"] else
                       "版次一致，摘要未核对" if result["revision_matches"] else
                       "存在，未内嵌版次或摘要")
    return result


def bounding_box(source: dict) -> list[float]:
    points = [point for space in source.get("spaces", []) for point in space.get("polygon", [])]
    points.extend(point for point in source.get("shell", []))
    if not points or any(len(point) != 2 for point in points):
        raise ValueError("项目缺少有效空间边界")
    xs, ys = [float(p[0]) for p in points], [float(p[1]) for p in points]
    if max(xs) <= min(xs) or max(ys) <= min(ys):
        raise ValueError("项目空间边界为空")
    return [min(xs), min(ys), max(xs), max(ys)]


def _revision_change(revision_record: dict | None, current: str, trusted: bool) -> str:
    if not revision_record:
        return "当前目录没有技术修订对照记录，变化量未知"
    if not trusted:
        return "技术修订对照缺少有效 receipt 摘要，变化量未核实"
    now, prior, changes = (revision_record.get(key) or {} for key in ("current", "previous", "changes"))
    if now.get("revision") == current and not prior:
        return "本次记录没有上一个修订版本可供比较"
    if now.get("revision") != current or not prior.get("revision"):
        return "技术修订对照的版次不匹配，变化量未核实"
    parts = [f'{prior["revision"]} → {current}']
    walls = changes.get("walls") or []
    if walls:
        parts.append("变动墙体 " + "、".join(str(w) for w in walls))
    rooms = changes.get("net_m2") or {}
    if rooms:
        parts.append("房间净面积 " + "，".join(f'{key} {value:+g} ㎡' for key, value in rooms.items()))
    total = changes.get("total")
    if total is not None:
        parts.append(f'估算变化 {total:+g} {now.get("currency") or ""}'.strip())
    return " · ".join(parts)


def summarize(root: Path) -> dict:
    root = root.resolve(strict=True)
    source = read_json(root, "input.json")
    layouts = read_json(root, "interiors/layouts.json")
    if not source or not layouts:
        raise ValueError("项目需要 input.json 和 interiors/layouts.json")
    revision = str(source.get("revision") or "未知")
    selected = layouts.get("selected_variant_id")
    variants = layouts.get("variants") or []
    if not variants:
        raise ValueError("项目没有可对照的布局候选")
    receipt = read_json(root, "receipt.json")
    receipt_files = (receipt or {}).get("files") or {}
    if not isinstance(receipt_files, dict):
        raise ValueError("receipt.json 的 files 必须是对象")
    checks = read_json(root, "architecture/checks.json") or {}
    qa = read_json(root, "qa.json") or {}
    revision_record = read_json(root, "technical/revision.json")
    file_names = list(dict.fromkeys((*FILES, *(f'interiors/variant-{i}.svg' for i in range(1, len(variants)+1)), *receipt_files)))
    required = {"input.json", "interiors/layouts.json", *(f'interiors/variant-{i}.svg' for i in range(1, len(variants)+1)), *receipt_files}
    files = [file_state(root, name, revision, receipt_files.get(name), name in required) for name in file_names]
    file_map = {item["path"]: item for item in files}
    blockers = []
    if not selected:
        blockers.append("缺少程序选案记录")
    elif selected not in {variant.get("id") for variant in variants}:
        blockers.append(f"布局输出选中的候选 {selected} 不在当前候选表内")
    if qa.get("status") and qa["status"] != "ok":
        blockers.append(f'项目检查状态为 {qa["status"]}，请核对 qa.json')
    for decision in source.get("decisions", []):
        if decision.get("status") in ("pending", "open"):
            blockers.append("待确认事项 " + str(decision.get("text") or decision.get("id") or "详见 input.json"))
    if receipt is None:
        blockers.append("缺少 receipt.json，项目文件摘要无法复核")
    elif receipt.get("revision") != revision:
        blockers.append(f'收据版次 {receipt.get("revision") or "未知"} 与输入 {revision} 不同')
    elif not receipt_files:
        blockers.append("receipt.json 缺少文件摘要")
    for item in files:
        if item["required"] and not item["present"]:
            blockers.append(f'{item["path"]}：{item["state"]}')
        elif item["receipt_matches"] is False or item["revision_matches"] is False or item["state"] in ("路径越界或无效", "JSON 无法解析"):
            blockers.append(f'{item["path"]}：{item["state"]}')
    variation = []
    for index, variant in enumerate(variants, 1):
        relative = f"interiors/variant-{index}.svg"
        preview = file_map[relative]
        if preview["present"]:
            try:
                verify_preview(project_path(root, relative), source, variant)
                preview["state"] += "；图面与当前方案一致"
            except ValueError as exc:
                preview["state"] = "预览过期或内容错误"
                preview["preview_error"] = str(exc)
                detail = str(exc).removeprefix(Path(relative).name)
                detail = re.sub(r"room (\S+) ([XY]): expected (\S+) mm, got (\S+) mm",
                                r"房间 \1 的 \2 坐标应为 \3 mm，图上为 \4 mm", detail)
                blockers.append(f"{relative} {detail}")
        reviews = variant.get("space_reviews") or []
        office_id = next((space.get("id") for space in source.get("spaces", [])
                          if space.get("use") == "office"), None)
        office = next((r for r in reviews if r.get("space_id") == office_id), {})
        variation.append({
            "id": variant.get("id"), "score": variant.get("score"),
            "status": variant.get("status"), "strategies": variant.get("strategies", {}),
            "placed_seats": variant.get("metrics", {}).get("placed_seats"),
            "requested_seats": variant.get("metrics", {}).get("requested_seats"),
            "fixture_count": variant.get("metrics", {}).get("fixture_count"),
            "office_chair_edge_min_mm": office.get("chair_edge_min_mm"),
            "office_central_aisle_mm": office.get("central_aisle_mm"),
            "office_reachable_fraction": (office.get("path") or {}).get("reachable_fraction"),
            "selected_by_output": variant.get("id") == selected,
            "issues": variant.get("issues", []), "fixtures": variant.get("fixtures", []),
            "paths": variant.get("paths", {}), "space_reviews": reviews,
            "preview_path": relative, "preview_state": preview["state"],
        })
    revision_file = file_map["technical/revision.json"]
    revision_trusted = bool(revision_file["present"] and receipt and revision_file["receipt_matches"] is True)
    if receipt and receipt.get("revision_report") and not revision_file["present"]:
        blockers.append("receipt 声明存在技术修订对照，但 technical/revision.json 缺失")
    change_text = _revision_change(revision_record, revision, revision_trusted)
    missing = [item["path"] for item in files if not item["present"]]
    mismatch = [item["path"] for item in files if item["revision_matches"] is False or item["receipt_matches"] is False]
    return {
        "project": source.get("project", "未知"), "source_directory": str(root),
        "revision": revision, "layout_revision": layouts.get("revision"),
        "qa_revision": qa.get("revision"), "qa_status": qa.get("status", "未知"),
        "selected_variant_id": selected,
        "selection_basis": "程序输出选中" if selected else "未知",
        "human_selection": "未知", "human_selection_reason": "未知",
        "release_ready": "未知", "drawing_readback": "未知",
        "bbox_mm": bounding_box(source), "spaces": source.get("spaces", []),
        "walls": source.get("walls", []), "openings": source.get("openings", []),
        "columns": source.get("columns", []), "shell": source.get("shell", []),
        "variants": variation, "requirements": checks.get("requirements") or [],
        "architecture_issues": checks.get("issues") or [], "qa_issues": qa.get("issues", []),
        "missing_files": missing, "revision_mismatches": mismatch,
        "files": files, "blockers": blockers, "revision_change": change_text,
        "revision_report": revision_record if revision_trusted else None,
        "artifacts": {
            "dxf": file_map["authoring/plan.dxf"]["present"],
            "pdf": any(root.rglob("*.pdf")),
            "pptx": file_map["release/presentation.pptx"]["present"],
        },
    }
