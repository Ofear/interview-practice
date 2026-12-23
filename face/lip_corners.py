"""Move the two lip corners along the mouth line, within the lower-face patch."""
import cv2
import numpy as np


# Horizontal motion as a fraction of the distance from the mouth center to one corner.
OPEN, ROUND, SPREAD, CLOSED = 0.0, -.155, .115, 0.0
POSE_WIDTH = (OPEN, ROUND, SPREAD, CLOSED)


def move_corners(frame, left, right, amount, right_amount=None):
    if right_amount is None:
        right_amount = amount
    if max(abs(amount), abs(right_amount)) < .002:
        return
    left, right = np.asarray(left), np.asarray(right)
    direction = right - left
    width = np.linalg.norm(direction)
    if width < 4:
        return
    axis = direction / width
    half = width / 2
    cx, cy = (left + right) / 2
    x0, x1 = max(0, int(cx - width)), min(frame.shape[1], int(cx + width) + 1)
    y0, y1 = max(0, int(cy - half)), min(frame.shape[0], int(cy + half) + 1)
    patch = frame[y0:y1, x0:x1]
    x, y = np.meshgrid(np.arange(x0,x1,dtype=np.float32), np.arange(y0,y1,dtype=np.float32))
    along = ((x-cx)*axis[0] + (y-cy)*axis[1]) / half
    across = (-(x-cx)*axis[1] + (y-cy)*axis[0]) / half
    # Each corner carries its nearby lip and cheek. Keep the teeth center and the nose steady.
    side = np.exp(-((along-1)/.51)**2) - np.exp(-((along+1)/.51)**2)
    center_fade = np.clip((np.abs(along) - .22) / .42, 0, 1)
    side *= center_fade**2 * (3 - 2*center_fade)
    vertical = np.maximum(0, 1-(across/.61)**2)**2
    amounts = np.where(along < 0, amount, right_amount)
    offset = (half * np.clip(amounts, -.24, .20) * side * vertical).astype(np.float32)
    mx = np.asarray(x - x0 - offset*axis[0], dtype=np.float32)
    my = np.asarray(y - y0 - offset*axis[1], dtype=np.float32)
    patch[:] = cv2.remap(patch, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def soften_corner_shadows(frame, left, right):
    """Lift narrow dark folds on cheek skin. Keep the lip edge and its color."""
    left, right = np.asarray(left), np.asarray(right)
    width = np.linalg.norm(right - left)
    if width < 10:
        return
    axis = (right - left) / width
    for corner, side in ((left, -1), (right, 1)):
        cx, cy = corner
        radius = int(np.ceil(.43 * width))
        x0, x1 = max(0, int(cx)-radius), min(frame.shape[1], int(cx)+radius+1)
        y0, y1 = max(0, int(cy)-radius), min(frame.shape[0], int(cy)+radius+1)
        if x1 <= x0 or y1 <= y0:
            continue
        y, x = np.ogrid[y0:y1, x0:x1]
        dx, dy = (x-cx)/width, (y-cy)/width
        out = side * (dx*axis[0] + dy*axis[1])
        down = dy*axis[0] - dx*axis[1]
        band = np.exp(-((out-.105)/.105)**2 - ((down+.13)/.21)**2)
        mask = band * np.clip(out/.055, 0, 1)
        patch = frame[y0:y1, x0:x1]
        light = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        half = max(2, round(.105 * width))
        local_skin = cv2.morphologyEx(light, cv2.MORPH_CLOSE, np.ones((1,2*half+1),np.uint8))
        lift = cv2.GaussianBlur(cv2.subtract(local_skin,light), (3,3), 0)
        patch[:] = np.minimum(255, patch + (.78 * mask * lift)[:,:,None]).astype(np.uint8)
