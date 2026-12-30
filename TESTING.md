# Verifying QuotaDip

[English](README.md) · [简体中文](README.zh-CN.md)

## Offline checks

Run from the repository root with Python 3.9 or later. The unit tests use temporary files. The quality checks use dummy inputs and deliberately wrong return values to verify that the assertions catch failures.

```sh
python3 -B -m unittest discover -s tests
python3 -B integration/quality.py
```

## Codex integration

These checks require a local Codex CLI. They use disposable Codex homes, a loopback server and fixed responses. Compressed requests may require the `zstd` command. To test a particular client, set `QD_TEST_CLI` to its executable path.

```sh
python3 -B integration/onboarding.py
python3 -B integration/preflight.py
python3 -B integration/compare.py
python3 -B integration/recovery.py
```

- **Onboarding** installs Core, verifies skill discovery, checks that untrusted automatic hooks do not store replies, then tests mode changes, removal and reinstall.
- **Preflight** lowers the thresholds for the fixture, counts requests at the local endpoint and checks that repeated pauses send zero requests. It then checks targeted recovery, stale codes and explicit continuation.
- **Comparison** checks which fixture markers enter the request in an old chat and a new chat. Optional local tokenization uses `tiktoken` if installed. The first use of its tokenizer may download vocabulary data.
- **Recovery** exercises Smart and Pro with a newer single-turn task, parent exclusions, expired codes, an existing continuation and uninstall. It uses the macOS launchers, synthetic timestamps and the default protection thresholds.
- **Upgrade** is optional. In a Git checkout with a trusted local release tag, run `python3 -B integration/upgrade.py v0.7.0` to exercise reinstall and failure recovery. For an upgrade, use a trusted earlier tag present in your checkout. This test executes code from the selected tag.

Review the code first. Only the isolated preflight, comparison and recovery scripts use a per-process hook trust override. Never add that flag to regular Codex commands.

## What to measure

An intercepted model request can be counted at a local endpoint. Usage estimates, token volume and paid allowance are different measurements. To compare real tasks, keep the client, model, reasoning setting, source files and acceptance criteria fixed. Track all participating threads and measure the entire task, including retries. Treat account-wide usage changes as observations that can include other activity.

## 中文说明

前两条离线命令分别运行单元测试和错误检测验证。集成测试需要安装 Codex CLI，使用临时目录和本地固定响应。只有隔离的 preflight、compare 和 recovery 测试临时信任已检查的测试钩子，请勿将对应参数用于日常工作。升级测试会执行指定本地标签中的代码，请先核实标签。真实任务比较应覆盖主线程和全部子线程，单次账户读数无法精确归因。

## Swarm regression tests

Run `python3 -B -m unittest discover -s tests -p test_swarm.py` for the isolated Pro fixtures. They exercise incremental updates, interrupted work, inherited revisions, concurrent completions, role lookups, explicit task changes, adjacent legacy turns and digest limits. These are local event replays.

For a real comparison, freeze the same project and checkpoint before branching. Have six workers review separate rules, update one rule with the original worker and ask each branch to implement the same checker with three independent workers. Compare the original thread, the old recovery implementation and the candidate. Prepare hidden cases before execution. Verify field values, count all worker calls and report cached and uncached input separately. Record order and cache conditions. A warm original thread may use less uncached input than either fresh chat.

## Cold-cache results

One Codex CLI 0.174.0 task used the same project, model (`gpt-6.3-astra`, low reasoning) and acceptance tests across three runs. Six workers reviewed separate rules for an offline checker. One worker then revised its rule. After roughly 17 hours and 43 minutes, each run picked up that checkpoint and assigned three fresh workers to implement the checker.

| Recovery path | First input | Total input | Uncached input | Output | Requests | Cases passed |
|---|---:|---:|---:|---:|---:|---:|
| Continue original thread | 62,816 | 442,479 | 86,646 | 1,051 | 9 | 896/896 |
| New chat with v0.6.0 Pro | 13,179 | 363,994 | 47,757 | 2,310 | 22 | 896/896 |
| New chat with v0.7.0 Pro | 13,688 | 146,821 | 41,094 | 1,324 | 9 | 896/896 |

The original thread ran first from a copy of its history ending at the checkpoint. The v0.7.0 and v0.6.0 runs followed in that order, each using the same v0.6.0 snapshot in an isolated home. Each lead's first request had zero cached input. Later requests could benefit from shared caches. Version 0.7.0 restored six reports, including the amendment. Version 0.6.0 restored one and the workers reread the source three times.

The README percentages compare v0.7.0 with the original thread. First input counts the lead's first request. Totals cover the lead and workers during recovery, excluding the shared preparation. We subtracted cached tokens from input tokens per request. All three unedited implementations passed 5,376 Boolean checks across 896 cases. This single task measures functional correctness on those cases. Token reductions alone cannot establish subscription savings.

### 中文说明

6 个智能体先分工审阅规则，其中一位随后修订自己的规则。间隔约 17 小时 43 分钟后，依次测试原线程历史副本、v0.7.0 新对话和 v0.6.0 新对话。三组从同一进度开始，各派 3 个新智能体完成同一检查器。主线程第一次请求均为零缓存，后续请求可能共享缓存。新版恢复了全部 6 份报告，包括修订后的规则。旧版恢复了 1 份，智能体额外补读源码 3 次。

README 以原线程为基准。首轮只统计主线程首次请求，累计值包含恢复阶段的主线程和子智能体，不含此前共同的准备工作。未缓存输入按每次请求的输入量减去缓存命中量后求和。三组原始代码均通过 896 条用例中的 5,376 项布尔判断。质量结论仅适用于本次验收范围，输入量降幅不能直接换算成套餐额度节省比例。
