"""Opt-in integration test verifying idempotent upgrade from a previous local release tag.

Runs only in a disposable temporary CODEX_HOME with synthetic data. No model calls.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tree_digest(root):
    root = Path(root)
    if not root.exists():
        return {}
    digest = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            digest[rel] = ("symlink", os.readlink(p))
        elif p.is_dir():
            digest[rel] = ("dir", "")
        elif p.is_file():
            digest[rel] = ("file", hashlib.sha256(p.read_bytes()).hexdigest())
    return digest


def _cached_versions(home):
    cache_dir = home / "plugins" / "cache" / "quotadip" / "quotadip"
    if not cache_dir.is_dir():
        return []
    return sorted(
        entry.name
        for entry in cache_dir.iterdir()
        if entry.is_dir() and not entry.is_symlink()
    )


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")


def main(tag):
    cli = os.environ.get("QD_TEST_CLI") or shutil.which("codex")
    if not cli:
        raise RuntimeError("codex CLI not found")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        home = tmp_path / "home"
        home.mkdir()
        v020_zip = tmp_path / "v020.zip"
        v020_dir = tmp_path / "v020"
        v020_dir.mkdir()

        env = dict(
            os.environ,
            CODEX_HOME=str(home),
            QD_CODEX=cli,
            PATH=str(Path(cli).parent) + os.pathsep + os.environ["PATH"],
        )
        for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
            env.pop(k, None)

        ver = subprocess.run(
            [cli, "--version"], env=env, check=True, capture_output=True, text=True
        ).stdout.strip()
        print("CLI:", ver)

        # Export the selected tag cleanly via git archive.
        subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "archive",
                "--format=zip",
                f"--output={v020_zip}",
                tag,
            ],
            check=True,
        )
        with zipfile.ZipFile(v020_zip) as zf:
            zf.extractall(v020_dir)

        # Step 1: Install the selected version in Pro mode.
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(v020_dir / "quotadip.py"),
                "install",
                "--mode",
                "pro",
            ],
            cwd=v020_dir,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        assert _cached_versions(home) == [tag[1:]], _cached_versions(home)
        base = home / "quotadip"
        assert _read_json(base / "settings.json").get("mode") == "pro"

        # Step 2: Seed synthetic project data and snapshot config.toml.
        sess = base / "projects" / "synth_proj_01" / "synth_sess_01"
        _write_json(
            sess / "metrics.json",
            {"checked": 1736933200.0, "turns": 2, "max_input": 55000},
        )
        _write_json(
            sess / "snapshot.json",
            {
                "at": 1736933200.0,
                "start": 1736933100.0,
                "turns": 2,
                "max_input": 55000,
                "note": "synthetic_v020",
            },
        )
        _write_json(
            sess / "role-abc.json", {"at": 1736933150.0, "note": "synthetic_role"}
        )
        _write_json(base / "ready.json", {"at": 1736933100.0})
        projects_before = _tree_digest(base / "projects")
        file_count = sum(1 for kind, _ in projects_before.values() if kind == "file")

        cfg_path = home / "config.toml"
        cfg_before = cfg_path.read_text(encoding="utf8") if cfg_path.exists() else ""

        # Force an install failure after deregistration; previous package must work.
        broken = tmp_path / "broken"
        for part in (".agents", "plugins", "autopilot"):
            shutil.copytree(ROOT / part, broken / part)
        shutil.copy2(ROOT / "quotadip.py", broken / "quotadip.py")
        market = broken / ".agents/plugins/marketplace.json"
        market.write_text(
            market.read_text().replace('"./plugins/quotadip"', '"./plugins/absent"')
        )
        # Make the staged plugin differ even when testing a reinstall of the same tag.
        manifest = broken / "plugins/quotadip/.codex-plugin/plugin.json"
        manifest.write_text(manifest.read_text() + "\n")
        failed = subprocess.run(
            [sys.executable, "-B", str(broken / "quotadip.py"), "install"],
            env=env,
            cwd=broken,
            capture_output=True,
            text=True,
        )
        assert failed.returncode != 0
        assert _cached_versions(home) == [tag[1:]], failed.stderr[-700:]
        assert _tree_digest(base / "projects") == projects_before
        print("Induced failure: rollback OK")

        # Step 3: Upgrade in place from current checkout (no --mode flag).
        up = subprocess.run(
            [sys.executable, "-B", str(ROOT / "quotadip.py"), "install"],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        assert up.returncode == 0
        expected_ver = _read_json(
            ROOT / "plugins" / "quotadip" / ".codex-plugin" / "plugin.json"
        )["version"]
        assert _cached_versions(home) == [expected_ver], _cached_versions(home)
        cached_manifest = (
            home
            / "plugins"
            / "cache"
            / "quotadip"
            / "quotadip"
            / expected_ver
            / ".codex-plugin"
            / "plugin.json"
        )
        assert _read_json(cached_manifest)["version"] == expected_ver

        settings_after = _read_json(base / "settings.json")
        assert settings_after.get("mode") == "pro", settings_after
        assert settings_after.get("min_input") == 50000, settings_after
        assert settings_after.get("min_turns") == 2, settings_after
        assert _tree_digest(base / "projects") == projects_before

        cfg_after = cfg_path.read_text(encoding="utf8") if cfg_path.exists() else ""
        cfg_changed = cfg_before != cfg_after

        # Step 4: Re-run install a second time to verify idempotency.
        again = subprocess.run(
            [sys.executable, "-B", str(ROOT / "quotadip.py"), "install"],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        assert again.returncode == 0
        assert _cached_versions(home) == [expected_ver], _cached_versions(home)
        assert _read_json(base / "settings.json").get("mode") == "pro"
        assert _tree_digest(base / "projects") == projects_before

        print(f"Upgrade OK: {tag} -> {expected_ver}")
        print(f"Cached versions: {_cached_versions(home)}")
        print(f"Mode preserved: {settings_after.get('mode')}")
        print(f"Project files intact: {file_count}")
        print("Idempotent reinstall: OK")
        print(f"config.toml changed during upgrade: {cfg_changed}")

        assert (
            home
            / "plugins/cache/quotadip/quotadip-autopilot"
            / expected_ver
            / "hooks/hooks.json"
        ).is_file()
        subprocess.run(
            [sys.executable, "-B", str(ROOT / "quotadip.py"), "remove"],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
        )


if __name__ == "__main__":
    import argparse
    import re
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="A trusted local release tag such as v0.6.0")
    tag = parser.parse_args().tag
    if not re.fullmatch(r"v[0-9]+[.][0-9]+[.][0-9]+", tag):
        parser.error("Expected a local vX.Y.Z release tag")
    main(tag)
