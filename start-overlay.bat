@echo off
chcp 65001 >nul
cd /d "%~dp0"
set ELECTRON_RUN_AS_NODE=
if not exist "node_modules\electron" (
  echo 初回セットアップを実行しています...
  call npm install
)
.\node_modules\.bin\electron.cmd .
