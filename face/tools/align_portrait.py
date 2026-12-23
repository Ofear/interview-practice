"""Move and scale a new portrait so its face is in the same place as Robin's. The mouth poses need that. See face/README.md.

Arguments: guide portrait (960×576), new picture, output portrait. Run it with the Python of the Ampixa face worker.
"""
import sys

import cv2
import numpy as np
from ampixa_talkinghead.detector import FaceLandmarks

# Eye corners, nose tip and sides, mouth corners in MediaPipe's face mesh.
POINTS = [33, 133, 362, 263, 1, 98, 327, 61, 291]


def face_points(detector, picture):
    mesh = detector.mesh(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB))
    if mesh is None:
        raise SystemExit("No face in the picture")
    height, width = picture.shape[:2]
    return (mesh[POINTS, :2] * [width, height]).astype(np.float32)


def main(guide_path, picture_path, output_path):
    detector = FaceLandmarks()
    guide, picture = cv2.imread(guide_path), cv2.imread(picture_path)
    wanted, found = face_points(detector, guide), face_points(detector, picture)
    change, _ = cv2.estimateAffinePartial2D(found, wanted, method=cv2.LMEDS)
    height, width = guide.shape[:2]
    corners = np.float32([[0, 0], [width, 0], [0, height], [width, height]])
    back = cv2.transform(corners[None], cv2.invertAffineTransform(change))[0]
    missing = max(0, -back.min(), *(back.max(0) - [picture.shape[1], picture.shape[0]]))
    result = cv2.warpAffine(picture, change, (width, height), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)
    cv2.imwrite(output_path, result, [cv2.IMWRITE_WEBP_QUALITY, 95])
    error = np.linalg.norm(face_points(detector, result) - wanted, axis=1).max()
    print(f"scale {np.hypot(*change[0, :2]):.2f}, picture misses {missing:.0f} px at an edge, largest face difference {error:.0f} px")


if __name__ == "__main__":
    main(*sys.argv[1:])
