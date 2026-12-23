"""Give a new portrait the same movements and mouth shapes as Robin's film. See face/README.md.

Arguments: the guide film (robin.webm), its portrait, the new 960×576 portrait, output frame directory.
Run it with the Python of the Ampixa face worker. It uses the LivePortrait networks of that worker.
"""
import os
from pathlib import Path
import sys

import cv2
import numpy as np
import onnxruntime
from PIL import Image, ImageDraw, ImageFilter

FACE_BOX = (230, 0, 750, 520)
MOUTH_BOX = (368, 240, 624, 448)
POSES = ("open", "round", "wide")
WEIGHTS = Path(os.environ.get("AMPIXA_TH_WEIGHTS", Path.home() / ".local/share/avatar-interview/ampixa/weights")) / "web"


class Networks:
    def __init__(self):
        providers = [name for name in ("CUDAExecutionProvider", "CPUExecutionProvider")
                     if name in onnxruntime.get_available_providers()]
        self.sessions = {name: onnxruntime.InferenceSession(str(WEIGHTS / f"{name}.onnx"), providers=providers)
                         for name in ("appearance", "motion_extractor", "warp", "stitch", "decoder")}

    def run(self, name, **inputs):
        return self.sessions[name].run(None, {key: value.astype(np.float32) for key, value in inputs.items()})


def face_pixels(image):
    small = image.crop(FACE_BOX).resize((256, 256), Image.Resampling.LANCZOS)
    return np.asarray(small, dtype=np.float32).transpose(2, 0, 1)[None] / 255


def degrees(bins):
    """The network votes over 66 steps of 3 degrees."""
    votes = np.exp(bins - bins.max())
    return float((votes / votes.sum() * np.arange(66)).sum() * 3 - 97.5)


def rotation(pitch, yaw, roll):
    x, y, z = np.radians([pitch, yaw, roll])
    around_x = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
    around_y = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
    around_z = np.array([[np.cos(z), -np.sin(z), 0], [np.sin(z), np.cos(z), 0], [0, 0, 1]])
    return (around_z @ around_y @ around_x).T


def read_pose(networks, image):
    pitch, yaw, roll, move, expression, scale, points = networks.run("motion_extractor", img256=face_pixels(image))
    move = move.copy()
    move[:, 2] = 0
    return {"turn": rotation(degrees(pitch), degrees(yaw), degrees(roll)), "move": move, "scale": scale,
            "expression": expression.reshape(21, 3), "points": points.reshape(21, 3)}


def place_points(person, turn, expression, move):
    return (person["scale"] * (person["points"] @ turn + expression) + move)[None]


def film_frames(path):
    film = cv2.VideoCapture(str(path))
    while True:
        ok, sheet = film.read()
        if not ok:
            return
        sheet = Image.fromarray(cv2.cvtColor(sheet, cv2.COLOR_BGR2RGB))
        rest = sheet.crop((0, 0, 960, 576))
        frames = {"rest": rest}
        for column, name in enumerate(POSES):
            frames[name] = rest.copy()
            frames[name].paste(sheet.crop((column * 256, 576, column * 256 + 256, 784)), MOUTH_BOX)
        yield frames


def main(film, guide_portrait, portrait, output):
    output.mkdir(parents=True, exist_ok=True)
    networks = Networks()
    base = Image.open(portrait).convert("RGB")
    person = read_pose(networks, base)
    guide = read_pose(networks, Image.open(guide_portrait).convert("RGB"))
    look = networks.run("appearance", img256=face_pixels(base))[0]
    still = place_points(person, person["turn"], person["expression"], person["move"])
    size = FACE_BOX[2] - FACE_BOX[0]
    mask = Image.new("L", (size, size))
    ImageDraw.Draw(mask).rounded_rectangle((18, 18, size - 18, size - 18), radius=55, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(10))
    count = 0
    for count, frames in enumerate(film_frames(film), 1):
        for name, frame in frames.items():
            pose = read_pose(networks, frame)
            moving = place_points(person, pose["turn"] @ guide["turn"].T @ person["turn"],
                                  person["expression"] + pose["expression"] - guide["expression"],
                                  person["move"] + pose["move"] - guide["move"])
            moving = networks.run("stitch", kp_s=still, kp_d=moving)[0]
            picture = networks.run("decoder", feat=networks.run("warp", f_s=look, kp_s=still, kp_d=moving)[0])[0][0]
            face = Image.fromarray((picture.transpose(1, 2, 0).clip(0, 1) * 255).astype(np.uint8))
            result = base.copy()
            result.paste(face.resize(mask.size, Image.Resampling.LANCZOS), FACE_BOX, mask)
            (result if name == "rest" else result.crop(MOUTH_BOX)).save(output / f"{count - 1:03}-{name}.png")
    if not count:
        raise ValueError("Cannot read the guide film")
    print(f"Made {count} frames.")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
