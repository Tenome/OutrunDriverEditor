"""Puts an exported driver mesh into the game, keeping the original, or restores it.

    python install_driver_mod.py <game folder> <name> <modded .sz>
    python install_driver_mod.py <game folder> <name> --restore
"""

import sys

import game_install


def main():
    game_folder, name, source = sys.argv[1:]
    if source == "--restore":
        game_install.restore(game_folder, name)
        print(f"restored {name}")
    else:
        game_install.install(game_folder, name, source)
        print(f"installed {source} as {game_install.installed_path(game_folder, name)}")


main()
