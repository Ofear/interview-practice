import types
import unittest

import numpy

from look_reader import read_look

SHAPES = ("eyeBlinkLeft", "eyeBlinkRight", "eyeLookOutLeft", "eyeLookInLeft", "eyeLookInRight", "eyeLookOutRight",
          "eyeLookDownLeft", "eyeLookDownRight", "eyeLookUpLeft", "eyeLookUpRight")


def look(down=0, side=0, **scores):
    shapes = [types.SimpleNamespace(category_name=name, score=scores.get(name, 0)) for name in SHAPES]
    result = types.SimpleNamespace(face_landmarks=["face"], face_blendshapes=[shapes], facial_transformation_matrixes=[numpy.eye(4)])
    return read_look(result, lambda _turn: (down, side))


class LookReaderTests(unittest.TestCase):
    def test_a_turned_head_with_the_eyes_on_the_screen_is_near_zero(self):
        # Measured on a made-up face: the head turned 11 degrees, and the eyes stayed on the camera.
        answer = look(side=-11.2, eyeLookOutLeft=.33, eyeLookInLeft=.01, eyeLookInRight=.34, eyeLookOutRight=.01)
        self.assertAlmostEqual(answer["side"], 0, delta=1)

    def test_head_and_eyes_in_the_same_direction_add_up(self):
        self.assertGreater(look(down=12, eyeLookDownLeft=.5, eyeLookDownRight=.5)["down"], 25)

    def test_closed_eyes_and_no_face(self):
        self.assertEqual(look(eyeBlinkLeft=.9, eyeBlinkRight=.8), {"face": True, "closed": True})
        self.assertEqual(read_look(types.SimpleNamespace(face_landmarks=[]), None), {"face": False})


if __name__ == "__main__":
    unittest.main()
