"""What the Driver Studio window does: keeps a library of your models and builds
them for the game's six drivers. Blender does the model work in the background."""

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import extra_slots
import game_install
import hidden_drivers
import or2_car
import or2_cartextures
import or2_tweakstextures

IS_EXE = getattr(sys, "frozen", False)
# The exe unpacks the Blender scripts to a temporary folder, but keeps your files beside itself
TOOLS = Path(sys._MEIPASS) / "tools" if IS_EXE else Path(__file__).parent
PROJECT = Path(sys.executable).parent if IS_EXE else TOOLS.parent
PLUGIN = TOOLS.parent / "plugin" / "build" / "dsound.dll"
LIBRARY = PROJECT / "library"
DRIVER_CACHE = PROJECT / "cache"
SETTINGS_FILE = PROJECT / "studio_settings.json"
LOG_FILE = PROJECT / "studio.log"
TEMP = PROJECT / "temp"     # keeps temporary files off the system drive, which may be full


@dataclass(frozen=True)
class Slot:
    driver: str     # the part after 'obj_chr_' in the game's file names
    label: str


SLOTS = [
    Slot("dr_mh00", "Alberto"),
    Slot("dr_lh00", "Jennifer"),
    Slot("dr_gh00", "Clarissa"),
    Slot("dr_s00", "Sam"),
    Slot("dr_w00", "Wolf"),
    Slot("dr_h00", "Holly"),
]


class StudioError(Exception):
    pass


def find_blender():
    """The newest Blender 3 in the usual install place, or nothing."""
    installs = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"
    found = sorted(installs.glob("Blender 3.*/blender.exe"))
    return str(found[-1]) if found else ""


def load_settings():
    settings = {"game_folder": "", "blender": find_blender()}
    if SETTINGS_FILE.exists():
        settings.update(json.loads(SETTINGS_FILE.read_text()))
    return settings


def save_settings(settings):
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2))


def stop_sharing_exe_libraries():
    """Otherwise Blender, started from the exe, can load the exe's DLLs instead of its own."""
    if IS_EXE:
        ctypes.windll.kernel32.SetDllDirectoryW(None)


def run_blender(settings, script, arguments, blend_file=None):
    if not Path(settings["blender"]).is_file():
        raise StudioError("Set the Blender program (blender.exe) at the top of the window.")
    command = [settings["blender"], "--background", *([str(blend_file)] if blend_file else []),
               "--python-exit-code", "1", "--python", str(TOOLS / script), "--",
               *map(str, arguments)]
    stop_sharing_exe_libraries()
    TEMP.mkdir(exist_ok=True)
    result = subprocess.run(command, capture_output=True, text=True, errors="replace",
                            env={**os.environ, "TEMP": str(TEMP), "TMP": str(TEMP)},
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    output = result.stdout + result.stderr
    with LOG_FILE.open("a", encoding="utf-8") as log:
        log.write(f"\n=== {script} {' '.join(map(str, arguments))}\n{output}")
    if result.returncode:
        errors = [line for line in output.splitlines()
                  if re.match(r"\w*(Error|Exception):", line) and not line.startswith("Error: script failed")]
        raise StudioError(errors[-1] if errors else f"{script} failed; see {LOG_FILE.name}")
    return output


def blend_file_major_version(path):
    """The Blender version a .blend file was saved with (major number only), or None if it can't be told."""
    with open(path, "rb") as file:
        header = file.read(17)
    if not header.startswith(b"BLENDER"):
        return None         # compressed files can't be read without decompressing them
    if header[7:8] in (b"_", b"-"):                     # before Blender 5: BLENDER-v306
        digits = header[9:12]
    else:                                               # Blender 5 and later: BLENDER17-01v0501
        digits = header[13:17]
    return int(digits) // 100 if digits.isdigit() else None


def blender_major_version(settings):
    output = subprocess.run([settings["blender"], "--version"], capture_output=True, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    found = re.search(r"Blender (\d+)\.", output)
    return int(found.group(1)) if found else None


def explain_unreadable_blend_file(settings, model_path, error):
    """A .blend file saved by a newer Blender than the one set in Driver Studio is reported as invalid."""
    if Path(model_path).suffix.lower() != ".blend":
        return error
    saved_with, running = blend_file_major_version(model_path), blender_major_version(settings)
    if saved_with and running and saved_with > running:
        return StudioError(f"This file was saved with Blender {saved_with}, but the Blender set above is version "
                           f"{running}, which cannot open it. Set the Blender program to Blender {saved_with} "
                           "or newer (any version works for everything else).")
    return error


class Character:
    """One model in the library, with its line-up settings."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.name = self.folder.name
        self.model = self.folder / "model.blend"
        self.lineup_file = self.folder / "lineup.json"
        self.preview = self.folder / "preview.png"

    def lineup(self):
        return json.loads(self.lineup_file.read_text()) if self.lineup_file.exists() else {}

    def save_lineup(self, values):
        self.lineup_file.write_text(json.dumps(values, indent=2))

    def build_path(self, slot):
        return self.folder / "builds" / f"{slot.driver}.sz"


def characters():
    if not LIBRARY.exists():
        return []
    return [Character(folder) for folder in sorted(LIBRARY.iterdir()) if (folder / "model.blend").exists()]


def add_character(settings, model_path):
    stem = re.sub(r"[^\w \-]", "_", Path(model_path).stem).strip() or "model"
    folder, number = LIBRARY / stem, 2
    while folder.exists():
        folder, number = LIBRARY / f"{stem} {number}", number + 1
    folder.mkdir(parents=True)
    try:
        run_blender(settings, "lineup_blender.py", ["add", model_path, folder / "model.blend"])
    except Exception as error:
        shutil.rmtree(folder)
        raise explain_unreadable_blend_file(settings, model_path, error) from error
    return Character(folder)


def remove_character(character):
    shutil.rmtree(character.folder)


def driver_blend(settings, slot):
    """The original driver as a .blend, read from the game the first time it is needed."""
    folder = DRIVER_CACHE / slot.driver
    blend = folder / f"{slot.driver}.blend"
    if not blend.exists():
        game_folder = settings["game_folder"]
        if not game_folder or not game_install.installed_path(game_folder, slot.driver).exists():
            raise StudioError("Set the game folder (the one with OR2006C2C.EXE) at the top of the window.")
        run_blender(settings, "import_driver_blender.py", [settings["game_folder"], slot.driver, folder])
    return blend


def line_up(settings, character, slot, prepared, preview=None):
    """Returns the settings that were used, including the automatic ones."""
    character.save_lineup(character.lineup())
    output = run_blender(settings, "lineup_blender.py",
                         ["line-up", character.model, character.lineup_file, prepared,
                          *([preview] if preview else [])],
                         driver_blend(settings, slot))
    return json.loads(re.search(r"^LINEUP (.*)$", output, re.MULTILINE).group(1))


def render_preview(settings, character, slot):
    prepared = character.folder / "preview.blend"
    used = line_up(settings, character, slot, prepared, character.preview)
    prepared.unlink()
    return used


def check_game_closed():
    if game_install.game_is_running():
        raise StudioError("Close the game first.")


def build(settings, character, slot, work, report):
    """Makes the character's game file for one driver, leaving working files in 'work'."""
    work.mkdir(exist_ok=True)
    build = character.build_path(slot)
    build.parent.mkdir(exist_ok=True)
    report("Lining up the model...")
    line_up(settings, character, slot, work / "prepared.blend")
    report("Fitting it to the driver...")
    run_blender(settings, "fit_model_blender.py", [work / "fitted.blend"], work / "prepared.blend")
    report("Writing the game file...")
    run_blender(settings, "export_driver_blender.py", [settings["game_folder"], build],
                work / "fitted.blend")
    return build


def build_and_install(settings, character, slot, report=lambda message: None):
    check_game_closed()
    work = character.folder / "work"
    built = build(settings, character, slot, work, report)
    check_game_closed()
    game_install.install(settings["game_folder"], slot.driver, built)
    shutil.rmtree(work)


def menu_name(text):
    """A name the plugin can use both on the licence screen and for a folder."""
    return re.sub(r"[^A-Za-z0-9 _\-]", "", text).strip()


def add_extra_character(settings, character, slot, name, report=lambda message: None):
    """Adds the character to the licence menu, using the skeleton of the given driver."""
    check_game_closed()
    name = menu_name(name)
    if not name:
        raise StudioError("Give the character a name using letters or numbers.")
    game_folder = settings["game_folder"]
    work = character.folder / "work"
    built = build(settings, character, slot, work, report)
    report("Drawing the licence menu pictures...")
    run_blender(settings, "portrait_blender.py", [name, work], work / "prepared.blend")
    check_game_closed()
    extra_slots.install_plugin(game_folder, PLUGIN)
    extra_slots.add(game_folder, name, slot.driver, built, work)
    shutil.rmtree(work)


def remove_extra_character(settings, name):
    check_game_closed()
    extra_slots.remove(settings["game_folder"], name)


def car_names(settings):
    """The cars a model can replace. A car's tuned version comes along; a tuned car with no plain one is listed alone."""
    layouts = or2_car.read_layouts(settings["game_folder"])
    return sorted(name for name in layouts if not (name.endswith("_t") and name[:-2] in layouts))


def versions_of_car(settings, car):
    """The car and, if the game has one, its tuned version."""
    layouts = or2_car.read_layouts(settings["game_folder"])
    return [name for name in (car, f"{car}_t") if name in layouts]


def car_status(settings, car):
    mesh = hidden_drivers.file_with_steering_wheel(settings["game_folder"], car)
    original = game_install.backup_of(or2_car.mesh_path(settings["game_folder"], car))
    return "Custom model" if original.exists() and not game_install.is_same_file(original, mesh) else "Original"


def replace_car(settings, car, model_path, turn_around, report=lambda message: None):
    """Builds the model for the car and its tuned version, and installs them over the originals."""
    check_game_closed()
    game_folder = settings["game_folder"]
    work = TEMP / "car_build"
    work.mkdir(parents=True, exist_ok=True)
    built, size_notes = {}, []
    full_size_folders = {}
    if settings.get("tweaks_car_textures"):
        if not (Path(game_folder) / "OutRun2006Tweaks.ini").exists():
            raise StudioError("OutRun2006Tweaks.ini was not found in the game folder. Install OutRun2006Tweaks "
                              "or turn off keeping the pictures for Tweaks.")
        if not or2_tweakstextures.replacement_is_enabled(game_folder):
            raise StudioError("SceneTextureReplacement is off in OutRun2006Tweaks.ini; turn it on or turn off "
                              "keeping the pictures for Tweaks.")
    for name in versions_of_car(settings, car):
        report(f"Building the {name} version...")
        built[name] = work / f"{name}.sz"
        try:
            output = run_blender(settings, "import_car_blender.py",
                                 [game_folder, name, model_path, built[name],
                                  *(["--turn-around"] if turn_around else []),
                                  *(["--tweaks-pictures-folder", full_size_folders.setdefault(name, work / f"{name}_pictures")]
                                    if settings.get("tweaks_car_textures") else [])])
        except StudioError as error:
            raise explain_unreadable_blend_file(settings, model_path, error) from error
        notes = [line for line in output.splitlines() if line.startswith(("SIZE", "SHRUNK", "JOINED", "ONESIDED", "REDUCED", "PICTURES"))]
        size_notes = size_notes or list(dict.fromkeys(notes))
    check_game_closed()
    for name, file in built.items():
        hidden_drivers.put_back_steering_wheel(game_folder, name)
        game_install.install_file(or2_car.mesh_path(game_folder, name), file)
        if name in full_size_folders:
            or2_tweakstextures.install_generated_pictures(game_folder, or2_car.mesh_path(game_folder, name).stem,
                                                          full_size_folders[name])
        else:
            or2_tweakstextures.remove_generated_pictures(game_folder, or2_car.mesh_path(game_folder, name).stem)
    shutil.rmtree(work)
    reapply_hidden_driver(settings, car)
    return [note.split(" ", 1)[1] for note in size_notes]     # more than the size note means it was shrunk or its materials joined


def restore_car(settings, car):
    check_game_closed()
    for name in versions_of_car(settings, car):
        hidden_drivers.put_back_steering_wheel(settings["game_folder"], name)
        game_install.restore_file(or2_car.mesh_path(settings["game_folder"], name))
        or2_tweakstextures.remove_generated_pictures(settings["game_folder"],
                                                     or2_car.mesh_path(settings["game_folder"], name).stem)
    reapply_hidden_driver(settings, car)


def install_car_textures(settings, car, pictures, mesh_file=None):
    """Puts the changed textures (number -> RGBA array) into one of the car's mesh files (the player car's
    by default). Returns the sizes they ended up with."""
    check_game_closed()
    game_folder = settings["game_folder"]
    mesh_file = mesh_file or or2_car.mesh_path(game_folder, car)
    is_player_car = mesh_file == or2_car.mesh_path(game_folder, car)
    if is_player_car:
        hidden_drivers.put_back_steering_wheel(game_folder, car)
    work = TEMP / "car_textures"
    work.mkdir(parents=True, exist_ok=True)
    edited_file = work / mesh_file.name
    sizes = or2_cartextures.write_edited_car(mesh_file, pictures, edited_file)
    game_install.install_file(mesh_file, edited_file)
    shutil.rmtree(work)
    if is_player_car:
        reapply_hidden_driver(settings, car)
    return sizes


def restore_car_file(settings, car, mesh_file):
    """Puts one mesh file of the car back as the game had it."""
    check_game_closed()
    if mesh_file == or2_car.mesh_path(settings["game_folder"], car):
        restore_car(settings, car)     # also brings back the tuned version, as the Cars panel does
    else:
        game_install.restore_file(mesh_file)


def driver_key(car):
    """The name the plugin knows a car by: the same for a car and its tuned version."""
    return car[:-2] if car.endswith("_t") else car


def driver_is_hidden(settings, car):
    return driver_key(car) in hidden_drivers.hidden_cars(settings["game_folder"])


def set_driver_hidden(settings, car, hidden):
    check_game_closed()
    game_folder = settings["game_folder"]
    if hidden:
        extra_slots.install_plugin(game_folder, PLUGIN)
        hidden_drivers.hide(game_folder, driver_key(car), versions_of_car(settings, car))
    else:
        hidden_drivers.show(game_folder, driver_key(car), versions_of_car(settings, car))


def reapply_hidden_driver(settings, car):
    """After a car's file has been replaced or restored, which brings its steering wheel back."""
    if driver_is_hidden(settings, car):
        hidden_drivers.hide(settings["game_folder"], driver_key(car), versions_of_car(settings, car))


def restore(settings, slot):
    check_game_closed()
    game_install.restore(settings["game_folder"], slot.driver)


def slot_status(settings, slot):
    game_folder = settings["game_folder"]
    if not game_install.installed_path(game_folder, slot.driver).exists():
        return "game file not found"
    if game_install.is_original(game_folder, slot.driver):
        return "Original"
    installed = game_install.file_hash(game_install.installed_path(game_folder, slot.driver))
    for character in characters():
        build = character.build_path(slot)
        if build.exists() and game_install.file_hash(build) == installed:
            return character.name
    return "Modified outside the studio"


def open_in_blender(settings, character):
    stop_sharing_exe_libraries()
    subprocess.Popen([settings["blender"], str(character.model)])
