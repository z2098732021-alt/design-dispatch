"""Triage an already measured wall change. This command never authorizes a change."""

import argparse
import json
from decimal import Decimal, ROUND_CEILING
from pathlib import Path


def number(obj, key):
    v = Decimal(str(obj[key]))
    if not v.is_finite() or v < 0:
        raise ValueError("Expected non-negative, finite " + key)
    return v


def assess(d):
    """No assumed minimum corridor, no invented column deduction, no implicit approval."""
    if d["kind"] == "annotation":
        return dict(action="correct_and_verify", questions=[], affected=d["affected"])
    if d["kind"] != "wall":
        raise ValueError("Unsupported change")
    target = number(d, "target_m2")
    inside = number(d, "inside_m2")
    deduction = (
        number(d, "deductions_m2") if d.get("deductions_m2") is not None else None
    )
    ceiling = inside - (deduction or 0)
    if ceiling < 0:
        raise ValueError("Deductions exceed measured area")
    deficit = max(Decimal(0), target - ceiling)
    net_known = d.get("complete") is True and deduction is not None
    net_required = d.get("basis") == "net"
    options, feasible = [], []
    for item in d.get("edges", []):
        length = number(item, "length_mm")
        if not length:
            raise ValueError("Empty boundary")
        move = number(item, "move_mm")
        delta = length * move / 1000000
        edge = dict(
            id=item["id"],
            shift_mm=float(move),
            delta_m2=float(delta),
            area_upper_m2=float(ceiling + delta),
            minimum_shift_mm=int(
                (deficit * 1000000 / length).to_integral_value(rounding=ROUND_CEILING)
            ),
        )
        problems = []
        if not item.get("authorized") is True or item.get("locked") is not False:
            problems.append("locked_or_unconfirmed")
        if item.get("clear_mm") is not None:
            width = number(item, "clear_mm")
            edge.update(before_mm=float(width), after_mm=float(width - move))
            if item.get("min_clear_mm") is None:
                problems.append("missing_clearance_limit")
            else:
                min_width = number(item, "min_clear_mm")
                gap = max(Decimal(0), min_width - width + move)
                edge["clearance_shortfall_mm"] = float(gap)
                if gap:
                    problems.append("clearance")
        else:
            problems.append("unmeasured_clearance")
        if item.get("checked") is not True:
            problems.append("recheck_adjacent_geometry")
        if net_required and ceiling + delta < target:
            problems.append("net_area")
        edge["problems"] = problems
        options.append(edge)
        if not problems:
            feasible.append(edge["id"])
    action = "hold"
    if not net_required:
        reason = "confirm_area_basis"
    elif not net_known:
        reason = "complete_measurements"
    elif len(feasible) != 1:
        reason = "choose_or_revise_boundary"
    else:
        reason, action = "within_checked_limits", "apply_and_reverify"
    return dict(
        action=action,
        reason=reason,
        target_m2=float(target),
        inside_m2=float(inside),
        net_m2=float(ceiling) if net_known else None,
        net_upper_m2=float(ceiling),
        minimum_deficit_m2=float(deficit),
        edges=options,
        affected=d["affected"],
        unchanged=d.get("unchanged", []),
        selected=feasible[0] if action == "apply_and_reverify" else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    report = assess(
        json.loads(parser.parse_args().file.read_text(encoding="utf-8-sig"))
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
