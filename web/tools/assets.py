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
    """A tileable patch of sea from a Phillips spectrum: rg = slope, b = height, a = foam."""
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
    rng = np.random.default_rng(40 + i)
    def fbm(freq, octs):
        out = np.zeros((H, D, W), np.float32); amp = 1.0; tot = 0
        for o in range(octs):
            f = freq * 2 ** o
            g = rng.random((max(2, H * f // W) + 3, max(2, D * f // W) + 3, f + 3)).astype(np.float32)
            z = [s / (q - 3) for s, q in zip((H, D, W), g.shape)]
            v = ndi.zoom(g, z, order=1 if o > 2 else 2, mode="nearest", prefilter=False)[:H, :D, :W]
            out += amp * v; tot += amp; amp *= 0.52
        return out / tot
    y, z, x = np.mgrid[0:H, 0:D, 0:W].astype(np.float32)
    x = (x / W * 2 - 1) * W / D; z = z / D * 2 - 1; y = y / H * 2 * H / D
    d = np.full((H, D, W), -9, np.float32)
    for _ in range(15):
        px, pz = rng.normal(0, 0.62), rng.normal(0, 0.26)
        r = rng.uniform(0.26, 0.56) * (1 - 0.3 * min(1, abs(px) / 1.4))
        px = np.clip(px, -1.25, 1.25); pz = np.clip(pz, -0.4, 0.4)
        py = 0.34 + r * rng.uniform(0.3, 1.15) * (1 - min(1, abs(px) / 1.5) * 0.7)
        d = np.maximum(d, 1 - np.sqrt((x - px) ** 2 + (z - pz) ** 2 + ((y - py) * 1.12) ** 2) / r)
    n = fbm(7, 5)
    d = d + (n - 0.5) * 1.65
    d *= np.clip((y - 0.16) / 0.16, 0, 1)
    edge = np.clip((1 - np.abs(x) / (W / D)) / 0.12, 0, 1) * np.clip((1 - np.abs(z)) / 0.14, 0, 1) * np.clip((2 * H / D - y) / 0.2, 0, 1)
    rho = np.clip(d * 3.2, 0, 1) * edge
    # Light from the upper left, in front.
    tau = np.zeros_like(rho); step = 7
    small = rho[::2, ::2, ::2]; t2 = np.zeros_like(small)
    for s in range(1, 15):
        t2 += ndi.shift(small, (-s * step * 0.36, -s * step * 0.2, s * step * 0.28), order=1, mode="constant") * step
    tau = ndi.zoom(t2, 2, order=1)[:H, :D, :W]
    lit = 0.62 * np.exp(-tau * 0.075) + 0.38 * np.exp(-tau * 0.014)
    amb = 0.55 + 0.45 * np.clip(y / 1.5, 0, 1)
    sun, sky = np.array([1.0, 0.975, 0.93]), np.array([0.62, 0.73, 0.86])
    def view(axis, flip):
        a = np.flip(rho, axis) if flip else rho
        l = np.flip(lit, axis) if flip else lit
        m = np.flip(np.broadcast_to(amb, rho.shape), axis) if flip else np.broadcast_to(amb, rho.shape)
        o = 1 - np.exp(-a * 0.085)
        T = np.cumprod(1 - o, axis); T = np.concatenate([np.ones_like(np.take(T, [0], axis)), np.take(T, range(T.shape[axis] - 1), axis)], axis)
        w = o * T; A = w.sum(axis)
        L, M = (w * l).sum(axis) / np.maximum(A, 1e-4), (w * m).sum(axis) / np.maximum(A, 1e-4)
        rgb = sky * (M[..., None] * 0.62) + sun * (L[..., None] * 0.82)
        return np.dstack([np.clip(rgb, 0, 1), A])
    side = np.flip(view(1, True), 0)          # looking along -z, y up
    top = view(0, True)                        # looking down, z towards the viewer
    out = np.zeros((512, W, 4), np.float32)
    out[:H] = side; out[H + 16:H + 16 + D] = top
    np.save(TMP / f"cloud{i}.npy", out.astype(np.float16))


def cloudatlas():
    ims = [np.load(TMP / f"cloud{i}.npy").astype(np.float32) for i in range(5)]
    a = np.concatenate(ims, 1)
    solid = a[..., 3:] > 0.01
    a[..., :3] = np.where(solid, a[..., :3], 0.9)
    Image.fromarray((a.clip(0, 1) * 255).astype(np.uint8)).save(OUT / "clouds.webp", quality=88, method=5, exact=True)


def sky():
    (OUT / "sky.hdr").write_bytes(get("https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k/kloofendal_48d_partly_cloudy_puresky_1k.hdr"))


job = sys.argv[1] if len(sys.argv) > 1 else "all"
if job.startswith("surface") and job[7:].isdigit(): surface(int(job[7:]))
elif job.startswith("cloud") and job[5:].isdigit(): cloud(int(job[5:]))
elif job == "all":
    for i in range(len(SURFACES)): surface(i)
    for i in range(5): cloud(i)
    cloudatlas(); water(); foliage(); sky()
else: globals()[job]()
