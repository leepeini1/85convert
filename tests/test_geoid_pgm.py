import math
import tempfile
import unittest
from pathlib import Path

from h85convert.geoid_pgm import read_pgm_geoid


class PgmGeoidTests(unittest.TestCase):
    def test_ascii_pgm_bilinear_uses_offset_scale_and_lon_lat_grid(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tiny.pgm"
            # 3 columns: lon 0, 180, 360; 3 rows: lat 90, 0, -90
            # geoid value = offset + scale * pixel
            p.write_text(
                "P2\n"
                "# Offset -100\n"
                "# Scale 0.5\n"
                "3 3\n"
                "65535\n"
                "200 220 240\n"
                "300 320 340\n"
                "400 420 440\n",
                encoding="ascii",
            )
            geoid = read_pgm_geoid(p)

            self.assertTrue(math.isclose(geoid.height(0, 90), 0.0, abs_tol=1e-12))
            self.assertTrue(math.isclose(geoid.height(180, 0), 60.0, abs_tol=1e-12))
            self.assertTrue(math.isclose(geoid.height(90, 45), 30.0, abs_tol=1e-12))

    def test_binary_pgm_big_endian_values(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tiny_bin.pgm"
            vals = [0, 10, 20, 30]
            payload = b"".join(v.to_bytes(2, "big") for v in vals)
            p.write_bytes(b"P5\n# Offset 1\n# Scale 0.1\n2 2\n65535\n" + payload)
            geoid = read_pgm_geoid(p)

            self.assertTrue(math.isclose(geoid.height(0, 90), 1.0, abs_tol=1e-12))
            self.assertTrue(math.isclose(geoid.geoid_value_at_grid(1, 1), 4.0, abs_tol=1e-12))


if __name__ == "__main__":
    unittest.main()
