"""A tiny third-party pack test for Ashen ordered_v1. Run with python -I -B.
Original contribution by Mauricio Longo and Tony (AI collaborator), Greisson.
"""
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops
from ashen_core import Renderer, ordered_v1


class Marker:
    """Track the lifetime of an actual GL allocation without inspecting GL internals."""
    def __init__(self, context, value):
        self.buffer = context.buffer(bytes([value]))
        self.releases = 0

    def value(self):
        if self.releases:
            raise RuntimeError('released during drawing')
        return self.buffer.read()[0]

    def release(self):
        self.releases += 1
        self.buffer.release()


class Tiles:
    version = 1

    def __init__(self, blue, fail_bind=False):
        self.blue, self.fail_bind = blue, fail_bind
        self.prepare = (self.start,)
        self.stages = (self.field, self.corner)
        self.calls = []

    def samples(self, frame):
        return (ordered_v1.Sample(frame, dx=-.25), ordered_v1.Sample(frame, dx=.25))

    def bind(self, host):
        self.calls.append('bind')
        self.display = host.display
        self.markers = [Marker(host.context, self.blue)]
        host.keep(self.markers[0])
        if self.fail_bind:
            raise RuntimeError('bind interrupted')
        self.markers.append(Marker(host.context, 113))
        host.keep(self.markers[1])

    def start(self):
        self.calls.append('start')
        self.green = self.markers[1].value()

    def field(self, s):
        self.calls.append(('field', s.seconds, s.dx))
        self.display.use()
        self.display.clear(s.seconds / 255, 0, self.markers[0].value() / 255, 1)

    def corner(self, s):
        self.calls.append(('corner', s.seconds, s.dx))
        self.display.clear(0, (self.green + 8*s.dx) / 255, 0, 1, viewport=(0, 0, 3, 2))


class Compatibility(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.renderer = self.enterContext(Renderer(96, 54, shadow_size=64, samples=1))

    def check_pack(self, blue, tag, frames):
        pack = Tiles(blue)
        jobs = [(k, self.root / f'{tag}-{k}.png') for k in frames]
        ordered_v1.render(self.renderer, pack, jobs)
        self.assertEqual([m.releases for m in pack.markers], [1, 1])
        expected = [(stage, k, dx) for k in frames for dx in (-.25, .25)
                    for stage in ('field', 'corner')]
        self.assertEqual(pack.calls, ['bind', 'start', *expected])
        pixels = []
        for k, path in jobs:
            with Image.open(path) as im:
                self.assertEqual((im.format, im.mode, im.size), ('PNG', 'RGB', (96, 54)))
                want = Image.new('RGB', im.size, (k, 0, blue))
                want.paste((0, 113, 0), (0, 52, 3, 54))
                self.assertIsNone(ImageChops.difference(im, want).getbbox())
                pixels.append(im.tobytes())
        self.assertEqual(self.renderer.ctx.error, 'GL_NO_ERROR')
        return pixels

    def test_rebind_after_unrelated_pack(self):
        first = self.check_pack(73, 'a', [19, 7])
        self.check_pack(211, 'b', [7])
        again = self.check_pack(73, 'again', [7, 19])
        self.assertEqual(first, again[::-1])

    def test_partial_binding_is_released_and_renderer_reusable(self):
        bad = Tiles(73, fail_bind=True)
        path = self.root / 'failed.png'
        with self.assertRaisesRegex(RuntimeError, 'bind interrupted'):
            ordered_v1.render(self.renderer, bad, [(7, path)])
        self.assertEqual(bad.calls, ['bind'])
        self.assertEqual(bad.markers[0].releases, 1)
        self.assertFalse(path.exists())
        self.check_pack(211, 'recovered', [7])


if __name__ == '__main__':
    unittest.main(verbosity=2)
