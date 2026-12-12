#!/usr/bin/env python3
"""Generate printable 40 mm ArUco stickers, dictionary DICT_4X4_50."""
from pathlib import Path
import cv2
import numpy as np

dictionary=cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
out=Path.home()/"iris_markers"
out.mkdir(exist_ok=True)
# SVG preserves printed dimensions; white border is outside the 40 mm black square.
for i in range(5):
    img=cv2.aruco.generateImageMarker(dictionary,i,6)
    cells=[]
    for y in range(6):
        for x in range(6):
            if img[y,x]==0:
                cells.append(f'<rect x="{x}" y="{y}" width="1" height="1" fill="black"/>')
    svg='<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="65mm" viewBox="-1.5 -1.5 9 9.75"><rect x="-1.5" y="-1.5" width="9" height="9.75" fill="white"/>'+''.join(cells)+f'<text x="3" y="7.5" font-size=".65" text-anchor="middle">IRIS {i}</text></svg>'
    (out/f"marker_{i}.svg").write_text(svg)
# A4 print sheet; each marker is exactly 40mm, separated by white quiet zones.
parts=['<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" viewBox="0 0 210 297"><rect width="210" height="297" fill="white"/><text x="105" y="14" font-size="5" text-anchor="middle">MB-IRIS | Print actual size (100%)</text>']
for i in range(5):
    img=cv2.aruco.generateImageMarker(dictionary,i,6)
    ox=25+(i%2)*100
    oy=30+(i//2)*80
    parts.append(f'<g transform="translate({ox} {oy}) scale({40/6})">')
    for y in range(6):
        for x in range(6):
            if img[y,x]==0:
                parts.append(f'<rect x="{x}" y="{y}" width="1" height="1" fill="black"/>')
    parts.append(f'</g><text x="{ox+20}" y="{oy+48}" font-size="4" text-anchor="middle">Marker {i}</text>')
parts.append('<path d="M 25 280 H 65" stroke="black"/><text x="45" y="287" font-size="4" text-anchor="middle">40 mm check</text></svg>')
(out/"print_all.svg").write_text("".join(parts))
print(out/"print_all.svg")
