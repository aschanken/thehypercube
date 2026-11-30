import unittest

from chunker import chunks


class HiddenChunksTest(unittest.TestCase):
    def test_two_left_over(self):
        self.assertEqual(chunks(list(range(8)), 3), [[0, 1, 2], [3, 4, 5], [6, 7]])

    def test_size_larger_than_list(self):
        self.assertEqual(chunks(["a", "b"], 5), [["a", "b"]])

    def test_empty(self):
        self.assertEqual(chunks([], 4), [])

    def test_size_one(self):
        self.assertEqual(chunks([7, 8, 9], 1), [[7], [8], [9]])
