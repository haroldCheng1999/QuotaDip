"""Install and manage QuotaDip from this checkout. No third-party imports."""

import argparse
import hashlib
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
BASE = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "quotadip"
PLUGIN = ROOT / "plugins" / "quotadip"
GUI_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
sys.path.insert(0, str(ROOT / "autopilot"))
import guard


def _resolve_paths(home=None, base=None):
    if home is None:
        home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    else:
        home = Path(home)
    if base is None:
        base = home / "quotadip"
    else:
        base = Path(base)
    return home, base


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _format_ts(ts):
    if not _is_number(ts):
        return ""
    try:
        return datetime.fromtimestamp(float(ts)).isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return str(ts)


def _window_label(minutes):
    if not _is_number(minutes):
        return "未知窗口"
    if minutes == 300:
        return "5 小时"
    if minutes == 10080:
        return "7 天"
    return f"{int(minutes)} 分钟"


def _format_reset(reset_ts, now):
    if not _is_number(reset_ts):
        return ""
    try:
        dt = datetime.fromtimestamp(float(reset_ts))
        now_dt = datetime.fromtimestamp(float(now))
    except (OSError, OverflowError, ValueError):
        return str(reset_ts)
    if dt.date() == now_dt.date():
        return dt.strftime("%H:%M")
    return dt.strftime("%m-%d %H:%M")


def format_quota_window(name, win, now):
    if not isinstance(win, (list, tuple)) or len(win) < 2:
        return ""
    remain = win[0]
    reset = win[1]
    minutes = win[2] if len(win) > 2 else None
    label = _window_label(minutes)
    remain_str = f"{remain:g}%" if _is_number(remain) else str(remain)
    reset_str = _format_reset(reset, now)
    window = f"{int(minutes)} min" if _is_number(minutes) else "window"
    if reset_str:
        return f"{name}: {label} 剩余 {remain_str} (重置 {reset_str}) · {window} remaining {remain_str}, resets {reset_str}"
    return f"{name}: {label} 剩余 {remain_str} · {window} remaining {remain_str}"


def _human_size(num_bytes):
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{int(num_bytes)} B"


def _read_json_safe(path):
    if path.is_symlink() or not path.is_file():
        return {}
    return guard.read(path)


def _sample_rank(metrics):
    latest = metrics.get("latest")
    if isinstance(latest, dict) and latest:
        ts = latest.get("ts")
        if _is_number(ts):
            return float(ts)
    checked = metrics.get("checked")
    return float(checked) if _is_number(checked) else 0.0


def format_status(base, now=None, cfg=None):
    base = Path(base)
    now = time.time() if now is None else float(now)
    if cfg is None:
        cfg = {**guard.DEFAULT, **_read_json_safe(base / "settings.json")}
    else:
        cfg = {**guard.DEFAULT, **cfg}

    projects_dir = base / "projects"
    projects = []
    total_sessions = 0
    if projects_dir.is_dir() and not projects_dir.is_symlink():
        for pdir in sorted(projects_dir.iterdir(), key=lambda p: p.name):
            if pdir.is_symlink() or not pdir.is_dir():
                continue
            sessions = []
            for sdir in sorted(pdir.iterdir(), key=lambda p: p.name):
                if sdir.is_symlink() or not sdir.is_dir():
                    continue
                metrics_path = sdir / "metrics.json"
                snap_path = sdir / "snapshot.json"
                has_metrics = metrics_path.is_file() and not metrics_path.is_symlink()
                has_snap = snap_path.is_file() and not snap_path.is_symlink()
                if not has_metrics and not has_snap:
                    continue
                metrics = _read_json_safe(metrics_path) if has_metrics else {}
                snap = _read_json_safe(snap_path) if has_snap else {}
                try:
                    mtime = (
                        metrics_path.lstat().st_mtime
                        if has_metrics
                        else snap_path.lstat().st_mtime
                    )
                except OSError:
                    mtime = 0.0
                sessions.append((sdir.name, metrics, snap, mtime))
            if sessions:
                projects.append((pdir.name, sessions))
                total_sessions += len(sessions)

    lines = [
        f"QuotaDip · {cfg['mode']} · {base}",
        f"Projects: {len(projects)} · Observed sessions: {total_sessions}",
    ]

    if not projects:
        if cfg["mode"] != "basic":
            lines.append(
                "No automatic events yet. Check hook trust and send a normal message in a project."
            )
        return "\n".join(lines)

    for proj_name, sessions in projects:
        lines.append(f"\nProject {proj_name} ({len(sessions)} sessions)")
        sampled = [
            s
            for s in sessions
            if isinstance(s[1].get("latest"), dict) and bool(s[1].get("latest"))
        ]
        if sampled:
            chosen = max(
                sampled,
                key=lambda s: (
                    _sample_rank(s[1]),
                    float(s[1].get("checked"))
                    if _is_number(s[1].get("checked"))
                    else 0.0,
                    s[3],
                ),
            )
        else:
            chosen = max(
                sessions,
                key=lambda s: (
                    float(s[1].get("checked"))
                    if _is_number(s[1].get("checked"))
                    else 0.0,
                    s[3],
                ),
            )

        hook_candidates = [
            float(s[1]["checked"]) for s in sessions if _is_number(s[1].get("checked"))
        ]
        if hook_candidates:
            lines.append(f"  Last hook: {_format_ts(max(hook_candidates))}")

        latest = chosen[1].get("latest")
        if isinstance(latest, dict) and latest:
            ts_str = _format_ts(latest.get("ts")) or "unknown"
            n_val = latest.get("n")
            c_val = latest.get("c")
            parts = [f"input={n_val}" if n_val is not None else "input=null"]
            if c_val is not None:
                parts.append(f"cached={c_val}")
            if _is_number(n_val) and n_val > 0 and _is_number(c_val):
                parts.append(f"hit={c_val / n_val:.1%}")
            lines.append(
                f"  Last sample ({chosen[0][:8]}): {ts_str} · " + " ".join(parts)
            )
            for wname in ("primary", "secondary"):
                formatted = format_quota_window(wname, latest.get(wname), now)
                if formatted:
                    lines.append(f"  Quota {formatted}")
        else:
            lines.append("  Last sample: none")

        snap_times = [float(s[2]["at"]) for s in sessions if _is_number(s[2].get("at"))]
        if snap_times:
            lines.append(f"  Last snapshot: {_format_ts(max(snap_times))}")

        notices = []
        for s in sessions:
            notice = s[1].get("notice")
            if isinstance(notice, dict) and notice.get("text"):
                n_at = float(notice["at"]) if _is_number(notice.get("at")) else 0.0
                notices.append((n_at, str(notice["text"])))
        if notices:
            n_at, n_text = max(notices, key=lambda x: x[0])
            suffix = f" ({_format_ts(n_at)})" if n_at else ""
            lines.append(f"  Last warning: {n_text}{suffix}")

    return "\n".join(lines)


def _normalize_single_line(text, limit=60):
    return " ".join((text or "").split())[:limit]


def preview_project(base, cwd=None, now=None, cfg=None):
    """Strictly read-only preview of resume candidates for a project directory."""
    base = Path(base)
    now = time.time() if now is None else float(now)
    if cfg is None:
        cfg = {**guard.DEFAULT, **_read_json_safe(base / "settings.json")}
    else:
        cfg = {**guard.DEFAULT, **cfg}
    resolved_cwd = str(Path(cwd if cwd is not None else os.getcwd()).resolve())
    if (
        guard.settings(base) is None
        or guard.disabled(base, Path(resolved_cwd))
        or cfg.get("mode") == "basic"
    ):
        return "Preview disabled: check settings or project exclusion"
    proj_key = guard.key(resolved_cwd)
    project = base / "projects" / proj_key
    candidates = guard.find_candidates(project, None, now, cfg)

    lines = [
        f"QuotaDip preview · {cfg['mode']} · cwd={resolved_cwd}",
        f"Project: {proj_key}",
        f"Candidates: {len(candidates)}",
    ]

    if not candidates:
        lines.append("No matching resume candidate.")
        return "\n".join(lines)

    def _describe_candidate(cand, prefix="  "):
        at_str = _format_ts(cand.get("at")) or str(cand.get("at"))
        meta = [f"id={cand['id']}", f"at={at_str}"]
        if cand.get("brief"):
            meta.append("short · confirm / 短对话，需确认")
        meta.append("ticket=" + guard.ticket(cand))
        if cand.get("turns") is not None:
            meta.append(f"turns={cand['turns']}")
        if cand.get("max_input") is not None:
            meta.append(f"max_input={cand['max_input']}")
        lines.append(prefix + " · ".join(meta))
        notes = guard.build_notes(cand, cfg["mode"], cfg)
        if not notes:
            lines.append(prefix + "  Notes: 0 (empty or filtered)")
        else:
            for idx, note in enumerate(notes, 1):
                lines.append(
                    prefix
                    + f"  Note {idx}: len={len(note)} | {_normalize_single_line(note, 60)}"
                )

    if len(candidates) == 1:
        lines.append(
            "Confirmation required / 需确认"
            if candidates[0]["brief"]
            else "Selected candidate:"
        )
        _describe_candidate(candidates[0])
    else:
        shown = candidates[:3]
        lines.append(
            f"Ambiguous ({len(candidates)} candidates); showing up to {len(shown)}:"
        )
        for cand in shown:
            _describe_candidate(cand)

    return "\n".join(lines)


def role_report(base, cwd=None, ticket=None, role=None, now=None):
    """List the selected Pro checkpoint or read one uniquely identified excerpt."""
    base = Path(base)
    project = Path(cwd or os.getcwd()).resolve()
    cfg = guard.settings(base)
    if (
        base.is_symlink()
        or not cfg
        or cfg["mode"] != "pro"
        or guard.disabled(base, project)
    ):
        raise ValueError("Requires Pro and an included project with valid settings.")
    candidates = guard.find_candidates(
        base / "projects" / guard.key(str(project)),
        None,
        time.time() if now is None else now,
        cfg,
    )
    if ticket is not None:
        candidates = [c for c in candidates if guard.ticket(c) == ticket.lower()]
    if not candidates:
        raise ValueError(
            "No current checkpoint. Check the directory, expiry or ticket."
        )
    if len(candidates) != 1:
        if ticket is not None:
            raise ValueError("Ambiguous ticket.")
        raise ValueError(
            "Choose --ticket from the current checkpoints:\n"
            + "\n".join(
                guard.ticket(c) + "  " + str(_format_ts(c["at"])) for c in candidates
            )
        )
    chosen = candidates[0]
    records = guard.roster(chosen["snapshot"], chosen["path"].parent)
    if role is not None:
        matches = [v for k, v in records.items() if role.lower() in (k, k[:10])]
        if len(matches) != 1:
            raise ValueError(
                "Unknown or ambiguous role. List roles and use the full ID."
            )
        return ("[shortened] " if matches[0]["cut"] else "") + matches[0]["note"]
    lines = [f"Checkpoint {guard.ticket(chosen)} · {len(records)} workers"]
    for ident, v in records.items():
        lines.append(ident + "  " + _normalize_single_line(v["note"], 80))
    return "\n".join(lines)


def _is_strictly_inside(path, root):
    try:
        resolved = path.resolve()
    except OSError:
        return False
    return root in resolved.parents


def _validate_purge_target(path, projects_root):
    if path.is_symlink():
        if not _is_strictly_inside(path, projects_root):
            return False, f"Refused symlink (out-of-bounds): {path}"
        return False, f"Refused symlink: {path}"
    if not _is_strictly_inside(path, projects_root):
        return False, f"Refused out-of-bounds path: {path}"
    return True, ""


def _dir_size_bytes(path):
    total = 0
    for dirpath, dirnames, filenames in os.walk(str(path), followlinks=False):
        dirnames[:] = [
            d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))
        ]
        for fname in filenames:
            fpath = os.path.join(dirpath, fname)
            try:
                st = os.lstat(fpath)
                if not os.path.islink(fpath):
                    total += st.st_size
            except OSError:
                continue
    return total


def _session_last_ts(sdir):
    json_times = []
    for name, field in (("metrics.json", "checked"), ("snapshot.json", "at")):
        rec = _read_json_safe(sdir / name)
        val = rec.get(field)
        if _is_number(val):
            json_times.append(float(val))
    if json_times:
        return max(json_times)
    mtimes = []
    try:
        mtimes.append(sdir.lstat().st_mtime)
    except OSError:
        pass
    for dirpath, dirnames, filenames in os.walk(str(sdir), followlinks=False):
        dirnames[:] = [
            d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))
        ]
        for fname in filenames:
            fpath = os.path.join(dirpath, fname)
            try:
                if not os.path.islink(fpath):
                    mtimes.append(os.lstat(fpath).st_mtime)
            except OSError:
                continue
    return max(mtimes) if mtimes else 0.0


def purge_sessions(base, older_than, cwd=None, yes=False, now=None):
    """Dry-run or delete old session dirs strictly under base/projects."""
    if (
        not isinstance(older_than, int)
        or isinstance(older_than, bool)
        or older_than <= 0
    ):
        raise ValueError("--older-than must be a positive integer")
    base = Path(base)
    now = time.time() if now is None else float(now)
    cutoff_seconds = older_than * 86400
    projects_dir = base / "projects"
    refused = []
    eligible = []
    deleted_sessions = []
    deleted_projects = []

    if not projects_dir.exists() and not projects_dir.is_symlink():
        return {
            "eligible": eligible,
            "refused": refused,
            "deleted_sessions": deleted_sessions,
            "deleted_projects": deleted_projects,
            "total_bytes": 0,
            "dry_run": not yes,
            "output": "No projects directory found.",
        }
    if projects_dir.is_symlink():
        msg = f"Refused symlink projects root: {projects_dir}"
        refused.append(msg)
        return {
            "eligible": eligible,
            "refused": refused,
            "deleted_sessions": deleted_sessions,
            "deleted_projects": deleted_projects,
            "total_bytes": 0,
            "dry_run": not yes,
            "output": msg,
        }

    projects_root = projects_dir.resolve()
    if cwd is not None:
        resolved_cwd = str(Path(cwd).resolve())
        target_projects = [projects_dir / guard.key(resolved_cwd)]
    else:
        target_projects = sorted(projects_dir.iterdir(), key=lambda p: p.name)

    touched_projects = []
    for pdir in target_projects:
        if not pdir.exists() and not pdir.is_symlink():
            continue
        ok, reason = _validate_purge_target(pdir, projects_root)
        if not ok:
            refused.append(reason)
            continue
        if not pdir.is_dir():
            continue
        touched_projects.append(pdir)
        for sdir in sorted(pdir.iterdir(), key=lambda p: p.name):
            ok, reason = _validate_purge_target(sdir, projects_root)
            if not ok:
                refused.append(reason)
                continue
            if not sdir.is_dir():
                continue
            if pdir.resolve() not in sdir.resolve().parents:
                refused.append(f"Refused out-of-bounds session dir: {sdir}")
                continue
            last_ts = _session_last_ts(sdir)
            if now - last_ts >= cutoff_seconds:
                size = _dir_size_bytes(sdir)
                eligible.append((sdir, size, last_ts))

    total_bytes = sum(item[1] for item in eligible)
    if yes:
        affected_projects = set()
        for sdir, size, _ in eligible:
            ok, reason = _validate_purge_target(sdir, projects_root)
            if not ok:
                refused.append(reason)
                continue
            shutil.rmtree(str(sdir))
            deleted_sessions.append((sdir, size))
            affected_projects.add(sdir.parent)
        for pdir in touched_projects:
            if pdir not in affected_projects:
                continue
            ok, reason = _validate_purge_target(pdir, projects_root)
            if not ok:
                refused.append(reason)
                continue
            if pdir.is_dir() and not any(pdir.iterdir()):
                pdir.rmdir()
                deleted_projects.append(pdir)

    mode_label = "DELETE" if yes else "DRY-RUN"
    lines = [
        f"QuotaDip purge ({mode_label}) · older-than={older_than}d",
        f"Eligible sessions: {len(eligible)} · Total size: {total_bytes} bytes ({_human_size(total_bytes)})",
    ]
    for sdir, size, last_ts in eligible:
        lines.append(
            f"  - {sdir.parent.name}/{sdir.name} · {size} bytes ({_human_size(size)}) · last={_format_ts(last_ts)}"
        )
    if yes:
        lines.append(
            f"Deleted sessions: {len(deleted_sessions)} · Removed empty projects: {len(deleted_projects)}"
        )
    else:
        lines.append("Dry-run only. Re-run with --yes to delete.")
    for msg in refused:
        lines.append(f"  [REFUSED] {msg}")

    return {
        "eligible": eligible,
        "refused": refused,
        "deleted_sessions": deleted_sessions,
        "deleted_projects": deleted_projects,
        "total_bytes": total_bytes,
        "dry_run": not yes,
        "output": "\n".join(lines),
    }


def _strip_toml_comment(line):
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_double and ch == "\\":
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx].strip()
    return line.strip()


def _split_inline_table_entries(body):
    entries = []
    cur = []
    in_single = False
    in_double = False
    escaped = False
    depth = 0
    for ch in body:
        if escaped:
            cur.append(ch)
            escaped = False
            continue
        if in_double and ch == "\\":
            cur.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "{[":
                depth += 1
            elif ch in "}]" and depth > 0:
                depth -= 1
            elif ch == "," and depth == 0:
                part = "".join(cur).strip()
                if part:
                    entries.append(part)
                cur = []
                continue
        cur.append(ch)
    part = "".join(cur).strip()
    if part:
        entries.append(part)
    return entries


def _count_inline_table_quotadip(rhs):
    rhs = rhs.strip()
    if not (rhs.startswith("{") and rhs.endswith("}")):
        return 1
    body = rhs[1:-1]
    return sum(
        1
        for entry in _split_inline_table_entries(body)
        if "=" in entry and "quotadip" in entry.lower()
    )


def _count_hooks_state_entries(config_text):
    count = 0
    section = ""
    section_matched = False
    for raw_line in config_text.splitlines():
        line = _strip_toml_comment(raw_line)
        if not line:
            continue
        if line.startswith("[") and line.endswith("]") and not line.startswith("[["):
            section = line[1:-1].strip()
            section_matched = False
            if section.startswith("hooks.state.") and "quotadip" in section.lower():
                count += 1
                section_matched = True
            continue
        if section == "hooks.state":
            if "=" in line and "quotadip" in line.lower():
                count += 1
        elif section.startswith("hooks.state."):
            if not section_matched and "quotadip" in line.lower():
                count += 1
                section_matched = True
        elif section == "":
            m_inline = re.match(r"^hooks\.state\s*=\s*(\{.*\})$", line)
            if m_inline:
                count += _count_inline_table_quotadip(m_inline.group(1))
            elif (
                re.match(r"^hooks\.state\b[^=]*=", line) and "quotadip" in line.lower()
            ):
                count += 1
        elif section == "hooks":
            m_inline = re.match(r"^state\s*=\s*(\{.*\})$", line)
            if m_inline:
                count += _count_inline_table_quotadip(m_inline.group(1))
            elif re.match(r"^state\b[^=]*=", line) and "quotadip" in line.lower():
                count += 1
    return count


def _check_gui_python(gui_path=GUI_PATH):
    py = shutil.which("python3", path=gui_path)
    if not py:
        return (
            False,
            "python3 (GUI PATH)",
            f"Python 3 missing in GUI PATH. / 未在 GUI 常用 PATH ({gui_path}) 中找到 python3",
        )
    try:
        proc = subprocess.run(
            [
                py,
                "-I",
                "-c",
                "import sys; print('%d.%d.%d' % sys.version_info[:3]); sys.exit(0 if sys.version_info >= (3, 9) else 2)",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, "python3 (GUI PATH)", f"执行 {py} 失败: {exc}"

    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).lower()
    if (
        "xcode-select" in combined
        or "command line developer tools" in combined
        or "no developer tools" in combined
    ):
        return (
            False,
            "python3 (GUI PATH)",
            f"{py} 触发了 macOS Command Line Developer Tools 占位符；请先安装命令行工具 (xcode-select --install)",
        )
    ver = (proc.stdout or "").strip()
    if proc.returncode != 0:
        detail = (
            f"版本 {ver} 低于 3.9"
            if ver and proc.returncode == 2
            else f"退出码 {proc.returncode}"
        )
        if (proc.stderr or "").strip():
            detail += f": {(proc.stderr or '').strip().splitlines()[0][:120]}"
        return False, "python3 (GUI PATH)", f"{py} 不可用 ({detail})"
    ver_match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?$", ver)
    if ver_match and (int(ver_match.group(1)), int(ver_match.group(2))) < (3, 9):
        return False, "python3 (GUI PATH)", f"{py} 版本 {ver} 低于 3.9"
    return True, "python3 (GUI PATH)", f"{py} ({ver})"


def _check_config_hooks(home):
    cfg_path = home / "config.toml"
    if not cfg_path.is_file() or cfg_path.is_symlink():
        return False, "config.toml hooks.state", f"未找到 {cfg_path}"
    try:
        text = cfg_path.read_text(encoding="utf8")
    except (OSError, UnicodeDecodeError) as exc:
        return False, "config.toml hooks.state", f"读取失败: {exc}"
    count = _count_hooks_state_entries(text)
    if count >= 5:
        return (
            True,
            "config.toml hooks.state",
            f"找到 {count} 条 quotadip hooks.state 记录 (>= 5)",
        )
    return (
        False,
        "config.toml hooks.state",
        f"仅找到 {count}/5 条 quotadip hooks.state 记录",
    )


def _check_plugin_cache(home, root):
    src_manifest = root / "plugins" / "quotadip" / ".codex-plugin" / "plugin.json"
    src_data = _read_json_safe(src_manifest)
    src_ver = src_data.get("version")
    if not src_ver:
        return False, "plugin cache version", f"无法读取源码版本: {src_manifest}"

    cache_dir = home / "plugins" / "cache" / "quotadip" / "quotadip"
    if not cache_dir.is_dir() or cache_dir.is_symlink():
        return (
            False,
            "plugin cache version",
            f"Cache missing. Reinstall. / 缓存目录缺失 ({cache_dir})，需重新安装",
        )

    cached_vers = []
    for entry in sorted(cache_dir.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_dir():
            continue
        manifest = entry / ".codex-plugin" / "plugin.json"
        data = _read_json_safe(manifest)
        cached_vers.append(data.get("version") or entry.name)

    if not cached_vers:
        return (
            False,
            "plugin cache version",
            f"Cache empty. Reinstall. / 缓存为空 ({cache_dir})，需重新安装",
        )
    if all(v == src_ver for v in cached_vers):
        return True, "plugin cache version", f"Version matches / 版本一致 ({src_ver})"
    return (
        False,
        "plugin cache version",
        f"缓存版本 {cached_vers} 与源码版本 {src_ver} 不一致，需重新安装",
    )


def _check_latest_rollout(home):
    sessions_dir = home / "sessions"
    if not sessions_dir.is_dir() or sessions_dir.is_symlink():
        return (
            False,
            "latest rollout sample",
            f"No sessions. Complete a project turn. / 未找到 {sessions_dir}",
        )
    sessions_root = sessions_dir.resolve()
    candidates = []
    for dirpath, dirnames, filenames in os.walk(str(sessions_dir), followlinks=False):
        dirnames[:] = [
            d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))
        ]
        for fname in filenames:
            if not (fname.startswith("rollout-") and fname.endswith(".jsonl")):
                continue
            fpath = Path(dirpath) / fname
            if fpath.is_symlink() or not _is_strictly_inside(fpath, sessions_root):
                continue
            try:
                st = fpath.lstat()
            except OSError:
                continue
            candidates.append((st.st_mtime, fpath))
    if not candidates:
        return (
            False,
            "latest rollout sample",
            "No regular session logs. / 未找到非符号链接 rollout-*.jsonl 日志",
        )
    _, latest_file = max(candidates, key=lambda x: (x[0], str(x[1])))
    sample = guard.sample(str(latest_file), home)
    if sample and _is_number(sample.get("ts")):
        keys = [k for k in ("n", "c", "primary", "secondary") if k in sample]
        return (
            True,
            "latest rollout sample",
            f"{latest_file.name}: Found token_count / 已识别 token_count ({', '.join(keys) or 'ts'})",
        )
    return (
        False,
        "latest rollout sample",
        f"{latest_file.name}: No valid usage event. / 未识别到有效 token_count 记录",
    )


EVENTS = {"postToolUse", "preCompact", "userPromptSubmit", "subagentStop", "stop"}


def runtime_records(home, kind):
    """Read effective hooks from Codex itself, including trust after upgrades."""
    import threading

    found = []

    def capture(proc):
        try:
            for line in proc.stdout:
                obj = json.loads(line)
                if obj.get("id") == 2:
                    rows = obj["result"]["data"][0][kind]
                    if isinstance(rows, list):
                        found.append(rows)
                    return
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return

    messages = [
        dict(
            id=1,
            method="initialize",
            params={
                "clientInfo": {"name": "quotadip_doctor", "version": guard.VERSION},
                "capabilities": {"experimentalApi": True},
            },
        ),
        dict(method="initialized"),
        dict(id=2, method=kind + "/list", params={"cwds": [str(Path.cwd())]}),
    ]
    with subprocess.Popen(
        [cli_path(), "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=dict(os.environ, CODEX_HOME=str(home)),
    ) as proc:
        try:
            for msg in messages:
                print(json.dumps(msg), file=proc.stdin, flush=True)
            thread = threading.Thread(target=capture, args=(proc,), daemon=True)
            thread.start()
            thread.join(6)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
    return found[0] if found else None


def hook_records(home):
    return runtime_records(home, "hooks")


def check_skills(home):
    try:
        rows = runtime_records(home, "skills")
    except (RuntimeError, OSError, ValueError):
        rows = None
    if rows is None:
        return False, "skills/list", "无法确认技能状态，请检查 Codex 版本"
    expected = home / "plugins/cache/quotadip/quotadip" / guard.VERSION / "skills"
    paths = {
        Path(x["path"]).resolve() for x in rows if x.get("enabled") and x.get("path")
    }
    missing = [
        n
        for n in ("qd-audit", "qd-handoff")
        if (expected / n / "SKILL.md").resolve() not in paths
    ]
    if missing:
        return (
            False,
            "skills/list",
            "Enable QuotaDip and check skills. / 请在 Codex 中启用 QuotaDip 并检查 "
            + ", ".join(missing),
        )
    return (
        True,
        "skills/list",
        "Audit and handoff enabled. / 用量分析和手动交接均已启用",
    )


def check_runtime(home, root):
    name = "hooks/list"
    try:
        records = hook_records(home)
    except (OSError, ValueError, RuntimeError):
        records = None
    if records is None:
        return (
            False,
            name,
            "Could not verify the Codex runtime. / 未验证：客户端未返回可用信息。请检查 Codex 版本及运行状态",
        )
    expected = guard.read(root / "plugins/quotadip/.codex-plugin/plugin.json").get(
        "version"
    )
    base = home / "quotadip"
    cfg = guard.settings(base)
    if cfg is None:
        return False, name, "Invalid settings. / 配置损坏，无法确认模式"
    mode = cfg["mode"] if (base / "settings.json").exists() else "basic"
    hooks = [
        x
        for x in records
        if x.get("pluginId") in ("quotadip@quotadip", AUTO + "@quotadip")
    ]
    events = desired_events(mode)
    if not events:
        return (
            (False, name, "Unexpected hooks. Run off. / 检测到残留事件，请运行 off")
            if hooks
            else (True, name, "Core · 0 automatic hooks / 0 个自动事件")
        )
    failed = []
    if len(hooks) != len(events) or any(
        x.get("pluginId") != AUTO + "@quotadip" for x in hooks
    ):
        failed.append("Hook count or source mismatch. / 未验证，事件数或来源不匹配")
    for event in sorted(events):
        rows = [x for x in hooks if x.get("eventName") == event]
        if len(rows) != 1:
            failed.append(event + " missing/duplicate")
        elif rows[0].get("enabled") is not True:
            failed.append(event + " disabled")
        elif rows[0].get("trustStatus") != "trusted":
            failed.append(event + " untrusted")
        elif expected not in Path(rows[0].get("sourcePath") or "").parts:
            failed.append(event + " version mismatch")
    if failed:
        return (
            False,
            name,
            ", ".join(failed)
            + ". Restart Codex and review Settings → Hooks. / 升级后重启并在 Settings → Hooks 审核。",
        )
    return (
        True,
        name,
        f"{len(events)}/{len(events)} enabled + trusted · " + str(expected),
    )


def check_activity(home):
    base = home / "quotadip"
    cfg = guard.settings(base)
    if cfg is None:
        return (
            False,
            "settings",
            "Invalid settings. Protection paused. / 配置损坏，已暂停存档和恢复。请修复 settings.json",
        )
    if cfg["mode"] == "basic":
        return True, "settings", "basic · 自动存档关闭"
    last = max(
        (
            x.get("checked", 0)
            for f in (base / "projects").glob("*/*/metrics.json")
            if not f.parent.is_symlink() and not f.parent.parent.is_symlink()
            for x in [_read_json_safe(f)]
            if x.get("version") == guard.VERSION and _is_number(x.get("checked"))
        ),
        default=0,
    )
    since = guard.read(base / "configured").get("activated", 0)
    if not last or (_is_number(since) and last < since):
        return (
            False,
            "activity",
            "No recent events. Review hooks and complete a project turn. / 未观测到当前版本事件。审核后在项目内正常对话，再运行 doctor",
        )
    return True, "activity", guard.VERSION + " · last " + _format_ts(last)


def run_doctor(home=None, root=ROOT, gui_path=GUI_PATH):
    """Probe the installed runtime and latest sample without printing transcript contents."""
    home, _ = _resolve_paths(home=home)
    root = Path(root)
    settings = home / "quotadip/settings.json"
    plugin_dir = home / "plugins/cache/quotadip"
    if not any(plugin_dir.glob("*/*/.codex-plugin/plugin.json")):
        removed = guard.read(settings.parent / "removed.json").get("removed")
        if (
            removed
            or not (home / "config.toml").exists()
            or "quotadip@quotadip"
            not in (home / "config.toml").read_text(errors="replace")
        ):
            text = "QuotaDip is not installed. Run python3 quotadip.py. / 尚未安装。运行 python3 quotadip.py"
            return dict(
                ok=bool(removed),
                exit_code=0 if removed else 1,
                checks=[(bool(removed), "installation", text)],
                output=text,
            )
    if (
        guard.read(settings).get("mode") == "basic"
        or not settings.exists()
        and not (settings.parent / "configured").exists()
    ):
        checks = [
            _check_plugin_cache(home, root),
            check_skills(home),
            check_runtime(home, root),
        ]
    else:
        checks = [
            _check_gui_python(gui_path),
            check_runtime(home, root),
            check_activity(home),
            _check_plugin_cache(home, root),
            _check_latest_rollout(home),
        ]
    all_ok = all(ok for ok, _, _ in checks)
    lines = ["QuotaDip doctor"]
    for ok, name, detail in checks:
        tag = "PASS" if ok else "FAIL"
        lines.append(f"  [{tag}] {name}: {detail}")
    return {
        "ok": all_ok,
        "exit_code": 0 if all_ok else 1,
        "checks": checks,
        "output": "\n".join(lines),
    }


CORE = "quotadip"
AUTO = "quotadip-autopilot"
MARKET = ".agents/plugins/marketplace.json"
MANIFEST = ".codex-plugin/plugin.json"


def cli_path():
    if os.environ.get("QD_CODEX"):
        return os.environ["QD_CODEX"]
    found = shutil.which("codex")
    if found:
        return found
    for app in ("ChatGPT", "Codex"):
        for suffix in ("codex-cli/bin/codex", "codex"):
            path = (
                Path("/Applications") / (app + ".app") / "Contents/Resources" / suffix
            )
            if os.access(path, os.X_OK):
                return str(path)
    raise RuntimeError(
        "Codex not found. Install the CLI or set QD_CODEX. / 找不到 Codex。请先安装 Codex CLI，或设置 QD_CODEX 指向可执行文件。"
    )


def codex(*args, optional=False):
    result = subprocess.run(
        [cli_path(), "plugin", *args], cwd=ROOT, capture_output=True, text=True
    )
    if result.returncode and not optional:
        raise RuntimeError(
            (result.stderr or result.stdout).strip()[-500:]
            or "Codex plugin command failed"
        )


def cached(home):
    found = {}
    for name in (CORE, AUTO):
        parent = home / "plugins/cache/quotadip" / name
        if parent.is_symlink() or parent.parent.is_symlink():
            raise RuntimeError("Unexpected plugin cache symlink")
        for d in parent.glob("*"):
            if d.is_symlink() or any(f.is_symlink() for f in d.rglob("*")):
                raise RuntimeError("Unexpected symlink in previous plugin")
            if (d / MANIFEST).is_file():
                if name in found:
                    raise RuntimeError(
                        "Multiple installed versions. Inspect plugin cache."
                    )
                found[name] = d
    return found


def desired_events(mode):
    return {"basic": set(), "smart": {"userPromptSubmit", "stop"}, "pro": EVENTS}[mode]


PRISTINE_RELEASES = {
    "34725d2494a390fa98c63bb82a7f46b7369802eee72737f53b964834b4ca3073",  # 0.6.0 basic
    "073c6c3409ae51c3ea7e3b9cba745b56f9551eff67f8d9493158c656d2cee814",  # 0.6.0 smart
    "964fc63be7139b4f7f8d004dcc5fda4209c3f4065e295f2059af026333172843",  # 0.6.0 pro
    "fc1705b2420b929237400e7b7c4168917f654361d28d3bb2022b65f4dd1baeb4",  # 0.7.0 basic
    "d9ce5e9950677968c55bcb47ef7f90c02c7304c99c932eb15d9c27d0cc904709",  # 0.7.0 smart
    "5f66cb772e71f2a16639d457d1e49e1c62e4ed2f62f58d6e6b47c6a8096bd768",  # 0.7.0 pro
}


def release_fingerprint(path):
    """Identify a complete, unmodified local distribution, including extra files."""
    if path.is_symlink() or not path.is_dir():
        return None
    tree = {}
    for f in sorted(path.rglob("*")):
        if f.is_symlink():
            return None
        if f.is_dir():
            if not any(f.iterdir()):
                return None
            continue
        if not f.is_file():
            return None
        if f.name == ".qd-receipt.json" and f.parent == path:
            continue
        tree[f.relative_to(path).as_posix()] = hashlib.sha256(
            f.read_bytes()
        ).hexdigest()
    return hashlib.sha256(json.dumps(tree, sort_keys=True).encode()).hexdigest()


def clean_releases(base, active):
    """Run only after a verified switch or removal. Never collect rollback packages."""
    if base.is_symlink():
        return
    for path in base.glob("release-*"):
        if (
            path == active
            or not re.fullmatch(r"release-[a-z0-9_]{8}", path.name)
            or path.is_symlink()
            or not path.is_dir()
        ):
            continue
        try:
            receipt = path / ".qd-receipt.json"
            if (
                not (path / MARKET).is_file()
                or not (path / "plugins" / CORE / MANIFEST).is_file()
            ):
                continue
            if receipt.exists() and set(guard.read(receipt)) != {"sha256"}:
                continue
            digest = release_fingerprint(path)
            if digest and (
                digest in PRISTINE_RELEASES
                or guard.read(receipt).get("sha256") == digest
            ):
                shutil.rmtree(path)
        except OSError:
            print(
                "Kept unavailable package / 已保留无法检查的安装包",
                path.name,
                file=sys.stderr,
            )


def stage(base, mode, previous=None):
    """Create a self-contained marketplace. Only opt-in builds get hook declarations."""
    import tempfile

    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = Path(
        tempfile.mkdtemp(prefix="rollback-" if previous else "release-", dir=base)
    )
    try:
        catalog = guard.read(ROOT / MARKET)
        if previous:
            catalog = {"name": CORE, "plugins": []}
            for name, source in previous.items():
                shutil.copytree(source, path / "plugins" / name)
                catalog["plugins"].append(entry(name))
        else:
            if (PLUGIN / "hooks").exists() or guard.read(PLUGIN / MANIFEST).get(
                "version"
            ) != guard.VERSION:
                raise RuntimeError("Incomplete or inconsistent Core source")
            shutil.copytree(
                PLUGIN,
                path / "plugins" / CORE,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
            )
            if mode != "basic":
                auto = path / "plugins" / AUTO
                guard.write(
                    auto / MANIFEST,
                    dict(
                        name=AUTO,
                        version=guard.VERSION,
                        description="Optional local QuotaDip protection · " + mode,
                        author={"name": "QuotaDip contributors"},
                        license="MIT",
                        interface={
                            "displayName": "QuotaDip Autopilot · " + mode.title(),
                            "shortDescription": "Optional local checkpoints and warnings",
                        },
                    ),
                )
                definitions = guard.read(ROOT / "autopilot/hooks.json")["hooks"]
                selected = {
                    k: v
                    for k, v in definitions.items()
                    if k[0].lower() + k[1:] in desired_events(mode)
                }
                if len(selected) != len(desired_events(mode)):
                    raise RuntimeError("Incomplete Autopilot source")
                guard.write(auto / "hooks/hooks.json", {"hooks": selected})
                shutil.copyfile(ROOT / "autopilot/guard.py", auto / "hooks/guard.py")
                catalog["plugins"].append(entry(AUTO))
        guard.write(path / MARKET, catalog)
        if not previous:
            guard.write(
                path / ".qd-receipt.json", dict(sha256=release_fingerprint(path))
            )
        return path
    except Exception:
        shutil.rmtree(path)
        raise


def entry(name):
    return dict(
        name=name,
        source=dict(source="local", path="./plugins/" + name),
        policy=dict(installation="AVAILABLE", authentication="ON_INSTALL"),
        category="Productivity",
    )


def detach(home):
    for name in reversed(list(cached(home))):
        codex("remove", name + "@quotadip")
    codex("marketplace", "remove", CORE, optional=True)


def attach(home, path):
    codex("marketplace", "add", str(path))
    for spec in guard.read(path / MARKET)["plugins"]:
        codex("add", spec["name"] + "@quotadip")
    if not matches(cached(home), path):
        raise RuntimeError("Cache mismatch. / Codex 缓存与安装包不一致")


def matches(installed, path):
    def files(root):
        return {
            p.relative_to(root): p.read_bytes()
            for p in root.rglob("*")
            if p.is_file() and p.suffix != ".pyc" and p.name != ".DS_Store"
        }

    sources = {p.name: p for p in (path / "plugins").iterdir()}
    return installed.keys() == sources.keys() and all(
        files(installed[n]) == files(sources[n]) for n in installed
    )


def install_checked(home, base, mode):
    installed = cached(home)
    cli_path()
    path = stage(base, mode)
    if matches(installed, path):
        shutil.rmtree(path)
        return False
    backup = stage(base, mode, installed) if installed else None
    try:
        detach(home)
        attach(home, path)
    except (OSError, RuntimeError) as error:
        try:
            detach(home)
            if backup:
                attach(home, backup)
        except Exception as failure:
            raise RuntimeError(f"自动恢复失败，请检查本地备份 {backup}") from failure
        shutil.rmtree(path)
        if backup:
            raise RuntimeError(
                f"Install failed. Previous plugins restored. / 安装失败，已恢复之前的插件。备份位于 {backup}。{error}"
            ) from error
        raise
    if backup:
        shutil.rmtree(backup)
    clean_releases(base, path)
    return True


def recent_pauses(base, cwd=None, now=None):
    now = time.time() if now is None else now
    cfg = guard.settings(base)
    if (
        not cfg
        or cfg["mode"] == "basic"
        or not (base / "settings.json").is_file()
        or (base / "removed.json").exists()
    ):
        return "Protection is off or unavailable. / 自动保护未启用或配置无效。"
    root = base / "projects"
    empty = "No eligible pauses. / 暂无可用暂停记录。"
    if root.is_symlink() or not root.is_dir():
        return empty
    target = Path(cwd).resolve() if cwd else None
    if target and guard.disabled(base, target):
        return "Project excluded. / 项目已排除。"
    exclusions = {p.name for p in (base / "disabled").glob("*")}
    items = []
    hidden = False
    for project in root.iterdir():
        if not project.is_dir() or project.is_symlink() or project.name in exclusions:
            continue
        if target and project.name != guard.key(str(target)):
            continue
        files = [f for f in project.glob("*/pause.json") if not f.parent.is_symlink()]
        if not files:
            continue
        superseded = {}
        active = {
            c["id"]: guard.ticket(c)
            for c in guard.find_candidates(project, None, now, cfg, superseded)
        }
        for f in files:
            rec = guard.read(f)
            at = rec.get("at")
            if not guard._is_num(at) or not 0 <= now - at < cfg["days"] * 86400:
                continue
            scope = rec.get("scope")
            if exclusions and not target:
                if (
                    not isinstance(scope, list)
                    or not scope
                    or not all(
                        isinstance(v, str) and re.fullmatch("[a-f0-9]{24}", v)
                        for v in scope
                    )
                ):
                    hidden = True
                    continue
                if exclusions.intersection(scope):
                    continue
            sid = f.parent.name
            pin = rec.get("ticket")
            if pin and pin == active.get(sid):
                text = "Resume last task #" + pin + " / 继续上次的工作 #" + pin
            elif sid in superseded and (not pin or pin == superseded[sid]):
                text = "Newer continuation available. Open it or choose again in a fresh chat. / 已有后续进度，请打开最新续接对话或在新对话重新选择。"
            else:
                text = "Checkpoint changed or expired. Check preview or handoff. / 摘录已更新或过期，请查看 preview 或交接文件。"
            items.append((at, _format_ts(at) + " · " + project.name[:8] + " · " + text))
    legacy = (
        "\nCheck older records with pauses --cwd PATH / 旧记录请指定项目目录查询。"
        if hidden
        else ""
    )
    if not items:
        return empty + legacy
    return (
        "Use a fresh chat in the same project. Filter with pauses --cwd PATH. / 在原项目新对话中使用口令，可按项目筛选。\n"
        + "\n".join(row for _, row in sorted(items, reverse=True)[:5])
        + legacy
        + "\nTo keep history, prefix with Continue in place, / 保留完整历史请在旧对话以「原线程继续，」开头重发。"
    )


def welcome(mode):
    if mode == "basic":
        return (
            "QuotaDip Core installed. Automatic protection is off. No extra approval required.\n"
            "Start a new chat and ask QuotaDip to analyze the last 7 days or save a handoff.\n"
            "QuotaDip Core 已安装 · 自动保护关闭，无需额外授权。\n"
            "打开 Codex 新对话，试试「用 QuotaDip 分析最近 7 天的用量」或「用 QuotaDip 保存当前进度」。"
        )
    n = len(desired_events(mode))
    return (
        f"QuotaDip Autopilot · {mode.title()} installed / 已安装。\n"
        f"Restart Codex, review {n} hooks in Settings → Hooks, complete a project turn and run python3 quotadip.py doctor.\n"
        "Large idle submissions can pause. Use menu 7 to retrieve a recovery code.\n"
        f"重启 Codex，在 Settings → Hooks 查看并按需信任 {n} 个事件。\n"
        "长间隔、大输入时会自动暂停。管理菜单选 7 可找回恢复口令。\n"
        "授权后在项目中正常对话一次，打开「管理 QuotaDip」选 5 或运行 python3 quotadip.py doctor。"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        nargs="?",
        default="install",
        help="Install Core by default. Use protect for Smart, pro for Pro, off for Core. / 默认安装基础版。protect 开启 Smart，pro 开启进阶保护，off 关闭保护，report 生成本地报告。",
        choices=[
            "pauses",
            "protect",
            "pro",
            "off",
            "install",
            "mode",
            "status",
            "report",
            "remove",
            "preview",
            "roles",
            "purge",
            "doctor",
            "exclude",
            "include",
            "retention",
        ],
    )
    parser.add_argument("--mode", choices=["basic", "smart", "pro"])
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--thread")
    parser.add_argument("--cwd")
    parser.add_argument("--ticket")
    parser.add_argument("--role")
    parser.add_argument("--older-than", type=int, dest="older_than")
    parser.add_argument("--yes", action="store_true")
    opts = parser.parse_args(argv)
    if sys.version_info < (3, 9):
        parser.error("Python 3.9+ required. / 请使用 Python 3.9 或更新版本")
    if opts.action in ("protect", "pro", "off"):
        if opts.mode:
            parser.error("Pick one mode. / 请选择一个模式")
        opts.mode = {"protect": "smart", "pro": "pro", "off": "basic"}[opts.action]
        opts.action = "mode"
    if opts.days < 1:
        parser.error("--days must be positive")

    home, base = _resolve_paths()

    if base.is_symlink():
        parser.error("Refusing symlink data root")
    if opts.action == "retention":
        if (
            not opts.cwd
            or opts.older_than is None
            or not 0 <= opts.older_than <= 3650
            or not opts.yes
        ):
            parser.error("Specify --cwd PATH --older-than 1..3650 (0 to disable) --yes")
        target = Path(opts.cwd).resolve()
        guard.write(
            base / "retention" / guard.key(str(target)), {"days": opts.older_than}
        )
        print("Local excerpt retention in days (0=off):", opts.older_than, target)
        return 0
    if opts.action in ("exclude", "include"):
        target = Path(opts.cwd or os.getcwd()).resolve()
        marker = base / "disabled" / guard.key(str(target))
        if opts.action == "exclude":
            guard.write(marker, {"disabled": True})
        else:
            marker.unlink(missing_ok=True)
        print(
            "Automatic storage and resume:",
            "disabled" if guard.disabled(base, target) else "allowed by project",
            target,
        )
        return 0
    if opts.action == "pauses":
        print(recent_pauses(base, opts.cwd))
        return 0
    if opts.action == "roles":
        try:
            print(role_report(base, opts.cwd, opts.ticket, opts.role))
        except ValueError as err:
            parser.error(str(err))
        return 0
    if opts.action == "preview":
        print(preview_project(base, cwd=opts.cwd))
        return 0
    if opts.action == "purge":
        if opts.older_than is None or opts.older_than <= 0:
            parser.error("--older-than must be a positive integer")
        result = purge_sessions(
            base, older_than=opts.older_than, cwd=opts.cwd, yes=opts.yes
        )
        print(result["output"])
        return 0
    if opts.action == "doctor":
        result = run_doctor(home=home, root=ROOT, gui_path=GUI_PATH)
        print(result["output"])
        return result["exit_code"]
    if opts.action == "report":
        args = ["--thread", opts.thread] if opts.thread else ["--all"]
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(PLUGIN / "skills/qd-audit/scripts/audit.py"),
                *args,
                "--days",
                str(opts.days),
                "--html",
                str(base / "report.html"),
            ],
            check=True,
        )
        return 0
    if opts.action == "remove":
        detach(home)
        if cached(home):
            raise RuntimeError("Uninstall incomplete / 卸载未完成")
        guard.write(base / "removed.json", dict(removed=True))
        clean_releases(base, None)
        print(
            "Uninstalled. Restart Codex. Local data retained. / 已卸载。重启 Codex 后生效，已保留本地数据",
            base,
        )
        return 0
    settings = base / "settings.json"
    cfg = guard.settings(base)
    if cfg is None:
        if opts.action == "mode" and opts.mode:
            if settings.is_file() and not settings.is_symlink():
                shutil.copyfile(
                    settings,
                    base / ("invalid-settings-" + str(time.time_ns()) + ".bak"),
                )
            cfg = guard.DEFAULT.copy()
        else:
            parser.error(
                "Settings invalid. Automatic storage paused. Check settings.json or run mode --mode basic"
            )
    if opts.action in ("install", "mode"):
        if opts.action == "mode" and not opts.mode:
            parser.error("choose --mode basic, smart or pro")
        current = cached(home)
        active = AUTO in current or (
            CORE in current and (current[CORE] / "hooks/hooks.json").is_file()
        )
        mode = opts.mode or (cfg["mode"] if settings.is_file() and active else "basic")
        if mode != "basic" and os.name == "nt":
            parser.error(
                "Automatic protection needs macOS or Linux. / 自动保护需要 macOS 或 Linux 和 Python 3.9+"
            )
        if settings.is_symlink() or (base / "configured").is_symlink():
            parser.error("Refusing symlink settings")
        changed = install_checked(home, base, mode)
        (base / "removed.json").unlink(missing_ok=True)
        if (
            changed
            or cfg.get("mode") != mode
            or not settings.exists()
            or not (base / "configured").is_file()
        ):
            cfg["mode"] = mode
            guard.write(settings, cfg)
            guard.write(
                base / "configured",
                {"version": guard.VERSION, "activated": time.time()},
            )
        if mode == "basic":
            ok, _, detail = check_skills(home)
            if not ok:
                print(
                    "Core files written. Restart and run doctor. / 已写入 Core 文件。"
                    + detail
                    + "，重启 Codex 后在管理菜单选 5 复查。"
                )
                return 1
        print(welcome(mode))
        if mode == "basic":
            print(
                "Restart Codex if the skills are missing. / 若新对话中未找到 QuotaDip，请重启 Codex。"
            )
        return 0
    if CORE not in cached(home):
        print(
            "Not installed. Run python3 quotadip.py. / 尚未安装。运行 python3 quotadip.py"
        )
    elif not settings.exists() or cfg["mode"] == "basic":
        print(welcome("basic"))
    else:
        print(check_runtime(home, ROOT)[2])
        print(format_status(base, cfg=cfg))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"QuotaDip · {error}")
