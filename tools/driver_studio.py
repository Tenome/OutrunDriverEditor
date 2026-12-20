"""Driver Studio: a window for putting your own models on OutRun 2006's drivers."""

import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

sys.path.insert(0, str(Path(__file__).parent))
import car_tab
import extra_slots
import or2_studio

# setting name, label, lowest, highest, step, value when nothing is chosen
SLIDERS = [
    ("turn", "Turn (degrees)", -180, 180, 5, 0),
    ("size", "Size", 0.6, 1.5, 0.01, 1),
    ("forward", "Move forward", -0.4, 0.4, 0.01, 0),
    ("up", "Move up", -0.4, 0.4, 0.01, 0),
    ("arms_raise", "Raise arms (A-pose fix)", -30, 90, 1, 0),
    ("thigh", "Swing legs forward", -30, 100, 1, 40),
    ("leg_length", "Leg length", 0.4, 1.3, 0.01, 1),
]
PREVIEW_HINT = "Add a model, then select it and a driver to see how it lines up."


class DriverStudio:
    def __init__(self, root):
        self.root = root
        self.settings = or2_studio.load_settings()
        self.characters = []
        self.busy = False
        self.preview_wanted = False
        self.preview_timer = None
        self.messages = queue.Queue()
        self.action_buttons = []

        root.title("OutRun 2006 Driver Studio")
        root.resizable(False, False)
        self.build_path_rows()
        tabs = ttk.Notebook(root)
        tabs.grid(row=1, column=0, columnspan=3, sticky="nsew")
        self.drivers_page = ttk.Frame(tabs)
        tabs.add(self.drivers_page, text="Drivers and cars")
        cars_page = ttk.Frame(tabs)
        tabs.add(cars_page, text="Car textures")
        self.car_textures = car_tab.CarTextureTab(self, cars_page)
        tabs.bind("<<NotebookTabChanged>>", lambda event: self.car_textures.refresh_car_list())
        self.build_library()
        self.build_preview_and_sliders()
        self.build_slots()
        self.build_extras()
        self.build_cars()
        self.status = ttk.Label(root, text="Ready.", padding=6)
        self.status.grid(row=2, column=0, columnspan=2, sticky="w")
        self.progress = ttk.Progressbar(root, mode="indeterminate", length=200)
        self.progress.grid(row=2, column=2, sticky="e", padx=6)
        self.progress.grid_remove()     # only shown while a job runs

        self.refresh_library()
        self.refresh_slots()
        self.refresh_extras()
        self.refresh_cars()
        self.slot_list.selection_set(or2_studio.SLOTS[0].driver)
        self.poll_messages()

    def button(self, parent, text, command):
        button = ttk.Button(parent, text=text, command=command)
        self.action_buttons.append(button)
        return button

    def build_path_rows(self):
        frame = ttk.Frame(self.root, padding=6)
        frame.grid(row=0, column=0, columnspan=3, sticky="ew")
        frame.columnconfigure(1, weight=1)
        self.paths = {}
        for row, (key, label, browse) in enumerate([
                ("game_folder", "Game folder", filedialog.askdirectory),
                ("blender", "Blender program", filedialog.askopenfilename)]):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w")
            self.paths[key] = tk.StringVar(value=self.settings[key])
            entry = ttk.Entry(frame, textvariable=self.paths[key])
            entry.grid(row=row, column=1, sticky="ew", padx=6, pady=1)
            entry.bind("<FocusOut>", lambda event: self.apply_paths())
            entry.bind("<Return>", lambda event: self.apply_paths())
            self.button(frame, "Browse...", lambda k=key, b=browse: self.choose_path(k, b)).grid(row=row, column=2)

    def build_library(self):
        frame = ttk.LabelFrame(self.drivers_page, text="Your models", padding=6)
        frame.grid(row=0, column=0, sticky="ns", padx=6)
        self.library_list = tk.Listbox(frame, width=26, height=22, exportselection=False)
        self.library_list.pack(fill="y", expand=True)
        self.library_list.bind("<<ListboxSelect>>", lambda event: self.select_character())
        self.button(frame, "Add model...", self.add_model).pack(fill="x", pady=(6, 0))
        self.button(frame, "Pose in Blender", self.pose_in_blender).pack(fill="x", pady=2)
        self.button(frame, "Remove from library", self.remove_model).pack(fill="x")

    def build_preview_and_sliders(self):
        frame = ttk.LabelFrame(self.drivers_page, text="Line-up: front and side (original driver in orange)", padding=6)
        frame.grid(row=0, column=1, sticky="n")
        holder = tk.Frame(frame, width=884, height=440, background="#474747")
        holder.grid(row=0, column=0, columnspan=4)
        holder.pack_propagate(False)
        self.preview = tk.Label(holder, text=PREVIEW_HINT, background="#474747", foreground="white")
        self.preview.pack(expand=True)

        self.sliders = {}
        for number, (name, label, low, high, step, value) in enumerate(SLIDERS):
            row, column = divmod(number, 2)
            ttk.Label(frame, text=label).grid(row=row + 1, column=column * 2, sticky="e", padx=6)
            slider = tk.Scale(frame, from_=low, to=high, resolution=step, orient="horizontal", length=280)
            slider.set(value)
            slider.grid(row=row + 1, column=column * 2 + 1, sticky="w")
            for event in ("<ButtonRelease-1>", "<KeyRelease>"):
                slider.bind(event, lambda e, n=name: self.change_setting(n))
            self.sliders[name] = slider
        self.button(frame, "Reset to automatic", self.reset_lineup).grid(row=4, column=3, sticky="w")

    def build_slots(self):
        self.right_column = ttk.Frame(self.drivers_page)
        self.right_column.grid(row=0, column=2, sticky="ns", padx=6)
        frame = ttk.LabelFrame(self.right_column, text="Drivers in the game", padding=6)
        frame.pack(fill="x")
        self.slot_list = ttk.Treeview(frame, columns=("model",), height=6, selectmode="browse")
        self.slot_list.heading("#0", text="Driver")
        self.slot_list.heading("model", text="Now wearing")
        self.slot_list.column("#0", width=130)
        self.slot_list.column("model", width=150)
        for slot in or2_studio.SLOTS:
            self.slot_list.insert("", "end", iid=slot.driver, text=slot.label)
        self.slot_list.pack()
        self.slot_list.bind("<<TreeviewSelect>>", lambda event: self.request_preview())
        self.button(frame, "Install model on this driver", self.install).pack(fill="x", pady=(10, 2))
        self.button(frame, "Restore original driver", self.restore).pack(fill="x", pady=2)
        self.button(frame, "Restore all drivers", self.restore_all).pack(fill="x", pady=2)

    def build_extras(self):
        frame = ttk.LabelFrame(self.right_column, text="Extra characters", padding=6)
        frame.pack(fill="x", pady=(6, 0))
        self.extra_list = tk.Listbox(frame, width=44, height=5, exportselection=False)
        self.extra_list.pack(fill="x")
        self.button(frame, "Add model as a new character...", self.add_extra).pack(fill="x", pady=(6, 2))
        self.button(frame, "Remove character", self.remove_extra).pack(fill="x", pady=2)
        note = ("A new character borrows the body of the driver selected\n"
                "above. In the game's driver menu, press down on the\n"
                "bottom row to reach the new characters.")
        ttk.Label(frame, text=note, justify="left").pack(anchor="w", pady=(6, 0))

    def build_cars(self):
        frame = ttk.LabelFrame(self.right_column, text="Cars in the game", padding=6)
        frame.pack(fill="x", pady=(6, 0))
        self.car_list = ttk.Treeview(frame, columns=("model", "driver"), height=5, selectmode="browse")
        self.car_list.heading("#0", text="Car")
        self.car_list.heading("model", text="Now")
        self.car_list.heading("driver", text="Driver")
        self.car_list.column("#0", width=90)
        self.car_list.column("model", width=110)
        self.car_list.column("driver", width=70)
        self.car_list.pack(fill="x")
        self.button(frame, "Replace car with a model (obj, fbx, glb, blend)...", self.replace_car).pack(
            fill="x", pady=(6, 2))
        self.button(frame, "Restore original car", self.restore_car).pack(fill="x", pady=2)
        self.button(frame, "Show or hide the driver in this car", self.toggle_driver).pack(fill="x", pady=2)
        self.tweaks_pictures = tk.BooleanVar(value=bool(self.settings.get("tweaks_car_textures")))
        ttk.Checkbutton(frame, text="Let OutRun2006Tweaks load the full-size pictures\n(the car file keeps tiny ones, so it can hold more detail)",
                        variable=self.tweaks_pictures, command=self.change_tweaks_pictures).pack(anchor="w", pady=(4, 0))
        note = ("The model takes the looks of the selected car; its\n"
                "handling stay. Wheels, if it has them, must be parts\n"
                "named tire, tyre or wheel; otherwise the car has\n"
                "no visible wheels.")
        ttk.Label(frame, text=note, justify="left").pack(anchor="w", pady=(6, 0))

    # Selections

    def selected_character(self):
        chosen = self.library_list.curselection()
        return self.characters[chosen[0]] if chosen else None

    def selected_slot(self):
        chosen = self.slot_list.selection()
        return next((s for s in or2_studio.SLOTS if chosen and s.driver == chosen[0]), None)

    def refresh_library(self, select=None):
        self.characters = or2_studio.characters()
        self.library_list.delete(0, "end")
        for number, character in enumerate(self.characters):
            self.library_list.insert("end", character.name)
            if character.name == select:
                self.library_list.selection_set(number)

    def refresh_slots(self):
        for slot in or2_studio.SLOTS:
            self.slot_list.set(slot.driver, "model", or2_studio.slot_status(self.settings, slot))

    def select_character(self):
        self.show_lineup(self.selected_character().lineup() if self.selected_character() else {})
        self.request_preview()

    def show_lineup(self, values):
        for name, _, _, _, _, default in SLIDERS:
            value = values.get(name)
            self.sliders[name].set(default if value is None else value)

    # Settings

    def choose_path(self, key, browse):
        chosen = browse()
        if chosen:
            self.paths[key].set(str(Path(chosen)))
            self.apply_paths()

    def apply_paths(self):
        changed = {key: variable.get() for key, variable in self.paths.items()}
        if changed != {key: self.settings[key] for key in changed}:
            self.settings.update(changed)
            or2_studio.save_settings(self.settings)
            self.refresh_slots()
            self.refresh_extras()
            self.refresh_cars()

    def change_setting(self, name):
        character = self.selected_character()
        if not character:
            return
        values = character.lineup()
        value = self.sliders[name].get()
        if values.get(name) != value:
            values[name] = value
            character.save_lineup(values)
            self.request_preview()

    def reset_lineup(self):
        character = self.selected_character()
        if character:
            character.save_lineup({})
            self.show_lineup({})
            self.request_preview()

    # Background jobs: Blender takes a few seconds, so the window must not wait for it

    def run_job(self, description, work, done=lambda result: None):
        if self.busy:
            return
        self.busy = True
        self.status.config(text=description)
        self.progress.grid()
        self.progress.start(12)
        for button in self.action_buttons:
            button.state(["disabled"])

        def run():
            try:
                self.messages.put(("done", done, work()))
            except Exception as error:
                self.messages.put(("failed", None, error))

        threading.Thread(target=run, daemon=True).start()

    def report(self, message):
        self.messages.put(("progress", None, message))

    def poll_messages(self):
        while not self.messages.empty():
            kind, done, value = self.messages.get()
            if kind == "progress":
                self.status.config(text=value)
                continue
            self.busy = False
            self.progress.stop()
            self.progress.grid_remove()
            for button in self.action_buttons:
                button.state(["!disabled"])
            if kind == "failed":
                self.status.config(text=f"Failed: {value}")
                messagebox.showerror("Driver Studio", str(value))
            else:
                self.status.config(text="Ready.")
                done(value)
            if self.preview_wanted:
                self.request_preview()
        self.root.after(100, self.poll_messages)

    def request_preview(self):
        """Waits a moment so that several quick changes make one picture."""
        if self.preview_timer:
            self.root.after_cancel(self.preview_timer)
        self.preview_timer = self.root.after(400, self.update_preview)

    def update_preview(self):
        self.preview_timer = None
        character, slot = self.selected_character(), self.selected_slot()
        self.preview_wanted = self.busy
        if self.busy or not (character and slot):
            return
        settings = dict(self.settings)
        self.run_job("Drawing the line-up...",
                     lambda: or2_studio.render_preview(settings, character, slot),
                     lambda used: self.show_preview(character, used))

    def show_preview(self, character, used):
        selected = self.selected_character()
        if not selected or selected.name != character.name:
            return
        self.picture = tk.PhotoImage(file=str(character.preview))
        self.preview.config(image=self.picture, text="")
        self.show_lineup(used)

    def add_model(self):
        path = filedialog.askopenfilename(title="Choose a model",
                                          filetypes=[("Models", "*.fbx *.glb *.gltf *.obj *.blend")])
        if not path:
            return
        settings = dict(self.settings)

        def added(character):
            self.refresh_library(select=character.name)
            self.select_character()

        self.run_job("Reading the model...", lambda: or2_studio.add_character(settings, path), added)

    def pose_in_blender(self):
        character = self.selected_character()
        if character:
            or2_studio.open_in_blender(self.settings, character)
            self.status.config(text="Pose the model in Blender, save, then press Reset to automatic.")

    def remove_model(self):
        character = self.selected_character()
        if character and messagebox.askyesno(
                "Driver Studio", f"Delete '{character.name}' from your library?\n"
                "Drivers already wearing it stay as they are."):
            or2_studio.remove_character(character)
            self.refresh_library()
            self.preview.config(image="", text=PREVIEW_HINT)
            self.refresh_slots()

    def install(self):
        character, slot = self.selected_character(), self.selected_slot()
        if not (character and slot):
            messagebox.showinfo("Driver Studio", "Select a model and a driver first.")
            return
        settings = dict(self.settings)

        def installed(_):
            self.refresh_slots()
            self.status.config(text=f"{slot.label} is now wearing {character.name}.")

        self.run_job("Building...",
                     lambda: or2_studio.build_and_install(settings, character, slot, self.report), installed)

    def refresh_extras(self):
        self.extra_list.delete(0, "end")
        for name in extra_slots.names(self.settings["game_folder"]):
            self.extra_list.insert("end", name)

    def add_extra(self):
        character, slot = self.selected_character(), self.selected_slot()
        if not (character and slot):
            messagebox.showinfo("Driver Studio", "Select a model, and the driver whose body it should use.")
            return
        name = simpledialog.askstring("Driver Studio", "Name shown on the licence screen:",
                                      initialvalue=character.name, parent=self.root)
        if name is None:
            return
        settings = dict(self.settings)

        def added(_):
            self.refresh_extras()
            self.status.config(text=f"{name} can now be picked in the game's driver menu.")

        self.run_job("Building...",
                     lambda: or2_studio.add_extra_character(settings, character, slot, name, self.report), added)

    def remove_extra(self):
        chosen = self.extra_list.curselection()
        if not chosen:
            return
        name = self.extra_list.get(chosen[0])
        if not messagebox.askyesno("Driver Studio", f"Remove '{name}' from the game's driver menu?"):
            return
        try:
            or2_studio.remove_extra_character(self.settings, name)
        except (or2_studio.StudioError, OSError) as error:
            messagebox.showerror("Driver Studio", str(error))
        self.refresh_extras()

    def refresh_cars(self):
        try:
            names = or2_studio.car_names(self.settings)
        except (or2_studio.StudioError, OSError):
            names = []
        self.car_list.delete(*self.car_list.get_children())
        for name in names:
            self.car_list.insert("", "end", iid=name, text=name,
                                 values=(or2_studio.car_status(self.settings, name),
                                         "Hidden" if or2_studio.driver_is_hidden(self.settings, name) else "Shown"))

    def change_tweaks_pictures(self):
        self.settings["tweaks_car_textures"] = self.tweaks_pictures.get()
        or2_studio.save_settings(self.settings)

    def selected_car(self):
        chosen = self.car_list.selection()
        return chosen[0] if chosen else None

    def replace_car(self):
        car = self.selected_car()
        if not car:
            messagebox.showinfo("Driver Studio", "Select the car to replace first.")
            return
        model = filedialog.askopenfilename(
            parent=self.root, title="Car model",
            filetypes=[("3D models", "*.obj *.fbx *.glb *.gltf *.blend"), ("All files", "*.*")])
        if not model:
            return
        turn_around = messagebox.askyesno("Driver Studio", "Does the model face backwards (rear toward Blender's front view)?")
        settings = dict(self.settings)

        def replaced(size_notes):
            self.refresh_cars()
            self.status.config(text=f"{car} now uses {Path(model).stem}.")
            if len(size_notes) > 1:
                messagebox.showinfo("Driver Studio", "\n".join(size_notes) + ".")

        self.run_job("Building...",
                     lambda: or2_studio.replace_car(settings, car, model, turn_around, self.report), replaced)

    def toggle_driver(self):
        car = self.selected_car()
        if not car:
            messagebox.showinfo("Driver Studio", "Select a car first.")
            return
        hide = not or2_studio.driver_is_hidden(self.settings, car)
        try:
            or2_studio.set_driver_hidden(self.settings, car, hide)
            self.status.config(text=f"The driver is now {'hidden' if hide else 'shown'} in {car}.")
        except (or2_studio.StudioError, OSError) as error:
            messagebox.showerror("Driver Studio", str(error))
        self.refresh_cars()

    def restore_car(self):
        car = self.selected_car()
        if not car:
            return
        try:
            or2_studio.restore_car(self.settings, car)
            self.status.config(text=f"{car} restored.")
        except (or2_studio.StudioError, OSError) as error:
            messagebox.showerror("Driver Studio", str(error))
        self.refresh_cars()

    def restore_slots(self, slots):
        try:
            for slot in slots:
                or2_studio.restore(self.settings, slot)
            self.status.config(text="Restored.")
        except (or2_studio.StudioError, OSError) as error:
            messagebox.showerror("Driver Studio", str(error))
        self.refresh_slots()

    def restore(self):
        if self.selected_slot():
            self.restore_slots([self.selected_slot()])

    def restore_all(self):
        if messagebox.askyesno("Driver Studio", "Put all six original drivers back?"):
            self.restore_slots(or2_studio.SLOTS)


def main():
    root = tk.Tk()
    DriverStudio(root)
    root.mainloop()


if __name__ == "__main__":
    main()
