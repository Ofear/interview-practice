from pathlib import Path
import struct
import tempfile
import time
import unittest

import cv2
import numpy as np

from lip_corners import ROUND, SPREAD, move_corners
from unittest.mock import Mock

from video_corners import corner_track, encode_with_corners, mouth_pose, wav_poses


class MouthCornerTests(unittest.TestCase):
    def test_corners_move_in_both_directions_while_center_and_nose_stay_still(self):
        image = np.full((100, 120, 3), 150, dtype=np.uint8)
        for x in (34, 60, 86):
            cv2.circle(image, (x, 53), 2, (0, 0, 0), -1)
        for amount in (ROUND, SPREAD):
            changed = image.copy()
            move_corners(changed, (34, 53), (86, 53), amount)
            centers = [np.flatnonzero(changed[53, a:b, 0] < 75).mean() + a for a,b in ((10,48),(72,110))]
            self.assertGreater((34 - centers[0]) * np.sign(amount), 1.5)
            self.assertGreater((centers[1] - 86) * np.sign(amount), 1.5)
            for region in (np.s_[:34], np.s_[74:], np.s_[:,58:63]):
                np.testing.assert_array_equal(changed[region], image[region])

    def test_brief_contact_starts_early_and_leaves_the_next_vowel(self):
        from video_corners import lip_contacts
        opens = lambda at: (at, 0., .25, .10)
        shuts = lambda at: (at, 0., 0., 0.)
        raw = [opens(0), opens(.20), shuts(.23), opens(.28), shuts(.60)]
        result = lip_contacts(raw, {.23})
        self.assertEqual([row[2] for row in result], [.25, .25, 0., .25, 0.])
        self.assertAlmostEqual(result[2][0], .203)
        self.assertAlmostEqual(result[3][0], .340)
        self.assertEqual(lip_contacts(raw, set()), raw)
        short_vowel = lip_contacts([shuts(0), opens(.2), shuts(.22), opens(.27)])
        self.assertLess(short_vowel[1][0], short_vowel[2][0])

    def test_cheek_fold_softens_and_lip_edge_keeps_its_color(self):
        from lip_corners import soften_corner_shadows
        photo = np.full((120, 180, 3), (90, 125, 160), np.uint8)
        photo[49:67, 38:41] = (38, 73, 108)
        photo[66:74, 49:140] = (42, 51, 109)
        original = photo.copy()
        soften_corner_shadows(photo, (50,70), (140,70))
        self.assertGreater(photo[59,39,1], original[59,39,1] + 12)
        np.testing.assert_array_equal(photo[66:74,54:134],original[66:74,54:134])
        np.testing.assert_array_equal(photo[:35],original[:35])

    def test_no_change_at_rest(self):
        image = np.arange(120 * 100, dtype=np.uint8).reshape(100,120)
        changed = image.copy()
        move_corners(changed, (34, 53), (86, 53), 0)
        np.testing.assert_array_equal(changed, image)

    def test_widths_follow_played_voice_tags_including_odd_chunks(self):
        def chunk(tag, data):
            return tag + struct.pack('<I', len(data)) + data + b'\0' * (len(data) % 2)
        old = chunk(b'rbvs', struct.pack('<IB', 100, 2))
        new = chunk(b'rbm2', struct.pack('<IBBIBB', 200, 1, 32, 340, 3, 0))
        header = b'RIFF' + bytes(4) + b'WAVE'
        self.assertEqual(wav_poses(header + old), [(.1, *mouth_pose(2, .55))])
        self.assertEqual(wav_poses(header + old + new), [(.2, *mouth_pose(1, .32)), (.34, 0, 0, 0)])
        self.assertEqual(wav_poses(header + new[:-1]), [])
        dental = chunk(b'rbm3', struct.pack('<IBBB', 150, 2, 22, 42))
        expected = [(.15, SPREAD, mouth_pose(2, .22)[1], .42)]
        self.assertEqual(wav_poses(header + old + dental + new), expected)
        self.assertEqual(wav_poses(header + old + new + dental), expected)

    def test_stalled_encoder_releases_its_input_pipe(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            movie = folder / "frames.avi"
            writer = cv2.VideoWriter(str(movie), cv2.VideoWriter_fourcc(*"MJPG"), 25, (160,120))
            self.assertTrue(writer.isOpened())
            for _ in range(12):
                writer.write(np.zeros((120,160,3), dtype=np.uint8))
            writer.release()
            sleeper = folder / "encoder"
            sleeper.write_text("#!/bin/sh\nexec sleep 6\n")
            sleeper.chmod(0o700)
            start = time.monotonic()
            with self.assertRaises(OSError):
                encode_with_corners(movie, folder / "out.webm", [(0, 0, 0, 0)], Mock(mesh=lambda _: None), sleeper, [], timeout_seconds=.2)
            self.assertLess(time.monotonic() - start, 3)

    def test_transitions_ease_in_and_end_in_silence(self):
        track = corner_track([(.1, ROUND), (.3, SPREAD), (.5, 0)], 16, 25)
        self.assertEqual(track[0], 0)
        self.assertLess(track[2], 0)
        self.assertGreater(track[2], ROUND)
        self.assertAlmostEqual(track[5], ROUND)
        self.assertAlmostEqual(track[10], SPREAD)
        self.assertEqual(track[-1], 0)


if __name__ == '__main__':
    unittest.main()
