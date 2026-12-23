"""Check the decoded portraits with the same OpenCV environment used to build them."""
from pathlib import Path
import unittest

import cv2
import numpy as np


class SpeechPoseTests(unittest.TestCase):
    folder = Path(__file__).resolve().parents[2] / "robin/static/robin"

    def check_sheet(self, sheet):
        # Find the dark nostrils in this idle frame, independently of the build's template.
        rest = sheet[240:448, 368:624]
        gray = cv2.cvtColor(rest, cv2.COLOR_BGR2GRAY)
        _, _, (nx, ny), _ = cv2.minMaxLoc(cv2.GaussianBlur(gray[40:76, 115:151], (5, 5), 0))
        x, y = 115 + nx, 40 + ny
        nose = gray[y-5:y+5, x-10:x+10]
        for row in range(4):
            for col in range(3):
                pose = sheet[576+row*208:576+(row+1)*208, col*256:(col+1)*256]
                pose = cv2.cvtColor(pose, cv2.COLOR_BGR2GRAY)
                search = pose[y-11:y+11, x-16:x+16]
                scores = cv2.matchTemplate(search, nose, cv2.TM_CCOEFF_NORMED)
                _, _, _, (left, top) = cv2.minMaxLoc(scores)
                self.assertLessEqual(max(abs(left-6),abs(top-6)), 1, (row,col,left,top))
                if row == 3:
                    lips = np.s_[y+18:y+58, x-22:x+34]
                    self.assertGreater(cv2.absdiff(pose[lips], gray[lips]).mean(), 4, (row,col))

    def test_speech_film_keeps_nose_with_head_and_moves_lips(self):
        source = cv2.VideoCapture(str(self.folder / "speech.webm"))
        count = 0
        try:
            while True:
                ok, sheet = source.read()
                if not ok:
                    break
                self.check_sheet(sheet)
                count += 1
        finally:
            source.release()
        self.assertEqual(count, 96)

    def test_packed_shapes_move_both_corners_at_each_jaw_opening(self):
        sheet = cv2.imread(str(self.folder / "speech.webp"), cv2.IMREAD_GRAYSCALE)
        rest = sheet[240:448, 368:624]
        # Track the same two visible lip corners from the idle portrait into each pose.
        corners = np.float32([[89, 98], [183, 94]]).reshape(2, 1, 2)
        for row in range(4):
            top = 576 + row * 208
            for col, sign in ((1, 1), (2, -1)):
                pose = sheet[top:top + 208, col*256:(col+1)*256]
                points, found, _ = cv2.calcOpticalFlowPyrLK(rest, pose, corners, None)
                self.assertTrue(found.all())
                left, right = (points - corners)[:, 0, 0] * sign
                self.assertGreater(left, 1.5, (row, col))
                self.assertLess(right, -1.5, (row, col))

    def test_still_fallback_has_the_same_nose_and_moving_lips(self):
        self.check_sheet(cv2.imread(str(self.folder / "speech.webp")))


if __name__ == "__main__":
    unittest.main()
