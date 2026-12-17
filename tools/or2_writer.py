"""Writes new geometry into a driver's mesh file. No Blender dependency.

New vertex and index data is appended to the file and the object's tables are
pointed at it. Materials, textures and everything else stay as they were.
"""

import math
import struct
import zlib

import numpy

from or2_character import (CULL_NODE_SIZE, MATERIAL_GROUP_SIZE, PMT_HEADER_SIZE, TRIANGLE_STRIP,
                           VERTEX_FORMAT_SIZE, XMT_HEADER_SIZE, OBJECT_RECORD_SIZE, PmtPackage, read)

MAX_VERTICES_PER_MATERIAL_GROUP = 0x10000


def write(data, fmt, offset, *values):
    struct.pack_into("<" + fmt, data, offset, *values)


def append(blob, addition, alignment):
    """Appends at the next aligned position and returns it."""
    blob.extend(bytes(-len(blob) % alignment))
    position = len(blob)
    blob.extend(addition)
    return position


def to_triangle_strip(triangles):
    """One strip holding every triangle, joined by zero-area triangles."""
    strip = []
    for a, b, c in triangles:
        if strip:
            strip += [strip[-1], a]
        if len(strip) % 2:      # odd positions would flip the winding
            strip.append(a)
        strip += [a, b, c]
    return strip or [0, 0, 0]


def bounding_sphere(points):
    if not points:
        return (0.0, 0.0, 0.0), 0.0
    center = tuple((min(p[i] for p in points) + max(p[i] for p in points)) / 2 for i in range(3))
    return center, max(math.dist(center, p) for p in points)


def pack_vertex(vertex, stride):
    stored_weights = vertex.blend_weights[:-1]
    packed = struct.pack(f"<{8 + len(stored_weights)}f",
                         *vertex.position, *stored_weights, *vertex.normal, *vertex.uv)
    if len(packed) != stride:
        raise ValueError(f"vertex is {len(packed)} bytes but the part's format uses {stride}")
    return packed


def halve(pixels):
    """Half the width and height (a side of 1 stays), averaging the pixels that merge."""
    level = pixels.astype(numpy.uint16)
    if level.shape[0] > 1:
        level = (level[0::2] + level[1::2]) // 2
    if level.shape[1] > 1:
        level = (level[:, 0::2] + level[:, 1::2]) // 2
    return level.astype(numpy.uint8)


def mip_chain(pixels):
    levels = [pixels]
    while max(levels[-1].shape[:2]) > 1:
        levels.append(halve(levels[-1]))
    return levels


def dds_header(width, height, flags, pitch_or_size, level_count, pixel_format):
    header = struct.pack("<4s7I44x", b"DDS ", 124, flags, height, width, pitch_or_size, 0, level_count)
    return header + pixel_format + struct.pack("<5I", 0x401008, 0, 0, 0, 0)


def build_dds(pixels):
    """An uncompressed 32-bit DDS with a full mip chain, from RGBA pixels (top row first)."""
    height, width = pixels.shape[:2]
    levels = mip_chain(pixels)
    bgra = struct.pack("<8I", 32, 0x41, 0, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    header = dds_header(width, height, 0x2100F, width * 4, len(levels), bgra)
    return header + b"".join(level[..., [2, 1, 0, 3]].tobytes() for level in levels)


def dxt1_level(pixels):
    """One opaque image as DXT1: each 4x4 block keeps two colours and picks between them."""
    height, width = pixels.shape[:2]
    padded = numpy.pad(pixels[..., :3], ((0, -height % 4), (0, -width % 4), (0, 0)), mode="edge")
    rows, columns = padded.shape[0] // 4, padded.shape[1] // 4
    blocks = padded.reshape(rows, 4, columns, 4, 3).swapaxes(1, 2).reshape(-1, 16, 3).astype(numpy.float32)

    # The two colours are the block's extremes along the direction its colours vary most
    centred = blocks - blocks.mean(axis=1, keepdims=True)
    covariance = numpy.einsum("nki,nkj->nij", centred, centred)
    axis = numpy.tile(numpy.array([0.6, 0.7, 0.4], numpy.float32), (len(blocks), 1))
    for _ in range(8):
        axis = numpy.einsum("nij,nj->ni", covariance, axis)
        axis /= numpy.linalg.norm(axis, axis=1, keepdims=True) + 1e-9
    along_axis = numpy.einsum("nki,ni->nk", centred, axis)
    block_numbers = numpy.arange(len(blocks))
    extremes = numpy.stack([blocks[block_numbers, along_axis.argmax(axis=1)],
                            blocks[block_numbers, along_axis.argmin(axis=1)]], axis=1)

    levels_565 = numpy.array([31, 63, 31], numpy.float32)
    quantised = numpy.rint(extremes * levels_565 / 255).astype(numpy.uint32)
    packed = quantised[..., 0] << 11 | quantised[..., 1] << 5 | quantised[..., 2]
    # The larger value goes first, which selects the four-colour mode
    order = numpy.argsort(packed, axis=1)[:, ::-1]
    packed = numpy.take_along_axis(packed, order, axis=1)
    ends = numpy.take_along_axis(quantised, order[..., None], axis=1) * 255 / levels_565

    first, second = ends[:, 0], ends[:, 1]
    palette = numpy.stack([first, second, (2 * first + second) / 3, (first + 2 * second) / 3], axis=1)
    choices = ((blocks[:, :, None] - palette[:, None]) ** 2).sum(axis=3).argmin(axis=2)
    choices[packed[:, 0] == packed[:, 1]] = 0
    selectors = (choices.astype(numpy.uint32) << numpy.arange(0, 32, 2, dtype=numpy.uint32)).sum(
        axis=1, dtype=numpy.uint32)

    encoded = numpy.empty(len(blocks), dtype=[("first", "<u2"), ("second", "<u2"), ("selectors", "<u4")])
    encoded["first"], encoded["second"], encoded["selectors"] = packed[:, 0], packed[:, 1], selectors
    return encoded.tobytes()


def build_dxt1_dds(pixels):
    """A DXT1 DDS with a full mip chain, an eighth the size of build_dds. Alpha is dropped."""
    height, width = pixels.shape[:2]
    levels = [dxt1_level(level) for level in mip_chain(pixels)]
    dxt1 = struct.pack("<2I4s5I", 32, 0x4, b"DXT1", 0, 0, 0, 0, 0)
    header = dds_header(width, height, 0xA1007, len(levels[0]), len(levels), dxt1)
    return header + b"".join(levels)


class MeshFileWriter:
    def __init__(self, compressed):
        data = zlib.decompress(compressed)
        self.package = PmtPackage(data)
        self.system = bytearray(data[PMT_HEADER_SIZE:self.package.video_start])
        self.video = bytearray(data[self.package.video_start:])

    def replace_object(self, object_index, submeshes):
        """submeshes: material group -> Submesh, for every group the object draws."""
        record = self.package.object_record(object_index)
        draws = list(self.package.draw_list(record))
        for format_index in sorted({format_index for _, format_index, _ in draws}):
            groups = [group for _, f, group in draws if f == format_index]
            self.replace_buffers(record, format_index, {group: submeshes[group] for group in groups})
        for node in {node for node, _, _ in draws}:
            points = [vertex.position for n, _, group in draws if n == node
                      for vertex in submeshes[group].vertices]
            self.grow_sphere(record.cull_nodes + node * CULL_NODE_SIZE + 4, points)

    def replace_texture(self, texture_index, pixels, build=build_dds):
        package = self.package
        resource_table = self.resource_table()
        dds = build(pixels)
        position = append(self.video, dds, 32)
        entry = self.texture_entry(texture_index)
        self.write_system("I", entry + 4, position)
        self.write_system("I", entry + 16, len(dds) - 128)
        # The resource table's total size has to reach past the appended data
        header_size, = read(package.data, "I", resource_table + 8)
        self.write_system("I", resource_table + 4, header_size + len(self.video))

    def resource_table(self):
        package = self.package
        return (package.system_start + XMT_HEADER_SIZE + OBJECT_RECORD_SIZE * package.object_count
                + 4 * package.texture_count + 4)

    def texture_entry(self, texture_index):
        return self.resource_table() + 12 + 20 * texture_index

    def texture_blocks(self):
        """texture number -> (where its offset is stored, offset in the video data, length)"""
        blocks = {}
        for index in range(self.package.texture_count):
            entry = self.texture_entry(index)
            blocks[index] = (entry + 4, self.read_system("I", entry + 4), self.read_system("I", entry + 16) + 128)
        return blocks

    def vertex_blocks(self):
        """Like texture_blocks, for every vertex buffer of every object."""
        blocks = {}
        for object_index in range(self.package.object_count):
            record = self.package.object_record(object_index)
            for format_index in {format_index for _, format_index, _ in self.package.draw_list(record)}:
                resource, = read(self.package.data, "I", record.vertex_buffers + format_index * 16)
                pointer = PMT_HEADER_SIZE + resource + 4
                length = self.read_system("I", record.vertex_formats + format_index * VERTEX_FORMAT_SIZE + 28)
                blocks[pointer] = (pointer, self.read_system("I", pointer), length)
        return blocks

    def pack_video(self):
        """Rebuilds the video data from what is still in use, textures first as the game has them.

        Without this, replaced textures and meshes stay in the file and take up memory.
        """
        packed = bytearray()
        textures, vertex_buffers = self.texture_blocks(), self.vertex_blocks()
        for pointer, offset, length in textures.values():
            self.write_system("I", pointer, append(packed, self.video[offset:offset + length], 32))
        table_size = self.read_system("I", self.resource_table() + 8) + len(packed)
        self.write_system("I", self.resource_table() + 4, table_size)
        for pointer, offset, length in vertex_buffers.values():
            self.write_system("I", pointer, append(packed, self.video[offset:offset + length], 32))
        self.video = packed

    def assign_texture(self, object_index, assignments):
        """assignments: material group -> texture index"""
        record = self.package.object_record(object_index)
        chosen = {}
        for material_group, texture_index in assignments.items():
            material, = read(self.package.data, "I",
                             record.material_groups + material_group * MATERIAL_GROUP_SIZE + 4)
            if chosen.setdefault(material, texture_index) != texture_index:
                raise ValueError(f"object {object_index}: two meshes share one game material "
                                 "but use different textures")
            current = self.package.texture_of_material(record.materials + material * 88)
            if current is not None and current != texture_index:
                self.write_system("i", record.materials + material * 88 + 24, texture_index)

    def grow_sphere(self, sphere_offset, points):
        """The game's per-node spheres are roomier than the mesh, so they are never shrunk."""
        *center, radius = read(self.package.data, "4f", sphere_offset)
        needed = max((math.dist(center, p) for p in points), default=0.0)
        self.write_system("f", sphere_offset + 12, max(radius, needed))

    def replace_buffers(self, record, format_index, submeshes):
        format_offset = record.vertex_formats + format_index * VERTEX_FORMAT_SIZE
        stride, = read(self.package.data, "I", format_offset + 36)
        vertex_data, indices = bytearray(), []

        for material_group, submesh in submeshes.items():
            if len(submesh.vertices) > MAX_VERTICES_PER_MATERIAL_GROUP:
                raise ValueError(f"more than {MAX_VERTICES_PER_MATERIAL_GROUP} vertices in one material group")
            group_offset = record.material_groups + material_group * MATERIAL_GROUP_SIZE
            first_primitive, primitive_count = read(self.package.data, "2i", group_offset + 8)
            if primitive_count < 1:
                raise ValueError(f"material group {material_group} has no primitive to reuse")
            strip = to_triangle_strip(submesh.triangles)
            center, radius = bounding_sphere([vertex.position for vertex in submesh.vertices])

            self.write_system("i", group_offset, len(vertex_data) // stride)
            self.write_system("i", group_offset + 12, 1)
            self.write_system("4f", group_offset + 16, *center, radius)
            self.write_system("4I", record.primitives + first_primitive * 16,
                              TRIANGLE_STRIP, len(indices), len(strip) - 2, len(submesh.triangles))

            for vertex in submesh.vertices:
                vertex_data += pack_vertex(vertex, stride)
            if not submesh.vertices:    # the emptied group's triangle still needs a vertex
                vertex_data += bytes(stride)
            indices += strip

        vertex_position = append(self.video, vertex_data, 32)
        index_position = append(self.system, struct.pack(f"<{len(indices)}H", *indices), 4)

        self.write_system("2I", format_offset + 24, 2 * len(indices), len(vertex_data))
        self.point_resource(record.index_buffers + format_index * 4, index_position)
        self.point_resource(record.vertex_buffers + format_index * 16, vertex_position)

    def point_resource(self, slot_offset, data_offset):
        resource, = read(self.package.data, "I", slot_offset)
        self.write_system("I", PMT_HEADER_SIZE + resource + 4, data_offset)

    def read_system(self, fmt, file_offset):
        value, = read(self.system, fmt, file_offset - PMT_HEADER_SIZE)
        return value

    def write_system(self, fmt, file_offset, *values):
        write(self.system, fmt, file_offset - PMT_HEADER_SIZE, *values)

    def compressed(self):
        header = struct.pack("<4I", self.package.object_count, self.package.texture_count,
                             len(self.system), len(self.video))
        return zlib.compress(header + self.system + self.video, 9)
