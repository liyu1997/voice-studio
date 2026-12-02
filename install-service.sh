#!/usr/bin/env bash
# 安装为 macOS 登录自启服务（LaunchAgent），关掉终端也不会停。
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
LABEL="com.yiming.voicestudio"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="$DIR/.venv/bin/python"

if [ ! -x "$PY" ]; then
  echo "缺少虚拟环境：$PY"
  echo "先运行一次 ./start.sh 让它自动创建。"
  exit 1
fi

mkdir -p "$DIR/logs" "$HOME/Library/LaunchAgents"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>-u</string>
    <string>$DIR/server.py</string>
    <string>--port</string>
    <string>8788</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$DIR</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>ThrottleInterval</key>
  <integer>5</integer>
  <key>StandardOutPath</key>
  <string>$DIR/logs/voice-studio.log</string>
  <key>StandardErrorPath</key>
  <string>$DIR/logs/voice-studio.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl enable "gui/$(id -u)/$LABEL"
launchctl kickstart -k "gui/$(id -u)/$LABEL"

sleep 1
if curl -fsS --max-time 5 http://127.0.0.1:8788/api/health >/dev/null; then
  echo "▸ 已安装并启动：$LABEL"
  echo "▸ 网站：http://127.0.0.1:8788"
  echo "▸ 日志：$DIR/logs/voice-studio.log"
else
  echo "▸ 服务已加载，但健康检查没通过，请查看 $DIR/logs/voice-studio.log"
fi
