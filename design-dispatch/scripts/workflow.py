"""Single project controller. Records decisions and returns cards, never edits design files."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from contextlib import nullcontext

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_policy import (
    SIGNIFICANT,
    WAIT,
    blocked,
    can_accept,
    check_home,
    clearance,
    contract,
    current_review,
    drift,
    guard,
    invalidate,
    matches,
    pending,
    rebase,
    require,
    snapshot,
    stamp,
    waiting_for,
)

ROLES = dict(
    brief="作业总控",
    research="场地调研师",
    base="CAD施工图师",
    design="空间主创",
    model="三维建模师",
    cad="CAD施工图师",
    cost="造价计价师",
    deck="展板汇报师",
    qa="作业质检官",
    release="作业总控",
)
DEPS = dict(
    brief="",
    research="brief",
    base="brief",
    design="brief research base",
    model="design",
    cad="design",
    cost="base model cad",
    deck="research design model cad cost",
    qa="*",
    release="qa",
)
LOCKS = dict(model="SketchUp", cad="AutoCAD", cost="THS", deck="OfficeCLI")
ROUTES = {
    "full-studio": "research base design model cad cost deck",
    "cad-detailing": "base design cad",
    "cost-estimation": "base cost",
    "research-deck": "research design deck",
    "model-only": "base design model",
    "presentation": "deck",
    "review": "",
}
CONTROLLER = {"brief", "design", "release"}


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument(
        "action",
        choices=(
            "init show batch start accept return ask resolve verify record recheck "
            "propose agree preview approve reject trial relocate local-check"
        ).split(),
    )
    p.add_argument("task", nargs="?")
    p.add_argument("--route", choices=ROUTES, default="full-studio")
    p.add_argument("--only", help="comma separated production tasks")
    p.add_argument("--note", default="")
    p.add_argument("--recommend")
    p.add_argument("--impact")
    p.add_argument("--source", choices=["user", "evidence", "obsolete"])
    p.add_argument("--issue", help="project-scoped conflict key, e.g. wall-P-access")
    p.add_argument("--kind", choices=(*SIGNIFICANT, "routine"), default="constraint")
    p.add_argument("--evidence", action="append", default=[])
    p.add_argument("--strict", action="store_true")
    p.add_argument("--rev", type=int)
    p.add_argument("--id", type=int)
    p.add_argument("--slots", type=int, default=1)
    p.add_argument(
        "--reserve", default="", help="Comma-separated jobs retained by controller"
    )
    p.add_argument("--input", action="append", default=[])
    p.add_argument("--stops", help="comma separated task ids, or none")
    p.add_argument("--wait", choices=WAIT)
    return p.parse_args()


def agreement(s, a, proposed=False):
    prior = contract(s)
    if a.stops is None:
        stops = list(prior["stops"])
    else:
        stops = [] if a.stops == "none" else a.stops.split(",")
    require(
        len(stops) == len(set(stops)) and set(stops) <= set(s["tasks"]) - {"release"},
        "审阅节点不在本路线或重复",
    )
    require(
        all(
            s["tasks"][k]["status"] != "accepted"
            for k in set(stops) - set(prior["stops"])
        ),
        "新增停点已验收，请先退回",
    )
    require(not pending(s), "请先处理正在审阅的预览")
    require(proposed or a.source == "user", "约定需用户明确同意")
    require(
        not proposed or prior["status"] != "confirmed", "请沿用已确认约定，变更用 agree"
    )
    require(a.wait or prior["status"] != "legacy", "请指定等待策略 --wait")
    if not proposed and prior["status"] == "proposed":
        require(a.id == prior["id"], "请匹配提案编号 --id")
    item = dict(
        id=prior.get("id", 0) + 1,
        status="proposed" if proposed else "confirmed",
        stops=stops,
        wait=a.wait or prior["wait"],
        note=a.note,
        at=stamp(),
    )
    s["agreement"] = item
    s["history"].append(dict(agreement=item))


def initial(a):
    chosen = set(a.only.split(",") if a.only else ROUTES[a.route].split())
    require(chosen <= set(ROLES) - {"brief", "qa", "release"}, "未知或保留岗位")
    chosen.update(["brief", "qa", "release"])
    tasks = {}
    for k in ROLES:
        if k not in chosen:
            continue
        needs = (
            list(tasks)
            if DEPS[k] == "*"
            else [x for x in DEPS[k].split() if x in chosen]
        )
        tasks[k] = dict(
            role=ROLES[k],
            needs=needs or ([] if k == "brief" else ["brief"]),
            lock=LOCKS.get(k),
            status="pending",
            revision=0,
        )
    s = dict(
        scope=a.note,
        tasks=tasks,
        history=[],
        strict=a.strict,
        created=stamp(),
        decisions=[],
        reviews=[],
        workflow_id=uuid.uuid4().hex,
        workspace=str(a.file.parent.parent),
    )
    if a.stops is not None or a.wait:
        agreement(s, a, proposed=a.source != "user")
    return s


def ready(s, k):
    tasks = s["tasks"]
    t = tasks[k]
    return (
        not s.get("local_recheck")
        and not blocked(s, k)
        and t["status"] == "pending"
        and all(tasks[i]["status"] == "accepted" for i in t["needs"])
        and not any(
            t["lock"] and v["lock"] == t["lock"] and v["status"] == "running"
            for v in tasks.values()
        )
    )


def question(s):
    return next((q for q in s["decisions"] if q["status"] == "open"), None)


def decide(s, a, t):
    k = a.task
    decisions = s["decisions"]
    q = question(s)
    if a.action == "record":
        require(
            a.source in ("user", "evidence")
            and not blocked(s, k)
            and t["status"] != "accepted",
            "记录已定事项须给出处，已验收项变更先退回，有问题先 resolve",
        )
        decisions.append(
            dict(
                id=len(decisions) + 1,
                task=k,
                revision=t["revision"],
                source=a.source,
                status="resolved",
                answer=a.note,
            )
        )
    elif a.action == "recheck":
        d = next(
            (
                d
                for d in decisions
                if d["task"] == k and d["id"] == a.id and d.get("recheck")
            ),
            None,
        )
        require(d and a.source, "需匹配待复核决定编号和出处")
        d.update(
            recheck=False,
            review=a.note,
            reviewSource=a.source,
            reviewRevision=t["revision"],
        )
        if a.source == "obsolete":
            d["status"] = "obsolete"
    elif a.action == "ask":
        require(a.kind != "routine", "常规修正直接执行并复验，勿向用户提问")
        if a.issue and q and q.get("issue") == a.issue and q["task"] == k:
            q.setdefault("reports", []).append(a.note)
            return
        require(not q, "先解决已提出的问题")
        require(t["status"] != "accepted", "已验收，先退回受影响的任务")
        require(
            (a.recommend or "").strip() and (a.impact or "").strip(),
            "须给出推荐理由和影响",
        )
        decisions.append(
            dict(
                id=len(decisions) + 1,
                task=k,
                revision=t["revision"],
                status="open",
                issue=a.issue,
                kind=a.kind,
                question=a.note,
                recommendation=a.recommend,
                impact=a.impact,
            )
        )
    else:
        require(q and q["task"] == k and a.source, "核对待答任务并提供 --source")
        if s.get("strict") or a.id is not None:
            require(a.id == q["id"], "答复需匹配 --id")
        if q.get("kind") in ("permission", "review"):
            require(a.source == "user", "授权或审阅需用户明确答复")
        q.update(
            status="obsolete" if a.source == "obsolete" else "resolved",
            source=a.source,
            answer=a.note,
        )


def evidence(a):
    root = a.file.parent.parent
    paths = [Path(v).resolve(strict=True) for v in a.evidence]
    require(
        all(
            v != a.file and not v.is_relative_to(root / ".workflow" / "trials")
            for v in paths
        ),
        "状态表和试做件不可作为正式证据",
    )
    for path in paths:
        if a.rev is not None and path.is_relative_to(root / "work"):
            folder = path.relative_to(root / "work").parts[0]
            if folder.startswith(f"{a.task}-r"):
                require(folder == f"{a.task}-r{a.rev}", "不可接收已退回派单的产物")
    return [snapshot(v, root) for v in paths]


def review(s, a, t):
    k = a.task
    require(
        k in contract(s)["stops"] and contract(s)["status"] == "confirmed",
        "未约定此停点",
    )
    require(
        t["status"] == "running" and a.rev == t["revision"],
        "请确认执行中的任务和当前 --rev",
    )
    previous = current_review(s, k)
    if a.action == "preview":
        require(
            not blocked(s, k) and not previous and a.evidence,
            "先处理待审事项并提供预览证据",
        )
        s["reviews"].append(
            dict(
                id=len(s["reviews"]) + 1,
                task=k,
                revision=a.rev,
                preview=evidence(a),
                at=stamp(),
                note=a.note,
                status="waiting",
                agreement=contract(s)["id"],
            )
        )
    else:
        require(
            previous and previous["status"] == "waiting" and previous["id"] == a.id,
            "回复需匹配当前预览 --id",
        )
        require(a.source == "user", "审阅须有用户明确回复")
        if a.action == "approve":
            require(
                all(matches(i) for i in previous["preview"]), "预览已改变，退回并重提"
            )
        previous.update(
            feedback=a.note,
            answered=stamp(),
            status="approved" if a.action == "approve" else "rejected",
        )
        if a.action == "reject":
            invalidate(s, [k])


def act(s, a):
    k = a.task
    require(a.note.strip(), "须指定非空 --note")
    if a.action in ("propose", "agree"):
        agreement(s, a, proposed=a.action == "propose")
        return None
    if a.action == "relocate":
        suspect = rebase(s, a.file.parent.parent)
        s["history"].append(
            dict(action=a.action, at=stamp(), note=a.note, suspect=suspect)
        )
        return None
    if a.action == "local-check":
        require(
            s.get("local_recheck") and a.source in ("user", "evidence"),
            "须复核本机授权及工具并记录出处",
        )
        s.pop("local_recheck")
        s["history"].append(
            dict(action=a.action, at=stamp(), note=a.note, source=a.source)
        )
        return None
    require(k in s["tasks"], "请指定路线内任务")
    t = s["tasks"][k]
    if a.rev is not None:
        require(a.rev == t["revision"], "过期修订号")
    if a.action in ("ask", "resolve", "record", "recheck"):
        decide(s, a, t)
    elif a.action in ("preview", "approve", "reject"):
        review(s, a, t)
    elif a.action == "trial":
        require(
            contract(s)["status"] == "confirmed"
            and contract(s)["wait"] == "trial"
            and waiting_for(s)
            and k not in ("qa", "release")
            and not s.get("local_recheck"),
            "未约定在等待时试做",
        )
        output = a.file.parent / "trials" / (k + "-" + uuid.uuid4().hex)
        output.mkdir(parents=True)
        s["history"].append(
            dict(action="trial", at=stamp(), task=k, note=a.note, output=str(output))
        )
        return dict(
            output=str(output),
            official=False,
            rule="只读输入，低成本试做。禁止直接验收或提交。",
        )
    elif a.action == "start":
        require(ready(s, k), "依赖、等待约定或占用状态不允许派单")
        require(not drift(s), "证据已变化，先核对再退回")
        t["status"] = "running"
    elif a.action == "accept":
        require(t["status"] == "running", "任务未在执行")
        can_accept(s, k)
        if s.get("strict") or t["revision"] or k in contract(s)["stops"]:
            require(
                a.rev == t["revision"] and a.evidence,
                "需匹配 --rev 并提供复验证据 --evidence",
            )
        require(not drift(s), "已验收文件或审阅预览变更，请先回查")
        if k in ("qa", "release"):
            clearance(s, accepting=k)
        t["evidence"] = evidence(a)
        t["status"] = "accepted"
    elif a.action == "return":
        require(t["status"] != "pending", "尚未开始")
        invalidate(s, [k])
    s["history"].append(
        dict(
            at=stamp(),
            decision_id=a.id,
            action=a.action,
            task=k,
            revision=t["revision"],
            note=a.note,
            evidence=t.get("evidence", []),
        )
    )
    return None


def batch(s, a):
    require(0 <= a.slots <= 8 and a.note.strip(), "指定 --slots 0..8 和 --note")
    skip = set(a.reserve.split(",")) if a.reserve else set()
    require(skip <= set(ROLES), "未知的保留岗位")
    require(not drift(s), "已验收证据改变，请先核对并退回")
    remaining = max(
        0,
        a.slots
        - sum(
            t["status"] == "running" and k not in CONTROLLER
            for k, t in s["tasks"].items()
        ),
    )
    cards = []
    for k, t in s["tasks"].items():
        if k in skip | CONTROLLER or not ready(s, k) or not remaining:
            continue
        if k == "qa":
            require(a.input, "QA 需显式指定任务书和候选成品 --input")
        output = a.file.parent.parent / "work" / (k + "-r" + str(t["revision"]))
        require(not output.exists(), "请核对既有工作 " + str(output))
        t["status"] = "running"
        with tempfile.TemporaryDirectory(dir=a.file.parent) as tmp:
            pre = Path(tmp) / "state.json"
            pre.write_text(json.dumps(s), encoding="utf8")
            args = [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                Path(__file__).with_name("briefing.py"),
                pre,
                k,
                "--goal",
                a.note,
                "--output",
                output,
                "--limit",
                "仅本岗位目录，其他文件只读。独占接口 " + str(t["lock"] or "无"),
            ]
            for source in a.input:
                args.extend(["--input", source])
            result = subprocess.run(args, capture_output=True, encoding="utf8")
            require(result.returncode == 0, result.stderr)
        cards.append(
            dict(
                task=k,
                role=t["role"],
                revision=t["revision"],
                lock=t["lock"],
                output=str(output),
                prompt=result.stdout,
            )
        )
        s["history"].append(
            dict(
                at=stamp(),
                action="reserve",
                task=k,
                revision=t["revision"],
                note=a.note,
                output=str(output),
            )
        )
        remaining -= 1
    return cards


def save(path, state, new):
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf8", delete=False
    ) as fp:
        tmp = Path(fp.name)
        json.dump(state, fp, ensure_ascii=False, indent=2, allow_nan=False)
    try:
        if new:
            require(not path.exists(), "已有状态，请用 show")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    a = arguments()
    a.file = a.file.resolve()
    init = a.action == "init"
    write = a.action not in ("show", "verify")
    if init:
        a.file.parent.mkdir(parents=True, exist_ok=True)
    with guard(a.file) if write else nullcontext():
        if init:
            require(not a.file.exists(), "已有记录，请用 show 续作")
            s = initial(a)
        else:
            s = json.loads(a.file.read_text(encoding="utf-8-sig"))
            s.setdefault("decisions", [])
            s.setdefault("reviews", [])
        moved = bool(
            s.get("workspace") and Path(s["workspace"]) != a.file.parent.parent
        )
        if a.action == "verify":
            changed = [] if moved else drift(s)
            untracked = [
                k
                for k, t in s["tasks"].items()
                if t["status"] == "accepted" and not t.get("evidence")
            ]
            print(
                json.dumps(
                    dict(changed=changed, untracked=untracked, relocate=moved),
                    ensure_ascii=False,
                )
            )
            return 1 if changed or moved else 0
        if write and a.action != "relocate":
            check_home(s, a.file)
        cards, trial = [], None
        if a.action == "batch":
            cards = batch(s, a)
        elif write and not init:
            trial = act(s, a)
        if write:
            save(a.file, s, init)
        view = dict(
            assignments=cards,
            trial=trial,
            waiting=question(s),
            waiting_reviews=pending(s),
            relocate=moved and a.action != "relocate",
            recheck=[d["id"] for d in s["decisions"] if d.get("recheck")],
            ready=[] if moved else [k for k in s["tasks"] if ready(s, k)],
            running=[k for k, t in s["tasks"].items() if t["status"] == "running"],
            complete=not moved
            and not s.get("local_recheck")
            and s["tasks"]["release"]["status"] == "accepted",
            **s,
        )
        print(json.dumps(view, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit("BLOCKED " + str(exc))
