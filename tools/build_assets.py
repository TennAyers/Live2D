"""vtuber_character_layers.zip からオーバーレイ用の全身・可動パーツ（assets/v2）を書き出す。

使い方:
    python tools/build_assets.py source/anime/vtuber_character_layers.zip
    python tools/build_assets.py <展開したフォルダ>      # 展開済みでも可

出力: assets/v2/*.webp と assets/v2/parts.json
  - 全身キャンバス（1752x4820）上に頭〜ブーツ・しっぽ・可動腕すべての座標を統一記録
  - 目は「白目」「虹彩」「まつ毛」の3層に分解（視線追従用）
  - 服は「内襟・背面裏地（outfitBack）」「袖なし胴体＋スカート＋コート裾（outfit）」「肩フード＆マフラー（outfitCap）」に分離
  - 腕は待機用の左右腕（armIdleL/R）と、手振り・驚き用の3関節曲げ腕（armUpper, armFore, handOpen, cuffLip）を生成
"""
import json
import os
import sys
import tempfile
import zipfile

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

SRC = sys.argv[1]
if SRC.lower().endswith('.zip'):
    _tmp = tempfile.mkdtemp(prefix='layers_')
    with zipfile.ZipFile(SRC) as z:
        z.extractall(_tmp)
    SRC = _tmp

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'assets', 'v2')
os.makedirs(OUT, exist_ok=True)

FRONT = os.path.join(SRC, '02_VTuber_Front_BustUp')
MOUTH = os.path.join(SRC, '03_Mouth_Layers_Positioned')
SHEET = os.path.join(SRC, '04_Sprite_Sheets')
TURN = os.path.join(SRC, '01_4-View_Turnaround')
GEN_ARM_PATH = os.path.join(HERE, 'gen_arm_wave.webp')

W_CANV, H_CANV = 1752, 4820
OUTFIT_OFFSET_Y = 180

# 4面図（正面列 x=0..680）を上半身キャンバス（幅1752）に位置・スケール合わせする係数
S_4V = 3.02
OX_4V = int(round(882 - 340 * S_4V))
OY_4V = int(round(1040 - 270 * S_4V))

parts = {'canvas': [W_CANV, H_CANV]}


def load(path):
    arr = np.array(Image.open(path).convert('RGBA'))
    # 画像全体にうっすら残っているほぼ透明なノイズを消す（余白の切り落としと縁のにじみ対策）
    arr[arr[..., 3] < 10, 3] = 0
    return arr


def load_full_bu(path, dy=0):
    """上半身用レイヤー（1752x2336）を全身キャンバス（1752x4820）へ配置する"""
    arr = load(path)
    canv = np.zeros((H_CANV, W_CANV, 4), dtype=np.uint8)
    canv[dy:dy + arr.shape[0], :arr.shape[1]] = arr
    return canv


def sharpen_anime(pil_rgba):
    """4面図から拡大したアニメ素材の線画と輪郭のキレを上半身素材に合わせる"""
    r, g, b, a = pil_rgba.split()
    rgb = Image.merge('RGB', (r, g, b)).filter(ImageFilter.UnsharpMask(radius=1.5, percent=155, threshold=3))
    a_arr = np.array(a, dtype=np.float32)
    a_arr = np.clip((a_arr - 96.0) * 1.45 + 115.0, 0, 255)
    a_arr[a_arr < 14] = 0
    r2, g2, b2 = rgb.split()
    return Image.merge('RGBA', (r2, g2, b2, Image.fromarray(a_arr.astype(np.uint8))))


def load_4v_aligned(filename):
    """4面図の正面キャラクターを切り出し、全身キャンバス座標に合わせて拡大配置する"""
    im = Image.open(os.path.join(TURN, filename)).convert('RGBA').crop((0, 0, 680, 1530))
    nw, nh = int(round(im.width * S_4V)), int(round(im.height * S_4V))
    im = sharpen_anime(im.resize((nw, nh), Image.Resampling.LANCZOS))
    canv = Image.new('RGBA', (W_CANV, H_CANV), (0, 0, 0, 0))
    canv.alpha_composite(im, (OX_4V, OY_4V))
    return np.array(canv)


def fast_inpaint(rgba, mask):
    """指定マスク領域（反転時に裏返る文字タグなど）を周囲の生地色で滑らかに補間する"""
    out = rgba.copy()
    _, idx = ndimage.distance_transform_edt(mask, return_indices=True)
    filled = out[..., :3][idx[0], idx[1]].astype(np.float32)
    for c in range(3):
        filled[..., c] = ndimage.gaussian_filter(filled[..., c], sigma=4.0)
    out[..., :3][mask] = np.clip(filled[mask], 0, 255).astype(np.uint8)
    return out


def save(name, arr, x0=0, y0=0, pad=2, extra=None):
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
    meta = {'x': int(x0 + l), 'y': int(y0 + t), 'w': int(r - l), 'h': int(b - t)}
    if extra:
        meta.update(extra)
    parts[name] = meta


def split_lr(arr, split_x):
    left = arr.copy()
    left[:, split_x:, 3] = 0
    right = arr.copy()
    right[:, :split_x, 3] = 0
    return left, right


# ---------- 頭・髪・首（従来座標を維持） ----------
save('hairBack', load(os.path.join(FRONT, '01_Layer1_BackHair_Solid.png')))
save('neck', load(os.path.join(FRONT, '02a_Layer2_NeckAndShoulders_Only.png')))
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


# ---------- 全身パーツ（しっぽ・脚・ブーツ・袖分離コート・スカート） ----------
outfit_bu = load_full_bu(os.path.join(FRONT, '04_Layer4_Outfit_ParkaAndScarf.png'), dy=OUTFIT_OFFSET_Y)
body_4v = load_4v_aligned('03_4view_Layer2_BaseBody_Bald.png')
inner_4v = load_4v_aligned('05_4view_Layer3_InnerOutfit_Boots.png')
coat_4v = load_4v_aligned('06_4view_Layer4_OuterParka_Scarf.png')
tail_4v = load_4v_aligned('08_4view_Layer6_FoxEars_Tail_Hairpin.png')

# 1) しっぽ（けもみみを除外して腰の付け根を支点にする）
tail = tail_4v.copy()
tail[:1800, :, :] = 0
save('tail', tail, extra={'px': 935, 'py': 2520})

# 2) 脚＋太ももベルト＋ブーツ（左右独立パーツにして膝・重心の動きに対応）
legs_skin = body_4v.copy()
legs_skin[:2550, :, :] = 0
legs_skin[:, :520, :] = 0
legs_skin[:, 1240:, :] = 0
thigh_and_boots = inner_4v.copy()
thigh_and_boots[:2875, :, :] = 0
legs_pil = Image.fromarray(legs_skin)
legs_pil.alpha_composite(Image.fromarray(thigh_and_boots))
legs_arr = np.array(legs_pil)
legL, legR = split_lr(legs_arr, 882)
save('legL', legL, extra={'px': 765, 'py': 2660})
save('legR', legR, extra={'px': 998, 'py': 2660})

# 3) 服の青い内襟とコート背面裏地を奥レイヤー（outfitBack）に分離
ys = np.arange(H_CANV)
xx_grid = np.arange(W_CANV)[None, :]
yy_grid = ys[:, None]
obu_rgb = outfit_bu[..., :3].astype(int)

outfit_collar_back = np.zeros_like(outfit_bu)
for X in range(700, 1060):
    col_a = outfit_bu[:1260, X, 3]
    nz = np.where(col_a >= 20)[0]
    if len(nz) == 0:
        continue
    top = nz[0]
    blues = np.where((col_a >= 20) & (obu_rgb[:1260, X, 2] - obu_rgb[:1260, X, 0] > 25))[0]
    if len(blues) == 0:
        continue
    end = blues[-1] + 1
    while end < 1260 and outfit_bu[end, X, 3] >= 20 and obu_rgb[end, X].max() < 110:
        end += 1
    outfit_collar_back[top:end, X] = outfit_bu[top:end, X]

outfit_bu_front = outfit_bu.copy()
outfit_bu_front[outfit_collar_back[..., 3] > 0, 3] = 0

c4_rgb = coat_4v[..., :3].astype(int)
is_coat_lining = (coat_4v[..., 3] > 20) & (yy_grid >= 2300) & (yy_grid <= 3300) & (
    xx_grid >= 500) & (xx_grid <= 1260) & (c4_rgb.max(axis=-1) < 95)
outfit_back = outfit_collar_back.copy()
outfit_back[is_coat_lining] = coat_4v[is_coat_lining]
save('outfitBack', outfit_back)

# 4) 肩フード＆マフラー上層（outfitCap：肩の回転関節を上から自然に覆う）
is_dark_hood = (outfit_bu_front[..., 3] > 20) & (obu_rgb.max(axis=-1) < 88) & (yy_grid < 1425)
is_fur_or_scarf = (outfit_bu_front[..., 3] > 20) & (yy_grid < 1275)
is_center_scarf = (outfit_bu_front[..., 3] > 20) & (xx_grid >= 600) & (xx_grid <= 1152) & (yy_grid < 1415) & (
    yy_grid < 1390 - 0.35 * np.abs(xx_grid - 876) + 95
)
cap_mask = ndimage.binary_closing(is_dark_hood | is_fur_or_scarf | is_center_scarf, iterations=2) & (outfit_bu_front[..., 3] > 10)
outfit_cap = np.zeros_like(outfit_bu_front)
outfit_cap[cap_mask] = outfit_bu_front[cap_mask]
save('outfitCap', outfit_cap)

# 5) 胴体と左右袖の分離ラインと待機腕（armIdleL / armIdleR）
seamL = np.interp(ys, [1300, 1550, 1690, 1820, 2000, 2200, 2365, 2516, 2665],
                      [ 536,  542,  540,  504,  472,  440,  416,  376,  345])
seamR = np.interp(ys, [1300, 1550, 1690, 1820, 2000, 2200, 2365, 2516, 2665],
                      [1216, 1208, 1214, 1248, 1284, 1316, 1340, 1380, 1415])

arm_4v_full = Image.new('RGBA', (W_CANV, H_CANV), (0, 0, 0, 0))
hands_4v = body_4v.copy()
hands_4v[:2350, :, :] = 0
hands_4v[3050:, :, :] = 0
hands_4v[:, 430:1330, :] = 0
arm_4v_full.alpha_composite(Image.fromarray(hands_4v))
arm_4v_full.alpha_composite(Image.fromarray(coat_4v))
arm_4v_arr = np.array(arm_4v_full)


def build_idle_arm(is_left):
    side_bu = (xx_grid < seamL[:, None] + 2) if is_left else (xx_grid > seamR[:, None] - 2)
    # 4V 側の袖口・手（y=2670 以降のコート裾本体は含めないよう外側に絞る）
    cut_4v_L = np.interp(ys, [2350, 2516, 2665, 2750, 3050], [412, 372, 342, 260, 240])
    cut_4v_R = np.interp(ys, [2350, 2516, 2665, 2750, 3050], [1344, 1384, 1418, 1500, 1520])
    side_4v = (xx_grid < cut_4v_L[:, None]) if is_left else (xx_grid > cut_4v_R[:, None])

    v4_part = np.zeros_like(arm_4v_arr)
    m_4v = side_4v & (yy_grid >= 2350) & (yy_grid <= 3020)
    v4_part[m_4v] = arm_4v_arr[m_4v]
    v4_f = v4_part.astype(np.float32)
    v4_f[2350:2410, :, 3] *= np.clip((yy_grid[2350:2410, :] - 2350.0) / 60.0, 0.0, 1.0)

    bu_part = np.zeros_like(outfit_bu_front)
    m_bu = side_bu & (~is_fur_or_scarf) & (yy_grid >= 1270) & (yy_grid <= 2514)
    bu_part[m_bu] = outfit_bu_front[m_bu]
    bu_f = bu_part.astype(np.float32)
    # 下層（v4_f）が不透明な重なり区間でのみ上層（bu_f）をフェードして半透明の透け帯を防ぐ
    has_under = v4_f[..., 3] > 160
    fade_bu = np.clip((2512.0 - yy_grid) / 80.0, 0.0, 1.0)
    bu_f[..., 3] *= np.where((yy_grid >= 2430) & has_under, fade_bu, 1.0)

    out_im = Image.fromarray(v4_f.astype(np.uint8))
    out_im.alpha_composite(Image.fromarray(bu_f.astype(np.uint8)))
    res = np.array(out_im)
    px, py = (505, 1355) if is_left else (1248, 1355)
    dist_top = np.hypot((xx_grid - px) * 0.85, yy_grid - py)
    res[(yy_grid < py) & (dist_top > 95), 3] = 0
    return res, px, py


arm_l_arr, l_px, l_py = build_idle_arm(True)
arm_r_arr, r_px, r_py = build_idle_arm(False)
save('armIdleL', arm_l_arr, extra={'px': l_px, 'py': l_py})
save('armIdleR', arm_r_arr, extra={'px': r_px, 'py': r_py})

# 6) 袖なし胴体＋プリーツスカート＋コート前裾＆水色ストラップ（outfit）
skirt_and_lower = Image.new('RGBA', (W_CANV, H_CANV), (0, 0, 0, 0))
inner_skirt = inner_4v.copy()
inner_skirt[:2050, :, :] = 0
inner_skirt[2875:, :, :] = 0
skirt_and_lower.alpha_composite(Image.fromarray(inner_skirt))

coat_front_lower = coat_4v.copy()
# y < 2665 の袖領域だけ除外し、y >= 2665 のコート裾＆水色ストラップは全て残す
slv_cut_L = np.interp(ys, [2200, 2500, 2655, 2675], [435, 376, 344, 0])
slv_cut_R = np.interp(ys, [2200, 2500, 2655, 2675], [1322, 1382, 1416, W_CANV])
exclude_sleeve = (xx_grid < slv_cut_L[:, None]) | (xx_grid > slv_cut_R[:, None])
exclude_center_lining = (xx_grid > 575) & (xx_grid < 1185) & (yy_grid > 2350)
coat_front_lower[:2250, :, :] = 0
coat_front_lower[exclude_sleeve | exclude_center_lining] = 0
skirt_and_lower.alpha_composite(Image.fromarray(coat_front_lower))
lower_arr = np.array(skirt_and_lower)

torso_mask_bu = (xx_grid >= seamL[:, None]) & (xx_grid <= seamR[:, None])
bu_torso = np.zeros_like(outfit_bu_front)
bu_torso[torso_mask_bu] = outfit_bu_front[torso_mask_bu]

bt_rgb = bu_torso[..., :3].astype(int)
is_cyan_ribbon = (bt_rgb[..., 2] - bt_rgb[..., 0] > 32) & (xx_grid > 760) & (xx_grid < 995)
is_center_dark = (bt_rgb.max(axis=-1) < 82) & (xx_grid > 815) & (xx_grid < 945)
# 白いインナーシャツの逆V字裾（中央の暗いタイ領域はそのままスカートへつなげて白い隙間を防ぐ）
y_hem = 2255.0 + 0.68 * np.abs(xx_grid - 880.0)
in_white_shirt = (xx_grid >= 648) & (xx_grid <= 1112) & (~is_cyan_ribbon) & (~is_center_dark)
hem_border = in_white_shirt & (yy_grid >= y_hem - 4.5) & (yy_grid <= y_hem) & (bu_torso[..., 3] > 180)
bu_torso[hem_border] = [24, 32, 48, 255]
bu_torso[in_white_shirt & (yy_grid > y_hem), 3] = 0

bt_f = bu_torso.astype(np.float32)
has_lower = lower_arr[..., 3] > 160
coat_fade = np.where(has_lower, np.clip((2508.0 - yy_grid) / 76.0, 0.0, 1.0), np.clip((2514.0 - yy_grid) / 14.0, 0.0, 1.0))
ribbon_fade = np.clip((2512.0 - yy_grid) / 24.0, 0.0, 1.0)
bt_f[..., 3] *= np.where(is_cyan_ribbon, ribbon_fade, np.where(in_white_shirt, 1.0, coat_fade))

torso_comp = Image.fromarray(lower_arr)
torso_comp.alpha_composite(Image.fromarray(bt_f.astype(np.uint8)))
save('outfit', np.array(torso_comp))


# ---------- 3関節曲げ腕（手振り・驚き・喜びアニメーション用） ----------
wave_raw = load(GEN_ARM_PATH)
wh, ww, _ = wave_raw.shape
wr, wg, wb, wa = wave_raw[..., 0].astype(int), wave_raw[..., 1].astype(int), wave_raw[..., 2].astype(int), wave_raw[..., 3].astype(int)
wyy, wxx = np.mgrid[0:wh, 0:ww]

# 1) 手＋手首を抽出し、手首を袖口奥へ少し延長して回転時の切れ目を防ぐ
skin_core = (wa > 80) & (wr - wb > 14) & (wr > 175) & (wg > 125) & (wb > 100) & (wxx > 560) & (wyy < 520)
lbl, n_lbl = ndimage.label(skin_core)
skin_core = ndimage.binary_fill_holes(lbl == (np.argmax(ndimage.sum(skin_core, lbl, range(1, n_lbl + 1))) + 1))

cuff_line = (wxx - 620) * (495 - 392) - (wyy - 392) * (686 - 620)
hand_mask = ((ndimage.binary_dilation(skin_core, iterations=4) & (cuff_line > 450)) | (skin_core & (cuff_line > -60))) & (wa > 10)
hand_R = np.zeros_like(wave_raw)
hand_R[hand_mask] = wave_raw[hand_mask]
wrist_band = skin_core & (cuff_line < 2400) & (cuff_line > 100)
for step in range(1, 45):
    dx, dy = int(round(-step * 0.62)), int(round(step * 0.78))
    sh = np.roll(np.roll(wrist_band, dy, axis=0), dx, axis=1)
    sh_dil = ndimage.binary_dilation(sh, iterations=2)
    hand_R[sh & (hand_R[..., 3] == 0)] = [253, 219, 205, 255]
    hand_R[sh_dil & (~sh) & (hand_R[..., 3] == 0)] = [45, 42, 58, 255]

# 2) 袖から手を除き、袖口奥を濃紺の裏地色で埋め、袖口前縁（cuffLip）を別レイヤーとして抽出
back_rim = (wxx - 624) * (605 - 356) - (wyy - 356) * (835 - 624)
remove_from_slv = ndimage.binary_dilation(skin_core, iterations=4) & (cuff_line > -40)
sleeve_R = wave_raw.copy()
sleeve_R[remove_from_slv & (back_rim >= 0)] = 0
sleeve_R[remove_from_slv & (back_rim < 0)] = [53, 67, 95, 255]

sr, sg, sb = sleeve_R[..., 0].astype(int), sleeve_R[..., 1].astype(int), sleeve_R[..., 2].astype(int)
is_navy_int = (sb - sr > 16) & (sr < 98) & (sg < 108) & (sb > 65)
lip_mask = (sleeve_R[..., 3] > 20) & (cuff_line <= 450) & (wxx > 530) & (wxx < 800) & (wyy > 355) & (wyy < 660) & (~is_navy_int)
lip_R = np.zeros_like(wave_raw)
lip_R[lip_mask] = sleeve_R[lip_mask]

# 3) 左腕用に FOX タグ・三角マークを白生地へ補間消去（文字反転を防止）
badge_box = ((wxx >= 355) & (wxx <= 495) & (wyy >= 500) & (wyy <= 700)) | (
            (wxx >= 285) & (wxx <= 375) & (wyy >= 345) & (wyy <= 455))
inner_slv = ndimage.binary_erosion(sleeve_R[..., 3] > 200, iterations=5)
sleeve_L_clean = fast_inpaint(sleeve_R, badge_box & inner_slv)

# 4) 肘関節 (445, 765) で上腕（outfitCap の奥）と前腕（outfitCap の手前）に分割
ELBOW_X, ELBOW_Y = 445, 765
dist_elbow = np.hypot(wxx - ELBOW_X, wyy - ELBOW_Y)


def split_elbow(slv):
    fore_m = (slv[..., 3] > 10) & ((wxx > 455 + (765 - wyy) * 0.14) | (dist_elbow <= 102))
    upper_m = (slv[..., 3] > 10) & ((wxx <= 465 + (765 - wyy) * 0.14) | (dist_elbow <= 102))
    up = np.zeros_like(slv)
    up[upper_m] = slv[upper_m]
    fo = np.zeros_like(slv)
    fo[fore_m] = slv[fore_m]
    return up, fo


upper_R_raw, fore_R_raw = split_elbow(sleeve_R)
upper_L_uf, fore_L_uf = split_elbow(sleeve_L_clean)

ARM_SCALE = 0.86
SH_L = (515, 1365)
SH_R = (1238, 1365)


def register_bent_side(side_tag, is_left, up_arr, fo_arr, hn_arr, lp_arr):
    """曲げ腕の各パーツを ARM_SCALE で縮小し、全身キャンバスの肩座標に合わせて保存する"""
    if is_left:
        up_arr = up_arr[:, ::-1].copy()
        fo_arr = fo_arr[:, ::-1].copy()
        hn_arr = hn_arr[:, ::-1].copy()
        lp_arr = lp_arr[:, ::-1].copy()
        ps = (ww - 220, 335)
        pe = (ww - ELBOW_X, ELBOW_Y)
        pw = (ww - 655, 440)
        sh_x, sh_y = SH_L
    else:
        ps = (220, 335)
        pe = (ELBOW_X, ELBOW_Y)
        pw = (655, 440)
        sh_x, sh_y = SH_R

    nw, nh = int(round(ww * ARM_SCALE)), int(round(wh * ARM_SCALE))
    ox = int(round(sh_x - ps[0] * ARM_SCALE))
    oy = int(round(sh_y - ps[1] * ARM_SCALE))

    for part_name, raw_part in (
        ('armUpper' + side_tag, up_arr),
        ('armFore' + side_tag, fo_arr),
        ('handOpen' + side_tag, hn_arr),
        ('cuffLip' + side_tag, lp_arr),
    ):
        scaled = np.array(Image.fromarray(raw_part).resize((nw, nh), Image.Resampling.LANCZOS))
        scaled[scaled[..., 3] < 10, 3] = 0
        save(part_name, scaled, x0=ox, y0=oy)

    parts['armJoint' + side_tag] = {
        'sx': float(sh_x),
        'sy': float(sh_y),
        'ex': round(ox + pe[0] * ARM_SCALE, 1),
        'ey': round(oy + pe[1] * ARM_SCALE, 1),
        'wx': round(ox + pw[0] * ARM_SCALE, 1),
        'wy': round(oy + pw[1] * ARM_SCALE, 1),
    }


register_bent_side('L', True, upper_L_uf, fore_L_uf, hand_R, lip_R)
register_bent_side('R', False, upper_R_raw, fore_R_raw, hand_R, lip_R)


# ---------- 目：白目・虹彩・まつ毛に分解 ----------
def build_eye(eye, prefix):
    rgb = eye[..., :3].astype(int)
    a = eye[..., 3]
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = (r + g + b) / 3
    vis = a > 40

    # 虹彩の楕円：ティール色の画素の範囲から求め、縁取り線の分だけ広げる
    teal = vis & (g - r > 35) & (b - r > 25) & (g > 90)
    ys_e, xs_e = np.where(teal)
    cx = (xs_e.min() + xs_e.max()) / 2
    cy = (ys_e.min() + ys_e.max()) / 2
    rx = (xs_e.max() - xs_e.min()) / 2 + 6
    ry = (ys_e.max() - ys_e.min()) / 2 + 5
    yy, xx = np.mgrid[0:eye.shape[0], 0:eye.shape[1]]
    inside = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0

    # まつ毛：濃い紺色の画素。虹彩の内側では上の方（まぶたが被る部分）だけ
    dark = vis & (lum < 120)
    navy = dark & (b > g + 18) & (b > r + 25)
    upper = yy < cy - ry * 0.62
    lash_mask = (dark & ~inside) | (navy & inside & upper)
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
    save(name, cell)

with open(os.path.join(OUT, 'parts.json'), 'w', encoding='utf-8') as f:
    json.dump(parts, f, indent=1, ensure_ascii=False)
print('done', len(parts) - 1, 'parts')
