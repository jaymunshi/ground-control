"""RGB565 thumbnail bytes from Hyper-V -> PNG.  raw2png.py in.raw out.png width height"""
import sys
import numpy as np
from PIL import Image
src, out, w, h = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
a = np.fromfile(src, dtype="<u2")
assert a.size >= w * h, f"got {a.size} pixels, need {w*h}"
a = a[: w * h].reshape(h, w)
rgb = np.dstack((((a >> 11) & 31) * 255 // 31, ((a >> 5) & 63) * 255 // 63, (a & 31) * 255 // 31)).astype(np.uint8)
Image.fromarray(rgb).save(out)
print("saved", out)
