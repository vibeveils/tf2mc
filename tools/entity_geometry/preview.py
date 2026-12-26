"""Render (depth-buffered, alpha-tested, like the GPU) every textured mob in mc_entity_geometry.txt the way mc_mob.cpp builds it (box UVs, mirror, part chain)."""
import sys, math, zipfile, io, re
import numpy as np
from PIL import Image
geo, jar, out = sys.argv[1], sys.argv[2], sys.argv[3]
only = sys.argv[4].split(',') if len(sys.argv) > 4 else None
Z = zipfile.ZipFile(jar); NAMES = set(Z.namelist())
models = []; cur = None
for line in open(geo):
    t = line.split('//')[0].split()
    if not t: continue
    k = t[0]
    if k == 'model': cur = {'ids': t[1:], 'h': 1, 'tex': {}, 'parts': []}; models.append(cur)
    elif cur is None: continue
    elif k == 'height': cur['h'] = float(t[1])
    elif k == 'tex': cur['tex'][int(t[1])] = (t[2], int(t[3]), int(t[4]))
    elif k == 'part':
        p = {'name': t[1], 'parent': t[2], 'pivot': [float(x) for x in t[3:6]], 'rot': [0, 0, 0], 'tex': 0, 'boxes': []}
        i = 6
        while i < len(t):
            if t[i] == 'rot': p['rot'] = [float(x) for x in t[i+1:i+4]]; i += 4
            elif t[i] == 'tex': p['tex'] = int(t[i+1]); i += 2
            else: i += 2
        cur['parts'].append(p)
    elif k == 'box':
        b = {'u': float(t[1]), 'v': float(t[2]), 'xyz': [float(x) for x in t[3:6]], 'whd': [float(x) for x in t[6:9]], 'inf': 0, 'mirror': 'mirror' in t}
        if 'inflate' in t: b['inf'] = float(t[t.index('inflate') + 1])
        cur['parts'][-1]['boxes'].append(b)
    elif k == 'end': cur = None
if only: models = [m for m in models if m['ids'][0] in only]
def mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) + (a[i][3] if j == 3 else 0) for j in range(4)] for i in range(3)]
def local(pv, rx, ry, rz):
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    Rx = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]; Ry = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]; Rz = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    m3 = lambda a, b: [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    r = m3(Rz, m3(Ry, Rx))
    return [r[i] + [pv[i]] for i in range(3)]
def app(m, p): return [m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3)]
def texture(path):
    for alt in path.split('|'):
        n = 'assets/minecraft/textures/' + alt + '.png'
        if n in NAMES:
            return np.asarray(Image.open(io.BytesIO(Z.read(n))).convert('RGBA')).astype(np.float32) / 255.0
    return None

SS = 2                      # supersampling
CELL = 220; COLS = 8; ROWS = (len(models) + COLS - 1) // COLS
yaw, pitch = math.radians(-35), math.radians(20)   # camera in front-left; models face -z
def view(p):   # model px (y down, front -z) -> camera: x right, y down, depth (larger = farther)
    X, Y, Zz = p[0], p[1] - 24, p[2]
    x1 = X * math.cos(yaw) + Zz * math.sin(yaw); z1 = -X * math.sin(yaw) + Zz * math.cos(yaw)
    y2 = Y * math.cos(pitch) - z1 * math.sin(pitch); z2 = Y * math.sin(pitch) + z1 * math.cos(pitch)
    return x1, y2, z2

def raster(img, zbuf, tri, uv, shade, tex):
    """Depth-tested, alpha-tested, perspective-free (orthographic) triangle fill with nearest sampling."""
    H, W = zbuf.shape
    (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = tri
    minx, maxx = max(int(math.floor(min(x0, x1, x2))), 0), min(int(math.ceil(max(x0, x1, x2))), W - 1)
    miny, maxy = max(int(math.floor(min(y0, y1, y2))), 0), min(int(math.ceil(max(y0, y1, y2))), H - 1)
    if minx > maxx or miny > maxy: return
    den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(den) < 1e-9: return
    xs, ys = np.meshgrid(np.arange(minx, maxx + 1) + 0.5, np.arange(miny, maxy + 1) + 0.5)
    a = ((y1 - y2) * (xs - x2) + (x2 - x1) * (ys - y2)) / den
    b = ((y2 - y0) * (xs - x2) + (x0 - x2) * (ys - y2)) / den
    c = 1 - a - b
    inside = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6)
    if not inside.any(): return
    z = a * z0 + b * z1 + c * z2
    u = a * uv[0][0] + b * uv[1][0] + c * uv[2][0]
    v = a * uv[0][1] + b * uv[1][1] + c * uv[2][1]
    th, tw = tex.shape[:2]
    ui = np.clip(np.floor(u).astype(int), 0, tw - 1); vi = np.clip(np.floor(v).astype(int), 0, th - 1)
    texel = tex[vi, ui]
    sub = zbuf[miny:maxy + 1, minx:maxx + 1]
    ok = inside & (texel[..., 3] >= 0.1) & (z < sub)          # $alphatestreference 0.1, depth test
    sub[ok] = z[ok]
    img[miny:maxy + 1, minx:maxx + 1][ok] = texel[..., :3][ok] * shade

sheet = np.zeros((CELL * ROWS, CELL * COLS, 3), np.float32); sheet[:] = (0.55, 0.7, 0.85)
labels = []
for mi, m in enumerate(models):
    ox, oy = (mi % COLS) * CELL, (mi // COLS) * CELL
    path, tw, th = m['tex'].get(0, ('', 64, 64))
    tex = texture(path)
    labels.append((ox + 6, oy + 4, m['ids'][0] + ('' if tex is not None else '  (NO TEX)')))
    if tex is None: continue
    ts = tex.shape[1] / tw
    world = []; quads = []
    names = [p['name'] for p in m['parts']]
    for pi, p in enumerate(m['parts']):
        L = local(p['pivot'], *p['rot'])
        par = names.index(p['parent']) if p['parent'] in names[:pi] else -1
        Wm = mul(world[par], L) if par >= 0 else L
        world.append(Wm)
        for b in p['boxes']:
            (x, y, z), (w, h, d), f = b['xyz'], b['whd'], b['inf']
            x0, x1, y0, y1, z0, z1 = x - f, x + w + f, y - f, y + h + f, z - f, z + d + f
            c = [view(app(Wm, [x1 if i & 1 else x0, y1 if i & 2 else y0, z1 if i & 4 else z0])) for i in range(8)]
            u, v = b['u'], b['v']
            # exactly mc_mob.cpp's face table
            F = [([0, 1, 3, 2], [u + d, v + d, u + d + w, v + d + h], .8), ([5, 4, 6, 7], [u + 2 * d + w, v + d, u + 2 * d + 2 * w, v + d + h], .8),
                 ([4, 0, 2, 6], [u, v + d, u + d, v + d + h], .6), ([1, 5, 7, 3], [u + d + w, v + d, u + 2 * d + w, v + d + h], .6),
                 ([4, 5, 1, 0], [u + d, v, u + d + w, v + d], 1.), ([2, 3, 7, 6], [u + d + w, v, u + d + 2 * w, v + d], .5)]
            if b['mirror']: F[2], F[3] = (F[2][0], F[3][1], F[2][2]), (F[3][0], F[2][1], F[3][2])
            st = [(0, 0), (1, 0), (1, 1), (0, 1)]
            for ci, r, sh in F:
                P = [c[i] for i in ci]
                UV = []
                for q in range(4):
                    s0 = 1 - st[q][0] if b['mirror'] else st[q][0]
                    UV.append(((r[0] + (r[2] - r[0]) * s0) * ts, (r[1] + (r[3] - r[1]) * st[q][1]) * ts))
                quads.append((P, UV, sh))
    allp = [p for q in quads for p in q[0]]
    if not allp: continue
    minx, maxx = min(p[0] for p in allp), max(p[0] for p in allp); miny, maxy = min(p[1] for p in allp), max(p[1] for p in allp)
    sc = min((CELL - 40) / max(1e-3, maxx - minx), (CELL - 40) / max(1e-3, maxy - miny)) * SS
    Wc, Hc = CELL * SS, (CELL - 24) * SS
    img = np.zeros((Hc, Wc, 3), np.float32); img[:] = (0.55, 0.7, 0.85)
    zb = np.full((Hc, Wc), np.inf, np.float32)
    cx, cy = Wc / 2 - (minx + maxx) / 2 * sc, Hc / 2 - (miny + maxy) / 2 * sc
    for P, UV, sh in quads:      # no culling: the material is $nocull, the depth buffer sorts it out
        S2 = [(cx + p[0] * sc, cy + p[1] * sc, p[2]) for p in P]
        raster(img, zb, (S2[0], S2[1], S2[2]), (UV[0], UV[1], UV[2]), sh, tex)
        raster(img, zb, (S2[0], S2[2], S2[3]), (UV[0], UV[2], UV[3]), sh, tex)
    small = np.asarray(Image.fromarray((img * 255).astype(np.uint8)).resize((CELL, CELL - 24), Image.BOX)).astype(np.float32) / 255
    sheet[oy + 24:oy + CELL, ox:ox + CELL] = small
out_img = Image.fromarray((np.clip(sheet, 0, 1) * 255).astype(np.uint8))
from PIL import ImageDraw
dr = ImageDraw.Draw(out_img)
for x, y, t in labels: dr.text((x, y), t, fill=(0, 0, 0))
out_img.save(out)
print(len(models), 'models')
