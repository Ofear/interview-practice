"""Sample the inside of Robin's own open and spread mouth poses."""
import sys
from pathlib import Path

import cv2
import numpy as np
from ampixa_talkinghead.detector import FaceLandmarks

# The face code is one folder up.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from oral_motion import LIP_TOP, LIP_BOTTOM


def palette(sheet, detector):
    samples = []
    for col in (0, 2):
        face = sheet[:576].copy()
        face[240:448, 368:624] = sheet[576:, col*256:(col+1)*256]
        points = detector.mesh(cv2.cvtColor(face, cv2.COLOR_BGR2RGB))[:, :2] * [960, 576]
        upper, lower = points[LIP_TOP], points[LIP_BOTTOM]
        xs = np.linspace(upper[0, 0]+1, upper[-1, 0]-1, 128)
        top = np.interp(xs, upper[:,0], upper[:,1])
        bottom = np.interp(xs, lower[:,0], lower[:,1])
        # Leave the red lip border in the original face.
        ys = top + np.linspace(.08, .9, 32)[:, None] * (bottom-top)
        samples.append(cv2.remap(face, np.broadcast_to(xs, ys.shape).astype('f'), ys.astype('f'), cv2.INTER_LINEAR))
    return np.vstack(samples)


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[2]
    detector = FaceLandmarks()
    try:
        result = palette(cv2.imread(str(root / 'robin/static/robin/still.webp')), detector)
        if not cv2.imwrite(str(root / 'face/portraits/robin-mouth-interior.png'), result):
            raise OSError('Cannot save Robin’s mouth texture')
    finally:
        detector.close()
