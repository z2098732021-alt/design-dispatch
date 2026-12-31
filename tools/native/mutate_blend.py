"""Synthetic Blender edit actions used by the background integration tests."""

import json
import sys
from pathlib import Path

import bpy


def main(args):
    source, output, action = map(str, args[:3])
    bpy.ops.wm.open_mainfile(filepath=str(Path(source).resolve()), load_ui=False)
    objects = list(bpy.context.scene.objects)
    walls = sorted(
        [o for o in objects if o.get("dd_kind") == "wall" and o.get("dd_id") == "W1"],
        key=lambda o: o.get("dd_part"),
    )
    door = next(
        o for o in objects if o.get("dd_kind") == "door" and o.get("dd_id") == "D1"
    )
    if action == "add_unrelated":
        camera_data = bpy.data.cameras.new("User camera data")
        camera = bpy.data.objects.new("User camera", camera_data)
        bpy.context.scene.collection.objects.link(camera)
        text_data = bpy.data.curves.new("User note data", "FONT")
        text_data.body = "Keep this note"
        note = bpy.data.objects.new("User note", text_data)
        bpy.context.scene.collection.objects.link(note)
        prop_mesh = bpy.data.meshes.new("User prop mesh")
        prop_mesh.from_pydata([(0, 0, 0), (100, 0, 0), (0, 100, 0)], [], [(0, 1, 2)])
        prop = bpy.data.objects.new("User prop", prop_mesh)
        bpy.context.scene.collection.objects.link(prop)
    elif action == "move_wall_and_door":
        for obj in walls + [door]:
            obj.location.x += 200
    elif action == "move_wall_only":
        for obj in walls:
            obj.location.x += 200
    elif action == "move_one_part":
        walls[0].location.x += 200
    elif action == "change_door_width":
        door.scale.x *= 1.2
    elif action in ("change_material", "change_plain_material"):
        mat = bpy.data.materials.new(
            "DD_MAT_stone" if action == "change_material" else "Stone"
        )
        for obj in walls:
            obj.data.materials.clear()
            obj.data.materials.append(mat)
    elif action == "duplicate_part":
        clone = walls[0].copy()
        clone.data = walls[0].data.copy()
        bpy.context.scene.collection.objects.link(clone)
        clone.location.y += 500
    elif action == "remove_marker":
        del walls[0]["dd_kind"]
    elif action == "rotate_wall":
        walls[0].rotation_euler.z += 0.1
    elif action == "deform_wall":
        walls[0].data.vertices[0].co.y += 80
    elif action == "inspect_unrelated":
        print(
            json.dumps(
                {
                    "camera": "User camera" in bpy.data.objects,
                    "note": "User note" in bpy.data.objects
                    and bpy.data.objects["User note"].data.body == "Keep this note",
                    "object": "User prop" in bpy.data.objects
                    and len(bpy.data.objects["User prop"].data.vertices) == 3,
                }
            )
        )
        return
    else:
        raise ValueError(action)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(output).resolve()), compress=False)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1 :]
    main(args)
