#!/usr/bin/env bash
# 安装 Cloudflare Tunnel 为 macOS 登录自启服务，提供固定公网地址。
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
RUNTIME="$HOME/.voicestudio"
LABEL="com.yiming.voicestudio.tunnel"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/voicestudio-tunnel.log"

if ! command -v cloudflared >/dev/null 2>&1; then
  echo "找不到 cloudflared，请先 brew install cloudflared"
  exit 1
fi
if [ ! -f "$DIR/cloudflared.yml" ]; then
  echo "缺少 $DIR/cloudflared.yml"
  exit 1
fi

# launchd 不能读取 ~/Downloads（macOS TCC），运行时文件放到 ~/.voicestudio
mkdir -p "$RUNTIME" "$HOME/Library/LaunchAgents" "$(dirname "$LOG")"
cp "$DIR/cloudflared.yml" "$RUNTIME/cloudflared.yml"

cat > "$RUNTIME/run-tunnel.sh" <<'RUN'
#!/bin/bash
cd "$HOME/.voicestudio" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
exec /opt/homebrew/bin/cloudflared tunnel --config "$HOME/.voicestudio/cloudflared.yml" --no-autoupdate run voice-studio
RUN
chmod +x "$RUNTIME/run-tunnel.sh"

cat > "$PLIST" <<PLIST_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$RUNTIME/run-tunnel.sh</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>ThrottleInterval</key>
  <integer>5</integer>
  <key>StandardOutPath</key>
  <string>$LOG</string>
  <key>StandardErrorPath</key>
  <string>$LOG</string>
</dict>
</plist>
PLIST_END

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl enable "gui/$(id -u)/$LABEL"
launchctl kickstart -k "gui/$(id -u)/$LABEL"

# ---- 看门狗 ----
# cloudflared 会“假活”：本地 /ready 还报着健康连接，Cloudflare 边缘却已经把它断开，
# 外网就一直是 Error 1033。看门狗每分钟核对一次边缘的 connector 数 + 公网健康，
# 连续失败才重启 tunnel，避免抖动误伤。
WATCH_LABEL="$LABEL.watchdog"
WATCH_PLIST="$HOME/Library/LaunchAgents/$WATCH_LABEL.plist"
WATCH_LOG="$HOME/Library/Logs/voicestudio-watchdog.log"
if [ -f "$DIR/tunnel-watchdog.sh" ]; then
  cp "$DIR/tunnel-watchdog.sh" "$RUNTIME/tunnel-watchdog.sh"
  chmod +x "$RUNTIME/tunnel-watchdog.sh"
  cat > "$WATCH_PLIST" <<WATCH_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$WATCH_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$RUNTIME/tunnel-watchdog.sh</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>StartInterval</key>
  <integer>60</integer>
  <key>StandardOutPath</key>
  <string>$WATCH_LOG</string>
  <key>StandardErrorPath</key>
  <string>$WATCH_LOG</string>
</dict>
</plist>
WATCH_END
  launchctl bootout "gui/$(id -u)" "$WATCH_PLIST" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$WATCH_PLIST" 2>/dev/null || true
  echo "▸ 已安装看门狗：$WATCH_LABEL（日志 $WATCH_LOG）"
fi

for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 2
  if curl -fsS --max-time 8 https://voice.jujuli.com.cn/api/health >/dev/null 2>&1; then
    echo "▸ 已安装并启动：$LABEL"
    echo "▸ 公网地址：https://voice.jujuli.com.cn"
    echo "▸ 日志：$LOG"
    exit 0
  fi
done
echo "▸ 服务已加载，但公网还没通，查看 $LOG"
