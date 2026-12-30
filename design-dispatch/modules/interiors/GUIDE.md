# Interiors module

Offline concept test fit for one floor. It reads the common Design Dispatch JSON geometry in millimetres and writes two coordinate based furniture options, a rule review, SVG plans, and an HTML comparison. It uses only Python standard library; Python 3.11+ or the bundled 3.13 works. No external AI, network request, installed CAD or image service is called.

## Run

```powershell
$ErrorActionPreference = 'Stop'
$module = (Resolve-Path -LiteralPath '.\modules\interiors\run.py').Path
$inputFile = (Resolve-Path -LiteralPath '.\input.json').Path
$out = Join-Path (Get-Location).Path ('outputs\interiors-' + [guid]::NewGuid().ToString('N'))
python -B -X utf8 $module $inputFile $out
if ($LASTEXITCODE -ne 0) { throw 'interiors failed' }
```

The example assumes the shell is in the `design-dispatch` directory and `input.json` is a local project file there.

Input and output arguments must be absolute paths. Output directory must be new. `units` must be `mm`; `spaces` need a polygon, id, `use` (`meeting` or office fallback), and optional `seats`. `walls` and `openings` follow the common contract. Polygons may be orthogonal, but the furniture generators target roughly rectangular meeting and office rooms; concave boundaries are checked and may produce a blocked proposal.

`report.json` contains `revision`, status, artifacts, selected variant issues and summary metrics. `layouts.json` contains the selected variant ID and both variants. Each fixture has `x_mm`, `y_mm`, `width_mm`, `depth_mm`, `facing`, and `space_id` in global plan coordinates; x/y is the lower left footprint corner. Each space review includes requested and placed seats, chair boundary clearance, side bank central aisle when applicable, a coarse path metric, and issue codes. `variant-1.svg`, `variant-2.svg` and `review.html` are inspection drawings. Other modules can consume `layouts.json` directly, or convert its rectangle footprints into SketchUp/AutoCAD blocks via an already installed tool.

## Checks and limits

The module checks each footprint lies in its room, furniture intersections, a conservative square door swing envelope on each in-room side of every known doorway (depth is the greater of its opening width and 900 mm), 300 mm preferred chair to boundary distance, and a 900 mm target aisle for side banks. A 100 mm grid estimates reachable free floor with a 450 mm furniture offset. This is an indicative spatial test only: wall thickness, door handedness and actual swing arc, movable chair envelope, columns, accessibility and fire code, circulation to each seat, product availability, acoustics, lighting, and aesthetics from photos are not certified. Scores only summarize these stated checks; `ok` means no issue under this limited model. Furniture dimensions are generic concept assumptions, not product SKUs or prices.

## Upstream review (2026-12-29)

- [Archoff / design-office](https://github.com/Saadzwak/design-office): the root `LICENSE` is MIT, copyright 2026 Saad Zwaki. Its `README.md` and `backend/app/data/furniture/catalog.json` show a useful 41 SKU catalogue with dimensions and source fields, but many entries are explicitly marked for verification. Its full workflow uses Claude Opus, vision plan parsing, SketchUp MCP, FastAPI, headless Chromium and ezdxf. The present module does not copy code or catalogue data; it adapts only the idea of comparing test fits and documenting furniture assumptions. A separate optional catalogue import could use verified dimensions from a locally provided, authorized copy, retaining the MIT notice and per product source.
- [interior-agent](https://github.com/jin0970/interior-agent): repository metadata reports no license and the root listing has no license file. Its README describes layout, ratio, visual balance, openness and other critics, but its actual workflow depends on LangGraph, remote image/segmentation and multimodal model APIs. No code, prompt, data or weighting was copied. This module's geometry checks and report are independent and do not claim image based aesthetic evaluation.

## Optional Archoff JSON comparison

`import_archoff.py` is a separate, read-only adapter for an **already existing local** Archoff `TestFitResponse` JSON. It follows upstream `backend/app/models.py`: `floor_plan.scale_unit`, `floor_plan.envelope.points`, `floor_plan.interior_walls`, `variants[*].metrics`, `variants[*].sketchup_trace`, and `verdicts`. It accepts the trace's explicit `create_collab_zone` / `apply_biophilic_zone` `bbox_mm` and `create_meeting_room` `corner1_mm` / `corner2_mm`. Workstation cluster origins are not footprints and are not converted to rectangles.

```powershell
$ErrorActionPreference = 'Stop'
$adapter = (Resolve-Path -LiteralPath '.\modules\interiors\import_archoff.py').Path
$external = (Resolve-Path -LiteralPath '.\external\archoff-testfit.json').Path
$inputFile = (Resolve-Path -LiteralPath '.\input.json').Path
$layouts = (Resolve-Path -LiteralPath '.\outputs\interiors-example\layouts.json').Path
$comparison = Join-Path (Get-Location).Path 'outputs\archoff-comparison.json'
python -B -X utf8 $adapter $external $inputFile $layouts $comparison
if ($LASTEXITCODE -ne 0) { throw 'Archoff comparison rejected the inputs' }
```

The adapter rejects missing or non-mm scale, missing scaled trace zones, mismatched outer envelope or internal partitions, invalid metrics, and mismatched local revision. It writes **only** a new standalone comparison JSON with a source SHA-256, original source file path, external variants, external review claims, and a simple workstation count delta against each local option. Archoff audit scores and zone rectangles remain under `external_claims` and `external_zones_not_authoritative`; they never enter `layouts.json` or `report.json`. The count delta is informational because programme definitions can differ. No network call occurs.

`interior-agent`'s actual `final_report.json` has dimension scores, prose suggestions and tags, but no scale, project identity, room ID or geometry. It cannot be safely bound to this floor/revision, so this adapter does not ingest it. The repository also lacks a visible license, so none of its implementation or content is packaged.

## Reproducibility

The module was run on contract R1 and R2. R2 changes both space boundaries and both internal wall endpoints from x=3000 to x=3400. Rebuild using the two commands in the production guide. Archoff format checks used synthetic fixtures, not an upstream design result.
