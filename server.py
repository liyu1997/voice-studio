#!/usr/bin/env python3
"""剪映网感音色库 · 配音工作台

一个零依赖（除 websockets/ffmpeg）的本地 Web 服务：
  * 托管网页面（音色选择 / 试听 / 置顶 / 输入文案生成配音）
  * 提供公开 HTTP API，任何剪辑工具、脚本、快捷指令都能调用

用法：
  .venv/bin/python server.py                # http://127.0.0.1:8788
  .venv/bin/python server.py --port 9000
  VOICE_API_KEY=xxx .venv/bin/python server.py   # 开启 API Key 校验

对外接口：
  GET  /api/voices
  POST /api/tts         {"text":"...","voice":"熊二","speed":1.25}
  GET  /api/tts?text=...&voice=熊二&speed=1.25
  GET  /api/health
  GET  /api/library    试听架（已保存的生成结果）
  GET  /api            接口说明（JSON）
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import re
import subprocess
import shutil
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DATA_FILE = ROOT / "data" / "voices.json"
CACHE_DIR = ROOT / "cache"
SKILL_DIR = Path(
    os.environ.get("DOUYIN_VOICE_SKILL", str(ROOT.parent / "skills" / "douyin-voice"))
).resolve()

# LaunchAgent 的 PATH 很干净，显式补上 Homebrew，保证找得到 ffmpeg
for _bin in ("/opt/homebrew/bin", "/usr/local/bin"):
    if Path(_bin, "ffmpeg").exists() and _bin not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = _bin + os.pathsep + os.environ.get("PATH", "")

sys.path.insert(0, str(SKILL_DIR / "scripts"))
import tts  # noqa: E402  (复用 SAMI 通道 + ffmpeg 编码逻辑)

API_KEY = os.environ.get("VOICE_API_KEY", "").strip()
MAX_TEXT = 2000
CACHE_DIR.mkdir(exist_ok=True)

LIBRARY_DIR = ROOT / "library"
LIBRARY_AUDIO = LIBRARY_DIR / "audio"
LIBRARY_INDEX = LIBRARY_DIR / "index.json"
LIBRARY_MAX = int(os.environ.get("VOICE_LIBRARY_MAX", "300"))
LIBRARY_MAX_BYTES = int(os.environ.get("VOICE_LIBRARY_MAX_BYTES", str(1024 * 1024 * 1024)))
LIBRARY_DIR.mkdir(exist_ok=True)
LIBRARY_AUDIO.mkdir(exist_ok=True)

# ---------------------------------------------------------------- 音色工厂
CLONES_DIR = ROOT / "clones"
CLONES_DIR.mkdir(exist_ok=True)
CLONES_INDEX = CLONES_DIR / "index.json"
CLONE_VENV_PY = Path(os.environ.get(
    "VOICE_CLONE_PYTHON", str(ROOT.parent / "voice-clone" / ".venv" / "bin" / "python")
))
CLONE_WORKER = ROOT / "clone_worker.py"
REFCHECK = ROOT / "refcheck.py"
CLONE_MODEL = os.environ.get("VOICE_CLONE_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit")
CLONE_MODEL_HIFI = os.environ.get(
    "VOICE_CLONE_MODEL_HIFI", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit"
)
CLONE_MODEL_HQ = os.environ.get(
    "VOICE_CLONE_MODEL_HQ", "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-4bit"
)
# 0.6B 4bit 最快；0.6B 8bit 量化噪声更小、更自然，8GB 也能跑；1.7B 最像但要 16GB 内存
CLONE_MODELS = {
    "standard": {"label": "标准 · 0.6B 4bit（最快）", "repo": CLONE_MODEL, "min_ram": 0},
    "hifi": {"label": "清晰 · 0.6B 8bit（更自然）", "repo": CLONE_MODEL_HIFI, "min_ram": 0},
    "hq": {"label": "高保真 · 1.7B", "repo": CLONE_MODEL_HQ, "min_ram": 16},
}
# 克隆的采样参数：温度管语气起伏，top_p 管稳定，重复惩罚管复读
CLONE_PARAM_DEFAULTS = {"temperature": 0.9, "top_p": 1.0, "repetition_penalty": 1.05}
CLONE_PARAM_RANGES = {
    "temperature": (0.3, 1.3),
    "top_p": (0.5, 1.0),
    "repetition_penalty": (1.0, 1.3),
}
CLONE_MAX_TEXT = int(os.environ.get("VOICE_CLONE_MAX_TEXT", "300"))
CLONE_MAX_COUNT = int(os.environ.get("VOICE_CLONE_MAX_COUNT", "50"))
CLONE_MIN_REF = 3.0
CLONE_MAX_REF = 30.0
CLONE_MAX_UPLOAD = 12 * 1024 * 1024
CLONE_JOBS: dict[str, dict] = {}
# 克隆 / 创作共用同一个队列，保证同一时间只加载一个本地模型（8GB 内存更稳）
CLONE_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clone")
_clone_lock = threading.RLock()

# 音色创作（VoiceDesign）：文字描述 → 生成音色样本 → 自动变成可复用的音色
DESIGN_WORKER = ROOT / "design_worker.py"
DESIGN_MODEL_DIR = ROOT.parent / "voice-clone" / "models" / "Qwen3-TTS-12Hz-1.7B-VoiceDesign-4bit"
DESIGN_MODEL = os.environ.get(
    "VOICE_DESIGN_MODEL",
    str(DESIGN_MODEL_DIR) if DESIGN_MODEL_DIR.exists()
    else "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-4bit",
)
DESIGN_MAX_PROMPT = int(os.environ.get("VOICE_DESIGN_MAX_PROMPT", "600"))
DESIGN_MAX_TEXT = int(os.environ.get("VOICE_DESIGN_MAX_TEXT", "120"))
DESIGN_MIN_PROMPT = 4
DESIGN_JOBS: dict[str, dict] = {}
DESIGN_DIR = CLONES_DIR / "design_jobs"
DESIGN_DIR.mkdir(exist_ok=True)

VERSION = "2.6.4"
STARTED = time.time()

# ---------------------------------------------------------------- 音色数据
with DATA_FILE.open(encoding="utf-8") as fh:
    VOICES: list[dict] = json.load(fh)["voices"]

BY_ID = {v["id"]: v for v in VOICES}
BY_NAME = {v["name"].lower(): v for v in VOICES}
# 一些常用别名，方便 API 调用
ALIASES = {
    "四郎": "zh_male_silang_stream_gpu",
    "皇上": "zh_male_silang_stream_gpu",
    "紫薇": "zh_female_ziwei",
    "熊二": "zh_male_xionger_stream_gpu",
    "解说小帅": "BV411_streaming",
}


def find_voice(raw: str) -> dict | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    if raw in BY_ID:
        return BY_ID[raw]
    low = raw.lower()
    if low in BY_NAME:
        return BY_NAME[low]
    if raw in ALIASES:
        return BY_ID.get(ALIASES[raw])
    # 宽松匹配：去掉空格/大小写/连字符后比较
    norm = re.sub(r"[\s_\-]", "", low)
    for v in VOICES:
        if re.sub(r"[\s_\-]", "", v["name"].lower()) == norm:
            return v
        if re.sub(r"[\s_\-]", "", v["id"].lower()) == norm:
            return v
    return None


# ---------------------------------------------------------------- 限流
RATE_LIMIT = int(os.environ.get("VOICE_RATE_LIMIT", "30"))  # 次 / 分钟 / IP
_rate_lock = threading.Lock()
_rate: dict[str, list[float]] = {}


def allow_request(ip: str) -> bool:
    if ip in ("127.0.0.1", "::1", "localhost"):
        return True
    now = time.time()
    with _rate_lock:
        bucket = [t for t in _rate.get(ip, []) if now - t < 60]
        if len(bucket) >= RATE_LIMIT:
            _rate[ip] = bucket
            return False
        bucket.append(now)
        _rate[ip] = bucket
        if len(_rate) > 4096:  # 简单清理
            for k in [k for k, v in _rate.items() if not v or now - v[-1] > 120]:
                _rate.pop(k, None)
    return True


# ---------------------------------------------------------------- 合成
def synthesize(text: str, voice: dict, speed: float) -> tuple[bytes, bool]:
    """返回 (mp3 字节, 是否命中缓存)。分句并发合成，再统一做变速 + 响度归一。"""
    text = normalize_text(text)
    cache_key = audio_key(text, voice["id"], speed)
    cached = CACHE_DIR / f"{cache_key}.mp3"
    if cached.exists() and cached.stat().st_size > 0:
        return cached.read_bytes(), True

    chunks = tts.chunk_text(text, 280)
    with tempfile.TemporaryDirectory(dir=CACHE_DIR, prefix="tmp_") as td:
        tmp = Path(td)

        async def synth_all():
            sem = asyncio.Semaphore(4)  # 控制并发，避免一次开太多云连接

            async def one(chunk: str) -> bytes:
                async with sem:
                    return await tts.sami(chunk, voice["id"])

            return await asyncio.gather(*(one(chunk) for chunk in chunks))

        try:
            blobs = asyncio.run(synth_all())
        except BaseException as exc:  # tts.py 用 SystemExit；并发失败时可能是 CancelledError
            raise RuntimeError(str(exc) or type(exc).__name__) from exc

        oggs: list[Path] = []
        for idx, blob in enumerate(blobs):
            ogg = tmp / f"{idx}.ogg"
            ogg.write_bytes(blob)
            oggs.append(ogg)

        if len(oggs) == 1:
            inputs = ["-i", str(oggs[0])]
        else:
            listing = tmp / "concat.txt"
            listing.write_text(
                "\n".join(f"file '{p}'" for p in oggs) + "\n", encoding="utf-8"
            )
            inputs = ["-f", "concat", "-safe", "0", "-i", str(listing)]

        filters = tts.atempo_chain(speed)
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        out = tmp / "out.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", *inputs, "-filter:a", ",".join(filters),
             "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k", str(out)],
            check=True,
        )
        data = out.read_bytes()

    tmp_target = CACHE_DIR / f".{cache_key}.part"
    tmp_target.write_bytes(data)
    tmp_target.replace(cached)
    return data, False

def clamp_speed(raw) -> float:
    try:
        speed = float(raw)
    except (TypeError, ValueError):
        speed = 1.0
    return max(0.5, min(2.0, round(speed, 3)))


# ---------------------------------------------------------------- 试听架
_lib_lock = threading.RLock()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def normalize_text(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.strip())


def audio_key(text: str, speaker_id: str, speed: float) -> str:
    return hashlib.sha256(
        f"{speaker_id}|{speed:.3f}|{text}".encode("utf-8")
    ).hexdigest()


def _persist_library() -> None:
    """调用方需持有 _lib_lock。"""
    payload = {
        "items": sorted(LIB_ITEMS.values(), key=lambda x: x.get("updated_at", ""), reverse=True)
    }
    tmp = LIBRARY_INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LIBRARY_INDEX)


def _load_library() -> dict[str, dict]:
    items: dict[str, dict] = {}
    if not LIBRARY_INDEX.exists():
        return items
    try:
        data = json.loads(LIBRARY_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return items
    for item in data.get("items", []):
        item_id = str(item.get("id") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", item_id):
            continue
        if not (LIBRARY_AUDIO / f"{item_id}.mp3").exists():
            continue
        items[item_id] = item
    return items


LIB_ITEMS = _load_library()


def probe_duration(path: Path) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        return round(float((out.stdout or "").strip() or 0), 2)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def library_add(text: str, voice: dict, speed: float, cache_path: Path) -> dict | None:
    """把缓存里的 mp3 收进试听架；同音色/倍速/文案会更新而不是重复添加。"""
    if not cache_path.exists():
        return None
    item_id = audio_key(text, voice["id"], speed)
    with _lib_lock:
        item = LIB_ITEMS.get(item_id)
        dst = LIBRARY_AUDIO / f"{item_id}.mp3"
        if not dst.exists():
            shutil.copy2(cache_path, dst)
        now = now_iso()
        if item:
            item.update(
                text=text, voice_id=voice["id"], voice_name=voice["name"], speed=speed,
                duration=probe_duration(dst), bytes=dst.stat().st_size, updated_at=now,
            )
        else:
            item = {
                "id": item_id, "text": text, "voice_id": voice["id"],
                "voice_name": voice["name"], "speed": speed,
                "duration": probe_duration(dst), "bytes": dst.stat().st_size,
                "created_at": now, "updated_at": now,
            }
            LIB_ITEMS[item_id] = item

        while LIB_ITEMS and (
            len(LIB_ITEMS) > LIBRARY_MAX
            or sum(int(i.get("bytes") or 0) for i in LIB_ITEMS.values()) > LIBRARY_MAX_BYTES
        ):
            oldest = min(LIB_ITEMS.values(), key=lambda x: x.get("updated_at", ""))
            LIB_ITEMS.pop(oldest["id"], None)
            (LIBRARY_AUDIO / f"{oldest['id']}.mp3").unlink(missing_ok=True)
        _persist_library()
        return dict(item)


def library_delete(item_id: str) -> bool:
    with _lib_lock:
        item = LIB_ITEMS.pop(item_id, None)
        if not item:
            return False
        (LIBRARY_AUDIO / f"{item_id}.mp3").unlink(missing_ok=True)
        _persist_library()
        return True


def library_clear() -> int:
    with _lib_lock:
        count = len(LIB_ITEMS)
        for item_id in list(LIB_ITEMS):
            (LIBRARY_AUDIO / f"{item_id}.mp3").unlink(missing_ok=True)
        LIB_ITEMS.clear()
        _persist_library()
        return count


def library_bytes() -> int:
    with _lib_lock:
        return sum(int(i.get("bytes") or 0) for i in LIB_ITEMS.values())


# ---------------------------------------------------------------- 文案库
# 用户输入过的文案存在服务端，换浏览器 / 换手机都能看到，点一下填回输入框。
TEXTS_DIR = ROOT / "texts"
TEXTS_DIR.mkdir(exist_ok=True)
TEXTS_INDEX = TEXTS_DIR / "index.json"
TEXT_MAX_ITEMS = int(os.environ.get("VOICE_TEXT_MAX", "200"))
_texts_lock = threading.RLock()


def _text_id(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _persist_texts() -> None:
    """调用方需持有 _texts_lock。"""
    payload = {
        "items": sorted(TEXT_ITEMS.values(), key=lambda x: x.get("updated_at", ""), reverse=True)
    }
    tmp = TEXTS_INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(TEXTS_INDEX)


def _load_texts() -> dict[str, dict]:
    items: dict[str, dict] = {}
    if not TEXTS_INDEX.exists():
        return items
    try:
        data = json.loads(TEXTS_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return items
    for item in data.get("items", []):
        tid = str(item.get("id") or "")
        text = str(item.get("text") or "")
        if not re.fullmatch(r"[0-9a-f]{16}", tid) or not text:
            continue
        items[tid] = {**item, "id": tid, "text": text}
    return items


TEXT_ITEMS = _load_texts()


def texts_public() -> list[dict]:
    with _texts_lock:
        rows = sorted(TEXT_ITEMS.values(), key=lambda x: x.get("updated_at", ""), reverse=True)
        return [
            {
                "id": i["id"],
                "text": i["text"],
                "chars": len(i["text"]),
                "created_at": i.get("created_at"),
                "updated_at": i.get("updated_at"),
            }
            for i in rows
        ]


def text_save(text: str) -> dict:
    """按内容去重：同一段文案再存一次只是提到最前面。"""
    text = normalize_text(text)
    if not text:
        raise ValueError("文案不能为空")
    if len(text) > MAX_TEXT:
        raise ValueError(f"文案最多 {MAX_TEXT} 字，长文案请分段存")
    tid = _text_id(text)
    now = now_iso()
    with _texts_lock:
        item = TEXT_ITEMS.get(tid)
        if item:
            item["updated_at"] = now
        else:
            item = {"id": tid, "text": text, "created_at": now, "updated_at": now}
            TEXT_ITEMS[tid] = item
            if len(TEXT_ITEMS) > TEXT_MAX_ITEMS:
                for old_id in sorted(
                    TEXT_ITEMS, key=lambda k: TEXT_ITEMS[k].get("updated_at", "")
                )[: len(TEXT_ITEMS) - TEXT_MAX_ITEMS]:
                    TEXT_ITEMS.pop(old_id, None)
        _persist_texts()
        return {**item, "chars": len(text)}


def text_delete(tid: str) -> bool:
    with _texts_lock:
        if TEXT_ITEMS.pop(tid, None) is None:
            return False
        _persist_texts()
        return True


# ---------------------------------------------------------------- 音色工厂
LANG_LABELS = {"zh": "中文", "en": "English", "ja": "日本語", "ko": "한국어"}
CLONE_DEMO = {
    "zh": "你好，我是{name}。这是我的克隆音色，听听像不像。",
    "en": "Hello, this is {name}. This is my cloned voice. How does it sound?",
    "ja": "こんにちは、{name}です。これは私のクローン音声です。",
    "ko": "안녕하세요, {name}입니다. 제 복제 음성입니다.",
}
DESIGN_DEMO = {
    "zh": "你好，这是一段用文字创作出来的声音。",
    "en": "Hello, this is a voice created from a description.",
    "ja": "こんにちは。テキストから生まれた声です。",
    "ko": "안녕하세요. 텍스트로 만든 목소리입니다.",
}


def clone_demo_text(name: str, lang: str) -> str:
    return CLONE_DEMO.get(lang, CLONE_DEMO["zh"]).format(name=name)


def design_demo_text(lang: str) -> str:
    return DESIGN_DEMO.get(lang, DESIGN_DEMO["zh"])


def _clone_dir(clone_id: str) -> Path:
    return CLONES_DIR / clone_id


def _clone_ref(clone_id: str) -> Path:
    return _clone_dir(clone_id) / "ref.wav"


def _clone_preview(clone_id: str) -> Path:
    return _clone_dir(clone_id) / "preview.mp3"


def _persist_clones() -> None:
    payload = {"items": sorted(CLONES.values(), key=lambda x: x.get("created_at", ""), reverse=True)}
    tmp = CLONES_INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(CLONES_INDEX)


def _load_clones() -> dict[str, dict]:
    items: dict[str, dict] = {}
    if not CLONES_INDEX.exists():
        return items
    try:
        data = json.loads(CLONES_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return items
    for item in data.get("items", []):
        cid = str(item.get("id") or "")
        if not re.fullmatch(r"cl_[0-9a-f]{10}", cid):
            continue
        if not _clone_ref(cid).exists():
            continue
        items[cid] = item
    return items


CLONES = _load_clones()


def clone_public(item: dict) -> dict:
    cid = item["id"]
    preview = _clone_preview(cid)
    ref = _clone_ref(cid)
    model_key = item.get("model") or "standard"
    model = CLONE_MODELS.get(model_key, CLONE_MODELS["standard"])
    return {
        "id": cid,
        "name": item["name"],
        "kind": item.get("kind", "clone"),
        "model": model_key,
        "model_label": model["label"],
        "params": {**CLONE_PARAM_DEFAULTS, **(item.get("params") or {})},
        "prompt": item.get("prompt"),
        "sample_text": item.get("sample_text"),
        "language": item.get("language", "zh"),
        "language_label": LANG_LABELS.get(item.get("language", "zh"), item.get("language", "zh")),
        "ref_duration": item.get("ref_duration"),
        "created_at": item.get("created_at"),
        "transcript_source": item.get("transcript_source"),
        "transcript_match": item.get("transcript_match"),
        "transcript_input": item.get("transcript_input"),
        "preview_url": (
            f"/api/clones/{cid}/preview.mp3?v={int(preview.stat().st_mtime)}"
            if preview.exists() else None
        ),
        "ref_url": f"/api/clones/{cid}/ref.wav?v={int(ref.stat().st_mtime)}" if ref.exists() else None,
    }


def _clone_model_path(repo: str) -> Path | None:
    """本地模型目录：既支持 HF 仓库 id，也支持直接给目录。"""
    local = Path(os.path.expanduser(str(repo)))
    if local.is_dir():
        return local
    if "/" not in str(repo):
        return None
    cache = Path.home() / ".cache" / "huggingface" / "hub" / (
        "models--" + str(repo).replace("/", "--")
    )
    snapshots = cache / "snapshots"
    if not snapshots.is_dir():
        return None
    for snap in snapshots.iterdir():
        if (snap / "config.json").exists():
            return snap
    return None


def _total_ram_gb() -> float:
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3, 1)
    except (ValueError, OSError, AttributeError):
        return 0.0


TOTAL_RAM_GB = _total_ram_gb()


def clone_model_ready(key: str) -> bool:
    model = CLONE_MODELS.get(key)
    if not model:
        return False
    if model.get("min_ram") and TOTAL_RAM_GB and TOTAL_RAM_GB < model["min_ram"]:
        return False
    path = _clone_model_path(model["repo"])
    if not path or not (path / "config.json").exists():
        return False
    # 权重和 speech tokenizer 下载完才算可用（还在下的时候只有 config）
    weights = (path / "model.safetensors").exists() or (path / "weights.safetensors").exists()
    tokenizer = (path / "speech_tokenizer" / "config.json").exists() or (
        path / "speech_tokenizer" / "model.safetensors"
    ).exists()
    return bool(weights and tokenizer)


def clone_models_public() -> list[dict]:
    return [
        {
            "key": key,
            "label": model["label"],
            "repo": model["repo"],
            "ready": clone_model_ready(key),
            "reason": "" if clone_model_ready(key) else (
                f"需要 {model['min_ram']}GB 内存"
                if model.get("min_ram") and TOTAL_RAM_GB and TOTAL_RAM_GB < model["min_ram"]
                else "未下载"
            ),
        }
        for key, model in CLONE_MODELS.items()
    ]


def clone_params_from(payload: dict, base: dict | None = None) -> dict:
    """校验并合并采样参数；超出范围直接报错，别把模型跑崩。"""
    params = {**CLONE_PARAM_DEFAULTS, **(base or {})}
    given = payload or {}
    for key, (lo, hi) in CLONE_PARAM_RANGES.items():
        if given.get(key) is None:
            continue
        try:
            value = float(given[key])
        except (TypeError, ValueError):
            raise ValueError(f"{key} 必须是数字") from None
        if not (lo <= value <= hi):
            raise ValueError(f"{key} 需要在 {lo}–{hi} 之间")
        params[key] = round(value, 2)
    return params


def update_clone_settings(clone_id: str, payload: dict) -> dict:
    with _clone_lock:
        profile = CLONES.get(clone_id)
        if not profile:
            raise KeyError("音色不存在")
        if payload.get("model"):
            key = str(payload["model"]).strip().lower()
            if key not in CLONE_MODELS:
                raise ValueError(f"模型只有 {' / '.join(CLONE_MODELS)} 这几种")
            if key != "standard" and not clone_model_ready(key):
                model = CLONE_MODELS[key]
                if model.get("min_ram") and TOTAL_RAM_GB and TOTAL_RAM_GB < model["min_ram"]:
                    raise ValueError(
                        f"这台 Mac 只有 {TOTAL_RAM_GB:.0f}GB 内存，跑不动这个模型"
                        f"（需要 {model['min_ram']}GB），先用「清晰 8bit」"
                    )
                raise ValueError("这个模型还没下载完，先用标准版试听")
            profile["model"] = key
        params = clone_params_from(payload.get("params") or {}, profile.get("params"))
        profile["params"] = params
        profile["updated_at"] = now_iso()
        _persist_clones()
        return profile


def check_reference(wav: Path, transcript: str) -> dict:
    """调 refcheck.py：掐首尾静音 + 归一化参考音频，并用本地 whisper 核对逐字稿。

    返回 refcheck 的 JSON；失败（没装依赖 / 超时 / 解码错）返回 {}，
    调用方继续用用户填的稿子，不阻塞创建。
    """
    if not (CLONE_VENV_PY.exists() and REFCHECK.exists()):
        return {}
    try:
        proc = subprocess.run(
            [str(CLONE_VENV_PY), str(REFCHECK), "--ref", str(wav),
             "--transcript", transcript],
            capture_output=True, text=True, timeout=180, cwd=str(ROOT),
            env={**os.environ, "HF_HUB_DISABLE_PROGRESS_BARS": "1"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"refcheck skipped: {exc}", file=sys.stderr)
        return {}
    lines = (proc.stdout or "").strip().splitlines()
    if not lines:
        print(f"refcheck no output: {(proc.stderr or '')[-200:]}", file=sys.stderr)
        return {}
    try:
        data = json.loads(lines[-1])
    except ValueError:
        return {}
    if not data.get("ok"):
        print(f"refcheck failed: {data.get('error')}", file=sys.stderr)
        return {}
    return data


def create_clone_profile(name: str, transcript: str, language: str, raw: bytes) -> dict:
    if not raw:
        raise ValueError("音频为空")
    if len(raw) > CLONE_MAX_UPLOAD:
        raise ValueError("音频太大（上限 12MB）")
    language = language if language in LANG_LABELS else "zh"
    cid = "cl_" + uuid.uuid4().hex[:10]
    tmp_dir = Path(tempfile.mkdtemp(dir=CLONES_DIR, prefix="tmp_"))
    try:
        src = tmp_dir / "input.bin"
        src.write_bytes(raw)
        wav = tmp_dir / "ref.wav"
        proc = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(src),
             "-ar", "24000", "-ac", "1", str(wav)],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode != 0 or not wav.exists():
            raise ValueError("音频格式无法解析，请换 wav / mp3 / m4a / ogg 再试")
        # 掐首尾静音 + 归一化，并用 whisper 校一遍逐字稿；失败不影响创建
        info = check_reference(wav, transcript)
        duration = probe_duration(wav)
        if duration < CLONE_MIN_REF:
            raise ValueError(f"参考音频太短（{duration:.1f}s），至少 {CLONE_MIN_REF:.1f} 秒")
        if duration > CLONE_MAX_REF:
            raise ValueError(f"参考音频太长（{duration:.1f}s），最多 {CLONE_MAX_REF:.0f} 秒")
        final_dir = _clone_dir(cid)
        final_dir.mkdir(parents=True, exist_ok=False)
        shutil.move(str(wav), str(final_dir / "ref.wav"))
        auto_text = str(info.get("auto_text") or "").strip()
        use_auto = info.get("action") == "replace" and len(auto_text) >= 4
        profile = {
            "id": cid,
            "name": name[:40],
            "kind": "clone",
            "transcript": (auto_text if use_auto else transcript)[:1000],
            "language": language,
            "language_label": LANG_LABELS[language],
            "ref_duration": round(duration, 2),
            "created_at": now_iso(),
            "model": "standard",
            "params": dict(CLONE_PARAM_DEFAULTS),
        }
        if info:
            profile["transcript_source"] = "auto" if use_auto else "user"
            if info.get("match") is not None:
                profile["transcript_match"] = info["match"]
            if use_auto:
                profile["transcript_input"] = transcript[:1000]
        with _clone_lock:
            CLONES[cid] = profile
            _persist_clones()
        return profile
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def create_design_profile(
    name: str, prompt: str, language: str, sample_text: str, wav_src: Path, mp3_src: Path
) -> dict:
    """把 VoiceDesign 生成的样本落成一个正式音色：ref.wav + preview.mp3 + 描述。"""
    if not wav_src.exists() or not mp3_src.exists():
        raise ValueError("生成的音色样本不完整")
    language = language if language in LANG_LABELS else "zh"
    cid = "cl_" + uuid.uuid4().hex[:10]
    final_dir = _clone_dir(cid)
    final_dir.mkdir(parents=True, exist_ok=False)
    try:
        ref = final_dir / "ref.wav"
        proc = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(wav_src),
             "-ar", "24000", "-ac", "1", str(ref)],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode != 0 or not ref.exists():
            raise ValueError("样本转码失败：" + (proc.stderr or "")[-300:])
        duration = probe_duration(ref)
        if duration < 2.0:
            raise ValueError(f"生成的样本太短（{duration:.1f}s），换个描述再试")
        if duration > CLONE_MAX_REF:
            raise ValueError(f"生成的样本太长（{duration:.1f}s），请把试听文案缩短到 {CLONE_MAX_REF:.0f} 秒内")
        shutil.copy2(mp3_src, _clone_preview(cid))
        profile = {
            "id": cid,
            "name": name[:40],
            "kind": "design",
            "prompt": prompt[:DESIGN_MAX_PROMPT],
            "sample_text": sample_text[:1000],
            "transcript": sample_text[:1000],
            "language": language,
            "language_label": LANG_LABELS[language],
            "ref_duration": round(duration, 2),
            "created_at": now_iso(),
        }
        with _clone_lock:
            CLONES[cid] = profile
            _persist_clones()
        return profile
    except Exception:
        shutil.rmtree(final_dir, ignore_errors=True)
        raise


def delete_clone_profile(clone_id: str) -> bool:
    with _clone_lock:
        profile = CLONES.pop(clone_id, None)
        if not profile:
            return False
        _persist_clones()
    shutil.rmtree(_clone_dir(clone_id), ignore_errors=True)
    return True


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text or "")


def _last_relevant_line(log: str) -> str:
    """从引擎日志里挑一行最能说明问题的，别把 warnings.warn 当错误。"""
    lines = [ln.strip() for ln in (log or "").splitlines() if ln.strip()]
    for ln in reversed(lines):
        if re.search(r"(error|exception|failed|traceback|killed|memoryerror|失败|错误)", ln, re.I):
            return ln[-500:]
    for ln in reversed(lines):
        if not re.match(r"(warnings\.warn|UserWarning|\[transformers\])", ln):
            return ln[-500:]
    return (lines[-1][-500:] if lines else "")


def clone_job_public(job: dict) -> dict:
    path = job.get("audio_path")
    audio_url = (
        f"/api/clones/jobs/{job['id']}/audio"
        if path and Path(path).exists() else None
    )
    now = time.time()
    started = job.get("started_ts")
    finished = job.get("finished_ts")
    elapsed = int((finished or now) - (started or job.get("created_ts") or now))
    return {
        "id": job["id"],
        "clone_id": job["clone_id"],
        "kind": job["kind"],
        "status": job["status"],
        "text": job["text"],
        "speed": job["speed"],
        "created_at": job["created_at"],
        "started_at": job.get("started_at"),
        "finished_at": job.get("finished_at"),
        "elapsed": max(0, elapsed),
        "error": job.get("error"),
        "log_tail": job.get("log_tail") if job["status"] == "error" else None,
        "audio_url": audio_url,
        "library_id": job.get("library_id"),
    }


def start_clone_job(clone_id: str, text: str, speed: float, kind: str, save: bool) -> dict:
    if not CLONE_VENV_PY.exists():
        raise RuntimeError(
            f"克隆引擎未安装：{CLONE_VENV_PY}；先运行 voice-clone 的安装步骤"
        )
    if not CLONE_WORKER.exists():
        raise RuntimeError(f"缺少克隆 worker：{CLONE_WORKER}")
    with _clone_lock:
        profile = CLONES.get(clone_id)
        if not profile:
            raise KeyError("音色不存在")
        job_id = uuid.uuid4().hex[:12]
        out_dir = _clone_dir(clone_id) / "outputs"
        out_dir.mkdir(parents=True, exist_ok=True)
        job = {
            "id": job_id,
            "clone_id": clone_id,
            "kind": kind,
            "text": text,
            "speed": speed,
            "save": bool(save),
            "status": "queued",
            "created_at": now_iso(),
            "created_ts": time.time(),
            "started_at": None,
            "started_ts": None,
            "finished_at": None,
            "finished_ts": None,
            "error": None,
            "audio_path": None,
            "library_id": None,
            "log_tail": None,
        }
        CLONE_JOBS[job_id] = job
        if len(CLONE_JOBS) > 100:
            for old_id in sorted(CLONE_JOBS, key=lambda k: CLONE_JOBS[k].get("created_ts", 0))[:-100]:
                CLONE_JOBS.pop(old_id, None)
    CLONE_EXECUTOR.submit(run_clone_job, job_id)
    return clone_job_public(job)


def run_clone_job(job_id: str) -> None:
    with _clone_lock:
        job = CLONE_JOBS.get(job_id)
        if not job:
            return
        profile = CLONES.get(job["clone_id"])
        if not profile:
            job.update(status="error", error="克隆音色已被删除", finished_at=now_iso(),
                       finished_ts=time.time())
            return
        job["status"] = "running"
        job["started_at"] = now_iso()
        job["started_ts"] = time.time()

    cid = job["clone_id"]
    out_dir = _clone_dir(cid) / "outputs"
    wav = out_dir / f"{job_id}.wav"
    mp3 = out_dir / f"{job_id}.mp3"
    log_path = out_dir / f"{job_id}.log"
    params = clone_params_from({}, profile.get("params"))
    model = CLONE_MODELS.get(profile.get("model") or "standard", CLONE_MODELS["standard"])
    cmd = [
        str(CLONE_VENV_PY), str(CLONE_WORKER),
        "--ref", str(_clone_ref(cid)),
        "--ref-text", profile["transcript"],
        "--text", job["text"],
        "--lang", profile.get("language", "zh"),
        "--model", model["repo"],
        "--temperature", str(params["temperature"]),
        "--top-p", str(params["top_p"]),
        "--repetition-penalty", str(params["repetition_penalty"]),
        # 防跑飞：按字数给足 3 倍余量（12.5 帧/秒，正常中文约 3 帧/字）
        "--max-tokens", str(max(180, int(len(job["text"]) * 9) + 60)),
        "--out", str(wav),
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=1500,
            env={**os.environ, "HF_HUB_DISABLE_PROGRESS_BARS": "1"},
        )
        log = _strip_ansi((proc.stdout or "") + "\n" + (proc.stderr or ""))
        log_path.write_text(log, encoding="utf-8")
        if proc.returncode != 0 or not wav.exists():
            raise RuntimeError(
                "克隆引擎失败：" + (log.strip().splitlines()[-1] if log.strip() else f"exit {proc.returncode}")
            )
        filters = tts.atempo_chain(job["speed"]) + ["loudnorm=I=-16:TP=-1.5:LRA=11"]
        proc2 = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(wav),
             "-filter:a", ",".join(filters), "-ar", "44100", "-ac", "1",
             "-c:a", "libmp3lame", "-b:a", "128k", str(mp3)],
            capture_output=True, text=True, timeout=180,
        )
        if proc2.returncode != 0 or not mp3.exists():
            raise RuntimeError("mp3 编码失败：" + (proc2.stderr or "")[-500:])

        if job["kind"] == "preview":
            shutil.copy2(mp3, _clone_preview(cid))
            with _clone_lock:
                if cid in CLONES:
                    CLONES[cid]["preview_updated_at"] = now_iso()
                    _persist_clones()
        elif job["save"]:
            item = library_add(
                job["text"],
                {"id": "clone:" + cid, "name": profile["name"]},
                job["speed"],
                mp3,
            )
            if item:
                job["library_id"] = item["id"]

        with _clone_lock:
            job["status"] = "done"
            job["audio_path"] = str(mp3)
            job["finished_at"] = now_iso()
            job["finished_ts"] = time.time()
    except subprocess.TimeoutExpired:
        with _clone_lock:
            job.update(status="error", error="克隆超时（超过 25 分钟）",
                       finished_at=now_iso(), finished_ts=time.time())
    except Exception as exc:  # noqa: BLE001
        with _clone_lock:
            job.update(status="error", error=str(exc), finished_at=now_iso(),
                       finished_ts=time.time(),
                       log_tail=(log_path.read_text(encoding="utf-8")[-1200:]
                                 if log_path.exists() else None))
    finally:
        wav.unlink(missing_ok=True)


# ---------------------------------------------------------------- 音色创作
def design_engine_ready() -> bool:
    if not (CLONE_VENV_PY.exists() and DESIGN_WORKER.exists()):
        return False
    # 用本地目录时必须已经下好两份 safetensors；用远程 repo id 时无法廉价判断
    if str(DESIGN_MODEL) == str(DESIGN_MODEL_DIR):
        return (DESIGN_MODEL_DIR / "model.safetensors").exists() and (
            DESIGN_MODEL_DIR / "speech_tokenizer" / "model.safetensors"
        ).exists()
    return True


def design_job_public(job: dict) -> dict:
    path = job.get("audio_path")
    audio_url = (
        f"/api/designs/jobs/{job['id']}/audio"
        if path and Path(path).exists() else None
    )
    now = time.time()
    started = job.get("started_ts")
    finished = job.get("finished_ts")
    elapsed = int((finished or now) - (started or job.get("created_ts") or now))
    return {
        "id": job["id"],
        "name": job["name"],
        "prompt": job["prompt"],
        "sample_text": job["sample_text"],
        "language": job["language"],
        "language_label": LANG_LABELS.get(job["language"], job["language"]),
        "status": job["status"],
        "created_at": job["created_at"],
        "started_at": job.get("started_at"),
        "finished_at": job.get("finished_at"),
        "elapsed": max(0, elapsed),
        "error": job.get("error"),
        "log_tail": job.get("log_tail") if job["status"] == "error" else None,
        "audio_url": audio_url,
        "clone_id": job.get("clone_id"),
        "item": job.get("item"),
    }


def start_design_job(name: str, prompt: str, sample_text: str, language: str) -> dict:
    if not CLONE_VENV_PY.exists():
        raise RuntimeError(f"创作引擎未安装：{CLONE_VENV_PY}；先运行 install-clone.sh")
    if not DESIGN_WORKER.exists():
        raise RuntimeError(f"缺少创作 worker：{DESIGN_WORKER}")
    with _clone_lock:
        if len(CLONES) >= CLONE_MAX_COUNT:
            raise RuntimeError(f"音色最多 {CLONE_MAX_COUNT} 个，请先删除一些")
        job_id = uuid.uuid4().hex[:12]
        job = {
            "id": job_id,
            "name": name[:40],
            "prompt": prompt[:DESIGN_MAX_PROMPT],
            "sample_text": sample_text[:DESIGN_MAX_TEXT],
            "language": language if language in LANG_LABELS else "zh",
            "status": "queued",
            "created_at": now_iso(),
            "created_ts": time.time(),
            "started_at": None,
            "started_ts": None,
            "finished_at": None,
            "finished_ts": None,
            "error": None,
            "audio_path": None,
            "clone_id": None,
            "item": None,
            "log_tail": None,
        }
        DESIGN_JOBS[job_id] = job
        if len(DESIGN_JOBS) > 100:
            for old_id in sorted(DESIGN_JOBS, key=lambda k: DESIGN_JOBS[k].get("created_ts", 0))[:-100]:
                DESIGN_JOBS.pop(old_id, None)
    CLONE_EXECUTOR.submit(run_design_job, job_id)
    return design_job_public(job)


def run_design_job(job_id: str) -> None:
    with _clone_lock:
        job = DESIGN_JOBS.get(job_id)
        if not job:
            return
        job["status"] = "running"
        job["started_at"] = now_iso()
        job["started_ts"] = time.time()
        name = job["name"]
        prompt = job["prompt"]
        sample_text = job["sample_text"]
        language = job["language"]

    out_dir = DESIGN_DIR / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    wav = out_dir / "sample.wav"
    mp3 = out_dir / "sample.mp3"
    log_path = out_dir / "design.log"
    cmd = [
        str(CLONE_VENV_PY), str(DESIGN_WORKER),
        "--prompt", prompt,
        "--text", sample_text,
        "--lang", language,
        "--model", DESIGN_MODEL,
        "--out", str(wav),
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=1800,
            env={**os.environ,
                 "HF_HUB_DISABLE_PROGRESS_BARS": "1",
                 "HF_HUB_DISABLE_TELEMETRY": "1"},
        )
        log = _strip_ansi((proc.stdout or "") + "\n" + (proc.stderr or ""))
        log_path.write_text(log, encoding="utf-8")
        if proc.returncode != 0 or not wav.exists():
            raise RuntimeError(
                "创作引擎失败：" + (_last_relevant_line(log) or f"exit {proc.returncode}")
            )
        proc2 = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(wav),
             "-filter:a", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100", "-ac", "1",
             "-c:a", "libmp3lame", "-b:a", "128k", str(mp3)],
            capture_output=True, text=True, timeout=180,
        )
        if proc2.returncode != 0 or not mp3.exists():
            raise RuntimeError("mp3 编码失败：" + (proc2.stderr or "")[-500:])

        profile = create_design_profile(name, prompt, language, sample_text, wav, mp3)
        with _clone_lock:
            job["status"] = "done"
            job["clone_id"] = profile["id"]
            job["item"] = clone_public(profile)
            job["audio_path"] = str(_clone_preview(profile["id"]))
            job["finished_at"] = now_iso()
            job["finished_ts"] = time.time()
        # 日志跟着音色走，临时任务目录就不留了
        try:
            shutil.copy2(log_path, _clone_dir(profile["id"]) / "design.log")
        except OSError:
            pass
        wav.unlink(missing_ok=True)
        shutil.rmtree(out_dir, ignore_errors=True)
    except subprocess.TimeoutExpired:
        with _clone_lock:
            job.update(status="error", error="创作超时（超过 30 分钟）",
                       finished_at=now_iso(), finished_ts=time.time())
    except Exception as exc:  # noqa: BLE001
        with _clone_lock:
            job.update(status="error", error=str(exc), finished_at=now_iso(),
                       finished_ts=time.time(),
                       log_tail=(log_path.read_text(encoding="utf-8")[-1200:]
                                 if log_path.exists() else None))


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "VoiceStudio/" + VERSION
    protocol_version = "HTTP/1.1"

    # ---------- 工具
    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")
        self.send_header("Access-Control-Expose-Headers",
                         "X-Voice-Id, X-Speed, X-Cache, X-Library-Id, X-Saved")
        self.send_header("Access-Control-Max-Age", "86400")

    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str, **extra) -> None:
        self._json({"ok": False, "error": message, **extra}, status)

    def _authorized(self) -> bool:
        if not API_KEY:
            return True
        given = self.headers.get("X-API-Key", "")
        if not given:
            given = (parse_qs(urlparse(self.path).query).get("key") or [""])[0]
        return given == API_KEY

    def _client_ip(self) -> str:
        fwd = self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For", "")
        if fwd:
            return fwd.split(",")[0].strip()
        return self.client_address[0]

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---------- 路由
    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/voices":
                return self._voices()
            if path == "/api/health":
                return self._health()
            if path in ("/api", "/api/"):
                return self._api_index()
            if path == "/api/tts":
                return self._tts(parse_qs(parsed.query))
            if path == "/api/library":
                return self._library_list()
            lm = re.fullmatch(r"/api/library/([0-9a-f]{64})\.mp3", path)
            if lm:
                return self._library_audio(lm.group(1), "download" in parsed.query)
            li = re.fullmatch(r"/api/library/([0-9a-f]{64})", path)
            if li:
                return self._library_item(li.group(1))
            if path == "/api/texts":
                return self._texts_list()
            if path == "/api/clones":
                return self._clone_list()
            dj = re.fullmatch(r"/api/designs/jobs/([0-9a-f]{12})", path)
            if dj:
                return self._design_job(dj.group(1))
            dja = re.fullmatch(r"/api/designs/jobs/([0-9a-f]{12})/audio", path)
            if dja:
                return self._design_job_audio(dja.group(1))
            cj = re.fullmatch(r"/api/clones/jobs/([0-9a-f]{12})", path)
            if cj:
                return self._clone_job(cj.group(1))
            cja = re.fullmatch(r"/api/clones/jobs/([0-9a-f]{12})/audio", path)
            if cja:
                return self._clone_job_audio(cja.group(1))
            cre = re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})/ref\.wav", path)
            if cre:
                return self._clone_audio(cre.group(1), "ref")
            cpr = re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})/preview\.mp3", path)
            if cpr:
                return self._clone_audio(cpr.group(1), "preview")
            ci = re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})", path)
            if ci:
                return self._clone_item(ci.group(1))
            if path == "/api/config":
                return self._json({"ok": True, "auth": bool(API_KEY), "version": VERSION})
            return self._static(path)
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            self.log_message("ERROR %s: %s", path, exc)
            try:
                self._error(500, f"服务器内部错误：{exc}")
            except Exception:  # noqa: BLE001
                pass

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        allowed = (
            path == "/api/tts"
            or path == "/api/clones"
            or path == "/api/designs"
            or path == "/api/texts"
            or re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})/settings", path)
            or re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})/(preview|tts)", path)
        )
        if not allowed:
            return self._error(404, "接口不存在")
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            limit = 20 * 1024 * 1024 if path == "/api/clones" else 64 * 1024
            if length > limit:
                return self._error(413, "请求体过大")
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError
            if path == "/api/tts":
                return self._tts({k: [str(v)] for k, v in payload.items()})
            if path == "/api/clones":
                return self._clone_create(payload)
            if path == "/api/designs":
                return self._design_create(payload)
            if path == "/api/texts":
                return self._texts_create(payload)
            sm = re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})/settings", path)
            if sm:
                return self._clone_settings(sm.group(1), payload)
            m = re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})/(preview|tts)", path)
            if m.group(2) == "preview":
                return self._clone_preview(m.group(1))
            return self._clone_tts(m.group(1), payload)
        except (ValueError, UnicodeDecodeError):
            return self._error(400, "请求体必须是 JSON 对象，例如 {\"text\":\"...\",\"voice\":\"熊二\"}")
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            self.log_message("ERROR POST /api/tts: %s", exc)
            try:
                self._error(500, f"服务器内部错误：{exc}")
            except Exception:  # noqa: BLE001
                pass

    def do_DELETE(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        if path == "/api/library":
            return self._library_clear()
        m = re.fullmatch(r"/api/library/([0-9a-f]{64})", path)
        if m:
            return self._library_delete(m.group(1))
        tm = re.fullmatch(r"/api/texts/([0-9a-f]{16})", path)
        if tm:
            return self._texts_delete(tm.group(1))
        cm = re.fullmatch(r"/api/clones/(cl_[0-9a-f]{10})", path)
        if cm:
            return self._clone_delete(cm.group(1))
        return self._error(404, "接口不存在")

    # ---------- API 实现
    def _voices(self) -> None:
        rows = []
        for v in VOICES:
            rows.append(
                {
                    "id": v["id"],
                    "name": v["name"],
                    "gender": v.get("gender"),
                    "category": v.get("category"),
                    "desc": v.get("desc") or "",
                    "speed": v.get("speed"),
                    "preview": ("/audio/" + v["audio"]) if v.get("audio") else None,
                    "available": not v.get("dead"),
                }
            )
        with _clone_lock:
            clone_rows = [clone_public(c) for c in CLONES.values()]
        for c in clone_rows:
            is_design = c.get("kind") == "design"
            rows.append({
                "id": "clone:" + c["id"],
                "name": c["name"],
                "gender": None,
                "category": "创作" if is_design else "克隆",
                "desc": (c.get("prompt") or "文字创作音色") if is_design else "我的克隆音色",
                "speed": 1.0,
                "preview": c.get("preview_url"),
                "available": True,
                "kind": c.get("kind") or "clone",
            })
        self._json({"ok": True, "count": len(rows), "voices": rows})

    def _health(self) -> None:
        self._json(
            {
                "ok": True,
                "version": VERSION,
                "voices": len(VOICES),
                "uptime_seconds": int(time.time() - STARTED),
                "ffmpeg": shutil.which("ffmpeg"),
                "auth_required": bool(API_KEY),
                "cache_files": len(list(CACHE_DIR.glob("*.mp3"))),
                "library_items": len(LIB_ITEMS),
                "text_items": len(TEXT_ITEMS),
                "library_bytes": library_bytes(),
                "clones": len(CLONES),
                "designs": len([c for c in CLONES.values() if c.get("kind") == "design"]),
                "clone_engine": self._clone_engine_ready(),
                "design_engine": design_engine_ready(),
                "clone_jobs": len([j for j in CLONE_JOBS.values()
                                   if j.get("status") in ("queued", "running")]),
                "design_jobs": len([j for j in DESIGN_JOBS.values()
                                    if j.get("status") in ("queued", "running")]),
            }
        )

    def _api_index(self) -> None:
        self._json(
            {
                "ok": True,
                "name": "剪映网感音色库 · 配音 API",
                "version": VERSION,
                "endpoints": {
                    "GET /api/voices": "列出全部音色",
                    "GET /api/tts?text=文案&voice=熊二&speed=1.25": "直接返回 mp3 音频流",
                    "POST /api/tts": "JSON 请求：{text, voice, speed?, save?}，返回 mp3；save=true 存入试听架",
                    "GET /api/health": "健康检查",
                    "GET /api/config": "是否需要 API Key",
                    "GET /api/library": "试听架：已保存的生成结果",
                    "GET /api/texts": "文案库：保存过的文案",
                    "POST /api/texts": "保存文案：{text}（同内容只留一条）",
                    "DELETE /api/texts/{id}": "删除一条文案",
                    "GET /api/library/{id}.mp3": "播放/下载试听架音频（支持 Range）",
                    "DELETE /api/library/{id}": "删除一条试听架记录",
                    "DELETE /api/library": "清空试听架",
                    "GET /api/clones": "我的自建音色列表（创作 + 克隆）",
                    "POST /api/clones": "上传参考音频创建克隆音色",
                    "POST /api/clones/{id}/preview": "异步生成克隆试听（返回 job）",
                    "POST /api/clones/{id}/settings": "调节克隆音色：{model, params:{temperature,top_p,repetition_penalty}}",
                    "POST /api/clones/{id}/tts": "异步用克隆音色合成（返回 job）",
                    "GET /api/clones/jobs/{job}": "轮询克隆任务状态",
                    "GET /api/clones/jobs/{job}/audio": "克隆任务完成后的 mp3",
                    "POST /api/designs": "按文字描述创作音色：{name, prompt, sample_text?, language?} → job",
                    "GET /api/designs/jobs/{job}": "轮询音色创作任务",
                    "GET /api/designs/jobs/{job}/audio": "创作完成后的音色样本 mp3",
                },
                "voices": len(VOICES),
                "auth_required": bool(API_KEY),
                "examples": {
                    "curl": "curl -X POST http://127.0.0.1:8788/api/tts -H 'Content-Type: application/json' -d '{\"text\":\"今天给你看个好东西\",\"voice\":\"熊二\"}' -o out.mp3",
                    "query": "curl 'http://127.0.0.1:8788/api/tts?text=你好&voice=解说小帅' -o out.mp3",
                    "design": "curl -X POST http://127.0.0.1:8788/api/designs -H 'Content-Type: application/json' -d '{\"name\":\"深夜电台\",\"prompt\":\"三十岁左右的温柔女声，中低音，语速偏慢\",\"sample_text\":\"你好，这是一段用文字创作出来的声音。\"}'",
                },
            }
        )

    def _tts(self, params: dict[str, list[str]]) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key（请求头 X-API-Key 或参数 key）")
        ip = self._client_ip()
        if not allow_request(ip):
            return self._error(429, f"请求太频繁：每 IP 每分钟最多 {RATE_LIMIT} 次")

        text = normalize_text((params.get("text") or [""])[0])
        raw_voice = (params.get("voice") or params.get("speaker") or [""])[0].strip()
        if not text:
            return self._error(400, "text 不能为空")
        if len(text) > MAX_TEXT:
            return self._error(400, f"text 太长（{len(text)} 字），单次最多 {MAX_TEXT} 字")

        if raw_voice.startswith("clone:"):
            return self._error(
                409,
                "克隆 / 创作音色是异步任务，请用 POST /api/clones/{clone_id}/tts，然后轮询 /api/clones/jobs/{job}",
            )
        voice = find_voice(raw_voice)
        if not voice:
            return self._error(
                404,
                f"找不到音色「{raw_voice}」",
                hint="用 /api/voices 查看全部音色；voice 可传中文名或 speaker_id",
            )
        if voice.get("dead"):
            return self._error(409, f"音色「{voice['name']}」当前无可用样本")

        raw_speed = (params.get("speed") or [""])[0]
        speed = clamp_speed(raw_speed if raw_speed else (voice.get("speed") or 1.0))
        save = str((params.get("save") or [""])[0]).lower() in ("1", "true", "yes", "on")
        # 网页端即使旧缓存没带 save，也自动存进试听架；纯 API/curl 请求没有 Referer，保持不存
        if not save and self.headers.get("Referer"):
            save = True

        started = time.time()
        try:
            data, hit = synthesize(text, voice, speed)
        except RuntimeError as exc:
            return self._error(502, f"合成失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            self.log_message("TTS ERROR voice=%s: %s", voice["id"], exc)
            return self._error(500, f"合成失败：{exc}")

        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'inline; filename="voice.mp3"')
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("X-Voice-Id", voice["id"])
        self.send_header("X-Speed", str(speed))
        self.send_header("X-Cache", "HIT" if hit else "MISS")
        lib_id = ""
        if save:
            try:
                item = library_add(
                    text, voice, speed, CACHE_DIR / f"{audio_key(text, voice['id'], speed)}.mp3"
                )
                lib_id = item["id"] if item else ""
            except Exception as exc:  # noqa: BLE001
                self.log_message("LIBRARY ERROR: %s", exc)
        self.send_header("X-Library-Id", lib_id)
        self.send_header("X-Saved", "1" if lib_id else "0")
        self.end_headers()
        self.wfile.write(data)
        self.log_message(
            "TTS %s speed=%s chars=%d %s %.2fs%s",
            voice["name"], speed, len(text), "cache" if hit else "synth",
            time.time() - started, " saved=" + lib_id[:8] if lib_id else "",
        )

    # ---------- 音色工厂 ----------
    def _clone_engine_ready(self) -> bool:
        return CLONE_VENV_PY.exists() and CLONE_WORKER.exists()

    def _clone_list(self) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _clone_lock:
            items = [clone_public(c) for c in CLONES.values()]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        self._json({
            "ok": True,
            "count": len(items),
            "engine_ready": self._clone_engine_ready(),
            "clone_model": CLONE_MODEL,
            "clone_models": clone_models_public(),
            "total_ram_gb": TOTAL_RAM_GB,
            "clone_param_defaults": dict(CLONE_PARAM_DEFAULTS),
            "clone_param_ranges": {k: list(v) for k, v in CLONE_PARAM_RANGES.items()},
            "refcheck_engine": os.environ.get("VOICE_REFCHECK_MODEL", "whisper-small"),
            "design_engine": design_engine_ready(),
            "design_model": DESIGN_MODEL,
            "max_text": CLONE_MAX_TEXT,
            "items": items,
        })

    def _clone_settings(self, clone_id: str, payload: dict) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        try:
            profile = update_clone_settings(clone_id, payload)
        except KeyError:
            return self._error(404, "音色不存在")
        except ValueError as exc:
            return self._error(400, str(exc))
        with _clone_lock:
            item = clone_public(profile)
        self.log_message("CLONE settings %s model=%s %s", clone_id,
                         item.get("model"), item.get("params"))
        self._json({"ok": True, "item": item})

    def _clone_item(self, clone_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _clone_lock:
            profile = CLONES.get(clone_id)
        if not profile:
            return self._error(404, "音色不存在")
        self._json({"ok": True, "item": clone_public(profile)})

    def _clone_create(self, payload: dict) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        name = str(payload.get("name") or "").strip()
        transcript = str(payload.get("transcript") or "").strip()
        language = str(payload.get("language") or "zh").strip().lower()
        audio_b64 = str(payload.get("audio_base64") or "").strip()
        if not name:
            return self._error(400, "音色名称不能为空")
        if len(name) > 40:
            return self._error(400, "音色名称最多 40 个字")
        if len(transcript) < 4:
            return self._error(400, "请填写参考音频的逐字文案（至少 4 个字），克隆会更像")
        if not audio_b64:
            return self._error(400, "请上传或录制参考音频")
        if not allow_request(self._client_ip()):
            return self._error(429, "请求太频繁，请稍后再试")
        with _clone_lock:
            if len(CLONES) >= CLONE_MAX_COUNT:
                return self._error(400, f"音色最多 {CLONE_MAX_COUNT} 个，请先删除一些")
        if "," in audio_b64 and audio_b64.startswith("data:"):
            audio_b64 = audio_b64.split(",", 1)[1]
        try:
            raw = base64.b64decode(audio_b64, validate=False)
        except Exception:  # noqa: BLE001
            return self._error(400, "音频 base64 解析失败")
        try:
            profile = create_clone_profile(name, transcript, language, raw)
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            self.log_message("CLONE CREATE ERROR: %s", exc)
            return self._error(500, f"创建克隆音色失败：{exc}")
        self.log_message("CLONE created %s %s %.2fs", profile["id"], profile["name"],
                         profile["ref_duration"])
        self._json({"ok": True, "item": clone_public(profile)}, 201)

    def _design_create(self, payload: dict) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        name = str(payload.get("name") or "").strip()
        prompt = str(payload.get("prompt") or "").strip()
        language = str(payload.get("language") or "zh").strip().lower()
        language = language if language in LANG_LABELS else "zh"
        sample_text = str(payload.get("sample_text") or "").strip() or design_demo_text(language)
        if not name:
            return self._error(400, "音色名称不能为空")
        if len(name) > 40:
            return self._error(400, "音色名称最多 40 个字")
        if len(prompt) < DESIGN_MIN_PROMPT:
            return self._error(400, "请用至少 4 个字描述你想要的音色")
        if len(prompt) > DESIGN_MAX_PROMPT:
            return self._error(400, f"音色描述最多 {DESIGN_MAX_PROMPT} 字")
        if len(sample_text) < 8:
            return self._error(400, "试听文案至少 8 个字，太短生成不出稳定样本")
        if len(sample_text) > DESIGN_MAX_TEXT:
            return self._error(400, f"试听文案最多 {DESIGN_MAX_TEXT} 字")
        if not allow_request(self._client_ip()):
            return self._error(429, "请求太频繁，请稍后再试")
        with _clone_lock:
            if len(CLONES) >= CLONE_MAX_COUNT:
                return self._error(400, f"音色最多 {CLONE_MAX_COUNT} 个，请先删除一些")
        try:
            job = start_design_job(name, prompt, sample_text, language)
        except RuntimeError as exc:
            return self._error(503, str(exc))
        except Exception as exc:  # noqa: BLE001
            self.log_message("DESIGN CREATE ERROR: %s", exc)
            return self._error(500, f"提交创作任务失败：{exc}")
        self.log_message("DESIGN queued %s %s", job["id"], name)
        self._json({"ok": True, "job": job}, 202)

    def _design_job(self, job_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _clone_lock:
            job = DESIGN_JOBS.get(job_id)
            payload = design_job_public(job) if job else None
        if not payload:
            return self._error(404, "创作任务不存在")
        self._json({"ok": True, "job": payload})

    def _design_job_audio(self, job_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _clone_lock:
            job = DESIGN_JOBS.get(job_id)
            status = job.get("status") if job else None
            path = Path(job["audio_path"]) if job and job.get("audio_path") else None
        if not job or status != "done" or not path or not path.exists():
            return self._error(409, "任务尚未完成")
        self._send_audio_path(path, "audio/mpeg")

    def _clone_delete(self, clone_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        if not delete_clone_profile(clone_id):
            return self._error(404, "音色不存在")
        self._json({"ok": True, "deleted": clone_id, "count": len(CLONES)})

    def _clone_audio(self, clone_id: str, kind: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        path = _clone_ref(clone_id) if kind == "ref" else _clone_preview(clone_id)
        if not path.exists():
            return self._error(404, "音频不存在")
        self._send_audio_path(path, "audio/wav" if kind == "ref" else "audio/mpeg")

    def _clone_preview(self, clone_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        if not allow_request(self._client_ip()):
            return self._error(429, "请求太频繁，请稍后再试")
        with _clone_lock:
            profile = CLONES.get(clone_id)
        if not profile:
            return self._error(404, "音色不存在")
        try:
            job = start_clone_job(
                clone_id, clone_demo_text(profile["name"], profile.get("language", "zh")),
                1.0, kind="preview", save=False,
            )
        except RuntimeError as exc:
            return self._error(503, str(exc))
        self._json({"ok": True, "job": job}, 202)

    def _clone_tts(self, clone_id: str, payload: dict) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        if not allow_request(self._client_ip()):
            return self._error(429, "请求太频繁，请稍后再试")
        text = normalize_text(str(payload.get("text") or ""))
        if not text:
            return self._error(400, "text 不能为空")
        if len(text) > CLONE_MAX_TEXT:
            return self._error(400, f"克隆音色单次最多 {CLONE_MAX_TEXT} 字，请分段生成")
        speed = clamp_speed(payload.get("speed") or 1.0)
        save = bool(payload.get("save"))
        try:
            job = start_clone_job(clone_id, text, speed, kind="tts", save=save)
        except KeyError:
            return self._error(404, "音色不存在")
        except RuntimeError as exc:
            return self._error(503, str(exc))
        self._json({"ok": True, "job": job}, 202)

    def _clone_job(self, job_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _clone_lock:
            job = CLONE_JOBS.get(job_id)
            payload = clone_job_public(job) if job else None
        if not payload:
            return self._error(404, "任务不存在")
        self._json({"ok": True, "job": payload})

    def _clone_job_audio(self, job_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _clone_lock:
            job = CLONE_JOBS.get(job_id)
            status = job.get("status") if job else None
            path = Path(job["audio_path"]) if job and job.get("audio_path") else None
        if not job or status != "done" or not path or not path.exists():
            return self._error(409, "任务尚未完成")
        self._send_audio_path(path, "audio/mpeg")

    def _send_audio_path(self, path: Path, content_type: str = "audio/mpeg") -> None:
        size = path.stat().st_size
        start, end = 0, size - 1
        status = 200
        range_header = self.headers.get("Range", "")
        if range_header:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
            if not m or (not m.group(1) and not m.group(2)):
                self.send_response(416)
                self._cors()
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start >= size or start > end:
                self.send_response(416)
                self._cors()
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            end = min(end, size - 1)
            status = 206
        length = end - start + 1
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "public, max-age=86400")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as fh:
            fh.seek(start)
            self.wfile.write(fh.read(length))

    # ---------- 试听架
    def _library_list(self) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _lib_lock:
            items = sorted(
                (dict(i) for i in LIB_ITEMS.values()),
                key=lambda x: x.get("updated_at", ""),
                reverse=True,
            )
        self._json({
            "ok": True,
            "count": len(items),
            "bytes": sum(int(i.get("bytes") or 0) for i in items),
            "items": items,
        })

    def _library_item(self, item_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _lib_lock:
            item = LIB_ITEMS.get(item_id)
        if not item:
            return self._error(404, "试听架里没有这条记录")
        self._json({"ok": True, "item": item})

    def _texts_list(self) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        items = texts_public()
        self._json({"ok": True, "count": len(items), "items": items})

    def _texts_create(self, payload: dict) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        try:
            item = text_save(str(payload.get("text") or ""))
        except ValueError as exc:
            return self._error(400, str(exc))
        self._json({"ok": True, "item": item}, 201)

    def _texts_delete(self, tid: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        if not text_delete(tid):
            return self._error(404, "文案不存在")
        self._json({"ok": True, "deleted": tid, "count": len(texts_public())})

    def _library_audio(self, item_id: str, download: bool = False) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        with _lib_lock:
            item = LIB_ITEMS.get(item_id)
        path = LIBRARY_AUDIO / f"{item_id}.mp3"
        if not item or not path.is_file():
            return self._error(404, "音频不存在")
        size = path.stat().st_size

        start, end = 0, size - 1
        status = 200
        range_header = self.headers.get("Range", "")
        if range_header:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
            if not m or (not m.group(1) and not m.group(2)):
                self.send_response(416)
                self._cors()
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start >= size or start > end:
                self.send_response(416)
                self._cors()
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            end = min(end, size - 1)
            status = 206

        length = end - start + 1
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "public, max-age=86400")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download:
            safe_name = "voice.mp3"
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.end_headers()
        with path.open("rb") as fh:
            fh.seek(start)
            self.wfile.write(fh.read(length))

    def _library_delete(self, item_id: str) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        if not library_delete(item_id):
            return self._error(404, "试听架里没有这条记录")
        self._json({"ok": True, "deleted": item_id, "count": len(LIB_ITEMS)})

    def _library_clear(self) -> None:
        if not self._authorized():
            return self._error(401, "缺少或错误的 API Key")
        count = library_clear()
        self._json({"ok": True, "deleted": count, "count": 0})

    # ---------- 静态文件
    def _static(self, path: str) -> None:
        if path in ("/", ""):
            path = "/index.html"
        target = (STATIC / path.lstrip("/")).resolve()
        if not str(target).startswith(str(STATIC.resolve())) or not target.is_file():
            return self._error(404, "页面不存在")
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = target.read_bytes()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if path.startswith("/audio/") or path.endswith(".mp3"):
            self.send_header("Cache-Control", "public, max-age=604800")
        else:
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    ap = argparse.ArgumentParser(description="剪映网感音色库 · 配音工作台")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8788)
    args = ap.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    print(f"▸ 音色库工作台  http://{args.host}:{args.port}")
    print(f"▸ 音色数量      {len(VOICES)}")
    print(f"▸ API Key       {'已开启' if API_KEY else '未开启（公开调用）'}")
    print(f"▸ 试听架        {len(LIB_ITEMS)} 条 / 上限 {LIBRARY_MAX}")
    print(f"▸ 克隆音色      {len(CLONES)} 个 · 引擎{'就绪' if CLONE_VENV_PY.exists() else '未安装'}")
    print(f"▸ 音色引擎      {SKILL_DIR}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n▸ 已停止")


if __name__ == "__main__":
    main()
