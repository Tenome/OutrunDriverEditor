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


def build_dds(pixels):
    """An uncompressed 32-bit DDS with a full mip chain, from RGBA pixels (top row first)."""
    height, width = pixels.shape[:2]
    levels = [pixels]
    while max(levels[-1].shape[:2]) > 1:
        level = levels[-1].astype(numpy.uint16)
        if level.shape[0] > 1:
            level = (level[0::2] + level[1::2]) // 2
        if level.shape[1] > 1:
            level = (level[:, 0::2] + level[:, 1::2]) // 2
        levels.append(level.astype(numpy.uint8))

    header = struct.pack("<4s7I44x", b"DDS ", 124, 0x2100F, height, width, width * 4, 0, len(levels))
    header += struct.pack("<8I", 32, 0x41, 0, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    header += struct.pack("<5I", 0x401008, 0, 0, 0, 0)
    return header + b"".join(level[..., [2, 1, 0, 3]].tobytes() for level in levels)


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

    def replace_texture(self, texture_index, pixels):
        package = self.package
        resource_table = (package.system_start + XMT_HEADER_SIZE + OBJECT_RECORD_SIZE * package.object_count
                          + 4 * package.texture_count + 4)
        dds = build_dds(pixels)
        position = append(self.video, dds, 32)
        entry = resource_table + 12 + 20 * texture_index
        self.write_system("I", entry + 4, position)
        self.write_system("I", entry + 16, len(dds) - 128)
        # The resource table's total size has to reach past the appended data
        header_size, = read(package.data, "I", resource_table + 8)
        self.write_system("I", resource_table + 4, header_size + len(self.video))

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

    def write_system(self, fmt, file_offset, *values):
        write(self.system, fmt, file_offset - PMT_HEADER_SIZE, *values)

    def compressed(self):
        header = struct.pack("<4I", self.package.object_count, self.package.texture_count,
                             len(self.system), len(self.video))
        return zlib.compress(header + self.system + self.video, 9)
