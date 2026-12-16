"""Draws an extra character's licence menu images from a lined-up model.

    blender --background <prepared.blend> --python portrait_blender.py -- <name> <output folder>

Writes thumbnail.png and name.png, upside down as the game stores them. Both are four
times the size of the game's own, to stay sharp beside texture packs.
"""

import math
import os
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector

THUMBNAIL_SIZE = (264, 300)
THUMBNAIL_HEIGHT_IN_METRES = 0.40
THUMBNAIL_BACKGROUND = (0.72, 0.78, 0.80)
NAME_SIZE = (716, 64)
NAME_CAPITAL_HEIGHT = 48        # pixels
NAME_COLOUR = (0.27, 0.31, 0.33)
HEAD_HEIGHT_IN_METRES = 0.22
THREE_QUARTER_TURN = math.radians(15)


def head_top_and_middle(meshes):
    points = numpy.array([obj.matrix_world @ v.co for obj in meshes for v in obj.data.vertices])
    top = points[:, 2].max()
    head = points[points[:, 2] > top - HEAD_HEIGHT_IN_METRES]
    middle = (head.min(axis=0) + head.max(axis=0)) / 2
    return top, Vector((middle[0], middle[1], 0.0))


def add_camera():
    camera = bpy.data.objects.new("portrait_camera", bpy.data.cameras.new("portrait_camera"))
    camera.data.type = "ORTHO"
    bpy.context.scene.collection.objects.link(camera)
    bpy.context.scene.camera = camera
    return camera


def set_up_rendering():
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.film_transparent = True
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"


def render(size, path):
    """The picture as a (height, width, 4) array, bottom row first."""
    scene = bpy.context.scene
    width, height = size
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    picture = bpy.data.images.load(str(path), check_existing=False)
    pixels = numpy.array(picture.pixels[:], dtype=numpy.float32).reshape(height, width, 4)
    bpy.data.images.remove(picture)
    return pixels


def save_upside_down(pixels, path):
    height, width = pixels.shape[:2]
    image = bpy.data.images.new(path.stem, width, height, alpha=True)
    image.pixels.foreach_set(numpy.ascontiguousarray(pixels[::-1], dtype=numpy.float32).ravel())
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


def render_head(camera, meshes, size, height_in_metres, path):
    top, middle = head_top_and_middle(meshes)
    target = middle + Vector((0.0, 0.0, top + 0.03 - height_in_metres / 2))
    towards_camera = Vector((math.sin(THREE_QUARTER_TURN), -math.cos(THREE_QUARTER_TURN), 0.0))
    camera.location = target + towards_camera * 5
    camera.rotation_euler = (-towards_camera).to_track_quat("-Z", "Y").to_euler()
    camera.data.ortho_scale = height_in_metres * max(size[0] / size[1], 1.0)
    return render(size, path)


def on_background(pixels, colour):
    alpha = pixels[..., 3:]
    flattened = numpy.ones_like(pixels)
    flattened[..., :3] = pixels[..., :3] * alpha + numpy.array(colour) * (1 - alpha)
    return flattened


def name_text(name):
    """The name as a flat object sized in pixels, with its left end at the left of the picture."""
    font_file = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arialbd.ttf"
    curve = bpy.data.curves.new("name", "FONT")
    curve.body = name.upper()
    if font_file.exists():
        curve.font = bpy.data.fonts.load(str(font_file))
    text = bpy.data.objects.new("name", curve)
    bpy.context.scene.collection.objects.link(text)
    bpy.context.view_layer.update()

    corners = numpy.array([corner[:] for corner in text.bound_box])
    low, high = corners.min(axis=0), corners.max(axis=0)
    height_scale = NAME_CAPITAL_HEIGHT / (high[1] - low[1])
    width_scale = min(height_scale * 0.85, (NAME_SIZE[0] - 8) / (high[0] - low[0]))
    text.scale = (width_scale, height_scale, 1.0)
    text.location = (-NAME_SIZE[0] / 2 - low[0] * width_scale,
                     -NAME_CAPITAL_HEIGHT / 2 - low[1] * height_scale, 0.0)
    return text


def render_name(camera, name, path):
    name_text(name)
    camera.location = (0.0, 0.0, 10.0)
    camera.rotation_euler = (0.0, 0.0, 0.0)
    camera.data.ortho_scale = NAME_SIZE[0]
    pixels = render(NAME_SIZE, path)
    pixels[..., :3] = NAME_COLOUR
    return pixels


def main():
    name, output_folder = sys.argv[sys.argv.index("--") + 1:]
    output = Path(output_folder).resolve()
    output.mkdir(parents=True, exist_ok=True)
    scratch = output / "render.png"

    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("model_")]
    for obj in bpy.data.objects:
        obj.hide_render = obj not in meshes
    set_up_rendering()
    camera = add_camera()

    thumbnail = render_head(camera, meshes, THUMBNAIL_SIZE, THUMBNAIL_HEIGHT_IN_METRES, scratch)
    save_upside_down(on_background(thumbnail, THUMBNAIL_BACKGROUND), output / "thumbnail.png")

    for mesh in meshes:
        mesh.hide_render = True
    save_upside_down(render_name(camera, name, scratch), output / "name.png")
    scratch.unlink()


main()
