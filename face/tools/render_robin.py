"""Render Robin's local call portraits. See face/README.md for the source and command."""
import math
import os
import sys
from pathlib import Path

import bpy
from mathutils import Vector, Euler

model, target = map(Path, sys.argv[-2:])
target.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(model))
scene = bpy.context.scene
humans = [o for o in scene.objects if o.type == "MESH" and o.data.shape_keys]


def point(obj, location):
    obj.rotation_euler = (Vector(location) - obj.location).to_track_quat("-Z", "Y").to_euler()


def light(name, xyz, color, power, size):
    data = bpy.data.lights.new(name, "AREA")
    data.color, data.energy, data.shape, data.size = color, power, "DISK", size
    lamp = bpy.data.objects.new(name, data)
    scene.collection.objects.link(lamp)
    lamp.location = xyz
    point(lamp, (0, 0, 1.60))


def box(name, xyz, scale, color):
    bpy.ops.mesh.primitive_cube_add(size=2, location=xyz)
    obj = bpy.context.object
    obj.name, obj.scale = name, scale
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1)
    obj.data.materials.append(mat)
    return obj


box("Office wall", (0, 1.4, 1.6), (4, .04, 2), (.37, .45, .43))
for i in range(18):
    box("Oak wall slat", (-1.5 + i*.045, 1.3, 1.6), (.014, .03, 1.0), (.38, .24, .14))
for height in [1.24, 1.59]:
    box("Shelf", (.88, 1.18, height), (.27, .10, .012), (.36, .24, .16))
for i in range(7):
    box("Book", (.69+i*.038, 1.18, 1.33), (.013, .06, .08-i%3*.013), [( .19,.27,.24),(.48,.40,.28),(.47,.49,.46)][i%3])
box("Picture frame", (.68, 1.30, 1.75), (.10,.014,.15), (.24,.17,.14))
box("Print", (.68, 1.28, 1.75), (.088,.005,.135), (.61,.59,.49))
for i, color in enumerate([(.21,.32,.27),(.53,.30,.16),(.30,.40,.41)]):
    art = box("Landscape print", (.68, 1.273-i*.001, 1.69+i*.028), (.078,.001,.020), color)
    art.rotation_euler.y = (-1+i)*.075
cloth = bpy.data.materials["Human.female_casualsuit01"].node_tree
shader = next(n for n in cloth.nodes if n.type == "BSDF_PRINCIPLED")
for link in list(shader.inputs["Base Color"].links):
    cloth.links.remove(link)
shader.inputs["Base Color"].default_value = (.032,.093,.091,1)
shader.inputs["Roughness"].default_value = .82
light("Window", (-.95,-1.2,2.2), (1,.88,.76), 85, 1.3)
light("Fill", (.88,-1.45,1.72), (.82,.91,1), 18, 1.2)
light("Hair light", (.45,.55,2.2), (1,.87,.69), 55, .75)
scene.world = bpy.data.worlds.new("Daylight")
scene.world.color = (.16,.16,.16)
bpy.ops.object.camera_add(location=(.025,-1.30,1.652))
cam = bpy.context.object
point(cam,(0,0,1.57))
cam.data.lens = 53
cam.data.dof.use_dof = True
cam.data.dof.focus_distance = 1.18
cam.data.dof.aperture_fstop = 3.8
scene.camera = cam
scene.render.engine = "CYCLES"
scene.cycles.samples = 24
scene.view_settings.look = "AgX - Medium High Contrast"
scene.cycles.use_denoising = True
scene.cycles.seed = 12
prefs = bpy.context.preferences.addons["cycles"].preferences
try:
    prefs.compute_device_type = "CUDA"
    prefs.refresh_devices()
    if any(d.type == "CUDA" for d in prefs.devices):
        for device in prefs.devices:
            device.use = device.type == "CUDA"
        scene.cycles.device = "GPU"
except (TypeError, RuntimeError):
    pass
scene.render.resolution_x, scene.render.resolution_y = 960, 576
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
poses = {"rest": {}, "open": {"viseme_aa": .94}, "round": {"viseme_O": .90},
         "wide": {"viseme_E": .84}, "blink": {"eyeBlinkLeft": 1, "eyeBlinkRight": 1}}
rig = next(obj for obj in scene.objects if obj.type == "ARMATURE")
head = rig.pose.bones["Head"]
chest = rig.pose.bones["Spine2"]
count = int(os.getenv("ROBIN_FRAMES", "96"))
def blink(frame, peak):
    return max(0, 1 - abs(frame - peak) / 2)
for frame in range(count):
    t = 2 * math.pi * frame / count
    head.rotation_mode = chest.rotation_mode = "XYZ"
    head.rotation_euler = Euler((.022 * math.sin(2*t), .038 * math.sin(t), .022 * math.sin(t-.3)))
    chest.rotation_euler = Euler((.009*math.sin(t), 0, .010*math.sin(t)))
    for name, pose in poses.items():
        if name == "blink":
            continue
        for obj in humans:
            for key in obj.data.shape_keys.key_blocks:
                if key.name == "Basis":
                    continue
                values = {"mouthSmileLeft": .45, "mouthSmileRight": .43,
                          "eyeBlinkLeft": max(blink(frame, 27),blink(frame,83)),
                          "eyeBlinkRight": max(blink(frame,27),blink(frame,83))}
                key.value = pose.get(key.name, values.get(key.name, 0))
        # Render just the lower face for the three mouth positions.
        scene.render.use_border = scene.render.use_crop_to_border = name != "rest"
        scene.render.border_min_x, scene.render.border_max_x = 384/960, 576/960
        scene.render.border_min_y, scene.render.border_max_y = 1-368/576, 1-240/576
        scene.render.filepath = str(target / f"{frame:03}-{name}.png")
        bpy.ops.render.render(write_still=True)
