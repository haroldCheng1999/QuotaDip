# QuotaDip

[English](README.md) · **简体中文** · [验证方法](TESTING.md) · [MIT](LICENSE)

QuotaDip 帮你在长时间暂停后接着做 Codex 任务。你可以查看缓存命中情况、保存交接文件，或在大段历史发给模型之前自动暂停本次提交。

**v0.7.1 Beta** · 已在 macOS 测试 · Python 3.9+ · 无第三方 Python 依赖

## 如何选对任务

在 Smart 或 Pro 模式下，在同目录新对话发送「继续上次的工作」。如果最新会话很短，即使只有一个候选，也可能需要确认。看准时间和编号，在 10 分钟内回复「选 1」或「选 2」。选择前，候选正文不会随这次请求发给模型。要核对摘录和恢复码，请在本机终端的 QuotaDip 目录运行 `python3 quotadip.py preview --cwd "/项目目录"`。

开始独立工作时以「新任务」开头，只做一轮也能保留为正式任务。旧恢复码不会自动跳到其他分支。如果有后续进度，请打开续接后的对话或重新选择。可用 `python3 quotadip.py pauses --cwd "/项目目录"` 单独检查该项目。

## 结果

在 v0.7.0 的一次 Swarm 冷缓存实测中，任务暂停近 18 小时后，QuotaDip v0.7.0 Pro 在新对话中恢复了全部 6 份智能体报告。与直接继续原线程相比，本次结果如下。

- **首轮输入减少 78.2%**（62,816 → 13,688 个 Token）
- **累计输入减少 66.8%**（442,479 → 146,821 个 Token）
- **未缓存输入减少 52.6%**（86,646 → 41,094 个 Token）
- **本次交付质量无下降。** 两组均通过全部 896 条测试用例。

累计数据包含恢复阶段的主线程和 3 个子智能体。套餐额度的实际消耗还受其他因素影响，缓存仍热时直接续聊可能更省。[查看测试方法和三组数据](TESTING.md#cold-cache-results)。

## 快速上手

点击 **Code → Download ZIP** 下载并解压。先检查脚本，确保已安装可用的 Codex CLI。安装器也会查找 macOS 桌面应用常见路径下的内置 CLI。

双击 **安装 QuotaDip.command**，或在解压目录打开终端运行以下命令。

```sh
python3 quotadip.py
```

全新安装默认使用 **Core**。它提供两个技能，无需设置 Hooks。在项目里新开一个 Codex 对话即可使用。若找不到技能，重启一次 Codex。

| 想做什么 | 直接对 Codex 说 |
|---|---|
| 排查额度骤降 | 用 QuotaDip 分析最近 7 天的用量。 |
| 暂停工作 | 用 QuotaDip 保存交接文件，写清关键决策、相关文件和下一步。 |
| 恢复工作 | 用 QuotaDip 从这个项目的交接文件继续。 |

也可以用 `$quotadip:qd-audit` 或 `$quotadip:qd-handoff` 指定技能。只想离线看报告时，双击 **管理 QuotaDip.command** 选 **1**，或运行 `python3 quotadip.py report --days 7` 查看 HTML 路径。离线报告不会调用模型。如果报告为空，请先完成一轮有用量记录的 Codex 对话。

## 按需开启自动保护

保留解压目录，便于管理和升级。**Smart 和 Pro 是 QuotaDip 的可选模式。**

| 模式 | 管理菜单 | 终端命令 | 功能 |
|---|---:|---|---|
| Core | 4 | `python3 quotadip.py off` | 关闭自动保护，保留手动工具。 |
| Smart | 2 | `python3 quotadip.py protect` | 提交前检查风险，回复结束后保存摘录。 |
| Pro | 3 | `python3 quotadip.py pro` | 增加工具调用后采样、压缩前备份和子任务成果保存。 |

先查看[事件定义](autopilot/hooks.json)和[处理脚本](autopilot/guard.py)。启用后重启 Codex，在 **设置 → Hooks** 或 `/hooks` 中审核命令。Smart 使用 `UserPromptSubmit` 和 `Stop`，Pro 增加 `PostToolUse`、`PreCompact` 和 `SubagentStop`。在项目中正常完成一轮对话后，用管理菜单 **5** 或 `python3 quotadip.py doctor` 检查是否生效。升级会保留现有模式，可能需要重新审核。

## 遇到暂停时怎么办

默认规则为间隔至少 **60 分钟**，且上次输入达到 **50,000 token**。Pro 还会计入本地能核实归属的已完成子任务的最近输入。该估算可能重复计算共享的上下文。

1. **希望精简历史**，在同一项目目录新开对话，复制提示里的恢复口令，例如 `继续上次的工作 #a1b2c3d4e5f6`。需要补充的要求可以跟在口令后面。被暂停的文字不会自动转发。
2. **没看到提示**，打开管理菜单选 **7** 或运行 `python3 quotadip.py pauses`。口令只对应当时那份摘录。也可在新对话发送「继续上次的工作」。如有多个候选，请在 10 分钟内回复「选 1」「选 2」或「选 3」。
3. **需要完整历史**，在原对话以「原线程继续，」开头重新发送本次要求。这次提交会直接放行，仍可能消耗较多额度。

没有可用摘录时，请使用手动交接文件或选择原线程继续。若只需要提醒，可在已有的 QuotaDip 配置文件中设置 `"pause": 0`。

## 在 Pro 模式续接 Swarm 任务

照常在同目录新对话说「继续上次的工作」。同一任务中，每个智能体按 ID 留存最近一次有效回复。只修订一项时，其余成果继续保留。不同 ID 的智能体即使分工相同也会分开记录。换项目或话题时请新开对话，或以「新任务」开头。

恢复时只带入有长度限制的摘要。若有缩短或未附带的报告，提示条会给出数量。需要核对时可在 QuotaDip 目录执行下列命令。

```sh
python3 quotadip.py roles --cwd "/项目目录"
python3 quotadip.py roles --cwd "/项目目录" --ticket 恢复码 --role 角色ID
```

有多个候选时先选当前的 12 位恢复码。任务更新后请重新列出。每个智能体的本地摘录最多 4,096 字符。重要结论建议单独写成「决策」「约束」「下一步」等带冒号的行，并另存手动交接。恢复后仍需核对文件和测试。插件无法恢复运行中的智能体、未保存的改动或没有上报的成果。

## 隐私与限制

- 配置、报告和自动摘录保存在 `$CODEX_HOME/quotadip`，默认通常是 `~/.codex/quotadip`。自动摘录以**明文**保存，脱敏可能有遗漏。恢复时选中的摘录会随请求发送给模型。
- 手动交接文件默认保存在项目的 `work/quotadip/`。处理敏感内容前请检查共享目录和版本控制设置。运行 `python3 quotadip.py exclude --cwd "/path/to/project"` 可排除该项目的自动处理。
- 缺少日志、钩子未启用、任务异常中断都可能导致遗漏。已发出的请求及运行中的子任务无法保证被拦截。批处理应检查是否有实际输出，暂停时 CLI 也可能返回成功状态。
- QuotaDip 无法预测缓存失效时间或精确计费。输入缩短比例不能直接换算成额度节省比例。[查看验证方法](TESTING.md)。
- Linux 桌面端尚未实机验证。Windows 目前仅建议使用[独立分析脚本](plugins/quotadip/skills/qd-audit/scripts/audit.py)。

## 管理和卸载

| 命令 | 用途 |
|---|---|
| `python3 quotadip.py status` | 查看当前模式和活动。 |
| `python3 quotadip.py preview --cwd "/path/to/project"` | 在本机预览候选摘录。 |
| `python3 quotadip.py include --cwd "/path/to/project"` | 解除项目排除。 |
| `python3 quotadip.py purge --older-than 30 --cwd "/path/to/project"` | 预览旧会话目录。确认需要删除时才加 `--yes`。 |
| `python3 quotadip.py remove` | 卸载插件并清理已核实的程序副本，保留本地数据和回滚备份。 |

默认 7 天是恢复候选的筛选范围，自动清理默认关闭。详见[本地数据说明](docs/DATA.zh-CN.md)。

QuotaDip 是独立社区项目，采用 [MIT 许可证](LICENSE)。
