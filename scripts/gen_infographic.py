#!/usr/bin/env python3
"""Generate the PyClaw architecture infographic via gpt-image-2.

Maintenance tool for producing the project's architecture infographic
(docs/assets/pyclaw-infographic.png). Reads gateway credentials from
configs/pyclaw.json; calls the mify gateway's gpt-image-2 endpoint.

Follows OpenAI cookbook best practices for dense-text infographics:
    - Structured prompt: Scene / Subject / Important details / Use case / Constraints
    - Every literal text wrapped in quotes with role hint
    - Explicit negative constraints to prevent the model from inventing extra text
    - quality="high" + size="1024x1536" for dense small-text legibility

Usage:
    python3 scripts/gen_infographic.py
    python3 scripts/gen_infographic.py --quality medium    # cheaper draft
    python3 scripts/gen_infographic.py --print-prompt      # dry run, no token cost
    python3 scripts/gen_infographic.py --output /path/to/out.png
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from urllib import request as _req
from urllib.error import HTTPError, URLError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "configs" / "pyclaw.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "docs" / "assets" / "pyclaw-infographic.png"
MODEL_ID = "azure_openai/gpt-image-2"
SIZE = "1024x1536"

PROMPT = """\
Scene:
A polished editorial-grade technical infographic poster on a clean
warm-cream background (#fbfaf6) with subtle paper texture. Color palette
is dominated by deep navy (#0c2d6b) for titles and structural lines,
warm amber (#f4b942) as accent, plus three section tints: cool teal
(#5cb8b3), soft sage (#8fb88a), muted rose (#d68a8a). Modern sans-serif
typography throughout, crisp grid alignment, generous whitespace, no
decorative clutter, no stock photography.

Subject:
A single-page architecture infographic for an open-source AI agent
framework called PyClaw. The page contains a header, five numbered
sections, and a footer band, in this top-to-bottom order.

Important details:

(A) HEADER -- top 12% of canvas, full width, navy text on cream.
    Headline (centered, very large bold sans-serif, two lines):
        "PyClaw"
        "团队级 AI Agent · 4 层记忆 · 存算分离"
    Sub-headline directly below, smaller italic:
        "Production-grade Python AI agent with persistent memory,
         hook-driven core, and active-active horizontal scaling"
    A horizontal navy hairline rule separates header from body.

(B) SECTION 1 -- "SYSTEM ARCHITECTURE" -- top body band, full width.
    Numbered badge "1" in navy circle on left of section title.
    Section title: "SYSTEM ARCHITECTURE"
    Inside the band, FIVE flow-cards arranged horizontally in a single
    row, each card a rounded rectangle with a tiny line-icon, a card
    title, and 2-3 short bullet lines. Arrows "->" connect cards in
    order. Card sequence (left to right):
        Card 1 (teal tint):  "User Channel"
                             bullets: "飞书 WebSocket / Web SPA",
                                      "OpenAI 兼容 SSE"
        Card 2 (cream):       "Agent Runner"
                             bullets: "~1100 行单循环",
                                      "Hook 驱动",
                                      "11 内置工具"
        Card 3 (amber tint):  "Context Engine"
                             bullets: "Frozen Prefix · Per-Turn Suffix",
                                      "Prompt 预算 4 区"
        Card 4 (sage tint):   "Memory L1-L4"
                             bullets: "Redis · SQLite · sqlite-vec",
                                      "FTS5 + jieba"
        Card 5 (rose tint):   "Sandbox + MCP"
                             bullets: "Anthropic srt 沙箱",
                                      "8 条架构不变量"

(C) SECTION 2 -- "4-TIER MEMORY" -- middle band, left half, table style.
    Numbered badge "2" + section title "4-TIER MEMORY"
    A 4-column 4-row table with navy header row and alternating cream/
    pale-grey body rows. Headers: "Tier", "Backend", "Search", "Use".
    Rows:
        "L1 工作记忆"  | "Redis"        | "Hot index"      | "session 热数据"
        "L2 事实库"    | "SQLite + FTS5" | "jieba 分词"    | "结构化事实"
        "L3 流程 SOP"  | "SQLite + FTS5" | "jieba 分词"    | "可复用工作流"
        "L4 向量归档"  | "sqlite-vec"   | "语义相似"       | "长期记忆"

(D) SECTION 3 -- "KEY CAPABILITIES" -- middle band, right half.
    Numbered badge "3" + section title "KEY CAPABILITIES"
    Four small capability cards stacked vertically, each card with a
    line-icon and a one-line description:
        Lightning icon:  "Hook 驱动 · 5 类 hook 接入,不动核心"
        Recycle icon:    "自我进化 · SOP 自动毕业为 SKILL.md"
        Cluster icon:    "Active-Active · N worker 水平扩展 + Redis 亲和"
        Shield icon:     "Anthropic srt 沙箱 · 8 条架构不变量 fail-closed"

(E) SECTION 4 -- "BY THE NUMBERS" -- lower band, full width, four stat
    columns separated by thin vertical dividers. Each column has a
    HUGE bold navy number on top and a small caption below:
        "2760"  caption "单元/集成测试通过"
        "~14K"  caption "行 Python 源代码"
        "26"    caption "条架构决策 D1-D26"
        "MIT"   caption "开源协议 · 可商用"

(F) SECTION 5 -- "PYCLAW × KNOWME" -- bottom band, full width.
    Numbered badge "5" + section title "PYCLAW × KNOWME (姊妹篇)"
    Two side-by-side rounded boxes connected by a horizontal MCP
    protocol bridge with two arrows pointing in opposite directions:
        Left box (amber tint) labeled "PyClaw" subtitled "Agent Runtime"
        Bridge (navy) with text label "MCP" centered on it,
            upper arrow pointing RIGHT labeled "查询 query",
            lower arrow pointing LEFT labeled "返回 knowledge"
        Right box (teal tint) labeled "KnowMe" subtitled "Knowledge Vault"

(G) FOOTER -- bottom 6% of canvas, navy band with cream text.
    Centered text: "github.com/Timeflys2018/pyclaw  ·  公众号 Time留痕"

Use case:
A single-page editorial technical infographic poster intended to live at
the top of an open-source project README and as a hero card for blog
articles and X posts. The audience is engineering managers and senior
developers evaluating an AI agent framework. Must be legible at
thumbnail size and crisp at full resolution.

Constraints:
- Render every quoted string exactly as written, with NO substitutions,
  NO paraphrasing, NO translation drift. Chinese characters must render
  exactly as provided.
- Strong visual hierarchy: header > section titles > card titles > body.
- Clean grid alignment, even gutter spacing between sections.
- No watermark, no QR code, no stock photography, no decorative
  illustration of humans.
- No additional text, no random labels, no captions, no footnotes
  beyond what is specified above. The model must not invent extra
  copy on its own.
- No duplicate text. No placeholder lorem ipsum.
- Numbered section badges must read exactly "1" "2" "3" "4" "5" in
  numerical order.
"""


def load_gateway_config(config_path: Path) -> tuple[str, str]:
    """Read mify gateway baseURL + apiKey from pyclaw.json.

    Uses agent.providers.openai which points at /v1/, the same root
    /v1/images/generations sits under.
    """
    if not config_path.exists():
        raise FileNotFoundError(f"config not found: {config_path}")
    cfg = json.loads(config_path.read_text())
    p = cfg["agent"]["providers"]["openai"]
    base_url = p["baseURL"].rstrip("/")
    api_key = p["apiKey"]
    if not api_key:
        raise ValueError("openai.apiKey is empty in config")
    return base_url, api_key


def generate(
    *,
    base_url: str,
    api_key: str,
    prompt: str,
    quality: str,
    size: str = SIZE,
    timeout: int = 600,
) -> tuple[bytes, dict]:
    """POST /v1/images/generations and return (png_bytes, response_meta)."""
    url = f"{base_url}/images/generations"
    body = json.dumps(
        {
            "model": MODEL_ID,
            "prompt": prompt,
            "n": 1,
            "size": size,
            "quality": quality,
        }
    ).encode("utf-8")
    req = _req.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with _req.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except HTTPError as e:
        raise RuntimeError(
            f"HTTP {e.code}: {e.read().decode('utf-8', errors='replace')}"
        ) from e
    except URLError as e:
        raise RuntimeError(f"Network error: {e.reason}") from e

    items = payload.get("data") or []
    if not items or "b64_json" not in items[0]:
        raise RuntimeError(f"Unexpected response: {payload}")
    png = base64.b64decode(items[0]["b64_json"])
    meta = {k: v for k, v in payload.items() if k != "data"}
    return png, meta


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Generate PyClaw architecture infographic via "
        "gpt-image-2 (single-shot, structured prompt).",
    )
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    p.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    p.add_argument(
        "--quality",
        choices=["low", "medium", "high"],
        default="high",
        help="Default 'high' for dense-text infographic per OpenAI guide.",
    )
    p.add_argument(
        "--print-prompt",
        action="store_true",
        help="Print prompt and exit without calling the gateway.",
    )
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.print_prompt:
        print(PROMPT)
        return 0
    base_url, api_key = load_gateway_config(args.config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    print(f"Model:   {MODEL_ID}")
    print(f"Size:    {SIZE} | Quality: {args.quality}")
    print(f"Output:  {args.output}")
    print(f"Prompt:  {len(PROMPT)} chars")
    print("Calling gateway (this can take 30s-180s for high)...")
    t0 = time.time()
    png, meta = generate(
        base_url=base_url,
        api_key=api_key,
        prompt=PROMPT,
        quality=args.quality,
    )
    args.output.write_bytes(png)
    elapsed = time.time() - t0
    usage = meta.get("usage", {})
    print()
    print(f"OK  {len(png) / 1024:.0f} KB  {elapsed:.1f}s")
    print(f"     {usage.get('output_tokens', '?')} image tokens")
    print(f"     -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
