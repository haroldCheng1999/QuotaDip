"""Real Codex client with a local counting endpoint in a disposable test home only."""

from pathlib import Path
from http.server import HTTPServer
import os, shutil, subprocess, sys, tempfile, threading, json
from compare import Endpoint, MARKER, ROOT


def main():
    cli = os.getenv("QD_TEST_CLI") or shutil.which("codex")
    with (
        tempfile.TemporaryDirectory() as tmp,
        HTTPServer(("127.0.0.1", 0), Endpoint) as server,
    ):
        home = Path(tmp) / "home"
        home.mkdir()
        project = Path(tmp) / "project"
        project.mkdir()
        env = dict(
            os.environ,
            CODEX_HOME=str(home),
            QD_CODEX=cli,
            NO_PROXY="127.0.0.1",
            no_proxy="127.0.0.1",
        )
        for k in (
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "CODEX_API_KEY",
            "CODEX_THREAD_ID",
        ):
            env.pop(k, None)
        server.requests = []
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def run(*args):
            return subprocess.run(
                args,
                cwd=project,
                env=env,
                check=True,
                timeout=50,
                capture_output=True,
                text=True,
            ).stdout

        print(run(cli, "--version").strip())
        run(sys.executable, "-I", "-B", ROOT / "quotadip.py", "pro")
        cfg = home / "quotadip/settings.json"
        cfg.write_text(json.dumps(dict(mode="pro", gap=0, large=1, min_input=1)))

        def chat(prompt, expected, thread=None):
            args = ["resume"] if thread else ["-s", "read-only"]
            before = len(server.requests)
            output = run(
                cli,
                "exec",
                *args,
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
                *([thread] if thread else []),
                prompt,
            )
            assert len(server.requests) - before == expected, (prompt, output[-600:])
            rows = [json.loads(l) for l in output.splitlines()]
            if not expected:
                assert all(
                    o["usage"]["input_tokens"] == 0
                    for o in rows
                    if o.get("type") == "turn.completed"
                )
            return next(
                r["thread_id"] for r in rows if r.get("type") == "thread.started"
            )

        tid = chat("seed-private-history-line", 1)
        snap = next(home.glob("quotadip/projects/*/*/snapshot.json"))
        before = snap.read_bytes()
        chat("继续上次的工作，sentinel-never-send", 0, tid)
        chat("继续", 0, tid)
        pause = json.loads((snap.parent / "pause.json").read_text())
        assert pause["ticket"] and before == snap.read_bytes()
        print("PASS repeated high-risk submit: 0 model calls, snapshot unchanged")
        chat("继续上次的工作 #" + pause["ticket"], 1)
        body = json.dumps(server.requests[-1], ensure_ascii=False)
        assert MARKER in body and "seed-private-history-line" not in body
        print("PASS pinned recovery: 1 call, handoff only")
        chat("继续上次的工作 #000000000000", 0)
        chat("原线程继续，确认保留历史", 1, tid)
        body = json.dumps(server.requests[-1], ensure_ascii=False)
        assert "seed-private-history-line" in body and "sentinel-never-send" not in body
        print(
            "PASS stale code blocked, explicit override: 1 call, rejected prompt absent"
        )
        server.shutdown()


if __name__ == "__main__":
    main()
