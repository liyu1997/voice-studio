#!/usr/bin/env python3
"""voice_cli.py — 从命令行调用音色库 HTTP API。

示例：
  python3 voice_cli.py list 解说
  python3 voice_cli.py say "今天给你看个好东西" -v 熊二 -o out.mp3 --save
  python3 voice_cli.py library
  python3 voice_cli.py say "..." -v BV411_streaming -s 1.1 --api https://voice.example.com
  echo "文案" | python3 voice_cli.py say -v 紫薇 -o out.mp3
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_API = "http://127.0.0.1:8788"


def opener_for(url: str):
    """本机地址绕过系统代理（macOS 的 HTTP 代理会截走 localhost 请求）。"""
    host = urlparse(url).hostname or ""
    if host in ("127.0.0.1", "localhost", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def request_json(url: str, key: str = "") -> dict:
    req = urllib.request.Request(url, headers={"X-API-Key": key} if key else {})
    with opener_for(url).open(req, timeout=30) as resp:
        return json.load(resp)


def cmd_list(args) -> None:
    data = request_json(f"{args.api.rstrip('/')}/api/voices", args.key)
    kw = (args.keyword or "").lower()
    rows = [
        v for v in data["voices"]
        if not kw or kw in v["name"].lower() or kw in v["id"].lower()
        or kw in (v.get("desc") or "").lower()
    ]
    if not rows:
        print(f"没有匹配「{args.keyword}」的音色")
        return
    width = max(len(v["name"]) for v in rows)
    for v in rows:
        speed = f"  {v['speed']}x" if v.get("speed") else ""
        desc = f"  {v['desc']}" if v.get("desc") else ""
        print(f"{v['name']:<{width}}  {v['id']:<46}{speed}{desc}")
    print(f"\n共 {len(rows)} 个 / 全部 {len(data['voices'])} 个")


def cmd_say(args) -> None:
    text = args.text
    if not text:
        text = sys.stdin.read()
    text = (text or "").strip()
    if not text:
        raise SystemExit("文案不能为空")

    payload = {"text": text, "voice": args.voice}
    if args.speed is not None:
        payload["speed"] = args.speed
    if args.save:
        payload["save"] = True
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{args.api.rstrip('/')}/api/tts",
        data=body,
        headers={"Content-Type": "application/json", **({"X-API-Key": args.key} if args.key else {})},
    )
    try:
        with opener_for(req.full_url).open(req, timeout=args.timeout) as resp:
            data = resp.read()
            voice = resp.headers.get("X-Voice-Id", args.voice)
            speed = resp.headers.get("X-Speed", "")
            cache = resp.headers.get("X-Cache", "")
            lib_id = resp.headers.get("X-Library-Id", "")
    except urllib.error.HTTPError as exc:
        try:
            err = json.load(exc)
            message = err.get("error") or exc.reason
        except Exception:
            message = exc.reason
        raise SystemExit(f"请求失败 ({exc.code})：{message}") from exc

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    saved = f" · saved={lib_id[:8]}" if lib_id else ""
    print(f"[ok] {voice} {speed}x · {len(data) / 1024:.0f} KB · {cache}{saved} -> {out}")


def cmd_library(args) -> None:
    data = request_json(f"{args.api.rstrip('/')}/api/library", args.key)
    items = data.get("items", [])
    if not items:
        print("试听架是空的。")
        return
    for i, item in enumerate(items, 1):
        text = (item.get("text") or "").replace("\n", " ")
        if len(text) > 46:
            text = text[:46] + "…"
        print(f"{i:>2}. {item.get('voice_name'):<6} {item.get('speed')}x "
              f"{item.get('duration') or 0:.1f}s  {text}")
    print(f"\n共 {len(items)} 条 / {data.get('bytes', 0) / 1024:.0f} KB")


def cmd_health(args) -> None:
    data = request_json(f"{args.api.rstrip('/')}/api/health", args.key)
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description="剪映网感音色库命令行客户端")
    ap.add_argument("--api", default=DEFAULT_API, help=f"API 地址（默认 {DEFAULT_API}）")
    ap.add_argument("--key", default="", help="API Key（服务开启校验时使用）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="列出音色")
    p.add_argument("keyword", nargs="?", default="")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("say", help="生成配音")
    p.add_argument("text", nargs="?", help="文案；省略则从 stdin 读取")
    p.add_argument("-v", "--voice", required=True, help="中文名或 speaker_id")
    p.add_argument("-o", "--out", default="voice.mp3")
    p.add_argument("-s", "--speed", type=float, help="0.5 ~ 2.0")
    p.add_argument("--save", action="store_true", help="同时存入试听架")
    p.add_argument("--timeout", type=int, default=180)
    p.set_defaults(func=cmd_say)

    p = sub.add_parser("library", help="查看试听架")
    p.set_defaults(func=cmd_library)

    p = sub.add_parser("health", help="健康检查")
    p.set_defaults(func=cmd_health)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
