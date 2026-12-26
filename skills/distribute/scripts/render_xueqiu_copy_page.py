#!/usr/bin/env python3
"""从已润色的 xueqiu-publish-draft-YYYYMMDD.md 生成离线可双击打开的雪球专用复制页。

解决痛点：从聊天框或 Markdown 代码块直接复制文本时，剪贴板常附带 `<pre><code>` HTML，
雪球网页富文本编辑器过滤 `<pre>` 后会把内部 `\n\n` 折叠为空格，导致整篇糊成一段。
本工具生成自包含离线 HTML（支持 `file://` 双击直接打开），通过拦截 `copy` 事件
同时写入干净语义 HTML（`<p>` / `<strong>` / `<blockquote>` 或 `<div><br></div>`）与 `\r\n\r\n` 纯文本，
提供「复制标题」「复制正文 · 写文章/专栏」「复制全文 · 发讨论短帖」「纯文本兜底」四个按钮。

用法:
  python skills/distribute/scripts/render_xueqiu_copy_page.py <draft_md_path> [--out <html_path>]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

TICKER_RE = re.compile(r"\$[^$\n]+\([^$\n]+\)\$")


def extract_post_body(md_text: str) -> str:
    """提取首个 --- 分隔线之前的雪球发帖正文。"""
    lines = md_text.splitlines()
    out = []
    for line in lines:
        if line.strip() == "---":
            break
        out.append(line)
    return "\n".join(out).strip()


def split_blocks(body: str) -> list[str]:
    """按空行切分为独立段落块，并清理意外的残留 markdown 标记。"""
    raw_blocks = re.split(r"\r?\n\s*\r?\n", body.strip())
    cleaned = []
    for blk in raw_blocks:
        # 块内若意外有单换行，合并后再去首尾空白
        merged = " ".join(part.strip() for part in blk.splitlines() if part.strip())
        if not merged:
            continue
        merged = merged.replace("**", "")
        cleaned.append(merged)
    return cleaned


def classify_blocks(blocks: list[str]) -> tuple[str, list[dict]]:
    """将首块拆为标题，其余块分类以便生成干净的雪球 HTML 与预览。

    2026-12-26 破冰 v2 兼容：日常短帖没有首行 star_tag、没有 URL bridge 行，
    结尾可能是 {{AB_QUESTION_SLOT}} 槽位（日常）或「完整复盘…同名博客」柔性指路（周报）。
    定位改为先找 disclaimer（以「免责声明」开头），感悟引用块 = 其前（跳过
    AB 槽位/bridge/bullets/lead 之后）的第一个普通段落——不再依赖 bridge_idx，
    避免把结尾 A/B 站队问句误吞或误套引用样式。
    """
    if not blocks:
        raise ValueError("草稿正文为空，无法解析标题与段落")
    title = blocks[0]
    rest = blocks[1:]

    def is_structural_tail(blk: str) -> bool:
        return (
            blk.startswith("免责声明")
            or "{{AB_QUESTION_SLOT}}" in blk
            or blk.startswith("完整复盘")
            or "fupanxinyuan.com" in blk
        )

    disclaimer_idx = None
    for idx, blk in enumerate(rest):
        if blk.startswith("免责声明"):
            disclaimer_idx = idx
            break

    quote_idx = None
    for idx, blk in enumerate(rest):
        if is_structural_tail(blk):
            for back in range(idx - 1, -1, -1):
                prev = rest[back]
                if prev.startswith("· "):
                    continue
                if prev.endswith("：") or prev.endswith(":"):
                    continue
                if back == 0 and prev.startswith("#") and prev.endswith("#"):
                    continue
                quote_idx = back
                break
            break

    items: list[dict] = []
    for idx, blk in enumerate(rest):
        kind = "paragraph"
        if idx == 0 and blk.startswith("#") and blk.endswith("#"):
            kind = "star_tag"
        elif blk.startswith("· "):
            kind = "bullet"
        elif blk.endswith("：") or blk.endswith(":"):
            kind = "lead_colon"
        elif blk.startswith("免责声明"):
            kind = "disclaimer"
        elif "{{AB_QUESTION_SLOT}}" in blk:
            kind = "ab_slot"
        elif blk.startswith("完整复盘") or "fupanxinyuan.com" in blk:
            kind = "bridge"
        elif blk.startswith("#"):
            kind = "tags"
        elif idx == quote_idx:
            kind = "quote"
        items.append({"kind": kind, "text": blk})
    return title, items


def format_rich_html(items: list[dict]) -> str:
    """生成适合雪球「写文章/专栏」富文本编辑器的干净语义 HTML（不含 <pre>）。"""
    parts: list[str] = []
    for it in items:
        kind = it["kind"]
        esc = html.escape(it["text"], quote=False)
        if kind == "lead_colon":
            parts.append(f"<p><strong>{esc}</strong></p>")
        elif kind == "bullet":
            # 突出「· 关键词：」中的关键词
            m = re.match(r"^(·\s*[^：:]+[：:])(.*)$", it["text"])
            if m:
                k_esc = html.escape(m.group(1), quote=False)
                v_esc = html.escape(m.group(2), quote=False)
                parts.append(f"<p><strong>{k_esc}</strong>{v_esc}</p>")
            else:
                parts.append(f"<p>{esc}</p>")
        elif kind == "quote":
            parts.append(f"<blockquote><p>{esc}</p></blockquote>")
        else:
            parts.append(f"<p>{esc}</p>")
    return "".join(parts)


def format_discussion_html(title: str, items: list[dict]) -> str:
    """生成适合雪球「发讨论短帖」的显式空行 HTML（div + br，防吞空行）。"""
    all_lines = [title] + [it["text"] for it in items]
    parts: list[str] = []
    for i, ln in enumerate(all_lines):
        esc = html.escape(ln, quote=False)
        if i == 0:
            parts.append(f"<div><strong>{esc}</strong></div>")
        else:
            parts.append(f"<div>{esc}</div>")
        if i < len(all_lines) - 1:
            parts.append("<div><br></div>")
    return "".join(parts)


def build_html_page(title: str, items: list[dict], source_name: str) -> str:
    body_lines = [it["text"] for it in items]
    plain_body = "\r\n\r\n".join(body_lines)
    plain_full = "\r\n\r\n".join([title] + body_lines)
    rich_body_html = format_rich_html(items)
    discussion_html = format_discussion_html(title, items)

    char_count = sum(len(x) for x in body_lines)
    tickers = TICKER_RE.findall(plain_full)

    preview_blocks = []
    for it in items:
        esc = html.escape(it["text"], quote=False)
        kind = it["kind"]
        if kind == "star_tag":
            preview_blocks.append(f'<p class="tag-line">{esc}</p>')
        elif kind == "lead_colon":
            preview_blocks.append(f'<p class="lead-colon"><strong>{esc}</strong></p>')
        elif kind == "bullet":
            m = re.match(r"^(·\s*[^：:]+[：:])(.*)$", it["text"])
            if m:
                preview_blocks.append(
                    f'<p class="bullet"><strong>{html.escape(m.group(1))}</strong>{html.escape(m.group(2))}</p>'
                )
            else:
                preview_blocks.append(f'<p class="bullet">{esc}</p>')
        elif kind == "quote":
            preview_blocks.append(f'<blockquote class="quote">{esc}</blockquote>')
        elif kind in ("bridge", "disclaimer", "tags"):
            preview_blocks.append(f'<p class="meta-line">{esc}</p>')
        else:
            preview_blocks.append(f"<p>{esc}</p>")

    payload = json.dumps(
        {
            "title": title,
            "plainBody": plain_body,
            "plainFull": plain_full,
            "richBodyHtml": rich_body_html,
            "discussionHtml": discussion_html,
        },
        ensure_ascii=False,
    )

    tickers_text = "、".join(tickers) if tickers else "无"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>雪球专用一键复制 · {html.escape(title)}</title>
  <style>
    :root {{
      --bg: #f6f7f9;
      --card: #ffffff;
      --ink: #1f2329;
      --muted: #646a73;
      --border: #e5e7eb;
      --accent: #1366ec;
      --accent-soft: #eef4ff;
      --ok: #12805c;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 28px 16px 48px;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
      line-height: 1.7;
    }}
    .wrap {{
      max-width: 780px;
      margin: 0 auto;
    }}
    .panel {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 22px 24px;
      box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04);
      margin-bottom: 18px;
    }}
    .eyebrow {{
      font-size: 12px;
      color: var(--muted);
      margin-bottom: 6px;
    }}
    h1 {{
      font-size: 20px;
      margin: 0 0 12px;
      line-height: 1.4;
    }}
    .stats {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px 18px;
      font-size: 13px;
      color: var(--muted);
      margin-bottom: 16px;
    }}
    .actions {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 10px;
    }}
    button {{
      cursor: pointer;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 11px 14px;
      font-size: 14px;
      font-weight: 600;
      background: #fff;
      color: var(--ink);
      transition: all 0.15s ease;
      text-align: center;
    }}
    button:hover {{
      border-color: var(--accent);
      color: var(--accent);
    }}
    button.primary {{
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }}
    button.primary:hover {{
      filter: brightness(0.95);
      color: #fff;
    }}
    .status {{
      margin-top: 12px;
      min-height: 22px;
      font-size: 13px;
      font-weight: 600;
      color: var(--ok);
    }}
    .tip {{
      margin-top: 10px;
      padding: 10px 12px;
      background: var(--accent-soft);
      border-radius: 8px;
      font-size: 13px;
      color: #274472;
    }}
    .preview-title {{
      font-size: 19px;
      font-weight: 700;
      padding-bottom: 12px;
      margin-bottom: 16px;
      border-bottom: 1px dashed var(--border);
    }}
    .preview p {{
      margin: 0 0 14px;
      font-size: 15px;
    }}
    .preview p.tag-line,
    .preview p.meta-line {{
      color: #2c5282;
      font-size: 14px;
    }}
    .preview p.bullet {{
      padding-left: 4px;
    }}
    .preview blockquote.quote {{
      margin: 16px 0;
      padding: 10px 14px;
      border-left: 3px solid var(--accent);
      background: #f8fafc;
      font-size: 15px;
      color: #1e293b;
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="panel">
      <div class="eyebrow">雪球网页专用排版复制工具 · 来源：{html.escape(source_name)}</div>
      <h1>{html.escape(title)}</h1>
      <div class="stats">
        <span>正文（含边界/感悟/底栏）：约 {char_count} 字</span>
        <span>$代码$ 关联：{len(tickers)} 个（{html.escape(tickers_text)}）</span>
        <span>无 &lt;pre&gt; 脏标签 · 段落强制空行</span>
      </div>
      <div class="actions">
        <button type="button" onclick="copyAction('title')">1. 复制标题</button>
        <button type="button" class="primary" onclick="copyAction('article')">2. 复制正文 · 写文章/专栏（推荐）</button>
        <button type="button" onclick="copyAction('discussion')">3. 复制全文 · 发讨论短帖（含空行）</button>
        <button type="button" onclick="copyAction('plain')">4. 纯文本双换行兜底</button>
      </div>
      <div id="status" class="status"></div>
      <div class="tip">
        <strong>使用指引：</strong>若发雪球<strong>「写文章 / 专栏」</strong>，先点「1. 复制标题」贴到标题框，再点「2. 复制正文」贴到正文框（保留段落、关键词加粗与感悟引用块）；若发雪球<strong>「发讨论」短帖框</strong>，直接点「3. 复制全文」即可。如果某编辑器过滤富文本换行，改点「4. 纯文本双换行兜底」。
      </div>
    </div>

    <div class="panel preview">
      <div class="preview-title">{html.escape(title)}</div>
      {"".join(preview_blocks)}
    </div>
  </div>

  <script>
    const DATA = {payload};
    let activeClip = null;

    document.addEventListener("copy", (e) => {{
      if (!activeClip) return;
      e.preventDefault();
      e.clipboardData.setData("text/plain", activeClip.plain);
      if (activeClip.html) {{
        e.clipboardData.setData("text/html", activeClip.html);
      }}
    }});

    function copyAction(mode) {{
      const status = document.getElementById("status");
      if (mode === "title") {{
        activeClip = {{ plain: DATA.title, html: null }};
      }} else if (mode === "article") {{
        activeClip = {{ plain: DATA.plainBody, html: DATA.richBodyHtml }};
      }} else if (mode === "discussion") {{
        activeClip = {{ plain: DATA.plainFull, html: DATA.discussionHtml }};
      }} else {{
        activeClip = {{ plain: DATA.plainFull, html: null }};
      }}

      const ta = document.createElement("textarea");
      ta.value = activeClip.plain;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      let ok = false;
      try {{
        ok = document.execCommand("copy");
      }} catch (err) {{
        ok = false;
      }}
      document.body.removeChild(ta);
      const labelMap = {{
        title: "已复制标题（纯文本），请粘贴至雪球文章标题栏。",
        article: "已复制正文排版（含独立段落 + 关键词加粗 + 感悟引用块 + 双换行），可直接粘贴到雪球「写文章」正文框。",
        discussion: "已复制全文排版（含标题 + 显式空行），可直接粘贴到雪球「发讨论」短帖框。",
        plain: "已复制纯文本（双回车分段，无 HTML 格式）。"
      }};
      activeClip = null;
      status.textContent = ok ? labelMap[mode] : "复制失败，请手动全选下方预览区复制。";
    }}
  </script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("draft_md", type=Path, help="已润色的 xueqiu-publish-draft-YYYYMMDD.md 路径")
    ap.add_argument("--out", type=Path, help="输出 HTML 路径（默认同目录 xueqiu-copy-YYYYMMDD.html）")
    args = ap.parse_args()

    md_text = args.draft_md.read_text(encoding="utf-8")
    body = extract_post_body(md_text)
    blocks = split_blocks(body)
    title, items = classify_blocks(blocks)

    if args.out:
        out_path = args.out
    else:
        m = re.search(r"(\d{8})", args.draft_md.stem)
        stem = f"xueqiu-copy-{m.group(1)}" if m else f"{args.draft_md.stem}-copy"
        out_path = args.draft_md.parent / f"{stem}.html"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_html = build_html_page(title, items, args.draft_md.name)
    out_path.write_text(out_html, encoding="utf-8")
    print(f"已生成雪球专用复制页: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
