"""Moves a model's points so that it sits and reaches like the driver it replaces.

Positions are an (n, 3) array in Blender axes: x to the sides, the driver faces -y,
z up. Arms are expected out to the sides (T or A pose); legs standing or seated.
"""

from dataclasses import dataclass, asdict

import numpy

STANDING_HEIGHT_OF_MALE_DRIVER = 1.75
MALE_HEAD_JOINT_HEIGHT = 1.6
MALE_SHOULDER_WIDTH = 0.172
MALE_HAND_REACH = 0.897     # distance of the hand tips from the middle
SEATED_DRIVER_DEPTH = 0.42      # a seated driver ends this far above the ground
THIGH_ANGLE_OF_SEATED_DRIVER = 40.0
HIP_BELOW_WAIST_JOINT = 0.15
ARM_RADIUS = 0.15


@dataclass
class DriverJoints:
    head_top: float         # height of the top of the driver's head
    head_joint: float
    waist: float
    shoulder_width: float   # distance of each shoulder joint from the middle
    shoulder_height: float


@dataclass
class Lineup:
    """The adjustable settings. None means: work it out from the model."""
    turn: float = 0.0           # degrees about the vertical
    size: float = 1.0
    forward: float = 0.0        # metres
    up: float = 0.0
    arms_raise: float = None    # degrees the arms must be lifted to stick straight out
    thigh: float = None         # degrees the legs swing forward from hanging down
    leg_length: float = 1.0

    @classmethod
    def from_dict(cls, values):
        return cls(**{key: value for key, value in values.items() if key in asdict(cls())})


def rotation_about(axis, angles):
    """One rotation matrix per angle (radians)."""
    matrices = numpy.zeros((len(angles), 3, 3))
    cos, sin = numpy.cos(angles), numpy.sin(angles)
    a, b = [(1, 2), (2, 0), (0, 1)][axis]
    matrices[:, axis, axis] = 1.0
    matrices[:, a, a] = matrices[:, b, b] = cos
    matrices[:, a, b] = -sin
    matrices[:, b, a] = sin
    return matrices


def rotate(points, matrices, pivot):
    return numpy.einsum("nij,nj->ni", matrices, points - pivot) + pivot


def fade(values, start, end):
    """0 below start, 1 above end, smooth in between."""
    t = numpy.clip((values - start) / (end - start), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def looks_seated(points):
    """A standing model's feet are under its head; a seated model's are well in front."""
    low, high = points[:, 2].min(), points[:, 2].max()
    height = high - low
    feet = points[points[:, 2] < low + 0.08 * height]
    head = points[points[:, 2] > high - 0.12 * height]
    return abs(feet[:, 1].mean() - head[:, 1].mean()) > 0.15 * height


def place_on_driver(points, joints, settings, seated):
    """Turns, sizes and moves the model so its head is where the driver's head is."""
    turned = rotate(points, rotation_about(2, numpy.full(len(points), numpy.radians(settings.turn))),
                    numpy.zeros(3))
    scale_to_driver = joints.head_joint / MALE_HEAD_JOINT_HEIGHT
    height = STANDING_HEIGHT_OF_MALE_DRIVER * scale_to_driver
    if seated:
        height -= SEATED_DRIVER_DEPTH * scale_to_driver
    low, high = turned.min(axis=0), turned.max(axis=0)
    placed = turned * (height * settings.size / (high[2] - low[2]))

    upper_body = placed[placed[:, 2] > placed[:, 2].max() - 0.6 * height]
    middle = (upper_body.min(axis=0) + upper_body.max(axis=0)) / 2
    placed += [-middle[0],
               -middle[1] - settings.forward,
               joints.head_top - placed[:, 2].max() + settings.up]
    return placed


def arm_axis(side, joints, arms_raise):
    pivot = numpy.array((side * joints.shoulder_width, 0.0, joints.shoulder_height))
    angle = numpy.radians(arms_raise)
    return pivot, numpy.array((side * numpy.cos(angle), 0.0, -numpy.sin(angle)))


def measure_arms_raise(points, joints):
    """How far below straight out the hands are, in degrees."""
    angles = []
    for side in (-1, 1):
        pivot = numpy.array((side * joints.shoulder_width, 0.0, joints.shoulder_height))
        outward = (points[:, 0] - pivot[0]) * side
        above_legs = points[:, 2] > joints.waist - 0.45
        arm = points[(outward > 0.15) & above_legs]
        if not len(arm):
            continue
        reach = numpy.hypot(arm[:, 0] - pivot[0], arm[:, 2] - pivot[2])
        hand = arm[reach >= numpy.quantile(reach, 0.95)].mean(axis=0)
        angles.append(numpy.degrees(numpy.arctan2(pivot[2] - hand[2], (hand[0] - pivot[0]) * side)))
    angle = float(numpy.mean(angles)) if angles else 0.0
    return 0.0 if abs(angle) < 10 else round(angle)


def arm_shares(points, joints, side, arms_raise):
    """How much each point belongs to one arm: near the line from shoulder to hand."""
    pivot, direction = arm_axis(side, joints, arms_raise)
    along = (points - pivot) @ direction
    across = points - pivot - along[:, None] * direction
    distance = numpy.hypot(across[:, 0], across[:, 2])
    outward = points[:, 0] * side
    return (fade(along, -0.05, 0.07)
            * (1 - fade(distance, ARM_RADIUS, ARM_RADIUS + 0.04))
            * fade(outward, joints.shoulder_width - 0.06, joints.shoulder_width + 0.02))


def raise_arms(points, joints, arms_raise):
    """Returns the new positions, each point's rotation, and how much it is part of an arm."""
    rotations = numpy.tile(numpy.eye(3), (len(points), 1, 1))
    in_arm = numpy.zeros(len(points))
    if not arms_raise:
        return points, rotations, in_arm
    moved = points.copy()
    for side in (-1, 1):
        shares = arm_shares(points, joints, side, arms_raise)
        matrices = rotation_about(1, -side * numpy.radians(arms_raise) * shares)
        pivot, _ = arm_axis(side, joints, arms_raise)
        on_this_side = shares > 0
        moved[on_this_side] = rotate(points[on_this_side], matrices[on_this_side], pivot)
        rotations[on_this_side] = matrices[on_this_side]
        in_arm = numpy.maximum(in_arm, shares)
    return moved, rotations, in_arm


def match_shoulder_width(points, joints):
    """Women's skeletons have narrower shoulders than men's for their height. Narrows the
    body of a model to suit, shifting each arm inwards less the nearer it is to the hand,
    so the hands stay put. Men's skeletons change nothing."""
    size = joints.head_joint / MALE_HEAD_JOINT_HEIGHT
    shoulder, reach = MALE_SHOULDER_WIDTH * size, MALE_HAND_REACH * size
    from_middle = numpy.abs(points[:, 0])
    towards_hand = numpy.clip((from_middle - shoulder) / (reach - shoulder), 0.0, 1.0)
    inwards = (shoulder - joints.shoulder_width) * numpy.where(
        from_middle < shoulder, from_middle / shoulder, 1.0 - towards_hand)

    in_arm = sum(arm_shares(points, joints, side, 0.0) for side in (-1, 1))
    below_neck = 1 - fade(points[:, 2], joints.shoulder_height, joints.shoulder_height + 0.1)
    above_waist = fade(points[:, 2], joints.waist - 0.1, joints.waist + 0.1)
    share = numpy.maximum(in_arm, below_neck * above_waist)

    moved = points.copy()
    moved[:, 0] -= numpy.sign(points[:, 0]) * inwards * share
    return moved


def seat_legs(points, joints, thigh, leg_length, in_arm):
    hip = joints.waist - HIP_BELOW_WAIST_JOINT
    shares = fade(hip - points[:, 2], -0.07, 0.07) * (1 - in_arm)
    resized = points.copy()
    below = numpy.minimum(points[:, 2] - hip, 0.0)
    resized[:, 2] += below * (leg_length - 1.0) * (1 - in_arm)
    matrices = rotation_about(0, -numpy.radians(thigh) * shares)
    return rotate(resized, matrices, numpy.array((0.0, 0.0, hip))), matrices


def line_up(points, joints, settings):
    """Returns (new positions, rotation of each point, the settings actually used)."""
    seated = looks_seated(points @ rotation_about(2, numpy.radians([settings.turn]))[0].T)
    placed = place_on_driver(points, joints, settings, seated)
    arms_raise = settings.arms_raise
    if arms_raise is None:
        arms_raise = measure_arms_raise(placed, joints)
    thigh = settings.thigh
    if thigh is None:
        thigh = 0.0 if seated else THIGH_ANGLE_OF_SEATED_DRIVER

    raised, arm_rotations, in_arm = raise_arms(placed, joints, arms_raise)
    proportioned = match_shoulder_width(raised, joints)
    seated_points, leg_rotations = seat_legs(proportioned, joints, thigh, settings.leg_length, in_arm)
    used = asdict(settings) | {"arms_raise": arms_raise, "thigh": thigh}
    return seated_points, leg_rotations @ arm_rotations, used
