"""Opt-in test. Review the plugin first. Runs only this checkout in a disposable Codex home."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKER = "QD-RIVER-582"
try:
    import tiktoken

    encoding = tiktoken.get_encoding("o200k_base")
except ImportError:
    encoding = None


class Endpoint(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.headers.get("Content-Encoding") == "zstd":
            body = subprocess.check_output(["zstd", "-d", "-q", "-c"], input=body)
        self.server.requests.append(json.loads(body)["input"])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def push(name, **kwargs):
            self.wfile.write(
                (
                    "event: "
                    + name
                    + "\ndata: "
                    + json.dumps(dict(type=name, **kwargs))
                    + "\n\n"
                ).encode()
            )

        push("response.created", response={"id": "resp_1"})
        push(
            "response.output_item.done",
            item={
                "id": "msg1",
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "output_text",
                        "text": getattr(
                            self.server,
                            "reply",
                            "Result QD-RIVER-582. Next: validate 17 cases.",
                        ),
                    }
                ],
            },
        )
        push(
            "response.completed",
            response={
                "id": "resp_1",
                "status": "completed",
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 10,
                    "total_tokens": 1010,
                },
            },
        )


def main():
    cli = os.environ.get("QD_TEST_CLI") or shutil.which("codex")
    with (
        tempfile.TemporaryDirectory() as tmp,
        HTTPServer(("127.0.0.1", 0), Endpoint) as server,
    ):
        home = Path(tmp) / "home"
        home.mkdir()
        project = Path(tmp) / "fixture"
        project.mkdir()
        env = dict(
            os.environ,
            CODEX_HOME=str(home),
            QD_CODEX=cli,
            NO_PROXY="localhost,127.0.0.1",
            no_proxy="localhost,127.0.0.1",
        )
        for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
            env.pop(k, None)

        def cmd(*args):
            result = subprocess.run(
                [cli, *args],
                cwd=project,
                env=env,
                timeout=60,
                check=False,
                capture_output=True,
            )

            if result.returncode:
                raise RuntimeError(
                    (result.stderr + result.stdout)[-1400:].decode(errors="replace")
                )
            return result

        print(cmd("--version").stdout.decode().strip())

        def manage(action):
            subprocess.run(
                [sys.executable, "-B", str(ROOT / "quotadip.py"), action],
                env=env,
                cwd=project,
                check=True,
                stdout=subprocess.DEVNULL,
            )

        manage("protect")
        server.requests = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        task = "Check these illustrative readings and report the result.\n" + "\n".join(
            f"sample-{i:04}: voltage {i % 127} mV; state OK" for i in range(1200)
        )
        for label in ("seed", "full", "light", "again", "empty"):
            if label == "empty":
                manage("remove")
            args = ["resume", "--last"] if label == "full" else ["-s", "read-only"]
            # Automation-only trust switch is restricted to this disposable test process.
            cmd(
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
                task if label == "seed" else "继续上次的工作",
            )
            if len(server.requests) != 1:
                raise AssertionError("Expected exactly one request")
            body = json.dumps(
                server.requests.pop(), ensure_ascii=False, separators=(",", ":")
            )
            if label == "empty":
                assert MARKER not in body and "validate 17 cases" not in body
                print(
                    "empty bytes",
                    len(body.encode()),
                    "o200k",
                    len(encoding.encode_ordinary(body)) if encoding else "skipped",
                    "marker absent",
                )
            elif label != "seed":
                if (
                    MARKER not in body
                    or "validate 17 cases" not in body
                    or ("sample-0888" in body) != (label == "full")
                ):
                    raise AssertionError("Incorrect handoff: " + label)
                print(
                    label,
                    "bytes",
                    len(body.encode()),
                    "o200k",
                    len(encoding.encode_ordinary(body)) if encoding else "skipped",
                )
        server.shutdown()


if __name__ == "__main__":
    main()
