#!/usr/bin/env python3
"""clone_worker.py — 用 Qwen3-TTS Base (MLX) 做零样本音色克隆。

由 server.py 以子进程方式调用，一次只跑一个任务，跑完释放 5GB 左右内存。

用法：
  .venv/bin/python clone_worker.py \
    --ref ref.wav --ref-text "参考音频里说的话" \
    --text "要合成的话" --lang zh --out out.wav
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
    ap.add_argument("--ref", required=True)
    ap.add_argument("--ref-text", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", default="zh")
    ap.add_argument("--max-tokens", type=int, default=0, help="单段最多生成多少帧（0=用模型默认）")
    ap.add_argument("--temperature", type=float, default=0.0, help="采样温度，0=用模型默认")
    ap.add_argument("--top-p", type=float, default=0.0, help="nucleus 采样，0=用模型默认")
    ap.add_argument("--repetition-penalty", type=float, default=0.0, help="重复惩罚，0=用模型默认")
    ap.add_argument("--model", default=os.environ.get(
        "VOICE_CLONE_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit"
    ))
    args = ap.parse_args()

    ref = Path(args.ref).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    if not ref.is_file():
        print(f"reference audio not found: {ref}", file=sys.stderr)
        return 2
    if not args.text.strip():
        print("empty text", file=sys.stderr)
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
    with tempfile.TemporaryDirectory(prefix="clone_") as td:
        tmp = Path(td)
        prefix = "out"
        ok = generate_audio(
            text=args.text.strip(),
            model=args.model,
            ref_audio=str(ref),
            ref_text=args.ref_text.strip(),
            lang_code=lang,
            output_path=str(tmp),
            file_prefix=prefix,
            audio_format="wav",
            join_audio=True,
            verbose=False,
            max_tokens=(args.max_tokens or None),
            temperature=(args.temperature or None),
            top_p=(args.top_p or None),
            repetition_penalty=(args.repetition_penalty or None),
        )
        candidates = sorted(tmp.glob(f"{prefix}*.wav"))
        if not ok or not candidates:
            print("voice clone generation failed (no wav produced)", file=sys.stderr)
            return 4
        # join_audio=True 时通常只有 out.wav；若有多个，拼接交给 ffmpeg 由 server 处理
        if len(candidates) == 1:
            out.write_bytes(candidates[0].read_bytes())
        else:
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
