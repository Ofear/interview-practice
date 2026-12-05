"""Animate the generated portrait using only the licensed LivePortrait core models.

Arguments: LivePortrait checkout, weights directory, 960×576 aligned portrait,
Blender frame directory, output frame directory. See README for the pinned inputs.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import torch
import yaml

checkout, weights, portrait, driver_frames, output = map(Path, sys.argv[1:])
sys.path.insert(0, str(checkout))
from src.modules.appearance_feature_extractor import AppearanceFeatureExtractor
from src.modules.motion_extractor import MotionExtractor
from src.modules.spade_generator import SPADEDecoder
from src.modules.warping_network import WarpingNetwork
from src.modules.stitching_retargeting_network import StitchingRetargetingNetwork
from src.utils.camera import get_rotation_matrix, headpose_pred_to_degree

params = yaml.safe_load((checkout / "src/config/models.yaml").read_text())["model_params"]
device = "cuda" if torch.cuda.is_available() else "cpu"
output.mkdir(parents=True, exist_ok=True)

def load(name, cls):
    net = cls(**params[name + "_params"])
    net.load_state_dict(torch.load(weights / (name + ".pth"), weights_only=True, map_location="cpu"))
    return net.eval().to(device)

appearance = load("appearance_feature_extractor", AppearanceFeatureExtractor)
motion = load("motion_extractor", MotionExtractor)
warp = load("warping_module", WarpingNetwork)
decode = load("spade_generator", SPADEDecoder)
stitch = StitchingRetargetingNetwork(**params["stitching_retargeting_module_params"]["stitching"])
state = torch.load(weights/"stitching_retargeting_module.pth", weights_only=True, map_location="cpu")
stitch.load_state_dict({k.removeprefix("module."): v for k,v in state["retarget_shoulder"].items()})
stitch = stitch.eval().to(device)

driver_face = (252, 0, 708, 456)
source_face = (230, 0, 750, 520)
driver_mouth = (384, 240, 576, 368)
mouth_box = (368, 240, 624, 448)
base = Image.open(portrait).convert("RGB")
mask = Image.new("L", (520,520))
ImageDraw.Draw(mask).rounded_rectangle((18,18,502,502), radius=55, fill=255)
mask = mask.filter(ImageFilter.GaussianBlur(10))

def tensor(image, box):
    pixels = np.asarray(image.crop(box).resize((256,256), Image.Resampling.LANCZOS), dtype=np.float32)
    return torch.from_numpy(pixels/255).permute(2,0,1)[None].to(device)

def pose(image):
    data = motion(image)
    angles = [headpose_pred_to_degree(data[name]) for name in ("pitch","yaw","roll")]
    data["rotation"] = get_rotation_matrix(*angles)
    data["kp"] = data["kp"].reshape(1,-1,3)
    data["exp"] = data["exp"].reshape(1,-1,3)
    data["t"][...,2] = 0
    return data

def points(s, rotation, expression, translation):
    return s["scale"][...,None] * (s["kp"] @ rotation + expression) + translation[:,None,:]

with torch.inference_mode():
    src = tensor(base,source_face)
    s = pose(src)
    features = appearance(src)
    neutral = pose(tensor(Image.open(driver_frames/"000-rest.png").convert("RGB"),driver_face))
    fixed = points(s, s["rotation"], s["exp"], s["t"])
    for path in sorted(driver_frames.glob("*-rest.png")):
        driver = Image.open(path).convert("RGB")
        for name in ("rest","open","round","wide"):
            frame = driver.copy()
            if name != "rest":
                frame.paste(Image.open(path.with_name(path.name.replace("rest",name))), driver_mouth)
            d = pose(tensor(frame,driver_face))
            rotation = d["rotation"] @ neutral["rotation"].transpose(1,2) @ s["rotation"]
            expression = s["exp"] + (d["exp"]-neutral["exp"])
            moving = points(s, rotation, expression, s["t"]+d["t"]-neutral["t"])
            adjust = stitch(torch.cat([fixed.flatten(1), moving.flatten(1)], dim=1))
            moving = moving + adjust[:,:63].reshape(1,21,3)
            moving[:,:,:2] += adjust[:,63:65].reshape(1,1,2)
            face = decode(feature=warp(features, kp_source=fixed, kp_driving=moving)["out"])
            rgb = (face[0].permute(1,2,0).clamp(0,1)*255).byte().cpu().numpy()
            result = base.copy()
            result.paste(Image.fromarray(rgb).resize(mask.size,Image.Resampling.LANCZOS), source_face, mask)
            if name != "rest":
                result = result.crop(mouth_box)
            result.save(output/path.name.replace("rest",name))
