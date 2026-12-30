# Architecture module

This module turns a single floor's orthogonal millimetre geometry into a readable spatial study, a conceptual volume diagram, numerical checks, and an evidence trail. It writes only inside a **new** output directory. The result is usable without a task brief or cases, but those decisions remain unverified.

## Run

From PowerShell 7:

```powershell
$ErrorActionPreference = 'Stop'
$module = (Resolve-Path -LiteralPath '.\design-dispatch\modules\architecture\run.py').Path
$inputFile = (Resolve-Path -LiteralPath '.\sample.json').Path
$outputDir = Join-Path (Get-Location) 'architecture-R1'
python -B -X utf8 $module $inputFile $outputDir
if ($LASTEXITCODE -ne 0) { throw 'Architecture module failed' }
```

The call signature is `python run.py <absolute input.json> <new absolute output directory>`. The module returns zero for a usable `ok` or `review` report; invalid input or unavailable required optional functionality returns nonzero and writes `report.json` with `blocked`. Read the report before using any output. No network request occurs during a run.

## Inputs and output

Required input fields are `revision`, `units: "mm"`, positive `height`, and `spaces` with unique IDs and orthogonal polygon points `[x,y]`. `walls` and `openings` follow the shared Design Dispatch flat geometry schema. More polygons are accepted, but overlap and shared edge checks for nonrectangular pairs are marked for manual review. Coordinates must be nonnegative. The floor plan uses Y up and the concept volume uses Z up.

Outputs:

- `design.html`: self-contained plan, conceptual space volume, indicators and partition options.
- `design.md`: readable findings with assumptions and evidence status.
- `design-data.json`: computed space, wall, opening, adjacency, option and provenance data.
- `checks.json`: machine-readable geometry checks, requirements, evidence and issues.
- `report.json`: module status, revision, artifact paths, issues and summary metrics.

Where exactly two rectangular rooms share a vertical partition and have the same north/south extent, the module gives current and ±400 mm *concept* alternatives. It keeps the outer footprint and height, then recalculates room areas. These alternatives do not relocate doors or furniture automatically; revise the source JSON to select an alternative.

## Evidence inputs

Optional `brief_source` points to a local MD, TXT, DOCX, XLSX or PDF file. Relative paths resolve from the input JSON's folder. The extractor writes text blocks with locators to `brief-extract.json`; DOCX media files are also listed in `report.json`. Extraction does not establish which clause governs the project. DOCX block numbers are not page numbers. Recheck diagrams, merged cells, revisions, and scan pages manually.

Optional `requirements` provides requirements that the module can compare with current geometry:

```json
{
  "id": "BR-01",
  "text": "Meeting room area at least 13 m2",
  "metric": "space_area_m2:A",
  "op": ">=",
  "value": 13,
  "source": "brief.pdf",
  "locator": "p. 4, table 2"
}
```

Supported metrics are `total_area_m2`, `height_mm`, `total_seats`, `space_area_m2:<space ID>`, `area_per_seat_m2:<space ID>`, and `opening_width_mm:<opening ID>`. Operators are `<=`, `>=`, `=`. The result states `met`, `not_met`, `unquantified`, or `uncheckable`. A source and locator label the requirement as documented **only as supplied**. The module does not match a requirement to extracted text or validate source authority. Requirement values are compared in the metric's named unit.

Optional `cases_file` points to an upstream case-record JSON. It creates `case-cards.html`. Each case must have a source URL, takeaway, limits, and a check for each `conditions` term. Mark unsupported evidence `unknown`; do not mark `supported` without actual reading and a source locator. The renderer validates record completeness, not the truth of claims. Image-bearing cases require Pillow and manual image review. The output embeds supplied images, so check image rights before distributing it.

Optional `reference_measurement` uses the upstream calibrated reference-image calculator. It requires `projection` set to `orthographic` or `rectified`, `view`, `scale` as two pixel points, `scale_m`, `error_px`, and `segments` as named pairs of pixel points. It writes `reference-measurement.json` with an error range. A perspective image without rectification is unsupported.

## Upstream integration and dependencies

This package vendors only three reusable scripts from [architecture-agent-skills](https://github.com/478201622/architecture-agent-skills), release documentation v1.1.0, retrieved HEAD `aa1435506f33e4e4304a69022ee5600dcce1bf89`. Their MIT notice is preserved in `vendor/LICENSE`. Included scripts are `brief.py`, `cases.py`, and `measure.py`, unchanged. The wrapper and design diagrams are independent code. The upstream installer is **not** run; nothing is installed globally.

Standard library Python 3.11+ is sufficient for the geometry flow, TXT/MD/DOCX/XLSX extraction, text-only case cards, and calibrated measurements. The wrapper reads PDF text via pypdfium2, included in the installed environment. Scans need visual checking or OCR. Image-bearing case cards use optional Pillow in a separate environment. Use text-only cases for the integrated pipeline. The upstream's building massing and rectangular site checks are intentionally not invoked: they assume multiple buildings, storeys and planning metrics, while this interface describes rooms on one floor. The upstream report tool creates PPTX outside this module's scope.

This is a concept study, not a code-compliance or construction check. No daylight, acoustic, fire evacuation, accessibility, structure, or furniture clearance simulation is performed. Opening widths are geometry only; no legal threshold is inferred. Input polygons with self-intersections or unusual concave topology require external drawing review.
