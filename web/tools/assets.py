"""Build the texture set in public/tex. Run: python tools/assets.py [surfaces|water|foliage|clouds0..4|cloudatlas|sky]

Surface scans and the sky are CC0 from Poly Haven (polyhaven.com). Water, foam, foliage and clouds are generated here.
Needs numpy, scipy and pillow.
"""
import io, json, math, random, sys, urllib.request
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage as ndi

OUT = Path(__file__).resolve().parent.parent / "public" / "tex"
TMP = Path(__file__).resolve().parent.parent / "node_modules" / ".cache-tex"
TMP.mkdir(parents=True, exist_ok=True)

# Order matters: it is the layer index used by src/three/materials.ts.
SURFACES = ["leafy_grass", "forrest_ground_01", "farm_soil", "cracked_red_ground", "rock_face_03", "aerial_beach_01", "brown_mud_dry", "raw_plank_wall", "pine_bark", "roof_slates_02", "medieval_red_brick"]


def get(url):
    f = TMP / url.rsplit("/", 1)[1]
    if not f.exists():
        f.write_bytes(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "asset-fetch"}), timeout=60).read())
    return f.read_bytes()


def surface(i):
    name = SURFACES[i]
    files = json.loads(get(f"https://api.polyhaven.com/files/{name}"))
    pick = lambda *keys: next(files[k]["1k"]["jpg"]["url"] for k in keys if k in files)
    img = lambda u, m: np.asarray(Image.open(io.BytesIO(get(u))).convert(m).resize((1024, 1024), Image.LANCZOS), np.float32) / 255
    col = img(pick("Diffuse", "diffuse"), "RGB") ** 2.2
    # Flatten broad light and dark patches so repeats don't show, then centre on mid grey: the shader tints it.
    lum = col.mean(2, keepdims=True)
    broad = np.stack([ndi.gaussian_filter(lum[..., 0], 90, mode="wrap")] * 3, 2)
    col = col / broad
    col = col / col.mean((0, 1)) * 0.25
    chroma = col.mean(2, keepdims=True)
    col = chroma + (col - chroma) * 0.8
    Image.fromarray((np.clip(col, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)).save(OUT / f"s{i}.webp", quality=84, method=5)
    nor, rough = img(pick("nor_gl"), "RGB"), img(pick("Rough", "rough"), "L")
    Image.fromarray((np.dstack([nor[..., 0], nor[..., 1], rough]) * 255).astype(np.uint8)).save(OUT / f"n{i}.webp", quality=90, method=5)


def water():
    """A tileable patch of sea from a Phillips spectrum: rg = slope, b = height. Foam is its own file."""
    n, rng = 512, np.random.default_rng(5)
    k = np.fft.fftfreq(n, 1 / n)
    kx, ky = np.meshgrid(k, k)
    kk = np.hypot(kx, ky); kk[0, 0] = 1
    wind = np.array([0.8, 0.6])
    along = (kx * wind[0] + ky * wind[1]) / kk
    spec = np.exp(-1 / (kk / 4.5) ** 2) / kk ** 3.4 * (0.25 + 0.75 * along ** 2) * np.exp(-(kk / 150) ** 2)
    spec[0, 0] = 0
    h = np.fft.ifft2(np.sqrt(spec) * (rng.normal(size=(n, n)) + 1j * rng.normal(size=(n, n))))
    dx = np.fft.ifft2(np.fft.fft2(h.real) * 1j * kx).real
    dy = np.fft.ifft2(np.fft.fft2(h.real) * 1j * ky).real
    s = 3.2 * max(dx.std(), dy.std())
    hh = h.real / h.real.std()
    # Foam: the web of thin walls between bubbles at several sizes.
    foam = np.zeros((n, n), np.float32)
    for cells, w in ((9, 0.5), (22, 0.32), (52, 0.18)):
        pts = rng.random((cells * cells, 2)) * n
        yy, xx = np.mgrid[0:n, 0:n]
        q = np.stack([yy.ravel(), xx.ravel()], 1).astype(np.float32)
        from scipy.spatial import cKDTree
        d, _ = cKDTree(pts, boxsize=n).query(q, k=2)
        edge = (d[:, 1] - d[:, 0]).reshape(n, n) / (n / cells)
        foam += w * np.exp(-(edge / 0.13) ** 1.2)
    foam /= foam.max()
    to8 = lambda a: (np.clip(a, 0, 1) * 255).astype(np.uint8)
    Image.fromarray(np.dstack([to8(dx / s * 0.5 + 0.5), to8(dy / s * 0.5 + 0.5), to8(hh / 6 + 0.5)])).save(OUT / "water.webp", quality=92, method=5)
    Image.fromarray(to8(foam)).save(OUT / "foam.webp", quality=80)


def wool():
    """Fleece, as surface layer 11: packed locks that each curl into a small spiral."""
    from scipy.spatial import cKDTree
    n, k = 1024, 11
    rng = np.random.default_rng(8)
    gy, gx = np.mgrid[0:k, 0:k]
    pts = (np.stack([gy.ravel(), gx.ravel()], 1) + 0.5 + rng.uniform(-0.42, 0.42, (k * k, 2))) % k * n / k
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    wob = lambda s: ndi.gaussian_filter(rng.normal(size=(n, n)), s, mode="wrap")
    wx, wy = wob(9), wob(9)
    q = np.stack([(yy + wy / wy.std() * 5) % n, (xx + wx / wx.std() * 5) % n], 2).reshape(-1, 2)
    d, i = cKDTree(pts, boxsize=n).query(q, k=2)
    near = pts[i[:, 0]]
    v = (q - near + n / 2) % n - n / 2
    r = d[:, 0] / (n / k); th = np.arctan2(v[:, 0], v[:, 1])
    turn, phase = rng.choice([-1, 1], k * k)[i[:, 0]], rng.uniform(0, 6.28, k * k)[i[:, 0]]
    dome = np.sqrt(np.clip(1 - (r / 0.85) ** 2, 0, 1))
    curl = 0.5 + 0.5 * np.sin(turn * th + r * 17 + phase)
    strand = 0.5 + 0.5 * np.sin(turn * th * 3 + r * 62 + phase)
    gap = np.clip((d[:, 1] - d[:, 0]) / (n / k) / 0.16, 0, 1)
    h = ((0.5 * dome + 0.34 * curl * (0.4 + 0.6 * dome) + 0.07 * strand) * (0.45 + 0.55 * gap)).reshape(n, n)
    h = ndi.gaussian_filter(h, 1.3, mode="wrap")
    dx, dy = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 26, (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 26
    l = np.sqrt(dx ** 2 + dy ** 2 + 1)
    lum = 0.42 + 0.9 * h; lum = lum / lum.mean() * 0.25
    col = np.clip(lum[..., None] * np.array([1.0, 0.985, 0.95]), 0, 1) ** (1 / 2.2)
    Image.fromarray((col * 255).astype(np.uint8)).save(OUT / "s11.webp", quality=84, method=5)
    Image.fromarray((np.dstack([-dx / l * 0.5 + 0.5, dy / l * 0.5 + 0.5, np.full_like(h, 0.94)]).clip(0, 1) * 255).astype(np.uint8)).save(OUT / "n11.webp", quality=90, method=5)


def foliage():
    """Four cutouts in a 2x2 atlas: spruce branch, leaf cluster, grass tuft, wheat clump. Grown from the bottom edge."""
    n = 2048
    r = random.Random(4)
    cells = []

    def cell():
        im = Image.new("RGBA", (n // 2 * 2, n // 2 * 2), (0, 0, 0, 0))
        return im, ImageDraw.Draw(im)

    N = n
    shade = lambda c, k: tuple(int(max(0, min(255, v * k))) for v in c) + (255,)
    # Spruce branch: a stem with side twigs, each lined with needles.
    im, d = cell()
    def twig(x0, y0, ang, ln, w, depth):
        steps = int(ln / 13)
        for i in range(steps):
            t = i / steps
            x, y = x0 + math.cos(ang) * ln * t, y0 - math.sin(ang) * ln * t
            for s in (-1, 1):
                a = ang + s * (0.62 + r.random() * 0.35)
                L = (74 if depth else 62) * (1 - 0.55 * t) * (0.8 + r.random() * 0.4)
                k = 0.62 + 0.3 * t + r.random() * 0.34
                d.line([x, y, x + math.cos(a) * L, y - math.sin(a) * L], fill=shade((150, 172, 128), k), width=8)
        d.line([x0, y0, x0 + math.cos(ang) * ln, y0 - math.sin(ang) * ln], fill=(108, 86, 62, 255), width=w)
    for i in range(15):
        t = i / 15
        for s in (-1, 1):
            twig(N / 2, N * (0.97 - 0.8 * t), math.pi / 2 + s * (0.95 - 0.2 * t), N * (0.44 * (1 - t) ** 0.8 + 0.05) * (0.86 + r.random() * 0.2), 9, 0)
    twig(N / 2, N * 0.99, math.pi / 2, N * 0.93, 18, 1)
    cells.append(im)
    # Leaf cluster.
    im, d = cell()
    leaves = sorted(((r.gauss(0, 0.2), r.gauss(0, 0.2)) for _ in range(520)), key=lambda p: -math.hypot(*p))
    for lx, ly in leaves:
        m = math.hypot(lx, ly)
        if m > 0.43: continue
        x, y, a, L = N * (0.5 + lx), N * (0.5 + ly), r.random() * 6.28, N * (0.034 + r.random() * 0.02)
        ca, sa = math.cos(a), math.sin(a)
        pts = [(x + ca * L * u - sa * L * v, y + sa * L * u + ca * L * v) for u, v in ((-1, 0), (-0.45, 0.42), (0.2, 0.44), (1, 0), (0.2, -0.44), (-0.45, -0.42))]
        k = 0.6 + r.random() * 0.45 - ly * 0.5
        d.polygon(pts, fill=shade((168, 180, 118), k))
        d.line([pts[0], pts[3]], fill=shade((190, 200, 140), k), width=4)
    cells.append(im)
    # Grass tuft.
    im, d = cell()
    def blade(x, h, lean, w, c):
        for i in range(26):
            t, u = i / 26, (i + 1) / 26
            f = lambda q: (x + lean * q * q, N - h * q * (1 - 0.12 * q))
            d.line([f(t), f(u)], fill=shade(c, 0.5 + 0.62 * t), width=max(3, int(w * (1 - t) ** 0.7)))
    for _ in range(120):
        blade(N * (0.5 + r.gauss(0, 0.13)), N * (0.35 + r.random() * 0.6), r.gauss(0, 0.2) * N, 26, r.choice([(168, 176, 112), (150, 166, 98), (184, 182, 124)]))
    cells.append(im)
    # Wheat clump: bent stalks with bearded ears.
    im, d = cell()
    for _ in range(26):
        x, h, lean = N * (0.5 + r.gauss(0, 0.19)), N * (0.62 + r.random() * 0.2), r.gauss(0.05, 0.09) * N
        f = lambda q: (x + lean * q * q, N - h * q)
        g = r.uniform(0.82, 1.1)
        for i in range(20): d.line([f(i / 20), f((i + 1) / 20)], fill=shade((196, 160, 88), g * (0.45 + 0.5 * i / 20)), width=10)
        if r.random() < 0.7:
            q = r.uniform(0.2, 0.6); px, py = f(q); s = r.choice((-1, 1)); L = N * r.uniform(0.09, 0.17)
            d.line([px, py, px + s * L * 0.6, py - L * 0.8, px + s * L * 1.25, py - L * 0.45], fill=shade((190, 160, 92), g * 0.8), width=12, joint="curve")
        (ex, ey), (bx, by) = f(1), f(0.95)
        a = math.atan2(ey - by, ex - bx) + r.gauss(0, 0.16)
        ca, sa, E = math.cos(a), math.sin(a), N * r.uniform(0.12, 0.16)
        for i in range(11):
            t = i / 11
            for s in (-1, 1):
                gx, gy = ex + ca * E * t - sa * s * 14, ey + sa * E * t + ca * s * 14
                tip = (gx + ca * N * 0.085 - sa * s * 40, gy + sa * N * 0.085 + ca * s * 40)
                d.line([gx, gy, *tip], fill=shade((236, 206, 134), g * 0.95), width=4)
                d.ellipse([gx - 17, gy - 17, gx + 17, gy + 17], fill=shade((226, 184, 100), g * (0.78 + 0.3 * r.random())))
    cells.append(im)
    atlas = Image.new("RGBA", (1024, 1024))
    for i, c in enumerate(cells):
        a = np.asarray(c.resize((512, 512), Image.LANCZOS)).astype(np.float32)
        # Bleed colour into the empty area so mip levels don't darken the edges.
        w = a[..., 3:] / 255
        rgb, acc = a[..., :3] * w, w.copy()
        for s in (2, 6, 20, 60):
            f = np.maximum(ndi.gaussian_filter(w[..., 0], s), 1e-6)[..., None]
            b = np.stack([ndi.gaussian_filter(a[..., j] * w[..., 0], s) for j in range(3)], 2) / f
            m = (acc < 0.02) & (f > 0.004)
            rgb = np.where(m, b, rgb); acc = np.where(m, 1, acc)
        rgb = np.where(w > 0.02, a[..., :3], rgb)
        atlas.paste(Image.fromarray(np.dstack([rgb, a[..., 3]]).clip(0, 255).astype(np.uint8)), (i % 2 * 512, i // 2 * 512))
    atlas.save(OUT / "foliage.webp", quality=88, method=5, exact=True)


def cloud(i):
    """Ray-march one cumulus and keep it seen from the side and from above."""
    W, H, D = 448, 256, 224
    rng = np.random.default_rng(140 + i)
    def fbm(freq, octs):
        out = np.zeros((H, D, W), np.float32); amp = 1.0; tot = 0
        for o in range(octs):
            f = freq * 2 ** o
            g = rng.random((max(2, H * f // W) + 3, max(2, D * f // W) + 3, f + 3)).astype(np.float32)
            z = [s / (q - 2) for s, q in zip((H, D, W), g.shape)]
            v = ndi.zoom(g, z, order=1, mode="nearest", prefilter=False)[:H, :D, :W]
            out += amp * v; tot += amp; amp *= 0.55
        return out / tot
    # Cauliflower: big lobes carry smaller ones, which carry smaller ones again. Units are voxels.
    lobes = []
    for _ in range(11):
        u = np.clip(rng.normal(0, 0.42), -0.86, 0.86)
        r = rng.uniform(30, 50) * (1 - 0.45 * abs(u))
        lobes.append((W / 2 + u * 168, 46 + r * 0.55 + rng.uniform(0, 74) * (1 - abs(u)) ** 1.2, D / 2 + rng.normal(0, 0.3) * 58, r))
    def grow(src, n, lo, hi):
        out = []
        for x, y, z, r in src:
            for _ in range(n):
                v = rng.normal(size=3); v /= np.linalg.norm(v); v[1] = abs(v[1]) * 0.9 - 0.12
                k = rng.uniform(lo, hi) * r
                out.append((x + v[0] * r * 0.9, y + v[1] * r * 0.95, z + v[2] * r * 0.9, k))
        return out
    mid = grow(lobes, 13, 0.28, 0.5); small = grow(mid, 7, 0.3, 0.5)
    d = np.full((H, D, W), -1.5, np.float32)
    for x, y, z, r in lobes + mid + small:
        R = r * 1.5
        lo = [max(0, int(c - R)) for c in (y, z, x)]; hi = [min(m, int(c + R) + 2) for c, m in zip((y, z, x), (H, D, W))]
        if any(a >= b for a, b in zip(lo, hi)): continue
        yy, zz, xx = np.ogrid[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]]
        q = (r - np.sqrt((xx - x) ** 2 + (yy - y) ** 2 + (zz - z) ** 2)) / 14
        box = d[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]]
        np.maximum(box, q.astype(np.float32), out=box)
    d = np.minimum(d, 1.1) + (fbm(14, 5) - 0.56) * 2.7
    y, z, x = np.ogrid[0:H, 0:D, 0:W]
    wisp = (fbm(6, 3) - 0.5) * 40
    d -= np.clip((50 + wisp - y) / 16, 0, 3)
    edge = np.clip(np.minimum(x, W - x) / 26, 0, 1) * np.clip(np.minimum(z, D - z) / 18, 0, 1) * np.clip((H - y) / 16, 0, 1)
    rho = (np.clip(d * 1.1, 0, 1) * edge).astype(np.float32)
    # Light from the upper left, in front.
    half = ndi.zoom(rho, 0.5, order=1); t2 = np.zeros_like(half); step = 5
    for s in range(1, 17):
        t2 += ndi.shift(half, (-s * step * 0.37, -s * step * 0.2, s * step * 0.28), order=1, mode="constant", prefilter=False) * step
    tau = ndi.zoom(t2, 2, order=1)[:H, :D, :W]
    lit = 0.6 * np.exp(-tau * 0.07) + 0.4 * np.exp(-tau * 0.012)
    amb = np.broadcast_to(0.66 + 0.34 * np.clip((y - 40) / 150, 0, 1), rho.shape)
    sun, sky = np.array([1.0, 0.975, 0.93]), np.array([0.68, 0.77, 0.87])
    def view(axis):
        a, l, m = (np.flip(q, axis) for q in (rho, lit, amb))
        o = 1 - np.exp(-a * 0.11)
        T = np.cumprod(1 - o, axis); T = np.concatenate([np.ones_like(np.take(T, [0], axis)), np.take(T, range(T.shape[axis] - 1), axis)], axis)
        w = o * T; A = w.sum(axis)
        L, M = (w * l).sum(axis) / np.maximum(A, 1e-4), (w * m).sum(axis) / np.maximum(A, 1e-4)
        rgb = sky * (M[..., None] * 0.7) + sun * (L[..., None] * 0.62)
        return np.dstack([np.clip(rgb, 0, 1), A])
    out = np.zeros((512, W, 4), np.float32)
    out[:H] = np.flip(view(1), 0)             # from the side, y up
    out[H + 16:H + 16 + D] = view(0)          # from above, z towards the viewer
    np.save(TMP / f"cloud{i}.npy", out.astype(np.float16))


def cloudatlas():
    cells = []
    for i in range(5):
        a = np.load(TMP / f"cloud{i}.npy").astype(np.float32)
        a[..., :3] = np.where(a[..., 3:] > 0.01, a[..., :3], 0.9)
        cell = np.zeros((512, 448, 4), np.float32); cell[..., :3] = 0.9
        for top, view in ((0, a[:256]), (256, a[272:496])):
            ys, xs = np.nonzero(view[..., 3] > 0.03)
            v = view[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            k = min(432 / v.shape[1], 240 / v.shape[0])
            v = np.clip(ndi.zoom(v, (k, k, 1), order=1), 0, 1)
            y, x = top + (256 - v.shape[0]) // 2, (448 - v.shape[1]) // 2
            cell[y:y + v.shape[0], x:x + v.shape[1]] = v
        cells.append(cell)
    Image.fromarray((np.concatenate(cells, 1).clip(0, 1) * 255).astype(np.uint8)).save(OUT / "clouds.webp", quality=90, method=5, exact=True)


def sky():
    """Halve the sky map, clamp its sun (the scene has its own), and turn it to face the scene's sun."""
    d = get("https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k/kloofendal_48d_partly_cloudy_puresky_1k.hdr")
    w, h, p = 1024, 512, d.index(b"\n", d.index(b"\n\n") + 2) + 1
    o = np.zeros((h, w, 4), np.uint8)
    for y in range(h):
        p += 4
        for k in range(4):
            x = 0
            while x < w:
                n = d[p]; p += 1
                if n > 128: o[y, x:x + n - 128, k] = d[p]; p += 1; x += n - 128
                else: o[y, x:x + n, k] = np.frombuffer(d[p:p + n], np.uint8); p += n; x += n
    rgb = o[..., :3].astype(np.float64) * 2.0 ** (o[..., 3:].astype(np.float64) - 136)
    rgb = np.minimum(rgb, 12).reshape(256, 2, 512, 2, 3).mean((1, 3))
    # Sun at pixel 609 of 1024; the scene's light comes from u = 0.898.
    rgb = np.roll(rgb, round((0.898 - 609 / 1024) * 512), 1)
    m = np.maximum(rgb.max(2), 1e-9); f, e = np.frexp(m)
    out = np.dstack([rgb * (f / m * 256)[..., None], e + 128]).clip(0, 255).astype(np.uint8)
    (OUT / "sky.hdr").write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 256 +X 512\n" + out.tobytes())


job = sys.argv[1] if len(sys.argv) > 1 else "all"
if job.startswith("surface") and job[7:].isdigit(): surface(int(job[7:]))
elif job.startswith("cloud") and job[5:].isdigit(): cloud(int(job[5:]))
elif job == "all":
    for i in range(len(SURFACES)): surface(i)
    for i in range(5): cloud(i)
    cloudatlas(); wool(); water(); foliage(); sky()
else: globals()[job]()
