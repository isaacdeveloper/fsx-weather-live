import unittest

from fsxwl import radar


def sweep(cells):
    grid = bytearray(radar.CELLS ** 2)
    for row, col, level in cells:
        grid[row * radar.CELLS + col] = level
    return {"lat": 0.0, "lon": 0.0, "range": 32, "levels": bytes(grid)}


def middle(pts):
    return sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4


class RadarTest(unittest.TestCase):
    def test_levels_count_cloudy_bands(self):
        grids = [bytes([255, 255, 0, 255]), bytes([0, 255, 0, 255]), bytes([0, 0, 0, 255]), bytes([0, 0, 0, 255])]
        self.assertEqual(radar.levels(grids), bytes([1, 2, 0, 3]))

    def test_cloud_to_the_north_is_ahead_when_heading_north(self):
        (level, pts), = radar.echoes(sweep([(42, 32, 2)]), 0, 0, 0, 32)   # row 0 is south
        right, ahead = middle(pts)
        self.assertEqual(level, 2)
        self.assertAlmostEqual(right, 0.5)
        self.assertAlmostEqual(ahead, 10.5)

    def test_cloud_to_the_east_turns_with_the_heading(self):
        east = sweep([(32, 42, 1)])
        right, ahead = middle(radar.echoes(east, 0, 0, 90, 32)[0][1])
        self.assertAlmostEqual(ahead, 10.5)
        right, ahead = middle(radar.echoes(east, 0, 0, 0, 32)[0][1])
        self.assertAlmostEqual(right, 10.5)

    def test_clouds_behind_or_too_far_are_left_out(self):
        self.assertEqual(radar.echoes(sweep([(10, 32, 1), (63, 63, 1)]), 0, 0, 0, 32), [])

    def test_neighbouring_cells_are_merged(self):
        shapes = radar.echoes(sweep([(40, 30, 1), (40, 31, 1), (40, 32, 3)]), 0, 0, 0, 32)
        self.assertEqual([level for level, _ in shapes], [1, 3])

    def test_resizing_keeps_the_opposite_corner(self):
        geom = (100, 100, 400, 300)
        self.assertEqual(radar.resized("se", geom, 50, 20), (100, 100, 450, 320))
        self.assertEqual(radar.resized("nw", geom, -50, -20), (50, 80, 450, 320))
        self.assertEqual(radar.resized("ne", geom, 1000, 1000), (100, 400 - radar.MIN_H, 1400, radar.MIN_H))

    def test_smoothing_doubles_the_grid_and_keeps_levels(self):
        grid = bytearray(radar.CELLS ** 2)
        for row in range(20, 40):
            for col in range(20, 40):
                grid[row * radar.CELLS + col] = 3
        fine = radar.smooth(bytes(grid))
        self.assertEqual(len(fine), (radar.CELLS * 2) ** 2)
        self.assertEqual(fine[60 * 128 + 60], 3)    # middle of the cloud
        self.assertEqual(fine[10 * 128 + 10], 0)    # clear sky
        self.assertLess(fine[40 * 128 + 40], 3)     # the corner is rounded off

    def test_bearing_and_distance(self):
        brg, dist = radar.bearing_distance(0, 0, 0, 0.5)
        self.assertAlmostEqual(brg, 90)
        self.assertAlmostEqual(dist, 30)

    def test_weather_ahead_needs_thick_cloud_near_the_nose(self):
        def shape(level, right, ahead):
            return level, [(right, ahead)] * 4
        self.assertTrue(radar.weather_ahead([shape(3, 1, 10)], 20))
        self.assertFalse(radar.weather_ahead([shape(2, 1, 10), shape(3, 15, 5)], 20))

    def test_corners(self):
        self.assertEqual(radar.corner_at(3, 3, 400, 300), "nw")
        self.assertEqual(radar.corner_at(398, 298, 400, 300), "se")
        self.assertEqual(radar.corner_at(200, 3, 400, 300), "")


if __name__ == "__main__":
    unittest.main()
