#!/bin/bash
# Cloudflare Tunnel 看门狗（每分钟跑一次）
#
# 为什么需要它：
#   本机 cloudflared 可能“假活”——本地 metrics 的 /ready 还报着 2 条健康连接，
#   但 Cloudflare 边缘那头已经把这个 connector 判死，外网就是 Error 1033。
#   旧版只看 /ready，这种半开连接永远发现不了，会一直挂着直到手动重启。
#
# 判定优先级：
#   1. Cloudflare 边缘报告的 connector 数（权威，走 API）：连续 2 次为 0 → 重启
#   2. 拿不到边缘状态时，退回公网 /api/health：连续 2 次不通 → 重启
#   3. 本机 /ready 为 0 只作为参考日志（边缘说活着就不动）
#   重启后 150 秒内不判定；且 10 分钟内最多重启一次，避免网络抖动时连环重启。
#
# 状态：~/.voicestudio/tunnel-watchdog.fail、~/.voicestudio/tunnel-watchdog.restart-ts
# 日志：~/Library/Logs/voicestudio-watchdog.log

PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
TUNNEL="voice-studio"
CONF="$HOME/.voicestudio/cloudflared.yml"
LABEL="com.yiming.voicestudio.tunnel"
LOG="$HOME/Library/Logs/voicestudio-watchdog.log"
STATE="$HOME/.voicestudio/tunnel-watchdog.fail"
RESTART_STAMP="$HOME/.voicestudio/tunnel-watchdog.restart-ts"
PUBLIC="https://voice.jujuli.com.cn/api/health"
COOLDOWN=150      # 重启后等这么久再判定
RESTART_GAP=600   # 两次重启之间至少隔这么久

mkdir -p "$(dirname "$LOG")" "$(dirname "$STATE")"

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

now=$(date +%s)
last_restart=$(cat "$RESTART_STAMP" 2>/dev/null || echo 0)
case "$last_restart" in ''|*[!0-9]*) last_restart=0 ;; esac
if [ $((now - last_restart)) -lt "$COOLDOWN" ]; then
  exit 0
fi

# ---- 上一轮计数 ----
edge_fail=0
public_fail=0
if [ -f "$STATE" ]; then
  # shellcheck disable=SC1090
  . "$STATE" >/dev/null 2>&1 || true
fi
case "$edge_fail" in ''|*[!0-9]*) edge_fail=0 ;; esac
case "$public_fail" in ''|*[!0-9]*) public_fail=0 ;; esac

# ---- 本机 /ready（仅参考） ----
ready="$(curl -fsS --max-time 5 http://127.0.0.1:20241/ready 2>/dev/null || true)"
local_ok=0
printf '%s' "$ready" | grep -Eq '"readyConnections"[[:space:]]*:[[:space:]]*[1-9]' && local_ok=1

# ---- 边缘视角（权威） ----
edge_known=0
edge_count=0
info="$(cloudflared tunnel --config "$CONF" info "$TUNNEL" 2>/dev/null || true)"
if [ -n "$info" ]; then
  edge_known=1
  edge_count=$(printf '%s\n' "$info" | grep -cE '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}[[:space:]]')
fi

# ---- 公网健康（兜底） ----
public_ok=0
if curl -fsS --max-time 10 "$PUBLIC" >/dev/null 2>&1; then
  public_ok=1
fi

reason=""
if [ "$edge_known" -eq 1 ] && [ "$edge_count" -eq 0 ]; then
  public_fail=0
  edge_fail=$((edge_fail + 1))
  log "边缘报告 0 个 connector，本机 /ready 健康连接=${local_ok}（${edge_fail}/2）"
  [ "$edge_fail" -ge 2 ] && reason="边缘 0 connector（本机连接已半开失效）"
elif [ "$edge_known" -eq 0 ] && [ "$public_ok" -eq 0 ]; then
  edge_fail=0
  public_fail=$((public_fail + 1))
  log "公网 /api/health 不通，且拿不到边缘状态（${public_fail}/2）"
  [ "$public_fail" -ge 2 ] && reason="公网不可达且边缘状态未知"
else
  if [ "$edge_fail" -ne 0 ] || [ "$public_fail" -ne 0 ]; then
    log "恢复正常（ready=${local_ok} edge=${edge_known:+$edge_count} public=${public_ok}）"
  elif [ "$edge_known" -eq 1 ] && [ "$local_ok" -eq 0 ]; then
    log "本机 /ready 无健康连接，但边缘仍有 ${edge_count} 个 connector，暂不重启"
  fi
  edge_fail=0
  public_fail=0
fi

printf 'edge_fail=%s\npublic_fail=%s\n' "$edge_fail" "$public_fail" >"$STATE"

if [ -z "$reason" ]; then
  exit 0
fi

if [ $((now - last_restart)) -lt "$RESTART_GAP" ]; then
  log "命中重启条件（$reason），但 10 分钟内已重启过，等下一轮"
  exit 0
fi

log "重启 $LABEL：$reason"
if ! launchctl kickstart -k "gui/$(id -u)/$LABEL" >>"$LOG" 2>&1; then
  log "kickstart 失败，尝试重新 bootstrap"
  launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$LABEL.plist" >>"$LOG" 2>&1 || true
fi
date +%s >"$RESTART_STAMP"
printf 'edge_fail=0\npublic_fail=0\n' >"$STATE"

# 20 秒后回写结果，方便事后确认重启有没有救回来
sleep 20
after="$(curl -fsS --max-time 8 "$PUBLIC" 2>/dev/null || true)"
if printf '%s' "$after" | grep -q '"ok"'; then
  log "重启后公网已恢复"
else
  log "重启后公网仍不通，下一轮继续观察"
fi
