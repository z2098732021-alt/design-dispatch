"""Pin the three original adapters. Run when an adapter changes, before generating a manifest."""

import argparse, hashlib, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tag")
    args = p.parse_args()
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.tag):
        p.error("Use a version tag")
    items = []
    for fmt, filename in [
        ("dwg", "acad_sync.py"),
        ("skp", "skp_sync.py"),
        ("blend", "blender_sync.py"),
    ]:
        blob = (ROOT / "professional" / filename).read_bytes()
        items.append(
            dict(
                format=fmt,
                filename=filename,
                sha256=hashlib.sha256(blob).hexdigest(),
                url=f"https://raw.githubusercontent.com/z2098732021-alt/design-dispatch/{args.tag}/professional/{filename}",
            )
        )
    path = ROOT / "win64-lock.json"
    lock = json.loads(path.read_bytes())
    lock.update(extensions=items)
    for f, d in (
        (path, lock),
        (ROOT / "design-dispatch/assets/extensions.json", items),
    ):
        f.write_text(
            json.dumps(d, ensure_ascii=False, indent=2) + "\n",
            encoding="utf8",
            newline="\r\n" if f==path else "\n",
        )


if __name__ == "__main__":
    main()
