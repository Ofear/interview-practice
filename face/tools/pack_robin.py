"""Pack matching face poses in one silent VP9 video. See face/README.md."""
from pathlib import Path
import subprocess
import sys
from PIL import Image, ImageDraw, ImageFilter

source, target = map(Path, sys.argv[1:])
frames = sorted(source.glob("*-rest.png"))
if not frames:
    raise ValueError("No rendered frames")
mask = Image.new("L", (256, 208))
ImageDraw.Draw(mask).rectangle((10, 10, 245, 197), fill=255)
mask = mask.filter(ImageFilter.GaussianBlur(3))
encoder = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
    "-s", "960x784", "-r", "16", "-i", "-", "-c:v", "libvpx-vp9", "-row-mt", "1",
    "-pix_fmt", "yuv420p", "-crf", "25", "-b:v", "0", "-an", str(target / "robin.webm")],
    stdin=subprocess.PIPE)
try:
    for i, frame in enumerate(frames):
        rest = Image.open(frame).convert("RGB")
        packed = Image.new("RGB", (960, 784))
        packed.paste(rest)
        base = rest.crop((368, 240, 624, 448))
        for column, pose in enumerate(("open", "round", "wide")):
            shape = Image.open(frame.with_name(frame.name.replace("rest", pose))).convert("RGB")
            packed.paste(Image.composite(shape, base, mask), (column * 256, 576))
        if i == 0:
            rest.save(target / "robin.webp", quality=90)
            packed.save(target / "still.webp", quality=90)
        encoder.stdin.write(packed.tobytes())
finally:
    encoder.stdin.close()
    if encoder.wait():
        raise RuntimeError("Could not encode the portrait")
