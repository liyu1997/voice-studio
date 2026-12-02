#!/usr/bin/env bash
# 安装本地音色克隆 + 文字创作引擎（Qwen3-TTS Base / VoiceDesign · MLX），并预下载模型。
# 仅支持 Apple Silicon Mac；8GB 内存可以跑，同一时间只加载一个模型。
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
CLONE_DIR="$DIR/../voice-clone"
PY="$CLONE_DIR/.venv/bin/python"

mkdir -p "$CLONE_DIR"
if [ ! -x "$PY" ]; then
  python3 -m venv "$CLONE_DIR/.venv"
fi
"$CLONE_DIR/.venv/bin/pip" install -q --upgrade pip
"$CLONE_DIR/.venv/bin/pip" install -q "mlx-audio==0.6.8" "faster-whisper==1.2.1"

echo "▸ 预下载 whisper-small（约 480MB，用来校对你的逐字稿）"
"$PY" - <<'PY'
from faster_whisper import WhisperModel
WhisperModel("small", device="cpu", compute_type="int8")
print("whisper: ok")
PY

echo "▸ 预下载 Qwen3-TTS 0.6B Base 4bit（约 1GB，首次会慢）"
"$PY" - <<'PY'
from huggingface_hub import snapshot_download
path = snapshot_download("mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit")
print("model:", path)
PY

DESIGN_DIR="$CLONE_DIR/models/Qwen3-TTS-12Hz-1.7B-VoiceDesign-4bit"
if [ -f "$DESIGN_DIR/model.safetensors" ] && [ -f "$DESIGN_DIR/speech_tokenizer/model.safetensors" ]; then
  echo "▸ 创作模型已存在，跳过下载"
else
  echo "▸ 预下载 Qwen3-TTS 1.7B VoiceDesign 4bit（约 2.3GB，首次会慢）"
  mkdir -p "$DESIGN_DIR"
  HF_HUB_DISABLE_XET=1 "$PY" - <<PY
from huggingface_hub import snapshot_download
path = snapshot_download(
    "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-4bit",
    local_dir="$DESIGN_DIR",
)
print("design model:", path)
PY
fi

echo "▸ 克隆 / 创作引擎已就绪：$PY"
echo "  重启 voice-studio 服务后，/api/health 里的 clone_engine、design_engine 会变成 true"
