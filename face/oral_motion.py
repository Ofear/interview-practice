"""Move the lip edges separately from Robin's own rendered teeth and tongue."""
from pathlib import Path

import cv2
import numpy as np


LIP_TOP = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308]
LIP_BOTTOM = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308]


def load_mouth():
    texture = cv2.imread(str(Path(__file__).with_name('portraits') / 'robin-mouth-interior.png'))
    if texture is None or texture.shape != (64, 128, 3):
        raise OSError('Missing Robin mouth texture')
    return texture


def covered_texture_row(depth):
    # The back of the mouth stays in shadow. The tongue enters from below.
    tongue = np.clip((depth-.42)/.58, 0, 1)
    return 6 + 20*tongue**1.7


def articulate(frame, upper, lower, gap, teeth, rounding, texture, roof_y, covered=False):
    """Gap is a fraction of mouth width. Exposure blends open and teeth-bearing poses."""
    left, right = upper[0, 0], upper[-1, 0]
    width = right - left
    if width < 5:
        return
    x0, x1 = max(0, int(left)-1), min(frame.shape[1], int(right)+2)
    y0 = max(0, int(upper[:,1].min() - .26*width))
    y1 = min(frame.shape[0], int(lower[:,1].max() + .44*width)+1)
    if x1 <= x0 or y1 <= y0:
        return
    x = np.arange(x0, x1, dtype='f')
    y = np.arange(y0, y1, dtype='f')[:,None]
    u = np.clip((x-left)/width, 0, 1)
    top = np.interp(x, upper[:,0], upper[:,1]).astype('f')
    bottom = np.maximum(top, np.interp(x, lower[:,0], lower[:,1])).astype('f')
    old_gap = bottom-top
    arch = (4*u*(1-u))**.85
    height = .06*old_gap + .94*gap*width*arch if gap > .001 else np.zeros_like(old_gap)
    delta = height-old_gap
    new_top, new_bottom = top-.30*delta, bottom+.70*delta
    # Move surrounding lip tissue toward its new edge; fade out before the nose or chin.
    tx = np.broadcast_to(x-x0, (y1-y0,x1-x0)).copy()
    upper_fade = np.clip(1-(new_top-y)/(.23*width), 0, 1)
    lower_fade = np.clip(1-(y-new_bottom)/(.37*width), 0, 1)
    position = np.clip((y-new_top)/np.maximum(height, .1), 0, 1)
    source_y = np.where(y<new_top, y+.30*delta*upper_fade**2,
                        np.where(y>new_bottom, y-.70*delta*lower_fade**2, top+position*old_gap))
    patch = frame[y0:y1, x0:x1]
    moved = cv2.remap(patch, tx, (source_y-y0).astype('f'), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    # The upper teeth stay at their own scale as the jaw drops. The lower lip hides them on closure.
    ox = np.broadcast_to(u * 127, tx.shape).astype('f')
    # Anchor enamel to the upper face. The moving upper lip uncovers this texture.
    roof_shift = np.clip(roof_y - upper[len(upper)//2,1], -.09*width, .09*width)
    depth = np.maximum(0, y - top - roof_shift)
    open_v = np.clip(depth / np.maximum(1, .28*width*arch), 0, 1)
    open_v += .42*rounding*(1-open_v)
    if covered:
        open_v = covered_texture_row(position)/31
        teeth = 0.
    spread_v = np.clip(depth / np.maximum(1, .14*width*arch), 0, 1)
    opened = cv2.remap(texture[:32], ox, (31*open_v).astype('f'), cv2.INTER_LINEAR)
    spread = cv2.remap(texture[32:], ox, (31*spread_v).astype('f'), cv2.INTER_LINEAR)
    inside = cv2.addWeighted(opened, 1-teeth, spread, teeth, 0)
    # Preserve the filmed tongue below the fixed upper teeth when the opening fits.
    fit = np.abs(height-old_gap) / np.maximum(old_gap, 1)
    native = np.clip((.48-fit)/.30, 0, 1) * np.clip((old_gap-2)/4, 0, 1)
    native = native * np.clip((depth / width - .15) / .06, 0, 1)
    inside = np.rint(inside*(1-native[:,:,None]) + moved*native[:,:,None]).astype(np.uint8)
    edge = np.minimum(y-new_top, new_bottom-y)
    mask = np.clip(edge / max(1, .012*width), 0, 1) * np.clip(arch*5, 0, 1)
    alpha = mask[:,:,None]
    patch[:] = np.rint(moved*(1-alpha) + inside*alpha).astype(np.uint8)


def use_closed_lips(frame, corners, rest, rest_corners):
    """Use Robin's own closed lips when the underlying video is still showing teeth."""
    span = corners[1] - corners[0]
    old_span = rest_corners[1] - rest_corners[0]
    width = np.linalg.norm(span)
    if width < 5:
        return
    center = corners.mean(axis=0)
    old_center = rest_corners.mean(axis=0)
    side = span / width
    down = np.array([-side[1], side[0]])
    radius = .59 * width
    x0, y0 = np.maximum(0, np.floor(center-radius).astype(int))
    x1, y1 = np.minimum(frame.shape[1::-1], np.ceil(center+radius).astype(int)+1)
    if x0 >= x1 or y0 >= y1:
        return
    y, x = np.mgrid[y0:y1, x0:x1]
    along = ((x-center[0])*side[0] + (y-center[1])*side[1])/width
    across = ((x-center[0])*down[0] + (y-center[1])*down[1])/width
    old_down = np.array([-old_span[1], old_span[0]])
    coords = old_center + along[:,:,None]*old_span + across[:,:,None]*old_down
    photo = cv2.remap(rest,coords.astype(np.float32),None,cv2.INTER_LINEAR)
    radius = (along/.53)**2 + ((across-.025)/.19)**2
    mix = np.clip((1-radius)/.40, 0, 1)
    mix = (mix*mix*(3-2*mix))[:,:,None]
    patch = frame[y0:y1, x0:x1]
    patch[:] = np.rint(patch*(1-mix) + photo*mix)
