"""Test edit: enlarges a driver's head, following the head bone's weights.

    blender --background <name>.blend --python examples_big_head.py -- <output .blend> [scale]
"""

import sys

import bpy

arguments = sys.argv[sys.argv.index("--") + 1:]
output_path = arguments[0]
scale = float(arguments[1]) if len(arguments) > 1 else 1.8

rig = next(o for o in bpy.data.objects if o.type == "ARMATURE")
neck_top = rig.data.bones["kao_jnt"].head_local

for obj in bpy.data.objects:
    if obj.type != "MESH" or "kao_jnt" not in obj.vertex_groups:
        continue
    head_group = obj.vertex_groups["kao_jnt"].index
    for vertex in obj.data.vertices:
        head_weight = sum(g.weight for g in vertex.groups if g.group == head_group)
        vertex.co += (vertex.co - neck_top) * (scale - 1.0) * head_weight

bpy.ops.wm.save_as_mainfile(filepath=output_path)
