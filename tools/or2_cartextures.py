"""Changing the textures of a car's mesh file: colour adjustments, custom pictures, writing the result."""

import zlib
from pathlib import Path

import numpy
from PIL import Image

from or2_writer import MeshFileWriter, build_dds, build_dxt1_dds, halve

VIDEO_MEMORY_LIMIT = 0xFA000        # what the game keeps for one car in the car select screen
SMALLEST_SIDE = 8


class TextureError(Exception):
    pass


def adjust_colour(picture, hue_degrees=0, saturation=1.0, brightness=1.0):
    """picture: RGBA uint8 array. Hue is turned around the colour wheel, saturation and brightness are factors."""
    hue, saturation_channel, value = Image.fromarray(picture[..., :3]).convert("HSV").split()
    hue_array = (numpy.asarray(hue, dtype=numpy.int32) + round(hue_degrees * 255 / 360)) % 256
    saturation_array = numpy.clip(numpy.asarray(saturation_channel, dtype=numpy.float32) * saturation, 0, 255)
    value_array = numpy.clip(numpy.asarray(value, dtype=numpy.float32) * brightness, 0, 255)
    adjusted = Image.merge("HSV", [Image.fromarray(array.astype(numpy.uint8))
                                   for array in (hue_array, saturation_array, value_array)]).convert("RGB")
    result = picture.copy()
    result[..., :3] = numpy.asarray(adjusted)
    return result


def load_custom_picture(path, size):
    """A picture file, as RGBA pixels of the given (width, height)."""
    try:
        image = Image.open(path).convert("RGBA")
    except OSError as error:
        raise TextureError(f"Could not read {Path(path).name}: {error}") from error
    if image.size != tuple(size):
        image = image.resize(tuple(size), Image.LANCZOS)
    return numpy.asarray(image).copy()


def has_transparency(picture):
    return bool((picture[..., 3] < 255).any())


def write_edited_car(source_file, pictures, output_file):
    """Writes the car file with the given textures (number -> RGBA array) replaced.

    A picture with see-through parts keeps its alpha; the rest are compressed. Pictures are
    halved, largest first, until the car fits in the memory the game gives it.
    """
    source = Path(source_file).read_bytes()
    writer = MeshFileWriter(source)
    pictures = dict(pictures)

    def write_all():
        for index, picture in pictures.items():
            writer.replace_texture(index, picture, build_dds if has_transparency(picture) else build_dxt1_dds)
        writer.pack_video()

    write_all()
    while len(writer.video) > VIDEO_MEMORY_LIMIT:
        shrinkable = [index for index, picture in pictures.items() if min(picture.shape[:2]) > SMALLEST_SIDE]
        if not shrinkable:
            raise TextureError("The textures are too big for the memory the game gives a car.")
        largest = max(shrinkable, key=lambda index: pictures[index].shape[0] * pictures[index].shape[1])
        pictures[largest] = halve(pictures[largest])
        writer = MeshFileWriter(source)
        write_all()
    Path(output_file).write_bytes(writer.compressed())
    return {index: picture.shape[1::-1] for index, picture in pictures.items()}
