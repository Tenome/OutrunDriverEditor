"""The "Car textures" tab of Driver Studio: look at a car from any side, recolour its textures,
replace them with your own pictures, and export the car as an OBJ file."""

import math
import os
import tkinter as tk
import zlib
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

import numpy
from PIL import Image, ImageTk

import hidden_drivers
import or2_car
import or2_carmodel
import or2_carrender
import or2_cartextures
import or2_paint
import or2_studio
import or2_tweakstextures

PREVIEW_SIZE = (640, 400)
DRAGGING_SIZE = (320, 200)
UV_VIEW_SIZE = 384
START_YAW, START_PITCH, START_DISTANCE = math.radians(150), 0.3, 5.0
SIZE_CHOICES = {"Same size as the original": 1, "Twice as big": 2, "Four times as big": 4}
LARGEST_SIDE = 512
MARK_COLOUR = numpy.array([255, 140, 0])


class CarTextureTab:
    def __init__(self, studio, page):
        self.studio, self.page = studio, page
        self.car = None
        self.model = self.scene = None
        self.original = {}      # texture number -> RGBA array, as the car file has it
        self.start = {}         # what the preview starts from: original, or the Tweaks replacement
        self.names = {}         # texture number -> or2_tweakstextures.TextureName
        self.replacement_files = {}     # texture number -> the Tweaks file replacing it
        self.touched = set()    # textures changed with the sliders or a loaded picture
        self.chosen_variant = {}        # texture number -> the file picked in the Variant box
        self.mesh_files = []    # (label, path) of the mesh files that belong to the selected car
        self.mesh_file = None
        self.paint_colours = []
        self.paint_indices = set()      # textures of the shown file that the game paints in the chosen colour
        self.variants = []      # the files offered for the selected texture; None is the car's own texture
        self.base = {}          # the same after a custom picture was loaded
        self.pictures = {}      # what is shown: base with the colour sliders applied
        self.adjustments = {}   # texture number -> (hue, saturation, brightness)
        self.picked_texture = None
        self.yaw, self.pitch, self.distance = START_YAW, START_PITCH, START_DISTANCE
        self.drag_from = None
        self.shown_images = {}
        self.build()

    # Layout

    def build(self):
        page = self.page
        left = ttk.LabelFrame(page, text="Car", padding=6)
        left.grid(row=0, column=0, sticky="ns", padx=6, pady=6)
        self.car_list = tk.Listbox(left, width=14, height=24, exportselection=False)
        self.car_list.pack(fill="y", expand=True)
        self.car_list.bind("<<ListboxSelect>>", lambda event: self.load_selected_car())
        self.studio.button(left, "Reload from game", self.load_selected_car).pack(fill="x", pady=(6, 0))

        middle = ttk.Frame(page)
        middle.grid(row=0, column=1, sticky="n", pady=6)
        file_row = ttk.Frame(middle)
        file_row.pack(anchor="w", pady=(0, 4))
        ttk.Label(file_row, text="Model file:").pack(side="left")
        self.file_box = ttk.Combobox(file_row, state="readonly", width=44)
        self.file_box.pack(side="left", padx=4)
        self.file_box.bind("<<ComboboxSelected>>", lambda event: self.load_selected_car(keep_file=True))
        ttk.Label(file_row, text="Paint:").pack(side="left", padx=(8, 0))
        self.paint_box = ttk.Combobox(file_row, state="readonly", width=22)
        self.paint_box.pack(side="left", padx=4)
        self.paint_box.bind("<<ComboboxSelected>>", lambda event: self.change_paint())
        self.car_view = tk.Label(middle, background="#474747")
        self.put_image(self.car_view, Image.new("RGB", PREVIEW_SIZE, "#474747"))
        self.car_view.pack()
        self.car_view.bind("<ButtonPress-1>", self.start_drag)
        self.car_view.bind("<B1-Motion>", self.drag)
        self.car_view.bind("<ButtonRelease-1>", self.end_drag)
        self.car_view.bind("<MouseWheel>", self.zoom)
        ttk.Label(middle, text="Drag to turn the car, use the mouse wheel to zoom. The game draws front faces only.").pack(
            anchor="w")
        views = ttk.Frame(middle)
        views.pack(anchor="w", pady=4)
        for label, yaw, pitch in [("Front", 180, 0.1), ("Rear", 0, 0.1), ("Left", 270, 0.1), ("Right", 90, 0.1),
                                  ("Top", 180, 1.5), ("Front 3/4", 150, 0.3), ("Rear 3/4", 30, 0.3)]:
            ttk.Button(views, text=label, width=9,
                       command=lambda y=yaw, p=pitch: self.set_view(math.radians(y), p)).pack(side="left", padx=1)
        self.mark_texture = tk.BooleanVar(value=True)
        ttk.Checkbutton(middle, text="Mark where the selected texture is used (orange)", variable=self.mark_texture,
                        command=self.show_car).pack(anchor="w")
        self.show_tweaks = tk.BooleanVar(value=True)
        ttk.Checkbutton(middle, text="Show the textures OutRun2006Tweaks loads instead (textures\\load)",
                        variable=self.show_tweaks, command=self.toggle_tweaks_textures).pack(anchor="w")
        exports = ttk.Frame(middle)
        exports.pack(anchor="w", pady=6)
        self.studio.button(exports, "Export car as OBJ...", self.export_obj).pack(side="left")
        self.studio.button(exports, "Install textures in the game", self.install).pack(side="left", padx=8)
        self.studio.button(exports, "Restore this file", self.restore_file).pack(side="left")
        self.studio.button(exports, "Change this paint colour...", self.change_paint_colour).pack(side="left", padx=8)
        note = ("In the car select screen and in races, the game paints the textures marked 'paint' with the colour you\n"
                "choose in the game, so editing those has no effect there. Edit the other textures.")
        ttk.Label(middle, text=note, justify="left").pack(anchor="w")

        right = ttk.Frame(page)
        right.grid(row=0, column=2, sticky="n", padx=6, pady=6)
        textures = ttk.LabelFrame(right, text="Textures of this car", padding=6)
        textures.pack(fill="x")
        self.texture_list = ttk.Treeview(textures, columns=("size", "tweaks", "used"), height=7, selectmode="browse")
        self.texture_list.heading("#0", text="No.")
        self.texture_list.heading("size", text="Size")
        self.texture_list.heading("tweaks", text="Tweaks")
        self.texture_list.heading("used", text="Used on")
        self.texture_list.column("#0", width=60)
        self.texture_list.column("size", width=70)
        self.texture_list.column("tweaks", width=55)
        self.texture_list.column("used", width=160)
        self.texture_list.pack(side="left")
        scroll = ttk.Scrollbar(textures, orient="vertical", command=self.texture_list.yview)
        scroll.pack(side="left", fill="y")
        self.texture_list.config(yscrollcommand=scroll.set)
        self.texture_list.bind("<<TreeviewSelect>>", lambda event: self.pick_texture())
        self.texture_list.bind("<Button-3>", self.open_texture_menu)
        self.texture_menu = tk.Menu(self.page, tearoff=False)
        self.texture_menu.add_command(label="Load picture...", command=self.load_picture)
        self.texture_menu.add_command(label="Use as Tweaks replacement", command=self.save_replacement)
        self.texture_menu.add_command(label="Remove Tweaks replacement", command=self.remove_replacement)
        self.texture_menu.add_command(label="Save texture + UV guide...", command=self.export_guide)
        self.texture_menu.add_command(label="Reset texture", command=self.reset_texture)

        self.uv_view = tk.Label(right, background="#474747")
        self.put_image(self.uv_view, Image.new("RGB", (UV_VIEW_SIZE, UV_VIEW_SIZE), "#474747"))
        self.uv_view.pack(pady=4)
        ttk.Label(right, text="Triangle outlines: red = left side of the car, cyan = right side,\n"
                              "yellow = middle. Both colours on one spot means the side is mirrored.",
                  justify="left").pack(anchor="w")

        tools = ttk.LabelFrame(right, text="Change the selected texture", padding=6)
        tools.pack(fill="x", pady=4)
        self.sliders = {}
        for row, (name, label, low, high, step, value) in enumerate([
                ("hue", "Hue (degrees)", -180, 180, 5, 0),
                ("saturation", "Saturation", 0, 2, 0.05, 1),
                ("brightness", "Brightness", 0, 2, 0.05, 1)]):
            ttk.Label(tools, text=label).grid(row=row, column=0, sticky="e")
            slider = tk.Scale(tools, from_=low, to=high, resolution=step, orient="horizontal", length=260)
            slider.set(value)
            slider.grid(row=row, column=1, sticky="w")
            for event in ("<ButtonRelease-1>", "<KeyRelease>"):
                slider.bind(event, lambda e: self.change_colour())
            self.sliders[name] = slider
        buttons = ttk.Frame(tools)
        buttons.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.studio.button(buttons, "Load picture...", self.load_picture).pack(side="left")
        self.studio.button(buttons, "Save texture + UV guide...", self.export_guide).pack(side="left", padx=4)
        self.studio.button(buttons, "Reset texture", self.reset_texture).pack(side="left")
        variant_row = ttk.Frame(tools)
        variant_row.grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(variant_row, text="Variant:").pack(side="left")
        ttk.Button(variant_row, text="<", width=3, command=lambda: self.step_variant(-1)).pack(side="left", padx=2)
        self.variant_box = ttk.Combobox(variant_row, state="readonly", width=38)
        self.variant_box.pack(side="left")
        self.variant_box.bind("<<ComboboxSelected>>", lambda event: self.choose_variant(self.variant_box.current()))
        ttk.Button(variant_row, text=">", width=3, command=lambda: self.step_variant(1)).pack(side="left", padx=2)
        tweaks = ttk.Frame(tools)
        tweaks.grid(row=6, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.studio.button(tweaks, "Use as Tweaks replacement", self.save_replacement).pack(side="left")
        self.studio.button(tweaks, "Remove it", self.remove_replacement).pack(side="left", padx=4)
        self.studio.button(tweaks, "Open load folder", self.open_load_folder).pack(side="left")
        size_row = ttk.Frame(tools)
        size_row.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(size_row, text="Loaded pictures are made:").pack(side="left")
        self.size_choice = ttk.Combobox(size_row, values=list(SIZE_CHOICES), state="readonly", width=24)
        self.size_choice.set(next(iter(SIZE_CHOICES)))
        self.size_choice.pack(side="left", padx=4)

    # Loading a car

    def refresh_car_list(self):
        game_folder = self.studio.settings["game_folder"]
        try:
            names = sorted(or2_car.read_layouts(game_folder))
        except (OSError, KeyError, ValueError):
            names = []
        if names != list(self.car_list.get(0, "end")):
            self.car_list.delete(0, "end")
            for name in names:
                self.car_list.insert("end", name)

    def load_selected_car(self, keep_file=False):
        chosen = self.car_list.curselection()
        car = self.car_list.get(chosen[0]) if chosen else self.car
        if not car:
            return
        game_folder = self.studio.settings["game_folder"]
        previous = self.file_box.current() if keep_file and car == self.car else 0
        self.mesh_files = or2_carmodel.mesh_files_of_car(game_folder, car)
        self.file_box.config(values=[f"{label}: {path.name}" for label, path in self.mesh_files])
        self.file_box.current(previous if previous < len(self.mesh_files) else 0)
        self.mesh_file = self.mesh_files[self.file_box.current()][1]
        is_player_car = self.mesh_file == or2_car.mesh_path(game_folder, car)
        try:
            if is_player_car:
                self.model = or2_carmodel.load_car(game_folder, car,
                                                   hidden_drivers.file_with_steering_wheel(game_folder, car))
            else:
                self.model = or2_carmodel.load_rival_car(game_folder, car)
        except (OSError, KeyError, ValueError) as error:
            messagebox.showerror("Driver Studio", f"Could not read {car}: {error}")
            return
        self.car, self.scene = car, or2_carrender.CarScene(self.model)
        self.original = {index: numpy.array(picture) for index, picture in self.model.textures().items()}
        mesh_stem = self.mesh_file.stem
        self.read_paint_colours()
        self.names = {index: or2_tweakstextures.TextureName(game_folder, mesh_stem, index, bytes(dds))
                      for index, dds in enumerate(self.model.package.textures())}
        self.find_replacements()
        self.adjustments = {}
        self.touched = set()
        self.chosen_variant = {}
        painted = self.find_paint_textures(is_player_car)
        self.use_starting_pictures()
        self.picked_texture = None
        self.texture_list.delete(*self.texture_list.get_children())
        for index, picture in self.original.items():
            used = sorted({piece.name.split(" ")[0] for piece in self.model.pieces_using(index)})
            note = ("paint; " if index in painted else "") + (", ".join(used) or "not used")
            self.texture_list.insert("", "end", iid=str(index), text=str(index),
                                     values=(f"{picture.shape[1]}x{picture.shape[0]}", "", note))
            self.show_texture_row(index)
        self.yaw, self.pitch, self.distance = START_YAW, START_PITCH, START_DISTANCE
        self.show_uv_view()
        self.show_car()

    # The game's paint colours

    def read_paint_colours(self):
        try:
            self.paint_colours = or2_paint.read_paint_colours(self.studio.settings["game_folder"])
        except (OSError, ValueError, zlib.error):
            self.paint_colours = []
        chosen = self.paint_box.current()
        self.paint_box.config(values=["As in the file"] + [colour.label() for colour in self.paint_colours])
        self.paint_box.current(chosen if 0 <= chosen <= len(self.paint_colours) else 0)

    def find_paint_textures(self, is_player_car):
        """The textures the game paints: for the player car the list in the game's program, and for any file
        the textures that are one of the paint colours."""
        colour_names = {colour.hash_name for colour in self.paint_colours}
        self.paint_indices = {index for index, name in self.names.items() if name.file_name in colour_names}
        if is_player_car:
            self.paint_indices |= or2_car.read_layouts(self.studio.settings["game_folder"])[self.car].repainted_textures
        return self.paint_indices

    def chosen_paint_colour(self):
        position = self.paint_box.current()
        return self.paint_colours[position - 1] if position > 0 else None

    def change_paint(self):
        if not self.scene:
            return
        self.use_starting_pictures()
        for index in self.original:
            self.show_texture_row(index)
        self.show_uv_view()
        self.show_car()

    def change_paint_colour(self):
        colour = self.chosen_paint_colour()
        if colour is None:
            messagebox.showinfo("Driver Studio", "Choose one of the paint colours in the Paint box first.")
            return
        current = "#%02x%02x%02x" % tuple(int(value) for value in colour.picture[4, 4][:3])
        (red, green, blue), _ = colorchooser.askcolor(current, parent=self.page, title=colour.label()) or (None, None)
        if red is None:
            return
        alpha = int(colour.picture[4, 4][3])
        or2_tweakstextures.save_replacement(colour.name, or2_paint.flat_picture(int(red), int(green), int(blue), alpha))
        self.studio.status.config(text=f"Saved {colour.name.own_file().relative_to(self.studio.settings['game_folder'])}"
                                       f" for paint colour {colour.number}.")
        self.read_paint_colours()
        self.change_paint()

    # Pictures that OutRun2006Tweaks loads in place of the car's textures

    def find_replacements(self):
        self.replacement_files = {}
        for index, name in self.names.items():
            path = name.existing_file()
            if path:
                self.replacement_files[index] = path

    def use_starting_pictures(self):
        """Sets what the preview starts from and shows: the replacements, if wanted, over the car's own textures."""
        self.start = dict(self.original)
        if self.show_tweaks.get():
            for index in self.names:
                path = self.chosen_variant.get(index, self.replacement_files.get(index))
                if path:
                    try:
                        self.start[index] = or2_tweakstextures.read_picture(path)
                    except OSError:
                        pass      # an unreadable file: show the car's own texture
        colour = self.chosen_paint_colour()
        if colour is not None:
            opaque = colour.picture.copy()
            opaque[..., 3] = 255      # some colours are see-through in the file; the preview shows the colour
            for index in self.paint_indices:
                self.start[index] = opaque
        for index, picture in self.start.items():
            if index not in self.touched:
                self.base[index] = self.pictures[index] = picture

    def show_texture_row(self, index):
        picture = self.pictures.get(index, self.original[index])
        size = f"{picture.shape[1]}x{picture.shape[0]}"
        edited = index in self.pictures and not numpy.array_equal(picture, self.start[index])
        self.texture_list.item(str(index), text=f"{index}*" if edited else str(index))
        self.texture_list.set(str(index), "size", size)
        shown = index in self.replacement_files and self.show_tweaks.get()
        self.texture_list.set(str(index), "tweaks", "yes" if shown else "")

    def list_variants(self):
        """Fills the Variant box for the selected texture with every file the car could load for it."""
        index = self.picked_texture
        self.variants = [None] + (self.names[index].variant_files() if index is not None else [])
        load_folder = or2_tweakstextures.load_folder(self.studio.settings["game_folder"])
        live = self.replacement_files.get(index)
        labels = []
        for path in self.variants:
            if path is None:
                labels.append("The car's own texture")
            else:
                label = path.name if path.parent != load_folder else f"load\\{path.name}"
                labels.append(label + ("   (Tweaks loads this)" if path == live else ""))
        self.variant_box.config(values=labels)
        chosen = self.chosen_variant.get(index, live) if self.show_tweaks.get() else None
        self.variant_box.current(self.variants.index(chosen) if chosen in self.variants else 0)

    def choose_variant(self, position):
        index = self.picked_texture
        if index is None or position < 0:
            return
        path = self.variants[position]
        if path is None:
            self.chosen_variant[index] = None
        else:
            self.chosen_variant[index] = path
            self.show_tweaks.set(True)
        self.touched.discard(index)
        self.adjustments.pop(index, None)
        self.apply_variant(index)

    def apply_variant(self, index):
        """Shows the chosen file in place of the texture."""
        path = self.chosen_variant.get(index)
        try:
            picture = or2_tweakstextures.read_picture(path) if path else self.original[index]
            if max(picture.shape[:2]) > LARGEST_SIDE:     # a photo: bring it down to the texture's own size
                picture = or2_tweakstextures.read_picture(path, self.original[index].shape[1::-1])
        except OSError as error:
            messagebox.showerror("Driver Studio", f"Could not read {path.name}: {error}")
            return
        self.start[index] = self.base[index] = self.pictures[index] = picture
        self.show_texture_row(index)
        self.pick_texture()

    def step_variant(self, step):
        if self.picked_texture is None or len(self.variants) < 2:
            return
        position = (self.variant_box.current() + step) % len(self.variants)
        self.variant_box.current(position)
        self.choose_variant(position)

    def toggle_tweaks_textures(self):
        if not self.scene:
            return
        self.use_starting_pictures()
        for index in self.original:
            self.show_texture_row(index)
        self.show_uv_view()
        self.show_car()

    def open_texture_menu(self, event):
        row = self.texture_list.identify_row(event.y)
        if row:
            self.texture_list.selection_set(row)
            self.texture_menu.tk_popup(event.x_root, event.y_root)

    def save_replacement(self):
        if self.picked_texture is None:
            messagebox.showinfo("Driver Studio", "Select a texture first.")
            return
        index = self.picked_texture
        name = self.names[index]
        old = name.existing_file()
        if old and old != name.own_file() and not messagebox.askyesno(
                "Driver Studio", f"Tweaks already loads {old.name} for this texture, and it comes first. "
                                 "Make the new one anyway? (Remove the other file to see the new one in the game.)"):
            return
        or2_tweakstextures.save_replacement(name, self.pictures[index])
        self.find_replacements()
        self.start[index] = self.base[index] = self.pictures[index]
        self.adjustments.pop(index, None)
        self.touched.discard(index)
        self.show_texture_row(index)
        note = "" if or2_tweakstextures.replacement_is_enabled(self.studio.settings["game_folder"]) else \
            " SceneTextureReplacement is off in OutRun2006Tweaks.ini, so turn it on."
        self.studio.status.config(text=f"Saved {name.own_file().relative_to(self.studio.settings['game_folder'])}.{note}")

    def remove_replacement(self):
        if self.picked_texture is None:
            return
        index = self.picked_texture
        gone = or2_tweakstextures.remove_replacement(self.names[index])
        self.find_replacements()
        self.use_starting_pictures()
        for number in self.original:
            self.show_texture_row(number)
        self.show_uv_view()
        self.show_car()
        if not gone:
            messagebox.showinfo("Driver Studio", f"{self.names[index].existing_file()} is not one of this program's "
                                                 "files, so it was left. Delete it yourself to remove it.")

    def open_load_folder(self):
        folder = or2_tweakstextures.load_folder(self.studio.settings["game_folder"])
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    # Showing things

    def put_image(self, label, image):
        photo = ImageTk.PhotoImage(image)
        self.shown_images[label] = photo     # keeps it alive
        label.config(image=photo, text="")

    def show_car(self, size=PREVIEW_SIZE):
        if not self.scene:
            return
        pictures = self.pictures
        if self.mark_texture.get() and self.picked_texture is not None:
            marked = self.pictures[self.picked_texture].copy()
            marked[..., :3] = (marked[..., :3] * 0.4 + MARK_COLOUR * 0.6).astype(numpy.uint8)
            pictures = {**self.pictures, self.picked_texture: marked}
        image = or2_carrender.render(self.scene, pictures, self.yaw, self.pitch, self.distance, size)
        if size != PREVIEW_SIZE:
            image = image.resize(PREVIEW_SIZE, Image.NEAREST)
        self.put_image(self.car_view, image)

    def show_uv_view(self):
        if self.picked_texture is None:
            self.put_image(self.uv_view, Image.new("RGB", (UV_VIEW_SIZE, UV_VIEW_SIZE), "#474747"))
            return
        picture = Image.fromarray(self.pictures[self.picked_texture])
        self.put_image(self.uv_view, or2_carmodel.uv_overlay(self.model, self.picked_texture, picture, UV_VIEW_SIZE))

    def set_view(self, yaw, pitch):
        self.yaw, self.pitch = yaw, pitch
        self.show_car()

    def start_drag(self, event):
        self.drag_from = (event.x, event.y)

    def drag(self, event):
        if not self.drag_from or not self.scene:
            return
        self.yaw -= (event.x - self.drag_from[0]) * 0.01
        self.pitch = min(max(self.pitch + (event.y - self.drag_from[1]) * 0.01, -0.2), 1.5)
        self.drag_from = (event.x, event.y)
        self.show_car(DRAGGING_SIZE)

    def end_drag(self, event):
        self.drag_from = None
        self.show_car()

    def zoom(self, event):
        self.distance = min(max(self.distance * (0.9 if event.delta > 0 else 1.1), 2.5), 12)
        self.show_car()

    # Editing textures

    def pick_texture(self):
        chosen = self.texture_list.selection()
        self.picked_texture = int(chosen[0]) if chosen else None
        hue, saturation, brightness = self.adjustments.get(self.picked_texture, (0, 1, 1))
        for slider, value in zip(self.sliders.values(), (hue, saturation, brightness)):
            slider.set(value)
        self.list_variants()
        self.show_uv_view()
        self.show_car()

    def update_texture(self, index):
        hue, saturation, brightness = self.adjustments.get(index, (0, 1, 1))
        if (hue, saturation, brightness) == (0, 1, 1):
            self.pictures[index] = self.base[index]
        else:
            self.pictures[index] = or2_cartextures.adjust_colour(self.base[index], hue, saturation, brightness)
        self.touched.add(index)
        self.show_texture_row(index)

    def change_colour(self):
        if self.picked_texture is None:
            return
        self.adjustments[self.picked_texture] = tuple(slider.get() for slider in self.sliders.values())
        self.update_texture(self.picked_texture)
        self.show_uv_view()
        self.show_car()

    def load_picture(self):
        if self.picked_texture is None:
            messagebox.showinfo("Driver Studio", "Select a texture first.")
            return
        path = filedialog.askopenfilename(parent=self.page, title="Picture for this texture",
                                          filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp *.tga *.dds"),
                                                     ("All files", "*.*")])
        if not path:
            return
        original = self.original[self.picked_texture]
        factor = SIZE_CHOICES[self.size_choice.get()]
        size = tuple(min(side * factor, LARGEST_SIDE) for side in original.shape[1::-1])
        try:
            self.base[self.picked_texture] = or2_cartextures.load_custom_picture(path, size)
        except or2_cartextures.TextureError as error:
            messagebox.showerror("Driver Studio", str(error))
            return
        self.adjustments.pop(self.picked_texture, None)
        self.pick_texture()
        self.update_texture(self.picked_texture)
        self.texture_list.set(str(self.picked_texture), "size",
                              f"{size[0]}x{size[1]}")
        self.show_uv_view()
        self.show_car()

    def reset_texture(self):
        if self.picked_texture is None:
            return
        index = self.picked_texture
        self.base[index] = self.pictures[index] = self.start[index]
        self.adjustments.pop(index, None)
        self.touched.discard(index)
        self.show_texture_row(index)
        self.pick_texture()

    def export_guide(self):
        if self.picked_texture is None:
            messagebox.showinfo("Driver Studio", "Select a texture first.")
            return
        folder = filedialog.askdirectory(parent=self.page, title="Where to save the texture and its UV guide")
        if not folder:
            return
        index = self.picked_texture
        base = Path(folder) / f"{self.car}_texture_{index}"
        Image.fromarray(self.pictures[index]).save(f"{base}.png")
        or2_carmodel.uv_overlay(self.model, index, Image.fromarray(self.pictures[index]), 1024).save(
            f"{base}_uv_guide.png")
        self.studio.status.config(text=f"Saved {base.name}.png and {base.name}_uv_guide.png in {folder}.")

    # Exporting and installing

    def export_obj(self):
        if not self.model:
            messagebox.showinfo("Driver Studio", "Select a car first.")
            return
        folder = filedialog.askdirectory(parent=self.page, title="Folder to export the car into")
        if not folder:
            return
        path = or2_carmodel.export_obj(self.model, Path(folder) / self.car)
        self.studio.status.config(text=f"Exported {path}.")

    def restore_file(self):
        if not self.mesh_file:
            return
        try:
            or2_studio.restore_car_file(self.studio.settings, self.car, self.mesh_file)
        except (or2_studio.StudioError, OSError) as error:
            messagebox.showerror("Driver Studio", str(error))
            return
        self.studio.status.config(text=f"{self.mesh_file.name} restored.")
        self.studio.refresh_cars()
        self.load_selected_car(keep_file=True)

    def install(self):
        edited = {index: self.pictures[index] for index in sorted(self.touched)}
        if not edited:
            messagebox.showinfo("Driver Studio", "No texture has been changed.")
            return
        settings, car, mesh_file = dict(self.studio.settings), self.car, self.mesh_file

        def installed(sizes):
            self.studio.status.config(text=f"Installed {len(edited)} changed texture(s) in {car}.")
            self.studio.refresh_cars()
            self.load_selected_car(keep_file=True)
            shrunk = [f"{index} ({w}x{h})" for index, (w, h) in sizes.items()
                      if (w, h) != edited[index].shape[1::-1]]
            if shrunk:
                messagebox.showinfo("Driver Studio", "To fit the game's memory for a car, these textures were "
                                                     "made smaller: " + ", ".join(shrunk) + ".")

        self.studio.run_job("Installing...", lambda: or2_studio.install_car_textures(settings, car, edited, mesh_file), installed)
