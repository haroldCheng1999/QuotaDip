"""Review this checkout before running. Real client, local responses, disposable homes."""

import hashlib
from http.server import HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone, timedelta

from compare import Endpoint, ROOT


def walkthrough(mode, server, root):
    cli = os.getenv("QD_TEST_CLI") or shutil.which("codex")
    home = root / "Codex Home"
    home.mkdir()
    project = root / "测试项目 First"
    project.mkdir()
    base = home / "quotadip"
    env = dict(
        os.environ,
        HOME=str(root),
        CODEX_HOME=str(home),
        QD_CODEX=cli,
        NO_PROXY="127.0.0.1,localhost",
        no_proxy="127.0.0.1,localhost",
    )
    for key in (
        "CODEX_THREAD_ID",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "CODEX_API_KEY",
    ):
        env.pop(key, None)

    def run(*args, stdin="", code=0):
        p = subprocess.run(
            args,
            env=env,
            cwd=project,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert p.returncode == code, (p.returncode, p.stdout[-500:], p.stderr[-500:])
        return p.stdout + p.stderr

    def manage(*args, code=0):
        return run(sys.executable, "-I", "-B", ROOT / "quotadip.py", *args, code=code)

    def menu(num, code=0):
        return run(ROOT / "管理 QuotaDip.command", stdin=str(num) + "\n", code=code)

    def send(text, reply="RESULT-OTHER", tid=None, count=1):
        server.reply = reply
        before = len(server.requests)
        # Only the reviewed plugin in this disposable home can run.
        exe = list(
            (home / "plugins/cache/quotadip/quotadip-autopilot").glob(
                "*/hooks/guard.py"
            )
        )
        assert (
            len(exe) == 1
            and exe[0].read_bytes() == (ROOT / "autopilot/guard.py").read_bytes()
        )
        result = run(
            cli,
            "exec",
            *(["resume"] if tid else ["-s", "read-only"]),
            "--skip-git-repo-check",
            "--json",
            "--dangerously-bypass-hook-trust",
            "-m",
            "gpt-5.4",
            "-c",
            'model_provider="stub"',
            "-c",
            'model_providers.stub={name="stub",base_url="http://127.0.0.1:%s/v1",wire_api="responses",request_max_retries=0,stream_max_retries=0}'
            % server.server_port,
            *([tid] if tid else []),
            text,
        )
        assert len(server.requests) - before == count, (text, result[-350:])
        body = json.dumps(server.requests[-1], ensure_ascii=False) if count else ""
        return json.loads(result.splitlines()[0])["thread_id"], body

    def age(tid):
        f = next(home.glob("sessions/**/*" + tid + ".jsonl"))
        lines = f.read_text().splitlines()
        for i, line in enumerate(lines):
            rec = json.loads(line)
            p = rec["payload"]
            if p.get("type") == "token_count" and p.get("info"):
                rec["timestamp"] = (
                    (datetime.now(timezone.utc) - timedelta(minutes=65))
                    .isoformat()
                    .replace("+00:00", "Z")
                )
                p["info"]["last_token_usage"].update(
                    input_tokens=54000, cached_input_tokens=300
                )
                lines[i] = json.dumps(rec)
        f.write_text("\n".join(lines) + "\n")

    def path(tid):
        return (
            base
            / "projects"
            / hashlib.sha256(str(project.resolve()).encode()).hexdigest()[:24]
            / hashlib.sha256(tid.encode()).hexdigest()[:24]
        )

    assert "Core installed" in manage()
    assert "Invalid" in menu(9, 2)
    assert "Choice" in menu("")
    print(mode, "installed", flush=True)
    assert "installed" in menu(2 if mode == "smart" else 3)
    assert len(list(base.glob("release-*"))) == 1
    assert "untrusted" in menu(5, 1)
    old, _ = send("Review UI", "DRAFT-UI")
    send("Verify the screen", "ALPHA-SCREEN", old)
    recent, _ = send(
        "新任务，迁移数据库" if mode == "smart" else "Prepare DB migration",
        "BETA-SCHEMA",
    )
    age(recent)
    send("never-forward", tid=recent, count=0)
    pause = json.loads((path(recent) / "pause.json").read_text())
    pin = pause["ticket"]
    assert pin and pin in menu(7)
    print(mode, "paused at defaults", flush=True)
    manage("exclude", "--cwd", str(project.parent))
    assert pin not in menu(7)
    assert pin not in manage("pauses", "--cwd", str(project))
    send("Resume last task #" + pin, count=0)
    _, ordinary = send("ordinary message")
    assert "BETA-SCHEMA" not in ordinary
    manage("include", "--cwd", str(project.parent))
    assert pin in menu(7)
    print(mode, "exclusion and re-enable passed", flush=True)
    tid, body = send("继续上次的工作，按计划执行")
    assert (
        "Multiple QuotaDip tasks" in body
        and "BETA-SCHEMA" not in body
        and "ALPHA-SCREEN" not in body
    )
    _, body = send("选 1" if mode == "smart" else "Choose 1", "BETA-DONE", tid)
    assert (
        "BETA-SCHEMA" in body
        and "ALPHA-SCREEN" not in body
        and "never-forward" not in body
    )
    assert (
        json.loads((path(tid) / "snapshot.json").read_text())["from_id"]
        == path(recent).name
    )
    send("Resume last task #" + pin, count=0)
    info = menu(7)
    assert "newer" in info.lower() and pin not in info and "BETA-DONE" not in info
    send("old-thread", tid=recent, count=0)
    assert "newer" in menu(7).lower()
    print(
        mode,
        "latest chosen, no other excerpts, old code blocked, successor indicated",
        flush=True,
    )
    project = root / "Small task"
    project.mkdir()
    send("one brief review", "GAMMA-BRIEF")
    prompt, body = send("Resume last task")
    assert "Choose 1" in body and "GAMMA-BRIEF" not in body
    _, body = send("Choose 1", tid=prompt)
    assert "GAMMA-BRIEF" in body and "BETA-SCHEMA" not in body
    before = {p: p.read_bytes() for p in (base / "projects").glob("*/*/snapshot.json")}
    assert before and "Uninstalled" in menu(6)
    info = menu(5)
    assert (
        "not installed" in info.lower()
        and "hooks/list" not in info
        and "activity" not in info
    )
    assert not list(base.glob("release-*"))
    assert "Core installed" in manage()
    assert "0 automatic hooks" in manage("doctor")
    assert all(p.read_bytes() == v for p, v in before.items())
    menu(6)
    assert not list(base.glob("release-*"))
    print(
        mode,
        "single short confirmation, clean uninstall and reinstall passed",
        flush=True,
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with HTTPServer(("127.0.0.1", 0), Endpoint) as server:
        server.requests = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for mode in ("smart", "pro"):
                with tempfile.TemporaryDirectory(prefix="QuotaDip recovery ") as d:
                    walkthrough(mode, server, Path(d).resolve())
        finally:
            server.shutdown()
