"""Offline, read-only Codex token audit. Python 3.9+."""

import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from uuid import UUID


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def events(path):
    with path.open("rb") as stream:
        for line in stream:
            try:
                item = json.loads(line)
                payload = item.get("payload")
                if isinstance(payload, dict):
                    yield item, payload
            except (ValueError, AttributeError):
                continue  # partial final line in a live log


def rows(path):
    previous = None
    for event, p in events(path):
        if event.get("type") != "event_msg" or p.get("type") != "token_count":
            continue
        try:
            info = p["info"]
            usage = info["last_token_usage"]
            total = (info.get("total_token_usage") or {}).get("total_tokens")
            n, c = usage["input_tokens"], usage["cached_input_tokens"]
            t = stamp(event["timestamp"])
            if not (type(n) is int and type(c) is int and 0 <= c <= n and n):
                continue
            if total is not None and total == previous:
                continue
            previous = total
            yield t, n, c
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
            continue


def stats(items):
    n = sum(x[1] for x in items)
    c = sum(x[2] for x in items)
    return dict(
        records=len(items),
        inputs=n,
        uncached=n - c,
        hit_pct=round(100 * c / n, 2) if n else None,
    )


def analyze(data, start, end, gap):
    first, follow, agents = [], [], []
    for label, items in data.items():
        prev = None
        after = False
        selected = []
        for row in sorted(items):
            t, n, c = row
            if t >= end:
                break
            if t >= start:
                selected.append(row)
                if prev is not None and t - prev >= gap:
                    first.append(row)
                    after = True
                elif after:
                    follow.append(row)
            prev = t
        if selected:
            agents.append(
                dict(agent=label, last_input=selected[-1][1], **stats(selected))
            )
    return dict(agents=agents, after_gap=stats(first), subsequent=stats(follow))


def audit(root, target, start, end, gap):
    catalog = {}
    skipped = 0
    for path in sorted(root.rglob("rollout-*.jsonl")):
        try:
            if path.is_symlink() or path.stat().st_mtime < start:
                continue
            event, meta = next(events(path))
            if event.get("type") != "session_meta":
                raise ValueError()
            ident = str(UUID(meta["id"]))
            catalog[ident] = (path, meta.get("parent_thread_id"))
        except (
            OSError,
            StopIteration,
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
        ):
            skipped += 1
    ids = list(catalog) if not target else [target]
    if target:
        for ident in ids:
            ids.extend(
                k
                for k, (_, parent) in catalog.items()
                if parent == ident and k not in ids
            )
    data = {}
    for index, ident in enumerate(ids, 1):
        if ident in catalog:
            try:
                data[f"A{index}"] = list(rows(catalog[ident][0]))
            except OSError:
                skipped += 1
    report = analyze(data, start, end, gap)
    report["unreadable_files"] = skipped
    return report


def dashboard(result, path, start, end, gap):
    import tempfile
    import os

    agents = sorted(result["agents"], key=lambda x: -x["uncached"])
    total = sum(a["uncached"] for a in agents)
    first, later = result["after_gap"], result["subsequent"]

    def percent(row):
        return "—" if row["hit_pct"] is None else f"{row['hit_pct']:.2f}%"

    content = ""
    for a in agents:
        share = 100 * a["uncached"] / max(total, 1)
        content += f"""<tr><td>{a["agent"]}</td><td>{a["records"]:,}</td><td>{a["inputs"]:,}</td>
        <td>{percent(a)}</td><td>{a["uncached"]:,}</td><td><meter value="{share}" max="100"></meter> {share:.1f}%</td></tr>"""
    msg = "没有足够的间隔样本 · Insufficient gap data"
    if first["records"]:
        msg = (
            "间隔后命中率偏低，长任务暂停前可先交接 · Low reuse after gaps"
            if first["hit_pct"] < 50
            else "间隔后加权命中率 ≥ 50% · Check individual threads for outliers"
        )
    empty = (
        ""
        if agents
        else "<p>这个时间段还没有可用记录。完成一次 Codex 对话后再生成报告，或扩大时间范围。No matching usage records.</p>"
    )
    html = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
    <title>QuotaDip · Local report</title><style>
    body{{margin:5vw auto;padding:0 5%;max-width:980px;color:#172d35;background:#f5f6f2;font:15px/1.6 system-ui}}
    header,section{{display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px}}
    header{{font-weight:700;letter-spacing:.06em}}section{{margin:22px 0}}
    article{{background:white;padding:22px;border-radius:14px;flex:1;min-width:190px}}
    b{{display:block;font-size:34px;color:#006754}}small,p{{color:#4c6568}}aside{{background:#deece6;padding:16px;border-radius:10px}}
    div{{overflow:auto}}table{{width:100%;white-space:nowrap;border-collapse:collapse;text-align:right}}
    td,th{{padding:12px 9px;border-bottom:1px solid #ccd7d5;font-variant-numeric:tabular-nums}}
    td:first-child,th:first-child{{text-align:left}}meter{{accent-color:#007562;width:75px}}
    </style><header>QuotaDip <span>LOCAL &nbsp; / &nbsp; {len(agents)} SESSIONS</span></header>
    <h1>输入用量分析 · Input usage</h1>{empty}
    <p>{datetime.fromtimestamp(start):%Y-%m-%d %H:%M:%S} — {datetime.fromtimestamp(end):%Y-%m-%d %H:%M:%S} · Local time</p>
    <section><article>未缓存输入 · Uncached<b>{total:,}</b>{sum(a["records"] for a in agents)} records</article>
    <article>间隔后首次 · First hit rate<b>{percent(first)}</b>{first["records"]} records</article>
    <article>后续 · Later hit rate<b>{percent(later)}</b>{later["records"]} records</article></section>
    <aside>{msg}</aside><h2>未缓存输入排行 · By session</h2>
    <div><table><tr><th>会话 ID</th><th>记录 N</th><th>输入 Input</th><th>命中 Hit</th><th>未缓存 Uncached</th><th>占比 Share</th></tr>
    {content}</table></div><p>按输入量加权。间隔阈值 {gap} min · {result["unreadable_files"]} unreadable files.
    区间中首次满足间隔之前的记录仅计入会话总量。<br>Local observations only. No billing attribution or expiry inference.</p>"""
    target = Path(path)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=target.parent, mode="w", encoding="utf8", delete=False
    ) as f:
        f.write(html)
    os.replace(f.name, target)
    print(target.resolve())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--thread", help="UUID or codex://threads/UUID, including descendants"
    )
    mode.add_argument("--all", action="store_true", help="all recent local sessions")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--since", help="ISO 8601, local time unless offset supplied")
    parser.add_argument("--minutes", type=int, help="window length from --since")
    parser.add_argument("--gap", type=int, default=60, help="gap filter in minutes")
    parser.add_argument("--html")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if min(args.days, args.gap) < 1 or (
        args.minutes is not None and (not args.since or args.minutes < 1)
    ):
        parser.error("Use positive intervals and specify --since with --minutes.")
    try:
        target = (
            str(UUID(args.thread.rstrip("/").split("/")[-1])) if args.thread else None
        )
        now = datetime.now()
        start = (
            stamp(args.since)
            if args.since
            else (now - timedelta(days=args.days)).timestamp()
        )
        end = start + args.minutes * 60 if args.minutes else now.timestamp()
    except (ValueError, OverflowError):
        parser.error("Invalid thread UUID or date range.")
    root = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    result = audit(root, target, start, end, args.gap * 60)
    if args.html:
        if result["agents"]:
            print(
                "本地会话 / Sessions %d · 未缓存输入 / Uncached %s tokens"
                % (
                    len(result["agents"]),
                    format(sum(a["uncached"] for a in result["agents"]), ","),
                )
            )
        else:
            print(
                "No usage yet. Complete a turn or widen the date range. / 这个时间段还没有可用记录。完成一次 Codex 对话后再生成报告，或扩大时间范围。"
            )
        dashboard(result, args.html, start, end, args.gap)
    elif args.json:
        print(json.dumps(result, indent=2))
    else:
        print("QuotaDip  /  Local input tokens  /  Gap >= %d min" % args.gap)
        print("Group          Records       Input    Uncached    Cache hit")
        for row in result["agents"] + [
            dict(agent=k, **result[k]) for k in ("after_gap", "subsequent")
        ]:
            pct = "-" if row["hit_pct"] is None else str(row["hit_pct"]) + "%"
            print(
                "{agent:14}{records:8,}{inputs:12,}{uncached:12,}".format(**row)
                + pct.rjust(13)
            )
        for row in result["agents"]:
            print("{agent} last input: {last_input:,}".format(**row))
        if result["unreadable_files"]:
            print("Unreadable files:", result["unreadable_files"])
        if not result["agents"]:
            print("No matching records. Check the time range, thread and log access.")
        print("Observed reuse only. Gap does not imply expiry. No billing estimate.")


if __name__ == "__main__":
    main()
