#!/bin/bash
# Mac 第一次使用：解除系统对本文件夹的下载隔离，然后打开看板。只需运行一次。
DIR="$(cd "$(dirname "$0")" && pwd)"
echo "正在解除系统隔离：$DIR"
xattr -dr com.apple.quarantine "$DIR" 2>/dev/null
chmod +x "$DIR/售后仓库管理看板.app/Contents/Resources/run" "$DIR/售后仓库管理看板.app/Contents/MacOS/board"
echo "完成。正在打开看板……以后直接双击「售后仓库管理看板」即可。"
open "$DIR/售后仓库管理看板.app"
sleep 2
