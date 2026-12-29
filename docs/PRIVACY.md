# Local data and retention

[English](../README.md) · [简体中文](../README.zh-CN.md) · [中文数据格式](DATA.zh-CN.md)

QuotaDip reads Codex session logs for usage counters. The offline report runs locally. Asking Codex to run a skill uses the model configured in Codex. Selected excerpts and tool output may enter the model request.

| Location | Contents |
|---|---|
| `$CODEX_HOME/sessions/` | Existing Codex logs, read by the usage tools. |
| `$CODEX_HOME/quotadip/settings.json` | Mode, thresholds and recovery preferences. |
| `$CODEX_HOME/quotadip/report.html` | A locally generated report. |
| `$CODEX_HOME/quotadip/projects/` | Per-project metrics, excerpts, optional worker results, pause records and recovery state. |
| `$CODEX_HOME/quotadip/release-*/` | Local plugin packages used by Codex. Keep the active package in place. |
| `work/quotadip/` in a project | Manual handoff documents, unless another destination is requested. |

If `CODEX_HOME` is unset, the default base is typically `~/.codex`. Excerpts are plain text. Redaction is best effort. A recovery code selects a checkpoint version and does not grant access. Use normal operating-system protections for local files.

## Control collection

- Core does not register automatic hooks. Switch back with `python3 quotadip.py off`.
- Use `python3 quotadip.py exclude --cwd "/path/to/project"` before handling sensitive material. Exclusion does not delete existing records or prevent a manually requested report.
- To expire excerpts for a directory after 30 days, use `python3 quotadip.py retention --cwd "/path/to/project" --older-than 30 --yes`. Cleanup runs on a later submission in that directory. Set the number to 0 to disable it. Metrics can remain.
- Preview whole session directories with `python3 quotadip.py purge --cwd "/path/to/project" --older-than 30`. Adding `--yes` deletes the matching directories. Back up anything you need first.
- Uninstalling keeps local data. Manual handoffs are separate files that you manage in your project.

When reporting a bug, use a minimal synthetic example. Leave out transcripts, account details, local paths, authentication files, reports, recovery codes and private project names.

## Swarm checkpoints in Pro

The local files can contain filtered portions of worker replies, including source code, labelled decisions and next steps. Each worker excerpt is limited to 4,096 characters. Copies may appear in a checkpoint, a prior version, a pending update, a pre-compaction backup and a continuation. Retention uses the file's checkpoint time. Continued work can therefore keep an older excerpt in a newer file. The recovery window does not delete files.

A resume sends a limited digest to the configured model. The `roles` command displays the selected local copy in your terminal. Its output may also enter model context if Codex runs the command. Never publish private snapshots. Matching worker IDs cannot establish that the underlying work is still correct.
