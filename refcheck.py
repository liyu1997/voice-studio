#!/usr/bin/env python3
"""refcheck.py — 克隆参考音频的预处理 + 逐字稿核对。

Qwen3-TTS 的克隆是 in-context learning：把「参考音频的声学 token」和
「参考文案的文本 token」拼在一起喂给模型。两边必须说的是同一句话，
否则模型不知道参考到哪儿结束、正文从哪儿开始，就会先输出十几秒
呜啦呜啦的复述，最后才读出真正要合成的那句。

这个脚本做两件事：
1. 修参考音频：掐掉首尾静音、高通 70Hz、峰值归一到 -1dB，24k 单声道；
2. 用本地 whisper-small（CPU）把参考音频重新听一遍，和用户填的逐字稿
   比对；对不上就以识别结果为准（原稿另存，不丢）。

由 server.py 以子进程调用，依赖装在 voice-clone/.venv 里，不拖累服务进程。

用法：
  .venv/bin/python refcheck.py --ref ref.wav --transcript "参考音频里的原话" 
输出最后一行是 JSON：
  {"ok": true, "duration": 21.4, "auto_text": "...", "match": 0.79,
   "action": "replace", "engine": "whisper-small"}
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path

SR = 24000
MIN_KEEP = 3.0          # 掐静音后短于这个长度就放弃裁剪
TARGET_PEAK = 0.89      # 约 -1 dBFS
MATCH_KEEP = 0.90       # 用户稿和识别稿相似到这个程度以上就信用户稿


def _run(cmd: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def decode(path: Path, sr: int = SR):
    """ffmpeg 解成 float32 PCM，避开各版本 av / soundfile 的坑。"""
    import numpy as np

    proc = _run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1",
         "-ar", str(sr), "-"],
        timeout=120,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("ffmpeg 解码失败：" + (proc.stderr or b"")[-300:].decode("utf-8", "ignore"))
    return np.frombuffer(proc.stdout, dtype=np.float32)


def speech_bounds(x, sr: int = SR, win: float = 0.02) -> tuple[float, float]:
    """按帧能量找首尾说话位置，返回 (start_s, end_s)，带一点呼吸余量。"""
    import numpy as np

    n = int(sr * win)
    if x.size < n:
        return 0.0, x.size / sr
    m = x.size // n
    rms = np.sqrt((x[: m * n].reshape(m, n) ** 2).mean(axis=1) + 1e-12)
    db = 20.0 * np.log10(rms)
    floor = float(np.percentile(db, 10))
    threshold = float(min(max(floor + 12.0, -48.0), -28.0))
    idx = np.nonzero(db > threshold)[0]
    if idx.size == 0:
        return 0.0, x.size / sr
    start = max(0.0, idx[0] * win - 0.15)
    end = min(x.size / sr, (idx[-1] + 1) * win + 0.25)
    return float(start), float(end)


def prepare(ref: Path, dst: Path) -> dict:
    """掐首尾静音 + 高通 + 峰值归一，写回 24k 单声道 wav。"""
    import numpy as np

    x = decode(ref)
    total = x.size / SR
    start, end = speech_bounds(x)
    if end - start < MIN_KEEP:
        start, end = 0.0, total
    seg = x[int(start * SR): int(end * SR)]
    peak = float(np.abs(seg).max()) if seg.size else 0.0
    gain_db = 20.0 * np.log10(TARGET_PEAK / peak) if peak > 1e-4 else 0.0
    gain_db = float(min(max(gain_db, -12.0), 24.0))
    proc = _run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
         "-i", str(ref),
         "-af", f"highpass=f=70,volume={gain_db:.2f}dB",
         "-ar", str(SR), "-ac", "1", str(dst)],
        timeout=120,
    )
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError("参考音频预处理失败：" + (proc.stderr or b"")[-300:].decode("utf-8", "ignore"))
    return {"start": round(start, 2), "end": round(end, 2), "gain_db": round(gain_db, 1)}


def transcribe(wav: Path, model_name: str = "small") -> str:
    """whisper-small（CPU int8）听写；返回拼接后的文本。"""
    import numpy as np
    from faster_whisper import WhisperModel

    pcm = decode(wav, sr=16000)
    if pcm.size == 0:
        return ""
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        np.asarray(pcm, dtype=np.float32),
        language="zh",
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    return "".join(s.text for s in segments).strip()


def normalize(text: str) -> str:
    """只留下汉字/字母/数字，方便比对（去掉标点、空格、换行）。"""
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", text or "")


def similarity(a: str, b: str) -> float:
    a, b = normalize(a), normalize(b)
    if not a or not b:
        return 0.0
    ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
    # 长度差太多也要扣分，避免用户稿只写了一半却"看着像"
    length_ratio = min(len(a), len(b)) / max(len(a), len(b))
    return round(ratio * (0.5 + 0.5 * length_ratio), 3)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True, help="参考音频 wav（会被原地替换成处理后的版本）")
    ap.add_argument("--transcript", default="", help="用户填的逐字稿")
    ap.add_argument("--model", default="small", help="whisper 模型：tiny/base/small/medium")
    ap.add_argument("--no-trim", action="store_true", help="只做响度/滤波，不掐静音")
    args = ap.parse_args()

    ref = Path(args.ref).expanduser().resolve()
    if not ref.is_file():
        print(json.dumps({"ok": False, "error": "ref not found"}, ensure_ascii=False))
        return 2

    out: dict = {"ok": True, "engine": f"whisper-{args.model}", "action": "keep"}
    tmp = ref.with_suffix(".prep.wav")
    try:
        if not args.no_trim:
            out["prep"] = prepare(ref, tmp)
            tmp.replace(ref)
        out["duration"] = round(decode(ref).size / SR, 2)
    except Exception as exc:  # noqa: BLE001
        out["ok"] = False
        out["error"] = f"预处理失败：{exc}"
        tmp.unlink(missing_ok=True)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    try:
        auto = transcribe(ref, args.model)
        out["auto_text"] = auto
        out["match"] = similarity(args.transcript, auto)
        if auto and (not normalize(args.transcript) or out["match"] < MATCH_KEEP):
            out["action"] = "replace"
    except Exception as exc:  # noqa: BLE001
        out["ok"] = False
        out["error"] = f"听写失败：{exc}"

    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
