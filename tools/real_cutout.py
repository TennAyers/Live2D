"""実写版の顔パーツの切り分け（build_assets_real.py から使う）

- lip_mask: 口の写真から肌パッチを取り除き、唇と口の中だけを残す（口を切り替えても周りの肌が変わらない）
- split_eye: 目の写真を「瞳を消して白目で埋めた目元」「瞳」「目の開いた部分」に分け、瞳だけ動かせるようにする
"""
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage as ndi


def lip_mask(arr, box, ref_lum=None, feather=2.5):
    """口の写真（肌パッチつき）から唇・口の中だけを残す。box=(fx,fy,fw,fh) は唇のおおよその範囲。
    唇は肌より「赤みが強く、緑と青の差が小さい（ピンク寄り）」か「肌より暗い」ことで見分ける"""
    a = arr[..., 3].astype(float)
    rgb = arr[..., :3].astype(float)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = 0.3 * r + 0.59 * g + 0.11 * b
    pink = (r - g) - 2 * (g - b)
    fx, fy, fw, fh = box
    cx, cy = fx + fw / 2, fy + fh / 2
    H, W = a.shape
    yy, xx = np.mgrid[0:H, 0:W]
    ell = ((xx - cx) / (fw * 0.6)) ** 2 + ((yy - cy) / (fh * 0.62)) ** 2
    ring = (a > 200) & (ell > 1.4) & (pink < 22)
    if ref_lum is None:
        ref_lum = np.median(lum[ring]) if ring.sum() > 200 else np.median(lum[(a > 200) & (pink < 22)])
    score = pink + np.maximum(0, ref_lum - lum) * 0.6
    m = (score > 27) & (ell < 1.15) & (a > 128)
    m = ndi.binary_closing(m, structure=np.ones((5, 5)), iterations=2)
    m = ndi.binary_fill_holes(m)
    m = ndi.binary_opening(m, structure=np.ones((3, 3)), iterations=2)
    lab, n = ndi.label(m)
    if n > 1:
        sizes = ndi.sum(m, lab, range(1, n + 1))
        m = lab == (1 + int(np.argmax(sizes)))
    m = ndi.binary_fill_holes(m)
    # 輪郭のギザギザと小さな出っ張り（鼻の下のくぼみ・下唇の下の影）をならす
    sm = np.array(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(5)))
    m = sm > 140
    m = ndi.binary_dilation(m, iterations=1)
    soft = np.array(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(feather))).astype(float)
    out = arr.copy()
    out[..., 3] = np.minimum(a, soft).astype(np.uint8)
    return out




def _soft(m, r):
    return np.array(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r))).astype(float)


def split_eye(arr, hint, rad=27):
    """片目の写真（肌パッチつき）を「瞳を消して白目で埋めた目元」「瞳」「目の開いた部分（白目＋瞳）」に分ける。
    戻り値: base(RGBA), iris(RGBA), opening(RGBA。不透明度だけ使う), iris_center(x, y)"""
    a = arr[..., 3]
    rgb = arr[..., :3].astype(float)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = 0.3 * r + 0.59 * g + 0.11 * b
    warm = r - b
    # 目の開いた部分：肌より赤みが少ない（白目・瞳・まつ毛の際）
    op = (a > 200) & (warm < 22)
    op = ndi.binary_opening(op, iterations=1)
    lab, n = ndi.label(op)
    if n == 0:
        return None
    sizes = ndi.sum(op, lab, range(1, n + 1))
    op = lab == (1 + int(np.argmax(sizes)))
    op = ndi.binary_closing(op, iterations=2)
    op = ndi.binary_fill_holes(op)
    # 瞳：目の中心の目安 hint から、半径 rad の円に入る暗い部分の重心へ寄せていく（まつ毛の影に引っ張られにくい）
    dark = op & (lum < 48)
    yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
    cx0, cy0 = hint
    for _ in range(8):
        disk = (xx - cx0) ** 2 + (yy - cy0) ** 2 <= rad ** 2
        sel = dark & disk
        if sel.sum() < 30:
            return None
        cy0, cx0 = ndi.center_of_mass(sel)
    disk = (xx - cx0) ** 2 + (yy - cy0) ** 2 <= rad ** 2
    iris = ndi.binary_dilation(dark & disk, iterations=1) & op & disk
    iris = ndi.binary_fill_holes(iris)
    # 瞳を左右の白目の色で行ごとに埋める（瞳が動いたあとに見える白目）
    base = arr.copy()
    sclera = op & ~iris & (lum >= 48)
    med = np.median(rgb[sclera], axis=0) if sclera.sum() > 10 else np.array([90, 88, 92.])
    ys, xs = np.where(iris)
    for y in np.unique(ys):
        row_i = np.where(iris[y])[0]
        x0, x1 = row_i.min(), row_i.max()
        left = [x for x in range(x0 - 1, max(x0 - 25, 0), -1) if sclera[y, x]]
        right = [x for x in range(x1 + 1, min(x1 + 25, arr.shape[1])) if sclera[y, x]]
        cl = rgb[y, left[:4]].mean(0) if left else None
        cr = rgb[y, right[:4]].mean(0) if right else None
        if cl is None and cr is None:
            cl = cr = med * 0.85
        elif cl is None:
            cl = cr
        elif cr is None:
            cr = cl
        for x in row_i:
            k = (x - x0) / max(1, x1 - x0)
            base[y, x, :3] = np.clip(cl * (1 - k) + cr * k, 0, 255)
    # 埋めた部分を少しぼかしてなじませる
    blur = np.array(Image.fromarray(base[..., :3]).filter(ImageFilter.GaussianBlur(2)))
    fill = ndi.binary_dilation(iris, iterations=2)
    base[fill, :3] = blur[fill]
    iris_l = arr.copy()
    iris_l[..., 3] = np.minimum(a, _soft(iris, 1.2)).astype(np.uint8)
    open_l = np.zeros_like(arr)
    open_l[..., 3] = _soft(op, 1.0).astype(np.uint8)
    cy, cx = ndi.center_of_mass(iris)
    return base, iris_l, open_l, (cx, cy)
