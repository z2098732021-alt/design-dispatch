"""Prepare an isolated project or package only the exact reviewed files."""

import argparse, hashlib, json, os, shutil, subprocess, sys, zipfile
from pathlib import Path, PureWindowsPath
import ntpath
from tempfile import TemporaryDirectory

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audit import inspect, load
from review_policy import clearance, guard

base = Path(__file__).resolve().parents[1]
flow = base / "scripts/workflow.py"
p = argparse.ArgumentParser()
p.add_argument("action", choices=["new", "pack"])
p.add_argument("project", type=Path)
p.add_argument("--route", default="full-studio")
p.add_argument("--only")
p.add_argument("--note")
p.add_argument("--stops")
p.add_argument("--wait", choices=("pause", "independent", "trial"))
p.add_argument("--source", choices=("user",))
p.add_argument("--out", type=Path)
a = p.parse_args()
root = a.project.resolve()
control = root / ".workflow"
state = control / "design.json"


def require(ok, msg):
    if not ok:
        raise SystemExit(msg)


def sha(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def call(*args):
    return json.loads(
        subprocess.check_output(
            [sys.executable, "-X", "utf8", str(flow), str(state), *args]
        )
    )


if a.action == "new":
    require(a.note and a.note.strip(), "用 --note 填写依据和范围")
    require(not root.exists(), "只允许新建独立目录，已有项目用 workflow.py 续作")
    flags = ["--only", a.only] if a.only else ["--route", a.route]
    if a.stops is not None or (a.route == "full-studio" and not a.only):
        flags += [
            "--stops",
            a.stops if a.stops is not None else "design,model",
            "--wait",
            a.wait or "independent",
        ]
        if a.source:
            require(a.stops is not None and a.wait, "确认须指定停点与等待方式")
            flags += ["--source", a.source]
    else:
        require(not a.source and not a.wait, "请一并指定 --stops")
    info = call("init", "--strict", "--note", a.note, *flags)
    names = dict(
        brief="00_brief",
        research="01_research",
        design="02_design",
        model="03_model",
        base="04_cad",
        cad="04_cad",
        cost="05_cost",
        deck="06_presentation",
        qa=".workflow/review",
        release="07_最终提交",
    )
    for k in info["tasks"]:
        (root / names[k]).mkdir(parents=True, exist_ok=True)
    for asset in (base / "assets").glob("*.*"):
        if asset.name in (
            "audit.json",
            "release.json",
            "requirements.csv",
            "spaces.csv",
            "slides.csv",
            "issues.csv",
        ):
            shutil.copyfile(asset, control / asset.name)
    print(state)
else:
    require(
        a.out and a.out.suffix.lower() == ".zip" and not a.out.exists(),
        "指定全新 ZIP 路径",
    )
    dest = a.out.resolve()
    require(dest.parent.is_dir(), "输出父目录不存在")
    require(not dest.is_relative_to(control), "压缩包不可写入控制目录")
    info = call("show")
    try:
        clearance(info)
    except ValueError as exc:
        raise SystemExit(str(exc))
    require(
        not info.get("local_recheck") and not info.get("relocate"), "先完成换机复核"
    )
    require(
        info["tasks"]["qa"]["status"] == "accepted"
        and info["tasks"]["release"]["status"] == "running"
        and not info["waiting"],
        "先通过 qa 并启动 release",
    )
    require(not call("verify")["untracked"], "各岗位需有审查证据")
    plan = control / "audit.json"
    spec = json.loads(load(plan))
    require(spec.get("files"), "未列提交内容")
    report = inspect(spec, control)
    require(report["automated_checks_ok"], str(report["issues"]))
    reviewed = {e["path"]: e["sha256"] for e in info["tasks"]["qa"].get("evidence", [])}
    with plan.open("rb") as fp:
        require(reviewed.get(str(plan)) == sha(fp), "qa 必须记录 audit.json 原件")
    manifest = json.loads(load(control / "release.json"))
    with (control / "release.json").open("rb") as fp:
        require(
            reviewed.get(str(control / "release.json")) == sha(fp),
            "qa 必须记录 release.json 原件",
        )
    allowed = {(control / e["path"]).resolve() for e in spec["files"]}
    entries = {}
    keys = set()
    for item in manifest:
        src = (control / item["path"]).resolve(strict=True)
        name = item["name"]
        parts = name.split("/")
        require(
            not PureWindowsPath(name).drive
            and not any(c in name for c in '\\:*?"<>|')
            and all(
                x not in ("", ".", "..")
                and x.rstrip(" .") == x
                and not (
                    ntpath.isreserved(x)
                    if hasattr(ntpath, "isreserved")
                    else PureWindowsPath(x).is_reserved()
                )
                for x in parts
            ),
            "非法包内路径",
        )
        require(
            name.casefold() not in keys
            and not any(
                name.casefold().startswith(k + "/")
                or k.startswith(name.casefold() + "/")
                for k in keys
            ),
            "包内重名或路径冲突",
        )
        require(
            src in allowed
            and not src.is_relative_to(control)
            and reviewed.get(str(src)) == report["sha256"][str(src)],
            "非已审文件 " + name,
        )
        entries[name] = src
        keys.add(name.casefold())
    require(
        entries and {v for v in entries.values()} == allowed, "交付清单与验收文件不一致"
    )
    with TemporaryDirectory(dir=dest.parent) as temp:
        z = Path(temp) / "candidate.zip"
        with zipfile.ZipFile(z, "x", zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
            for name, src in entries.items():
                archive.write(src, name)
        with zipfile.ZipFile(z) as archive:
            require(archive.testzip() is None, "压缩包损坏")
            for name, src in entries.items():
                with archive.open(name) as fp:
                    require(sha(fp) == reviewed[str(src)], "打包期间文件发生变化")
        with guard(state):
            require(info == call("show"), "打包期间任务状态变更")
            call("verify")
            if os.name == "nt":
                os.rename(z, dest)
            else:
                os.link(z, dest)
    print(
        json.dumps(
            dict(
                candidate=str(dest),
                files=len(entries),
                next="解压重开、目视检查后由总控验收 release",
            ),
            ensure_ascii=False,
        )
    )
