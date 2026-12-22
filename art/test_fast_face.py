import threading
import unittest

import cv2

from fast_face import LiveFrames


class LiveFramesTests(unittest.TestCase):
    def test_frames_keep_their_order_through_every_step(self):
        live = LiveFrames(range(20), [lambda n: n + 1, lambda n: n * 2], 20, (960, 576))
        frames = [live.read() for _ in range(21)]
        live.release()
        self.assertEqual(frames, [(True, 2 * (n + 1)) for n in range(20)] + [(False, None)])
        self.assertEqual(live.get(cv2.CAP_PROP_FRAME_COUNT), 20)
        self.assertEqual(live.get(cv2.CAP_PROP_FPS), 25)
        self.assertEqual((live.get(cv2.CAP_PROP_FRAME_WIDTH), live.get(cv2.CAP_PROP_FRAME_HEIGHT)), (960, 576))

    def test_broken_step_ends_the_clip_early(self):
        def decode(n):
            if n == 3:
                raise RuntimeError("broken picture")
            return n

        live = LiveFrames(range(10), [decode, lambda n: n], 10, (4, 4))
        frames = [live.read() for _ in range(4)]
        live.release()
        self.assertEqual(frames, [(True, 0), (True, 1), (True, 2), (False, None)])

    def test_release_stops_steps_that_wait_for_a_reader(self):
        before = threading.active_count()
        live = LiveFrames(range(1000), [lambda n: n, lambda n: n], 1000, (4, 4))
        self.assertEqual(live.read(), (True, 0))
        live.release()
        self.assertEqual(threading.active_count(), before)
        self.assertEqual(live.read(), (False, None))

    def test_release_stops_the_first_step_before_it_works_through_every_frame(self):
        worked = []
        live = LiveFrames(range(500), [lambda n: worked.append(n) or n, lambda n: n], 500, (4, 4))
        self.assertEqual(live.read(), (True, 0))
        live.release()
        self.assertLess(len(worked), 20)


if __name__ == "__main__":
    unittest.main()
