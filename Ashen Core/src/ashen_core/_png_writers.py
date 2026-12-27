# SPDX-License-Identifier: Apache-2.0
"""Bounded PNG delivery for ordered passes. Only the producer touches the trace."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter

from PIL import Image

from .output import save_png


def _save_new(path, rgb):
    """Publish a closed PNG without overwriting a file created since preflight."""
    start = perf_counter()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=path.parent, delete=False, suffix='.tmp')
    name = Path(tmp.name)
    try:
        with tmp:
            Image.fromarray(rgb).save(tmp, format='PNG')
        if os.name == 'nt':
            os.rename(name, path)  # Windows fails if the destination exists.
        else:
            os.link(name, path)  # Atomic create, same filesystem.
    finally:
        name.unlink(missing_ok=True)
    return perf_counter() - start


class PngWriters:
    """One context per render. submit takes ownership of a fresh RGB8 array."""

    def __init__(self, writers):
        if type(writers) is not int or not 0 <= writers <= 6:
            raise ValueError('Expected an integer writer count from 0 to 6')
        self.writers = writers
        self.pending = {}
        self.pool = None
        self.stats = dict(writers=writers, peak_pending=0, wait_s=0.0, drain_s=0.0)

    def __enter__(self):
        if self.writers:
            self.pool = ThreadPoolExecutor(self.writers, thread_name_prefix='ashen-png')
        return self

    def _collect(self, block):
        # Observe completions even if the oldest job is still writing.
        done, _ = wait(self.pending, timeout=None if block else 0, return_when=FIRST_COMPLETED)
        for future in done:
            frame = self.pending.pop(future)
            frame['save_s'] = future.result()

    def submit(self, path, rgb, frame):
        if not self.writers:
            start = perf_counter()
            save_png(path, rgb)
            frame['save_s'] = perf_counter() - start
            return
        start = perf_counter()
        if self.pending:
            self._collect(block=len(self.pending) >= 2*self.writers)
        self.stats['wait_s'] += perf_counter() - start
        self.pending[self.pool.submit(_save_new, path, rgb)] = frame
        self.stats['peak_pending'] = max(self.stats['peak_pending'], len(self.pending))

    def __exit__(self, exc_type, exc, tb):
        if self.pool is None:
            return
        start = perf_counter()
        try:
            if exc_type is None:
                while self.pending:
                    self._collect(block=True)
        finally:
            # Cancel work not yet started on failure. Never leave a running writer behind.
            self.pool.shutdown(wait=True, cancel_futures=True)
            self.pending.clear()
            self.stats['drain_s'] = perf_counter() - start
