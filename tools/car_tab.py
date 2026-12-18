"""The "Car textures" tab of Driver Studio: look at a car from any side, recolour its textures,
replace them with your own pictures, and export the car as an OBJ file."""

import math
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy
from PIL import Image, ImageTk

import or2_car
import or2_carmodel
import or2_carrender
import or2_cartextures
import hidden_drivers
import or2_studio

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
        exports = ttk.Frame(middle)
        exports.pack(anchor="w", pady=6)
        self.studio.button(exports, "Export car as OBJ...", self.export_obj).pack(side="left")
        self.studio.button(exports, "Install textures in the game", self.install).pack(side="left", padx=8)
        note = ("In the car select screen and in races, the game paints the textures marked 'paint' with the colour you\n"
                "choose in the game, so editing those has no effect there. Edit the other textures.")
        ttk.Label(middle, text=note, justify="left").pack(anchor="w")

        right = ttk.Frame(page)
        right.grid(row=0, column=2, sticky="n", padx=6, pady=6)
        textures = ttk.LabelFrame(right, text="Textures of this car", padding=6)
        textures.pack(fill="x")
        self.texture_list = ttk.Treeview(textures, columns=("size", "used"), height=7, selectmode="browse")
        self.texture_list.heading("#0", text="No.")
        self.texture_list.heading("size", text="Size")
        self.texture_list.heading("used", text="Used on")
        self.texture_list.column("#0", width=60)
        self.texture_list.column("size", width=70)
        self.texture_list.column("used", width=210)
        self.texture_list.pack(side="left")
        scroll = ttk.Scrollbar(textures, orient="vertical", command=self.texture_list.yview)
        scroll.pack(side="left", fill="y")
        self.texture_list.config(yscrollcommand=scroll.set)
        self.texture_list.bind("<<TreeviewSelect>>", lambda event: self.pick_texture())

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

    def load_selected_car(self):
        chosen = self.car_list.curselection()
        car = self.car_list.get(chosen[0]) if chosen else self.car
        if not car:
            return
        game_folder = self.studio.settings["game_folder"]
        try:
            self.model = or2_carmodel.load_car(
                game_folder, car, hidden_drivers.file_with_steering_wheel(game_folder, car))
        except (OSError, KeyError, ValueError) as error:
            messagebox.showerror("Driver Studio", f"Could not read {car}: {error}")
            return
        self.car, self.scene = car, or2_carrender.CarScene(self.model)
        self.original = {index: numpy.array(picture) for index, picture in self.model.textures().items()}
        self.base, self.pictures = dict(self.original), dict(self.original)
        self.adjustments = {}
        self.picked_texture = None
        painted = or2_car.read_layouts(game_folder)[car].repainted_textures
        self.texture_list.delete(*self.texture_list.get_children())
        for index, picture in self.original.items():
            used = sorted({piece.name.split(" ")[0] for piece in self.model.pieces_using(index)})
            note = ("paint; " if index in painted else "") + (", ".join(used) or "not used")
            self.texture_list.insert("", "end", iid=str(index), text=str(index),
                                     values=(f"{picture.shape[1]}x{picture.shape[0]}", note))
        self.yaw, self.pitch, self.distance = START_YAW, START_PITCH, START_DISTANCE
        self.show_uv_view()
        self.show_car()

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
        self.show_uv_view()
        self.show_car()

    def update_texture(self, index):
        hue, saturation, brightness = self.adjustments.get(index, (0, 1, 1))
        if (hue, saturation, brightness) == (0, 1, 1):
            self.pictures[index] = self.base[index]
        else:
            self.pictures[index] = or2_cartextures.adjust_colour(self.base[index], hue, saturation, brightness)
        edited = not numpy.array_equal(self.pictures[index], self.original[index])
        self.texture_list.item(str(index), text=f"{index}*" if edited else str(index))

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
        self.base[index] = self.original[index]
        self.adjustments.pop(index, None)
        self.update_texture(index)
        self.texture_list.set(str(index), "size", f"{self.original[index].shape[1]}x{self.original[index].shape[0]}")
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

    def install(self):
        edited = {index: picture for index, picture in self.pictures.items()
                  if not numpy.array_equal(picture, self.original[index])}
        if not edited:
            messagebox.showinfo("Driver Studio", "No texture has been changed.")
            return
        settings, car = dict(self.studio.settings), self.car

        def installed(sizes):
            self.studio.status.config(text=f"Installed {len(edited)} changed texture(s) in {car}.")
            self.studio.refresh_cars()
            self.load_selected_car()
            shrunk = [f"{index} ({w}x{h})" for index, (w, h) in sizes.items()
                      if (w, h) != edited[index].shape[1::-1]]
            if shrunk:
                messagebox.showinfo("Driver Studio", "To fit the game's memory for a car, these textures were "
                                                     "made smaller: " + ", ".join(shrunk) + ".")

        self.studio.run_job("Installing...", lambda: or2_studio.install_car_textures(settings, car, edited), installed)
