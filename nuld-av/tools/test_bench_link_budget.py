import unittest

from bench_link_budget import replay


class LinkBudgetTest(unittest.TestCase):
    def test_pacing_rounds_each_unit_in_isolation(self):
        lo = replay([32, 32], 30, 1000, True, False)
        iso = replay([32, 32], 30, 1000, True, True)
        self.assertEqual(lo["charged_bytes"], 128 + 3 * 592)
        self.assertEqual(iso["charged_bytes"], 5 * 1408)
        self.assertAlmostEqual(iso["video_complete_ms"]["max"], 1.375)
        self.assertGreater(iso["video_complete_ms"]["max"], lo["video_complete_ms"]["max"])

    def test_burst_starts_fifo_and_cannot_disappear(self):
        a = replay([140800, 32, 32], 30, 1000, False, True)
        self.assertAlmostEqual(a["video_wait_ms"]["max"], 101 * 1.375 - 1000 / 30)
        self.assertEqual(a["peak_waiting_video"], 2)
        self.assertGreater(a["drain_after_clip_ms"], 0)

    def test_no_trace_or_bad_alignment_rejected(self):
        for bad in ([], [8], [63]):
            with self.assertRaises(ValueError):
                replay(bad, 30, 1000, True, True)


if __name__ == "__main__":
    unittest.main()
