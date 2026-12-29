"""Exercise the public entry points with a real Codex CLI and no hook trust override."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import HTTPServer

from compare import Endpoint

ROOT = Path(__file__).resolve().parents[1]


def main():
    cli = os.environ.get("QD_TEST_CLI") or shutil.which("codex")
    if not cli:
        raise RuntimeError("Codex required")
    with (
        tempfile.TemporaryDirectory(prefix="QuotaDip 初次使用 ") as tmp,
        HTTPServer(("127.0.0.1", 0), Endpoint) as server,
    ):
        project = Path(tmp) / "第一个项目"
        project.mkdir()
        home = Path(tmp) / "Codex Home"
        home.mkdir()
        base = home / "quotadip"
        env = dict(
            os.environ,
            CODEX_HOME=str(home),
            QD_CODEX=cli,
            NO_PROXY="127.0.0.1,localhost",
            no_proxy="127.0.0.1,localhost",
        )
        for key in (
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "CODEX_API_KEY",
            "CODEX_THREAD_ID",
        ):
            env.pop(key, None)
        server.requests = []
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def run(*cmd, stdin="", rc=0):
            result = subprocess.run(
                cmd,
                input=stdin,
                env=env,
                cwd=project,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != rc:
                raise AssertionError((result.stdout + result.stderr)[-1300:])
            return result.stdout

        def manage(*args, rc=0):
            return run(sys.executable, "-I", "-B", ROOT / "quotadip.py", *args, rc=rc)

        def menu(choice):
            if sys.platform == "darwin":
                return run(ROOT / "管理 QuotaDip.command", stdin=str(choice) + "\n")
            return manage({2: "protect", 3: "pro", 4: "off", 6: "remove"}[choice])

        def start():
            return (
                run(ROOT / "安装 QuotaDip.command")
                if sys.platform == "darwin"
                else manage()
            )

        def chat(message):
            run(
                cli,
                "exec",
                "--skip-git-repo-check",
                "--json",
                "-m",
                "gpt-5.4",
                "-c",
                'model_provider="stub"',
                "-c",
                'model_providers.stub={name="stub",base_url="http://127.0.0.1:%s/v1",wire_api="responses",request_max_retries=0,stream_max_retries=0}'
                % server.server_port,
                message,
            )
            assert len(server.requests) == 1
            body = json.dumps(server.requests.pop(), ensure_ascii=False)
            assert all(skill in body for skill in ("qd-audit", "qd-handoff")), body[
                -500:
            ]
            assert not (base / "projects").exists()
            return body

        print(run(cli, "--version").strip(), flush=True)
        msg = start()
        assert "无需额外授权" in msg and "Hooks" not in msg and "7 天" in msg
        assert "0 个自动事件" in manage("doctor")
        assert "没有可用记录" in manage("report")
        assert "没有可用记录" in (base / "report.html").read_text()
        assert not list((home / "plugins/cache/quotadip/quotadip").glob("*/hooks"))
        config = (home / "config.toml").read_bytes()
        assert start() == msg and (home / "config.toml").read_bytes() == config
        print("PASS fresh install, 0 hooks, empty report, repeat install", flush=True)
        chat("用 QuotaDip 分析最近 7 天的用量")
        audit = next(
            (home / "plugins/cache/quotadip/quotadip").glob(
                "*/skills/qd-audit/scripts/audit.py"
            )
        )
        result = json.loads(run(sys.executable, "-I", "-B", audit, "--all", "--json"))
        assert sum(a["inputs"] for a in result["agents"]) == 1000, result
        assert "1,000" in manage("report")
        if sys.platform == "darwin":
            # Capture the open target without starting a browser on the tester's desktop.
            opener = project / "open"
            opener.write_text('#!/bin/sh\nprintf "%s" "$1" > "$CODEX_HOME/opened"\n')
            opener.chmod(0o700)
            env["PATH"] = str(project) + os.pathsep + env["PATH"]
            assert "1,000" in menu(1)
            assert (
                Path((home / "opened").read_text()).resolve()
                == (base / "report.html").resolve()
            )
            menu(5)
        assert "When the user explicitly requests overall usage" in chat(
            "$quotadip:qd-audit 分析最近 7 天的用量"
        )
        report = (base / "report.html").read_text()
        assert (
            "1,000" in report
            and "QD-RIVER" not in report
            and "用 QuotaDip" not in report
        )
        print(
            "PASS skills visible in real CLI input, installed audit and HTML match local fixture",
            flush=True,
        )
        for choice, n in [(2, 2), (3, 5)]:
            assert f"{n} 个事件" in menu(choice)
            info = manage("doctor", rc=1)
            assert (
                info.count(" untrusted") == n
                and "missing/duplicate" not in info
                and "来源不匹配" not in info
            ), info
            chat("继续上次的工作")
            assert "未缓存输入" in manage("report")
            print(
                f"PASS {n} untrusted, no automatic storage, reports still usable",
                flush=True,
            )
        assert "无需额外授权" in menu(4)
        assert "0 个自动事件" in manage("doctor")
        body = chat("$quotadip:qd-handoff 用 QuotaDip 保存当前进度")
        assert "Store one concise Markdown" in body
        print("PASS explicit handoff skill loaded", flush=True)
        assert not list(
            (home / "plugins/cache/quotadip/quotadip-autopilot").glob("*/hooks")
        )
        menu(3)
        menu(6)
        assert "尚未安装" in manage("status")
        assert (base / "report.html").exists()
        assert start() == msg and "0 个自动事件" in manage("doctor")
        menu(6)
        print(
            "PASS off, Core remains, uninstall, report retained, reinstall defaults to Core",
            flush=True,
        )
        server.shutdown()


if __name__ == "__main__":
    main()
