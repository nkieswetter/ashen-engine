# Parallel PNG delivery for ordered passes

This development change affects `ashen_core.ordered_v1.render` only. It leaves the stock scene renderer, `render_sequence`, sample accumulation, PNG compression, launchers, release manifests and verification code alone. These checks exercise a source checkout, not a verified release. They do not install anything or require a graphics context.

```python
from ashen_core.ordered_v1 import render

trace = render(renderer, pack, jobs)             # 3 writers
# For separate runs, always supply fresh output paths:
trace = render(renderer, pack, other_jobs, writers=6)
trace = render(renderer, pack, sync_jobs, writers=0)  # original inline save_png
```

The producer draws each sample, reads the display and resolves the RGB8 image as before. Only completed arrays go to the workers. Workers do not use OpenGL. File publication can be out of order; the returned frames and their timings remain in job order. Select zero if a pack reads the previous file during the next draw, resources are tight or the filesystem cannot publish in parallel. It uses the original synchronous writer, not a single background thread.

- **Memory:** at most twice the writer count in outstanding submissions, including active encoders. A full queue blocks the producer until a job completes. At 1920 × 1080, six RGB8 buffers (three writers) are 35.6 MiB; twelve (six writers) are 71.2 MiB. These are payload bounds, not process limits. Allow for the current producer frame, accumulation, Pillow buffers, thread stacks and the existing per-job plan and trace. Four times as many pixels require four times the payload space.
- **Failures:** the parallel path closes a same-directory temporary file before publishing it, without replacing an existing destination. On Windows it renames; elsewhere it requires hard links. A failed write raises on collection. On failure, the pool cancels work that has not started and waits for running jobs. Completed frames can remain. There is no silent retry or rollback. Use a fresh directory to retry. The synchronous path retains the original preflight and replacement semantics.
- **Completion:** the normal return path collects every outstanding result and joins the pool. A successful return means all files have been published, not that they have been forced to physical storage. Per-frame `save_s` overlaps other work. Measure elapsed time around `render`, not by summing frame times. `trace['writer']` reports count, peak outstanding submissions, producer collection time and final drain time.

## Reproduce

From the repository root with `$py` set to the absolute path of a trusted existing Core environment's Python, run in PowerShell:

```powershell
& $py -I -B .\contrib\png_writers\test_writers.py
& $py -I -B .\contrib\png_writers\benchmark.py --writers 0 default 6 6 default 0
```

To time an unmodified checkout separately, point the same script at its `Ashen Core` directory. `default` omits the new keyword and therefore also works on the parent revision:

```powershell
& $py -I -B .\contrib\png_writers\benchmark.py --core 'C:\path\to\baseline\Ashen Core' --writers default
```

The benchmark uses a deterministic synthetic framebuffer, one sample and 24 frames by default. It times the ordered loop through final publication, including synthetic frame generation, real accumulation and PNG saving. It checks every decoded pixel against the expected top-down RGB and reports a digest of the ordered PNG hashes outside the timer. Compare this digest across checkouts using the same dependencies. Temporary sequences are removed after each run. Use `--frames`, `--width` and `--height` to vary the workload. These timings are not a GPU or film benchmark.

## Example measurements

Windows 11 Home x64, Core i7-14650HX (16 cores / 24 logical processors), 64 GB RAM, CPython 3.14.11, NumPy 2.5.4, Pillow 13.0.0, ModernGL 5.13.0, glcontext 3.1.0. Default dimensions 1920 × 1080. Wall seconds, in run order:

| Checkout | Writers | Seconds |
|---|---|---:|
| Upstream `5a0eb6f` | original | 4.366 |
| Branch | 0 | 4.692 |
| Branch | 3 (default) | 1.479 |
| Branch | 6 | 1.434 |
| Branch | 6 | 1.384 |
| Branch | 3 (default) | 2.221 |
| Branch | 0 | 8.975 |

All seven sequence digests: `1de772dacb0762f59a76ff60328a943683d4370b0a8e11a152d8ae2d8007a46c`. Wall times varied substantially. Six writers used more CPU time than three in these trials. No assumption that more writers are better for every machine.

**Earlier film experiment, not a rerun of this branch:** Ashen Bridge rc6, 240 frames, 1920 × 1080 at 30 fps, eight samples, same laptop, NVIDIA GeForce RTX 4060 Laptop GPU, OpenGL 3.3.0 NVIDIA 621.14. Original 123.96 / 115.78 s; three-writer prototype 67.61 / 65.68 s. All 240 PNGs matched byte for byte. Peak process working sets ranged from 1004 to 1009 MiB. That prototype collected in submission order. This branch can collect any finished job and explicitly calls the original writer at zero. The synthetic benchmark above does not reproduce the Bridge scene or predict its speed. No graphics, Linux or full release checks were run on this branch.

New benchmark, tests and writer code: Apache-2.0, same as [Core](../../Ashen%20Core/LICENSE.txt). [Credits and notices](../../Ashen%20Core/NOTICES.md). No external assets or new dependencies.
