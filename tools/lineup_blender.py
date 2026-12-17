"""Step 1 of putting your own model on a driver: brings the model in and lines it up.

    blender --background --python lineup_blender.py -- add <model file> <model.blend>
    blender --background <driver>.blend --python lineup_blender.py --
            line-up <model.blend> <settings.json> <prepared.blend> [<preview.png>]

"add" turns an .fbx, .glb, .gltf, .obj or .blend file into a self-contained .blend,
which can be opened to pose its rig by hand. "line-up" places it on a driver using
the settings in or2_lineup.Lineup, and prints the values it used.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))
import or2_blender
import or2_lineup

PREVIEW_SIZE = 440
PREVIEW_SPAN = 2.0      # metres shown from top to bottom


def import_model(path):
    before = set(bpy.data.objects)
    suffix = path.suffix.lower()
    if suffix == ".blend":
        with bpy.data.libraries.load(str(path)) as (source, loaded):
            loaded.objects = source.objects
        for obj in loaded.objects:
            if obj.type in ("MESH", "ARMATURE", "EMPTY"):
                bpy.context.scene.collection.objects.link(obj)
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    else:
        raise ValueError(f"cannot read {suffix} files")
    return [obj for obj in bpy.data.objects if obj not in before]


def remove_bone_markers(objects):
    """Some importers add small meshes only used to draw bones; they are not part of the model."""
    markers = {bone.custom_shape for obj in objects if obj.type == "ARMATURE"
               for bone in obj.pose.bones if bone.custom_shape}
    kept = [obj for obj in objects if obj not in markers]
    for obj in objects:
        if obj.type == "ARMATURE":
            for bone in obj.pose.bones:
                bone.custom_shape = None
    for marker in markers:
        bpy.data.objects.remove(marker)
    return kept


def keep_only_visible_objects():
    """Rigs hide their control shapes and helper objects; those are not part of the model."""
    for obj in [obj for obj in bpy.data.objects if not obj.visible_get()]:
        bpy.data.objects.remove(obj)
    return list(bpy.data.objects)


def add_model(model_path, output_path):
    path = Path(model_path).resolve()
    if path.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path))
        imported = keep_only_visible_objects()
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        imported = import_model(path)
    imported = remove_bone_markers(imported)
    if not any(obj.type == "MESH" for obj in imported):
        raise ValueError("the file has no meshes")
    or2_blender.bake_colours([o for o in imported if o.type == "MESH"])
    or2_blender.show_colour_images_in_previews([m for m in bpy.data.materials if m.use_nodes and m.node_tree])
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(output_path).resolve()))


def driver_joints(rig, driver_meshes):
    def joint(name):
        return rig.matrix_world @ rig.data.bones[name].head_local

    return or2_lineup.DriverJoints(
        head_top=max((o.matrix_world @ v.co).z for o in driver_meshes for v in o.data.vertices),
        head_joint=joint("kao_jnt").z,
        waist=joint("kosi").z,
        shoulder_width=abs(joint("ude_l_jnt").x),
        shoulder_height=joint("ude_l_jnt").z)


def append_model(model_blend):
    """Brings the model in as plain meshes in their posed shape, without rigs or parents."""
    before = set(bpy.data.objects)
    import_model(Path(model_blend).resolve())
    added = [obj for obj in bpy.data.objects if obj not in before]
    graph = bpy.context.evaluated_depsgraph_get()
    meshes = []
    for obj in added:
        if obj.type != "MESH" or obj.hide_render:
            continue
        evaluated = obj.evaluated_get(graph)
        mesh = bpy.data.meshes.new_from_object(evaluated, depsgraph=graph)
        world = evaluated.matrix_world.copy()
        mesh.transform(world)
        if world.determinant() < 0:
            mesh.flip_normals()
        copy = bpy.data.objects.new(f"model_{len(meshes)}", mesh)
        for index, slot in enumerate(obj.material_slots):
            mesh.materials[index] = slot.material
        meshes.append(copy)
    for obj in added:
        bpy.data.objects.remove(obj)
    for mesh in meshes:
        bpy.context.scene.collection.objects.link(mesh)
    return meshes


def move_meshes(meshes, joints, settings):
    """Applies the line-up to all meshes together, turning their normals with them."""
    points = numpy.array([v.co for obj in meshes for v in obj.data.vertices])
    moved, rotations, used = or2_lineup.line_up(points, joints, settings)
    first = 0
    for obj in meshes:
        mesh = obj.data
        count = len(mesh.vertices)
        normals = or2_blender.corner_normals(mesh)
        turned = [Vector(rotations[first + loop.vertex_index] @ numpy.array(normal))
                  for loop, normal in zip(mesh.loops, normals)]
        mesh.vertices.foreach_set("co", moved[first:first + count].astype(numpy.float32).ravel())
        if hasattr(mesh, "use_auto_smooth"):
            mesh.use_auto_smooth = True
        mesh.normals_split_custom_set(turned)
        mesh.update()
        first += count
    return used


def render_view(objects, direction, path):
    scene = bpy.context.scene
    for obj in scene.objects:
        obj.hide_render = obj.type == "MESH" and obj not in objects
    camera = scene.camera
    target = Vector((0.0, -0.15, 0.9))
    camera.location = target + direction * 5
    camera.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    picture = bpy.data.images.load(str(path), check_existing=False)
    pixels = numpy.array(picture.pixels[:], dtype=numpy.float32).reshape(PREVIEW_SIZE, PREVIEW_SIZE, 4)
    bpy.data.images.remove(picture)
    return pixels


def over(picture, layer, opacity, tint=None):
    alpha = layer[..., 3:] * opacity
    colour = layer[..., :3] if tint is None else layer[..., :3] * 0.3 + numpy.array(tint) * 0.7
    return picture * (1 - alpha) + colour * alpha


def render_preview(driver_meshes, model_meshes, output_path):
    """Front and side views of the model, with the original driver drawn over it in orange."""
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x = scene.render.resolution_y = PREVIEW_SIZE
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    camera = bpy.data.objects.new("preview_camera", bpy.data.cameras.new("preview_camera"))
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = PREVIEW_SPAN
    scene.collection.objects.link(camera)
    scene.camera = camera

    shown_driver = [o for o in driver_meshes if "or2_alternate" not in o]
    scratch = Path(output_path).with_suffix(".view.png")
    views = []
    for direction in (Vector((0, -1, 0)), Vector((1, 0, 0))):
        picture = numpy.full((PREVIEW_SIZE, PREVIEW_SIZE, 3), 0.28, dtype=numpy.float32)
        picture = over(picture, render_view(model_meshes, direction, scratch), 1.0)
        picture = over(picture, render_view(shown_driver, direction, scratch), 0.35, tint=(1.0, 0.55, 0.1))
        views.append(picture)
    scratch.unlink()

    divider = numpy.ones((PREVIEW_SIZE, 4, 3), dtype=numpy.float32) * 0.6
    combined = numpy.concatenate([views[0], divider, views[1]], axis=1)
    height, width = combined.shape[:2]
    image = bpy.data.images.new("preview", width, height, alpha=True)
    image.pixels.foreach_set(numpy.dstack([combined, numpy.ones((height, width))]).astype(numpy.float32).ravel())
    image.filepath_raw = str(output_path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    for mesh in driver_meshes + model_meshes:
        mesh.hide_render = False
    bpy.data.objects.remove(camera)


def line_up(model_blend, settings_path, output_path, preview_path=None):
    rig = next(o for o in bpy.data.objects if o.type == "ARMATURE" and "or2_character" in o)
    driver_meshes = [o for o in bpy.data.objects if o.type == "MESH" and "or2_object" in o]
    for leftover in [o for o in bpy.data.objects if o.type == "CAMERA"]:
        bpy.data.objects.remove(leftover)
    settings = or2_lineup.Lineup.from_dict(json.loads(Path(settings_path).read_text()))

    model_meshes = append_model(model_blend)
    used = move_meshes(model_meshes, driver_joints(rig, driver_meshes), settings)
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(output_path).resolve()))
    if preview_path:
        render_preview(driver_meshes, model_meshes, Path(preview_path).resolve())
    print(f"LINEUP {json.dumps(used)}")


def main():
    command, *arguments = sys.argv[sys.argv.index("--") + 1:]
    {"add": add_model, "line-up": line_up}[command](*arguments)


main()
