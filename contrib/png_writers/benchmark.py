# SPDX-License-Identifier: Apache-2.0
"""CPU-only ordered-pass benchmark: synthetic readback, real accumulation and PNGs."""
import argparse
import hashlib
from importlib.metadata import version
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time
from types import SimpleNamespace

import numpy as np
from PIL import Image


class Replay:
    """Stand in for a framebuffer without creating a graphics context."""

    def __init__(self, width, height):
        # A smooth field with repeatable fine detail. No film assets or downloads.
        y, x = np.ogrid[:height, :width]
        self.base = np.random.default_rng(73).integers(0, 16, (height, width, 3), dtype=np.uint8)
        self.base[:, :, 0] += (x * 200 // width).astype('u1')
        self.base[:, :, 1] += (y * 200 // height).astype('u1')
        self.base[:, :, 2] += ((x + y) * 200 // (width + height)).astype('u1')

    def use(self):
        pass

    def clear(self, depth):
        pass

    def read(self, components, alignment):
        return self.pixels

    def draw(self, sample):
        self.pixels = np.roll(self.base, int(sample.seconds), axis=1).tobytes()


def run(args):
    src = args.core.resolve() / 'src'
    if not (src / 'ashen_core' / 'ordered_v1.py').is_file():
        raise SystemExit('Expected the Ashen Core source folder')
    sys.path.insert(0, str(src))
    from ashen_core import ordered_v1 as ordered
    if Path(ordered.__file__).resolve() != src / 'ashen_core' / 'ordered_v1.py':
        raise RuntimeError('Wrong ordered pass module')
    display = Replay(args.width, args.height)
    renderer = SimpleNamespace(width=args.width, height=args.height, device={}, resolved=display,
                               ctx=SimpleNamespace(enable_only=lambda flags: None))
    pack = SimpleNamespace(version=1, prepare=(), stages=(display.draw,), bind=lambda host: None,
                           samples=lambda k: (ordered.Sample(k),))
    print(platform.platform(), platform.processor(), platform.python_version(),
          {key: version(key) for key in ('numpy', 'pillow', 'moderngl', 'glcontext')})
    print(f'{args.frames} frames, {args.width}x{args.height}, 1 sample, synthetic CPU replay')
    reference = None
    for writers in args.writers:
        with TemporaryDirectory() as directory:
            jobs = [(k, Path(directory) / f'{k:06d}.png') for k in range(args.frames)]
            options = {} if writers == 'default' else {'writers': int(writers)}
            start, cpu = perf_counter(), process_time()
            trace = ordered.render(renderer, pack, jobs, **options)
            elapsed, work = perf_counter() - start, process_time() - cpu
            # No file checks, hashing or directory cleanup inside the clock.
            if [f['frame'] for f in trace['frames']] != list(range(args.frames)):
                raise RuntimeError('Incorrect frame order')
            digest = hashlib.sha256()
            for k, path in jobs:
                digest.update(hashlib.sha256(path.read_bytes()).digest())
                with Image.open(path) as im:
                    np.testing.assert_array_equal(np.asarray(im), np.roll(display.base, k, axis=1)[::-1])
            if reference is None:
                reference = digest.digest()
            if reference != digest.digest():
                raise RuntimeError('PNG bytes differ between runs')
            print(f'writers={writers} wall={elapsed:.3f}s cpu={work:.3f}s',
                  trace.get('writer', {}), 'sequence_sha256=' + digest.hexdigest(), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core', type=Path, default=Path(__file__).resolve().parents[2] / 'Ashen Core')
    parser.add_argument('--frames', type=int, default=24)
    parser.add_argument('--width', type=int, default=1920)
    parser.add_argument('--height', type=int, default=1080)
    parser.add_argument('--writers', nargs='+', choices=['default', *map(str, range(7))],
                        default=['0', 'default', '6'])
    args = parser.parse_args()
    if min(args.width, args.height, args.frames) < 1:
        parser.error('Dimensions and frame count must be positive')
    run(args)
