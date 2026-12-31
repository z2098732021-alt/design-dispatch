"""Checkout editable models, inspect field changes and publish only a matching, authorized revision."""

from __future__ import annotations
from contextlib import contextmanager, nullcontext
from pathlib import Path
import argparse, json, sys, tempfile, os

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spatial import load, save, digest, require
from sync_files import FORMATS, export_model, read_model, update_model
from sync_compare import validate_base, evidence, assess
from review_policy import guard, locate, check_home, blocked, drift, snapshot
from dispatch import state_check


def mutex(path):
    token = digest(os.path.normcase(str(Path(path).resolve())))
    return guard(Path(tempfile.gettempdir()) / ("dd-model-" + token))


@contextmanager
def staging(out):
    out = Path(out).resolve()
    require(not out.exists(), "Choose a new output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with mutex(out), tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        draft = Path(tmp) / "stage"
        draft.mkdir()
        yield draft
        require(not out.exists(), "Destination occupied")
        draft.rename(out)


def item(folder, name):
    f = folder / name
    require(
        not f.is_symlink() and f.resolve().parent == folder.resolve(),
        "Source moved outside checkout",
    )
    return f


def signatures(files):
    return {p.name: snapshot(p)["sha256"] for p in files}


def write_index(draft, doc, status, state):
    save(draft / "base.json", doc)
    files = signatures([draft / ("edit." + fmt) for fmt in status])
    save(
        draft / "index.json",
        dict(
            baseline=digest(doc),
            revision=doc["revision"],
            sources=files,
            formats=list(status),
            reopened=status,
            managed=bool(state),
            workflow=load(state).get("workflow_id") if state else None,
        ),
    )


def checkout(source, out, formats=("dxf", "ifc"), *, state=None, cache=None):
    source = Path(source)
    state = locate(state, source, out)
    stamp = snapshot(source)
    doc = validate_base(load(source))
    check = state_check(state, doc)
    require(
        formats and len(set(formats)) == len(formats) and set(formats) <= set(FORMATS),
        "One writer per supported file",
    )
    evidence(doc)
    with staging(out) as draft:
        status = {
            fmt: export_model(doc, draft / ("edit." + fmt), cache) for fmt in formats
        }
        with guard(state) if state else nullcontext():
            require(
                stamp == snapshot(source) and state_check(state, doc) == check,
                "Source or approval changed",
            )
            write_index(draft, doc, status, state)
    return status


def inputs(folder):
    receipt = load(item(folder, "index.json"))
    formats = receipt["formats"]
    require(
        formats and len(formats) == len(set(formats)) and set(formats) <= set(FORMATS),
        "Invalid exchange index",
    )
    files = [
        item(folder, name)
        for name in ("base.json", "index.json", *["edit." + fmt for fmt in formats])
    ]
    require(
        set(receipt["sources"]) == set(p.name for p in files[2:]),
        "Source inventory mismatch",
    )
    d = validate_base(load(files[0]))
    require(
        receipt["baseline"] == digest(d) and receipt["revision"] == d["revision"],
        "Confirmed revision differs",
    )
    return receipt, files, d


def review_state(folder, out, state, receipt):
    state = locate(state, folder, out)
    if receipt["managed"]:
        require(
            state
            and receipt["workflow"]
            and load(state).get("workflow_id") == receipt["workflow"],
            "Restore the registered project workflow first",
        )
    if state:
        s = load(state)
        check_home(s, state)
        require(
            not blocked(s, "design") and not s.get("local_recheck") and not drift(s),
            "Resolve the review or relocation before synchronizing",
        )
    return state


def inspect(folder, *, choices=None, cache=None):
    folder = Path(folder)
    rec, files, d = inputs(folder)
    stamps = signatures(files)
    data = {}
    errors = {}
    for fmt, f in zip(rec["formats"], files[2:]):
        try:
            data[fmt] = read_model(f, cache)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as e:
            errors[fmt] = str(e)
    require(
        signatures(files) == stamps,
        "Files changed while reading. Save and recheck all sources.",
    )
    if data:
        report, doc = assess(d, data, choices)
    else:
        report, doc = (
            dict(
                status="blocked",
                blocked={},
                sources={},
                changes={},
                conflicts={},
                baseline=digest(d),
            ),
            None,
        )
    if errors:
        report["blocked"].update(errors)
        report["status"] = "blocked"
        doc = None
    report["files"] = stamps
    report["file_changes"] = [k for k, v in rec["sources"].items() if stamps[k] != v]
    return report, doc, data


def review(folder, out, *, state=None, choices=None, cache=None, previous=None):
    folder = Path(folder)
    receipt, files, d = inputs(folder)
    state = review_state(folder, out, state, receipt)
    prior = load(state) if state else None
    if choices:
        require(previous is not None, "Resolve only a saved conflict report")
        prev = load(Path(previous) / "review.json")
        require(
            prev["status"] == "conflict"
            and prev["files"] == signatures(files)
            and set(prev["conflicts"]) == set(choices),
            "Stale or incomplete conflict decision",
        )
    with mutex(folder), staging(out) as draft:
        report, target, observed = inspect(folder, choices=choices, cache=cache)
        if choices:
            require(prev["files"] == report["files"], "Conflict inputs changed")
        save(draft / "review.json", report)
        if target:
            save(draft / "proposal.json", target)
        with guard(state) if state else nullcontext():
            require(not state or prior == load(state), "Review state changed")
            require(signatures(files) == report["files"], "Exchange sources changed")
    return report


def apply(folder, study, out, allow, *, state=None, cache=None):
    folder = Path(folder)
    study = Path(study)
    receipt, files, base = inputs(folder)
    state = review_state(folder, out, locate(state, folder, out, study), receipt)
    proofs = [item(study, "review.json"), item(study, "proposal.json")]
    before = signatures(proofs)
    agreed = load(proofs[0])
    require(
        agreed["status"] == "ready" and set(allow) == set(agreed["changes"]) and allow,
        "Explicit scope must match every reviewed change",
    )
    require(signatures(files) == agreed["files"], "A source changed after comparison")
    with mutex(folder), staging(out) as draft:
        report, target, observed = inspect(
            folder, choices=agreed["decisions"], cache=cache
        )
        require(
            target
            and digest(agreed) == digest(report)
            and digest(target) == digest(load(proofs[1])),
            "The review is stale or inconsistent",
        )
        approval = state_check(state, target)
        status = {}
        for fmt, src in zip(receipt["formats"], files[2:]):
            status[fmt] = update_model(
                base, target, src, draft / src.name, observed[fmt], report, cache
            )
        with guard(state) if state else nullcontext():
            require(
                approval == state_check(state, target),
                "Approval changed during production",
            )
            require(
                before == signatures(proofs) and report["files"] == signatures(files),
                "Manual changes made during production. Original files retained.",
            )
            write_index(draft, target, status, state)
            save(
                draft / "revision.json",
                dict(review=agreed, scope=sorted(allow), approval=approval),
            )
    return status


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("checkout", "review", "apply"):
        q = sub.add_parser(name)
        q.add_argument("source", type=Path)
        if name == "apply":
            q.add_argument("study", type=Path)
        q.add_argument("output", type=Path)
        q.add_argument("--state", type=Path)
        q.add_argument("--cache", type=Path)
        if name == "checkout":
            q.add_argument(
                "--formats", nargs="+", choices=FORMATS, default=["dxf", "ifc"]
            )
        if name == "review":
            q.add_argument(
                "--choose", action="append", default=[], metavar="ID/field=format"
            )
            q.add_argument("--previous", type=Path)
        if name == "apply":
            q.add_argument("--allow", nargs="+", required=True)
    a = p.parse_args()
    options = {"cache": a.cache, "state": a.state}
    if a.cmd == "review":
        choices = dict(pair.split("=", 1) for pair in a.choose)
        require(len(choices) == len(a.choose), "Duplicate decision")
        result = review(
            a.source, a.output, choices=choices, previous=a.previous, **options
        )
        print(
            json.dumps(
                {k: result[k] for k in ("status", "changes", "blocked", "conflicts")},
                ensure_ascii=False,
                indent=2,
            )
        )
        if result["status"] in ("blocked", "conflict"):
            return 2
    else:
        if a.cmd == "checkout":
            status = checkout(a.source, a.output, a.formats, **options)
        else:
            status = apply(a.source, a.study, a.output, a.allow, **options)
        print(
            json.dumps(
                dict(status="verified", reopened=list(status), directory=str(a.output)),
                ensure_ascii=False,
            )
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, RuntimeError, TypeError) as e:
        sys.exit("BLOCKED " + str(e))
