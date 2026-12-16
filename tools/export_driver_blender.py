"""Writes an edited driver .blend back to a game mesh file.

    blender --background <name>.blend --python export_driver_blender.py -- <game folder> <output .sz>

Only parts you changed are rewritten; add --rewrite-all to rewrite every part.
The game folder is read from, never written to (see install_driver_mod.py).
"""

import sys
from collections import defaultdict
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).parent))
import or2_blender
import or2_character
from or2_writer import MeshFileWriter


def meshes_by_object():
    """object index -> material group -> Blender object"""
    parts = defaultdict(dict)
    for obj in bpy.data.objects:
        if obj.type == "MESH" and "or2_object" in obj:
            groups = parts[obj["or2_object"]]
            if obj["or2_material_group"] in groups:
                raise ValueError(f"{obj.name} and {groups[obj['or2_material_group']].name} "
                                 "are copies of the same part; keep only one")
            groups[obj["or2_material_group"]] = obj
    return parts


def main():
    arguments = sys.argv[sys.argv.index("--") + 1:]
    rewrite_all = "--rewrite-all" in arguments
    game_folder, output_path = [a for a in arguments if a != "--rewrite-all"]
    name = next(o["or2_character"] for o in bpy.data.objects if "or2_character" in o)

    source = or2_character.original_mesh_path(game_folder, name)
    original = or2_character.load_character(game_folder, name)
    writer = MeshFileWriter(source.read_bytes())

    for material in bpy.data.materials:
        if "or2_texture" not in material:
            continue
        image = or2_blender.material_image(material)
        if image and material["or2_fingerprint"] != or2_blender.image_fingerprint(image):
            writer.replace_texture(material["or2_texture"], or2_blender.texture_ready_pixels(image))
            print(f"REWROTE texture {material['or2_texture']} from {image.name}")

    for object_index, objects in sorted(meshes_by_object().items()):
        groups = {submesh.material_group for submesh in original.parts[object_index]}
        missing = groups - set(objects)
        if missing:
            raise ValueError(f"{original.part_names[object_index]}: mesh for material groups "
                             f"{sorted(missing)} is missing (delete its vertices instead of the object)")
        if rewrite_all or not all(or2_blender.is_unchanged(obj) for obj in objects.values()):
            submeshes = {group: or2_blender.read_submesh(obj) for group, obj in objects.items()}
            writer.replace_object(object_index, submeshes)
            print(f"REWROTE {original.part_names[object_index]}")
        slots = {group: or2_blender.texture_slot(obj) for group, obj in objects.items()}
        writer.assign_texture(object_index, {g: slot for g, slot in slots.items() if slot is not None})

    Path(output_path).write_bytes(writer.compressed())
    print(f"EXPORTED {output_path}")


main()
