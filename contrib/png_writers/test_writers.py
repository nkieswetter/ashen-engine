# SPDX-License-Identifier: Apache-2.0
"""CPU-only development checks against this checkout, not an installed Core."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread, current_thread, enumerate as threads
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'Ashen Core' / 'src'))
from ashen_core import _png_writers as png, ordered_v1 as ordered


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'frame.png'
        self.rgb = np.arange(45, dtype='u1').reshape(3, 5, 3)
        self.renderer = SimpleNamespace(
            width=5, height=3, device={}, ctx=SimpleNamespace(enable_only=lambda flags: None),
            resolved=SimpleNamespace(use=lambda: None, clear=lambda depth: None,
                                     read=lambda **kwargs: self.rgb.tobytes()))
        self.pack = SimpleNamespace(version=1, prepare=(), stages=(self.draw,),
                                    bind=lambda host: None, samples=lambda k: (ordered.Sample(k),))

    def draw(self, sample):
        self.assertIs(current_thread(), self.producer)
        self.rgb[0, 0, 0] = int(sample.seconds)

    def render(self, jobs, **options):
        self.producer = current_thread()
        return ordered.render(self.renderer, self.pack, jobs, **options)

    def tearDown(self):
        self.assertEqual(list(self.root.rglob('*.tmp')), [])
        self.assertFalse(any(t.name.startswith('ashen-png') for t in threads()))

    def test_order_pixels_and_trace(self):
        expected = []
        for count in (0, 1, 2, 3, 4, 5, 6):
            jobs = [(k, self.root / str(count) / f'{k}.png') for k in reversed(range(15))]
            trace = self.render(jobs, **({} if count == 3 else {'writers': count}))
            self.assertEqual(trace['writer']['writers'], count)
            self.assertLessEqual(trace['writer']['peak_pending'], 2 * count)
            self.assertEqual([f['frame'] for f in trace['frames']], [k for k, _ in jobs])
            for frame, (k, path) in zip(trace['frames'], jobs, strict=True):
                self.assertGreaterEqual(frame['save_s'], 0)
                with Image.open(path) as im:
                    self.assertEqual(im.getpixel((0, 2))[0], k)
            files = [p.read_bytes() for _, p in jobs]
            if not count:
                expected = files
            self.assertEqual(files, expected)

    def test_zero_is_original_inline_save(self):
        def check(sample):
            if sample.seconds:
                self.assertTrue(self.path.is_file())
        self.pack.stages = (check,)
        with patch.object(png, 'ThreadPoolExecutor', side_effect=AssertionError), \
                patch.object(png, 'save_png', wraps=png.save_png) as save:
            self.render([(0, self.path), (1, self.root / 'next.png')], writers=0)
            self.assertEqual(save.call_count, 2)

    def test_invalid_count_before_binding(self):
        self.pack.bind = lambda h: self.fail('bound invalid request')
        for invalid in (-1, 7, True, 1.5, '3', None):
            with self.assertRaises(ValueError):
                self.render([(0, self.path)], writers=invalid)

    def test_last_writer_must_finish_before_success(self):
        entered, release, returned = Event(), Event(), Event()
        save, wait = png._save_new, png.wait
        errors = []
        def slow(*args):
            if not release.wait(5):
                raise TimeoutError('test timeout')
            return save(*args)
        def observe(futures, **kwargs):
            entered.set()
            return wait(futures, **kwargs)
        def produce():
            try:
                self.render([(0, self.path)])
                returned.set()
            except Exception as exc:
                errors.append(exc)
        with patch.object(png, '_save_new', slow), patch.object(png, 'wait', observe):
            producer = Thread(target=produce)
            producer.start()
            try:
                self.assertTrue(entered.wait(5))
                self.assertFalse(returned.is_set())
                self.assertFalse(self.path.exists())
            finally:
                release.set()
                producer.join(5)
        self.assertFalse(producer.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(returned.is_set())
        with Image.open(self.path) as im:
            np.testing.assert_array_equal(np.asarray(im), self.rgb[::-1])

    def test_partial_write_fails_during_drain(self):
        def fail(image, file, **kwargs):
            file.write(b'partial')
            raise OSError('disk full')
        with patch.object(Image.Image, 'save', fail), \
                self.assertRaisesRegex(OSError, 'disk full'):
            self.render([(0, self.path)])
        self.assertFalse(self.path.exists())

    def test_destination_created_after_preflight(self):
        self.pack.bind = lambda h: self.path.write_bytes(b'other owner')
        with self.assertRaises(FileExistsError):
            self.render([(0, self.path)])
        self.assertEqual(self.path.read_bytes(), b'other owner')

    def test_draw_failure_joins_active_writer(self):
        started = Event()
        save = png._save_new
        def writing(*args):
            started.set()
            return save(*args)
        def draw(sample):
            if sample.seconds:
                self.assertTrue(started.wait(5))
                raise RuntimeError('draw failed')
        self.pack.stages = (draw,)
        with patch.object(png, '_save_new', writing), self.assertRaisesRegex(RuntimeError, 'draw failed'):
            self.render([(0, self.path), (1, self.root / 'next.png')])
        with Image.open(self.path) as im:
            np.testing.assert_array_equal(np.asarray(im), self.rgb[::-1])

    def test_full_queue_blocks_and_propagates_error(self):
        release, blocked = Event(), Event()
        errors = []
        def fail(*args):
            if not release.wait(5):
                raise TimeoutError('test timeout')
            raise OSError('writer failed')
        def observe(futures, **kwargs):
            if kwargs['timeout'] is None:
                sizes.append(len(futures))
                blocked.set()
            return wait(futures, **kwargs)
        def produce():
            try:
                self.render([(k, self.root / f'{k}.png') for k in range(15)], writers=6)
            except Exception as exc:
                errors.append(exc)
        sizes, wait = [], png.wait
        with patch.object(png, '_save_new', fail), patch.object(png, 'wait', observe):
            producer = Thread(target=produce)
            producer.start()
            try:
                self.assertTrue(blocked.wait(5))
                self.assertTrue(producer.is_alive())
            finally:
                release.set()
                producer.join(5)
        self.assertFalse(producer.is_alive())
        self.assertEqual(sizes, [12])
        self.assertEqual([str(e) for e in errors], ['writer failed'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
