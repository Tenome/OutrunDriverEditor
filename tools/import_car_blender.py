"""Reshapes one of the game's cars into a custom car model and writes the new mesh file.

    blender --background --python import_car_blender.py --
        <game folder> <car to replace> <model> <output .sz> [--turn-around]

The model needs its wheels to be separate geometry, with "tire", "tyre" or "wheel" in their
material or object names, and its nose towards Blender's front view (-Y); --turn-around
is for models that face the other way.

Only the looks change. The game still drives the replaced car: its handling, collision,
wheel positions and driver seats stay as they were, so the model is sized to match it.
"""

import argparse
import math
import re
import sys
import zlib
from dataclasses import dataclass, replace
from pathlib import Path

import bpy
import numpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))
import or2_blender
import or2_car
from or2_character import PmtPackage, Submesh, Vertex
from xxhash32 import xxh32
from or2_writer import MeshFileWriter, build_dxt1_dds, halve

# The car selection screen unpacks a car's textures and vertices into a block of this size.
# A bigger car crashes the game.
VIDEO_MEMORY_LIMIT = 0xFA000
LARGEST_BODY_RATIO = 1.15   # how much longer or wider than the game's car a model may be before it is shrunk

PICTURE_SIDE_WHEN_TWEAKS_HOLDS_THEM = 64   # the car's own pictures are this small if Tweaks loads the full-size ones
SMALLEST_PICTURE_BEFORE_REDUCING = 128   # pictures are halved down to this before the geometry is reduced instead
GEOMETRY_SAFETY = 0.9                    # aim a little under the limit when reducing the geometry
MOST_REDUCTIONS = 6

ATLAS_SIZE = 512            # the picture that joined materials share
ATLAS_MARGIN = 2           # pixels kept clear around each material so neighbours do not bleed in

WHEEL_NAME = re.compile(r"tire|tyre|wheel", re.IGNORECASE)

MODEL_IMPORTERS = {
    ".obj": lambda path: (bpy.ops.wm.obj_import if hasattr(bpy.ops.wm, "obj_import")
                          else bpy.ops.import_scene.obj)(filepath=path),     # the importer's name changed in Blender 3.2
    ".fbx": lambda path: bpy.ops.import_scene.fbx(filepath=path),
    ".glb": lambda path: bpy.ops.import_scene.gltf(filepath=path),
    ".gltf": lambda path: bpy.ops.import_scene.gltf(filepath=path),
}


@dataclass
class Corner:
    position: Vector        # car space: Y up, nose towards -Z
    normal: Vector
    uv: tuple


@dataclass
class Triangle:
    corners: tuple
    material: object        # the Blender material, or None
    is_wheel: bool


def load_model(path):
    if path.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path))
        return
    if path.suffix.lower() not in MODEL_IMPORTERS:
        raise ValueError(f"cannot read {path.suffix} files; use .obj, .fbx, .glb, .gltf or .blend")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    MODEL_IMPORTERS[path.suffix.lower()](str(path))


def car_space(vector, turn_around):
    """From a Blender model facing -Y to the game's car facing -Z. Both are right-handed."""
    x, y, z = vector
    return Vector((x, z, -y)) if turn_around else Vector((-x, z, y))


def read_triangles(turn_around):
    triangles = []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or not obj.visible_get():
            continue
        mesh = obj.data
        mesh.calc_loop_triangles()
        normals = or2_blender.corner_normals(mesh)
        normal_transform = obj.matrix_world.to_3x3().inverted().transposed()
        uv_layer = mesh.uv_layers.active.data if mesh.uv_layers.active else None

        for triangle in mesh.loop_triangles:
            material = obj.material_slots[triangle.material_index].material if obj.material_slots else None
            corners = tuple(
                Corner(car_space(obj.matrix_world @ mesh.vertices[mesh.loops[loop].vertex_index].co, turn_around),
                       car_space((normal_transform @ normals[loop]).normalized(), turn_around),
                       tuple(uv_layer[loop].uv) if uv_layer else (0.0, 0.0))
                for loop in triangle.loops)
            names = [obj.name, material.name if material else ""]
            triangles.append(Triangle(corners, material, any(WHEEL_NAME.search(name) for name in names)))
    return triangles


def bounds(triangles):
    points = [corner.position for triangle in triangles for corner in triangle.corners]
    low = Vector(min(point[axis] for point in points) for axis in range(3))
    high = Vector(max(point[axis] for point in points) for axis in range(3))
    return low, high


def split_wheels(triangles):
    """(side, end) -> triangles, where side is the sign of X and end the sign of Z; None if the model has no wheels."""
    wheel_triangles = [triangle for triangle in triangles if triangle.is_wheel]
    if not wheel_triangles:
        return None
    low, high = bounds(wheel_triangles)
    middle = (low + high) / 2
    wheels = {(side, end): [] for side in (-1, 1) for end in (-1, 1)}
    for triangle in wheel_triangles:
        centre = sum((corner.position for corner in triangle.corners), Vector()) / 3
        wheels[(1 if centre.x > middle.x else -1, 1 if centre.z > middle.z else -1)].append(triangle)
    if not all(wheels.values()):
        raise ValueError("expected four wheels, one near each corner of the car")
    return wheels


@dataclass
class Fit:
    """How the model is scaled and moved so its wheels sit where the game's car has them."""
    scale: float
    offset: Vector

    def place(self, position):
        return position * self.scale + self.offset


def fit_to_car(wheels, layout):
    centres = {corner: sum(bounds(triangles), Vector()) / 2 for corner, triangles in wheels.items()}
    front_axle = (centres[(-1, -1)] + centres[(1, -1)]) / 2
    rear_axle = (centres[(-1, 1)] + centres[(1, 1)]) / 2
    axle_middle = (front_axle + rear_axle) / 2
    scale = layout.wheelbase / (rear_axle.z - front_axle.z)
    offset = Vector((-axle_middle.x * scale,
                     layout.wheel_radius - axle_middle.y * scale,
                     layout.axle_midpoint - axle_middle.z * scale))
    return Fit(scale, offset)


def fit_to_donor_body(triangles, donor_positions):
    """For a model without wheels (whose game wheels are hidden): matches its length, ground and middle to the game car's body."""
    low, high = bounds(triangles)
    donor_low = Vector(min(position[axis] for position in donor_positions) for axis in range(3))
    donor_high = Vector(max(position[axis] for position in donor_positions) for axis in range(3))
    scale = (donor_high.z - donor_low.z) / (high.z - low.z)
    middle = (low + high) / 2
    donor_middle = (donor_low + donor_high) / 2
    return Fit(scale, Vector((-middle.x * scale, -low.y * scale, donor_middle.z - middle.z * scale)))


def place_wheel(triangles, fit, donor_wheel):
    """Moves one wheel around its own axle, sized to the game's tyre radius.

    Sideways it stays where the model had it, so it lines up with the wheel arches.
    """
    low, high = bounds(triangles)
    axle = (low + high) / 2
    radius = max(high.y - low.y, high.z - low.z) / 2
    radial_scale = donor_wheel.position[1] / radius

    def place(position):
        return Vector((fit.place(position).x - donor_wheel.position[0],
                       (position.y - axle.y) * radial_scale,
                       (position.z - axle.z) * radial_scale))
    return place


def two_sided(triangle):
    """The triangle seen from either side: two sets of corners, each wound and lit to face its way.

    The game draws only the side a triangle is wound towards, and ripped models often wind
    their faces at random.
    """
    a, b, c = triangle.corners
    facing = (b.position - a.position).cross(c.position - a.position)

    def towards(side, corners):
        return [Corner(corner.position, corner.normal if corner.normal.dot(side) >= 0 else -corner.normal, corner.uv)
                for corner in corners]

    return towards(facing, (a, b, c)), towards(-facing, (a, c, b))


def facing_its_normals(triangle):
    """The triangle with the winding that faces the way its corners' normals point."""
    a, b, c = triangle.corners
    facing = (b.position - a.position).cross(c.position - a.position)
    average_normal = a.normal + b.normal + c.normal
    return [a, b, c] if facing.dot(average_normal) >= 0 else [a, c, b]


def to_submesh(triangles, place, material_group, one_sided=False):
    vertices, faces, index_of = [], [], {}
    for triangle in triangles:
        for corners in ([facing_its_normals(triangle)] if one_sided else two_sided(triangle)):
            face = []
            for corner in corners:
                u, v = corner.uv
                vertex = Vertex(tuple(place(corner.position)), tuple(corner.normal), (u, 1.0 - v), ())
                key = tuple(round(value, 4) for value in (*vertex.position, *vertex.normal, *vertex.uv))
                if key not in index_of:
                    index_of[key] = len(vertices)
                    vertices.append(vertex)
                face.append(index_of[key])
            faces.append(tuple(face))
    return Submesh(vertices, faces, None, material_group)


def surface_area(triangles):
    return sum((b.position - a.position).cross(c.position - a.position).length / 2
               for a, b, c in (triangle.corners for triangle in triangles))


class JoinedMaterials:
    """Stands in for several materials that were packed side by side into one picture."""

    def __init__(self, pixels):
        self.pixels = pixels


def has_picture(material):
    return material is not None and or2_blender.material_image(material) is not None


def shrunk_to_square(pixels, side):
    """Pixels brought down to side x side by halving, then by picking the nearest pixel."""
    while max(pixels.shape[:2]) >= 2 * side:
        pixels = halve(pixels)
    rows = numpy.arange(side) * pixels.shape[0] // side
    columns = numpy.arange(side) * pixels.shape[1] // side
    return pixels[rows][:, columns]


def join_materials(triangles, room):
    """Keeps the model's biggest pictured materials as they are and packs all the others into one shared picture,
    so that the model needs no more than `room` materials. Returns the triangles with their UVs adjusted."""
    groups = group_by_material(triangles)
    if len(groups) <= room:
        return triangles
    ranked = sorted(groups, key=lambda material: (has_picture(material), surface_area(groups[material])),
                    reverse=True)
    joined = ranked[room - 1:]
    grid = 2 ** math.ceil(math.log2(math.ceil(math.sqrt(len(joined)))))
    cell = ATLAS_SIZE // grid
    atlas = numpy.zeros((ATLAS_SIZE, ATLAS_SIZE, 4), dtype=numpy.uint8)
    cell_of = {}
    for number, material in enumerate(joined):
        row, column = divmod(number, grid)
        cell_of[material] = (row, column)
        atlas[row * cell:(row + 1) * cell, column * cell:(column + 1) * cell] = shrunk_to_square(
            material_pixels(material), cell)
    stand_in = JoinedMaterials(atlas)
    print(f"JOINED The model's {len(groups)} materials were too many for the car, so the {len(joined)} smallest "
          f"were joined into one picture")

    def into_cell(corner, shift, cell_position):
        row, column = cell_position
        room_in_cell = cell - 2 * ATLAS_MARGIN
        u = min(max(corner.uv[0] - shift[0], 0.0), 1.0)
        v = min(max(corner.uv[1] - shift[1], 0.0), 1.0)
        x = column * cell + ATLAS_MARGIN + u * room_in_cell
        y = row * cell + ATLAS_MARGIN + (1.0 - v) * room_in_cell      # the picture's rows count from the top
        return replace(corner, uv=(x / ATLAS_SIZE, 1.0 - y / ATLAS_SIZE))

    result = []
    for triangle in triangles:
        if triangle.material not in cell_of:
            result.append(triangle)
            continue
        shift = (math.floor(min(corner.uv[0] for corner in triangle.corners)),
                 math.floor(min(corner.uv[1] for corner in triangle.corners)))
        corners = tuple(into_cell(corner, shift, cell_of[triangle.material]) for corner in triangle.corners)
        result.append(replace(triangle, corners=corners, material=stand_in))
    return result


def material_pixels(material):
    """The material's picture, or a plain square of its colour if it has none."""
    if isinstance(material, JoinedMaterials):
        return material.pixels
    image = or2_blender.material_image(material)
    if image:
        return or2_blender.texture_ready_pixels(image)
    colour = material.diffuse_color if material else (0.5, 0.5, 0.5, 1.0)
    srgb = [round(255 * value ** (1 / 2.2)) for value in colour[:3]]
    return numpy.full((4, 4, 4), [*srgb, 255], dtype=numpy.uint8)


def group_by_material(triangles):
    groups = {}
    for triangle in triangles:
        groups.setdefault(triangle.material, []).append(triangle)
    return groups


class TooMuchGeometry(Exception):
    def __init__(self, keep_ratio):
        super().__init__("the model has too much geometry to fit in the game's memory for a car")
        self.keep_ratio = keep_ratio      # the share of the model's triangles that should fit


class CarBuilder:
    def __init__(self, source_file, layout, one_sided=False, pictures_for_tweaks=False):
        self.layout = layout
        self.pictures_for_tweaks = pictures_for_tweaks
        self.full_size_pictures = {}    # texture number -> pixels, if they are kept for Tweaks
        self.one_sided = one_sided      # draw each triangle only from the side its normals face
        self.writer = MeshFileWriter(source_file.read_bytes())
        self.package = PmtPackage(zlib.decompress(source_file.read_bytes()))
        self.pictures = {}      # texture number -> pixels, written once their sizes are settled
        self.areas = {}         # texture number -> how much of the car's surface it covers

    def fill(self, object_index, meshes):
        """meshes: material group -> Submesh. The object's other meshes are emptied."""
        record = self.package.object_record(object_index)
        every_group = [group for _, _, group in self.package.draw_list(record)]
        self.writer.replace_object(object_index, {group: meshes.get(group, Submesh([], [], None, group))
                                                  for group in every_group})

    def texture_slots_of(self, object_indices):
        forbidden = (self.layout.repainted_textures
                     | or2_car.textures_used_elsewhere(self.package, object_indices))
        return {index: or2_car.texture_slots(self.package, index, forbidden) for index in object_indices}

    def room_for_materials(self, object_indices):
        return min(len(slots) for slots in self.texture_slots_of(object_indices).values())

    def show(self, object_indices, triangles_of_object, places):
        """Draws each object's triangles, giving every material one of the donor's textures.

        object_indices share their textures, as the four tyres do.
        """
        slots = self.texture_slots_of(object_indices)
        materials = list(group_by_material([t for ts in triangles_of_object.values() for t in ts]))
        available = min(len(slots[index]) for index in object_indices)
        if len(materials) > available:
            raise ValueError(f"the model uses {len(materials)} materials where the {self.layout.name} "
                             f"has room for {available}; join some of them")

        for index in object_indices:
            by_material = group_by_material(triangles_of_object[index])
            meshes = {}
            for material, slot in zip(materials, slots[index]):
                if material in by_material:
                    self.areas[slot.texture_index] = (self.areas.get(slot.texture_index, 0)
                                                      + surface_area(by_material[material]))
                    meshes[slot.material_group] = to_submesh(by_material[material], places[index],
                                                             slot.material_group, self.one_sided)
                self.pictures[slot.texture_index] = material_pixels(material)
            self.fill(index, meshes)

    def donor_body_positions(self):
        return [vertex.position for submesh in self.package.object_submeshes(self.layout.body)
                for vertex in submesh.vertices]

    def shrunk_to_donor_size(self, fit, body):
        """Wheelbase matching can leave a long or wide model much bigger than the game's car; this shrinks it
        around its middle and the ground until its length and width are close to the original's."""
        donor_positions = self.donor_body_positions()
        donor_low = Vector(min(position[axis] for position in donor_positions) for axis in range(3))
        donor_high = Vector(max(position[axis] for position in donor_positions) for axis in range(3))
        low, high = (fit.place(corner) for corner in bounds(body))
        length_ratio = (high.z - low.z) / (donor_high.z - donor_low.z)
        width_ratio = (high.x - low.x) / (donor_high.x - donor_low.x)
        print(f"SIZE The model is {length_ratio:.2f}x as long and {width_ratio:.2f}x as wide as the original car")
        largest = max(length_ratio, width_ratio)
        if largest <= LARGEST_BODY_RATIO:
            return fit
        factor = 1 / largest
        pivot = Vector(((low.x + high.x) / 2, 0.0, (low.z + high.z) / 2))
        print(f"SHRUNK So it was scaled down to {factor:.2f} to match the size of the original car")
        return Fit(fit.scale * factor, (fit.offset - pivot) * factor + pivot)

    def build(self, triangles):
        wheels = split_wheels(triangles)
        body = [triangle for triangle in triangles if not triangle.is_wheel]
        if wheels:
            fit = fit_to_car(wheels, self.layout)
        else:
            fit = fit_to_donor_body(triangles, self.donor_body_positions())
        fit = self.shrunk_to_donor_size(fit, body)

        body = join_materials(body, self.room_for_materials([self.layout.body]))
        self.show([self.layout.body], {self.layout.body: body}, {self.layout.body: fit.place})

        unwanted = [door.object_number for door in self.layout.doors] + self.layout.lamps
        if wheels:
            self.show_wheels(wheels, fit)
        else:
            unwanted += [wheel.tyre for wheel in self.layout.wheels]    # the model has no wheels to show
        unwanted += [part for wheel in self.layout.wheels for part in wheel.attachments]
        for object_index in unwanted:
            self.fill(object_index, {})
        self.write_pictures()
        return fit

    def show_wheels(self, wheels, fit):
        tyre_triangles, tyre_places = {}, {}
        for donor_wheel in self.layout.wheels:
            x, _, z = donor_wheel.position
            corner = (1 if x > 0 else -1, 1 if z > self.layout.axle_midpoint else -1)
            tyre_triangles[donor_wheel.tyre] = wheels[corner]
            tyre_places[donor_wheel.tyre] = place_wheel(wheels[corner], fit, donor_wheel)
        tyre_triangles = self.with_joined_materials(tyre_triangles)
        self.show(list(tyre_triangles), tyre_triangles, tyre_places)

    def with_joined_materials(self, triangles_of_object):
        """Joins the materials of objects that share their textures, so that they all join the same way."""
        room = self.room_for_materials(list(triangles_of_object))
        every_triangle = [triangle for triangles in triangles_of_object.values() for triangle in triangles]
        joined = iter(join_materials(every_triangle, room))
        return {index: [next(joined) for _ in triangles] for index, triangles in triangles_of_object.items()}

    def reduce_geometry_or_shrink_further(self):
        """Called when the pictures are small and the car still does not fit. If the geometry is to blame,
        asks for fewer triangles; if not, halves the pictures further."""
        pictures_size = sum(pixels.shape[0] * pixels.shape[1] * 2 // 3 for pixels in self.pictures.values())
        geometry_size = len(self.writer.video) - pictures_size
        keep_ratio = (VIDEO_MEMORY_LIMIT - pictures_size) / geometry_size * GEOMETRY_SAFETY
        if keep_ratio < 1:
            raise TooMuchGeometry(max(keep_ratio, 0.05))
        smallest_allowed = 32
        shrinkable = [index for index, pixels in self.pictures.items() if max(pixels.shape[:2]) > smallest_allowed]
        if not shrinkable:
            raise ValueError("the model has too much geometry to fit in the game's memory for a car")
        index = max(shrinkable, key=lambda i: self.pictures[i].size / self.areas[i])
        self.pictures[index] = halve(self.pictures[index])
        self.writer.replace_texture(index, self.pictures[index], build_dxt1_dds)
        self.writer.pack_video()

    def write_pictures(self):
        """Adds the model's pictures, shrinking them until the car fits in the game's memory.

        The first to be halved is the one with the most pixels for the surface it covers.
        """
        if self.pictures_for_tweaks:
            self.full_size_pictures = dict(self.pictures)
            for index, pixels in self.pictures.items():
                while max(pixels.shape[:2]) > PICTURE_SIDE_WHEN_TWEAKS_HOLDS_THEM:
                    pixels = halve(pixels)
                self.pictures[index] = pixels
        for texture_index, pixels in self.pictures.items():
            self.writer.replace_texture(texture_index, pixels, build_dxt1_dds)
        self.writer.pack_video()
        while len(self.writer.video) > VIDEO_MEMORY_LIMIT:
            shrinkable = [index for index, pixels in self.pictures.items()
                          if max(pixels.shape[:2]) > SMALLEST_PICTURE_BEFORE_REDUCING]
            if not shrinkable:
                self.reduce_geometry_or_shrink_further()
                continue
            index = max(shrinkable, key=lambda i: self.pictures[i].size / self.areas[i])
            self.pictures[index] = halve(self.pictures[index])
            self.writer.replace_texture(index, self.pictures[index], build_dxt1_dds)
            self.writer.pack_video()


def reduce_triangles(keep_ratio):
    """Removes triangles from every visible mesh, keeping about keep_ratio of them."""
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or not obj.visible_get():
            continue
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        modifier = obj.modifiers.new("reduce", "DECIMATE")
        modifier.ratio = keep_ratio
        modifier.use_collapse_triangulate = True
        try:
            with bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj]):
                bpy.ops.object.modifier_apply(modifier=modifier.name)
        except RuntimeError:
            obj.modifiers.remove(modifier)      # for example a mesh with shape keys: left as it is


def count_triangles():
    total = 0
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH" and obj.visible_get():
            obj.data.calc_loop_triangles()
            total += len(obj.data.loop_triangles)
    return total


def build_car_that_fits(game_folder, car, layout, turn_around, pictures_for_tweaks=False):
    """Builds the car, removing triangles from the model until it fits in the game's memory."""
    original_triangles = count_triangles()
    one_sided = False
    for attempt in range(MOST_REDUCTIONS + 1):
        builder = CarBuilder(or2_car.original_mesh_path(game_folder, car), layout, one_sided, pictures_for_tweaks)
        try:
            fit = builder.build(read_triangles(turn_around))
        except TooMuchGeometry as too_much:
            if not one_sided:
                one_sided = True       # drawing each triangle once instead of from both sides halves the geometry
                print("ONESIDED The model was too detailed for the game's memory, so its faces are drawn from "
                      "the outside only")
                continue
            if attempt == MOST_REDUCTIONS:
                raise ValueError("the model has too much geometry to fit in the game's memory for a car, "
                                 "even after removing most of its triangles") from too_much
            reduce_triangles(too_much.keep_ratio)
            continue
        if attempt > one_sided:
            print(f"REDUCED It had {original_triangles} triangles, more than the game's memory for a car holds, "
                  f"so some were removed ({count_triangles()} are left)")
        return builder, fit


def write_pictures_for_tweaks(builder, folder):
    """Writes each full-size picture under the name Tweaks looks for: the number, hash and size of the
    small picture that the car file now holds."""
    folder.mkdir(parents=True, exist_ok=True)
    in_the_file = PmtPackage(zlib.decompress(builder.writer.compressed())).textures()
    for index, pixels in builder.full_size_pictures.items():
        small = bytes(in_the_file[index])
        height, width = (int.from_bytes(small[offset:offset + 4], "little") for offset in (12, 16))
        (folder / f"{index}_{xxh32(small):X}_{width}x{height}.dds").write_bytes(build_dxt1_dds(pixels))
    print(f"PICTURES The pictures are kept at full size for OutRun2006Tweaks ({len(builder.full_size_pictures)} files)")


def main():
    parser = argparse.ArgumentParser(prog="import_car_blender.py")
    parser.add_argument("game_folder", type=Path)
    parser.add_argument("car")
    parser.add_argument("model", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--turn-around", action="store_true")
    parser.add_argument("--tweaks-pictures-folder", type=Path,
                        help="keep the full-size pictures as OutRun2006Tweaks replacements, written to this folder")
    arguments = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])

    layouts = or2_car.read_layouts(arguments.game_folder)
    if arguments.car not in layouts:
        raise ValueError(f"no car called {arguments.car}; choose from {', '.join(sorted(layouts))}")

    load_model(arguments.model.resolve())
    or2_blender.bake_colours([obj for obj in bpy.context.scene.objects if obj.visible_get()], size=512)
    builder, fit = build_car_that_fits(arguments.game_folder, arguments.car, layouts[arguments.car],
                                       arguments.turn_around, bool(arguments.tweaks_pictures_folder))
    if arguments.tweaks_pictures_folder:
        write_pictures_for_tweaks(builder, arguments.tweaks_pictures_folder)
    arguments.output.write_bytes(builder.writer.compressed())
    sizes = ", ".join(f"{p.shape[1]}x{p.shape[0]}" for p in builder.pictures.values())  # body first, tyres last
    print(f"EXPORTED {arguments.output} at scale {fit.scale:.3f}, pictures {sizes}, "
          f"{len(builder.writer.video)} of {VIDEO_MEMORY_LIMIT} bytes")


main()
