#!/usr/bin/env python3
"""从博客 MDX 派生分发草稿（半自动）。

分发结构（2026-11-26 更新）：个人博客 = 中心/最终承接（完整正文 + 海报展示）；
雪球 = 主打引流战场（active，纯文字约 400 字三短段盘面 + 边界 + 感悟，不配海报）；
小红书引流板 = 暂停（paused，默认不产出，恢复时加 --with-xhs）。

流程：博客 MDX → distribute.py 派生事实骨架与 $代码$ 关联（≤3 个、不含上证指数）→
人工按中枢共享风格卡（STYLE-CARDS / kazike-style-card.md）润色为约 400 字活人感短评
（严守数字/结论/边界不增不改、感悟逐字保留），逐项过目发布核对清单后才可发布。

用法:
  python distribute.py <mdx路径> [--date YYYYMMDD] [--out 目录] [--with-xhs]
  例: python distribute.py src/content/reviews/daily/2026-11-26.mdx --out content-inbox/2026-11-26-daily/
      → 在指定目录生成 xueqiu-publish-draft-20261126.md（小红书默认暂停）
"""
from __future__ import annotations
import argparse, re, sys
from pathlib import Path

# ---- 固定文案（与 src/data/channels.ts 保持一致）----
ABOUT = "一个持续记录市场、公开判断边界并回看错误的交易学习者。"
DISCLAIMER = "本站内容仅为个人市场复盘、投资交易学习和研究记录，不构成投资建议、收益承诺、代客理财或具体买卖指令。市场有风险，任何决策都应基于独立判断并由决策者自行承担结果。"
XUEQIU_DISCLAIMER = "个人市场复盘与学习记录，不构成投资建议或收益承诺，市场有风险，决策须独立。"
XUEQIU_TAGS = "#今日看盘# #雪球星计划# #ETF不懂就问#"
XUEQIU_TAGS_WEEKLY = "#今日看盘# #雪球星计划# #周度复盘#"
# v2 起首行不再注入 STAR_PLAN_TAG，话题统一收归文末双井号行
# 2026-12-26 用户定版（雪球破冰试验）：短评/边界里出现宽基指数/宽基 ETF 名时，
# 自动转成雪球 $代码$ 关联格式。白名单放宽到上证指数 + 宽基指数 + 7 只宽基 ETF；
# 长词必须排在正则前段（避免「科创50ETF」被截成「科创50」）。
# 三原则不变（雪球单篇最多 3 个代码关联）：
#   1) 重复的代码只挂第一处；2) 挂满 3 个后第 4 个起不挂；3) 严禁任何个股。
INDEX_TICKER_RE = re.compile(
    r"上证50ETF|沪深300ETF|中证500ETF|中证1000ETF|创业板ETF|科创50ETF|中证红利ETF|红利ETF|"
    r"上证指数|沪指|上证50|沪深300|中证500|中证1000|中证2000|创业板指|创业板(?!指)|"
    r"科创50|中证红利|恒生指数|恒指"
)
INDEX_TICKER_REPL = {
    "上证50ETF": "$上证50ETF(SH510050)$",
    "沪深300ETF": "$沪深300ETF(SH510300)$",
    "中证500ETF": "$中证500ETF(SH510500)$",
    "中证1000ETF": "$中证1000ETF(SH512100)$",
    "创业板ETF": "$创业板ETF(SZ159915)$",
    "科创50ETF": "$科创50ETF(SH588000)$",
    "中证红利ETF": "$红利ETF(SH510880)$",
    "红利ETF": "$红利ETF(SH510880)$",
    "上证指数": "$上证指数(SH000001)$",
    "沪指": "$上证指数(SH000001)$",
    "上证50": "$上证50(SH000016)$",
    "沪深300": "$沪深300(SH000300)$",
    "中证500": "$中证500(SH000905)$",
    "中证1000": "$中证1000(SH000852)$",
    "中证2000": "$中证2000(CSI932000)$",
    "创业板指": "$创业板指(SZ399006)$",
    "创业板": "$创业板指(SZ399006)$",
    "科创50": "$科创50(SH000688)$",
    "中证红利": "$中证红利(SH000922)$",
    "恒生指数": "$恒生指数(HKHSI)$",
    "恒指": "$恒生指数(HKHSI)$",
}
INDEX_TICKER_LIMIT = 3

def make_ticker_linker():
    """生成带状态的链接器：同一篇文章内重复代码只挂第一处、全篇最多 INDEX_TICKER_LIMIT 个。"""
    seen = set()
    def link(text: str) -> str:
        def _sub(m):
            tok = m.group(0)
            code = INDEX_TICKER_REPL[tok]
            if code in seen or len(seen) >= INDEX_TICKER_LIMIT:
                return tok
            seen.add(code)
            return code
        return INDEX_TICKER_RE.sub(_sub, text)
    return link

PUBLISH_OPS = """## 发布操作 · 曝光技巧（雪球创作者中心；2026-12-26 破冰 v2 更新）

- [ ] 关联股票：正文最多 3 个 $代码$ 关联（雪球单篇上限；生成三原则——重复代码只挂第一处、挂满 3 个后第 4 个起保持纯文本、严禁个股），白名单=上证指数+宽基指数+7 只宽基 ETF（上证50ETF/沪深300ETF/中证500ETF/中证1000ETF/创业板ETF/科创50ETF/红利ETF），发布前确认已挂代码均渲染为蓝色股票链接
- [ ] 关联话题：确认文末标签行（#今日看盘# #雪球星计划# 等双井号话题）发布后均渲染为蓝色话题链接（v2 起首行不再带话题）
- [ ] @今日话题 自荐：发布后在评论区 @今日话题——编辑团队会第一时间收到提示，优质原创有机会推荐至「今日话题」栏目
- [ ] 主页置顶（可选）：希望访客第一时间看到的篇目（如当周周报复盘）用「主页置顶」
- [ ] 日常短帖零裸链：不放任何 https 链接；引流只走主页/置顶/周报柔性指路（提博客名不带 URL）
"""
XHS_TAGS = "#A股 #每日复盘 #ETF #投资日记"
# 通用入口 = 个人博客（唯一引流去向）；**站点已于 2026-09-22 上线**，此处与
# `src/data/channels.ts` 的 blogUrl 保持一致（域名 fupanxinyuan.com），改域名时两处同步。
BLOG_URL = "https://www.fupanxinyuan.com"
# 2026-09-24：原「我的博客 · 心猿意马的羊｜交易复盘：A 股每日复盘、历史归档与判断校准的唯一入口」
# 一行，与 channels.ts 的 aboutText 后半句重复（都提完整复盘／历史归档／判断校准）。
# 用户拍板合并为「身份一句 + 博客地址」，故删去 BLOG_INTRO，只留下面这条桥接语。
BLOG_BRIDGE = "完整复盘、海报版与历史归档见博客："

def parse_mdx(text: str):
    """解析 frontmatter + 按 ## 章节分割正文。"""
    fm = {}
    fm_match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    body = text[fm_match.end():] if fm_match else text
    if fm_match:
        fmtext = fm_match.group(1)
        for line in fmtext.splitlines():
            m = re.match(r"^(title|summary|date|data_as_of|type|id):\s*(.+?)\s*$", line)
            if m:
                fm[m.group(1)] = m.group(2).strip().strip('"').strip("'")
        pm = re.search(r"^poster:\s*\n\s*src:\s*(.+?)\s*$", fmtext, re.M)
        if pm:
            fm["poster_src"] = pm.group(1).strip().strip('"').strip("'")
    sections, cur = {}, None
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+)$", line)
        if m:
            cur = m.group(1).strip(); sections[cur] = []
        elif cur is not None:
            sections[cur].append(line)
    sections = {k: "\n".join(v).strip() for k, v in sections.items()}
    return fm, sections

def strip_marker(s: str) -> str:
    """去掉「**确认原文**」标记（粗体小标题行）与行内「确认原文：」前缀。"""
    lines = []
    for line in s.splitlines():
        if line.strip() == "**确认原文**":
            continue
        line = re.sub(r"^\s*(?:\*\*确认原文\*\*|确认原文)\s*[：:]\s*", "", line)
        lines.append(line)
    return "\n".join(lines).strip()

def title_xueqiu(title: str) -> str:
    return title.replace(" / ", "，").replace("/", "，")

# ---- 雪球短评：从摘要里逐字截取三句主干（2026-09-24 改） ----
# 背景：雪球帖原先整段搬运博客摘要（360–570 字），用户反馈「下面的文字太多」。
# 规则固定为「量价（首句）+ 结构/大小盘 + 外围」，**只用原文句子、不新增不改写**；
# 命中不足时按原文顺序补足，最后按原文出现顺序排列。改规则只改这里。
DIGEST_MAX_SENTENCES = 3
DIGEST_KW_STRUCT = ("大小盘", "小盘", "大盘", "微盘", "小票", "两头", "降波")
DIGEST_KW_OUTER = ("外围", "恒指", "纳指", "标普", "道指", "港股", "美股", "隔夜")

def split_sentences(text: str):
    """按中英文句末标点切句，保留标点。"""
    parts = [p for p in re.split(r"(?<=[。！？!?])", (text or "").strip()) if p.strip()]
    if parts:
        return parts
    t = (text or "").strip()
    return [t] if t else []

def pick_digest(summary: str, max_n: int = DIGEST_MAX_SENTENCES) -> str:
    """逐字截取三句主干：首句（通常是量价）+ 结构句 + 外围句。

    **逐字**含义：只按句选取、不做句内增删改写。句子里夹带的 markdown 加粗标记
    （`**`）会被剔除——它是母稿的排版标记，不是内容。
    注意 `DIGEST_KW_STRUCT` 不要放「指数强于」这类**结论短语**：它会命中「领先指数强于上证」
    这类句子，把本该给「结构/大小盘」的顺位抢走（2026-09-23 实测踩到）。
    **也不要放裸词「结构」**（2026-09-24 实测）：它会命中「短期**均线结构**转弱」这种
    *均线*结构句，同样抢走顺位；结构/大小盘用「大小盘/小盘/大盘/微盘/小票」等具体词。
    """
    sents = split_sentences(summary)
    if len(sents) <= max_n:
        return "".join(sents).replace("**", "")
    picked = [0]
    for kws in (DIGEST_KW_STRUCT, DIGEST_KW_OUTER):
        for i, s in enumerate(sents):
            if i in picked:
                continue
            if any(k in s for k in kws):
                picked.append(i)
                break
    for i in range(len(sents)):
        if len(picked) >= max_n:
            break
        if i not in picked:
            picked.append(i)
    picked = sorted(set(picked))[:max_n]
    return "".join(sents[i] for i in picked).replace("**", "")

def bullets_to_plain(block: str) -> str:
    """markdown 无序列表（- **X**：Y）→ 纯文本「· X：Y」，并去掉加粗标记。
    条目之间留空行（2026-10-30 用户反馈）：雪球粘贴会把单换行合并成一行，空行才是可靠分段（0924 规则同源）。"""
    out = []
    for line in (block or "").splitlines():
        s = line.strip()
        if not s:
            continue
        s = re.sub(r"^[-*]\s+", "", s).replace("**", "")
        # 2026-12-26 破冰 v2：边界条目里的「X 票」行话转写成白话「X 观察」
        s = re.sub(r"(反包|量能|劈叉|均线|方向)票(?=[：:])", r"\1观察", s)
        out.append("· " + s)
    return "\n\n".join(out)

BROAD_INDEX_NAMES = ("沪深300", "上证50", "中证A500", "创业板", "科创50", "中证500", "中证1000", "中证2000", "微盘")
OUTER_KW = ("外围", "美股", "港股", "恒指", "恒生科技", "纳指", "标普", "道指", "黄金", "隔夜")

def format_market_paragraphs(text: str) -> str:
    """将判断段正文按「量价与上证 / 宽基结构与板块 / 外围」拆成 3 个空行分隔纯文本短段。

    自动剥离首行「题眼：…」与末尾「主要矛盾是：…」「保留边界：…」「边界在于…」句，保留原文句子、剔除 `**`。
    """
    cleaned_lines = [
        ln for ln in (text or "").replace("**", "").splitlines()
        if not re.match(r"^\s*题眼[：:]", ln)
    ]
    sents = split_sentences("\n".join(cleaned_lines))
    kept = []
    for s in sents:
        st = s.strip()
        if not st:
            continue
        if re.match(r"^(?:主要矛盾|保留边界|边界在于)", st):
            continue
        kept.append(st)
    if len(kept) <= 3:
        return "\n\n".join(kept)
    outer_sents, inner_sents = [], []
    for s in kept:
        is_outer_kw = any(k in s for k in OUTER_KW)
        broad_hits = sum(1 for b in BROAD_INDEX_NAMES if b in s)
        if is_outer_kw and broad_hits < 2:
            outer_sents.append(s)
        else:
            inner_sents.append(s)
    if len(inner_sents) <= 2:
        p1, p2 = inner_sents, []
    else:
        p1, p2 = inner_sents[:2], inner_sents[2:]
    paras = ["".join(grp) for grp in (p1, p2, outer_sents) if grp]
    return "\n\n".join(paras)

def build_xueqiu(fm, sec, date_stem, month_day):
    title = title_xueqiu(fm.get("title", ""))
    weekly = fm.get("type") == "weekly"
    label_head = "周度复盘" if weekly else "复盘"
    tags = XUEQIU_TAGS_WEEKLY if weekly else XUEQIU_TAGS
    # 2026-11-26 定版：雪球不再配海报，改为 3 短段盘面展开 + 边界观察 + 个人感悟一句；海报保留在个人博客。
    source_text = strip_marker(sec.get("当前判断", "")) or fm.get("summary", "")
    market_body = format_market_paragraphs(source_text)
    boundary = bullets_to_plain(sec.get("边界与观察", ""))
    feeling = strip_marker(sec.get("个人感悟", "")).replace("**", "")
    # 2026-10-27 用户定版 + 2026-10-28 三原则：正文挂钩点自动生成 $代码$，重复只挂第一处、上证指数不挂、全篇最多 3 个
    linker = make_ticker_linker()
    market_body = linker(market_body)
    boundary = linker(boundary)
    head = f"{month_day} {label_head}：{title}"
    parts = [head, market_body]
    if boundary:
        parts.append(f"接下来看：\n\n{boundary}")
    if feeling:
        parts.append(feeling)
    # 2026-12-26 破冰 v2：日常短帖零裸链（去 BLOG_BRIDGE+BLOG_URL），改留 A/B 问句槽位
    # （不自动填，发布前由创作台按问法库替换 1 条 ≤25 字心态/体感题）；周报柔性指路无 URL。
    if weekly:
        parts.append("完整复盘、海报版与历史对账归档见同名个人博客「心猿意马的羊｜交易复盘」。")
    else:
        parts.append("{{AB_QUESTION_SLOT}}  # 润色时替换为问法库中 1 条 ≤25 字心态/体感题")
    parts.append(f"免责声明：{XUEQIU_DISCLAIMER}")
    parts.append(tags)
    body = "\n\n".join(p for p in parts if p)
    return f"""{body}

---

## 发布核对清单（发布前逐项过）

- [ ] 标题、盘面、边界、感悟与已确认终稿一致（不新增、不改义）
- [ ] 纯文字发帖（不配海报；海报版仅留个人博客，可发雪球文章或讨论）
- [ ] 正文里无残留 markdown 标记（`**` / `![` / 行首 `-` / `---`）
- [ ] 数据来源标注为「公开市场数据」，未补造具体行情提供方
- [ ] 无持仓、仓位、账户金额、收益截图或具体买卖动作
- [ ] 免责声明与 `docs/content/site-copy.md` 第 7 节雪球精简口径一致
- [ ] 日常短帖零裸链（无 https 链接）；{{AB_QUESTION_SLOT}} 已替换为 ≤25 字心态/体感题
- [ ] 文末双井号话题行渲染为蓝色话题链接（周报柔性指路只提博客名、不带 URL）

---

{PUBLISH_OPS}"""

def build_xhs(fm, sec, date_stem, month_day):
    title = title_xueqiu(fm.get("title", ""))
    teaser = f"poster-{date_stem}-teaser.png"
    feeling = strip_marker(sec.get('个人感悟',''))
    return f"""# 小红书发布版 · {fm.get('date','')} 每日复盘（分发草稿）

> 状态：draft（待用户确认后发布）
> 来源：博客 MDX + `content-inbox/{fm.get('date','')}-daily/handoff.md`（已确认终稿）
> 用途：小红书图文发布。**只发海报 + 短文案**，不放长文（长文体验差、限流风险高）。
> 发布时：上传 `{teaser}`（1080×1440 引流版）；正文不放任何外链/二维码/微信号。

---

## 标题（三选一，建议 A/B 测两天）

- **A（信息型）**：`{title}｜{month_day} A股收盘复盘`
- **B（金句型）**：`{feeling[:24]}…｜{month_day}复盘`  ← 人工润色
- **C（悬念型）**：`{{SUSPENSE}}`  ← 人工填（如「缩量普涨，是反抽还是新起点？」）

（小红书标题 ≤ 20 字最佳，带"复盘/ETF/指数"等搜索词。）

## 正文（配图：{teaser}）

```
{month_day} 收盘复盘。

{fm.get('summary','')}

{{HOOK}}  ← 人工填一句钩子（如金句或反问）

📌 每日复盘、历史归档与后续校准见同名博客「心猿意马的羊｜交易复盘」
不荐股 · 不晒持仓 · 数据日期可见 · 原判断不覆盖
```

## 标签

`{XHS_TAGS}`

（标签 4-6 个即可；前两个必须是内容关键词。）

## 发布核对清单

- [ ] 海报为 `{teaser}`（1080×1440 引流版，非 2000 长图）
- [ ] 标题未用「抄底 / 必涨 / 翻倍 / 稳赚」等敏感词
- [ ] 正文无外链、无二维码、无微信号、无收益截图
- [ ] 正文含免责性表述（不荐股·不晒持仓）
- [ ] CTA 只用「搜索站内 / 同名博客」类引导，不写具体 URL
- [ ] 发布后 30 分钟看一次限流提示

## 定位备忘（每次发布前默读一遍）

小红书是**曝光/人设渠道**，不是转化渠道。站外链接受限，它的任务是让更多人持续看到「心猿意马的羊」在稳定、准时、可校准地做公开复盘；把读者带到完整版博客的主链路是雪球/知乎。流量慢是正常的，留存质量比瞬时流量重要。
"""

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mdx", type=Path)
    ap.add_argument("--out", type=Path, default=Path("."))
    ap.add_argument("--date", help="日期 stem（默认从 frontmatter date 提取）")
    ap.add_argument("--with-xhs", action="store_true", help="同时生成小红书草稿（默认暂停，不产出）")
    a = ap.parse_args()
    text = a.mdx.read_text(encoding="utf-8")
    fm, sec = parse_mdx(text)
    date = fm.get("date", "")
    if not date:
        print("无法从 frontmatter 提取 date", file=sys.stderr); return 2
    date_stem = (a.date or date).replace("-", "")
    month_day = f"{int(date[5:7])}/{int(date[8:10])}"
    a.out.mkdir(parents=True, exist_ok=True)
    xq = a.out / f"xueqiu-publish-draft-{date_stem}.md"
    xq.write_text(build_xueqiu(fm, sec, date_stem, month_day), encoding="utf-8")
    print(f"已生成: {xq}")
    if a.with_xhs:
        xhs = a.out / f"xhs-publish-draft-{date_stem}.md"
        xhs.write_text(build_xhs(fm, sec, date_stem, month_day), encoding="utf-8")
        print(f"已生成: {xhs}")
    else:
        print("小红书草稿：paused（2026-08-31 起暂停，加 --with-xhs 恢复生成）")
    print("注意：关键事实表「说明」列需人工补。")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
