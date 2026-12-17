"""Where an OutRun 2006 (PC) car's parts are and where its wheels sit. No Blender dependency.

A car is one mesh file, Cars/obj_plcar_<name>_pmt.sz. Which of its objects is the body,
a wheel, a door and so on is listed per car in a table inside the game's executable,
which is only read here.

Car space has Y up, the ground at Y = 0 and the nose towards -Z.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

from or2_character import MATERIAL_GROUP_SIZE, read

EXECUTABLE = "OR2006C2C.EXE"

MODEL_PATH_TABLE = 0x633558         # const char *[model set number]
CAR_PART_TABLE = 0x5B2F68           # per car: pointer to its parts list
CAR_COLOUR_TABLE = 0x64D120         # per car: pointer to its repainted texture lists
CAR_COUNT = 30
NO_PART = 0xFFFFFFFF

MATERIAL_SIZE = 88
PLAIN_MATERIAL_STATES = (0x22500, 0x22400)     # an opaque texture, without reflections or glow
TEXTURED_VERTEX_SIZE = 32           # position, normal, texture coordinate

# Positions, in 32-bit words, inside a car's parts list
BODY_WORD, COCKPIT_WORD, SHADOW_WORD = 0, 1, 3
DOOR_WORDS = (10, 14)
STEERING_WHEEL_WORD = 18
HAZARD_LAMP_WORDS = (24, 25)
BRAKE_LAMP_WORDS = (31, 32, 33)
FIRST_WHEEL_WORD, WORDS_PER_WHEEL, WHEEL_COUNT = 34, 8, 4


@dataclass
class Placed:
    """A part modelled around its own origin and moved into place when drawn."""
    object_number: int
    position: tuple


@dataclass
class Wheel:
    tyre: int               # object numbers within the car's mesh file
    attachments: list       # brake caliper and discs, on the cars that have them
    position: tuple         # the axle's centre in car space


@dataclass
class CarLayout:
    name: str               # as in the file name: "dino", "f40_t"
    body: int
    cockpit: int
    shadow: int
    doors: list             # Placed, at their hinges
    steering_wheel: Placed
    lamps: list             # hazard and brake lamps
    wheels: list
    repainted_textures: set     # texture numbers the chosen paint colour replaces

    @property
    def wheelbase(self):
        depths = [wheel.position[2] for wheel in self.wheels]
        return max(depths) - min(depths)

    @property
    def axle_midpoint(self):
        depths = [wheel.position[2] for wheel in self.wheels]
        return (max(depths) + min(depths)) / 2

    @property
    def wheel_radius(self):
        return self.wheels[0].position[1]


class Executable:
    """Reads values by their address in the running game."""

    def __init__(self, path):
        self.data = Path(path).read_bytes()
        header, = struct.unpack_from("<I", self.data, 0x3C)
        section_count, = struct.unpack_from("<H", self.data, header + 6)
        optional_header_size, = struct.unpack_from("<H", self.data, header + 20)
        self.image_base, = struct.unpack_from("<I", self.data, header + 24 + 28)
        first_section = header + 24 + optional_header_size
        self.sections = [struct.unpack_from("<8x4I", self.data, first_section + 40 * i)
                         for i in range(section_count)]

    def file_offset(self, address):
        for _, virtual_address, raw_size, raw_offset in self.sections:
            position = address - self.image_base - virtual_address
            if 0 <= position < raw_size:
                return raw_offset + position
        raise ValueError(f"address {address:#x} is not in {EXECUTABLE}")

    def word(self, address):
        return struct.unpack_from("<I", self.data, self.file_offset(address))[0]

    def floats(self, address, count):
        return struct.unpack_from(f"<{count}f", self.data, self.file_offset(address))

    def text(self, address):
        start = self.file_offset(address)
        return self.data[start:self.data.index(b"\0", start)].decode("latin1")


def object_number(handle):
    """Part handles are model set << 16 | object number; None means the car lacks the part."""
    return None if handle == NO_PART else handle & 0xFFFF


def car_name_of_set(executable, model_set):
    path = executable.text(executable.word(MODEL_PATH_TABLE + 4 * model_set))
    return path.rsplit("obj_plcar_", 1)[-1].removesuffix("_pmt.sz")


def repainted_textures(executable, car_number, model_set):
    textures = set()
    entry_pointer = executable.word(CAR_COLOUR_TABLE + 4 * car_number)
    while executable.word(entry_pointer):
        handle = executable.word(executable.word(entry_pointer))
        if handle >> 16 == model_set:
            textures.add(handle & 0xFFFF)
        entry_pointer += 4
    return textures


def read_layout(executable, car_number):
    parts = executable.word(CAR_PART_TABLE + 4 * car_number)

    def part(word):
        return object_number(executable.word(parts + 4 * word))

    def placed(word):
        return Placed(part(word), executable.floats(parts + 4 * (word + 1), 3))

    wheels = []
    for wheel in range(WHEEL_COUNT):
        first = FIRST_WHEEL_WORD + wheel * WORDS_PER_WHEEL
        attachments = [part(first + i) for i in (1, 2, 3)]
        wheels.append(Wheel(part(first), [a for a in attachments if a is not None],
                            executable.floats(parts + 4 * (first + 4), 3)))

    model_set = executable.word(parts) >> 16
    lamps = [part(word) for word in (*HAZARD_LAMP_WORDS, *BRAKE_LAMP_WORDS)]
    return CarLayout(name=car_name_of_set(executable, model_set),
                     body=part(BODY_WORD), cockpit=part(COCKPIT_WORD), shadow=part(SHADOW_WORD),
                     doors=[placed(word) for word in DOOR_WORDS if part(word) is not None],
                     steering_wheel=placed(STEERING_WHEEL_WORD),
                     lamps=[lamp for lamp in lamps if lamp is not None],
                     wheels=wheels,
                     repainted_textures=repainted_textures(executable, car_number, model_set))


def read_layouts(game_folder):
    """Car name -> CarLayout, for every car the player can drive."""
    executable = Executable(Path(game_folder) / EXECUTABLE)
    layouts = [read_layout(executable, number) for number in range(CAR_COUNT)]
    return {layout.name: layout for layout in layouts}


def mesh_path(game_folder, car):
    return Path(game_folder) / "Cars" / f"obj_plcar_{car}_pmt.sz"


def original_mesh_path(game_folder, car):
    """The unmodified mesh file: the backup if a custom car has been installed."""
    installed = mesh_path(game_folder, car)
    backup = installed.with_name(installed.name + ".original")
    return backup if backup.exists() else installed


@dataclass
class TextureSlot:
    """A mesh of one of the donor's parts that a custom texture can be shown on."""
    material_group: int
    texture_index: int


def textures_used_elsewhere(package, object_indices):
    """Texture numbers drawn by any object that is not one of the given ones."""
    return {submesh.texture_index
            for index in range(package.object_count) if index not in object_indices
            for submesh in package.object_submeshes(index)}


def texture_slots(package, object_index, forbidden_textures):
    """The object's simple textured meshes, at most one for each texture, best first."""
    record = package.object_record(object_index)
    slots = {}
    for _, format_index, material_group in package.draw_list(record):
        stride, = read(package.data, "I", record.vertex_formats + format_index * 44 + 36)
        material, = read(package.data, "I", record.material_groups + material_group * MATERIAL_GROUP_SIZE + 4)
        words = read(package.data, "22i", record.materials + material * MATERIAL_SIZE)
        flags, state, texture, second_texture = words[1], words[2], words[6], words[11]
        is_plain = (stride == TEXTURED_VERTEX_SIZE and state in PLAIN_MATERIAL_STATES
                    and texture >= 0 and second_texture in (-1, texture))     # tyres name theirs twice
        if is_plain and texture not in forbidden_textures and texture not in slots:
            slots[texture] = (flags & 1, TextureSlot(material_group, texture))
    return [slot for _, slot in sorted(slots.values(), key=lambda entry: entry[0])]
