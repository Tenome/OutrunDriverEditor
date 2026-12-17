"""Puts a custom car model into the game in place of one of its cars, or takes it out again.

    python import_car.py <car> <model> [--turn-around]
    python import_car.py <car> --restore

<car> is the name in the game's file names, such as dino or f40; its tuned version (dino_t)
is changed along with it. The game and Blender locations come from Driver Studio's settings
unless given with --game and --blender.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import game_install
import or2_car

TOOLS = Path(__file__).resolve().parent
PROJECT = TOOLS.parent
SETTINGS_FILE = PROJECT / "studio_settings.json"
OUTPUT_FOLDER = PROJECT / "out" / "cars"


def parse_arguments():
    settings = json.loads(SETTINGS_FILE.read_text()) if SETTINGS_FILE.exists() else {}
    parser = argparse.ArgumentParser(description="Put a custom car model into OutRun 2006.")
    parser.add_argument("car")
    parser.add_argument("model", nargs="?", type=Path)
    parser.add_argument("--restore", action="store_true", help="put the original car back")
    parser.add_argument("--turn-around", action="store_true", help="the model faces backwards")
    parser.add_argument("--no-install", action="store_true", help="only write the mesh files to out/cars")
    parser.add_argument("--game", default=settings.get("game_folder"), help="folder with OR2006C2C.EXE")
    parser.add_argument("--blender", default=settings.get("blender"), help="blender.exe")
    arguments = parser.parse_args()
    if not arguments.game:
        parser.error("give the game folder with --game")
    if not arguments.restore and not (arguments.model and arguments.blender):
        parser.error("give a model, and Blender with --blender")
    return arguments


def build(arguments, car, output):
    command = [arguments.blender, "--background", "--python-exit-code", "1",
               "--python", str(TOOLS / "import_car_blender.py"), "--",
               arguments.game, car, str(arguments.model), str(output)]
    if arguments.turn_around:
        command.append("--turn-around")
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode:
        sys.exit(result.stdout[-3000:] + result.stderr[-3000:])
    print(next(line for line in result.stdout.splitlines() if line.startswith("EXPORTED")))


def main():
    arguments = parse_arguments()
    layouts = or2_car.read_layouts(arguments.game)
    if arguments.car not in layouts:
        sys.exit(f"no car called {arguments.car}; choose from {', '.join(sorted(layouts))}")
    cars = [car for car in (arguments.car, f"{arguments.car}_t") if car in layouts]

    if not arguments.no_install and game_install.game_is_running():
        sys.exit("close the game first")

    if arguments.restore:
        for car in cars:
            game_install.restore_file(or2_car.mesh_path(arguments.game, car))
            print(f"restored {car}")
        return

    OUTPUT_FOLDER.mkdir(parents=True, exist_ok=True)
    outputs = {car: OUTPUT_FOLDER / f"obj_plcar_{car}_pmt.sz" for car in cars}
    for car, output in outputs.items():
        build(arguments, car, output)
    if not arguments.no_install:
        for car, output in outputs.items():
            game_install.install_file(or2_car.mesh_path(arguments.game, car), output)
            print(f"installed {car}")


main()
