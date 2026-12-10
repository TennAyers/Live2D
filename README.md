# Live2D VTuber オーバーレイ（実写版：real-person ブランチ）

> このブランチは実写の人物写真から作ったパーツで動くオーバーレイです。アニメキャラ版は `overlay` ブランチにあります。

デスクトップ画面の最前面にキャラクターを透過オーバーレイ表示するアプリです。
他のアプリ（ゲーム・ブラウザ・エディタなど）を操作していても視線と顔がマウスに追従し、マイクでの口パクやショートカットでの表情切替ができます。

## 起動方法
`start-overlay.bat` をダブルクリックして起動します（初回のみ自動で依存パッケージをインストールします）。

## 操作方法
- **移動**: キャラクターを左ドラッグ
- **拡大 / 縮小**: キャラクター上でマウスホイール
- **メニュー表示**: キャラクターにマウスを乗せると下部に操作バーが表示されます
- **透明余白**: キャラクター以外の透明部分は自動で後ろのウィンドウをクリックできます

## グローバルショートカット（他アプリ操作中でも有効）
- `Ctrl + Shift + 1〜8`: 表情切替（1:通常 / 2:笑顔 / 3:怒り / 4:悲しい / 5:驚き / 6:ジト目 / 7:ウインク / 8:照れ）
- `Ctrl + Shift + L`: クリック透過ロック ON / OFF（ONにするとキャラ本体もクリック透過になります）
- `Ctrl + Shift + M`: マイク口パク ON / OFF
- `Ctrl + Shift + H`: オーバーレイの表示 / 非表示

※タスクトレイのアイコンを右クリックすると、ロック解除・位置リセット・終了などがいつでも行えます。

## フォルダ構成
```
Live2D_test/
├─ main.js / preload.js / overlay.html   … デスクトップオーバーレイ本体（Electron）
├─ start-overlay.bat                     … オーバーレイの起動
├─ index.html / start.bat                … ブラウザ版の表情コントロール画面（旧キャラ素材を使用）
├─ assets/
│  ├─ real/ … 実写版オーバーレイのパーツ（WebP）と位置情報 parts.json
│  ├─ v2/   … アニメキャラ版のパーツ（このブランチでは未使用）
│  └─ v1/   … 旧キャラ素材（index.html が使用）
├─ tools/build_assets_real.py            … 実写版の元素材ZIPから assets/real を生成
├─ tools/build_assets.py                 … アニメキャラ版の元素材から assets/v2 を生成
└─ source/  … 元素材置き場（ZIP など。容量が大きいので Git には入れない）
   ├─ real/real_complete_41files-v2.zip
   └─ anime/vtuber_character_layers.zip
```

## パーツの作り直し
元素材を差し替えたときは、次のコマンドで `assets/real` を作り直します（Pillow と numpy が必要）。
```
python tools/build_assets_real.py source/real/real_complete_41files-v2.zip
```
元素材の目のレイヤーは左右の目が離れすぎているため、スクリプト内の `EYE_DST`（参考写真での目の位置）と
`EYE_SCALE` に合わせて片目ずつ配置し直しています。
