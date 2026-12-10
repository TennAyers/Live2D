# 実写版：作り直してほしい素材と修正プロンプト

## 作り直しが必要な素材（優先順）

| 優先 | ファイル | 今の問題 | 欲しい状態 |
|---|---|---|---|
| 1 | Layer5A 前髪・頭頂部 | 太くトゲトゲした束で、切り抜いて貼ったように見える。参考写真より重い | 参考写真と同じ長さ・量の自然な前髪。毛先は細く少し透ける |
| 2 | Layer5B / 5C 横髪 | あごまで垂れる長い毛束（参考写真にない）。顔のバランスが崩れるため今は未使用 | 耳の上半分にかかる短いもみあげ・こめかみの髪 |
| 3 | Layer2C 目（通常）＋目の差分（半目・閉じ目・笑い目） | 左右の目が約1.8倍離れた位置に描かれている（今はスクリプトで無理やり移動・縮小） | 参考写真と同じ位置・大きさで、全差分が同じ範囲・同じ縁取りに揃っている |
| 4 | 口（閉じ・あ・い・う・え・お・笑顔）＋追加の中間口 | 差分ごとに肌パッチの大きさがバラバラ。中間の形がない | 全差分が同じ楕円の肌パッチ・同じ唇の中心。「小さく開いた口」も追加 |
| 5 | Layer2B 頭部ベース | 閉じた目・すぼめた唇がうっすら残っている | 目・眉・口を完全に消し、なめらかな肌で埋めた状態 |

**今のままで使える素材**：Layer1 後ろ髪、Layer2A 首・肩、Layer4 パーカー、Layer6 メガネ、眉3種、照れチーク

**不要な素材（作らなくてよい）**：02_eye_parts（白目・虹彩などの分解パーツ）、wink、腕・手ポーズ（バストアップでは使わない）

## 修正プロンプト（Nano Banana に貼り付け）

````
【Nano Banana 3 Photorealistic VTuber Layer Decomposition — Correction Pass】

[Task]
Using the SAME reference photo as before (front-facing bust-up, glasses, brown hoodie), regenerate ONLY the layers listed below.
Every output must be pixel-registered to the reference photo itself: same canvas size (1752 x 2336, 3:4), same framing, same scale, same head position.
If I place any layer directly on top of the reference photo, every feature must land on exactly the same pixels as in the photo.
Keep all previously approved layers (back hair, neck/shoulders, hoodie, glasses, eyebrows) unchanged.

[Global Rules]
* Pixel registration to the reference photo is the top priority. Do NOT re-center, enlarge, spread apart, or re-proportion any facial feature. Eye-to-eye distance, eye size, mouth width, and mouth height must match the reference photo exactly.
* Photorealistic identity lock: preserve the real person's face, skin texture, pores, natural color, and soft indoor lighting. No beautification, no idealized "AI face", no enlarged or brightened irises, no pure-white sclera.
* True RGBA PNG with clean alpha. No baked background, no halos.
* Feature patches (eyes, mouth) are small skin patches with a soft feathered edge so they blend into the head base. Inside each set, ALL variants must use the IDENTICAL patch mask (same position, same size, same oval shape, same feather width). Only the feature inside the patch changes.

[Layer 2B — Head Base, fully blank]
* Head, face, ears, jaw, and chin only. Cut cleanly along the jaw.
* Completely remove the eyes (lids, lashes, creases), eyebrows, and lips. Inpaint with smooth, continuous skin that matches the surrounding skin and lighting.
* There must be NO trace of closed eyes, eyelid lines, or pursed lips left on the base.

[Eye Set — Layer 2C + expressions (4 files)]
Files: eyes_normal, eyes_half_closed, eyes_closed, eyes_smile
* Both eyes in one file per state, at the exact positions and sizes of the reference photo (the eyes sit at the centers of the glasses lenses).
* Natural, relaxed eyes exactly like the reference. Iris size, color, and darkness as in the photo. Keep the natural slightly narrow eye shape.
* half_closed: upper lid lowered to about half. closed: relaxed natural closure (a soft lash line, not a squeezed line). smile: gentle smiling eyes with slightly raised lower lids.
* All 4 files use the identical patch mask around each eye (same oval area that covers lids and crease, feathered edge).

[Mouth Set (8 files)]
Files: mouth_closed_neutral, mouth_small_open, mouth_open_a, mouth_open_i, mouth_open_u, mouth_open_e, mouth_open_o, mouth_smile
* mouth_small_open is NEW: lips slightly parted (about 1/3 of open_a), for smooth lip-sync transitions.
* All 8 files: the same oval skin patch (covering from under the nose to above the chin), identical position, size, and feather. The center of the lips stays at the same pixel in every file; the corners of the mouth move naturally for each vowel.
* Natural Japanese vowel shapes at a relaxed speaking size, not exaggerated. Teeth and tongue look natural and match the person's real teeth.
* Keep the skin color inside the patch identical to the head base so there is no visible seam.

[Layer 5A — Bangs & Crown]
* Match the reference photo exactly: same length (ending at the eyebrows), same volume, same parting, and same natural, slightly messy texture.
* Fine, tapered, slightly translucent tips; individual strands visible. NOT thick, spiky, comb-like clumps, NOT a helmet.
* Exclude the temple/side hair (made separately below).

[Layer 5B / 5C — Side Hair (viewer's left / right)]
* SHORT temple and sideburn hair only, exactly as in the reference photo: it covers the upper half of the ear and ends around the middle of the ear.
* NO long locks hanging down the cheek or jaw.
* Give each a small rounded root that tucks under Layer 5A's crown so it can sway slightly.

[Final Check]
* Stack: Layer 1 → 2A → 2B → eyes_normal → eyebrows → mouth_closed_neutral → Layer 4 → 5A/5B/5C → Layer 6. The result must look identical to the reference photo, with no seams, no doubled features, and no misaligned eyes.
* Switching any eye or mouth variant must change ONLY the feature; the surrounding skin and patch edge must stay identical.
````

## 受け取ったら
新しい素材を `source/real/` に置いて知らせてください。目の位置の無理な補正をやめ、口の中間形も使ってさらになめらかにします。
