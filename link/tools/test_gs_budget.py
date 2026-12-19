import unittest

from gs_budget import CANARY, BLOCK, PAGE, VRAM, full_pages, plan


class BudgetTests(unittest.TestCase):
    def test_hd_uses_different_layouts_in_menu_and_playback(self):
        menu = plan("720p", "menu")
        play = plan("720p", "playback")
        self.assertEqual(menu.items[0].end, 240 * PAGE)
        self.assertEqual(play.items[0].end, 460 * PAGE)
        self.assertEqual(play.free, 32 * PAGE - 5 * 1024)
        self.assertEqual(menu.free, 6656)

    def test_sd_playback_headroom(self):
        self.assertEqual(plan("480i", "playback").free, 173 * PAGE - 5 * 1024)
        self.assertEqual(plan("576i", "playback").free, 128 * PAGE - 5 * 1024)

    def test_no_overlap_in_any_existing_mode(self):
        for mode in ("480i", "576i", "720p"):
            for stage in ("menu", "playback"):
                p = plan(mode, stage)
                ordered = sorted(p.items, key=lambda item: item.start)
                self.assertGreaterEqual(p.free, 0)
                self.assertTrue(all(item.start % BLOCK == 0 for item in ordered))
                self.assertTrue(all(a.end <= b.start for a, b in zip(ordered, ordered[1:])))
                self.assertLessEqual(ordered[-1].end, VRAM)

    def test_480p_canary_models_padded_surface_not_encoded_width(self):
        p = plan(CANARY, "playback")
        self.assertEqual(p.items[0].end, 12 * 15 * PAGE)
        self.assertEqual(p.items[2].end - p.items[2].start, 5 * 7 * PAGE)
        self.assertEqual(p.free, 93 * PAGE - 5 * 1024)

    def test_exhaustion_is_reported(self):
        with self.assertRaisesRegex(MemoryError, "video CLUT4"):
            plan("720p", "playback", 480 * PAGE + 4 * 1024)
        with self.assertRaisesRegex(MemoryError, "cover"):
            plan("720p", "menu", 480 * PAGE)

    def test_ct24_is_not_smaller_than_ct32(self):
        self.assertEqual(full_pages(1280, 720, 24), full_pages(1280, 720, 32))


if __name__ == "__main__":
    unittest.main()
