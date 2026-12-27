# Modified: overlap bounded PNG writes with ordered rendering.
"""Optional ordered passes for trusted packs. ABI 1, single-sample RGB8 display."""
from contextlib import ExitStack
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from time import perf_counter
from typing import Callable, Protocol

import moderngl as gl
import numpy as np
from .renderer import Renderer
from ._png_writers import PngWriters

VERSION = 1


@dataclass(frozen=True)
class Sample:
    seconds: float
    dx: float = 0
    dy: float = 0

    def __post_init__(self):
        if self.seconds < 0 or not all(map(isfinite, (self.seconds, self.dx, self.dy))):
            raise ValueError("Expected non-negative time and finite time and offsets")


@dataclass(frozen=True)
class Host:
    context: gl.Context
    display: gl.Framebuffer
    keep: Callable  # keep(resource) registers release and returns resource


class Pack(Protocol):
    version: int
    prepare: tuple[Callable[[], None], ...]
    stages: tuple[Callable[[Sample], None], ...]

    def bind(self, host: Host) -> None: ...
    def samples(self, frame: int) -> tuple[Sample, ...]: ...


def _reset(renderer):
    # Restore the state used by the stock Renderer and this contract.
    c, dst = renderer.ctx, renderer.resolved
    dst.use()
    dst.color_mask = (True, True, True, True)
    dst.depth_mask = True
    c.viewport = (0, 0, renderer.width, renderer.height)
    c.scissor = None
    c.enable_only(0)
    c.depth_func = '<'
    c.blend_func = gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA


def render(renderer: Renderer, pack: Pack, jobs, *, writers=3):
    """Draw in order, returning a trace after all PNGs have been published.

    Use writers=0 for the original synchronous path, e.g. if a stage reads
    the previous frame's PNG. With 1–6 writers, files may appear out of order.
    """
    output = PngWriters(writers)
    if pack.version != VERSION:
        raise ValueError("Expected ordered pass version 1")
    init, draw = tuple(pack.prepare), tuple(pack.stages)
    names = [getattr(f, '__name__', '') for f in init+draw]
    if not draw or not all(names) or len(set(names)) != len(names) or not all(map(callable, init+draw)):
        raise ValueError("Use unique, named stages and at least one sample stage")
    plan, paths = [], set()
    for k, path in jobs:
        path = Path(path).resolve()
        if type(k) is not int or k < 0 or path.suffix.lower() != '.png':
            raise ValueError("Expected a non-negative frame number and PNG path")
        if path in paths or path.exists():
            raise FileExistsError(path)
        paths.add(path)
        samples = tuple(pack.samples(k))
        if not samples or not all(isinstance(s, Sample) for s in samples):
            raise ValueError("Expected a non-empty Sample sequence")
        plan.append((k, path, samples))
    if not plan:
        raise ValueError("No frames requested")
    trace = dict(device=renderer.device, setup={}, frames=[])
    display = renderer.resolved
    with ExitStack() as stack:
        def keep(resource):
            stack.callback(resource.release)
            return resource

        _reset(renderer)
        try:
            pack.bind(Host(renderer.ctx, display, keep))
            for stage in init:
                start = perf_counter()
                stage()
                trace['setup'][stage.__name__] = perf_counter()-start
            stack.enter_context(output)
            for k, path, samples in plan:
                start = perf_counter()
                acc = np.zeros((renderer.height, renderer.width, 3), dtype=np.float32)
                steps = []
                for s in samples:
                    display.use()
                    display.clear(depth=1)
                    step = dict(t=s.seconds, dx=s.dx, dy=s.dy, stages=[])
                    for stage in draw:
                        stage(s)
                        step['stages'].append(stage.__name__)
                    display.use()
                    raw = display.read(components=3, alignment=1)
                    acc += np.frombuffer(raw, dtype='u1').reshape(acc.shape)[::-1]
                    steps.append(step)
                rgb = (acc/len(samples)+.5).astype('uint8')
                drawn = perf_counter()
                frame = dict(frame=k, png=path.name, samples=steps, draw_s=drawn-start)
                output.submit(path, rgb, frame)
                trace['frames'].append(frame)
        finally:
            _reset(renderer)
    trace['writer'] = output.stats
    return trace
