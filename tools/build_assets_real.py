"""実写版の元素材ZIPから、オーバーレイ用の軽量パーツを書き出す。

使い方:
    python tools/build_assets_real.py source/real/vtuber_layers_corrected_pack-v4.zip source/real/vtuber_layers_corrected_pack-v3.zip

  1つ目が最新の素材。2つ目（省略可）は、最新の素材にまだ入っていない口（い・う・え・お・笑顔）を補うための前の版

出力: assets/real/*.webp と assets/real/parts.json
  - 各パーツは透明余白を切り落とし、元キャンバス（1752x2336）上の位置 x, y を parts.json に記録
  - v3 素材は目・口が参考写真と同じ位置に揃っているので、位置の補正はせずそのまま使う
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from real_cutout import lip_mask, split_eye  # noqa: E402

def open_src(path):
    if path.lower().endswith('.zip'):
        tmp = tempfile.mkdtemp(prefix='real_')
        with zipfile.ZipFile(path) as z:
            z.extractall(tmp)
        return tmp
    return path


SRCS = [open_src(a) for a in sys.argv[1:]]
SRC = SRCS[0]

OUT = os.path.join(os.path.dirname(__file__), '..', 'assets', 'real')
os.makedirs(OUT, exist_ok=True)
CANVAS = (1752, 2336)
SPLIT_X = 921  # 顔の中心（頭部ベースの左右中央）
SIDES = ('L', 'R')

parts = {'canvas': list(CANVAS)}


def p(*names):
    """最新の素材から探し、なければ前の版から探す"""
    for src in SRCS:
        path = os.path.join(src, *names)
        if os.path.exists(path):
            return path
    raise FileNotFoundError(os.path.join(*names))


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


HEAD_BASE = None  # 色合わせの基準にする頭部ベース（後で読み込む）


def match_skin(arr):
    """顔パーツの写真（肌つきのパッチ）の肌色を頭部ベースに合わせ、継ぎ目の色ムラを減らす"""
    a = arr[..., 3].astype(int)
    ring = (a > 40) & (a < 200) & (HEAD_BASE[..., 3] > 200)  # ぼかした縁の肌部分
    if ring.sum() < 50:
        return arr
    src = arr[ring][:, :3].astype(float).mean(0)
    dst = HEAD_BASE[ring][:, :3].astype(float).mean(0)
    gain = np.clip(dst / np.maximum(src, 1), 0.85, 1.15)
    out = arr.copy()
    out[..., :3] = np.clip(arr[..., :3] * gain, 0, 255).astype(np.uint8)
    return out


def feature_box(arr):
    """パッチの中で肌色から大きく外れる部分（唇・口の中・目）の範囲を返す"""
    a = arr[..., 3].astype(int)
    rgb = arr[..., :3].astype(float)
    ring = (a > 40) & (a < 200)
    skin = np.median(rgb[ring], axis=0) if ring.sum() > 20 else np.median(rgb[a > 200], axis=0)
    dist = np.sqrt(((rgb - skin) ** 2).sum(-1))
    m = (a > 200) & (dist > 32)
    ys, xs = np.where(m)
    return {'fx': int(xs.min()), 'fy': int(ys.min()), 'fw': int(xs.max() - xs.min() + 1), 'fh': int(ys.max() - ys.min() + 1)}


def split_lr(arr, split_x=SPLIT_X):
    left, right = arr.copy(), arr.copy()
    left[:, split_x:, 3] = 0
    right[:, :split_x, 3] = 0
    return left, right


# 瞳の中心の目安（参考写真での目の中心）
IRIS_HINT = {'L': (770, 962), 'R': (1080, 968)}


def eye_layer(name, path, movable_iris=False):
    """v3 以降の素材は目が参考写真と同じ位置・大きさなので、そのまま左右に分けて肌色だけ合わせる。
    movable_iris のときは瞳を別レイヤー（name+'Iris'）にし、目元からは瞳を消して白目で埋め、
    瞳を切り抜く範囲（目の開いた部分 name+'Open'）も書き出す"""
    for side, half in zip(SIDES, split_lr(load(path))):
        arr = match_skin(half)
        res = split_eye(arr, IRIS_HINT[side]) if movable_iris else None
        if res is None:
            save(name + side, arr)
            continue
        base, iris, opening, _ = res
        save(name + side, base)
        save(name + 'Iris' + side, iris)
        save(name + 'Open' + side, opening)


B = '01_base_layers_corrected'
# ---------- 体・頭・髪 ----------
save('hairBack', load(p(B, 'Layer1_back_hair.png')))
save('neck', load(p(B, 'Layer2A_neck_shoulders.png')))
HEAD_BASE = load(p(B, 'Layer2B_head_base_blank.png'))
save('head', HEAD_BASE)
save('outfit', load(p(B, 'Layer4_outfit_hoodie_full.png')))
# 前髪：v3 で毛先が細く自然になったので、なじませる程度に縁をわずかにぼかす
from PIL import ImageFilter
bangs = load(p(B, 'Layer5A_hair_bangs_crown.png'))
soft = np.array(Image.fromarray(bangs[..., 3]).filter(ImageFilter.GaussianBlur(1.2)))
bangs[..., 3] = np.minimum(bangs[..., 3], soft)
save('bangs', bangs)
# 横髪：v3 で耳の上半分にかかる短い髪になったので使う
save('sideL', load(p(B, 'Layer5B_hair_side_left.png')))
save('sideR', load(p(B, 'Layer5C_hair_side_right.png')))
save('blush', load(p('04_expression_extras', 'blush_cheeks.png')))

# メガネ：レンズの白いもや（半透明の部分）を消してフレームだけ残す
glasses = load(p(B, 'Layer6_glasses.png'))
lens = glasses[..., 3] < 140
glasses[lens, 3] = (glasses[lens, 3] * 0.12).astype(np.uint8)
save('glasses', glasses)

# ---------- 目（4状態、左右に分割） ----------
E = '02_eye_expressions_corrected'
eye_layer('eyeNormal', p(E, 'eyes_normal.png'), movable_iris=True)
eye_layer('eyeHalf', p(E, 'eyes_half_closed.png'), movable_iris=True)
eye_layer('eyeClosed', p(E, 'eyes_closed.png'))
eye_layer('eyeSmile', p(E, 'eyes_smile.png'))

# ---------- 眉（左右に分割） ----------
for name, path in (('browNormal', p(B, 'Layer2D_eyebrows_normal.png')),
                   ('browAngry', p('04_expression_extras', 'eyebrows_angry.png')),
                   ('browTroubled', p('04_expression_extras', 'eyebrows_troubled.png'))):
    l, r = split_lr(load(path))
    save(name + 'L', l)
    save(name + 'R', r)

# ---------- 口 ----------
# 閉じ口・小さく開いた口・「あ」は修正版（同じ楕円パッチ）。い・う・え・お・笑顔は修正版が届くまで
# v3 に入っていた前回の素材（05_legacy_mouth_vowels）を使う
LIP_BOX_OVERRIDE = {'mNeutral': (780, 1243, 272, 78), 'mSmall': (775, 1235, 285, 100), 'mA': (778, 1228, 282, 137),
                    'mSmile': (775, 1235, 280, 105), 'mU': (810, 1225, 215, 135)}
M, LG = '03_mouth_layers_corrected', '05_legacy_mouth_vowels'
for key, path in (('mNeutral', p(M, 'mouth_closed_neutral.png')), ('mSmall', p(M, 'mouth_small_open.png')),
                  ('mSmile', p(LG, 'mouth_smile_prev.png')),
                  ('mA', p(M, 'mouth_open_a.png')), ('mI', p(LG, 'mouth_open_i_prev.png')),
                  ('mU', p(LG, 'mouth_open_u_prev.png')), ('mE', p(LG, 'mouth_open_e_prev.png')),
                  ('mO', p(LG, 'mouth_open_o_prev.png'))):
    arr = match_skin(load(path))
    box = feature_box(arr)
    if key in LIP_BOX_OVERRIDE:  # 口の周りの影まで拾ってしまうものは手で唇の範囲を指定
        fx, fy, fw, fh = LIP_BOX_OVERRIDE[key]
        box = {'fx': fx, 'fy': fy, 'fw': fw, 'fh': fh}
    # 口の周りの肌を取り除き、唇と口の中だけにする（口を切り替えても周りの肌が変わらない）
    arr = lip_mask(arr, (box['fx'], box['fy'], box['fw'], box['fh']))
    save(key, arr)
    parts[key].update(box)  # 口の形をなめらかに補間するための唇・口の範囲

with open(os.path.join(OUT, 'parts.json'), 'w', encoding='utf-8') as f:
    json.dump(parts, f, indent=1, ensure_ascii=False)
print('done', len(parts) - 1, 'parts')
