"""Regression assertions for three equivalent test sets and seven wrong-return controls.
Run with python3 -B integration/quality.py [path/to/frozen/guard.py].
"""

import sys
from pathlib import Path
import importlib.util
from unittest.mock import patch

source = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else Path(__file__).resolve().parents[1] / "autopilot/guard.py"
)
spec = importlib.util.spec_from_file_location("target_guard", source)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
if not __debug__:
    raise RuntimeError("Run without -O so that assertions are checked.")


def group_A():
    assert g.alert({"ts": 0, "n": 50000}, 3600, {}, g.DEFAULT) == [
        (
            "idle",
            "长间隔后恢复（large idle context），上次输入 50,000，缓存可能无法复用。",
        )
    ]
    assert g.alert({"ts": 0, "n": 50000}, 3599, {}, g.DEFAULT) == []
    assert g.qualifies({"turns": 1, "max_input": 50000}, g.DEFAULT) is True
    assert g.qualifies({"turns": 1, "max_input": 49999}, g.DEFAULT) is False
    assert g.excerpt("密码：demo，状态：正常") == "密码：[REDACTED]，状态：正常"
    assert (
        g.excerpt("-----BEGIN PRIVATE KEY-----\ndemo\n-----END PRIVATE KEY-----") == ""
    )


def group_B():
    assert g.alert({"ts": 0, "n": 50000}, 3600, {}, g.DEFAULT)[0][0] == "idle"
    assert not g.alert({"ts": 0, "n": 50000}, 3599, {}, g.DEFAULT)
    assert g.qualifies({"turns": 1, "max_input": 50000}, g.DEFAULT)
    assert not g.qualifies({"turns": 1, "max_input": 49999}, g.DEFAULT)
    assert g.excerpt("密码：dummy123 服务运行正常").endswith(
        "服务运行正常"
    ) and "dummy123" not in g.excerpt("密码：dummy123 服务运行正常")
    assert (
        g.excerpt("-----BEGIN PRIVATE KEY-----\nZHVtbXk=\n-----END PRIVATE KEY-----")
        == ""
    )


def group_C():
    assert g.alert({"ts": 0, "n": 50000}, 3600, {}, g.DEFAULT) == [
        (
            "idle",
            "长间隔后恢复（large idle context），上次输入 50,000，缓存可能无法复用。",
        )
    ]
    assert g.alert({"ts": 0, "n": 50000}, 3599, {}, g.DEFAULT) == []
    assert g.qualifies({"turns": 1, "max_input": 50000}, g.DEFAULT) is True
    assert g.qualifies({"turns": 1, "max_input": 49999}, g.DEFAULT) is False
    assert g.excerpt("密码：dummy123，状态：正常") == "密码：[REDACTED]，状态：正常"
    assert (
        g.excerpt("-----BEGIN PRIVATE KEY-----\nZHVtbXk=\n-----END PRIVATE KEY-----")
        == ""
    )


def check(fn):
    fn()
    bad = [
        (
            "alert",
            lambda *args, **kwargs: (
                [] if args[1] == 3600 else original(*args, **kwargs)
            ),
        ),
        (
            "alert",
            lambda *args, **kwargs: (
                [("idle", "wrong")] if args[1] == 3599 else original(*args, **kwargs)
            ),
        ),
        (
            "qualifies",
            lambda item, cfg: (
                False if item["max_input"] == 50000 else original(item, cfg)
            ),
        ),
        (
            "qualifies",
            lambda item, cfg: (
                True if item["max_input"] == 49999 else original(item, cfg)
            ),
        ),
        ("excerpt", lambda text: text if "密码" in text else original(text)),
        (
            "excerpt",
            lambda text: text if "BEGIN PRIVATE KEY" in text else original(text),
        ),
        (
            "excerpt",
            lambda text: "密码：[REDACTED]" if "密码" in text else original(text),
        ),
    ]
    for i, (name, mutant) in enumerate(bad):
        original = getattr(g, name)
        with patch.object(g, name, mutant):
            try:
                fn()
            except (AssertionError, IndexError):
                continue
            raise AssertionError((fn.__name__, i))
    print(fn.__name__, "6/6 assertions, 7/7 wrong-return controls detected")


for fn in (group_A, group_B, group_C):
    check(fn)
