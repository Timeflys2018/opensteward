# 用 gpt-image-2 画 infographic 的实战指南

本文档沉淀了在 Unione 项目里用 OpenAI `gpt-image-2` 一次性生成**架构 infographic / 图文 post / 技术海报**的全套方法论。来源是 OpenAI 官方 cookbook + 多家社区实践 + Unione 自己踩坑后的经验。

适用场景:GitHub README hero 图、公众号头图、X post 卡片、技术博客插图、汇报海报。

## 目录

- [先记 5 个铁律](#先记-5-个铁律)
- [模型基本信息](#模型基本信息)
- [5 段式 prompt 模板](#5-段式-prompt-模板)
- [文字渲染的 4 条纪律](#文字渲染的-4-条纪律)
- [布局指令的关键词](#布局指令的关键词)
- [尺寸与质量怎么选](#尺寸与质量怎么选)
- [完整 Unione 实战 prompt 解剖](#完整-unione-实战-prompt-解剖)
- [常见坑](#常见坑)
- [迭代与编辑](#迭代与编辑)
- [Checklist: 发布前 QA](#checklist-发布前-qa)
- [参考](#参考)

---

## 先记 5 个铁律

如果你时间紧只能记 5 条,记这 5 条:

1. **每个要出现的字必须用引号包起来** — `"Unione"` 不是 `Unione`。这是 OpenAI 官方说的让 AI 把它当"render target"而不是"参考词"。
2. **每个文字块必须标明角色** — `headline` / `subhead` / `card title` / `caption` / `footer`,模型靠 role hint 决定字号和层级。
3. **prompt 必须分段(Scene / Subject / Important details / Use case / Constraints)**,不要写一大段。模型按段优先级解析,顺序错就出错。
4. **infographic 必须 `quality=high`** — `low` 和 `medium` 会糊小字,前面所有 prompt 努力都白费。
5. **结尾必加 negative constraint**:`No additional text, no random labels, no extra captions`。否则模型会觉得"text is good"主动给你加乱七八糟的字。

违反任何一条,出图质量都会断崖式下跌。

---

## 模型基本信息

| 项 | 值 |
|---|---|
| 模型 ID | `gpt-image-2`(2026-04-21 release) |
| 网关全称 | `azure_openai/gpt-image-2`(mify 网关需带 provider 前缀) |
| 端点 | `POST /v1/images/generations` |
| 支持尺寸 | `1024x1024` / `1024x1536`(竖) / `1536x1024`(横) / `2048x2048` / `auto` |
| 支持质量 | `low` / `medium` / `high` / `auto` |
| 输出 | `b64_json` (PNG, 默认 opaque, 不支持 transparent) |
| 文字准确率 | OpenAI 内部基准 ~99%(对比 1.5 的 90-95%) |
| CJK 支持 | ✅ 中/日/韩/印地/孟加拉/阿拉伯,**实测中文标签 17 个全准** |
| Knowledge cutoff | 2025-12 |

**与 1.5 / 1 的关键差异**:文字渲染、CJK 支持、布局连贯性、密集排版能力都是质变,旧模型出 infographic 不可靠,**画 infographic 一律用 2**。

---

## 5 段式 prompt 模板

OpenAI cookbook 推荐的标准结构。每段必须有,顺序不可换:

```
Scene:
[背景 / 画布 / 配色基调 / 字体倾向 / 整体风格关键词]

Subject:
[主体物是什么 (单页 infographic / 海报 / slide 等),
 包含哪几个区域 / 顶到底的结构]

Important details:
(A) [第一区: 位置 + 内容 + 引号包裹的精确文字 + 字体 / 字号提示]
(B) [第二区: ...]
(C) [...]

Use case:
[做什么用 - "GitHub README hero", "pitch deck slide",
 "magazine cover" - 一句话, 模型靠它决定 polish level]

Constraints:
- [必须保留 / 必须不改 / 必须避免 的清单]
- [Negative constraint: no extra text, no random labels, ...]
```

**为什么这个顺序**:模型读 prompt 是有"早期 token 设定 mode"的特性。Scene 决定渲染模式(infographic vs photo vs UI vs poster),Subject 决定主体,details 填层级,Use case 校准 polish,Constraints 锁死边界。换顺序模型就跑偏。

---

## 文字渲染的 4 条纪律

文字是 gpt-image-2 最强但也最脆弱的能力。守住 4 条:

### 1. 引号 + 角色

```
❌ Title says Unione
❌ Top of the canvas: Unione

✅ Headline (centered, very large bold sans-serif):
       "Unione"
✅ Footer text reads exactly: "github.com/Timeflys2018/unione"
```

`headline` / `subhead` / `card title` / `caption` / `bullet` / `stat figure` / `footer` 这些都是模型认得的 role 词。

### 2. 单行文字 ≤ 8 个词

超过 8 个词就提高出错率。需要长文字就拆成 headline + subhead 两行。

### 3. 多语言显式标记

```
✅ Headline (Chinese): "团队级 AI Agent · 4 层记忆"
✅ Sub-headline (English, italic): "Production-grade Python AI agent"
```

不要让模型猜哪个词是哪国语言。中英混排也要分行注明。

### 4. Negative constraint 必须加

infographic 风险最高的不是字写错,是**模型主动加你没要的字**(假 caption、假 footnote、假 byline)。结尾必须有:

```
- No additional text, no random labels, no captions or footnotes
  beyond what is specified above. The model must not invent extra
  copy on its own.
- No duplicate text. No placeholder lorem ipsum.
```

---

## 布局指令的关键词

模型认得这些**位置词**(用它们,别用模糊形容):

| 位置 | 关键词 |
|---|---|
| 顶部 | `top X% of canvas`、`upper third`、`header band` |
| 中部 | `middle band`、`center`、`vertically centered` |
| 底部 | `bottom Y% of canvas`、`footer band` |
| 左/右 | `left half` / `right half`、`upper-left corner` |
| 行内顺序 | `from left to right` / `top to bottom` |

模型认得的**结构词**:

| 概念 | 关键词 |
|---|---|
| 卡片 | `rounded rectangle card`、`flow-card` |
| 表格 | `N-column M-row table with header row` |
| 流程箭头 | `arrows "→" connect cards in order` |
| 编号徽章 | `numbered badge "1" in navy circle` |
| 数据柱 | `stat column with HUGE bold number on top, small caption below` |
| 分隔 | `horizontal hairline rule`、`thin vertical divider` |
| 间距 | `even gutter spacing`、`generous whitespace` |
| 网格对齐 | `crisp grid alignment` |

**配色具体到 hex**:

```
✅ deep navy (#0c2d6b) for titles
✅ warm cream (#fbfaf6) background
❌ "navy color"、"some warm tone"  ← 不准, 模型会乱给
```

---

## 尺寸与质量怎么选

来自 cuty.ai / fal.ai / OpenAI cookbook 的实战表:

| 用途 | 尺寸 | 质量 | 备注 |
|---|---|---|---|
| **Infographic / 教育图** | `1024x1536` 或 `1536x1024` | **high** | 必须 high, 否则小字必糊 |
| Marketing ad | `1024x1024` 或 `1080x1350` | high (字多时) / medium | 看字密度 |
| Pitch-deck slide | `1536x1024` | high | 小字 + 数字必须 high |
| Packaging mockup | `1024x1536` | high | 多行字 + 3D 表面 |
| UI mockup | `1024x1536` | medium | 布局为主, medium 够 |
| 概念草图 / ideation | 任意 | low | ~15-30s, 快速试错 |

**实测成本**(在 mify 网关 1024×1536):

| 质量 | 耗时 | output_tokens | 备注 |
|---|---|---:|---|
| low | ~30s | ~160 | 字会糊, **不要给 infographic 用** |
| medium | ~57s | ~1370 | 中等密度可以, 高密度仍模糊 |
| high | **~200s** | **~5500** | infographic 唯一选择 |

high 比 low 慢 7 倍、贵 35 倍。**别为了省钱在 infographic 上用 low/medium,你会浪费更多 token 在重新出图上。**

---

## 完整 Unione 实战 prompt 解剖

下面是 Unione 主架构 infographic(`docs/assets/unione-infographic.png`)的真实 prompt,**一次出图 8.2/10,17 个中文标签全准**。

完整源码在 [`scripts/gen_infographic.py`](../../scripts/gen_infographic.py)。这里只解剖结构。

### Scene 段 — 全局调性

```
Scene:
A polished editorial-grade technical infographic poster on a clean
warm-cream background (#fbfaf6) with subtle paper texture. Color palette
is dominated by deep navy (#0c2d6b) for titles and structural lines,
warm amber (#f4b942) as accent, plus three section tints: cool teal
(#5cb8b3), soft sage (#8fb88a), muted rose (#d68a8a). Modern sans-serif
typography throughout, crisp grid alignment, generous whitespace, no
decorative clutter, no stock photography.
```

要点:

- 全局风格关键词 `editorial-grade technical infographic poster` — 模型靠这句切到正确 mode
- 主色 + 辅色全部 hex,不留模糊空间
- `crisp grid alignment` + `generous whitespace` + `no decorative clutter` 是 editorial 风格的咒语
- `no stock photography` 防止模型放图片素材

### Subject 段 — 一句话定主体

```
Subject:
A single-page architecture infographic for an open-source AI agent
framework called Unione. The page contains a header, five numbered
sections, and a footer band, in this top-to-bottom order.
```

要点:

- 明确"single-page"避免模型分页
- 明确数字 `five numbered sections` 防止模型自由发挥
- `top-to-bottom order` 锁死阅读方向

### Important details 段 — 逐区精细布局

模板结构:

```
(A) HEADER — top 12% of canvas, full width.
    Headline (centered, very large bold sans-serif, two lines):
        "Unione"
        "团队级 AI Agent · 4 层记忆 · 存算分离"
    Sub-headline directly below, smaller italic:
        "Production-grade Python AI agent..."

(B) SECTION 1 — "SYSTEM ARCHITECTURE" — top body band.
    Numbered badge "1" in navy circle on left of section title.
    Inside the band, FIVE flow-cards arranged horizontally:
        Card 1 (teal tint):  "User Channel"
                             bullets: "飞书 WebSocket / Web SPA",
                                      "OpenAI 兼容 SSE"
        Card 2 (cream):       "Agent Runner"
                             bullets: "~1100 行单循环", ...

(C) SECTION 2 — "4-TIER MEMORY" — middle band, left half, table.
    A 4-column 4-row table with navy header row.
    Headers: "Tier", "Backend", "Search", "Use".
    Rows:
        "L1 工作记忆"  | "Redis"        | "Hot index"  | "session 热数据"
        "L2 事实库"    | "SQLite + FTS5" | "jieba 分词" | "结构化事实"
        ...
```

要点:

- 每个区用 `(A) (B) (C)` 字母编号,模型会保持顺序
- 每个区第一行写位置(`top 12%` / `middle band, left half`)
- 每个区写元素类型(`Numbered badge "1"` / `flow-cards arranged horizontally` / `4-column 4-row table`)
- **每个要出现的字都用引号包起来**
- 表格用 ASCII 竖线 `|` 表达列关系,模型读得懂

### Use case 段 — 锁死 polish level

```
Use case:
A single-page editorial technical infographic poster intended to live at
the top of an open-source project README and as a hero card for blog
articles and X posts. The audience is engineering managers and senior
developers evaluating an AI agent framework. Must be legible at
thumbnail size and crisp at full resolution.
```

要点:

- 明确部署位置(`README top` / `hero card for blog / X posts`)
- 明确受众(`engineering managers and senior developers`)— 影响字体选择和密度
- `legible at thumbnail size` 提示字号要大、对比要强

### Constraints 段 — 防止 AI 自作主张

```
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
```

要点:

- 每条以 `No XX` / `Must X` / `Strong X` 这种动词开头,行为指令
- `NO substitutions / NO paraphrasing / NO translation drift` 是中文渲染的保险
- `numerical order` 防止模型把 1/3/2/4/5 乱序

---

## 常见坑

### 坑 1: free-form 长 prompt → 内容崩

把 5 段全写成一大段 paragraph。模型读不出层级,主体物 + 标题 + 配色 + 约束全混在一起。**强制分段,空行分隔。**

### 坑 2: low/medium 跑 infographic → 小字糊

`low` 出 infographic 几乎必糊小字。该跑 high 别犹豫。

### 坑 3: 没引号没角色 → 字写歪

`Top says Unione` 出来的"Unione"经常变成"Pyciaw"或者位置错乱。**引号 + role hint 是最强单点优化。**

### 坑 4: 没 negative constraint → AI 加乱字

模型训练里"text is good",不告诉它就主动加假 caption / 假 footer。**结尾的 `No additional text` 不可省。**

### 坑 5: 中文标签太长

每个中文标签控制在 ≤ 10 个字。超过会被压缩或截断。需要长描述就拆 title + bullet 两层。

### 坑 6: 模糊的位置词

`somewhere on the right` / `near the top` 经常被忽略。用 `right half` / `top 12% of canvas` / `upper-right corner` 这种**有数字或区域名的硬位置**。

### 坑 7: 配色不给 hex

`navy color and warm tones` → 模型自由发挥,经常出现紫蓝/沙黄之类奇葩组合。**主色辅色全部给 hex。**

### 坑 8: 没说"single-page"

模型有时把 infographic 拆成 multi-panel 或拼接。Subject 段必须显式说 `single-page` / `one frame, no panels`。

### 坑 9: 数字精度

模型不会算数,`2,760 tests` 你写多少就出多少。**所有数字必须 prompt 内写死**,不要让模型推理。

### 坑 10: 用了 `quality=transparent`

`gpt-image-2` 不支持 transparent 背景(只能 opaque/auto)。要透明背景请走 `gpt-image-1.5`。

---

## 迭代与编辑

第一次出图不对的常见处理:

### A. 整体方向错 → 重出

prompt 改 Scene 或 Subject 段,重新生成。便宜的做法:先 `low` 试稿确认结构,再 `high` 出终稿。

### B. 个别小毛病 → 编辑端点

`POST /v1/images/edits` 用 `gpt-image-2`(不是 `/generations`),传原图 + mask + 修改 prompt。fal.ai 文档里推荐的"two-column logic":

```
Change:
[只改 X]

Preserve:
[保持 face / layout / typography / colors 不变]
```

模型会surgical edit 不动其他区域。

### C. 文字写错了 → 多轮编辑

ChatGPT Image 2 的多轮编辑很强:

```
The date reads "14 June" but should read "June 14" - please fix
ONLY that element. Preserve everything else: layout, typography,
colors, all other text.
```

### D. 加 negative 后还是加字 → 提高强度

```
ABSOLUTELY NO additional text beyond the specified strings.
DO NOT invent captions, footnotes, source attributions, or page
numbers. Empty space must remain empty.
```

---

## Checklist: 发布前 QA

每张 infographic 发布前过一遍:

- [ ] 每个 prompt 里引号包的字串,在图上是否**一字不差**?
- [ ] 数字是否准确(没有把 `2760` 渲染成 `2,706` 或 `2706`,精度别被模型悄悄改)?
- [ ] 中文有没有乱码 / 错别字 / 笔画错乱?
- [ ] 没有多余的 caption / footnote / byline?
- [ ] 没有 placeholder lorem ipsum?
- [ ] 没有假 logo / 假水印 / 假 QR code?
- [ ] 排版层级分明(headline > section > card > body)?
- [ ] 缩略图尺寸下还能看清核心信息(headline + section names)?
- [ ] 颜色没有偏色(用了 hex 但模型搞错的情况)?
- [ ] 比例对(1024×1536 别被模型压成 1024×1024)?

任何一项不过关,要么 multi-turn edit 修,要么改 prompt 重出。

---

## 参考

- [OpenAI Cookbook: Image generation prompting guide](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/image-gen-models-prompting-guide.ipynb) — 唯一权威来源
- [OpenAI: Introducing ChatGPT Images 2.0](https://openai.com/index/introducing-chatgpt-images-2-0/) — 模型 release notes
- [OpenAI API: gpt-image-2 model card](https://developers.openai.com/api/docs/models/gpt-image-2) — API 字段表
- [fal.ai prompting guide](https://fal.ai/learn/tools/prompting-gpt-image-2) — 实战模板和 patterns
- [PixelDojo prompt playbook](https://pixeldojo.ai/guides/gpt-image-2-prompting-guide) — 12 个可复制模板
- [imastudio 35 ready-to-use prompts](https://imastudio.com/blog/gpt-image-2-prompt-guide) — 包括 infographic 子集
- [Unione 实战脚本](../../scripts/gen_infographic.py) — 本文档的工程化落地

---

最后一句:**这套方法的核心不是"AI 多聪明",是"prompt 多精确"。**模型只渲染你说的,不会替你思考。把 5 段式当工程文档写,把每个字串当 API contract 写,出来的图就稳。
