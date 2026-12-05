import unittest

import numpy as np

from oral_motion import articulate, load_mouth
from video_corners import mouth_pose


class OralMotionTests(unittest.TestCase):
    def setUp(self):
        x = np.linspace(25, 105, 11)
        arc = 1-((x-65)/40)**2
        self.upper = np.column_stack((x, 50-3*arc))
        self.lower = np.column_stack((x, 50+11*arc))
        self.frame = np.full((110, 140, 3), (75, 95, 130), dtype=np.uint8)
        # A pale strip inside a dark mouth makes a lost closure easy to see.
        self.frame[48:60, 54:76] = (22, 26, 32)
        self.frame[49:53, 54:76] = 195

    def render(self, gap, teeth=0, rounding=0):
        frame = self.frame.copy()
        articulate(frame, self.upper, self.lower, gap, teeth, rounding, load_mouth(), 46.)
        return frame

    def test_closed_photo_covers_enamel_and_preserves_cheek(self):
        from oral_motion import use_closed_lips
        corners = np.float32([[25,50],[105,50]])
        resting = np.full_like(self.frame, (60, 80, 110))
        resting[50:52, 35:95] = (30, 35, 58)
        frame = self.frame.copy()
        use_closed_lips(frame, corners, resting, corners)
        np.testing.assert_array_equal(frame[47:55,50:80], resting[47:55,50:80])
        np.testing.assert_array_equal(frame[:30], self.frame[:30])
        np.testing.assert_array_equal(frame[:, :15], self.frame[:, :15])

    def test_both_lips_hide_the_teeth_on_closure(self):
        frame = self.render(0)
        self.assertLess(frame[47:62,58:72].max(), 155)
        np.testing.assert_array_equal(frame[:30], self.frame[:30])
        np.testing.assert_array_equal(frame[88:], self.frame[88:])

    def test_vowel_after_contact_covers_upper_teeth_without_closing_the_jaw(self):
        texture = np.full((64,128,3),35,dtype=np.uint8)
        texture[:5] = 230
        regular = self.frame.copy()
        covered = self.frame.copy()
        for image, tuck in ((regular,False),(covered,True)):
            articulate(image,self.upper,self.lower,.25,.0,0.,texture,46.,tuck)
        self.assertGreater(regular[47:53,61:68,1].max(),180)
        self.assertLess(covered[47:53,61:68,1].max(),120)
        np.testing.assert_array_equal(regular[64:], covered[64:])

    def test_spread_sound_shows_more_upper_teeth_than_a_rounded_sound(self):
        spread = self.render(.20, 1.)
        rounded = self.render(.20, 0., 1.)
        section = np.s_[50:56,50:80,1]
        self.assertGreater(spread[section].mean(), rounded[section].mean()+18)

    def test_teeth_keep_their_height_as_the_lower_jaw_drops(self):
        # Both frames use the same upper arch. Widening the gap should reveal the cavity below it.
        shallow = self.render(.15, .95)
        deep = self.render(.27, .95)
        def tooth_height(frame):
            return np.sum(frame[38:70,64,1]>107)
        self.assertLessEqual(abs(int(tooth_height(deep))-int(tooth_height(shallow))),3)

    def test_moving_upper_lip_uncovers_a_fixed_row_of_teeth(self):
        texture = np.zeros((64,128,3), dtype=np.uint8)
        texture[32+9:32+15] = 220
        bands = []
        for lift in (0., 3.):
            result = self.frame.copy()
            top = self.upper.copy()
            top[:,1] -= lift
            articulate(result, top, self.lower, .25, 1., 0., texture, 46.)
            bands.append(np.flatnonzero(result[47:61,65,1] > 170))
        self.assertTrue(len(bands[0]) > 0)
        np.testing.assert_array_equal(bands[0], bands[1])

    def test_closed_and_dental_sounds_have_different_lip_and_teeth_controls(self):
        self.assertEqual(mouth_pose(3,.9), (0.,0.,0.))
        self.assertGreater(mouth_pose(2,.22)[2], mouth_pose(1,.61)[2])
        self.assertGreater(mouth_pose(0,.94)[1], mouth_pose(1,.45)[1])
