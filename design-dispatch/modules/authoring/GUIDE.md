# Authoring module

Run with Python 3.11+ (standard library only):

```powershell
$ErrorActionPreference = 'Stop'
python <module>\run.py <absolute-input.json> <new-absolute-output-directory>
if ($LASTEXITCODE -ne 0) { throw 'Authoring failed' }
```

The output directory must be new. `report.json` lists all files and carries the input `revision`. Coordinates and dimensions are millimetres. Plan X/Y lies flat with Y up. 3D Z is up. A wall's `a` and `b` are its centreline endpoints. Opening `offset` measures from `a` toward `b`; the opening spans `[offset, offset + width]`. `sill` defaults to 0. The generated wall solids leave the void from `sill` to `sill + height`; a lintel occupies the portion above that height.

Artifacts:

- `plan.dxf`: AutoCAD R12 DXF. `SPACES` holds closed space boundary `POLYLINE` entities. `WALLS` holds closed wall footprint `POLYLINE` entities at a 1200 mm plan cut. `OPENINGS` holds one `LINE` per clear opening along the wall centreline. `DIMENSIONS` holds overall plan extension lines and numeric `TEXT`. `LABELS` holds IDs, areas and opening sizes. Chinese space names are retained in `geometry.json` and the SketchUp script; DXF labels use ASCII IDs to stay portable in R12.
- `geometry.json`: canonical, editable geometry and metadata, including wall boxes and triangulated space floors.
- `model.obj` and `model.mtl`: editable meshes with floors and separate wall solids, in millimetres and Z up.
- `build_sketchup.rb`: run with `load 'absolute/path/build_sketchup.rb'` in SketchUp's Ruby Console. It requires an empty, unsaved current model, creates editable groups, and saves `model.skp` beside the script. This script has not been executed by the default CLI.
- `build_blender.py`: run with `blender --background --python build_blender.py` to save `model.blend` beside the script. Blender's scene scale is set to millimetres.

Native DWG is optional: add `--native-dwg <absolute-path-to-accoreconsole.exe>`. This invokes AutoCAD Core Console on the generated DXF, saves `plan.dwg`, and writes `autocad.log`. Native Blend is optional: add `--native-blender <absolute-path-to-blender.exe>`. The module never invokes native applications by default.

Limitations: the model covers a single orthogonal floor, wall and floor geometry, with open doors/windows only; it does not add door leaves, glazing, furniture, ceilings, structure, or construction details. Spaces must be simple orthogonal polygons; overlapping spaces are rejected. R12 DXF does not store Unicode space names. DIMENSIONS are line/text geometry, not associative DIMENSION entities. For SKP use dispatch.py --sdk with the approved local SketchUpAPI.dll. The C API reopens the file, checks group names and validates individual bounding boxes to 0.1 mm. The Ruby route is an alternative. The integrated route adds a FURNITURE layer with selected fixture footprints and includes simplified furniture in OBJ/SKP. The rendered furnished Blender scene is release/studio.blend. The basic model.blend contains the shell.
