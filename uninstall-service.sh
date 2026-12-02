#!/usr/bin/env bash
# 卸载登录自启服务。
set -euo pipefail
LABEL="com.yiming.voicestudio"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "▸ 已卸载 $LABEL"
