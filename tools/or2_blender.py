"""Reading a driver's Blender meshes back into game data. Shared by import and export.

Every imported mesh carries custom properties saying where it came from, so keep
those objects (edit, add or delete geometry inside them, but do not join them).
"""

import hashlib

import bpy
import numpy
from mathutils import Matrix, Vector

from or2_character import Submesh, Vertex

# The game is Y-up left-handed, Blender is Z-up right-handed
GAME_TO_BLENDER = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))


def tag_for_export(obj, object_index, material_group, bone_names, stored_to_blender):
    obj["or2_object"] = object_index
    obj["or2_material_group"] = material_group
    obj["or2_bones"] = ",".join(bone_names)
    obj["or2_transform"] = [value for row in stored_to_blender for value in row]
    obj["or2_fingerprint"] = fingerprint(obj)


def is_unchanged(obj):
    return obj["or2_fingerprint"] == fingerprint(obj)


def fingerprint(obj):
    obj.data.update()
    submesh = read_submesh(obj)
    corners = [submesh.vertices[i] for triangle in submesh.triangles for i in triangle]
    summary = [[round(value, 3) for value in (*c.position, *c.normal, *c.uv, *c.blend_weights)]
               for c in corners]
    return hashlib.sha1(repr(summary).encode()).hexdigest()


def material_image(material):
    """The image plugged into the material's base colour, or None."""
    if not material or not material.use_nodes:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED" and node.inputs["Base Color"].is_linked:
            source = node.inputs["Base Color"].links[0].from_node
            return source.image if source.type == "TEX_IMAGE" else None
    return None


def image_pixels(image):
    """8-bit RGBA, shape (height, width, 4), top row first."""
    width, height = image.size
    pixels = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    return (pixels.reshape(height, width, 4)[::-1] * 255.0 + 0.5).astype(numpy.uint8)


def image_fingerprint(image):
    return hashlib.sha1(image_pixels(image).tobytes()).hexdigest()


def tag_texture_slot(material, slot):
    material["or2_texture"] = slot
    material["or2_fingerprint"] = image_fingerprint(material_image(material))


def texture_slot(obj):
    """The game texture the object's material stands for, or None if it has none."""
    material = obj.data.materials[0] if obj.data.materials else None
    if material is None:
        return None
    if "or2_texture" not in material:
        raise ValueError(f"{obj.name}: material '{material.name}' is not one of the driver's texNN materials. "
                         "Change the image inside a texNN material instead.")
    return material["or2_texture"]


def texture_ready_pixels(image, largest=1024):
    """Pixels resized to the power-of-two sides the game expects."""
    sides = [min(largest, 2 ** max(2, round(numpy.log2(side)))) for side in image.size]
    if list(image.size) == sides:
        return image_pixels(image)
    resized = image.copy()
    resized.scale(*sides)
    pixels = image_pixels(resized)
    bpy.data.images.remove(resized)
    return pixels


def stored_to_blender(obj):
    values = list(obj["or2_transform"])
    return Matrix([values[row:row + 4] for row in range(0, 16, 4)])


def corner_normals(mesh):
    if hasattr(mesh, "calc_normals_split"):     # before Blender 4.1
        mesh.calc_normals_split()
        return [loop.normal.copy() for loop in mesh.loops]
    return [Vector(normal.vector) for normal in mesh.corner_normals]


def vertex_weights(obj, mesh_vertex, bone_names):
    """Weights in the part's bone order, normalised. Rigid parts store none."""
    if len(bone_names) == 1:
        return ()
    by_bone = {obj.vertex_groups[g.group].name: g.weight for g in mesh_vertex.groups if g.weight > 0.0005}
    strangers = sorted(set(by_bone) - set(bone_names))
    if strangers:
        raise ValueError(f"{obj.name}: weighted to {strangers}, but this part can only use {bone_names}")
    weights = [by_bone.get(name, 0.0) for name in bone_names]
    total = sum(weights)
    if total == 0.0:
        raise ValueError(f"{obj.name}: vertex {mesh_vertex.index} has no weight on any of {bone_names}")
    return tuple(weight / total for weight in weights)


def read_submesh(obj):
    """The object's geometry in the space the game stores it in."""
    mesh = obj.data
    mesh.calc_loop_triangles()
    to_blender = stored_to_blender(obj)
    in_rig_space = obj.parent.matrix_world.inverted() @ obj.matrix_world if obj.parent else obj.matrix_world
    position_transform = to_blender.inverted() @ in_rig_space
    normal_transform = position_transform.to_3x3().inverted().transposed()

    bone_names = obj["or2_bones"].split(",")
    positions = [tuple(position_transform @ v.co) for v in mesh.vertices]
    weights = [vertex_weights(obj, v, bone_names) for v in mesh.vertices]
    normals = corner_normals(mesh)
    uv_layer = mesh.uv_layers.active.data if mesh.uv_layers.active and mesh.polygons else None

    vertices, triangles, index_of = [], [], {}
    for triangle in mesh.loop_triangles:
        corners = []
        for loop_index in triangle.loops:
            vertex_index = mesh.loops[loop_index].vertex_index
            normal = tuple((normal_transform @ normals[loop_index]).normalized())
            u, v = uv_layer[loop_index].uv if uv_layer else (0.0, 0.0)
            vertex = Vertex(positions[vertex_index], normal, (u, 1.0 - v), weights[vertex_index])
            key = (vertex_index, tuple(round(x, 4) for x in (*normal, u, v)))
            if key not in index_of:
                index_of[key] = len(vertices)
                vertices.append(vertex)
            corners.append(index_of[key])
        # The importer reversed the winding to make up for the mirrored axes
        a, b, c = corners
        triangles.append((a, c, b))
    return Submesh(vertices, triangles, None, obj["or2_material_group"])
