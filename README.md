<div align="center">

<img src="assets/logo-zh.svg" alt="Paper Idea Arena — 把你的研究想法混进 4 篇论文里盲排" width="800">

<br>

[![Quick Start](https://img.shields.io/badge/Quick_Start-2_Steps-3D5A80?style=flat-square)](#怎么装怎么用)
[![Multi-Agent](https://img.shields.io/badge/Multi--Agent-1%2B10_Workflow-2A9D8F?style=flat-square)](#多-agent-怎么分工)
[![Any Agent](https://img.shields.io/badge/Agents-Codex_%7C_Claude_Code_%7C_Antigravity_%7C_Any-6D597A?style=flat-square)](#怎么装怎么用)
[![Python Stdlib](https://img.shields.io/badge/Python-3.8%2B_%C2%B7_Stdlib_Only-2F7D57?style=flat-square&logo=python&logoColor=white)](#说明与自检)
[![Experimental](https://img.shields.io/badge/Status-Experimental-E07A5F?style=flat-square)](#说明与自检)

<p>
  <strong>简体中文</strong> · <a href="README_EN.md">English</a>
</p>

</div>

直接问 AI 自己的研究想法好不好，它要么客套乱夸，要么过度防御挑死理。**Paper Idea Arena** 把你的想法和 **4 篇同领域已发表的真实论文**做成 5 张匿名卡，交给 **3 位互不相通的评委**洗牌盲排，直接看它排第几、差在哪、下一步先验证什么。

<p align="center">
  <img src="assets/hero-pipeline-zh.svg" alt="Paper Idea Arena 多 Agent 盲评工作流程" width="920">
</p>

## 为什么要这么评

<p align="center">
  <img src="assets/why-arena-zh.svg" alt="直接问单个 AI 打分与 Paper Idea Arena 五卡盲评对比" width="920">
</p>

用来对比的 4 篇论文必须逐篇核对官网、确认正式发表（不要预印本和拒稿）；5 张卡按同一格式写，擦掉模型名和刊会名，字数差卡在 `1.2` 倍以内，尽量把文风干扰压到最低。

## 什么时候用

<p align="center">
  <img src="assets/two-stages-zh.svg" alt="立项前与出结果后两个使用阶段以及双候选对比" width="920">
</p>

还没跑实验时只比想法本身，先判断值不值得花几个月去做；等跑出结果或拿到分析数据后，每轮会先锁定纯想法排名再解锁数据重排，一眼分清是想法够硬还是数据拖了后腿。手里有两个方案拿不定时，也可以放进同一组 4 篇真论文里分别盲排。

## 多 Agent 怎么分工

一次盲评由 **1 个总管带 10 个 AI 帮手**分工完成——检索和写初稿交给轻量模型省成本，最吃判断力的匿名把关与盲审交给主力模型，并且按环节隔离记忆：

| 分工 | 数量 | 建议模型档位 | 干什么 |
|---|---:|---|---|
| **总管** | 1 | 主力（如 `Astra` / `Opus` / `Neon`） | 核对 4 篇论文的官方发表页、保管对应关系、检查匿名卡并写最终报告 |
| **找论文** | 1 | 轻量（如 `Hydrogen` / `Sol` / `Sonnet`） | 按研究问题和核心方法搜同类论文，只找最接近的 4 篇，不评谁更好 |
| **写卡片** | 5 | 轻量并行（如 `Hydrogen` / `Sol` / `Sonnet`） | 每人只看 1 篇隐去出处的材料，各写各的，不能搜网也没有聊天记忆 |
| **匿名编辑** | 1 | 主力（如 `Astra` / `Opus` / `Neon`） | 把 5 张草稿的语气和字数拉齐、擦掉能暴露身份的词，不评价优劣 |
| **盲审评委** | 3 | 主力并行（如 `Astra` / `Opus` / `Neon`） | 不带记忆、不能搜网、互不相通；每轮拿到不同顺序的 `A–E` 匿名卡投票 |

洗牌、防泄题检查和算分都由本地 Python 脚本离线完成，不靠 AI 拍脑袋；如果手里有两个方案想二选一，会复用同一组 4 篇论文各派 3 位评委分别盲排。如果当前工具不支持切换模型档位，就统一用当前模型并在报告里说明；不支持同时开多个独立评委会话时，总管只会生成 3 份盲评卡片停下，你可以自己贴进 3 个新窗口评完再算分。

## 跑完会拿到什么

报告把排名、逐篇胜负、分歧和下一步动作放在一起（下面为模拟选票生成的结构示例）：

```text
综合排名（加数据）：本组第 2 / 5 · 三轮 [3, 2, 2] · 平均 2.33（只看想法：[1, 2, 4]，并列第 2）

逐篇胜负：对 论文#2 (0胜3负) · 对 论文#1 (2胜1负) · 对 论文#4 (3胜0负) · 对 论文#3 (3胜0负)
数据变化：加上实验后三轮分歧从 3 降到 1；评委 1 因缺少关键消融把你降到了第 3
最狠反对：核心假设只在干净数据上成立，换到高噪场景下收益可能消失
下一步验证：先在高噪子集跑 1 组最小对照；如果比基线提升不到 1%，说明核心假设站不住
```

## 怎么装、怎么用

本仓库就是一个标准的 [Agent Skills](https://agentskills.io/specification) 目录，兼容 **Codex、Claude Code、Antigravity、Cursor** 等所有支持该规范的工具。把包含 `SKILL.md` 的文件夹命名为 `paper-idea-arena`（下载 ZIP 时去掉分支后缀），复制到对应目录即可：

```bash
# Codex CLI（或放项目内 .agents/skills/）
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.agents/skills/paper-idea-arena

# Claude Code（或放项目内 .claude/skills/）
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.claude/skills/paper-idea-arena

# Antigravity
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.gemini/skills/paper-idea-arena
```

装好后开一个新会话，直接把想法、目标会议/期刊和已有材料发给 Agent：

```text
用 paper-idea-arena 盲评我的想法：长文本推理中按注意力头动态分配 KV 缓存。
目标 ICLR 及同档主会，还没跑实验，只看想法本身。
```

```text
用 paper-idea-arena 对比我手头的两个方案（方案 A：……；方案 B：……），目标 NeurIPS 及同档主会。
找 4 篇共同可比论文分别盲排；如果我附上了初步数据，请先排想法再加数据重排。
```

## 说明与自检

- **实验版与边界**：洗牌、防泄题检查和算分已通过离线测试，真实跨学科评审效果尚未系统验证。排名只反映当前 5 张卡里的相对位置，不能用来估算中稿率；同一个模型评三轮仍可能有共同盲区，或偶发认出经典论文（报告里会标出来）。
- **隐私提醒**：找论文只用公开主题词，评委只看隐去身份的单轮卡片。请勿公开或提交运行目录、私有稿件、原始访谈或对应关系文件。
- **文档与离线自检**：完整规则见 [SKILL.md](SKILL.md) 、 [派发模板](references/dispatch.md) 、 [学科口径](references/fields.md) 、 [文件格式](references/run.md) 。本地离线跑单元测试（不联网、不调 API）：

```bash
python3 -B -m unittest discover -s scripts
```

## License

MIT
