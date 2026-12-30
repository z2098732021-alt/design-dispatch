"""Project review agreement, evidence and dependency guards shared by all entry points."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

WAIT = ("pause", "independent", "trial")
SIGNIFICANT = ("direction", "constraint", "scope", "permission", "risk", "review")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def guard(path):
    """Short advisory lock. Never hold this during an external application run."""
    path = Path(path)
    with path.with_suffix(path.suffix + ".lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("其他总控正在写入，请稍后重读") from exc
        yield


def snapshot(path, root=None):
    path = Path(path).resolve(strict=True)
    before = path.stat()
    require(path.is_file() and before.st_size, "证据须为非空文件 " + str(path))
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    after = path.stat()
    require(
        (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
        "取证时文件已变更",
    )
    item = dict(path=str(path), size=before.st_size, sha256=digest)
    if root and path.is_relative_to(root):
        item["relative"] = path.relative_to(root).as_posix()
    return item


def matches(item):
    try:
        now = snapshot(item["path"])
        return all(now[name] == item[name] for name in now)
    except (OSError, ValueError, KeyError):
        return False


def contract(state):
    return state.get(
        "agreement", {"status": "legacy", "stops": [], "wait": "independent"}
    )


def pending(state):
    return [r for r in state.get("reviews", []) if r["status"] == "waiting"]


def current_review(state, key):
    rev = state["tasks"][key]["revision"]
    return next(
        (
            r
            for r in reversed(state.get("reviews", []))
            if r["task"] == key
            and r["revision"] == rev
            and r["status"] in ("waiting", "approved")
        ),
        None,
    )


def active_evidence(state):
    for key, task in state["tasks"].items():
        for item in task.get("evidence", []):
            yield key, item
    for review in state.get("reviews", []):
        if review["status"] in ("waiting", "approved"):
            for item in review["preview"]:
                yield review["task"], item


def drift(state):
    return [
        dict(task=key, path=item["path"])
        for key, item in active_evidence(state)
        if not matches(item)
    ]


def waiting_for(state):
    return {r["task"] for r in pending(state)} | {
        d["task"]
        for d in state.get("decisions", [])
        if d["status"] == "open" or d.get("recheck")
    }


def blocked(state, key):
    agreement = contract(state)
    if agreement["status"] == "proposed":
        return True
    waiting = waiting_for(state)
    return key in waiting or bool(waiting and agreement["wait"] == "pause")


def can_accept(state, key):
    require(not blocked(state, key), "审阅、等待策略或决定尚未处理")
    if key in contract(state)["stops"]:
        review = current_review(state, key)
        require(
            review and review["status"] == "approved", "先展示当前修订并取得用户确认"
        )
        require(
            all(matches(i) for i in review["preview"]), "预览已变化，退回后重新审阅"
        )


def clearance(state, accepting=None, producing=False):
    require(contract(state)["status"] != "proposed", "待确认审阅安排")
    require(not waiting_for(state), "尚有待决事项或审阅")
    for key in contract(state)["stops"]:
        if key == "qa" and producing:
            continue
        can_accept(state, key)
        require(
            key == accepting or state["tasks"][key]["status"] == "accepted",
            "请复验已审阅节点 " + key,
        )
    require(not drift(state), "审阅证据或已验收文件变更")


def invalidate(state, keys):
    """Only dispose of dependent work. Submitted preview + feedback remain in the audit trail."""
    tasks = state["tasks"]
    affected = set(keys)
    for key, task in tasks.items():
        if affected.intersection(task["needs"]):
            affected.add(key)
    for d in state.get("decisions", []):
        if d["task"] in affected:
            if d["status"] == "resolved":
                d["recheck"] = True
            elif d["status"] == "open":
                d["revision"] = tasks[d["task"]]["revision"] + 1
    for review in state.get("reviews", []):
        if review["task"] in affected and review["status"] in ("waiting", "approved"):
            review["status"] = "superseded"
    for key in affected:
        task = tasks[key]
        task.pop("evidence", None)
        task["revision"] += 1
        task["status"] = "pending"
    state["history"].append({"invalidated": sorted(affected)})
    return sorted(affected)


def rebase(state, root):
    """Resume locally. Never follow links outside the new root or reuse old running jobs."""
    suspect = {k for k, v in state["tasks"].items() if v["status"] == "running"}
    for key, item in active_evidence(state):
        rel = item.get("relative")
        if not rel:
            suspect.add(key)
            continue
        path = (root / rel).resolve()
        if not path.is_relative_to(root) or path == root or Path(rel).is_absolute():
            suspect.add(key)
            continue
        item["path"] = str(path)
        if not matches(item):
            suspect.add(key)
    state["workspace"] = str(root)
    state["session"] = uuid.uuid4().hex
    state["local_recheck"] = ["tools", "licenses", "write permissions"]
    if suspect:
        invalidate(state, suspect)
    return sorted(suspect)


def locate(explicit, *paths):
    """A workflow inside a project cannot be silently omitted or switched."""
    found = set()
    for name in paths:
        if name is None:
            continue
        p = Path(name).resolve()
        for ancestor in (p, *p.parents):
            f = ancestor / ".workflow" / "design.json"
            if f.is_file():
                found.add(f.resolve())
                break
    if explicit:
        found.add(Path(explicit).resolve(strict=True))
    require(len(found) <= 1, "输入与输出属于不同的项目状态")
    return next(iter(found), None)


def binding(path, *, pack=False):
    """A portable receipt binds production to decisions, approved previews and task generations."""
    if not path:
        return None
    s = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    require(s.get("strict") and "brief" in s["tasks"], "须使用严格项目状态")
    check_home(s, path)
    require(not s.get("local_recheck"), "迁入后请重新核对本机工具和授权")
    clearance(s, producing=not pack)
    upstream = {
        k: t
        for k, t in s["tasks"].items()
        if k in ("brief", "base", "research", "design")
    }
    require(
        all(t["status"] == "accepted" and t.get("evidence") for t in upstream.values()),
        "上游未验收",
    )
    if pack:
        require(
            s["tasks"]["qa"]["status"] == "accepted"
            and s["tasks"]["release"]["status"] == "running",
            "打包前须验收 qa 并启动 release",
        )
    return dict(
        project=s.get("workflow_id", str(Path(path).resolve())),
        generation={
            k: t["revision"]
            for k, t in s["tasks"].items()
            if k not in ("qa", "release")
        },
        upstream={k: [v["sha256"] for v in t["evidence"]] for k, t in upstream.items()},
        approvals=[
            r["id"]
            for r in s.get("reviews", [])
            if r["status"] == "approved" and r["task"] != "qa"
        ],
        agreement=contract(s).get("id"),
        decisions=[
            d["id"]
            for d in s.get("decisions", [])
            if d["status"] == "resolved" and d["task"] in upstream
        ],
    )


def check_home(state, path):
    if state.get("workspace"):
        require(
            Path(state["workspace"]) == Path(path).resolve().parent.parent,
            "工作区已迁移，须先执行 relocate 并检查工具与授权",
        )
