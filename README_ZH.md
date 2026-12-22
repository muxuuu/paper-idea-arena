<div align="center">

<img src="assets/logo-zh.svg" alt="Paper Idea Arena — 把你的研究想法混进 4 篇论文里盲排" width="800">

<br>

[![Quick Start](https://img.shields.io/badge/Quick_Start-2_Steps-3D5A80?style=flat-square)](#怎么装怎么用)
[![Cross-Model Jury](https://img.shields.io/badge/Blind_Jury-跨模型三盲审-2A9D8F?style=flat-square)](#封闭式多-agent-架构)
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
- **防泄题 + 原文直读 + 可比性熔断**：阶段 1 由独立读纸 Agent 在锁定的单文件空房间里直读原始论文（机械剥离页眉/URL/刊会/结果，杜绝总管代写对手摘要造成的偏心）；阶段 2 由隔离平衡编辑兼可比性门禁在零工具环境中查验硬约束冲突（草人对手）、未定稿摇摆词（`TBD` / `either X or Y`）与踩踏话术，一旦不兼容直接 0 评委调用熔断；通过后压齐篇幅（`max <= 1.15x min`），证据字段严格锁定数字与正负号，重试报错自动脱敏。

## 什么时候用

<p align="center">
  <img src="assets/two-stages-zh.svg" alt="立项前与出结果后两个使用阶段以及多方案对比" width="920">
</p>

- **立项前（`idea` 模式）**：还没跑实验时只比想法本身，先判断值不值得花几个月投入。
- **出结果后（`results` 模式）**：必须等全部 3 位评委锁定纯想法排名后，再统一解锁数据/证据卡重排（同时支持原会话续聊与去除第一阶段识别记录的跨模型无状态接力），一眼分清是想法够硬还是数据拖了后腿。
- **多方案对比（2 个及以上）**：手里有多个候选路线时，可以放进同一组 4 篇真论文和相同评审条件下分别盲排（`jury.py shared-check` 自动核验），跨子方向也可分场独立对标并明示不可直接跨组比名次。

## 封闭式多 Agent 架构

不再经总管手工搬运中间草稿与选票，只需把一份精简 `spec.json` 交给 **`scripts/arena.py run`**，脚本会自动检测本机已装的 Agent CLI（`claude`、`codex`、`gemini`、`agy`）——也支持你自己指定模型或自定义命令——在隔离沙箱内跑完 3 个阶段并支持 `--resume` 断点续跑：

| 阶段 | 模型怎么选 | 沙箱边界 | 职责 |
|---|---|---|---|
| **1. 原文读纸** | 5× 自动检测 CLI 或 `--reader` *（最多 3 并发）* | `agy`：每份材料 1 个锁定单文件房间（仅允许 `read_file(<room>/*)` + `stream-json` 路径审计）；其余 CLI：机械剥离后的正文直接内联进零工具提示词 | 直读原始论文（`.md`/`.txt`；直读 `.pdf` 需 `agy`），杜绝总管代写对手摘要 |
| **2. 平衡编辑与可比性门禁** | 1× 自动检测 CLI 或 `--equalizer` | 空目录、零工具（`codex`/`agy` 事件流审计、`claude --tools ""`、`gemini` plan 模式、`cmd` 自定义边界） | 接收随机乱序的 `C1..C5`；发现草人对手/摇摆词/踩踏措辞立即熔断（0 评委消耗）；通过后齐平篇幅（`<= 1.15x`）、锁数字并去指纹 |
| **3. 3 位盲审评委** | 自动优选不同家族或 `--judges` *（如 `codex,claude,gemini` 或 `cmd@家族/模型:...`）* | 空目录、零工具（计票中如实标注各 CLI 真实隔离级别） | 3 轮错位洗牌（`A–E`），严格复用 [fields.md](references/fields.md) 四选一口径；`results` 模式先锁全部 3 张纯想法票再解锁无状态证据包 |

### 不写死模型：自动检测 + 自选入口

1. **零写死模型（`scripts/arena.py`）**：脚本不绑定任何固定模型 ID。先运行 `python3 scripts/arena.py detect` 查看本机已装 CLI（`claude`、`codex`、`gemini`、`agy`）和推荐组合；也可以通过命令行参数或 `spec.json` 里的 `"agents"` 字段指定你自己的模型与工具（含 Ollama / 中转脚本等自定义命令 `cmd@<家族>/<模型>:<命令>`）：
   ```bash
   python3 scripts/arena.py detect
   python3 scripts/arena.py run spec.json -o work/paper-idea-arena/demo \
     --reader claude --equalizer codex --judges "codex,claude,cmd@xai/grok:my-grok-wrapper"
   ```
   直读 `.pdf` 需要 `agy` 单文件房间；其余 CLI 读取已机械剥离并内联的 `.md`/`.txt`（可用 `pdftotext` 预处理）。全部阶段均在独立空临时目录（清理 `PWD`/`OLDPWD`）执行，内置 `--verify-refs`、`--locked-story`、`--resume` 及 `results` 模式 `candidate_audit` 日志 `VERDICT: PASS` 前置核验。
2. **离线/手动兜底（`scripts/jury.py`）**：如果电脑上没装上述 CLI，可用 100% 离线的 `jury.py`（`prepare`、`prompt`、`vote`、`report`、`shared-check`）导出独立盲包提示词并手动回填计票。报告首行如实标注评委多样性（`full-cross-model` / `partial-cross-model` / `single-model` / `undisclosed`）、各评委真实隔离级别、Kendall's W 一致率及识别风险提示。

## 跑完会拿到什么

报告把排名、评委模型构成、逐篇胜负、证据变化和下一步验证动作放在一起（由上方流程图中的 6 张模拟选票直接计算生成）：

```text
综合排名（加数据）：本组第 2 / 5 · 三轮 [3, 2, 2] · 平均 2.33 · 评委：跨模型三家族 (OpenAI / Anthropic / Google) · 封闭档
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

- **零第三方依赖（Python 3.8+ 标准库）**：`scripts/arena.py` 通过本地 Agent CLI 运行带事件流审计与 `--resume` 的封闭 3 阶段流水线；`scripts/jury.py` 100% 离线（原子一次性写入锁票、洗牌、`fields.md` 严口径校验、防泄/防草稿词/审计日志校验、盲包提示词渲染、计票、Kendall's W、多方案同参照校验）；`scripts/verify_refs.py` 负责 OpenReview / Crossref / OpenAlex / 网页元数据真伪核验，同样零外部依赖。
- **隐私与边界**：找论文只用公开主题词，评委在独立空目录里只看脱敏单轮盲包。请把 `work/paper-idea-arena/` 加入你的项目 `.gitignore`，勿公开或提交运行目录、`private.json` 或未公开稿件。排名只反映当前 5 张卡里的相对位置，不能用来估算中稿率，也不替代查重、实验复核或正式同行评审。
- **文档与离线自检**：完整规则与 `spec.json` 契约见 [SKILL.md](SKILL.md) ，学科口径见 [references/fields.md](references/fields.md) 。本地离线跑全量单元测试（不联网、不调模型 API）：

```bash
python3 -B -m unittest discover -s scripts
```

## License

MIT
