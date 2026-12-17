"""Renders a car mesh file as the game would assemble it outdoors: body, doors, wheels and so on.

    blender --background --python car_preview_blender.py -- <game folder> <car> <image folder> [mesh .sz]

Without a mesh file the car installed in the game is shown.
"""

import sys
import tempfile
import zlib
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))
import or2_car
import or2_character

# Camera directions in Blender space, where the car's nose points along +Y
VIEWS = {"front": (5, 8, 3), "rear": (-5, -8, 3), "side": (10, 0, 0.5)}


def blender_position(position):
    """Both are right-handed; car space has Y up and Blender Z up."""
    x, y, z = position
    return (x, -z, y)


def texture_material(textures, index, folder, materials):
    if index not in materials:
        material = bpy.data.materials.new(f"tex{index}")
        material.use_nodes = True
        if index is not None:
            path = folder / f"tex{index}.dds"
            path.write_bytes(textures[index])
            node = material.node_tree.nodes.new("ShaderNodeTexImage")
            node.image = bpy.data.images.load(str(path))
            node.image.pack()
            material.node_tree.nodes.active = node
        materials[index] = material
    return materials[index]


def add_object(package, object_index, offset, textures, folder, materials):
    for submesh in package.object_submeshes(object_index):
        if not submesh.triangles:
            continue
        mesh = bpy.data.meshes.new(f"object{object_index}")
        positions = [blender_position(tuple(a + b for a, b in zip(v.position, offset))) for v in submesh.vertices]
        mesh.from_pydata(positions, [], submesh.triangles)
        uv_layer = mesh.uv_layers.new()
        for loop in mesh.loops:
            u, v = submesh.vertices[loop.vertex_index].uv
            uv_layer.data[loop.index].uv = (u, 1.0 - v)
        mesh.materials.append(texture_material(textures, submesh.texture_index, folder, materials))
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(mesh.name, mesh))


def build_car(package, layout, folder):
    textures, materials = package.textures(), {}
    add_object(package, layout.body, (0, 0, 0), textures, folder, materials)
    for part in [*layout.doors, layout.steering_wheel]:
        add_object(package, part.object_number, part.position, textures, folder, materials)
    for wheel in layout.wheels:
        add_object(package, wheel.tyre, wheel.position, textures, folder, materials)


def render_views(image_folder):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.display.shading.show_backface_culling = True     # as the game draws
    scene.render.resolution_x, scene.render.resolution_y = 900, 500
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    camera.data.type, camera.data.ortho_scale = "ORTHO", 5.2
    scene.collection.objects.link(camera)
    scene.camera = camera
    target = Vector((0, 0, 0.6))
    for name, direction in VIEWS.items():
        camera.location = target + Vector(direction)
        camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(Path(image_folder) / f"{name}.png")
        bpy.ops.render.render(write_still=True)


def main():
    game_folder, car, image_folder, *mesh_file = sys.argv[sys.argv.index("--") + 1:]
    mesh_file = Path(mesh_file[0]) if mesh_file else or2_car.mesh_path(game_folder, car)
    package = or2_character.PmtPackage(zlib.decompress(mesh_file.read_bytes()))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    with tempfile.TemporaryDirectory() as texture_folder:
        build_car(package, or2_car.read_layouts(game_folder)[car], Path(texture_folder))
        render_views(image_folder)


main()
