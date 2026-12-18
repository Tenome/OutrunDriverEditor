"""A small software renderer for a car: textured triangles seen from any side, drawn the way the game draws
them (front faces only, nearest-pixel textures, textures repeating). It needs only numpy and Pillow."""

import math

import numpy
from PIL import Image

LOOK_AT = numpy.array([0.0, 0.55, 0.0])
FIELD_OF_VIEW = math.radians(32)
LIGHT_DIRECTION = numpy.array([0.4, 0.8, 0.5]) / numpy.linalg.norm([0.4, 0.8, 0.5])
BACKGROUND = (71, 71, 71)


class CarScene:
    """Every triangle of a car, gathered into arrays so it can be drawn quickly from any angle."""

    def __init__(self, model):
        corners, uvs, textures = [], [], []
        for piece in model.pieces:
            positions = numpy.array(piece.positions, dtype=numpy.float64)
            piece_uvs = numpy.array(piece.uvs, dtype=numpy.float64)
            triangles = numpy.array(piece.triangles, dtype=numpy.int64)
            corners.append(positions[triangles])
            uvs.append(piece_uvs[triangles])
            textures.append(numpy.full(len(triangles), piece.texture_index))
        self.corners = numpy.concatenate(corners)           # (triangles, 3 corners, xyz)
        self.uvs = numpy.concatenate(uvs)                   # (triangles, 3 corners, uv)
        self.textures = numpy.concatenate(textures)
        edges = self.corners[:, 1] - self.corners[:, 0], self.corners[:, 2] - self.corners[:, 0]
        normals = numpy.cross(*edges)
        lengths = numpy.linalg.norm(normals, axis=1)
        self.normals = normals / numpy.maximum(lengths, 1e-12)[:, None]


def camera_vectors(yaw, pitch, distance):
    """Position and axes of a camera orbiting the car; yaw 0 looks at the car from behind."""
    offset = distance * numpy.array([math.cos(pitch) * math.sin(yaw), math.sin(pitch), math.cos(pitch) * math.cos(yaw)])
    eye = LOOK_AT + offset
    backward = offset / numpy.linalg.norm(offset)
    right = numpy.cross([0.0, 1.0, 0.0], backward)
    right /= numpy.linalg.norm(right)
    up = numpy.cross(backward, right)
    return eye, right, up, backward


def render(scene, pictures, yaw, pitch, distance=5.0, size=(640, 400)):
    """pictures: texture number -> RGBA uint8 array. Returns a Pillow image."""
    width, height = size
    eye, right, up, backward = camera_vectors(yaw, pitch, distance)
    relative = scene.corners - eye
    camera = numpy.stack([relative @ right, relative @ up, relative @ backward], axis=-1)   # z grows backwards
    depth = -camera[..., 2]
    in_front = (depth > 0.05).all(axis=1)
    focal = (height / 2) / math.tan(FIELD_OF_VIEW / 2)
    safe_depth = numpy.where(depth > 0.05, depth, 1.0)
    screen_x = width / 2 + focal * camera[..., 0] / safe_depth
    screen_y = height / 2 - focal * camera[..., 1] / safe_depth
    twice_area = ((screen_x[:, 1] - screen_x[:, 0]) * (screen_y[:, 2] - screen_y[:, 0])
                  - (screen_x[:, 2] - screen_x[:, 0]) * (screen_y[:, 1] - screen_y[:, 0]))
    visible = in_front & (twice_area < 0)       # counter-clockwise on a y-up screen is clockwise here
    visible &= (screen_x.max(axis=1) >= 0) & (screen_x.min(axis=1) < width)
    visible &= (screen_y.max(axis=1) >= 0) & (screen_y.min(axis=1) < height)

    colour = numpy.empty((height, width, 3), dtype=numpy.uint8)
    colour[:] = BACKGROUND
    nearest = numpy.zeros((height, width), dtype=numpy.float64)         # 1 / depth, larger is nearer
    shading = 0.5 + 0.5 * numpy.clip(scene.normals @ LIGHT_DIRECTION, 0, 1)
    for number in numpy.flatnonzero(visible):
        draw_triangle(colour, nearest, screen_x[number], screen_y[number], 1 / depth[number],
                      scene.uvs[number], pictures.get(scene.textures[number]), shading[number])
    return Image.fromarray(colour)


def draw_triangle(colour, nearest, xs, ys, inverse_depth, uvs, picture, shade):
    height, width = nearest.shape
    left, right = max(int(xs.min()), 0), min(int(xs.max()) + 1, width)
    top, bottom = max(int(ys.min()), 0), min(int(ys.max()) + 1, height)
    if left >= right or top >= bottom:
        return
    grid_x = numpy.arange(left, right) + 0.5
    grid_y = (numpy.arange(top, bottom) + 0.5)[:, None]
    area = (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])
    weight0 = ((xs[1] - grid_x) * (ys[2] - grid_y) - (xs[2] - grid_x) * (ys[1] - grid_y)) / area
    weight1 = ((xs[2] - grid_x) * (ys[0] - grid_y) - (xs[0] - grid_x) * (ys[2] - grid_y)) / area
    weight2 = 1 - weight0 - weight1
    inside = (weight0 >= 0) & (weight1 >= 0) & (weight2 >= 0)
    if not inside.any():
        return
    inverse = weight0 * inverse_depth[0] + weight1 * inverse_depth[1] + weight2 * inverse_depth[2]
    window = nearest[top:bottom, left:right]
    drawn = inside & (inverse > window)
    if picture is None:
        colour[top:bottom, left:right][drawn] = (200, 0, 200)
        window[drawn] = inverse[drawn]
        return
    picture_height, picture_width = picture.shape[:2]
    u = (weight0 * uvs[0, 0] * inverse_depth[0] + weight1 * uvs[1, 0] * inverse_depth[1]
         + weight2 * uvs[2, 0] * inverse_depth[2]) / inverse
    v = (weight0 * uvs[0, 1] * inverse_depth[0] + weight1 * uvs[1, 1] * inverse_depth[1]
         + weight2 * uvs[2, 1] * inverse_depth[2]) / inverse
    column = numpy.floor(u * picture_width).astype(numpy.int64) % picture_width
    row = numpy.floor(v * picture_height).astype(numpy.int64) % picture_height
    texels = picture[row, column]
    drawn &= texels[..., 3] >= 128
    pixels = colour[top:bottom, left:right]
    pixels[drawn] = (texels[..., :3][drawn] * shade).astype(numpy.uint8)
    window[drawn] = inverse[drawn]
