import math
import unittest

from h85convert.core import (
    PointRecord,
    fit_height_model,
    predict_points,
    idw_egm,
    convex_hull,
    point_to_polygon_distance,
)


class CoreTests(unittest.TestCase):
    def test_plane_fit_recovers_known_residual_surface(self):
        controls = [
            PointRecord("A", 0.0, 0.0, 100.0, h85=90.10, n_egm=10.0),
            PointRecord("B", 1000.0, 0.0, 100.0, h85=90.20, n_egm=10.0),
            PointRecord("C", 0.0, 1000.0, 100.0, h85=90.30, n_egm=10.0),
            PointRecord("D", 1000.0, 1000.0, 100.0, h85=90.40, n_egm=10.0),
        ]

        model = fit_height_model(controls)

        # residual = H85 - (h - N) = 0.1 + 0.0001*x + 0.0002*y
        self.assertTrue(math.isclose(model.plane.a, 0.0001, abs_tol=1e-10))
        self.assertTrue(math.isclose(model.plane.b, 0.0002, abs_tol=1e-10))
        self.assertTrue(math.isclose(model.plane.c, 0.1, abs_tol=1e-10))
        self.assertEqual(model.diagnostics["control_count"], 4)
        self.assertEqual(model.diagnostics["hull_area"], 1_000_000.0)

    def test_outside_prediction_blends_plane_toward_mean_and_clamps(self):
        controls = [
            PointRecord("A", 0.0, 0.0, 100.0, h85=90.00, n_egm=10.0),
            PointRecord("B", 1000.0, 0.0, 100.0, h85=90.10, n_egm=10.0),
            PointRecord("C", 0.0, 1000.0, h=100.0, h85=90.00, n_egm=10.0),
            PointRecord("D", 1000.0, 1000.0, h=100.0, h85=90.10, n_egm=10.0),
        ]
        model = fit_height_model(controls, decay_distance=10000.0, clamp_margin=0.02)
        point = PointRecord("P", 1500.0, 500.0, 100.0, n_egm=10.0)

        result = predict_points([point], model)[0]

        self.assertFalse(result["inside_hull"])
        self.assertGreater(result["outside_distance"], 0)
        self.assertGreater(result["weight_plane"], 0)
        self.assertLess(result["weight_plane"], 1)
        # raw plane correction would be about 0.30; final correction is limited to max residual + margin = 0.12
        self.assertTrue(math.isclose(result["correction_final"], 0.12, abs_tol=1e-9))
        self.assertIn(result["reliability"], {"低", "较低"})

    def test_idw_egm_interpolates_nearest_grid_values(self):
        grid = [
            (0.0, 0.0, 10.0),
            (10.0, 0.0, 20.0),
            (0.0, 10.0, 20.0),
            (10.0, 10.0, 30.0),
        ]

        self.assertEqual(idw_egm(0.0, 0.0, grid), 10.0)
        self.assertTrue(math.isclose(idw_egm(5.0, 5.0, grid), 20.0, abs_tol=1e-9))

    def test_convex_hull_distance_for_inside_and_outside_points(self):
        hull = convex_hull([(0, 0), (1, 0), (1, 1), (0, 1)])

        self.assertEqual(point_to_polygon_distance((0.5, 0.5), hull), 0.0)
        self.assertTrue(math.isclose(point_to_polygon_distance((2.0, 0.5), hull), 1.0, abs_tol=1e-12))


if __name__ == "__main__":
    unittest.main()
