# 文件契约与命令

需要 Python 3.8+，仅标准库。在本次工作目录执行，J 指向技能目录下的 scripts/jury.py。主控准备 UTF-8 的 deck.json，禁止发给评委。

- 顶层 `{"mode":"idea","venue_type":"conference","venues":["目标刊会","同档刊会"],"cards":[...]}`。venue_type 取 conference（默认，主会）或 journal（期刊）。venues 仅写同一组内确认可用的刊会。cards 恰好 1 个 candidate 和 4 个 reference，顺序任意。
- 每项必填 role、title（内部唯一题名）、aliases（身份标识字符串数组，可空，包括方法品牌、项目代号等）、source（私有原文与分字段定位字符串，有证据时加对应定位）、text。禁用词不要包含通用技术词。
- reference 另填 venue、year（整数）、proof（唯一的官方单篇页面 URL）、match（为何可比及差异）。会议组逐篇核验后填 `"verified_main":true`，期刊组逐篇核验后填 `"verified_published":true`。两种标记互斥。脚本只检查结构，不联网证实出版状态或语义。
- text 为五个单行字符串 problem、gap、insight、mechanism、why。results 模式另加 setup、results、limits 三个单行字符串。具体内容按派发模板。以下仅演示单条结构，链接为占位示例，不可当论文使用。

```json
{
  "role":"reference", "title":"示例私有题名", "aliases":["ExampleModel"],
  "venue":"示例会议", "year":2025, "verified_main":true,
  "proof":"https://example.org/papers/1", "source":"原文第 1 节动机，第 3 节公式 2",
  "match":"同为缺测下的在线预测，观测频率不同",
  "text":{
    "problem":"跨站点预测依赖传感器的非均匀观测序列。",
    "gap":"不同轮询周期让到达频率混入站点信息。",
    "insight":"将固定采样节律与异常触发的额外观测分离。",
    "mechanism":"按通道拟合周期强度，用剩余强度更新状态。",
    "why":"若轮询规律可估计，残差能保留异常突发信号。"
  }
}
```

```bash
python3 "$J" prepare run deck.json
# 每轮 n 为 1、2、3，先发 run/1-idea.json 的内容，保存原评委 JSON 回复
python3 "$J" vote run 1 reply-1-idea.json
# 仅 results 模式，成功后再发 run/1-results.json 内容给同一评委
python3 "$J" vote run 1 reply-1-results.json
# 其余两轮同理。所有票到齐后执行
python3 "$J" report run > tally.json
```

run 必须为新目录。只把单个包的 JSON 内文和对应模板传入无工具会话，不能给目录权限。private.json、原票、来源和 tally.json 只供主控。票据将回复绑定到轮次和阶段，写入后脚本拒绝覆盖。主控仍须记录真实会话，检查评语与标签一致。文件保存在本地，脚本不提供加密、访问隔离或评委身份认证。

report 输出每阶段 ranking 和 recognition。place 是总名次，ranks 是三轮名次，spread 是最大与最小名次差。每个参照的 candidate_wins 是候选排在它之前的轮数。reasons 和 recognition 里出现的字母仅适用于该轮，引用时按每行 labels 查看这篇工作在各轮对应的字母。
