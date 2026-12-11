import unittest

from detection import any_person, box_height, is_person_pose, pose_box


class PoseBoxTests(unittest.TestCase):
    def test_builds_box_from_visible_joints(self):
        pose = [10, 20, 110, 220, 50, 300, 0, 0, 700, 500]
        self.assertEqual(pose_box(pose), (10, 20, 110, 300))

    def test_ignores_out_of_frame_points(self):
        self.assertIsNone(pose_box([-1, 10, 700, 20, 0, 0]))
        self.assertIsNone(pose_box([]))

    def test_box_height(self):
        self.assertEqual(box_height((0, 25, 100, 225)), 200)

    def test_is_person_pose_uses_height_threshold(self):
        tall = [100, 50, 100, 300]
        short = [100, 50, 100, 150]
        self.assertTrue(is_person_pose(tall, min_box_height=150))
        self.assertFalse(is_person_pose(short, min_box_height=150))

    def test_any_person_checks_every_pose(self):
        poses = [[0, 0], [100, 50, 100, 300]]
        self.assertTrue(any_person(poses, min_box_height=150))
        self.assertFalse(any_person([[0, 0]], min_box_height=150))


if __name__ == "__main__":
    unittest.main()
