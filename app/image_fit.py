from __future__ import annotations

from pathlib import Path

NEAR = 0.015
KEEP = 0.012


def blank_edges(img, axis: str) -> "tuple[int, int]":
    from PIL import Image, ImageOps
    g = ImageOps.grayscale(img)
    if axis == "x":
        g = g.transpose(Image.Transpose.TRANSPOSE)
    W, H = g.size
    small = g.resize((min(W, 480), H))
    w, data = small.size[0], small.tobytes()

    def flat(y: int) -> bool:

        row = data[y * w + w * 3 // 100: (y + 1) * w - w * 3 // 100]
        return max(row) - min(row) <= 14

    a = 0
    while a < H and flat(a):
        a += 1
    if a >= H:
        return 0, 0
    b = 0
    while b < H - a and flat(H - 1 - b):
        b += 1
    return a, b


def _trim(img, axis: str, excess: int):
    W, H = img.size
    a, b = blank_edges(img, axis)
    keep = round((H if axis == "y" else W) * KEEP)
    a, b = max(0, a - keep), max(0, b - keep)
    cut = min(excess, a + b)
    if cut <= 0:
        return img
    ca = min(a, round(cut * a / (a + b)))
    cb = min(b, cut - ca)
    return img.crop((0, ca, W, H - cb)) if axis == "y" else img.crop((ca, 0, W - cb, H))


def _pad(img, w: int, h: int):
    from PIL import Image
    k = min(w / img.width, h / img.height)
    img = img.resize((max(1, min(w, round(img.width * k))), max(1, min(h, round(img.height * k)))), Image.LANCZOS)
    x, y = (w - img.width) // 2, (h - img.height) // 2
    out = Image.new("RGB", (w, h))
    if img.width < w:
        for box, x0, span in (((0, 0, 3, img.height), 0, x + 1),
                              ((img.width - 3, 0, img.width, img.height), x + img.width - 1, w - x - img.width + 1)):
            out.paste(img.crop(box).resize((1, img.height), Image.BOX).resize((span, img.height)), (x0, y))
    elif img.height < h:
        for box, y0, span in (((0, 0, img.width, 3), 0, y + 1),
                              ((0, img.height - 3, img.width, img.height), y + img.height - 1, h - y - img.height + 1)):
            out.paste(img.crop(box).resize((img.width, 1), Image.BOX).resize((img.width, span)), (x, y0))
    out.paste(img, (x, y))
    return out


def fit(img, w: int, h: int, top: int = 0, bottom: int = 0):
    from PIL import Image, ImageOps
    if top or bottom:
        body = fit(img, w, h - top - bottom)
        out = Image.new("RGB", (w, h))
        out.paste(body, (0, top))
        for y, src, span in ((0, 0, top), (h - bottom, body.height - 1, bottom)):
            if span:
                out.paste(body.crop((0, src, w, src + 1)).resize((1, 1), Image.BOX).resize((w, span)), (0, y))
        return out
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        img = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba)
    img = img.convert("RGB")
    want = w / h
    if abs(img.width / img.height / want - 1) > NEAR:
        if img.width / img.height < want:
            img = _trim(img, "y", round(img.height - img.width / want))
        else:
            img = _trim(img, "x", round(img.width - img.height * want))
    if abs(img.width / img.height / want - 1) <= NEAR:
        return ImageOps.fit(img, (w, h), method=Image.LANCZOS)
    return _pad(img, w, h)


def fit_file(src: "str | Path", out: "str | Path", w: int, h: int, top: int = 0, bottom: int = 0) -> None:
    from PIL import Image
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as img:
        fit(img, w, h, top, bottom).save(out, format="PNG")
