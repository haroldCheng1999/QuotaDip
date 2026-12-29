---
name: qd-audit
description: Analyze local Codex token records for idle gaps, cache reuse and subagent input volume when requested. 诊断额度骤降、长对话缓存命中与多智能体用量。Skip unrelated tasks.
---

Run python3 on scripts/audit.py relative to this skill directory, or use py -3 on Windows. When the user explicitly requests overall usage for a period (for example 用 QuotaDip 分析最近 7 天的用量), use --all --days N for that period. For a specific conversation use --thread with the exact requested UUID or Codex link, otherwise use CODEX_THREAD_ID when available. If neither exists ask for the target or explicit permission to summarize all recent sessions. For an older incident adjust --days to include it. Do not request unrestricted access if the user prefers a manual run.

Explain last observed context size, first vs subsequent input-weighted reuse, and largest contributors in the user's language. Group A1 is the requested thread when available. The gap threshold is a filter, never infer cache expiry, billing rates or percentage deductions. Report missing data. Avoid reading raw messages or copying log files into chat. Offer qd-handoff if the user plans a pause. Never send keepalive requests.
