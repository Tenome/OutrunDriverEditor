"""OutRun2006Tweaks texture replacement: finding the pictures it loads in place of a car's textures,
and writing new ones.

Tweaks names a replacement [hash]_[width]x[height].dds, where the hash is the XXH32 of the original texture's
DDS bytes. The file can sit in textures\\load\\, or in a folder named after the mesh file
(textures\\load\\obj_plcar_f40_pmt\\), and may start with the texture's number in that file ("3_").
"""

import configparser
from pathlib import Path

import numpy
from PIL import Image

from or2_cartextures import has_transparency
from or2_writer import build_dds, build_dxt1_dds

DEFAULT_TEXTURE_FOLDER = "textures"
MASK = 0xFFFFFFFF
PRIME_1, PRIME_2, PRIME_3, PRIME_4, PRIME_5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393


def rotate_left(value, bits):
    return ((value << bits) | (value >> (32 - bits))) & MASK


def xxh32(data):
    """The 32-bit xxHash with seed 0, which Tweaks uses to name textures."""
    length, position = len(data), 0
    if length >= 16:
        lanes = [(PRIME_1 + PRIME_2) & MASK, PRIME_2, 0, (-PRIME_1) & MASK]
        while position <= length - 16:
            for lane in range(4):
                word = int.from_bytes(data[position:position + 4], "little")
                position += 4
                lanes[lane] = rotate_left((lanes[lane] + word * PRIME_2) & MASK, 13) * PRIME_1 & MASK
        result = (rotate_left(lanes[0], 1) + rotate_left(lanes[1], 7)
                  + rotate_left(lanes[2], 12) + rotate_left(lanes[3], 18)) & MASK
    else:
        result = PRIME_5
    result = (result + length) & MASK
    while position <= length - 4:
        word = int.from_bytes(data[position:position + 4], "little")
        result = rotate_left((result + word * PRIME_3) & MASK, 17) * PRIME_4 & MASK
        position += 4
    while position < length:
        result = rotate_left((result + data[position] * PRIME_5) & MASK, 11) * PRIME_1 & MASK
        position += 1
    result ^= result >> 15
    result = result * PRIME_2 & MASK
    result ^= result >> 13
    result = result * PRIME_3 & MASK
    return result ^ (result >> 16)


PICTURE_ENDINGS = {".dds", ".png", ".jpg", ".jpeg", ".bmp", ".tga"}


def is_named_by_hash(path):
    """A file named like a Tweaks replacement ([number_]hash_WxH), which belongs to some texture of its own."""
    parts = path.name.split(".")[0].lower().split("_")
    return len(parts) >= 2 and "x" in parts[-1] and all(c in "0123456789abcdef" for c in parts[-2])


def load_folder(game_folder):
    settings = configparser.ConfigParser(inline_comment_prefixes=("#",), interpolation=None)
    settings.optionxform = str
    settings.read(Path(game_folder) / "OutRun2006Tweaks.ini", encoding="utf-8")
    name = settings.get("Graphics", "TextureBaseFolder", fallback=DEFAULT_TEXTURE_FOLDER).strip() or DEFAULT_TEXTURE_FOLDER
    return Path(game_folder) / name / "load"


def replacement_is_enabled(game_folder):
    settings = configparser.ConfigParser(inline_comment_prefixes=("#",), interpolation=None)
    settings.read(Path(game_folder) / "OutRun2006Tweaks.ini", encoding="utf-8")
    return settings.getboolean("Graphics", "SceneTextureReplacement", fallback=True)


class TextureName:
    """Where Tweaks looks for the replacement of one texture of a mesh file."""

    def __init__(self, game_folder, mesh_file_stem, texture_index, dds_bytes):
        width, height = int.from_bytes(dds_bytes[16:20], "little"), int.from_bytes(dds_bytes[12:16], "little")
        self.file_name = f"{xxh32(dds_bytes):X}_{width}x{height}.dds"
        self.indexed_file_name = f"{texture_index}_{self.file_name}"
        self.texture_index = texture_index
        self.mesh_folder = load_folder(game_folder) / mesh_file_stem
        self.load_folder = load_folder(game_folder)

    def places_in_search_order(self):
        return [self.mesh_folder / self.indexed_file_name, self.mesh_folder / self.file_name,
                self.load_folder / self.indexed_file_name, self.load_folder / self.file_name]

    def existing_file(self):
        return next((path for path in self.places_in_search_order() if path.exists()), None)

    def variant_files(self):
        """Every file that could be this texture's picture: the ones named for it in the mesh's folder and in
        the load folder (also with another ending, such as .dds_o for a switched-off one), then the other
        pictures lying in the mesh's folder."""
        stem = self.file_name.lower()[:-len(".dds")]
        named_for_it = []
        for folder in (self.mesh_folder, self.load_folder):
            if folder.is_dir():
                for path in sorted(folder.iterdir()):
                    lowered = path.name.lower()
                    if path.is_file() and (lowered.startswith(stem) or lowered.startswith(f"{self.texture_index}_{stem}")):
                        named_for_it.append(path)
        other_pictures = []
        if self.mesh_folder.is_dir():
            for path in sorted(self.mesh_folder.iterdir()):
                if path.suffix.lower() in PICTURE_ENDINGS and path not in named_for_it and not is_named_by_hash(path):
                    other_pictures.append(path)
        return named_for_it + other_pictures

    def own_file(self):
        """Where this program saves a replacement: only this texture of this mesh file."""
        return self.mesh_folder / self.indexed_file_name


def read_picture(path, size=None):
    """RGBA array of any picture Pillow can read (also a .dds_o). size makes it that (width, height)."""
    with Image.open(path) as picture:
        picture = picture.convert("RGBA")
        if size and picture.size != tuple(size):
            picture = picture.resize(tuple(size), Image.LANCZOS)
        return numpy.array(picture)


def save_replacement(name, picture):
    """picture is an RGBA array. Writes it as the replacement that Tweaks will load."""
    build = build_dds if has_transparency(picture) else build_dxt1_dds
    name.own_file().parent.mkdir(parents=True, exist_ok=True)
    name.own_file().write_bytes(build(picture))


def remove_replacement(name):
    """Removes the replacement this program saved. Returns False if the one in use is somebody else's file."""
    if name.own_file().exists():
        name.own_file().unlink()
        if not any(name.mesh_folder.iterdir()):
            name.mesh_folder.rmdir()
    return name.existing_file() is None
