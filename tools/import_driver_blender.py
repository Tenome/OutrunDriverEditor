"""Imports one driver into Blender as a skinned, textured model with an armature.

    blender --background --python import_driver_blender.py -- <game folder> <name> <output folder>

Writes <name>.blend, preview PNGs and the textures to the output folder.
"""

import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).parent))
import or2_blender
import or2_character
from or2_blender import GAME_TO_BLENDER

BONE_PARENTS = {
    "mune_jnt": "kosi", "kubi": "mune_jnt", "kao_jnt": "kubi",
    "kata_l_n_x": "mune_jnt", "ude_l_jnt": "kata_l_n_x", "hiji_l_jnt": "ude_l_jnt", "te_l": "hiji_l_jnt",
    "kata_r_n_x": "mune_jnt", "ude_r_jnt": "kata_r_n_x", "hiji_r_jnt": "ude_r_jnt", "te_r": "hiji_r_jnt",
}


def bone_to_model_matrix(character, bone_id):
    """Bind-pose placement of a bone, column-vector convention, game axes."""
    m = character.inverse_bind_matrices[bone_id]
    return Matrix([m[0:4], m[4:8], m[8:12], m[12:16]]).transposed().inverted()


def build_materials(character, texture_folder):
    materials = {}
    for index, dds in enumerate(character.textures):
        path = texture_folder / f"{character.name}_tex{index:02d}.dds"
        path.write_bytes(dds)
        material = bpy.data.materials.new(f"tex{index:02d}")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        image_node = nodes.new("ShaderNodeTexImage")
        image_node.image = bpy.data.images.load(str(path))
        # Texture alpha feeds the game's glow pass, not opacity
        image_node.image.alpha_mode = "NONE"
        image_node.image.pack()
        shader = nodes["Principled BSDF"]
        material.node_tree.links.new(image_node.outputs["Color"], shader.inputs["Base Color"])
        shader.inputs["Roughness"].default_value = 0.8
        or2_blender.tag_texture_slot(material, index)
        materials[index] = material
    return materials


def build_armature(character):
    armature = bpy.data.armatures.new(f"{character.name}_skeleton")
    rig = bpy.data.objects.new(armature.name, armature)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")

    heads = {}
    for bone_id in character.inverse_bind_matrices:
        name = character.bone_names[bone_id]
        heads[name] = (GAME_TO_BLENDER @ bone_to_model_matrix(character, bone_id)).to_translation()
        bone = armature.edit_bones.new(name)
        bone.head = heads[name]
        bone.tail = heads[name] + Vector((0, 0, 0.05))
    for name, parent in BONE_PARENTS.items():
        if name in armature.edit_bones and parent in armature.edit_bones:
            armature.edit_bones[name].parent = armature.edit_bones[parent]

    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def build_mesh(label, submesh, transform, materials, rig):
    normal_transform = transform.to_3x3()
    positions = [transform @ Vector(v.position) for v in submesh.vertices]
    # Swapping the Y and Z axes mirrors the mesh, so the winding order is reversed
    faces = [(a, c, b) for a, b, c in submesh.triangles]

    mesh = bpy.data.meshes.new(label)
    mesh.from_pydata(positions, [], faces)
    uv_layer = mesh.uv_layers.new()
    for loop in mesh.loops:
        u, v = submesh.vertices[loop.vertex_index].uv
        uv_layer.data[loop.index].uv = (u, 1.0 - v)
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    if hasattr(mesh, "use_auto_smooth"):    # before Blender 4.1, custom normals need this
        mesh.use_auto_smooth = True
    mesh.normals_split_custom_set_from_vertices(
        [(normal_transform @ Vector(v.normal)).normalized() for v in submesh.vertices])
    if submesh.texture_index is not None:
        mesh.materials.append(materials[submesh.texture_index])

    obj = bpy.data.objects.new(label, mesh)
    bpy.context.collection.objects.link(obj)
    obj.parent = rig
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


def add_vertex_weights(obj, submesh, bone_names):
    groups = [obj.vertex_groups.new(name=name) for name in bone_names]
    for index, vertex in enumerate(submesh.vertices):
        weights = vertex.blend_weights or (1.0,)
        for group, weight in zip(groups, weights):
            if weight > 0.0:
                group.add([index], weight, "ADD")


def attachments(character):
    """Yields (object index, bone ids, transform from stored to model space)."""
    for part in character.rigid_parts:
        transform = GAME_TO_BLENDER @ bone_to_model_matrix(character, part.bone_id)
        yield part.object_index, (part.bone_id,), transform
    for part in character.skinned_parts:
        yield part.object_index, part.bone_ids, GAME_TO_BLENDER


def find_part(character, prefix, tag=""):
    return next((index for index, name in character.part_names.items()
                 if name.startswith(prefix) and tag in name), None)


def bone_id_named(character, bone_name):
    return next(i for i in character.inverse_bind_matrices if character.bone_names[i] == bone_name)


def build_part(character, object_index, bone_names, transform, materials, rig):
    objects = []
    for number, submesh in enumerate(character.parts[object_index]):
        label = f"{character.part_names.get(object_index, object_index)}_{number}"
        obj = build_mesh(label, submesh, transform, materials, rig)
        add_vertex_weights(obj, submesh, bone_names)
        or2_blender.tag_for_export(obj, object_index, submesh.material_group, bone_names, transform)
        objects.append(obj)
    return objects


def build_hands(character, materials, rig):
    """Hands are picked by the game's code, not listed in CHR_*.bin, and are stored
    relative to the hand bones. The gripping (_GU) pair is shown; the other poses are
    imported hidden so that a replacement model can cover them too."""
    for index, part_name in character.part_names.items():
        side = {"TEL_": "l", "TER_": "r"}.get(part_name[:4])
        if side is None:
            continue
        hand_bone = f"te_{side}"
        transform = GAME_TO_BLENDER @ bone_to_model_matrix(character, bone_id_named(character, hand_bone))
        for obj in build_part(character, index, [hand_bone], transform, materials, rig):
            if "_GU" not in part_name:
                obj["or2_alternate"] = True
                obj.hide_set(True)
                obj.hide_render = True


def build_hair(character, materials, rig):
    """Some characters keep their hair in a separate head-relative part (KAM_)."""
    object_index = find_part(character, "KAM_")
    if object_index is None:
        return
    head_id = bone_id_named(character, "kao_jnt")
    build_part(character, object_index, ["kao_jnt"],
               GAME_TO_BLENDER @ bone_to_model_matrix(character, head_id), materials, rig)


def render_previews(output_folder, name, meshes):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x = scene.render.resolution_y = 800
    scene.render.film_transparent = False

    corners = [mesh.matrix_world @ Vector(c) for mesh in meshes for c in mesh.bound_box]
    low = Vector([min(c[i] for c in corners) for i in range(3)])
    high = Vector([max(c[i] for c in corners) for i in range(3)])
    center = (low + high) / 2

    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = max(high - low) * 1.15
    scene.collection.objects.link(camera)
    scene.camera = camera

    for view, degrees in (("front", 180), ("angle", 135), ("side", 90), ("back", 0)):
        angle = math.radians(degrees)
        direction = Vector((math.sin(angle), math.cos(angle), 0))
        camera.location = center + direction * 5
        camera.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(output_folder / f"{name}_{view}.png")
        bpy.ops.render.render(write_still=True)


def main():
    game_folder, name, output_folder = sys.argv[sys.argv.index("--") + 1:]
    output_folder = Path(output_folder).resolve()
    output_folder.mkdir(parents=True, exist_ok=True)
    character = or2_character.load_character(game_folder, name)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    materials = build_materials(character, output_folder)
    rig = build_armature(character)
    rig["or2_character"] = name

    for object_index, bone_ids, transform in attachments(character):
        build_part(character, object_index, [character.bone_names[i] for i in bone_ids],
                   transform, materials, rig)
    build_hands(character, materials, rig)
    build_hair(character, materials, rig)

    render_previews(output_folder, name,
                    [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render])
    bpy.ops.wm.save_as_mainfile(filepath=str(output_folder / f"{name}.blend"))


main()
