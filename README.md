# QuotaDip

**English** · [简体中文](README.zh-CN.md) · [Testing](TESTING.md) · [MIT](LICENSE)

QuotaDip helps you pick up a long Codex task after a break. Inspect cache reuse, save a handoff, or pause a large submission before it reaches the model.

**v0.7.1 Beta** · Tested on macOS · Python 3.9+ · No third-party Python packages

## Choosing the right task

In Smart or Pro, send `Resume last task` in a fresh chat in the same directory. If the newest conversation is short, QuotaDip may ask for confirmation even when there is only one choice. Reply `Choose 1` or `Choose 2` within ten minutes. The list shows times and IDs. No candidate text enters the model request until you select one. To check excerpts and version-specific codes locally, run `python3 quotadip.py preview --cwd "/path/to/project"` in your terminal.

Start a separate job with `New task` to keep it eligible after one turn. A code for a superseded checkpoint cannot redirect you to a branch. Open the newer conversation or choose again. To filter pause history, use `python3 quotadip.py pauses --cwd "/path/to/project"`.

## Results

In one cold-cache Swarm test, QuotaDip v0.7.0 Pro restored all six worker reports in a new chat. Compared with continuing the original thread after nearly 18 hours, the new chat used fewer input tokens.

- **78.2% less input on the first request** (62,816 → 13,688 tokens)
- **66.8% less total input** (442,479 → 146,821 tokens)
- **52.6% less uncached input** (86,646 → 41,094 tokens)
- **No drop in measured quality.** Both implementations passed all 896 test cases.

Totals include the lead and all three workers during recovery. Subscription usage can vary, and a warm original thread may use less uncached input. [See the test setup and all three runs](TESTING.md#cold-cache-results).

## Get started

Download the repository with **Code → Download ZIP**, extract it and open a terminal in the extracted folder. Review the scripts before running them. You'll need a working Codex CLI. On macOS the installer also checks common desktop app locations.

```sh
python3 quotadip.py
```

A fresh install registers **Core** with two skills and no automatic hooks. Open a new Codex chat in your project. Restart Codex once if the skills are missing.

| What you want | What to ask Codex |
|---|---|
| Investigate a usage spike | Use QuotaDip to analyze my last seven days of Codex usage. |
| Stop at a good checkpoint | Use QuotaDip to save a handoff with the decisions, files and next step. |
| Continue from a handoff | Use QuotaDip to resume from the handoff in this project. |

To select a skill explicitly, use `$quotadip:qd-audit` or `$quotadip:qd-handoff`. For an offline HTML report without a model request, run `python3 quotadip.py report --days 7`. The command prints the file location. If the report is empty, complete a Codex turn that records token usage and try again.

## Choose how much to automate

Keep the extracted folder for upgrades and management. Run these commands from that folder. **Smart and Pro are optional QuotaDip modes.**

| Mode | Command | What it does |
|---|---|---|
| Core | `python3 quotadip.py off` | Keeps manual tools and removes automatic protection. |
| Smart | `python3 quotadip.py protect` | Checks submissions and saves reply excerpts when a turn ends. |
| Pro | `python3 quotadip.py pro` | Adds tool activity sampling, pre-compaction backups and completed worker results. |

Review [the hook definitions](autopilot/hooks.json) and [handler](autopilot/guard.py). After enabling protection, restart Codex and review the commands in **Settings → Hooks** or `/hooks`. Smart uses `UserPromptSubmit` and `Stop`. Pro adds `PostToolUse`, `PreCompact` and `SubagentStop`. Complete a normal project turn and run `python3 quotadip.py doctor` to check activation. Upgrades keep the active mode and may require a fresh review.

## When a submission pauses

After **60 minutes** of inactivity, QuotaDip pauses a submission if the previous input reached **50,000 tokens**. Pro also counts the last observed input of verified completed child sessions when available. This historical estimate can include shared prefixes.

1. **For a smaller restart**, open a new chat in the same project directory. Copy the recovery code from the notice, for example `Resume last task #a1b2c3d4e5f6`. Append any new instructions. The paused prompt is never forwarded automatically.
2. **If you missed the notice**, run `python3 quotadip.py pauses`. A code only matches the saved version of that checkpoint. Without a code, try `Resume last task` in a fresh chat. If there are multiple candidates, reply with `Choose 1`, `Choose 2` or `Choose 3` within ten minutes.
3. **To keep the full history**, resend your request in the original chat with the prefix `Continue in place, `. This accepts the risk for that submission.

If no usable excerpt exists, use a manual handoff or continue in place. For warnings without pausing, set `"pause": 0` in your existing QuotaDip settings file. The macOS launcher menu includes English and Chinese instructions.

## Resume a Swarm task in Pro

Use the same resume phrase as above. Pro keeps the latest usable reply per worker ID, including earlier turns in the same task. Updating one worker leaves the others in place. Start an unrelated job in a new chat or prefix it with `New task`. A replacement worker with a new ID can appear alongside the earlier one.

The model receives a bounded digest. The notice flags omitted or shortened reports. Review local copies from the QuotaDip directory if needed.

```sh
python3 quotadip.py roles --cwd "/path/to/project"
python3 quotadip.py roles --cwd "/path/to/project" --ticket TICKET --role ID
```

Use a current 12-character ticket when more than one checkpoint is available. List again after the task changes. Worker excerpts are limited to 4,096 characters each on disk. For critical decisions, use labelled lines such as `Constraint:`, `Decision:` and `Next:` and save an explicit handoff. Always verify files and tests. The plugin cannot restore a running worker, unsaved changes or an unreported result.

## Privacy and limits

- Local settings, reports and automatic excerpts live in `$CODEX_HOME/quotadip` (usually `~/.codex/quotadip`). Automatic excerpts are **plaintext**. Filtering can miss secrets. Resuming includes selected excerpts in the prompt sent to your model.
- Manual handoffs normally go under `work/quotadip/` inside your project. Check shared folders and version control before saving sensitive information. Exclude a project from automatic processing with `python3 quotadip.py exclude --cwd "/path/to/project"`.
- Missing logs, disabled hooks and interrupted turns can leave gaps. A pause cannot stop a request already sent or govern every worker. Batch scripts should check for a result even if Codex exits successfully.
- QuotaDip cannot predict cache expiry or exact subscription charges. Lower input volume alone does not establish a percentage of quota saved. See [how to verify the behavior](TESTING.md).
- Linux desktop behavior remains unverified. On Windows, use only the [standalone audit script](plugins/quotadip/skills/qd-audit/scripts/audit.py).

## Manage your installation

| Command | Purpose |
|---|---|
| `python3 quotadip.py status` | Show the installed mode and recent activity. |
| `python3 quotadip.py preview --cwd "/path/to/project"` | Inspect eligible excerpts locally. |
| `python3 quotadip.py include --cwd "/path/to/project"` | Remove a project exclusion. |
| `python3 quotadip.py purge --older-than 30 --cwd "/path/to/project"` | Preview old session directories. Add `--yes` only to delete them. |
| `python3 quotadip.py remove` | Uninstall and remove verified program copies. Keep local data and rollback backups. |

The seven-day recovery window limits selection. Automatic deletion is off by default. See [local data and retention](docs/PRIVACY.md).

QuotaDip is an independent community project. Released under the [MIT License](LICENSE).
