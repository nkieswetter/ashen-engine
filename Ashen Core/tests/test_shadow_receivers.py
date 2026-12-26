"""Image-space witnesses for self-shadowing, thin blockers and moving views."""
import unittest

import numpy as np

from ashen_core import Camera, Material, Mesh, Renderer, Scene, Sun, box, triangles


def sample_grid(image, camera, x_values, y_values, z=0):
    """Project world-space witness points safely inside a known surface."""
    height, width = image.shape[:2]
    x, y = np.meshgrid(x_values, y_values)
    points = np.column_stack((x.ravel(), y.ravel(), np.full(x.size, z), np.ones(x.size)))
    clip = points @ camera.matrix(width / height).T
    uv = clip[:, :2] / clip[:, 3, None] * 0.5 + 0.5
    if not np.all((uv > 0) & (uv < 1)):
        raise AssertionError("witness outside the camera")
    columns = (uv[:, 0] * width).astype(int)
    rows = ((1 - uv[:, 1]) * height).astype(int)
    return image[rows, columns]


class ReceiverShadowTests(unittest.TestCase):
    def test_lit_floor_and_cast_contact(self):
        # A floor that casts nothing lies partly beyond the fitted caster depth.
        for floor_casts in (True, False):
            with self.subTest(floor_casts=floor_casts):
                world = Scene(sun=Sun((-1, -.5, .8)))
                world.add(box(9, 9, .2), Material("#927b60"), (0, 0, -.2), casts_shadow=floor_casts)
                world.add(box(2, 2, 2), Material("#af8058"))
                camera = Camera.look_at((5, -7, 4), (0, 0, 1))
                with Renderer(640, 360, shadow_size=1536) as renderer:
                    on = renderer.render(world, camera)
                    off = renderer.render(world, camera, shadows=False)
                difference = (off.astype(int) - on.astype(int)).max(axis=2)
                well_lit = sample_grid(difference, camera, np.linspace(-2.7, 1.4, 57),
                                       np.linspace(-2.8, -1.7, 23))
                self.assertLessEqual(np.mean(well_lit > 2), .005, "false shadows on the open floor")
                for x in [np.linspace(1.05, 1.14, 9), np.linspace(1.65, 2.1, 9)]:
                    shadow = sample_grid(difference, camera, x, np.linspace(-.35, .35, 11))
                    self.assertGreater(np.mean(shadow > 30), .98, "lost cast shadow or contact")

    def test_tilted_receiver_in_moving_camera(self):
        world = Scene(sun=Sun((-1, -.4, .33)))
        vertices = [(-3, -3, -.6), (3, -3, .6), (3, 3, .6), (-3, 3, -.6)]
        world.add(triangles(vertices, [(0, 1, 2), (0, 2, 3)]), Material("#ab8561"))
        for size in (384, 1536):
            with Renderer(320, 192, shadow_size=size) as renderer:
                for distance in (6, 6.06, 10):
                    with self.subTest(size=size, distance=distance):
                        camera = Camera.look_at((2, -distance, distance * .7), (0, 0, 0))
                        on = renderer.render(world, camera)
                        off = renderer.render(world, camera, shadows=False)
                        delta = np.abs(on.astype(int) - off.astype(int)).max(axis=2)
                        self.assertLessEqual(np.count_nonzero(delta > 2), 12,
                                             "isolated planar mesh cannot shadow itself")

    def test_thin_casters_and_open_gap(self):
        world = Scene(sun=Sun((-1, -.02, .5)))
        grey = Material("#aaa298")
        world.add(box(6, 6, .1), grey, (0, 0, -.1))
        for y in (-.9, .9):
            world.add(box(.10, 1.15, .32), grey, (0, y, 0))
        camera = Camera.look_at((0, -.1, 6), (0, 0, 0))
        with Renderer(512, 512, shadow_size=1024) as renderer:
            on = renderer.render(world, camera)
            off = renderer.render(world, camera, shadows=False)
        delta = (off.astype(int) - on.astype(int)).max(axis=2)
        for y in (-.9, .9):
            # Start near the 5 cm half-width. The far edge is 69 cm from the centre.
            umbra = sample_grid(delta, camera, np.linspace(.075, .64, 40),
                                np.linspace(y - .28, y + .28, 16))
            self.assertGreater(np.mean(umbra > 20), .99, "light leaked behind the thin wall")
        gap = sample_grid(delta, camera, np.linspace(.075, .64, 32), np.linspace(-.2, .2, 16))
        self.assertLessEqual(np.max(gap), 2, "shadow filled the real opening")

    def test_smooth_trough_facet_joins(self):
        # The sun rises faster than even the steepest side of this open trough.
        # Every point sees the light, including directly across its mesh edges.
        x = np.linspace(-2, 2, 11)
        vertices = np.array([(v, y, .22*v*v) for v in x for y in (-2., 2.)])
        normals = np.array([(-.44*v, 0, 1.) for v in x for _ in range(2)])
        indices = []
        for left in range(0, len(vertices)-2, 2):
            indices.extend((left, left+2, left+3, left, left+3, left+1))
        world = Scene(sun=Sun((-1, -.35, 1.2)))
        world.add(Mesh(vertices[indices], normals[indices]), Material("#af8058"))
        camera = Camera.look_at((0, -5, 4), (0, 0, .2))
        with Renderer(480, 300, shadow_size=256) as renderer:
            on = renderer.render(world, camera)
            off = renderer.render(world, camera, shadows=False)
        delta = np.abs(on.astype(int)-off.astype(int)).max(axis=2)
        self.assertLessEqual(np.count_nonzero(delta > 2), 12,
                             "false shadows follow curved receiver facet joins")
