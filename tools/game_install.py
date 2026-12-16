"""Puts driver mesh files into the game and takes them out again, keeping the originals."""

import hashlib
import shutil
import subprocess
from pathlib import Path

GAME_PROCESS = "OR2006C2C.EXE"


def installed_path(game_folder, driver):
    return Path(game_folder) / "Chr" / f"obj_chr_{driver}_pmt.sz"


def backup_path(game_folder, driver):
    installed = installed_path(game_folder, driver)
    return installed.with_name(installed.name + ".original")


def game_is_running():
    listing = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {GAME_PROCESS}"], capture_output=True,
                             text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return GAME_PROCESS.lower() in listing.stdout.lower()


def install(game_folder, driver, source):
    installed, backup = installed_path(game_folder, driver), backup_path(game_folder, driver)
    if not backup.exists():
        shutil.copy2(installed, backup)
    shutil.copyfile(source, installed)


def restore(game_folder, driver):
    backup = backup_path(game_folder, driver)
    if backup.exists():
        shutil.copy2(backup, installed_path(game_folder, driver))


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def is_original(game_folder, driver):
    backup = backup_path(game_folder, driver)
    return not backup.exists() or file_hash(backup) == file_hash(installed_path(game_folder, driver))
