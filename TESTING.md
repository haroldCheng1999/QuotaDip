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
```

- **Onboarding** installs Core, verifies skill discovery, checks that untrusted automatic hooks do not store replies, then tests mode changes, removal and reinstall.
- **Preflight** lowers the thresholds for the fixture, counts requests at the local endpoint and checks that repeated pauses send zero requests. It then checks targeted recovery, stale codes and explicit continuation.
- **Comparison** checks which fixture markers enter the request in an old chat and a new chat. Optional local tokenization uses `tiktoken` if installed. The first use of its tokenizer may download vocabulary data.
- **Upgrade** is optional. In a Git checkout with a trusted local release tag, run `python3 -B integration/upgrade.py v0.6.0` to exercise reinstall and failure recovery. For an upgrade, use a trusted earlier tag present in your checkout. This test executes code from the selected tag.

Review the code first. Only the isolated preflight and comparison scripts use a per-process hook trust override. Never add that flag to regular Codex commands.

## What to measure

An intercepted model request can be counted at a local endpoint. Usage estimates, token volume and paid allowance are different measurements. To compare real tasks, keep the client, model, reasoning setting, source files and acceptance criteria fixed. Track all participating threads and measure the entire task, including retries. Treat account-wide usage changes as observations that can include other activity.

## 中文说明

前两条离线命令分别运行单元测试和错误检测验证。集成测试需要安装 Codex CLI，使用临时目录和本地固定响应。只有隔离的 preflight 和 compare 测试临时信任已检查的测试钩子，请勿将对应参数用于日常工作。升级测试会执行指定本地标签中的代码，请先核实标签。真实任务比较应覆盖主线程和全部子线程，单次账户读数无法精确归因。

## Swarm regression tests

Run `python3 -B -m unittest discover -s tests -p test_swarm.py` for the isolated Pro fixtures. They exercise incremental updates, interrupted work, inherited revisions, concurrent completions, role lookups, explicit task changes, adjacent legacy turns and digest limits. These are local event replays.

For a real comparison, freeze the same project and checkpoint before branching. Have six workers review separate rules, update one rule with the original worker and ask each branch to implement the same checker with three independent workers. Compare the original thread, the old recovery implementation and the candidate. Prepare hidden cases before execution. Verify field values, count all worker calls and report cached and uncached input separately. Record order and cache conditions. A warm original thread may use less uncached input than either fresh chat.
