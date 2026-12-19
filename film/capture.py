"""Run the real windtunnel CLI and save its colored output for the film (film/terminal.json).

uv run python film/capture.py
"""

import html
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSES = {"1;36": "cy", "2": "dim", "1;32": "gr", "1;31": "rd", "1": "b"}
SESSIONS = {
    "verify": "windtunnel verify",
    "naive": "windtunnel run examples/mechanisms/naive.py:NaiveOracle",
    "ci_hard": "windtunnel ci examples/mechanisms/hardened.py:HardenedOracle",
    "ci_naive": "windtunnel ci examples/mechanisms/naive.py:NaiveOracle",
    # real subnet: a fresh read-only read from finney in an empty folder (no cached snapshot)
    "import": "windtunnel import --netuid 64",
    "verify_live": "windtunnel verify --scenario scenarios/sn64-finney.json scenarios/sn8-finney.json "
    "scenarios/sn106-finney.json",
}
FRESH = {"import"}  # sessions run in an empty temp folder


def to_html(line: str) -> str:
    out, cls, pos = [], None, 0
    for m in re.finditer(r"\x1b\[([0-9;]*)m", line):
        text = html.escape(line[pos : m.start()])
        if text:
            out.append(f'<span class="{cls}">{text}</span>' if cls else text)
        code = m.group(1)
        cls = None if code in ("0", "") else CLASSES.get(code)
        pos = m.end()
    tail = html.escape(line[pos:])
    if tail:
        out.append(f'<span class="{cls}">{tail}</span>' if cls else tail)
    return "".join(out)


def main() -> None:
    env = {**os.environ, "FORCE_COLOR": "1", "COLUMNS": "120"}
    env.pop("GITHUB_STEP_SUMMARY", None)
    data = {}
    tmp = Path(tempfile.mkdtemp(prefix="wt-film-"))
    for key, cmd in SESSIONS.items():
        cwd = tmp if key in FRESH else ROOT
        argv = ["uv", "run", "--project", str(ROOT), *cmd.split()]
        p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True)
        lines = p.stdout.rstrip("\n").split("\n")
        data[key] = {"cmd": cmd, "exit": p.returncode, "lines": [to_html(x) for x in lines]}
        print(key, "exit", p.returncode, len(lines), "lines")
    (ROOT / "film" / "terminal.json").write_text(json.dumps(data, indent=1))
    (ROOT / "film" / "terminal.js").write_text("window.TERM = " + json.dumps(data) + ";\n")


if __name__ == "__main__":
    main()
