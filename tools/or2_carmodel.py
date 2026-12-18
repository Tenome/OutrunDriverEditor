"""A car from the game as plain geometry: the pieces of its mesh file placed where the game puts them,
and its textures as images. No Blender is needed."""

import io
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

import or2_car
from or2_character import PmtPackage


@dataclass
class Piece:
    name: str               # for example "body" or "door 1"
    texture_index: int
    positions: list         # car space: Y up, nose towards -Z
    uvs: list               # (u, v) as stored; v counts down from the top of the picture
    normals: list
    triangles: list


@dataclass
class CarModel:
    name: str
    package: PmtPackage
    pieces: list = field(default_factory=list)

    def textures(self):
        """Texture number -> RGBA picture."""
        return {index: texture_image(data) for index, data in enumerate(self.package.textures())}

    def pieces_using(self, texture_index):
        return [piece for piece in self.pieces if piece.texture_index == texture_index]


def texture_image(dds_bytes):
    return Image.open(io.BytesIO(dds_bytes)).convert("RGBA")


def add_object(model, name, object_index, offset):
    for submesh in model.package.object_submeshes(object_index):
        if submesh.triangles and submesh.texture_index is not None:
            model.pieces.append(Piece(
                name, submesh.texture_index,
                [tuple(a + b for a, b in zip(vertex.position, offset)) for vertex in submesh.vertices],
                [tuple(vertex.uv) for vertex in submesh.vertices],
                [tuple(vertex.normal) for vertex in submesh.vertices], list(submesh.triangles)))


def load_car(game_folder, car, mesh_file=None):
    """mesh_file defaults to the car as installed in the game."""
    mesh_file = mesh_file or or2_car.mesh_path(game_folder, car)
    layout = or2_car.read_layouts(game_folder)[car]
    model = CarModel(car, PmtPackage(zlib.decompress(mesh_file.read_bytes() if hasattr(mesh_file, "read_bytes")
                                                     else open(mesh_file, "rb").read())))
    origin = (0.0, 0.0, 0.0)
    add_object(model, "body", layout.body, origin)
    if layout.cockpit is not None:
        add_object(model, "cockpit", layout.cockpit, origin)
    for number, door in enumerate(layout.doors, 1):
        add_object(model, f"door {number}", door.object_number, door.position)
    if layout.steering_wheel.object_number is not None:
        add_object(model, "steering wheel", layout.steering_wheel.object_number, layout.steering_wheel.position)
    for number, wheel in enumerate(layout.wheels, 1):
        for object_index in (wheel.tyre, *wheel.attachments):
            add_object(model, f"wheel {number}", object_index, wheel.position)
    for number, lamp in enumerate(layout.lamps, 1):
        add_object(model, f"lamp {number}", lamp, origin)
    return model


RIVAL_BODY_PARTS = (1, 2, 3, 4)        # object numbers in the rival cars' files (object 0 is the shadow)
RIVAL_FRONT_TYRE, RIVAL_REAR_TYRE = 7, 8


def rival_mesh_path(game_folder, car):
    return Path(game_folder) / "Cars" / f"obj_rc_{car}_pmt.sz"


def mesh_files_of_car(game_folder, car):
    """The game's mesh files that belong to a car: (label, path) for the car you drive and the rival car."""
    files = [("Player car", or2_car.mesh_path(game_folder, car))]
    if rival_mesh_path(game_folder, car).exists():
        files.append(("Rival car", rival_mesh_path(game_folder, car)))
    return files


def load_rival_car(game_folder, car):
    """The rival car's file: its body parts, with the tyres put where the player car has them.

    The file also holds simpler copies of the car (for distance and damage), which are left out.
    """
    mesh_file = rival_mesh_path(game_folder, car)
    model = CarModel(f"{car} (rival)", PmtPackage(zlib.decompress(mesh_file.read_bytes())))
    origin = (0.0, 0.0, 0.0)
    for object_index in RIVAL_BODY_PARTS:
        add_object(model, "body" if object_index == 1 else f"part {object_index}", object_index, origin)
    for wheel in or2_car.read_layouts(game_folder)[car].wheels:
        front = wheel.position[2] < 0
        add_object(model, "wheel", RIVAL_FRONT_TYRE if front else RIVAL_REAR_TYRE, wheel.position)
    return model


LEFT_COLOUR, RIGHT_COLOUR, MIDDLE_COLOUR = (255, 70, 70, 255), (60, 220, 255, 255), (255, 235, 80, 255)
UV_VIEW_SIZE = 512


def uv_overlay(model, texture_index, picture, size=UV_VIEW_SIZE):
    """The texture, enlarged, with the outlines of the triangles that use it.

    Triangles on the car's left (negative X) are red and on its right cyan; a texture shared by both
    sides shows both colours on the same spot, which is how this game mirrors its textures.
    """
    from PIL import ImageDraw
    view = picture.resize((size, size), Image.NEAREST).convert("RGBA")
    draw = ImageDraw.Draw(view)
    for piece in model.pieces_using(texture_index):
        for triangle in piece.triangles:
            corners = [piece.uvs[i] for i in triangle]
            centre_x = sum(piece.positions[i][0] for i in triangle) / 3
            colour = LEFT_COLOUR if centre_x < -0.05 else RIGHT_COLOUR if centre_x > 0.05 else MIDDLE_COLOUR
            shift_u, shift_v = (int(min(corner[axis] for corner in corners) // 1) for axis in (0, 1))
            points = [((u - shift_u) * size, (v - shift_v) * size) for u, v in corners]
            draw.line([*points, points[0]], fill=colour, width=1)
    return view


def export_obj(model, folder):
    """Writes <car>.obj, <car>.mtl and one PNG per texture used into the folder. Returns the .obj path.

    Positions are as in the game: Y up, the car's nose towards -Z. UVs are written as the game stores
    them, flipped to the OBJ convention of counting up from the bottom of the picture.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    textures = model.textures()
    used = sorted({piece.texture_index for piece in model.pieces})
    for index in used:
        textures[index].save(folder / f"texture_{index}.png")
    (folder / f"{model.name}.mtl").write_text("".join(
        f"newmtl texture_{index}\nKd 1 1 1\nmap_Kd texture_{index}.png\nmap_d texture_{index}.png\n\n" for index in used))

    lines = [f"mtllib {model.name}.mtl"]
    first = 1
    for number, piece in enumerate(model.pieces):
        lines.append(f"o {piece.name.replace(' ', '_')}_{number}")
        lines.append(f"usemtl texture_{piece.texture_index}")
        lines += [f"v {x:.5f} {y:.5f} {z:.5f}" for x, y, z in piece.positions]
        lines += [f"vt {u:.5f} {1 - v:.5f}" for u, v in piece.uvs]
        lines += [f"vn {x:.4f} {y:.4f} {z:.4f}" for x, y, z in piece.normals]
        lines += ["f " + " ".join(f"{first + i}/{first + i}/{first + i}" for i in triangle)
                  for triangle in piece.triangles]
        first += len(piece.positions)
    path = folder / f"{model.name}.obj"
    path.write_text("\n".join(lines) + "\n")
    return path
