"""実写版の元素材ZIPから、オーバーレイ用の軽量パーツを書き出す。

使い方:
    python tools/build_assets_real.py source/real/real_complete_41files-v2.zip

出力: assets/real/*.webp と assets/real/parts.json
  - 各パーツは透明余白を切り落とし、元キャンバス（1752x2336）上の位置 x, y を parts.json に記録
  - 目のレイヤーは元素材で左右の目が離れすぎている（約1.8倍）ため、参考写真 ref_02 の目の位置へ
    片目ずつ縮小・移動して配置し直す
  - 目・眉・目の表情差分は左右に分割（片目ずつ開閉・ウインクできるように）
  - メガネのレンズ部分の白いもやを消し、フレームだけ残す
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
    _tmp = tempfile.mkdtemp(prefix='real_')
    with zipfile.ZipFile(SRC) as z:
        z.extractall(_tmp)
    SRC = _tmp

OUT = os.path.join(os.path.dirname(__file__), '..', 'assets', 'real')
os.makedirs(OUT, exist_ok=True)
CANVAS = (1752, 2336)
SPLIT_X = 921  # 顔の中心（頭部ベースの左右中央）

parts = {'canvas': list(CANVAS)}


def p(*names):
    return os.path.join(SRC, *names)


def load(path):
    arr = np.array(Image.open(path).convert('RGBA'))
    arr[arr[..., 3] < 10, 3] = 0  # ほぼ透明なノイズを消す
    return arr


def save(name, arr, pad=2):
    a = arr[..., 3]
    ys, xs = np.where(a > 0)
    if len(xs) == 0:
        raise ValueError(f'{name}: empty layer')
    l, t = max(0, xs.min() - pad), max(0, ys.min() - pad)
    r, b = min(arr.shape[1], xs.max() + 1 + pad), min(arr.shape[0], ys.max() + 1 + pad)
    crop = arr[t:b, l:r].copy()
    crop[crop[..., 3] == 0, :3] = 0
    Image.fromarray(crop).save(os.path.join(OUT, name + '.webp'), 'WEBP', quality=93, alpha_quality=100, method=6)
    parts[name] = {'x': int(l), 'y': int(t), 'w': int(r - l), 'h': int(b - t)}


def split_lr(arr, split_x=SPLIT_X):
    left, right = arr.copy(), arr.copy()
    left[:, split_x:, 3] = 0
    right[:, :split_x, 3] = 0
    return left, right


# ---------- 目の再配置 ----------
# 元素材の白目（eye_01_sclera）の左右の中心と幅を基準に、参考写真で測った目の位置・幅へ合わせる
EYE_SRC = {'L': (606.0, 983.0), 'R': (1144.0, 984.0)}   # 元素材の白目の中心
EYE_DST = {'L': (765.0, 966.0), 'R': (1080.0, 970.0)}   # 参考写真での目の中心
EYE_SCALE = 0.70                                          # 白目の幅 約204px → 約143px


def relocate(arr, side):
    """片側の目のレイヤーを、白目の中心を支点に縮小して参考写真の位置へ移す"""
    sx, sy = EYE_SRC[side]
    dx, dy = EYE_DST[side]
    s = EYE_SCALE
    im = Image.fromarray(arr)
    # 出力座標 (X, Y) → 入力座標 ((X - dx) / s + sx, (Y - dy) / s + sy)
    coeffs = (1 / s, 0, sx - dx / s, 0, 1 / s, sy - dy / s)
    out = im.transform(CANVAS, Image.AFFINE, coeffs, resample=Image.BICUBIC)
    return np.array(out)


def eye_layer(name, path):
    arr = load(path)
    left, right = split_lr(arr, split_x=876)  # 元素材の左右の目の間（目の再配置前の位置で分割）
    save(name + 'L', relocate(left, 'L'))
    save(name + 'R', relocate(right, 'R'))


# ---------- 体・頭・髪 ----------
save('hairBack', load(p('01_base_layers', 'Layer1_back_hair.png')))
save('neck', load(p('01_base_layers', 'Layer2A_neck_shoulders.png')))
save('head', load(p('01_base_layers', 'Layer2B_head_base_blank.png')))
save('outfit', load(p('01_base_layers', 'Layer4_outfit_hoodie_full.png')))
save('bangs', load(p('01_base_layers', 'Layer5A_hair_bangs_crown.png')))
save('sideL', load(p('01_base_layers', 'Layer5B_hair_side_left.png')))
save('sideR', load(p('01_base_layers', 'Layer5C_hair_side_right.png')))
save('blush', load(p('05_expression_extras', 'blush_cheeks.png')))

# メガネ：レンズの白いもや（半透明の部分）を消してフレームだけ残す
glasses = load(p('01_base_layers', 'Layer6_glasses.png'))
lens = glasses[..., 3] < 140
glasses[lens, 3] = (glasses[lens, 3] * 0.12).astype(np.uint8)
save('glasses', glasses)

# ---------- 目 ----------
eye_layer('eyeNormal', p('01_base_layers', 'Layer2C_eyes_normal.png'))
eye_layer('eyeHalf', p('03_eye_expressions', 'eyes_half_closed.png'))
eye_layer('eyeClosed', p('03_eye_expressions', 'eyes_closed.png'))
eye_layer('eyeSmile', p('03_eye_expressions', 'eyes_smile.png'))
eye_layer('eyeSclera', p('02_eye_parts', 'eye_01_sclera.png'))
eye_layer('eyeIris', p('02_eye_parts', 'eye_02_iris_pupil.png'))
eye_layer('eyeHighlight', p('02_eye_parts', 'eye_03_highlights.png'))
eye_layer('eyeLashUp', p('02_eye_parts', 'eye_04_upper_eyelash.png'))
eye_layer('eyeLashLow', p('02_eye_parts', 'eye_05_lower_eyelash.png'))

# ---------- 眉（左右に分割） ----------
for name, path in (('browNormal', p('01_base_layers', 'Layer2D_eyebrows_normal.png')),
                   ('browAngry', p('05_expression_extras', 'eyebrows_angry.png')),
                   ('browTroubled', p('05_expression_extras', 'eyebrows_troubled.png'))):
    l, r = split_lr(load(path))
    save(name + 'L', l)
    save(name + 'R', r)

# ---------- 口 ----------
for key, f in (('mNeutral', 'mouth_closed_neutral.png'), ('mSmile', 'mouth_smile.png'),
               ('mA', 'mouth_open_a.png'), ('mI', 'mouth_open_i.png'), ('mU', 'mouth_open_u.png'),
               ('mE', 'mouth_open_e.png'), ('mO', 'mouth_open_o.png')):
    save(key, load(p('04_mouth_layers', f)))

with open(os.path.join(OUT, 'parts.json'), 'w', encoding='utf-8') as f:
    json.dump(parts, f, indent=1, ensure_ascii=False)
print('done', len(parts) - 1, 'parts')
