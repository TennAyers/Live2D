"""vtuber_character_layers.zip を展開したフォルダから、オーバーレイ用の軽量パーツを書き出す。

使い方:
    python tools/build_assets.py source/anime/vtuber_character_layers.zip
    python tools/build_assets.py <展開したフォルダ>      # 展開済みでも可

出力: assets/v2/*.webp と assets/v2/parts.json
  - 各パーツは透明余白を切り落とし、元キャンバス（1752x2336）上の位置 x, y を parts.json に記録
  - 目は「白目」「虹彩」「まつ毛」の3層に分解（虹彩だけ動かして視線追従させるため）
  - 眉・けもみみ・目は左右に分割
  - エフェクトのシート（4x2）はコマごとに切り出し
"""
import json
import os
import sys
import tempfile
import zipfile

import numpy as np
from PIL import Image

SRC = sys.argv[1]
if SRC.lower().endswith('.zip'):
    _tmp = tempfile.mkdtemp(prefix='layers_')
    with zipfile.ZipFile(SRC) as z:
        z.extractall(_tmp)
    SRC = _tmp
OUT = os.path.join(os.path.dirname(__file__), '..', 'assets', 'v2')
os.makedirs(OUT, exist_ok=True)
FRONT = os.path.join(SRC, '02_VTuber_Front_BustUp')
MOUTH = os.path.join(SRC, '03_Mouth_Layers_Positioned')
SHEET = os.path.join(SRC, '04_Sprite_Sheets')

parts = {'canvas': [1752, 2336]}


def load(path):
    arr = np.array(Image.open(path).convert('RGBA'))
    # 画像全体にうっすら残っているほぼ透明なノイズを消す（余白の切り落としと縁のにじみ対策）
    arr[arr[..., 3] < 10, 3] = 0
    return arr


def save(name, arr, x0=0, y0=0, pad=2):
    """透明余白を切り落として保存し、元キャンバス上の位置を記録する"""
    a = arr[..., 3]
    ys, xs = np.where(a > 0)
    if len(xs) == 0:
        raise ValueError(f'{name}: empty layer')
    l = max(0, xs.min() - pad)
    t = max(0, ys.min() - pad)
    r = min(arr.shape[1], xs.max() + 1 + pad)
    b = min(arr.shape[0], ys.max() + 1 + pad)
    crop = arr[t:b, l:r].copy()
    crop[crop[..., 3] == 0, :3] = 0  # 透明部分の色を消して圧縮効率を上げる
    Image.fromarray(crop).save(os.path.join(OUT, name + '.webp'), 'WEBP', quality=94, alpha_quality=100, method=6)
    parts[name] = {'x': int(x0 + l), 'y': int(y0 + t), 'w': int(r - l), 'h': int(b - t)}


def split_lr(arr, split_x):
    left = arr.copy()
    left[:, split_x:, 3] = 0
    right = arr.copy()
    right[:, :split_x, 3] = 0
    return left, right


# ---------- 体・頭・髪 ----------
save('hairBack', load(os.path.join(FRONT, '01_Layer1_BackHair_Solid.png')))
save('neck', load(os.path.join(FRONT, '02a_Layer2_NeckAndShoulders_Only.png')))
save('outfit', load(os.path.join(FRONT, '04_Layer4_Outfit_ParkaAndScarf.png')))
# 元素材の服レイヤーはマフラーが目の高さまで来ていて約180px上にずれているため、
# マフラーがあごのすぐ下で首に巻かれ、フードのファーが肩の高さに来る位置まで下げる
OUTFIT_OFFSET_Y = 180
parts['outfit']['y'] += OUTFIT_OFFSET_Y
save('head', load(os.path.join(FRONT, '02c_Layer2_HeadBase_BlankFace.png')))
save('bangs', load(os.path.join(FRONT, '05a_Layer5_FrontHair_CenterBangsAndAhoge.png')))
save('sideL', load(os.path.join(FRONT, '05b_Layer5_SideHair_Left.png')))
save('sideR', load(os.path.join(FRONT, '05c_Layer5_SideHair_RightAndBraid.png')))

ears = load(os.path.join(FRONT, '06_Layer6_FoxEars_Hairpin.png'))
earL, earR = split_lr(ears, 876)
save('earL', earL)
save('earR', earR)

brows = load(os.path.join(FRONT, '02e_Layer2_Eyebrows_Only.png'))
browL, browR = split_lr(brows, 876)
save('browL', browL)
save('browR', browR)


# ---------- 目：白目・虹彩・まつ毛に分解 ----------
def build_eye(eye, prefix):
    rgb = eye[..., :3].astype(int)
    a = eye[..., 3]
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = (r + g + b) / 3
    vis = a > 40

    # 虹彩の楕円：ティール色の画素の範囲から求め、縁取り線の分だけ広げる
    teal = vis & (g - r > 35) & (b - r > 25) & (g > 90)
    ys, xs = np.where(teal)
    cx = (xs.min() + xs.max()) / 2
    cy = (ys.min() + ys.max()) / 2
    rx = (xs.max() - xs.min()) / 2 + 6
    ry = (ys.max() - ys.min()) / 2 + 5
    yy, xx = np.mgrid[0:eye.shape[0], 0:eye.shape[1]]
    inside = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0

    # まつ毛：濃い紺色の画素。虹彩の内側では上の方（まぶたが被る部分）だけ
    dark = vis & (lum < 120)
    navy = dark & (b > g + 18) & (b > r + 25)  # 紺色（虹彩の暗いティールは b≒g なので除外）
    upper = yy < cy - ry * 0.62
    lash_mask = (dark & ~inside) | (navy & inside & upper)
    # 目尻・目頭の細い線も拾う
    lash = np.zeros_like(eye)
    lash[lash_mask] = eye[lash_mask]

    # 虹彩：楕円内でまつ毛以外。まつ毛に隠れていた部分は虹彩上端の色で埋める
    iris_mask = inside & vis & ~lash_mask
    iris = np.zeros_like(eye)
    iris[iris_mask] = eye[iris_mask]
    top_band = iris_mask & (yy < cy - ry * 0.2)
    fill = np.median(eye[top_band][:, :3], axis=0).astype(np.uint8) if top_band.any() else np.array([30, 80, 90], np.uint8)
    hidden = inside & lash_mask
    iris[hidden, :3] = fill
    iris[hidden, 3] = 255

    # 白目：目の形全体（まつ毛と虹彩を除いた部分の色、虹彩の位置は白で埋める）
    white_px = vis & ~lash_mask & ~inside & (lum > 170)
    white_col = np.median(eye[white_px][:, :3], axis=0).astype(np.uint8) if white_px.any() else np.array([250, 250, 252], np.uint8)
    sclera = eye.copy()
    sclera[lash_mask, 3] = 0
    sclera[inside & vis, :3] = white_col
    sclera[inside & vis, 3] = 255
    # まつ毛に覆われている白目部分も埋めておく（虹彩が動いても穴が開かないように）
    sclera[inside & lash_mask, :3] = white_col
    sclera[inside & lash_mask, 3] = 255

    # 3層とも同じ切り抜き範囲にそろえる
    full = (a > 8)
    ys2, xs2 = np.where(full)
    l, t = max(0, xs2.min() - 6), max(0, ys2.min() - 6)
    rr, bb = min(eye.shape[1], xs2.max() + 7), min(eye.shape[0], ys2.max() + 7)
    for nm, arr in (('Sclera', sclera), ('Iris', iris), ('Lash', lash)):
        crop = arr[t:bb, l:rr].copy()
        crop[crop[..., 3] == 0, :3] = 0
        Image.fromarray(crop).save(os.path.join(OUT, prefix + nm + '.webp'), 'WEBP', quality=95, alpha_quality=100, method=6)
    parts[prefix] = {
        'x': int(l), 'y': int(t), 'w': int(rr - l), 'h': int(bb - t),
        'irisCx': float(cx - l), 'irisCy': float(cy - t), 'irisRx': float(rx), 'irisRy': float(ry)
    }


eyes = load(os.path.join(FRONT, '02d_Layer2_Eyes_Only.png'))
eyeL, eyeR = split_lr(eyes, 876)
build_eye(eyeL, 'eyeL')
build_eye(eyeR, 'eyeR')

# ---------- 口 ----------
MOUTHS = {
    'mOrig': '00_mouthOrig_SubtleSmile.png',
    'mClosedSmile': '01_Mouth_ClosedSmile_v1.png',
    'mOpenSmile': '02_Mouth_Open_A_v1.png',
    'mTeethSmile': '03_Mouth_SmileTeeth_I_v1.png',
    'mRound': '04_Mouth_Round_UO_v1.png',
    'mA': '05_Mouth_Vowel_A.png',
    'mI': '06_Mouth_Vowel_I_Teeth.png',
    'mU': '07_Mouth_Vowel_U_Puckered.png',
    'mE': '08_Mouth_Vowel_E.png',
    'mO': '09_Mouth_Vowel_O.png',
}
for k, f in MOUTHS.items():
    save(k, load(os.path.join(MOUTH, f)))

# ---------- エフェクト（4x2 シート） ----------
fx = load(os.path.join(SHEET, '03_ExpressionEffects_4x2_Sheet.png'))
FX = ['fxTears', 'fxSweat', 'fxAnger', 'fxGloom', 'fxSparkle', 'fxHearts', 'fxBlush', None]
cw, ch = fx.shape[1] // 4, fx.shape[0] // 2
for i, name in enumerate(FX):
    if not name:
        continue
    cx, cy = (i % 4) * cw, (i // 4) * ch
    cell = fx[cy:cy + ch, cx:cx + cw]
    save(name, cell)  # x, y はコマ内の位置（エフェクトは顔に対して相対配置するので未使用）

with open(os.path.join(OUT, 'parts.json'), 'w', encoding='utf-8') as f:
    json.dump(parts, f, indent=1, ensure_ascii=False)
print('done', len(parts) - 1, 'parts')
