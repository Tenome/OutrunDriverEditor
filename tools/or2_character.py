"""Reads OutRun 2006 (PC) driver characters. Read-only; no Blender dependency.

A character is three files:
  Chr/obj_chr_<name>_pmt.sz   zlib-compressed mesh parts and textures
  Chr/CHR_<NAME>.bin          which bone each part follows, and bind matrices
  Common/bone.bin             skeletons (bone names), shared by all characters
  Common/object_db_bin.sz     the official name of every mesh part
"""

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

PMT_HEADER_SIZE = 16
XMT_HEADER_SIZE = 24
OBJECT_RECORD_SIZE = 60

CULL_NODE_SIZE = 56
MATERIAL_GROUP_SIZE = 32
VERTEX_FORMAT_SIZE = 44

TRIANGLE_LIST, TRIANGLE_STRIP, TRIANGLE_FAN, QUAD_LIST = 5, 6, 7, 8

# D3D FVF position field -> number of blend weights stored after XYZ
BLEND_WEIGHTS_BY_POSITION_TYPE = {1: 0, 3: 1, 4: 2, 5: 3}

FEMALE_BONE_SET, MALE_BONE_SET = 2, 3
FEMALE_MODELS = {"dr_g00", "dr_g00_usa", "dr_gh00", "dr_gh00_usa", "dr_h00", "dr_l00", "dr_lh00"}

# dr_s00 and dr_w00 store no placement for their hands; they share this driver's skeleton
MALE_HAND_DONOR = "dr_mh00"
HAND_BONE_NAMES = ("te_l", "te_r")

# Secondary-motion (hair) bones have this bit set in their id
HAIR_BONE_FLAG = 0x8000


@dataclass
class Vertex:
    position: tuple
    normal: tuple
    uv: tuple
    blend_weights: tuple


@dataclass
class Submesh:
    vertices: list
    triangles: list
    texture_index: int
    material_group: int


@dataclass
class ObjectRecord:
    index_buffers: int
    vertex_buffers: int
    cull_nodes: int
    models: int
    vertex_groups: int
    material_groups: int
    primitives: int
    vertex_formats: int
    materials: int


@dataclass
class RigidPart:
    object_index: int
    bone_id: int


@dataclass
class SkinnedPart:
    object_index: int
    bone_ids: tuple


@dataclass
class Character:
    name: str
    parts: list             # parts[object_index] -> list of Submesh
    part_names: dict        # object index -> name
    textures: list          # DDS file bytes
    rigid_parts: list
    skinned_parts: list
    inverse_bind_matrices: dict  # bone id -> 16 floats, D3D row-vector order
    bone_names: dict             # bone id -> name


def read(data, fmt, offset):
    return struct.unpack_from("<" + fmt, data, offset)


class PmtPackage:
    def __init__(self, data):
        self.data = data
        self.object_count, self.texture_count, system_size, _ = read(data, "4I", 0)
        self.system_start = PMT_HEADER_SIZE
        self.video_start = PMT_HEADER_SIZE + system_size

    def textures(self):
        after_objects = self.system_start + XMT_HEADER_SIZE + OBJECT_RECORD_SIZE * self.object_count
        resource_table = after_objects + 4 * self.texture_count + 4
        textures = []
        for i in range(self.texture_count):
            _, offset, _, _, size = read(self.data, "5I", resource_table + 12 + 20 * i)
            start = self.video_start + offset
            textures.append(self.data[start:start + size + 128])
        return textures

    def object_record(self, object_index):
        """The object's tables, as file offsets."""
        record = self.system_start + XMT_HEADER_SIZE + OBJECT_RECORD_SIZE * object_index
        offsets = read(self.data, "15I", record)
        fields = ("index_buffers", "vertex_buffers", "cull_nodes", "models", "vertex_groups",
                  "material_groups", "primitives", "vertex_formats", "materials")
        positions = (1, 2, 7, 8, 9, 10, 11, 12, 13)
        return ObjectRecord(**{field: self.system_start + offsets[i] for field, i in zip(fields, positions)})

    def draw_list(self, record):
        """Yields (cull node, vertex format, material group) for everything the object draws."""
        cull_node_count = (record.models - record.cull_nodes) // CULL_NODE_SIZE
        for node in range(cull_node_count):
            nearest_model, = read(self.data, "i", record.cull_nodes + node * CULL_NODE_SIZE + 40)
            if nearest_model < 0:
                continue
            first_group, group_count = read(self.data, "2i", record.models + nearest_model * 8)
            for group in range(first_group, first_group + group_count):
                # Each vertex group has two lists of material groups (apparently opaque and
                # blended passes). Both belong to the same mesh.
                format_index, first_a, first_b, count_a, count_b = read(
                    self.data, "5i", record.vertex_groups + group * 20)
                for material_group in [*range(first_a, first_a + count_a), *range(first_b, first_b + count_b)]:
                    yield node, format_index, material_group

    def object_submeshes(self, object_index):
        record = self.object_record(object_index)
        submeshes = []
        for _, format_index, material_group in self.draw_list(record):
            base_vertex, material, first_primitive, primitive_count = read(
                self.data, "4i", record.material_groups + material_group * MATERIAL_GROUP_SIZE)
            indices = self.indices(record, format_index)
            triangles = []
            for p in range(first_primitive, first_primitive + primitive_count):
                kind, start, length, _ = read(self.data, "4I", record.primitives + p * 16)
                triangles += triangulate(kind, indices, start, length, base_vertex)
            texture_index = self.texture_of_material(record.materials + material * 88)
            submeshes.append(compact(self.vertices(record, format_index), triangles,
                                     texture_index, material_group))
        return submeshes

    def vertices(self, record, format_index):
        base = self.system_start
        fields = read(self.data, "11I", record.vertex_formats + format_index * VERTEX_FORMAT_SIZE)
        buffer_size, fvf, stride = fields[7], fields[8], fields[9]

        resource, = read(self.data, "i", record.vertex_buffers + format_index * 16)
        data_offset, = read(self.data, "i", base + resource + 4)
        start = self.video_start + data_offset

        weight_count = BLEND_WEIGHTS_BY_POSITION_TYPE[(fvf >> 1) & 7]
        normal_offset = 12 + 4 * weight_count
        uv_offset = normal_offset + 12
        vertices = []
        for v in range(start, start + buffer_size, stride):
            stored = read(self.data, f"{weight_count}f", v + 12)
            weights = stored + (1.0 - sum(stored),) if weight_count else ()
            vertices.append(Vertex(read(self.data, "3f", v), read(self.data, "3f", v + normal_offset),
                                   read(self.data, "2f", v + uv_offset), weights))
        return vertices

    def indices(self, record, format_index):
        base = self.system_start
        size, = read(self.data, "I", record.vertex_formats + format_index * VERTEX_FORMAT_SIZE + 24)
        resource, = read(self.data, "i", record.index_buffers + format_index * 4)
        data_offset, = read(self.data, "i", base + resource + 4)
        return read(self.data, f"{size // 2}H", base + data_offset)

    def texture_of_material(self, material_offset):
        for stage in range(4):
            index, = read(self.data, "i", material_offset + 24 + stage * 20)
            if index >= 0:
                return index
        return None


def triangulate(kind, indices, start, length, base_vertex):
    if kind == TRIANGLE_STRIP:
        run = indices[start:start + length + 2]
        triangles = [(run[i], run[i + 1], run[i + 2]) if i % 2 == 0 else (run[i], run[i + 2], run[i + 1])
                     for i in range(length)]
    elif kind == TRIANGLE_LIST:
        run = indices[start:start + length * 3]
        triangles = [tuple(run[i:i + 3]) for i in range(0, len(run), 3)]
    elif kind == TRIANGLE_FAN:
        run = indices[start:start + length + 2]
        triangles = [(run[0], run[i], run[i + 1]) for i in range(1, length + 1)]
    elif kind == QUAD_LIST:
        run = indices[start:start + length * 4]
        triangles = []
        for i in range(0, len(run), 4):
            a, b, c, d = run[i:i + 4]
            triangles += [(a, b, c), (a, c, d)]
    else:
        raise ValueError(f"unknown primitive type {kind}")
    return [tuple(i + base_vertex for i in t) for t in triangles if len(set(t)) == 3]


def compact(vertices, triangles, texture_index, material_group):
    """Keeps only the vertices this submesh's triangles use."""
    used = sorted({i for t in triangles for i in t})
    new_index = {old: new for new, old in enumerate(used)}
    return Submesh([vertices[i] for i in used],
                   [tuple(new_index[i] for i in t) for t in triangles],
                   texture_index, material_group)


def read_bone_names(bone_file, bone_set):
    _, bone_count, _, table_offset = read(bone_file, "2H2I", bone_set * 16)
    names = {}
    for bone in range(bone_count):
        name_offset, = read(bone_file, "I", table_offset + bone * 0x38)
        end = bone_file.index(b"\0", name_offset)
        names[bone] = bone_file[name_offset:end].decode("ascii")
    return names


def read_object_names(game_folder, model_set):
    """Returns object index -> name for one model set (the high half of an object handle)."""
    packed = zlib.decompress((game_folder / "Common" / "object_db_bin.sz").read_bytes())[4:]
    names = {}
    for group in range(43):
        entry, = read(packed, "I", group * 4)
        while True:
            name_offset, handle = read(packed, "2I", entry)
            if handle == 0xFFFFFFFF:
                break
            if handle >> 16 == model_set:
                end = packed.index(b"\0", name_offset)
                names[handle & 0xFFFF] = packed[name_offset:end].decode("ascii")
            entry += 8
    return names


def original_mesh_path(game_folder, name):
    """The unmodified mesh file: the backup if a mod has been installed."""
    installed = Path(game_folder) / "Chr" / f"obj_chr_{name}_pmt.sz"
    backup = installed.with_name(installed.name + ".original")
    return backup if backup.exists() else installed


def read_inverse_bind_matrices(binding):
    _, _, _, bind_count = read(binding, "4h", 0)
    _, _, bind_bones_offset, _, inverse_offset = read(binding, "5I", 8)
    matrices = {}
    for i in range(bind_count):
        bone_id, = read(binding, "H", bind_bones_offset + 2 * i)
        matrices[bone_id] = read(binding, "16f", inverse_offset + 64 * i)
    return matrices


def add_missing_hand_placements(game_folder, matrices, bone_names):
    if any(bone_names.get(bone_id) in HAND_BONE_NAMES for bone_id in matrices):
        return
    donor = (game_folder / "Chr" / f"CHR_{MALE_HAND_DONOR.upper()}.bin").read_bytes()
    for bone_id, matrix in read_inverse_bind_matrices(donor).items():
        if bone_names.get(bone_id) in HAND_BONE_NAMES:
            matrices[bone_id] = matrix


def hand_part_name(character_name, submeshes):
    """Names an unlisted hand the way the game's name list does: TEL/TER for left and
    right, _GU for the gripping pose, which is the shorter of the two."""
    positions = [v.position for submesh in submeshes for v in submesh.vertices]
    reaches_forward = max(p[2] for p in positions) > -min(p[2] for p in positions)
    side = "L" if reaches_forward else "R"
    pose = "GU" if max(p[0] for p in positions) < 0.15 else "OPEN"
    return f"TE{side}_{character_name.upper()}_{pose}"


def name_unlisted_parts(character_name, part_names, parts, rigid_parts, skinned_parts, bone_names):
    """The game's name list leaves out the unused drivers (dr_s00, dr_w00, dr_h00)."""
    bound = [(p.object_index, (p.bone_id,)) for p in rigid_parts]
    bound += [(p.object_index, p.bone_ids) for p in skinned_parts]
    if all(index in part_names for index, _ in bound):
        return
    for index, bone_ids in bound:
        bones = "_".join(bone_names[bone_id].upper() for bone_id in bone_ids)
        part_names.setdefault(index, f"CHR_{character_name.upper()}_{bones}")
    hand_count = 4
    for index in range(len(parts) - hand_count, len(parts)):
        part_names[index] = hand_part_name(character_name, parts[index])


def load_character(game_folder, name):
    """name is the part after 'obj_chr_', for example 'dr_mh00'."""
    game_folder = Path(game_folder)
    package = PmtPackage(zlib.decompress(original_mesh_path(game_folder, name).read_bytes()))
    binding = (game_folder / "Chr" / f"CHR_{name.upper()}.bin").read_bytes()
    bone_file = (game_folder / "Common" / "bone.bin").read_bytes()

    _, rigid_count, skinned_count, _ = read(binding, "4h", 0)
    rigid_offset, skinned_offset = read(binding, "2I", 8)

    first_handle, = read(binding, "I", rigid_offset + 4)
    part_names = read_object_names(game_folder, first_handle >> 16)

    rigid_parts = []
    for i in range(rigid_count):
        bone_id, handle = read(binding, "2I", rigid_offset + 8 * i)
        rigid_parts.append(RigidPart(handle & 0xFFFF, bone_id))

    skinned_parts = []
    for i in range(skinned_count):
        entry = skinned_offset + 20 * i
        _, bone_count = read(binding, "2h", entry)
        bone_ids = read(binding, f"{bone_count}H", entry + 4)
        handle, = read(binding, "I", entry + 16)
        skinned_parts.append(SkinnedPart(handle & 0xFFFF, bone_ids))

    bone_set = FEMALE_BONE_SET if name in FEMALE_MODELS else MALE_BONE_SET
    bone_names = read_bone_names(bone_file, bone_set)
    inverse_bind_matrices = read_inverse_bind_matrices(binding)
    add_missing_hand_placements(game_folder, inverse_bind_matrices, bone_names)
    for bone_id in inverse_bind_matrices:
        if bone_id & HAIR_BONE_FLAG:
            bone_names[bone_id] = f"hair_{bone_id & ~HAIR_BONE_FLAG}"

    parts = [package.object_submeshes(i) for i in range(package.object_count)]
    name_unlisted_parts(name, part_names, parts, rigid_parts, skinned_parts, bone_names)
    return Character(name, parts,
                     part_names, package.textures(), rigid_parts, skinned_parts, inverse_bind_matrices, bone_names)
