"""The game folder's side of extra cars: the list of them and each one's files.

The plugin (see extra_slots.install_plugin) reads extra_cars.ini. An extra car shares the
car select entry of one of the game's cars, and is stepped to with the P key (or a click of the gamepad left stick).
"""

import configparser
import shutil
from pathlib import Path

LIST_NAME = "extra_cars.ini"
FILES_FOLDER = "custom_cars"


def read_list(game_folder):
    cars = configparser.ConfigParser(interpolation=None)
    cars.read(Path(game_folder) / LIST_NAME, encoding="mbcs")
    return cars


def write_list(game_folder, cars):
    with (Path(game_folder) / LIST_NAME).open("w", encoding="mbcs") as file:
        cars.write(file, space_around_delimiters=False)


def names(game_folder):
    return read_list(game_folder).sections() if game_folder else []


def base_of(game_folder, name):
    return read_list(game_folder)[name]["base"]


def files_folder(game_folder, name):
    return Path(game_folder) / FILES_FOLDER / name


def add(game_folder, name, base_car, model, tuned_model=None):
    """model and tuned_model are built mesh files for the base car and its tuned version."""
    folder = files_folder(game_folder, name)
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(model, folder / "model.sz")
    relative = f"{FILES_FOLDER}\\{name}"
    entry = {"base": base_car, "model": f"{relative}\\model.sz"}
    if tuned_model:
        shutil.copyfile(tuned_model, folder / "model_t.sz")
        entry["model_tuned"] = f"{relative}\\model_t.sz"

    cars = read_list(game_folder)
    cars[name] = entry
    write_list(game_folder, cars)


def remove(game_folder, name):
    cars = read_list(game_folder)
    cars.remove_section(name)
    write_list(game_folder, cars)
    shutil.rmtree(files_folder(game_folder, name), ignore_errors=True)
