# QuotaDip 本地数据文件说明（v0.7.1）

本文档描述 QuotaDip 在本地保存的配置文件、状态文件与快照格式、写入时机、保留规则及可调阈值。

## 根目录与通用约定

- **存储位置**：`$CODEX_HOME/quotadip`，未设置 `CODEX_HOME` 时默认为 `~/.codex/quotadip`。
- **目录权限**：新建目录使用 `0o700`。
- **原子写入**：同一会话使用目录锁串行化读改写。JSON 文件通过同目录 `NamedTemporaryFile` 写入后调用 `os.replace` 替换，降低并发写损坏风险。
- **不写入的目录**：工作目录解析后若等于用户主目录（`Path.home()`）或文件系统根目录（`/`），钩子直接返回空结果，不写入 `projects/`。
- **哈希命名**：`<cwd哈希>`、`<会话哈希>`、`<agent哈希>` 均为 `sha256(value).hexdigest()[:24]`。
- **隐私提示**：摘录文件以本地明文存储；`basic` 模式不保存自动摘录。跨会话恢复时摘录会作为不可信上下文（`additionalContext`）随请求发送给当前模型。

## 文件清单

### 1. `settings.json`

路径：`$CODEX_HOME/quotadip/settings.json`

写入时机：运行 `quotadip.py install`、`quotadip.py mode --mode <MODE>` 时写入，或由用户手动编辑。全新安装默认 basic。通过管理脚本安装后有 configured 标记；配置丢失、不可解析或无有效模式时暂停自动存档与恢复。

可调阈值字段：

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---:|---|
| `mode` | `string` | `"basic"` | 运行模式：`basic`（仅手动工具）、`smart`（预警与主回复摘录）、`pro`（另存子智能体摘录） |
| `gap` | `number` | `60` | 长间隔预警阈值（分钟），需同时满足 `input >= large` |
| `large` | `int` | `50000` | 大输入阈值（token），用于长间隔与低缓存命中预警 |
| `warn` | `number` | `20` | 额度窗口剩余百分比预警阈值（`<= warn` 时提醒） |
| `days` | `number` | `7` | 自动恢复候选快照的有效期（天）；**不影响磁盘文件保留** |
| `min_turns` | `int` | `2` | **v0.3 新增**：正式任务判定阈值之一，累计用户回合数 `>= min_turns` 视为候选 |
| `min_input` | `int` | `50000` | **v0.3 新增**：正式任务判定阈值之一（与 `large` 一致），最大单次输入 token 数 `>= min_input` 视为候选 |

保留规则：执行 `quotadip.py remove` 后**保留**。

### 2. `ready.json`

路径：`$CODEX_HOME/quotadip/ready.json`

字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `at` | `float` | 首次启用自动摘录提示的时间戳（Unix 秒） |

写入时机：`smart` 或 `pro` 模式下，首次触发 `UserPromptSubmit` 且该文件不存在时写入一次，用于控制首次启用提示条只出现一次。

保留规则：卸载后保留，删除后会在下次 `UserPromptSubmit` 重新提示一次。

### 3. `projects/<cwd哈希>/<会话哈希>/metrics.json`

记录单个会话的采样状态、预警去重状态、任务规模计数与歧义选择状态。

字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `checked` | `float` | 最近一次钩子（`UserPromptSubmit` / `PostToolUse` / `Stop` / `PreCompact`）处理时间 |
| `tool_check` | `float` | 最近一次 `PostToolUse` 实际采样时间（20 秒限频） |
| `started` | `float` | 最近一次 `UserPromptSubmit` 时间，用于 `Stop` 记录本轮起点 `start` 及区分首条消息 |
| `turns` | `int` | **v0.3 新增**：本会话累计 `UserPromptSubmit` 次数 |
| `max_input` | `int` | **v0.3 新增**：本会话采样到的最大 `input_tokens` |
| `latest` | `object` | 最近一次成功解析的 `token_count` 记录（详见下表） |
| `seen` | `object` | `{告警键: 时间戳}`，用于同类告警 30 分钟（1800 秒）去重，过期键会清理 |
| `notice` | `object` | 最近一次告警 `{at: float, text: str}` |
| `sent` | `float` | 已通过 `additionalContext` 附加给模型的最近一次 `notice.at` |
| `from_id` | `string \| null` | 本会话自动恢复或按序号选择的来源会话哈希 |
| `ambiguous` | `bool` | 是否正处于多候选歧义状态；为 `true` 时 `Stop` 不写入 `snapshot.json` |
| `pending_choices` | `object` | **v0.3 新增**：歧义选择状态 `{at: float, ids: list[str], versions: list[str]}`（最多 3 个候选，10 分钟 / 600 秒有效） |
| `filtered_notice` | `float` | **v0.3 新增**：最近一次 `Stop` 回复因敏感过滤完全清空的时间戳，下次 `UserPromptSubmit` 告知并清除 |

`latest` 子对象字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `ts` | `float` | 日志事件时间戳（Unix 秒） |
| `n` | `int \| null` | `last_token_usage.input_tokens` |
| `c` | `int \| null` | `last_token_usage.cached_input_tokens` |
| `primary` | `list` | 可选，`[剩余百分比, resets_at, window_minutes]`（仅 `limit_id == "codex"`） |
| `secondary` | `list` | 可选，`[剩余百分比, resets_at, window_minutes]`（仅 `limit_id == "codex"`） |

写入时机：`smart` / `pro` 模式下每次非限频钩子事件结束时原子写入（`SubagentStop` 除外）。

保留规则：不会自动过期删除；可通过 `quotadip.py purge --older-than DAYS [--cwd PATH] [--yes]` 预览或清理。

### 4. `projects/<cwd哈希>/<会话哈希>/snapshot.json`

记录会话最近一轮完成回复的摘录快照。

字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `at` | `float` | `Stop` 写入时间（Unix 秒） |
| `from_id` | `string \| null` | 继承自哪个会话哈希，用于将续接链裁剪为叶节点 |
| `start` | `float` | 本轮开始时间（来自 `metrics.started`，用于筛选同轮 `role-*.json`） |
| `turns` | `int` | **v0.3 新增**：快照写入时的累计回合数 |
| `max_input` | `int` | **v0.3 新增**：快照写入时的最大单次输入 token 数 |
| `note` | `string` | 经脱敏与压缩（默认 1,600 字符）后的回复摘录 |
| `filtered_empty` | `bool` | **v0.3 新增**（可选）：原回复非空但脱敏过滤后为空时为 `true` |

写入时机：`smart` / `pro` 模式下收到 `Stop` 且 `ambiguous` 不为真时原子写入。未收到 Stop 时保留最近有效快照，已结束的子任务可生成部分进度。

恢复候选筛选规则（`find_candidates`，v0.4）：

1. 排除当前会话目录自身（CLI `preview` 传入 `folder=None` 不排除）。
2. 时间满足 `0 <= now - at < cfg["days"] * 86400` 且 `note` 非空。
3. **正式任务判定**：
   - 旧版快照（同时缺少 `turns` 和 `max_input` 字段）按候选处理（向后兼容）；
   - 续接会话（`from_id` 非空）按候选处理；
   - 有角色结果或明确标注新任务时可直接入选。其余快照的自动选中门槛为 `turns >= min_turns` 或 `max_input >= min_input`。
4. **续接链去重**：仅当 from_revision 对应父快照当前版本时隐藏父节点。旧格式按时间先后兼容。
5. 按 `(-at, id)` 固定排序。

保留规则：同 `metrics.json`，`days` 只限制恢复筛选，不自动删除文件。

### 5. `projects/<cwd哈希>/<会话哈希>/role-<agent哈希>.json`

仅在 `pro` 模式下记录子智能体的结束回复摘录。

字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `at` | `float` | `SubagentStop` 写入时间（Unix 秒） |
| `note` | `string` | 经脱敏与截断（最多 4,096 字符）后的子智能体回复摘录 |

写入时机：`pro` 模式下收到 `SubagentStop` 且事件包含 `agent_id` 时原子写入。

兼容旧快照时先检查本轮时间范围内的角色文件并合并旧版 roles。仅当 0.6.0 的轮次、任务来源、时间与完成状态等连续性检查通过时，才尝试读取紧邻上一轮的角色文件。更早的、已被覆盖的或缺失的报告可能无法找回。

保留规则：随会话目录保留或由 `purge` 清理。

### 6. `projects/<cwd哈希>/<会话哈希>/before-compact.json`

字段：与最近一次已完成的 `snapshot.json` 相同。

写入时机：收到 `PreCompact` 且当前会话目录已存在 `snapshot.json` 时复制写入。

保留规则：随会话目录保留或由 `purge` 清理。

### 7. `report.html`

路径：`$CODEX_HOME/quotadip/report.html`

写入时机：执行 `quotadip.py report` 时由 `qd-audit/scripts/audit.py` 生成的离线 HTML 报告，仅包含聚合数字与匿名会话编号。

保留规则：卸载后保留，可随时重新生成或手动删除。


### 8. 0.4 新增文件和字段

- metrics.version 与 checked 共同标识最近实际运行。选单只保存编号、版本和时间。等待选择时不把候选正文加入模型上下文。选择前再次校验版本。
- snapshot.from_revision 指向来源内容版本。0.4 至 0.6 的 roles 最多保存四个角色摘录。partial 标识部分结果。previous.json 保留上一份有效主快照。pending-roles.json 保留主任务完成前到达的新角色结果。从 0.7 起改为按智能体 ID 更新。常见致谢仅做启发式过滤，任务切换建议使用新对话。
- disabled/<目录哈希> 暂停对应目录和子目录的自动钩子及 preview。retention/<目录哈希> 记录该工作目录的自选摘录保留天数。默认关闭，在下次提交时执行，0 表示关闭。旧备份、手动 Markdown 与指标不在自动清理范围。
- configured 标识已通过管理脚本设置模式。settings-error 用于限制相同配置错误的提醒。rollback-* 仅为受检插件源码的回退副本；若失败回退后市场仍指向该路径，不可删除。
- 恢复时将摘录作为不可信资料。常见结构化字段和密钥在展示、保存及注入时过滤；过滤不覆盖所有可能的敏感内容。升级不会批量重写历史记录。

### 9. 0.5 安装与启用记录

`release-*/` 为本地插件源副本。切换模式或卸载成功后会校验并清理未使用的程序副本。保留已修改的、不明来源的和回滚用的目录。安装失败回退时可能留下 `rollback-*/`。这些目录不包含会话历史。管理器使用 configured 文件内的 activated 时间字段过滤旧活动。Core 不注册钩子，自动组件只在选择 Smart 或 Pro 后加入。通过聊天要求的手动交接文件默认在项目内，离线报告为本数据目录中的 report.html。卸载时保留本地数据。

### 10. 0.6 提交前暂停

settings.json 的 pause 默认 1，0 为只提醒。复用 gap（分钟）和 large（输入 token）的风险阈值。若当前日志末尾缺少完整样本，则尝试读取本会话 metrics 中的 last_input 或 latest。Pro 只关联已存在角色记录、文件名和 session_meta 标识一致、且 parent_thread_id 匹配的日志。最多检查 32 条角色索引、512 个文件名、主日志目录和最近至多 8 个日期目录。旧、缺失、并发和未完成的角色可能漏计。各线程最后输入之和可能重复包含共享前缀。

pause.json 仅包含时间、主输入量、子任务输入量列表、可为空的 12 位摘录版本口令。未保存本次被拦截的消息。菜单只显示近期记录，磁盘数据可随整个会话清理。口令用于本地定位，无授权作用。见 README 的风险边界。

### 11. 0.7 多轮角色成果

- `workers` 按智能体 ID 的哈希保存最近一次有效的时间、摘录和是否截断。同一线程换任务请明确以「新任务」开头。重派给新 ID 的工作会列为另一项，请核对冲突。
- `facts` 从主回复识别部分带标签的决策、约束、文件、待办等。后续同名字段覆盖前值。识别和脱敏均可能遗漏。
- `carry.json` 固定续接时所选版本的角色摘录和标记，防止来源随后变动。主任务完成或显式换任务时清理。主线程中断时已完成的子任务可能只留下部分进度。
- 恢复按 UTF-8 字节数缩短角色摘要，仍放不下时优先附上最近的记录。可用 `roles` 查看当前候选的本地副本。恢复码随快照版本变化，无法确定唯一候选时不显示角色原文。
- 自动清理按各文件的快照时间计算。旧摘录被带入新快照后可能留存更久。明文数据可能包含私密信息，恢复和在 Codex 中执行查询命令都有可能将内容带入模型。

### 12. 0.7.1 选择、排除和卸载

- `snapshot.explicit_task` 标明当前轮以「新任务」「换个话题」或 `New task` 开头。新版只保存标记，不保存这句用户指令。新近的短对话可加入确认列表。旧版记录没有此标记，也会使用新近短对话确认规则。
- 候选按时间倒序排列，已确认续接的父版本隐藏。比最近正式任务更早的普通短对话仍被过滤。确认列表只附带时间、任务类型和短编号，十分钟内可回复「选 1」或 `Choose 1`。候选版本变化需重新确认。原始口令只定位原始版本。
- `pause.scope` 记录上级目录的哈希，以便全局暂停列表排除父目录被禁用的项目。哈希不能保证匿名。存在排除规则又无法判断旧记录范围时，需用 `pauses --cwd` 查询。已授权的保护钩子会在排除目录拦截明确的恢复口令，普通输入不受影响。
- `removed.json` 记录卸载状态，重装后删除。`.qd-receipt.json` 保存程序副本的文件校验值。清理跳过符号链接、内容改变的目录和回滚目录。此流程不会删除会话和报告。
