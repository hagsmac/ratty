#!/usr/bin/env python3
"""x3dshot: show an X3D scene in Ratty as rendered by *our* engine, x3d.wgpu.

x3d-view renders PNG frames headlessly (shaders, PBR, IBL, ROUTE-driven animation:
everything the Blender -> GLB path loses); x3dshot sends them with the Kitty graphics
protocol, which Ratty supports. One frame = a still; many frames along `--time` = a loop.

    python3 x3dshot.py scene.x3d                          # a still
    python3 x3dshot.py scene.x3d --frames 48 --span 8     # 8 s of animation as a loop
    python3 x3dshot.py scene.x3d --frames 24 -- --bloom 0.6 --tone-map aces   # pass x3d-view flags

Needs `x3d-view` (cargo install --path crates/x3d-render in x3d.wgpu) on PATH or in $X3D_VIEW.
Frames are cached in ~/.cache/x3dshot by scene content + options. Press Enter (or Ctrl-C) to stop.
"""
import argparse
import base64
import concurrent.futures as cf
import hashlib
import os
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

X3D_VIEW = os.environ.get("X3D_VIEW", "x3d-view")
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "x3dshot"
IMAGE_ID = 7031  # one Kitty image id, re-sent at the same cell each frame (Ratty replaces it in place)
CHUNK = 4096
CELL_ASPECT = 0.5  # cell width / cell height, roughly, for a monospace font


def out(s):
    sys.stdout.write(s)
    sys.stdout.flush()


def kitty_frame(png: bytes, cols: int, rows: int):
    """Transmit-and-place (a=T): replaces the previous frame anchored at this cell."""
    data = base64.b64encode(png).decode()
    chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [""]
    parts = []
    for i, chunk in enumerate(chunks):
        more = int(i < len(chunks) - 1)
        head = f"a=T,f=100,i={IMAGE_ID},c={cols},r={rows},q=2,m={more}" if i == 0 else f"m={more}"
        parts.append(f"\x1b_G{head};{chunk}\x1b\\")
    return "".join(parts)


def render(scene: Path, t: float, size: str, extra, dest: Path) -> Path:
    if not dest.exists():
        tmp = dest.with_suffix(".tmp.png")
        subprocess.run([X3D_VIEW, "render", str(scene), "-o", str(tmp), "--size", size, "--time", f"{t:.4f}", *extra],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        tmp.rename(dest)
    return dest


def stop_requested() -> bool:
    return sys.stdin.isatty() and bool(select.select([sys.stdin], [], [], 0)[0])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scene", type=Path)
    ap.add_argument("--frames", type=int, default=1, help="1 = a still")
    ap.add_argument("--span", type=float, default=6.0, help="seconds of scene time the frames cover")
    ap.add_argument("--start", type=float, default=0.0, help="scene time of the first frame")
    ap.add_argument("--fps", type=float, default=8.0)
    ap.add_argument("--size", default="512x320", help="render size; smaller = faster playback")
    ap.add_argument("--jobs", type=int, default=3, help="x3d-view processes rendering at once")
    ap.add_argument("--loops", type=int, default=0, help="0 = until Enter")
    ap.add_argument("extra", nargs="*", help="after --: flags passed to x3d-view render")
    a = ap.parse_args()

    if not shutil.which(X3D_VIEW) and not Path(X3D_VIEW).exists():
        sys.exit(f"x3dshot: {X3D_VIEW} not found (set X3D_VIEW=/path/to/x3d-view)")
    scene = a.scene.resolve()
    key = hashlib.sha256(scene.read_bytes() + repr((a.size, a.extra)).encode()).hexdigest()[:16]
    cache = CACHE / f"{scene.stem}-{key}"
    cache.mkdir(parents=True, exist_ok=True)
    n = max(1, a.frames)
    times = [a.start + a.span * k / n for k in range(n)]

    # Layout: title on row 1, image anchored at row 2, column 1, as wide as the terminal allows.
    w, h = (int(v) for v in a.size.lower().split("x"))
    tcols, trows = shutil.get_terminal_size()
    cols = max(8, tcols - 2)
    rows = max(4, min(trows - 3, round(cols * (h / w) * CELL_ASPECT)))
    cols = min(cols, round(rows / ((h / w) * CELL_ASPECT)))
    out("\x1b[2J\x1b[H\x1b[?25l")
    title = f"x3dshot · {scene.name} · x3d.wgpu"
    out(f"\x1b[1;33m{title}\x1b[0m  rendering {n} frame{'s' * (n > 1)} at {a.size}…")

    frames = [None] * n
    try:
        with cf.ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
            futs = {pool.submit(render, scene, t, a.size, a.extra, cache / f"f{k:04d}.png"): k
                    for k, t in enumerate(times)}
            shown = False
            for fut in cf.as_completed(futs):
                k = futs[fut]
                frames[k] = fut.result().read_bytes()
                done = sum(f is not None for f in frames)
                out(f"\x1b[1;1H\x1b[2K\x1b[1;33m{title}\x1b[0m  rendered {done}/{n}")
                if not shown and frames[0] is not None:  # first frame on screen as soon as it exists
                    out("\x1b[2;1H" + kitty_frame(frames[0], cols, rows))
                    shown = True

        span = f"t={a.start:g}…{a.start + a.span:g}s" if n > 1 else f"t={a.start:g}s"
        out(f"\x1b[1;1H\x1b[2K\x1b[1;33m{title}\x1b[0m  {n} frame{'s' * (n > 1)}, {span}"
            f"{', ' + format(a.fps, 'g') + ' fps' if n > 1 else ''}  ·  Enter to stop")
        loop = 0
        while n > 1 and (a.loops == 0 or loop < a.loops) and not stop_requested():
            for png in frames:
                t0 = time.monotonic()
                out("\x1b[2;1H" + kitty_frame(png, cols, rows))
                if stop_requested():
                    break
                time.sleep(max(0.0, 1 / a.fps - (time.monotonic() - t0)))
            loop += 1
        if n == 1 and a.loops == 0:
            input()
    except KeyboardInterrupt:
        pass
    finally:
        out(f"\x1b_Ga=d,i={IMAGE_ID},q=2\x1b\\\x1b[?25h\x1b[{rows + 3};1H")


if __name__ == "__main__":
    main()
