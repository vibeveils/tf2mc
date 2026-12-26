#!/usr/bin/env python3
"""Writes maps/mc_world.bsp directly - no Valve map compilers (vbsp/vvis/vrad) needed.

mc_world is a single sealed sky box: the Minecraft world itself is collision/rendering done by
TF2MC at runtime, the BSP only has to give the engine a huge empty, valid interior plus the
entities (team spawns, tf_gamerules, fog, sun). That is simple enough to emit by hand:

  * 6 axial wall brushes (CONTENTS_SOLID) around an empty interior of +-HALF units
  * a 6-node BSP tree (one node per inner wall plane), 6 solid leaves + 1 empty leaf
  * 6 sky faces (TOOLS/TOOLSSKYBOX, SURF_SKY | SURF_NOLIGHT) on the nodes / in the empty leaf
  * 1 visibility cluster, 2 areas, one ambient light sample so models are lit
  * entities read from maps/src/mc_world.vmf (so Hammer edits still flow through)

Usage: python3 tools/make_mc_world_bsp.py [mod_dir]      (default: game/mod_tf next to this repo)
Layouts follow src/public/bspfile.h (BSP version 20, as TF2 / Source SDK 2013 multiplayer).
"""
import os, re, struct, sys

HALF = 16000           # empty interior is [-HALF, HALF]^3 (matches maps/src/mc_world.vmf)
WALL = 64              # wall thickness; outer extent HALF + WALL = 16064 (< MAX_COORD 16384)
SKY = "TOOLS/TOOLSSKYBOX"

CONTENTS_SOLID = 0x1
SURF_SKY, SURF_NOLIGHT = 0x4, 0x400
HEADER_LUMPS = 64
L = dict(ENTITIES=0, PLANES=1, TEXDATA=2, VERTEXES=3, VISIBILITY=4, NODES=5, TEXINFO=6, FACES=7, LIGHTING=8,
         OCCLUSION=9, LEAFS=10, EDGES=12, SURFEDGES=13, MODELS=14, LEAFFACES=16, LEAFBRUSHES=17, BRUSHES=18,
         BRUSHSIDES=19, AREAS=20, AREAPORTALS=21, ORIGINALFACES=27, GAME_LUMP=35, PAKFILE=40,
         TEXDATA_STRING_DATA=43, TEXDATA_STRING_TABLE=44, LEAF_AMBIENT_INDEX=52, LEAF_AMBIENT_LIGHTING=56)
VERSIONS = {L['LIGHTING']: 1, L['FACES']: 1, L['OCCLUSION']: 2, L['LEAFS']: 1, L['LEAF_AMBIENT_LIGHTING']: 1}


def vmf_entities(path):
    """Top-level 'entity' blocks of a VMF as lists of (key, value); sub-blocks (editor, connections) dropped."""
    text = open(path, encoding="utf-8", errors="replace").read()
    toks = [m.group(1) if m.group(1) is not None else m.group(0)
            for m in re.finditer(r'"((?:[^"\\]|\\.)*)"|[{}]|[^\s{}"]+', text)]
    pos = 0
    def block():                       # after '{': returns (pairs, children)
        nonlocal pos
        pairs, kids = [], []
        while pos < len(toks) and toks[pos] != "}":
            t = toks[pos]
            if pos + 1 < len(toks) and toks[pos + 1] == "{":
                pos += 2
                kids.append((t, block()))
            else:
                pairs.append((t, toks[pos + 1])); pos += 2
        pos += 1
        return pairs, kids
    ents = []
    while pos < len(toks):
        name = toks[pos]
        if pos + 1 < len(toks) and toks[pos + 1] == "{":
            pos += 2
            pairs, _ = block()
            if name in ("entity", "world"):
                ents.append([(k, v) for k, v in pairs if k != "id"])
        else:
            pos += 1
    return ents


class Planes:
    """Planes in pairs like vbsp: even index = axis-positive normal, odd = its negation."""
    def __init__(self):
        self.list, self.index = [], {}

    def get(self, axis, sign, dist):
        # plane: normal = sign * e_axis, dist  ->  stored pair (e_axis, sign*dist) / (-e_axis, -sign*dist)
        key = (axis, dist * sign)
        if key not in self.index:
            self.index[key] = len(self.list)
            n = [0.0, 0.0, 0.0]; n[axis] = 1.0
            self.list.append((tuple(n), float(dist * sign), axis))
            m = [0.0, 0.0, 0.0]; m[axis] = -1.0
            self.list.append((tuple(m), float(-dist * sign), axis))
        return self.index[key] + (0 if sign > 0 else 1)


def build(mod_dir):
    vmf = os.path.join(mod_dir, "maps", "src", "mc_world.vmf")
    out = os.path.join(mod_dir, "maps", "mc_world.bsp")
    H, O = HALF, HALF + WALL
    P = Planes()
    walls = [(a, s) for a in range(3) for s in (1, -1)]          # +x -x +y -y +z -z

    # ---- brushes (outward-facing sides) ----
    brushes, brushsides = [], []
    for a, s in walls:
        lo = [-O, -O, -O]; hi = [O, O, O]
        if s > 0: lo[a], hi[a] = H, O
        else: lo[a], hi[a] = -O, -H
        first = len(brushsides)
        for ax in range(3):
            brushsides.append(P.get(ax, 1, hi[ax]))                 # normal +e, dist hi
            brushsides.append(P.get(ax, -1, -lo[ax]))               # normal -e, dist -lo
        brushes.append((first, 6, CONTENTS_SOLID))

    # ---- faces: inner walls, normal pointing into the room ----
    verts, edges, surfedges, faces = [], [(0, 0)], [], []
    def vid(v):
        verts.append(v); return len(verts) - 1
    for k, (a, s) in enumerate(walls):
        b, c = (a + 1) % 3, (a + 2) % 3
        corners = []
        for (u, v) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            p = [0.0, 0.0, 0.0]; p[a] = s * H; p[b] = u * H; p[c] = v * H
            corners.append(p)
        # inward normal = -s * e_a; e_b x e_c = e_a, so this order is CCW seen along +e_a.
        # Source windings are clockwise seen from the front (the side the normal points to):
        # for s=+1 (normal -e_a) the CCW-from-+a order is clockwise from the front; for s=-1 reverse it.
        if s < 0: corners.reverse()
        ids = [vid(p) for p in corners]
        fe = len(surfedges)
        for i in range(4):
            edges.append((ids[i], ids[(i + 1) % 4])); surfedges.append(len(edges) - 1)
        plane = P.get(a, 1, s * H)                                   # even plane: normal +e_a, dist s*H
        side = 1 if s > 0 else 0                                     # face normal is -e_a when s>0
        area = (2.0 * H) ** 2
        faces.append(struct.pack("<HBBihhhh4BifiiiiiHHI", plane, side, 1, fe, 4, 0, -1, -1,
                                 255, 255, 255, 255, -1, area, 0, 0, 0, 0, k, 0, 0, 0))

    # ---- tree: node k splits on wall k's inner plane; solid side -> leaf k, other side -> node k+1 ----
    nodes, leafs = [], []
    EMPTY = len(walls)                                               # leaf 6 (leaves 0..5 are solid)
    for k, (a, s) in enumerate(walls):
        plane = P.get(a, 1, s * H)
        nxt = -(EMPTY + 1) if k == len(walls) - 1 else k + 1         # negative child = -(leaf+1)
        solid = -(k + 1)
        front, back = (solid, nxt) if s > 0 else (nxt, solid)
        nodes.append(struct.pack("<iii3h3hHHhh", plane, front, back, -O, -O, -O, O, O, O, k, 1, 0, 0))
    leaffaces = list(range(len(faces)))
    leafbrushes = list(range(len(brushes)))
    for k in range(len(walls)):
        leafs.append(struct.pack("<ihh3h3hHHHHhh", CONTENTS_SOLID, -1, 0, -O, -O, -O, O, O, O, 0, 0, 0, len(brushes), -1, 0))
    area_flags = 1                                                   # area:9 (low bits) = 1, flags:7 = 0
    leafs.append(struct.pack("<ihh3h3hHHHHhh", 0, 0, area_flags, -H, -H, -H, H, H, H, 0, len(faces), 0, 0, -1, 0))

    # ---- textures ----
    strdata = SKY.encode() + b"\0"
    texdata = struct.pack("<3fiiiii", 0.5, 0.5, 0.5, 0, 512, 512, 512, 512)
    tv = (1 / 4.0, 0, 0, 0, 0, 1 / 4.0, 0, 0)
    texinfo = struct.pack("<8f8fii", *tv, *([0.0] * 8), SURF_SKY | SURF_NOLIGHT, 0)

    # ---- entities ----
    ents = vmf_entities(vmf)
    def kv(pairs): return "{\n" + "".join('"%s" "%s"\n' % (k, v) for k, v in pairs) + "}\n"
    world = [("world_mins", "%d %d %d" % (-O, -O, -O)), ("world_maxs", "%d %d %d" % (O, O, O)),
             ("maxpropscreenwidth", "-1"), ("detailvbsp", "detail.vbsp"), ("detailmaterial", "detail/detailsprites")]
    text, have_world = "", False
    for e in ents:
        d = dict(e)
        if d.get("classname") == "worldspawn":
            keep = [(k, v) for k, v in e if k in ("classname", "skyname", "mapversion")]
            text = kv(keep + world) + text
            have_world = True
        else:
            text += kv(e)
    if not have_world:
        text = kv([("classname", "worldspawn"), ("skyname", "sky_tf2_04")] + world) + text
    entdata = text.encode() + b"\0"

    # ---- vis: 1 cluster that sees/hears itself ----
    vis = struct.pack("<i2i", 1, 12, 13) + b"\x01\x01"

    # ---- ambient light (LDR): one sample in the middle of the empty leaf ----
    def rgbe(r, g, b, e=-8): return struct.pack("<BBBb", r, g, b, e)
    cube = rgbe(215, 220, 230) + rgbe(150, 155, 165) + rgbe(200, 205, 215) + rgbe(185, 190, 200) + rgbe(255, 250, 240) + rgbe(120, 125, 135)
    amb_light = cube + bytes((128, 128, 128, 0))
    amb_index = b"".join(struct.pack("<HH", 0, 0) for _ in range(len(walls))) + struct.pack("<HH", 1, 0)

    lumps = {
        L['ENTITIES']: entdata,
        L['PLANES']: b"".join(struct.pack("<3ffi", *n, d, t) for n, d, t in P.list),
        L['TEXDATA']: texdata,
        L['VERTEXES']: b"".join(struct.pack("<3f", *v) for v in verts),
        L['VISIBILITY']: vis,
        L['NODES']: b"".join(nodes),
        L['TEXINFO']: texinfo,
        L['FACES']: b"".join(faces),
        L['ORIGINALFACES']: b"".join(faces),
        L['OCCLUSION']: struct.pack("<iii", 0, 0, 0),
        L['LEAFS']: b"".join(leafs),
        L['EDGES']: b"".join(struct.pack("<HH", *e) for e in edges),
        L['SURFEDGES']: b"".join(struct.pack("<i", e) for e in surfedges),
        L['MODELS']: struct.pack("<3f3f3fiii", -O - 1, -O - 1, -O - 1, O + 1, O + 1, O + 1, 0, 0, 0, 0, 0, len(faces)),
        L['LEAFFACES']: b"".join(struct.pack("<H", f) for f in leaffaces),
        L['LEAFBRUSHES']: b"".join(struct.pack("<H", b) for b in leafbrushes),
        L['BRUSHES']: b"".join(struct.pack("<iii", *b) for b in brushes),
        L['BRUSHSIDES']: b"".join(struct.pack("<Hhhh", p, 0, -1, 0) for p in brushsides),
        L['AREAS']: struct.pack("<ii", 0, 0) * 2,
        L['GAME_LUMP']: struct.pack("<i", 0),
        L['PAKFILE']: b"PK\x05\x06" + b"\0" * 18,                     # empty zip
        L['TEXDATA_STRING_DATA']: strdata,
        L['TEXDATA_STRING_TABLE']: struct.pack("<i", 0),
        L['LEAF_AMBIENT_INDEX']: amb_index,
        L['LEAF_AMBIENT_LIGHTING']: amb_light,
    }
    header_size = 8 + HEADER_LUMPS * 16 + 4
    body, table, ofs = b"", [], header_size
    for i in range(HEADER_LUMPS):
        data = lumps.get(i, b"")
        if data:
            pad = (-ofs) % 4
            body += b"\0" * pad; ofs += pad
            table.append((ofs, len(data), VERSIONS.get(i, 0), 0))
            body += data; ofs += len(data)
        else:
            table.append((0, 0, VERSIONS.get(i, 0), 0))
    head = struct.pack("<4si", b"VBSP", 20) + b"".join(struct.pack("<iiii", *t) for t in table) + struct.pack("<i", 1)
    assert len(head) == header_size
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(head + body)
    print("wrote %s (%d bytes, %d entities)" % (out, len(head) + len(body), len(ents)))
    return out


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "game", "mod_tf"))
