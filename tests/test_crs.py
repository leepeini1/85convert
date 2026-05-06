import math
import unittest

from h85convert.crs import cgcs2000_gauss3_to_lonlat


class CrsTests(unittest.TestCase):
    def test_central_meridian_equator(self):
        lon, lat = cgcs2000_gauss3_to_lonlat(500000.0, 0.0, 108.0)
        self.assertTrue(math.isclose(lon, 108.0, abs_tol=1e-10))
        self.assertTrue(math.isclose(lat, 0.0, abs_tol=1e-10))

    def test_west_and_east_of_central_meridian(self):
        lon_w, lat_w = cgcs2000_gauss3_to_lonlat(400000.0, 3000000.0, 108.0)
        lon_e, lat_e = cgcs2000_gauss3_to_lonlat(600000.0, 3000000.0, 108.0)
        self.assertLess(lon_w, 108.0)
        self.assertGreater(lon_e, 108.0)
        self.assertTrue(math.isclose(lat_w, lat_e, abs_tol=1e-4))

    def test_without_false_easting(self):
        lon, lat = cgcs2000_gauss3_to_lonlat(0.0, 0.0, 108.0, false_easting=0.0)
        self.assertTrue(math.isclose(lon, 108.0, abs_tol=1e-10))
        self.assertTrue(math.isclose(lat, 0.0, abs_tol=1e-10))


if __name__ == "__main__":
    unittest.main()
