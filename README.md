# OutRun Driver Editor

Put your own character models into the PC version of **OutRun 2006: Coast 2 Coast**, or edit
the original drivers in Blender.

**Driver Studio** is a small window that takes a model, lines it up with one of the game's
drivers, converts it and installs it. The original file is backed up and can be restored.
It can also add your models as **new characters** beside the original six.

## What you need

- Windows and your own copy of the game.
- [OutRun2006Tweaks](https://github.com/emoose/OutRun2006Tweaks), with:
  - `UseHiDefCharacters` on. The editor replaces the hi-def Alberto, Jennifer and Clarissa
    that this setting switches to.
- [Blender](https://www.blender.org/download/), version 3.6 or newer. Drivers and cars have been
  tried with 3.6 and 5.0. A `.blend` file needs a Blender at least as new as the one that saved it.
  Only the objects that are visible in the file are used, so hidden rig shapes are left out. Materials
  coloured by shader nodes (tints, node groups) are baked to pictures with Blender's Cycles when a model is
  added, which takes about a minute for a large model.
- [Python 3](https://www.python.org/downloads/), only to run from source or use the command
  line. Running from source also needs `pip install pillow numpy` for the car preview.

No game files are included here. Everything is read from your own installation.

## Quick start

1. Download `DriverStudio.exe` from
   [Releases](https://github.com/Tenome/OutrunDriverEditor/releases) and put it in a folder of
   its own. It keeps your models, settings and temporary files next to itself.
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
| Sam | `dr_s00` |
| Wolf | `dr_w00` |
| Holly | `dr_h00` |

These are the six choices on the licence screen. Replacing a driver keeps the original's
portrait and name in the menu.

## Adding new characters

1. In Driver Studio, select one of your models, and the driver whose body it should use.
2. Press **Add model as a new character...** and give it a name.
3. In the game, open the licence screen's driver menu and press down on the bottom row to reach
   the new characters. Up on the top row goes back.

Studio draws the photo and name from your model. Characters are shown six to a
page, and the menu has as many pages as they need.

This works through a small plugin, `dsound.dll`, that Studio copies into the game folder along
with `extra_characters.ini` and a `characters` folder. It changes nothing on disk in the game
itself: delete `dsound.dll` to turn it off. Your licence still records one of the original six
(the body the character borrows), so saves stay valid without the plugin. The plugin writes
what it did to `extra_characters.log`.

To use your own menu pictures, replace the `.png` files in the character's folder. Their
proportions are 66x75 (thumbnail) and 179x16 (name), at any size, and they are stored upside
down.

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

Tested in game: replacing Alberto, with simple and textured models, editing the original model,
and adding new characters on all six drivers' bodies, with their menu pages, photos and names.
The women's skeletons are narrower at the shoulders, so Studio narrows a model to suit them;
this has been checked in game. Replacing a driver other than Alberto has been
checked outside the game only.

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

## Custom cars

Driver Studio's **Cars in the game** panel replaces one of the game's cars with a model
(obj, fbx, glb or blend): select the car, press "Replace car with a model...", and choose the
file. "Restore original car" puts the original back. The command line below does the same.

**Show or hide the driver in this car** stops the game drawing the driver and the steering wheel in the selected car (and its tuned
version), for models where they would poke through or float. The plugin switches to emptied copies of the
drivers (`hidden_drivers\\` in the game folder) while that car is chosen in the car select screen. The
steering wheel is emptied in the car's own file, and put back when you show the driver again.

A custom model takes the looks of one of the game's cars. That
car's handling, collision, wheel positions and seats stay, and your model is scaled so its
wheelbase matches.

```powershell
python tools\import_car.py dino "C:\Models\car.obj" --game "C:\Games\OutRun2006" --blender "C:\Program Files\Blender Foundation\Blender 3.6\blender.exe"
```

```powershell
python tools\import_car.py dino --restore --game "C:\Games\OutRun2006"
```

- The first word is the car to replace, as in the game's file names (`Cars\obj_plcar_*`). Its
  tuned version is changed too, and both originals are backed up.
- `--game` and `--blender` can be left out once Driver Studio has saved them.
- Wheels must be separate geometry with `tire`, `tyre` or `wheel` in their material or object
  names. A model without wheels is scaled to the car's length, and the car gets no wheels.
  The model should face Blender's front view; add `--turn-around` if it does not.
- A model more than 15% longer or wider than the game's car is scaled down until it is about the
  same size, and Driver Studio says so. Its wheels stay where the game's wheels are.
- A model with more materials than the car has room for (6 on the 250 GTO) gets its biggest pictured materials
  kept and the rest packed into one shared picture. A model with more detail than the game's memory for a car
  holds is first drawn from the outside only, then thinned out (Blender's Decimate) until it fits. The window
  tells you when either happened. Detailed models end up with small pictures, so a plain, low-poly model looks best.
- **Let OutRun2006Tweaks load the full-size pictures** (a checkbox in the Cars panel, needs OutRun2006Tweaks with
  `SceneTextureReplacement` on): the car file keeps 64 px pictures and the real ones are written to
  `textures\load\<car file>\`, where Tweaks loads them in the game. Restoring the car removes those files.
  This gives sharp pictures without using the car's 1 MB, though the shape still has to fit.
- Every face is made two-sided, so models with inconsistent winding show correctly.
- The body gets one picture for each material. A car has room for a handful.
- The game gives a car about 1 MB for its pictures and shapes, so large pictures are shrunk
  to fit.
- Doors and brake lamps of the replaced car are removed. The cockpit view still shows its
  interior, and the menu still shows its name.

## Car textures

The **Car textures** tab shows any of the game's cars (without Blender) and lets you recolour or repaint it.

- Drag the preview to turn the car; the mouse wheel zooms. The buttons snap to front, rear, sides and top.
- Select a texture in the list to see it with the outlines of every triangle that uses it. Red is the left of
  the car and cyan the right. When both colours sit on the same spot the game mirrors one side onto the other,
  so a picture drawn there shows on both sides, reversed. The preview can mark where the texture is used.
- **Hue, saturation and brightness** recolour the selected texture. **Load picture** replaces it with your own
  (it is resized; the size menu can make it two or four times bigger). **Save texture + UV guide** writes the
  texture and the outline picture so you can paint over it in an image editor.
- **Install textures in the game** writes the changes into the car (the original file is backed up the same way
  as for car models). Use **Restore original car** on the first tab to undo it.
- **Export car as OBJ** saves the car as `.obj` with `.mtl` and PNG textures. Wheels, doors and steering wheel
  are in place.
- If [OutRun2006Tweaks](https://github.com/emoose/OutRun2006Tweaks) has pictures for the car in `textures\load`,
  the preview shows them (the Tweaks column says "yes"); a checkbox switches back to the car's own textures.
  Select a texture and use **Use as Tweaks replacement** (or right-click it) to save the picture you made
  as a file Tweaks loads, **Remove it** to delete that file, or **Open load folder**. This changes no game file.
  It needs `SceneTextureReplacement = true` in `OutRun2006Tweaks.ini`. Tweaks matches a texture by a hash of
  its contents, so replacements stop applying to a texture once you install changes to it.
- The **Variant** box (and its < > buttons) cycles the selected texture through every file it could load: the
  car's own texture, the files in `textures\load` named for it (also switched-off ones such as `.dds_o`), and the
  other pictures in the car's folder `textures\load\<car file>\`. The one Tweaks uses now is marked.
- **Model file** chooses which of the car's mesh files to look at: the player car (`obj_plcar_<car>_pmt`) and the
  rival car (`obj_rc_<car>_pmt`, shown without its simpler distance and damage copies). Each has its own textures,
  its own Tweaks folder and its own **Install** and **Restore this file**.
- **Paint** previews the car in one of the game's 16 paint colours, read from `Common\obj_pc_color_pmt.sz`.
  Every paint texture gets that colour. **Change this paint colour** picks a new colour for it and saves it
  as a Tweaks replacement for `obj_pc_color_pmt`.
- Textures marked *paint* are replaced by the colour you pick in the game, so editing them has no effect there.
- The game gives a car about 1 MB for pictures, so installing shrinks the largest textures when needed.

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

`Driver Studio.bat` runs the window directly with Python. `plugin\build_plugin.bat` makes the
plugin and needs the 32-bit Visual C++ tools. `build_exe.bat` then makes `dist\DriverStudio.exe`,
with the plugin inside, and needs [PyInstaller](https://pyinstaller.org/).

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
| `extra_slots.py`, `portrait_blender.py` | extra characters and their menu pictures |
| `or2_car.py`, `import_car.py`, `import_car_blender.py`, `car_preview_blender.py` | custom cars |
| `examples_big_head.py` | a small example edit |

The plugin is in `plugin`. `extra_characters.cpp` points a driver at the picked character's
model, `licence_menu.cpp` adds the menu pages and `licence_art.cpp` paints the pictures.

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
