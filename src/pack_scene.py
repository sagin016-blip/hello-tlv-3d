#!/usr/bin/env python3
# Pack scene.bin into scene.q.bin — same splats, ~45% smaller over the wire (GitHub Pages gzip).
#   * positions: float32 -> uint16 per axis, quantised inside each group's own bounding box
#     (project / plans / project ground keep ~1 mm steps; far city ground ~20 cm), stored as
#     byte planes (x lo, x hi, y lo, y hi, z lo, z hi) so gzip finds the redundancy
#   * colours: stored as 4 planes (r, g, b, a) instead of interleaved
#   * scale, rotation, meta, logo data: unchanged
# Writes the dequantisation table + packed size into scene.json ("qpos", "packed", "packed_bytes").
# Usage: python3 src/pack_scene.py            (run from the project root, after build_scene.py)
import json, os, sys, zlib
import numpy as np

D = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
meta = json.load(open(f'{D}/scene.json'))
N, NP = meta['count'], meta['nproj']
raw = open(f'{D}/scene.bin', 'rb').read()
o = 0
pos = np.frombuffer(raw, np.float32, N * 3, o).reshape(-1, 3).astype(np.float64); o += N * 12
scl = np.frombuffer(raw, np.uint8, N * 3, o); o += N * 3
qt = np.frombuffer(raw, np.uint8, N * 4, o); o += N * 4
rgba = np.frombuffer(raw, np.uint8, N * 4, o).reshape(-1, 4); o += N * 4
mt = np.frombuffer(raw, np.uint8, N * 4, o).reshape(-1, 4); o += N * 4
rest = raw[o:]
assert len(rest) == NP * 8, 'unexpected tail size'

grp = mt[:, 0].astype(np.int64)
G = int(grp.max()) + 1
lo = np.zeros((G, 3)); k = np.zeros((G, 3))
q = np.zeros((N, 3), np.uint16)
for g in range(G):
    idx = grp == g
    if not idx.any(): continue
    p = pos[idx]; l = p.min(0); h = p.max(0)
    kk = np.where(h > l, (h - l) / 65535.0, 0.0)
    lo[g], k[g] = l, kk
    q[idx] = np.where(kk > 0, np.round((p - l) / np.where(kk > 0, kk, 1)), 0).astype(np.uint16)

# verify round trip
dec = lo[grp] + q * k[grp]
err = np.abs(dec.astype(np.float32) - pos.astype(np.float32))
worst = {name: float(err[grp == gid].max()) for name, gid in meta['groups'].items() if (grp == gid).any()}
print('max position error per group (m):', {n: round(v, 4) for n, v in worst.items()})

planes = b''.join(q[:, a].astype('<u2').view(np.uint8).reshape(-1, 2)[:, b].tobytes() for a in range(3) for b in range(2))
out = planes + scl.tobytes() + qt.tobytes() + rgba.T.copy().tobytes() + mt.tobytes() + rest
open(f'{D}/scene.q.bin', 'wb').write(out)

meta['qpos'] = {'lo': lo.round(6).tolist(), 'k': k.tolist()}
meta['packed'] = 'scene.q.bin'
meta['packed_bytes'] = len(out)

# ---- progressive parts: the site starts after part 0 (+1) and streams the rest during the intro
#   part 0: the project + logo (first NP splats, order untouched — the logo data is indexed by them)
#   part 1..3: the city in rings around the project (0–500 m, 500–1200 m, beyond), original order inside a ring
# Each part has the same layout as scene.q.bin for its own splats; part 0 also carries the logo tail.
dist = np.hypot(pos[:, 0], pos[:, 2])
R = np.arange(NP, N)
RINGS = [(0, 500), (500, 1200), (1200, 1e12)]
order = [np.arange(NP)] + [R[(dist[R] >= a) & (dist[R] < b)] for a, b in RINGS]
def part_bytes(idx, tail=b''):
    qq = q[idx]
    pl = b''.join(qq[:, a].astype('<u2').view(np.uint8).reshape(-1, 2)[:, b].tobytes() for a in range(3) for b in range(2))
    return pl + scl.reshape(-1, 3)[idx].tobytes() + qt.reshape(-1, 4)[idx].tobytes() + rgba[idx].T.copy().tobytes() + mt[idx].tobytes() + tail
parts, start = [], 0
for i, idx in enumerate(order):
    b = part_bytes(idx, rest if i == 0 else b'')
    name = f'scene.part{i}.bin'
    open(f'{D}/{name}', 'wb').write(b)
    parts.append({'file': name, 'start': start, 'count': int(len(idx)), 'bytes': len(b)})
    print(f'  {name}: {len(idx):7d} splats · {len(b)/1e6:5.1f} MB raw · {len(zlib.compress(b, 6))/1e6:4.2f} MB gzip')
    start += len(idx)
assert start == N
meta['parts'] = parts
meta['parts_start_after'] = 2   # how many parts must arrive before the experience starts
json.dump(meta, open(f'{D}/scene.json', 'w'), indent=1, ensure_ascii=False)

import zlib
print(f'scene.bin   {len(raw)/1e6:.1f} MB raw · {len(zlib.compress(raw, 6))/1e6:.1f} MB gzip')
print(f'scene.q.bin {len(out)/1e6:.1f} MB raw · {len(zlib.compress(out, 6))/1e6:.1f} MB gzip')
