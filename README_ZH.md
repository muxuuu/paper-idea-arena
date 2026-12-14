<div align="center">

<img src="assets/logo-zh.svg" alt="Paper Idea Arena — 把你的研究想法混进 4 篇论文里盲排" width="800">

<br>

[![Quick Start](https://img.shields.io/badge/Quick_Start-2_Steps-3D5A80?style=flat-square)](#怎么装怎么用)
[![Cross-Model Jury](https://img.shields.io/badge/Blind_Jury-跨模型三盲审-2A9D8F?style=flat-square)](#跨模型盲审与多-agent-分工)
[![Any Agent](https://img.shields.io/badge/Agents-Codex_%7C_Claude_Code_%7C_Antigravity_%7C_Cursor-6D597A?style=flat-square)](#怎么装怎么用)
[![Python Stdlib](https://img.shields.io/badge/Python-3.8%2B_%C2%B7_Stdlib_Only-2F7D57?style=flat-square&logo=python&logoColor=white)](#说明与自检)
[![Cross-Disciplinary](https://img.shields.io/badge/Fields-计算机_%7C_生医_%7C_社科_%7C_理论通用-E07A5F?style=flat-square)](#为什么要这么评)

<p>
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

</div>

直接问单个 AI 自己的研究想法好不好，它要么客套乱夸，要么过度防御挑死理。**Paper Idea Arena** 把你的想法和 **4 篇经官方核验的同类已发表论文**做成 5 张匿名卡，交给 **3 位互不相通的评委（优先调度 3 个不同模型家族，如 GPT / Claude / Gemini）**洗牌盲排，直接看它排第几、差在哪、下一步先验证什么。

<p align="center">
  <img src="assets/hero-pipeline-zh.svg" alt="Paper Idea Arena 多 Agent 盲评工作流程" width="920">
</p>

## 为什么要这么评

<p align="center">
  <img src="assets/why-arena-zh.svg" alt="直接问单个 AI 打分与 Paper Idea Arena 五卡盲评对比" width="920">
</p>

- **跨学科通用 + 官方真伪核验**：不局限于计算机/AI，同时适配定量实证、质性研究和理论证明的会议与期刊。配套零依赖脚本 `scripts/verify_refs.py` 分别核查链接可达性、出版类型、刊会/年份一致性与撤稿记录（覆盖 OpenReview、Crossref、OpenAlex 与出版商元数据），拦掉 404、纯预印本、数据集、Workshop 冒充主会和撤稿论文，遇反爬页则标 `MANUAL_CHECK` 交人工核对。
- **防泄题 + 原料同构去偏**：5 份脱敏原料统一中性头与结构密度，强制回查对手 PDF 图表与附录（杜绝纯文本抽字丢图导致“原文未附”误杀对手），在 `limits` 首槽强制显式披露相对最强传统/简单基线的落败或持平项，搭配严格档独立盲红队对称核查与 `max <= 1.15x min` 紧凑齐平上限；采用经对照消融验证的防误读篇幅（立意 ~280–350 字、证据 ~500–620 字），避免过短电报体引起评委数字误读。

## 什么时候用

<p align="center">
  <img src="assets/two-stages-zh.svg" alt="立项前与出结果后两个使用阶段以及多方案对比" width="920">
</p>

- **立项前（`idea` 模式）**：还没跑实验时只比想法本身，先判断值不值得花几个月投入。
- **出结果后（`results` 模式）**：必须等全部 3 位评委锁定纯想法排名后，再统一解锁数据/证据卡重排（同时支持原会话续聊与去除第一阶段识别记录的跨模型无状态接力），一眼分清是想法够硬还是数据拖了后腿。
- **多方案对比（2 个及以上）**：手里有多个候选路线时，可以放进同一组 4 篇真论文和相同评审条件下分别盲排（`jury.py shared-check` 自动核验），跨子方向也可分场独立对标并明示不可直接跨组比名次。

## 跨模型盲审与多 Agent 分工

默认走**严谨档（`1+10`）**，当宿主并发受限、一次筛 3 个以上想法或追求快速评估时，可切到**轻量档（`1+5`）**——无论哪一档，**盲编辑**和**三位盲审评委**都强制严格隔离、绝不放入共享留言板：

| 分工 | 严谨 / 轻量 | 建议模型档位 | 干什么与隔离要求 |
|---|---:|---|---|
| **总管** | 1 / 1 | 主力模型 | 收束未定型方案、核验 4 篇官方发表页、保管映射关系并写报告 |
| **找论文** | 1 / 1 | 低成本快模型 | 只用公开问题特征搜同类真论文，不评优劣、不接触未公开方案 |
| **写卡片** | 5 / 0 | 低成本快模型（并行） | 每人只看 1 篇脱敏材料，无工具、无记忆、不入共享板（轻量档由总管抽初稿） |
| **匿名编辑** | 1 / 1 | 主力模型（**强制隔离**） | 只看打乱后的草稿，拉齐语气、7 槽证据结构与篇幅（`<= 1.15x`）、去指纹，不评优劣 |
| **盲红队门禁** | 1 / 0 | 主力模型（严谨档） | 仅看匿名编辑后的 `D1..D5`，核查短板对称暴露、去光环与图呈/未报告区分，不排优劣 |
| **盲审评委** | 3 / 3 | **优先 3 个不同模型家族** | 独立空目录、零记忆、绝不入共享板，每轮拿不同顺序的 `A–E` 盲包投票并如实披露隔离级别 |

### 怎么做到“三个不同模型”盲审（且零配置门槛）

1. **内置零依赖多 CLI 桥接（`scripts/judge_bridge.py`）**：自动检测本机已装的 `codex`、`claude`、`gemini`、`agy` 等 CLI，在独立空目录（清理 `PWD`/`OLDPWD`）中按各 CLI 真实支持的能力并发盲审（`claude --tools ""` 硬禁工具、`codex --sandbox read-only` 只读沙箱、`gemini --approval-mode plan` / `agy --sandbox` 提示词+空目录隔离），也支持自定义命令钩子（`cmd@<家族>/<模型>:<命令>`）接入 Ollama、中转脚本或个人远程调度器，并在计票中如实标出每位评委的 `isolation` 边界。
2. **单软件平滑降级 + 透明标注**：如果电脑上只有 1 个 Agent 软件，会自动退回当前主力模型隔离跑 3 轮换序，或用 `jury.py prompt` 导出 3 份独立盲包提示词供你手动贴给不同 AI 回填计票（无子代理宿主也可先将打乱草稿导出到独立窗口完成盲编辑）。报告首行明确标出「跨模型三家族」还是「单模型三轮」、真实隔离级别、Kendall's W 一致率以及单轮/跨轮识别排除风险提示。

## 跑完会拿到什么

报告把排名、评委模型构成、逐篇胜负、证据变化和下一步验证动作放在一起（由上方流程图中的 6 张模拟选票直接计算生成）：

```text
综合排名（加数据）：本组第 2 / 5 · 三轮 [3, 2, 2] · 平均 2.33 · 评委：跨模型三家族 (OpenAI / Anthropic / Google) · 严谨档
只看想法          ：并列第 2 / 5 · 三轮 [1, 2, 4] · 平均 2.33 · 分歧 3 -> 1 · 一致率 Kendall's W: 0.644

逐篇胜负：对 论文#5 (1胜2负) · 对 论文#1 (2胜1负) · 对 论文#4 (2胜1负) · 对 论文#2 (3胜0负)
数据变化：加上实验后三轮分歧从 3 降到 1；评委 1 (OpenAI) 因缺少关键消融把你降到了第 3
最狠反对：核心假设只在干净数据上成立，换到高噪场景下收益可能消失
下一步验证：先在高噪子集跑 1 组最小对照；如果比基线提升不到 1%，说明核心假设站不住
```

## 怎么装、怎么用

本仓库是标准的 [Agent Skills](https://agentskills.io/specification) 目录，兼容 **Codex、Claude Code、Antigravity、Cursor** 等所有支持该规范的工具。

**一行命令安装（推荐，支持 [skills.sh](https://skills.sh/) 生态）：**

```bash
npx skills add muxuuu/paper-idea-arena
```

**或手动克隆到对应宿主的 skills 目录：**

```bash
# Codex CLI（或放项目内 .agents/skills/）
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.agents/skills/paper-idea-arena

# Claude Code（或放项目内 .claude/skills/）
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.claude/skills/paper-idea-arena

# Antigravity（App 与 CLI 通用；CLI 亦兼容 ~/.gemini/skills/）
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.gemini/config/skills/paper-idea-arena
```

装好后开一个新会话，直接把想法、目标会议/期刊和已有材料发给 Agent（Skill 内核为英文，运行时会自动跟随你的对话语言生成卡片和报告）：

```text
用 paper-idea-arena 盲评我的想法：长文本推理中按注意力头动态分配 KV 缓存。
目标 ICLR 及同档主会，还没跑实验，只看想法本身；如果本机有多个模型 CLI 请优先跨模型盲审。
```

```text
用 paper-idea-arena 对比我手头的两个方案（方案 A：……；方案 B：……），目标 NeurIPS 及同档主会。
找 4 篇共同可比论文分别盲排；我附上了初步数据，请先锁想法再加数据重排。
```

## 说明与自检

- **零第三方依赖（Python 3.8+ 标准库）**：`scripts/jury.py` 100% 离线（洗牌、防泄/防草稿词校验、盲包提示词渲染、锁票、计票、Kendall's W、多方案同参照校验）；可选脚本 `scripts/judge_bridge.py`（多 CLI/自定义命令桥接）与 `scripts/verify_refs.py`（OpenReview / Crossref / OpenAlex / 网页元数据真伪核验）同样不依赖任何第三方包。
- **隐私与边界**：找论文只用公开主题词，评委在独立空目录里只看脱敏单轮盲包。请把 `work/paper-idea-arena/` 加入你的项目 `.gitignore`，勿公开或提交运行目录、`private.json` 或未公开稿件。排名只反映当前 5 张卡里的相对位置，不能用来估算中稿率，也不替代查重、实验复核或正式同行评审。
- **文档与离线自检**：完整规则见 [SKILL.md](SKILL.md) 、 [派发模板](references/dispatch.md) 、 [学科口径](references/fields.md) 、 [数据契约与命令](references/run.md) 。本地离线跑全量单元测试（不联网、不调模型 API）：

```bash
python3 -B -m unittest discover -s scripts
```

## License

MIT
