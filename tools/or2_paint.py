"""The sixteen paint colours the game offers, kept as flat 8x8 textures in Common\\obj_pc_color_pmt.sz.

A car's paint textures carry the same pictures (and so the same Tweaks names), and the game swaps in the
colour that was chosen."""

import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy

import or2_carmodel
import or2_tweakstextures
from or2_character import PmtPackage

PAINT_PACKAGE = "obj_pc_color_pmt"
PAINT_TEXTURE_SIZE = (8, 8)


@dataclass
class PaintColour:
    number: int             # 1 to 16
    texture_index: int      # in the paint package
    name: or2_tweakstextures.TextureName
    picture: numpy.ndarray  # RGBA, with the Tweaks replacement if there is one

    @property
    def hash_name(self):
        return self.name.file_name

    def label(self):
        red, green, blue = (int(value) for value in self.picture[4, 4][:3])
        return f"Colour {self.number}: #{red:02X}{green:02X}{blue:02X}"


def paint_package_path(game_folder):
    return Path(game_folder) / "Common" / f"{PAINT_PACKAGE}.sz"


def read_paint_colours(game_folder):
    package = PmtPackage(zlib.decompress(paint_package_path(game_folder).read_bytes()))
    colours = []
    for index, dds in enumerate(package.textures()):
        picture = numpy.array(or2_carmodel.texture_image(dds))
        if picture.shape[1::-1] != PAINT_TEXTURE_SIZE:
            continue
        name = or2_tweakstextures.TextureName(game_folder, PAINT_PACKAGE, index, bytes(dds))
        replacement = name.existing_file()
        if replacement:
            picture = or2_tweakstextures.read_picture(replacement)
        colours.append(PaintColour(len(colours) + 1, index, name, picture))
    return colours


def flat_picture(red, green, blue, alpha):
    return numpy.full((*PAINT_TEXTURE_SIZE[::-1], 4), (red, green, blue, alpha), dtype=numpy.uint8)
