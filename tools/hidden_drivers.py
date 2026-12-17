"""The game folder's side of hidden drivers: which cars show no driver, and the emptied driver files
the plugin switches to for them."""

import configparser
import shutil
import zlib
from pathlib import Path

import empty_driver
import or2_car
from or2_character import PmtPackage, Submesh
from or2_writer import MeshFileWriter

LIST_NAME = "hidden_drivers.ini"
FILES_FOLDER = "hidden_drivers"
DRIVERS = ["dr_mh00", "dr_s00", "dr_w00", "dr_gh00", "dr_lh00", "dr_h00"]


def read_list(game_folder):
    cars = configparser.ConfigParser(interpolation=None)
    cars.optionxform = str      # car names are case-sensitive keys
    cars.read(Path(game_folder) / LIST_NAME, encoding="mbcs")
    if not cars.has_section("cars"):
        cars.add_section("cars")
    return cars


def hidden_cars(game_folder):
    cars = read_list(game_folder)["cars"]
    return {name for name in cars if cars[name] == "1"}


def write_list(game_folder, cars):
    with (Path(game_folder) / LIST_NAME).open("w", encoding="mbcs") as file:
        cars.write(file, space_around_delimiters=False)


def write_empty_drivers(game_folder):
    folder = Path(game_folder) / FILES_FOLDER
    folder.mkdir(exist_ok=True)
    for driver in DRIVERS:
        (folder / f"{driver}.sz").write_bytes(empty_driver.emptied_driver(game_folder, driver))


# The steering wheel is part of the car's own file. While the driver is hidden, the installed car
# file has that part emptied, and the file as it was is kept here to put back.

def steering_wheel_backup(game_folder, name):
    return Path(game_folder) / FILES_FOLDER / "steering_wheels" / f"{name}.sz"


def without_steering_wheel(game_folder, name, car_file):
    object_index = or2_car.read_layouts(game_folder)[name].steering_wheel.object_number
    data = car_file.read_bytes()
    if object_index is None:
        return data
    writer = MeshFileWriter(data)
    package = PmtPackage(zlib.decompress(data))
    groups = [group for _, _, group in package.draw_list(package.object_record(object_index))]
    writer.replace_object(object_index, {group: Submesh([], [], None, group) for group in groups})
    return writer.compressed()


def remove_steering_wheel(game_folder, name):
    installed = or2_car.mesh_path(game_folder, name)
    backup = steering_wheel_backup(game_folder, name)
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(installed, backup)
    installed.write_bytes(without_steering_wheel(game_folder, name, backup))


def put_back_steering_wheel(game_folder, name):
    backup = steering_wheel_backup(game_folder, name)
    if backup.exists():
        shutil.copyfile(backup, or2_car.mesh_path(game_folder, name))
        backup.unlink()


def file_with_steering_wheel(game_folder, name):
    """The car's installed file, ignoring the emptied steering wheel."""
    backup = steering_wheel_backup(game_folder, name)
    return backup if backup.exists() else or2_car.mesh_path(game_folder, name)


def hide(game_folder, car, versions):
    """car is the plugin's name for the car; versions are the file names (the car and its tuned version)."""
    write_empty_drivers(game_folder)
    cars = read_list(game_folder)
    cars["cars"][car] = "1"
    write_list(game_folder, cars)
    for name in versions:
        put_back_steering_wheel(game_folder, name)
        remove_steering_wheel(game_folder, name)


def show(game_folder, car, versions):
    cars = read_list(game_folder)
    cars.remove_option("cars", car)
    write_list(game_folder, cars)
    for name in versions:
        put_back_steering_wheel(game_folder, name)
    if not hidden_cars(game_folder):
        shutil.rmtree(Path(game_folder) / FILES_FOLDER, ignore_errors=True)
