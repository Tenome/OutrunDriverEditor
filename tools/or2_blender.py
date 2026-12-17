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


BAKED_NODE_NAME = "or2_baked_colour"


def images_feeding(socket, found, visited=None):
    """Colour images (not data maps such as normals) that feed the socket, following links through node groups."""
    visited = visited if visited is not None else set()
    for link in socket.links:
        node = link.from_node
        if node in visited:
            continue
        visited.add(node)
        if node.type == "TEX_IMAGE" and node.image and node.image.colorspace_settings.name != "Non-Color":
            found.append(node.image)
        for source in node.inputs:
            images_feeding(source, found, visited)
        if node.type == "GROUP" and node.node_tree:
            group_output = next((n for n in node.node_tree.nodes if n.type == "GROUP_OUTPUT"), None)
            for source in (group_output.inputs if group_output else []):
                images_feeding(source, found, visited)


def material_image(material):
    """The picture that colours the material: the image plugged into its base colour, however many
    nodes (tints, node groups) lie between. Failing that, its largest colour image. None if it has none."""
    if not material or not material.use_nodes:
        return None
    baked = material.node_tree.nodes.get(BAKED_NODE_NAME)
    if baked and baked.image:
        return baked.image
    shaders = [node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"]
    for shader in shaders:
        found = []
        images_feeding(shader.inputs["Base Color"], found)
        if found:
            return found[0]
    colour_images = [node.image for node in material.node_tree.nodes
                     if node.type == "TEX_IMAGE" and node.image and node.image.colorspace_settings.name != "Non-Color"]
    return max(colour_images, key=lambda image: image.size[0] * image.size[1], default=None)


def show_colour_images_in_previews(materials):
    """Blender's solid-colour preview draws each material's active image node. Make that the colour image,
    not whichever data map (normal, mask) a shader group happens to leave active."""
    for material in materials:
        image = material_image(material)
        node = next((n for n in material.node_tree.nodes if n.type == "TEX_IMAGE" and n.image == image), None) \
            if image else None
        if node:
            material.node_tree.nodes.active = node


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


def needs_baking(material):
    """True if the material's colour is made by shader nodes (tints, node groups) rather than being one image."""
    if not material or not material.use_nodes or BAKED_NODE_NAME in material.node_tree.nodes:
        return False
    for shader in (n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"):
        links = shader.inputs["Base Color"].links
        if links and links[0].from_node.type == "TEX_IMAGE":
            return False
    return True


def bake_colours(objects, size=1024):
    """Draws the colour of every node-made material into a picture with Cycles, as Blender shows it.

    Each such material gets an image node named BAKED_NODE_NAME, which material_image then prefers.
    """
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.render.bake.use_pass_direct = False
    scene.render.bake.use_pass_indirect = False
    scene.render.bake.use_pass_color = True
    scene.render.bake.margin = 8
    biggest_user = {}
    for obj in objects:
        if obj.type != "MESH" or not obj.data.uv_layers:
            continue
        for material in obj.data.materials:
            if needs_baking(material) and len(obj.data.polygons) > len(
                    biggest_user[material].data.polygons if material in biggest_user else ()):
                biggest_user[material] = obj
    for material, obj in biggest_user.items():
        picture = bpy.data.images.new(f"baked_{material.name}", size, size, alpha=True)
        node = material.node_tree.nodes.new("ShaderNodeTexImage")
        node.name = BAKED_NODE_NAME
        node.image = picture
        material.node_tree.nodes.active = node
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        for slot_number, slot in enumerate(obj.material_slots):     # only this material is baked
            if slot.material != material:
                continue
            obj.active_material_index = slot_number
        bpy.ops.object.bake(type="DIFFUSE")
        picture.pack()
