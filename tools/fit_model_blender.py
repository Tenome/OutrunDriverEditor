"""Step 2 of putting your own model on a driver: turns it into the driver's parts.

    blender --background <prepared>.blend --python fit_model_blender.py -- <output .blend>

Every mesh that did not come from the driver is treated as your model, as it is
currently posed. It gets the bone weights of the nearest spot on the driver, is cut
into the driver's parts, and its textures are packed into the driver's first texture.
The prepared file comes from lineup_blender.py. Export the output with
export_driver_blender.py.
"""

import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import bpy
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc

sys.path.insert(0, str(Path(__file__).parent))
import or2_blender

ATLAS_SIZE = 1024
TILE_BORDER = 4
SMALLEST_WEIGHT = 0.05
MOST_SETTLING_PASSES = 50

# The next bone from each bone towards the hips
BONE_TOWARDS_HIPS = {"kao_jnt": "kubi", "kubi": "mune_jnt", "mune_jnt": "kosi"}
for side in "lr":
    BONE_TOWARDS_HIPS.update({
        f"te_{side}": f"hiji_{side}_jnt", f"hiji_{side}_jnt": f"ude_{side}_jnt",
        f"ude_{side}_jnt": f"kata_{side}_n_x", f"kata_{side}_n_x": "mune_jnt",
        f"sune_{side}_jnt": f"momo_{side}_jnt", f"momo_{side}_jnt": "kosi"})

# OutRun2006Tweaks moves these parts with the head whatever their weights say
PARTS_PINNED_TO_HEAD = {"dr_s00": {5, 6, 9}}


@dataclass
class Corner:
    position: Vector
    normal: Vector
    uv: tuple
    weights: dict       # bone name -> weight


def rig_space(rig, obj):
    return rig.matrix_world.inverted() @ obj.matrix_world


class DriverSurface:
    """The original driver, used to look up bone weights by position."""

    def __init__(self, rig, meshes):
        points, self.faces, self.weights = [], [], []
        for obj in meshes:
            first = len(points)
            to_rig = rig_space(rig, obj)
            for vertex in obj.data.vertices:
                points.append(to_rig @ vertex.co)
                weights = defaultdict(float)
                for group in vertex.groups:
                    name = obj.vertex_groups[group.group].name
                    # Hair bones swing by themselves, so your model follows the head instead
                    weights["kao_jnt" if name.startswith("hair_") else name] += group.weight
                self.weights.append(weights)
            obj.data.calc_loop_triangles()
            self.faces += [[first + i for i in t.vertices] for t in obj.data.loop_triangles]
        self.points = points
        self.tree = BVHTree.FromPolygons(points, self.faces)

    def weights_at(self, position):
        location, _, face, _ = self.tree.find_nearest(position)
        corners = self.faces[face]
        blend = poly_3d_calc([self.points[i] for i in corners], location)
        weights = defaultdict(float)
        for index, share in zip(corners, blend):
            for bone, weight in self.weights[index].items():
                weights[bone] += weight * share
        strong = {bone: w for bone, w in weights.items() if w >= SMALLEST_WEIGHT}
        total = sum(strong.values())
        return {bone: w / total for bone, w in strong.items()}


def flat_colour(material):
    """The plain colour of a material without a texture, as stored in an image (sRGB)."""
    shader = next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None) \
        if material and material.use_nodes else None
    linear = shader.inputs["Base Color"].default_value if shader else (0.6, 0.6, 0.6, 1.0)
    return (*(channel ** (1 / 2.2) for channel in linear[:3]), 1.0)


class TextureAtlas:
    """A grid with one tile per material of the model."""

    def __init__(self, materials):
        self.columns = math.ceil(math.sqrt(len(materials)))
        self.tile = ATLAS_SIZE // self.columns
        self.pixels = numpy.zeros((ATLAS_SIZE, ATLAS_SIZE, 4), dtype=numpy.float32)
        self.cells = {}
        for number, material in enumerate(materials):
            row, column = divmod(number, self.columns)
            self.cells[material] = (row, column)
            x, y = column * self.tile, row * self.tile
            self.pixels[y:y + self.tile, x:x + self.tile] = self.tile_pixels(material)

    def tile_pixels(self, material):
        inner = self.tile - 2 * TILE_BORDER
        image = or2_blender.material_image(material)
        if image:
            copy = image.copy()
            copy.scale(inner, inner)
            picture = or2_blender.image_pixels(copy)[::-1] / 255.0     # bottom row first, like UVs
            bpy.data.images.remove(copy)
        else:
            colour = flat_colour(material)
            picture = numpy.full((inner, inner, 4), colour, dtype=numpy.float32)
        return numpy.pad(picture, ((TILE_BORDER,) * 2, (TILE_BORDER,) * 2, (0, 0)), mode="edge")

    def place(self, material, uvs):
        """Moves one triangle's UVs into its material's tile. Tiling UVs are clamped."""
        row, column = self.cells[material]
        shift = [math.floor(min(uv[axis] for uv in uvs)) for axis in (0, 1)]
        placed = []
        for uv in uvs:
            u, v = [min(max(uv[axis] - shift[axis], 0.0), 1.0) for axis in (0, 1)]
            inner = self.tile - 2 * TILE_BORDER
            placed.append(((column * self.tile + TILE_BORDER + u * inner) / ATLAS_SIZE,
                           (row * self.tile + TILE_BORDER + v * inner) / ATLAS_SIZE))
        return placed

    def image(self):
        image = bpy.data.images.new("fitted_atlas", ATLAS_SIZE, ATLAS_SIZE, alpha=True)
        image.pixels.foreach_set(self.pixels.astype(numpy.float32).ravel())
        image.pack()
        return image


def model_triangles(rig, model_meshes, surface):
    """The posed model as (material, [Corner, Corner, Corner])."""
    graph = bpy.context.evaluated_depsgraph_get()
    triangles = []
    for obj in model_meshes:
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.to_mesh()
        mesh.calc_loop_triangles()
        to_rig = rig_space(rig, obj)
        normal_to_rig = to_rig.to_3x3().inverted().transposed()
        mirrored = to_rig.determinant() < 0
        positions = [to_rig @ v.co for v in mesh.vertices]
        weights = [surface.weights_at(p) for p in positions]
        normals = or2_blender.corner_normals(mesh)
        uv_layer = mesh.uv_layers.active.data if mesh.uv_layers.active else None

        for triangle in mesh.loop_triangles:
            material = (obj.material_slots[triangle.material_index].material
                        if obj.material_slots else None)
            corners = []
            for loop_index in triangle.loops:
                index = mesh.loops[loop_index].vertex_index
                uv = tuple(uv_layer[loop_index].uv) if uv_layer else (0.5, 0.5)
                corners.append(Corner(positions[index], (normal_to_rig @ normals[loop_index]).normalized(),
                                      uv, weights[index]))
            if mirrored:
                corners.reverse()
            triangles.append((material, corners))
        evaluated.to_mesh_clear()
    return triangles


def point_key(corner):
    return tuple(round(x, 4) for x in corner.position)


def total_weight(weight_sets, bone):
    return sum(weights.get(bone, 0.0) for weights in weight_sets)


def dominant_bone(weight_sets, bones=None):
    bones = bones or sorted({bone for weights in weight_sets for bone in weights})
    return max(bones, key=lambda bone: total_weight(weight_sets, bone))


def holds(part, weight_sets):
    """Whether the part has at least one bone of every corner."""
    return all(set(weights) & set(part[0]) for weights in weight_sets)


def choose_part(weight_sets, parts):
    """The part whose bones hold most of a triangle's weight; ties go to fewer bones."""
    def coverage(part):
        bones = part[0]
        return (round(sum(total_weight(weight_sets, b) for b in bones), 4), -len(bones))
    return max(parts, key=coverage)


def restrict(weights, bones):
    kept = {bone: w for bone, w in weights.items() if bone in bones}
    total = sum(kept.values())
    return {bone: w / total for bone, w in kept.items()}


def steps_to_hips(bone):
    steps = 0
    while bone in BONE_TOWARDS_HIPS:
        bone, steps = BONE_TOWARDS_HIPS[bone], steps + 1
    return steps


def next_bone_towards_hips(bone, available):
    bone = BONE_TOWARDS_HIPS.get(bone, "kosi")
    while bone not in available and bone in BONE_TOWARDS_HIPS:
        bone = BONE_TOWARDS_HIPS[bone]
    return bone


def settle_weights(triangles, parts):
    """Gives each point one set of weights for the whole model, and each triangle a part
    able to hold them. Parts that meet at a point then move it identically, so no seams
    open. Where no part can hold a triangle, its outermost point moves a bone towards the
    hips. Weights only lose bones or move that way, so this always settles.
    Returns (part, corners) pairs."""
    weights = {point_key(c): c.weights for corners in triangles for c in corners}
    available = {bone for bones, _ in parts for bone in bones}
    for _ in range(MOST_SETTLING_PASSES):
        chosen, changed = [], False
        for corners in triangles:
            keys = [point_key(c) for c in corners]
            holders = [part for part in parts if holds(part, [weights[k] for k in keys])]
            if not holders:
                outermost = max(keys, key=lambda k: steps_to_hips(dominant_bone([weights[k]])))
                bone = next_bone_towards_hips(dominant_bone([weights[outermost]]), available)
                weights[outermost] = {bone: 1.0}
                changed = True
                continue
            part = choose_part([weights[k] for k in keys], holders)
            chosen.append((part, corners))
            for key in keys:
                if not set(weights[key]) <= set(part[0]):
                    weights[key] = restrict(weights[key], part[0])
                    changed = True
        if not changed:
            for corners in triangles:
                for corner in corners:
                    corner.weights = weights[point_key(corner)]
            return chosen
    raise ValueError("could not find weights that every part can hold")


def assign_to_parts(triangles, parts):
    """Returns object index -> triangles. Hands are separate objects in the game, moved
    only by their hand bone, so they are not blended into the parts they touch."""
    hand_parts = {bones[0]: index for bones, index in parts if bones[0].startswith("te_")}
    body_parts = [part for part in parts if part[1] not in hand_parts.values()]

    triangles_of_part, body_triangles = defaultdict(list), []
    for corners in triangles:
        bone = dominant_bone([c.weights for c in corners])
        if bone in hand_parts:
            for corner in corners:
                corner.weights = {bone: 1.0}
            triangles_of_part[hand_parts[bone]].append(corners)
        else:
            body_triangles.append(corners)

    for (_, index), corners in settle_weights(body_triangles, body_parts):
        triangles_of_part[index].append(corners)
    return triangles_of_part


def rebuild_mesh(obj, rig, triangles, material):
    """Replaces the object's geometry. triangles: lists of three Corners, rig space."""
    bone_names = obj["or2_bones"].split(",")
    to_object = rig_space(rig, obj).inverted()
    positions, weights, faces, uvs, normals, index_of = [], [], [], [], [], {}
    for corners in triangles:
        face = []
        for corner in corners:
            key = tuple(round(x, 5) for x in corner.position)
            if key not in index_of:
                index_of[key] = len(positions)
                positions.append(to_object @ corner.position)
                weights.append(corner.weights)
            face.append(index_of[key])
        if len(set(face)) == 3:
            faces.append(face)
            uvs += [c.uv for c in corners]
            normals += [c.normal for c in corners]

    mesh = bpy.data.meshes.new(obj.data.name)
    mesh.from_pydata(positions, [], faces)
    uv_layer = mesh.uv_layers.new()
    for loop, uv in zip(uv_layer.data, uvs):
        loop.uv = uv
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    if hasattr(mesh, "use_auto_smooth"):
        mesh.use_auto_smooth = True
    if faces:
        mesh.normals_split_custom_set(normals)
    mesh.materials.append(material)
    obj.data = mesh

    obj.vertex_groups.clear()
    groups = [obj.vertex_groups.new(name=bone) for bone in bone_names]
    for index, vertex_weights in enumerate(weights):
        kept = [vertex_weights.get(bone, 0.0) for bone in bone_names]
        total = sum(kept)
        for number, group in enumerate(groups):
            share = kept[number] / total if total else float(number == 0)
            if share > 0.0:
                group.add([index], share, "REPLACE")


def main():
    output_path = sys.argv[sys.argv.index("--") + 1]
    rig = next(o for o in bpy.data.objects if o.type == "ARMATURE" and "or2_character" in o)
    driver_meshes = [o for o in bpy.data.objects if o.type == "MESH" and "or2_object" in o]
    model_meshes = [o for o in bpy.data.objects if o.type == "MESH" and "or2_object" not in o]
    if not model_meshes:
        raise ValueError("there is no model to fit; run lineup_blender.py first")

    surface = DriverSurface(rig, [o for o in driver_meshes if "or2_alternate" not in o])
    triangles = model_triangles(rig, model_meshes, surface)
    atlas = TextureAtlas(list(dict.fromkeys(material for material, _ in triangles)))
    for material, corners in triangles:
        for corner, uv in zip(corners, atlas.place(material, [c.uv for c in corners])):
            corner.uv = uv

    material = next(m for m in bpy.data.materials if m.get("or2_texture") == 0)
    node = next(n for n in material.node_tree.nodes if n.type == "TEX_IMAGE")
    node.image = atlas.image()

    # One target mesh per part (its biggest); the part's other meshes are emptied
    meshes_of_part = defaultdict(list)
    for obj in driver_meshes:
        meshes_of_part[obj["or2_object"]].append(obj)
    targets = {index: max(meshes, key=lambda o: len(o.data.polygons)) for index, meshes in meshes_of_part.items()}

    pinned = PARTS_PINNED_TO_HEAD.get(rig["or2_character"], set())
    main_parts = [(target["or2_bones"].split(","), index, len(target.data.polygons))
                  for index, target in targets.items()
                  if "or2_alternate" not in target and index not in pinned]
    biggest_with_bones = {}
    for bones, index, size in sorted(main_parts, key=lambda part: part[2]):
        biggest_with_bones[frozenset(bones)] = (bones, index)
    parts = list(biggest_with_bones.values())

    triangles_of_part = assign_to_parts([corners for _, corners in triangles], parts)
    # Other hand poses show the same hand as the gripping pose
    for index, target in targets.items():
        if "or2_alternate" in target:
            gripping = next(i for bones, i in parts if bones == target["or2_bones"].split(","))
            triangles_of_part[index] = triangles_of_part[gripping]

    for index, meshes in meshes_of_part.items():
        for obj in meshes:
            geometry = triangles_of_part[index] if obj == targets[index] else []
            rebuild_mesh(obj, rig, geometry, material)

    for obj in model_meshes:
        bpy.data.objects.remove(obj)
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(output_path).resolve()))
    print(f"FITTED {len(triangles)} triangles")


main()
