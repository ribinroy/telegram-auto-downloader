#!/usr/bin/env python3
"""The README's animated preview: 800 px, 10 fps, silent, looping WebP, from the rendered mp4.

    python3 make_webp.py downlee-demo.mp4 downlee-demo.webp

Encoded with Pillow from full decoded frames. ffmpeg's libwebp_anim writes partial frames whose
edges decode with block artifacts in some viewers.
"""
import subprocess
import sys

from PIL import Image

SRC, OUT = sys.argv[1:3]
W, H, FPS = 800, 450, 10
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", SRC, "-vf", f"fps={FPS},scale={W}:{H}:flags=lanczos",
                      "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], check=True, capture_output=True).stdout
n = len(raw) // (W * H * 3)
frames = [Image.frombytes("RGB", (W, H), raw[i * W * H * 3:(i + 1) * W * H * 3]) for i in range(n)]
frames[0].save(OUT, save_all=True, append_images=frames[1:], duration=1000 // FPS, loop=0,
               quality=60, method=4, minimize_size=False, allow_mixed=False)
print(f"{n} frames -> {OUT}")
