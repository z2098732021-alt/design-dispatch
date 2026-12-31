"""Design Dispatch 4. Reproducible concept production. No uploads, no silent signoff."""

import argparse, concurrent.futures as cf, hashlib, json, os, re, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path
from contextlib import nullcontext

HERE = Path(__file__).resolve().parent
M = HERE.parent / "modules"
sys.path.insert(0, str(HERE))
from verify_scene import read, sha, verify, need, validate
from review_policy import locate, binding, guard
from spatial import fixed_index, normalize, measure, check_fixed
from exchange import bridge

sys.path.insert(0, str(M / "release"))
from run import make
from delivery import required_files

JOBS = ("studio", "architecture", "authoring", "interiors")


def save(p, v):
    p.write_text(
        json.dumps(v, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8"
    )


def run(args, timeout=420):
    x = subprocess.run(list(map(str, args)), capture_output=True, timeout=timeout)
    need(x.returncode == 0, (x.stdout + x.stderr).decode("utf8", "replace")[-1300:])
    return x.stdout


def py(script, *args):
    return run([sys.executable, "-B", "-X", "utf8", script, *args])


def inventory(root):
    index = {}
    for p in sorted(root.rglob("*")):
        need(
            not p.is_symlink() and not getattr(p, "is_junction", lambda: False)(),
            "Link in production tree",
        )
        if p.is_file() and p != root / "receipt.json":
            index[p.relative_to(root).as_posix()] = sha(p)
    return index


def drift(root):
    old = read(root / "receipt.json")["files"]
    now = inventory(root)
    return sorted(f for f in old.keys() | now.keys() if old.get(f) != now.get(f))


def certified(root):
    changed = drift(root)
    need(not changed, "changed: " + str(changed[:10]))
    if read(root/"receipt.json").get("revision_report"):
        need((root/"technical/revision.json").is_file() and (root/"release/summary.json").is_file(),"Missing revision table")
    return verify(root)


def move(doc, wall_id, mm):
    need(mm != 0, "zero shift")
    areas, cuts = validate(doc)
    locked = fixed_index(doc)
    wall = next(w for w in doc["walls"] if w["id"] == wall_id)
    cut = cuts[wall_id]
    need(
        cut["faces"] == 2 and len(cut["parts"]) == 1,
        "one straight shared partition required",
    )
    axis = 0 if wall["a"][0] == wall["b"][0] else 1
    endpoints = [wall["a"][:], wall["b"][:]]
    for w in doc["walls"]:
        for p in [w["a"], w["b"]]:
            if p in endpoints:
                p[axis] += mm
    for room in doc["spaces"]:
        for p in room["polygon"]:
            if p in endpoints:
                p[axis] += mm
    after, _ = validate(doc)
    need(fixed_index(doc)==locked,"Move would alter locked elements")
    need(abs(sum(areas.values()) - sum(after.values())) < 0.0001, "exterior changed")
    doc["revision"] = "R" + str(int(doc["revision"][1:]) + 1)
    return doc


def native_check(args, out, doc):
    folder = out / "authoring"
    if args.dwg:
        need((folder / "plan.dwg").exists(), "DWG not saved")
        log = run(
            [
                args.dwg,
                "/i",
                folder / "plan.dwg",
                "/s",
                M / "authoring/check_area.scr",
                "/l",
                "en-US",
            ]
        )
        text = (
            log.decode("utf-16-le", errors="replace")
            if log.count(b"\x00") > len(log) // 8
            else log.decode("utf8", "replace")
        )
        vals = sorted(
            float(x.replace(",", ".")) / 1e6
            for x in re.findall(r"DD_AREA=([0-9.,]+)!", text)
        )
        areas = sorted(validate(doc)[0].values())
        need(
            len(vals) == len(areas)
            and all(abs(x - y) < 0.001 for x, y in zip(vals, areas)),
            "AutoCAD AREA readback failed " + str(vals),
        )
        save(
            folder / "dwg-readback.json", dict(areas_m2=vals, revision=doc["revision"])
        )
    if args.sdk:
        report = py(
            M / "authoring/native_skp.py",
            folder / "geometry.json",
            args.sdk,
            folder / "model.skp",
        )
        save(folder / "skp-readback.json", json.loads(report))


def state_check(f, doc):
    bound = binding(f)
    if f and "design" in read(f).get("agreement", {}).get("stops", []):
        s = read(f)
        task = s["tasks"]["design"]
        preview = {
            item["sha256"]
            for r in s["reviews"]
            if r["task"] == "design" and r["status"] == "approved"
            for item in r["preview"]
        }
        sources = [
            Path(i["path"])
            for i in task.get("evidence", [])
            if i["sha256"] in preview and Path(i["path"]).suffix.lower() == ".json"
        ]
        need(
            any(normalize(read(p)) == normalize(doc) for p in sources), "正式生产须使用已审阅并复验的设计输入"
        )
    return bound


def build(a):
    if a.profile:
        options = read(a.profile)
        for key in ("dwg", "office", "blender", "sdk", "omni"):
            if not getattr(a, key) and options.get(key):
                command = Path(options[key])
                need(command.is_absolute() and command.exists(), "Missing tool " + key)
                setattr(a, key, command)
    a.state = locate(a.state, a.source, a.output, a.previous)
    initial = binding(a.state)
    out = a.output.resolve()
    need(not out.exists(), "New output directory required")
    old = a.previous.resolve() if a.previous else None
    src = a.source.resolve(strict=True)
    redo = set(JOBS)
    if old:
        need(not out.is_relative_to(old), "Output must be outside prior revision")
        parent_binding = read(old / "receipt.json").get("workflow")
        if parent_binding:
            need(
                initial and initial["project"] == parent_binding["project"],
                "原项目绑定状态缺失或不符",
            )
        if a.repair:
            need(
                not a.move and src == old / "input.json",
                "repair requires the unchanged original input",
            )
            bad = drift(old)
            need(
                bool(bad) and "input.json" not in bad,
                "No damaged artifacts or original changed",
            )
            redo = {n.split("/")[0] for n in bad} & set(JOBS)
            previous_options = read(old / "receipt.json")["options"]
            for flag in previous_options:
                need(getattr(a, flag), f"Re-supply --{flag.replace('_','-')} for repair")
            need(
                not any(n.startswith("basis/") for n in bad),
                "Source evidence changed. Restore or create a new revision.",
            )
            if a.omni or not (old/"studio/takeoff.json").exists():
                redo.add("studio")
            if a.dwg or a.blender or a.sdk:
                redo.add("authoring")
        else:
            certified(old)
    else:
        need(not a.repair and not a.move, "Missing --previous")
    doc = read(src)
    need(not a.perspective or a.blender, "室内视角需要 Blender，请指定 --blender 或 --profile")
    need(not a.native_details or a.dwg, "原生详图需要 AutoCAD Core Console")
    specs = required_files(doc)
    missing = [name for name, option in specs.items() if option and not getattr(a, option)]
    need(not missing, "必交成果缺少工具或选项 " + ", ".join(missing))
    if a.move:
        need(src == old / "input.json", "Move requires previous input.json")
        doc = move(doc, a.move[0], int(a.move[1]))
    if old and not a.repair:
        older = read(old / "input.json")
        check_fixed(older,doc)
        need(set(required_files(older)) <= set(specs), "新修订不能省略原委托的必交成果")
        need(
            doc.get("project_id") == older.get("project_id")
            and doc["project"] == older["project"]
            and int(doc["revision"][1:]) > int(older["revision"][1:]),
            "Project mismatch or stale revision",
        )
    need(initial == state_check(a.state, doc), "生产准备期间状态变化")
    validate(doc)
    normalized=normalize(doc)
    need(len(normalized["levels"])==1 and not doc.get("holes") and not any(x.get("holes") for x in doc["spaces"])
         and (not doc.get("columns") or doc.get("layout_solution")) and not doc.get("unresolved"),"此出图路线无法安全表达跨层、孔洞、未解布局的柱或未解决的底图项。请使用 exchange.py")
    need(all(x.get("basis",doc.get("area_basis","axis"))=="axis" for x in doc["spaces"]),
         "当前出图路线需核实墙轴边界。墙内或分区输入请先使用 exchange.py")
    if doc.get("layout_solution"):
        from planning import verify_plan
        solution=doc["layout_solution"]
        verify_plan(doc,solution["fixtures"],solution["clearance_mm"])
    for room in doc["spaces"]:
        need(
            room.get("use")
            in ("meeting", "conference", "会谈", "会议", "office", "工作", "办公"),
            "This layout solver only handles office / meeting rooms. Use individual modules for other projects.",
        )
        need(
            type(room.get("seats")) is int and 1 <= room["seats"] <= 100,
            "Explicit positive seat count required",
        )
    need(
        all(
            not o.get("sill") and o.get("type", "door") == "door"
            for o in doc["openings"]
        ),
        "Automatic route handles floor-level doors only",
    )
    need(
        not any(
            x.get("status") in ("pending", "open") for x in doc.get("decisions", [])
        ),
        "Resolve design decisions before execution",
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    options = [k for k in ["omni", "dwg", "blender", "sdk", "office","native_details","perspective"] if getattr(a, k)]
    with tempfile.TemporaryDirectory(dir=out.parent, prefix="dd4-") as work:
        root = Path(work) / "candidate"
        root.mkdir()
        for field in ("brief_source", "cases_file"):
            if field in doc:
                path = (src.parent / doc[field]).resolve(strict=True)
                need(
                    path.is_relative_to(src.parent),
                    "Evidence must be next to input or in a subfolder",
                )
                dst = root / "basis" / (field + path.suffix)
                dst.parent.mkdir(exist_ok=True)
                shutil.copyfile(path, dst)
                doc[field] = dst.relative_to(root).as_posix()
        save(root / "input.json", doc)

        def worker(k):
            path = root / k
            if k not in redo:
                shutil.copytree(old / k, path)
                return "reused"
            flags = []
            if k == "studio" and a.omni:
                flags += ["--omni", a.omni]
            if k == "authoring":
                flags += ["--layout", root / "interiors/layouts.json"]
                if a.dwg:
                    flags += ["--native-dwg", a.dwg]
                if a.blender:
                    flags += ["--native-blender", a.blender]
            py(M / k / "run.py", root / "input.json", path, *flags)
            report = read(path / "report.json")
            need(
                report["status"] != "blocked",
                k + " blocked " + str(report["issues"])[:320],
            )
            if k == "authoring":
                native_check(a, root, doc)
            return "generated"

        if "interiors" in redo:
            redo.add("authoring")
        with cf.ThreadPoolExecutor(max_workers=3) as pool:
            pending = {k: pool.submit(worker, k) for k in JOBS if k != "authoring"}
            pending["interiors"].result()
            pending["authoring"] = pool.submit(worker, "authoring")
            tasks = {k: f.result() for k, f in pending.items()}
        (root / "release").mkdir()
        if a.blender:
            need((root / "authoring/model.blend").is_file(), "Blender did not save")
            run(
                [
                    a.blender,
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    root / "authoring/model.blend",
                    "--python-exit-code",
                    "1",
                    "--python",
                    M / "release/render.py",
                    "--",
                    root,
                ],
                timeout=1200,
            )
            if a.perspective:
                run(
                    [a.blender, "--background", "--factory-startup", "--disable-autoexec",
                     root / "release/studio.blend", "--python-exit-code", "1", "--python",
                     M / "release/perspective.py", "--", root],
                    timeout=1200,
                )
        package=root/"exchange"
        package.mkdir()
        normalized=normalize(doc)
        save(package/"project.json",normalized)
        save(package/"fixed.json",fixed_index(normalized))
        save(package/"areas.json",measure(normalized))
        bridge(normalized,package)
        from detail_sheets import create
        create(root,doc)
        if a.native_details:
            need(a.dwg,"Native details require AutoCAD Core Console")
            from detail_sheets import native_check as detail_check
            detail_check(root,doc,a.dwg,a.cache)
        from revision_report import create as revision_table
        if a.repair:
            need("technical/revision.json" not in bad, "修订对照原始依据已改变，请从已验证的上版重新生成")
        revision_table(root,old if not a.repair else None,old if a.repair else None)
        make(root, old if not a.repair else None, a.office)
        qa = verify(root)
        save(root / "qa.json", qa)
        save(
            root / "receipt.json",
            dict(
                version=4,
                revision_report=True,
                revision=doc["revision"],
                options=options,
                tasks=tasks,
                files=inventory(root),
                workflow=initial,
            ),
        )
        with guard(a.state) if a.state else nullcontext():
            need(initial == binding(a.state), "审阅版本已改变，丢弃旧任务结果")
            root.rename(out)
    return dict(out=str(out), tasks=tasks, **qa)


def pack(root, dest, state=None):
    state = locate(state, root, dest)
    initial = binding(state, pack=True)
    need(
        initial == read(root / "receipt.json").get("workflow"),
        "须关联出图时的项目和当前审阅记录",
    )
    qa = certified(root)
    need(qa["status"] == "ok", "Resolve flagged review items before packaging")
    need(
        not dest.exists()
        and not dest.is_relative_to(root)
        and dest.suffix.lower() == ".zip",
        "New ZIP outside work tree required",
    )
    allowed = {
        "release": {".html", ".png", ".pptx", ".blend"},
        "technical": {".html",".dxf",".dwg",".json"},
        "exchange": {".ifc",".dxf",".json"},
        "authoring": {".obj", ".mtl", ".dwg", ".dxf", ".skp"},
        "studio": {".csv"},
        "architecture": {".html"},
        "interiors": {".html", ".svg"},
    }
    expected = read(root / "receipt.json")["files"]
    names = [
        n
        for n in expected
        if len(Path(n).parts) == 2
        and Path(n).suffix in allowed.get(n.split("/")[0], set())
        and Path(n).name not in ("case-cards.html",)
    ]
    names += sorted(
        set(expected)
        & {
            "qa.json",
            "input.json",
            "architecture/checks.json",
            "interiors/layouts.json",
            "studio/estimate.json",
            "studio/takeoff.json",
            "studio/materials.json",
            "studio/omni_check.json",
            "authoring/geometry.json",
            "authoring/dwg-readback.json",
            "authoring/skp-readback.json",
            "release/blender-readback.json",
            "release/interior-readback.json",
            "release/summary.json",
        }
    )
    need(set(required_files(read(root / "input.json"))) <= set(names), "部分必交成果未加入候选包")
    proof = dict(
        revision=qa["revision"],
        scope="Candidate files only. External evidence and logs excluded.",
        options=read(root/"receipt.json")["options"],
        workflow_bound=initial is not None,
        files={n: expected[n] for n in names},
    )
    need(
        "release/index.html" in names and "authoring/plan.dxf" in names,
        "Incomplete concept package",
    )
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        z = Path(tmp) / "check.zip"
        with zipfile.ZipFile(z, "x", zipfile.ZIP_DEFLATED) as arc:
            for n in names:
                arc.write(root / n, n)
            arc.writestr(
                "receipt.json", json.dumps(proof, ensure_ascii=False, indent=2)
            )
        with zipfile.ZipFile(z) as arc:
            need(arc.testzip() is None, "ZIP CRC")
            for n in names:
                need(
                    hashlib.sha256(arc.read(n)).hexdigest() == expected[n],
                    "Modified during packaging",
                )
        need(not drift(root), "Revision changed")
        with guard(state) if state else nullcontext():
            need(initial == binding(state, pack=True), "打包期间审阅状态变化")
            if os.name == "nt":
                z.rename(dest)
            else:
                os.link(z, dest)
    return dict(files=names + ["receipt.json"], candidate=str(dest))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    b = sub.add_parser("build")
    b.add_argument("source", type=Path)
    b.add_argument("output", type=Path)
    for flag in (
        "profile",
        "previous",
        "state",
        "omni",
        "dwg",
        "sdk",
        "blender",
        "office",
    ):
        b.add_argument("--" + flag, type=Path)
    b.add_argument("--move", nargs=2, metavar=("WALL", "DELTA_MM"))
    b.add_argument("--repair", action="store_true")
    b.add_argument("--cache",type=Path)
    b.add_argument("--native-details",action="store_true")
    b.add_argument("--perspective",action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("root", type=Path)
    z = sub.add_parser("pack")
    z.add_argument("root", type=Path)
    z.add_argument("zip", type=Path)
    z.add_argument("--state", type=Path)
    a = p.parse_args()
    try:
        res = (
            build(a)
            if a.action == "build"
            else certified(a.root.resolve())
            if a.action == "verify"
            else pack(a.root.resolve(), a.zip.resolve(), a.state)
        )
        print(json.dumps(res, ensure_ascii=False))
    except Exception as e:
        raise SystemExit("BLOCKED " + type(e).__name__ + " " + str(e))


if __name__ == "__main__":
    main()
