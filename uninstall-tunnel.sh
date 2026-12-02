#!/usr/bin/env bash
# 卸载固定公网地址的 Tunnel 自启服务（不会删除 Cloudflare 上的 tunnel / DNS 记录）。
set -euo pipefail
LABEL="com.yiming.voicestudio.tunnel"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "▸ 已卸载 $LABEL"

WATCH_LABEL="$LABEL.watchdog"
WATCH_PLIST="$HOME/Library/LaunchAgents/$WATCH_LABEL.plist"
launchctl bootout "gui/$(id -u)" "$WATCH_PLIST" 2>/dev/null || true
rm -f "$WATCH_PLIST" "$HOME/.voicestudio/tunnel-watchdog.fail" "$HOME/.voicestudio/tunnel-watchdog.restart-ts"
echo "▸ 已卸载 $WATCH_LABEL"
echo "  （如需彻底删除：cloudflared tunnel delete voice-studio，并在 DNS 删除 voice 记录）"
