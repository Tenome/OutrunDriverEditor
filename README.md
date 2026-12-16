# OutRun Driver Editor

Put your own character models into the PC version of **OutRun 2006: Coast 2 Coast**, or edit
the original drivers in Blender.

**Driver Studio** is a small window that takes a model, lines it up with one of the game's
drivers, converts it and installs it. The original file is backed up and can be restored.

## What you need

- Windows and your own copy of the game.
- [OutRun2006Tweaks](https://github.com/emoose/OutRun2006Tweaks), with:
  - `UseHiDefCharacters` on. The editor replaces the hi-def Alberto, Jennifer and Clarissa
    that this setting switches to.
  - `AllowCharacterSelection` on, if you want to pick drivers on the licence screen.
- [Blender 3.6](https://www.blender.org/download/lts/3-6/). Other versions are untested with
  the whole process.
- [Python 3](https://www.python.org/downloads/), only to run from source or use the command
  line.

No game files are included here. Everything is read from your own installation.

## Quick start

1. Download `DriverStudio.exe` from
   [Releases](https://github.com/Tenome/OutrunDriverEditor/releases) and put it in a folder of
   its own. It keeps your models and settings next to itself.
2. Run it. The exe is not signed, so Windows may warn you the first time.
3. At the top of the window, set the **game folder** (the one containing `OR2006C2C.EXE`) and,
   if it was not found, the **Blender program** (`blender.exe`).
4. **Add model...** takes an `.fbx`, `.glb`, `.gltf`, `.obj` or `.blend` file and keeps a copy
   in the `library` folder.
5. Pick a driver on the right. The picture shows your model with the original driver over it
   in orange. Adjust with the sliders if needed.
6. Close the game, then press **Install model on this driver**.

**Restore original driver** and **Restore all drivers** undo it.

## Drivers you can replace

| Driver | Game file name |
| --- | --- |
| Alberto | `dr_mh00` |
| Jennifer | `dr_lh00` |
| Clarissa | `dr_gh00` |
| Spare man | `dr_s00` |
| Spare man | `dr_w00` |
| Spare woman | `dr_h00` |

These are the six choices on the licence screen. The licence screen keeps showing the original
portraits. Adding a seventh character is not supported.

## Preparing a model

- A person with arms out to the sides (T or A pose), standing or seated.
- A-pose arms are lifted and standing legs are seated automatically.
- If it faces the wrong way, use **Turn**.
- For any other pose, press **Pose in Blender**, pose it with its rig, save, then press
  **Reset to automatic**.
- The original drivers have no feet. If your model's legs or shoes poke through the car,
  lower **Leg length**.

The model does not need to be rigged: it takes its bone weights from the driver it replaces.

## What has been tested

Tested in game: replacing Alberto, with simple and textured models, and editing the original
model. The other five drivers have been built and checked outside the game only. Please report
problems with them.

Only one installation of the game has been tried.

## Limits

- All of a model's textures are packed into one 1024x1024 image, so a model with many
  materials loses detail. Only the base colour is used.
- Tiling textures are not supported (UVs are clamped).
- The open and gripping hand poses both use your model's one hand shape.
- Where the driver's parts cannot hold a point's bone weights, the point is moved to a nearer
  bone, so it bends a little differently.
- The automatic line-up works from the shape alone. Bulky torsos or unusual proportions may
  need posing in Blender.
- Hand placement on `dr_s00` and `dr_w00` is borrowed from Alberto, as their files have none.
- See-through areas in textures and very high polygon counts are untested. A single mesh
  section cannot pass 65,536 vertices.
- Only the in-car driver models are replaced, not the low-detail ones used for traffic and
  other players.

## Editing an original driver

Run these from a copy of this repository, changing the paths to yours. First, read the driver
into Blender:

```powershell
& "C:\Program Files\Blender Foundation\Blender 3.6\blender.exe" --background --python tools\import_driver_blender.py -- "C:\Games\OutRun2006" dr_mh00 out\dr_mh00
```

Edit `out\dr_mh00\dr_mh00.blend` in Blender and save it.

- Edit geometry inside the existing meshes. Do not join or delete the mesh objects.
- To change a texture, replace the image inside a `texNN` material. Images are resized to
  power-of-two sides, 1024 at most.

Then write the game file, install it, or put the original back:

```powershell
& "C:\Program Files\Blender Foundation\Blender 3.6\blender.exe" --background out\dr_mh00\dr_mh00.blend --python tools\export_driver_blender.py -- "C:\Games\OutRun2006" obj_chr_dr_mh00_pmt.sz
```

```powershell
python tools\install_driver_mod.py "C:\Games\OutRun2006" dr_mh00 obj_chr_dr_mh00_pmt.sz
```

```powershell
python tools\install_driver_mod.py "C:\Games\OutRun2006" dr_mh00 --restore
```

Exported `.sz` files contain the original game's data, so share your source models rather than
these.

## Building from source

`Driver Studio.bat` runs the window directly with Python. `build_exe.bat` makes
`dist\DriverStudio.exe` and needs [PyInstaller](https://pyinstaller.org/).

## How it works

| File in the game | Contents |
| --- | --- |
| `Chr\obj_chr_<name>_pmt.sz` | zlib-compressed model: meshes and textures |
| `Chr\CHR_<NAME>.bin` | which parts follow which bones, and the bind matrices |
| `Common\bone.bin` | bone names |
| `Common\object_db_bin.sz` | part names |

A driver is split into many parts, each able to use only a few bones. Fitting a model gives
every point the weights of the nearest spot on the original driver, cuts the model into those
parts, and keeps shared points weighted alike so that no seams open.

| Script in `tools` | Job |
| --- | --- |
| `or2_character.py`, `or2_writer.py` | read and write the game's files (start here for the format) |
| `or2_blender.py`, `import_driver_blender.py`, `export_driver_blender.py` | game to Blender and back |
| `or2_lineup.py`, `lineup_blender.py` | place a model on a driver |
| `fit_model_blender.py` | turn it into the driver's parts |
| `driver_studio.py`, `or2_studio.py`, `game_install.py` | the window and installing |
| `examples_big_head.py` | a small example edit |

## Credits

- [OutRun2006Tweaks](https://github.com/emoose/OutRun2006Tweaks) by emoose, whose source
  documents how the game picks drivers.
- [outrun2-decomp](https://github.com/r4dius/outrun2-decomp) by r4dius, used for hints about
  the file formats.
- An existing Noesis script for OutRun 2006 `.pmt` models, a starting point for the model
  format.

OutRun is a trademark of SEGA. This is an unofficial fan project, not affiliated with SEGA.

## License

MIT. See [LICENSE](LICENSE).
