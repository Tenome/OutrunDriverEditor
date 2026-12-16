"""The game folder's side of extra characters: the plugin, its list of characters,
and each character's files."""

import configparser
import shutil
from pathlib import Path

PLUGIN_NAME = "dsound.dll"
LIST_NAME = "extra_characters.ini"
FILES_FOLDER = "characters"


class PluginError(Exception):
    pass


def read_list(game_folder):
    characters = configparser.ConfigParser(interpolation=None)
    characters.read(Path(game_folder) / LIST_NAME, encoding="mbcs")
    return characters


def write_list(game_folder, characters):
    with (Path(game_folder) / LIST_NAME).open("w", encoding="mbcs") as file:
        characters.write(file, space_around_delimiters=False)


def names(game_folder):
    return read_list(game_folder).sections() if game_folder else []


def files_folder(game_folder, name):
    return Path(game_folder) / FILES_FOLDER / name


def install_plugin(game_folder, plugin):
    installed = Path(game_folder) / PLUGIN_NAME
    if installed.exists() and LIST_NAME.encode() not in installed.read_bytes():
        raise PluginError(f"The game folder already has another {PLUGIN_NAME}, so the extra "
                          "characters plugin cannot be added beside it.")
    if not Path(plugin).exists():
        raise PluginError(r"The plugin is not built yet: run plugin\build_plugin.bat first.")
    shutil.copyfile(plugin, installed)


def add(game_folder, name, base_driver, model, images):
    """images: the folder holding thumbnail.png and name.png."""
    folder = files_folder(game_folder, name)
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(model, folder / "model.sz")
    for picture in ("thumbnail.png", "name.png"):
        shutil.copyfile(Path(images) / picture, folder / picture)

    relative = f"{FILES_FOLDER}\\{name}"
    characters = read_list(game_folder)
    characters[name] = {
        "base": base_driver,
        "model": f"{relative}\\model.sz",
        "thumbnail": f"{relative}\\thumbnail.png",
        "name_image": f"{relative}\\name.png",
    }
    write_list(game_folder, characters)


def remove(game_folder, name):
    characters = read_list(game_folder)
    characters.remove_section(name)
    write_list(game_folder, characters)
    shutil.rmtree(files_folder(game_folder, name), ignore_errors=True)
