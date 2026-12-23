"""Build four stages of each jaw movement from the matching idle and open frames."""
from pathlib import Path
import subprocess
import sys
import tempfile

import cv2
import numpy as np

# The face code is one folder up.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from oral_motion import LIP_BOTTOM, LIP_TOP, covered_texture_row, load_mouth
from lip_corners import POSE_WIDTH, move_corners, soften_corner_shadows


WIDTH, HEIGHT = 256, 208
STEPS = 4
REST_WIDTH = -.046


# In the first rest patch Robin's nostrils occupy this rectangle.
NOSE_X, NOSE_Y = 102, 44
NOSE_WIDTH, NOSE_HEIGHT = 60, 26


def locate_nose(patch, template, x, y):
    margin = 20
    search = patch[y-margin:y+NOSE_HEIGHT+margin, x-margin:x+NOSE_WIDTH+margin]
    scores = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
    _, confidence, _, (col, row) = cv2.minMaxLoc(scores)
    if confidence < .85:
        raise ValueError("Cannot match Robin's nose in this pose")
    return x + col - margin, y + row - margin


def speech_mask(nose_bottom):
    y, x = np.ogrid[:HEIGHT, :WIDTH]
    below_nose = np.clip((y - nose_bottom) / 14, 0, 1)
    below_nose = below_nose ** 2 * (3 - 2 * below_nose)
    edge = np.minimum(np.minimum(x, WIDTH - 1 - x), HEIGHT - 1 - y)
    return (below_nose * np.clip((edge - 4) / 12, 0, 1)).astype(np.float32)[:, :, None]


def stages(rest, pose, flow, grid):
    closed_gray = cv2.cvtColor(rest, cv2.COLOR_BGR2GRAY)
    open_gray = cv2.cvtColor(pose, cv2.COLOR_BGR2GRAY)
    forward = flow.calc(closed_gray, open_gray, None)
    backward = flow.calc(open_gray, closed_gray, None)
    for step in range(1, STEPS):
        part = step / STEPS
        closed = cv2.remap(rest, grid - forward * part, None, cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)
        opened = cv2.remap(pose, grid - backward * (1 - part), None, cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)
        # Teeth emerge from behind the lips. Cross-fading them with closed skin
        # leaves a second lip line across the incisors during ordinary speech.
        travel = np.linalg.norm(backward, axis=2)
        revealed = cv2.remap(travel, grid - backward * (1 - part), None, cv2.INTER_LINEAR)
        detail = np.clip((revealed - 1.5) / 5, 0, 1)
        mix = part + (1 - part) * detail * min(1, part * 2)
        yield np.rint(closed + (opened.astype(np.float32) - closed) * mix[:, :, None]).astype(np.uint8)
    yield pose


def covered_opening(patch, upper, lower, texture):
    """Sample the shadow under the upper lip while it still covers the incisors."""
    patch = patch.copy()
    y, x = np.indices(patch.shape[:2], dtype=np.float32)
    top = np.interp(x, upper[:, 0], upper[:, 1])
    bottom = np.interp(x, lower[:, 0], lower[:, 1])
    across = np.clip((x-upper[0,0]) / (upper[-1,0]-upper[0,0]), 0, 1)
    depth = np.clip((y-top) / np.maximum(1, bottom-top), 0, 1)
    inside = cv2.remap(texture[:32], (127*across).astype('f'), covered_texture_row(depth).astype('f'), cv2.INTER_LINEAR)
    # The lip edge is soft. Keep both outside edges and the photographed tongue.
    mask = np.minimum(y-top+1.1, bottom-y+.4).clip(0, 1)
    mask *= ((x-upper[0,0]) * (upper[-1,0]-x)).clip(0, 1)
    mask *= np.clip((1-depth)/.20, 0, 1)
    return np.rint(patch*(1-mask[:,:,None]) + inside*mask[:,:,None]).astype(np.uint8)


def build(folder, output):
    cv2.setNumThreads(2)
    source = cv2.VideoCapture(str(folder / "robin.webm"))
    if not source.isOpened():
        raise OSError("Cannot read Robin's idle film")
    grid = np.indices((HEIGHT, WIDTH), dtype=np.float32)[::-1].transpose(1, 2, 0).copy()
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow.setFinestScale(0)
    height = 576 + STEPS * HEIGHT
    encoder = subprocess.Popen(["/usr/bin/ffmpeg", "-y", "-v", "error", "-f", "rawvideo",
        "-pix_fmt", "bgr24", "-s", f"960x{height}", "-r", str(source.get(cv2.CAP_PROP_FPS)),
        "-i", "-", "-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0", "-row-mt", "1",
        "-threads", "4", "-cpu-used", "4", "-pix_fmt", "yuv420p", "-an", str(output / "speech.webm")],
        stdin=subprocess.PIPE)
    from ampixa_talkinghead.detector import FaceLandmarks
    detector = FaceLandmarks()
    texture = load_mouth()
    count = 0
    try:
        while True:
            ok, frame = source.read()
            if not ok:
                break
            sheet = np.zeros((height, 960, 3), dtype=np.uint8)
            sheet[:576] = frame[:576]
            rest = frame[240:448, 368:624]
            if count == 0:
                reference = rest[NOSE_Y:NOSE_Y+NOSE_HEIGHT, NOSE_X:NOSE_X+NOSE_WIDTH].copy()
            nx, ny = locate_nose(rest, reference, NOSE_X, NOSE_Y)
            nose = rest[ny:ny+NOSE_HEIGHT, nx:nx+NOSE_WIDTH]
            mask = speech_mask(ny + NOSE_HEIGHT)
            left, right = (nx - 14, ny + 54), (nx + 82, ny + 50)
            idle = sheet[240:448, 368:624]
            move_corners(idle, left, right, REST_WIDTH)
            soften_corner_shadows(idle, left, right)
            for col in range(3):
                x = col * WIDTH
                pose = frame[576:, x:x+WIDTH]
                px, py = locate_nose(pose, nose, nx, ny)
                shift = np.float32([[1, 0, nx-px], [0, 1, ny-py]])
                aligned = cv2.warpAffine(pose, shift, (WIDTH, HEIGHT), borderMode=cv2.BORDER_REPLICATE)
                for row, patch in enumerate(stages(rest, aligned, flow, grid)):
                    # The photographed left corner already travels farther on spread vowels.
                    level = np.sqrt((row + 1) / STEPS)
                    amount = POSE_WIDTH[col] * level
                    left_amount = .76 * amount if col == 2 else amount
                    move_corners(patch, left, right, REST_WIDTH + left_amount, REST_WIDTH + amount)
                    soften_corner_shadows(patch, left, right)
                    y = 576 + row * HEIGHT
                    sheet[y:y+HEIGHT, x:x+WIDTH] = np.rint(idle * (1 - mask) + patch * mask)
                    if col == 0:
                        face = sheet[:576].copy()
                        face[240:448, 368:624] = patch
                        mesh = detector.mesh(cv2.cvtColor(face, cv2.COLOR_BGR2RGB))
                        if mesh is None:
                            raise ValueError("Cannot locate the inner lips in the open pose")
                        points = mesh[:, :2] * [960, 576] - [368, 240]
                        covered = covered_opening(patch, points[LIP_TOP], points[LIP_BOTTOM], texture)
                        sheet[y:y+HEIGHT, 768:960] = (idle*(1-mask) + covered*mask)[:,32:224]

            if count == 0 and not cv2.imwrite(str(output / "speech.webp"), sheet,
                                               [cv2.IMWRITE_WEBP_QUALITY, 92]):
                raise OSError("Cannot write Robin's still poses")
            encoder.stdin.write(sheet.tobytes())
            count += 1
    finally:
        encoder.stdin.close()
        source.release()
        detector.close()
        if encoder.wait() or count == 0:
            raise RuntimeError("Cannot encode Robin's speech film")
    print(f"Packed {count} frames with {STEPS} openings for each lip shape.")


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "robin/static/robin"
    with tempfile.TemporaryDirectory(dir=folder) as directory:
        output = Path(directory)
        build(folder, output)
        for name in ("speech.webp", "speech.webm"):
            (output / name).replace(folder / name)
