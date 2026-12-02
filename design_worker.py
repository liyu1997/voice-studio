#!/usr/bin/env python3
"""design_worker.py — 用 Qwen3-TTS VoiceDesign (MLX) 按文字描述创作音色。

由 server.py 以子进程方式调用，一次只跑一个任务，跑完释放模型内存。

用法：
  .venv/bin/python design_worker.py \
    --prompt "三十岁左右的温柔女声，语速偏慢，尾音带一点气声" \
    --text "你好，这是一段由文字描述创作出来的声音。" \
    --lang zh --out out.wav
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

LANG_MAP = {
    "zh": "chinese",
    "cn": "chinese",
    "chinese": "chinese",
    "en": "english",
    "english": "english",
    "ja": "japanese",
    "japanese": "japanese",
    "ko": "korean",
    "korean": "korean",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", required=True, help="音色描述，例如：低沉磁性的中年男声")
    ap.add_argument("--text", required=True, help="用来生成音色样本的文案")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", default="zh")
    ap.add_argument("--model", default=os.environ.get(
        "VOICE_DESIGN_MODEL", "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-4bit"
    ))
    args = ap.parse_args()

    out = Path(args.out).expanduser().resolve()
    if not args.prompt.strip():
        print("empty voice description", file=sys.stderr)
        return 2
    if not args.text.strip():
        print("empty sample text", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)

    # 让 HuggingFace 下载时安静一点
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    try:
        from mlx_audio.tts.generate import generate_audio
    except Exception as exc:  # noqa: BLE001
        print(f"failed to import mlx_audio: {exc}", file=sys.stderr)
        return 3

    lang = LANG_MAP.get(str(args.lang).lower(), "chinese")
    with tempfile.TemporaryDirectory(prefix="design_") as td:
        tmp = Path(td)
        prefix = "out"
        ok = generate_audio(
            text=args.text.strip(),
            model=args.model,
            instruct=args.prompt.strip(),
            lang_code=lang,
            output_path=str(tmp),
            file_prefix=prefix,
            audio_format="wav",
            join_audio=True,
            verbose=False,
        )
        candidates = sorted(tmp.glob(f"{prefix}*.wav"))
        if not ok or not candidates:
            print("voice design generation failed (no wav produced)", file=sys.stderr)
            return 4
        if len(candidates) == 1:
            out.write_bytes(candidates[0].read_bytes())
        else:
            # join_audio=True 时通常只有 out.wav；若有多个，交给 ffmpeg 拼接
            import subprocess
            listing = tmp / "concat.txt"
            listing.write_text("".join(f"file '{p}'\n" for p in candidates), encoding="utf-8")
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                 "-i", str(listing), str(out)],
                check=True,
            )
    print(f"ok: {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
