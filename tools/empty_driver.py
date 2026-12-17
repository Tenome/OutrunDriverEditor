"""A driver's game file with every shape emptied, so that the game draws nothing."""

import zlib
from pathlib import Path

import or2_character
from or2_character import PmtPackage, Submesh
from or2_writer import MeshFileWriter


def emptied_driver(game_folder, driver):
    source_file = Path(or2_character.original_mesh_path(game_folder, driver))
    writer = MeshFileWriter(source_file.read_bytes())
    package = PmtPackage(zlib.decompress(source_file.read_bytes()))
    for object_index in range(package.object_count):
        groups = [group for _, _, group in package.draw_list(package.object_record(object_index))]
        writer.replace_object(object_index, {group: Submesh([], [], None, group) for group in groups})
    return writer.compressed()
