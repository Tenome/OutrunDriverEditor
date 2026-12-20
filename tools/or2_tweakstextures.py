"""OutRun2006Tweaks texture replacement: finding the pictures it loads in place of a car's textures,
and writing new ones.

Tweaks names a replacement [hash]_[width]x[height].dds, where the hash is the XXH32 of the original texture's
DDS bytes. The file can sit in textures\\load\\, or in a folder named after the mesh file
(textures\\load\\obj_plcar_f40_pmt\\), and may start with the texture's number in that file ("3_").
"""

import configparser
import shutil
from pathlib import Path

import numpy
from PIL import Image

from or2_cartextures import has_transparency
from xxhash32 import xxh32
from or2_writer import build_dds, build_dxt1_dds

DEFAULT_TEXTURE_FOLDER = "textures"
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


GENERATED_LIST = "driver_studio_files.txt"     # remembers which files in a mesh's folder this program made


def remove_generated_pictures(game_folder, mesh_file_stem):
    folder = load_folder(game_folder) / mesh_file_stem
    list_file = folder / GENERATED_LIST
    if not list_file.exists():
        return
    for name in list_file.read_text(encoding="utf-8").split():
        (folder / name).unlink(missing_ok=True)
    list_file.unlink()
    if not any(folder.iterdir()):
        folder.rmdir()


def install_generated_pictures(game_folder, mesh_file_stem, source_folder):
    """Moves the .dds files made by the car importer into the mesh's Tweaks folder, replacing earlier ones."""
    remove_generated_pictures(game_folder, mesh_file_stem)
    folder = load_folder(game_folder) / mesh_file_stem
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for file in sorted(Path(source_folder).glob("*.dds")):
        shutil.copyfile(file, folder / file.name)
        names.append(file.name)
    (folder / GENERATED_LIST).write_text("\n".join(names), encoding="utf-8")
