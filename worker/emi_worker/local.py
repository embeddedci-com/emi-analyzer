"""Run one stage on a board file on this machine, without a server: ``python -m emi_worker.local``.

The worker's stages read their input through a client and hand their results back through it.
Here a stand-in client reads the board from disk and writes each artifact into an output
directory, so a stage runs the same code as on a worker, and a script around the analyzer no
longer has to copy the client or patch a stage to pass a setting.

    python -m emi_worker.local rules board.kicad_pcb --out out/
    python -m emi_worker.local transient board.kicad_pcb --level 2 \\
        --set esd-protection.edge_mm=0 --what-if '[{"series_ohm": 0}]' --out out/
    python -m emi_worker.local cable board.kicad_pcb --params '{"connectors": {...}}' --out out/

Stages that need a solver (ngspice for transient and conducted, nec2c for cable) need it
installed; the worker image has all of them. ``--set rule.param=value`` sets a rule parameter
as a run setting would (``edge_mm`` of ``esd-protection`` decides which connectors an ESD run
discharges into); ``--params`` passes any other run parameter as JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Callable

STAGES = ("rules", "transient", "cable", "conducted")


class LocalClient:
    """The part of the server client a stage uses, backed by the file system."""

    def __init__(self, board: str, out_dir: str):
        self.board = os.path.abspath(board)
        self.out_dir = out_dir
        self.written: list[str] = []

    def run_input(self, _token) -> dict:
        return {"input_url": "file://" + self.board, "input_key": os.path.basename(self.board), "model_urls": []}

    def download(self, url: str) -> bytes:
        with open(url.removeprefix("file://"), "rb") as f:
            return f.read()

    def upload_artifact(self, _token, name: str, data: bytes | str, content_type: str) -> dict:
        path = os.path.join(self.out_dir, name)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())
        self.written.append(path)
        return {"name": name, "key": path, "content_type": content_type, "size_bytes": len(data)}

    def progress(self, *_a, **_kw) -> None:
        pass


@dataclass
class LocalContext:
    """What a stage reads from its StageContext, without a run directory or a server."""

    client: LocalClient
    params: dict = field(default_factory=dict)
    token: object = None
    on_progress: Callable[[str, float, str], None] | None = None

    def check_stop(self) -> None:
        pass

    def progress(self, stage: str, pct: float, message: str = "", **_fields) -> None:
        if self.on_progress:
            self.on_progress(stage, pct, message)


def _value(text: str):
    """A --set value: JSON when it parses (numbers, true, lists), else the string."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def build_params(stage: str, level: int | None, polarity: str | None, sets: list[str],
                 what_if: str | None, extra: str | None) -> dict:
    params: dict = json.loads(extra) if extra else {}
    if not isinstance(params, dict):
        raise ValueError("--params must be a JSON object")
    if level is not None:
        params["level"] = level
    if polarity:
        params["polarity"] = polarity
    if what_if:
        params["what_if"] = json.loads(what_if)
    for item in sets:
        key, sep, raw = item.partition("=")
        rule, dot, name = key.partition(".")
        if not sep or not dot or not rule or not name:
            raise ValueError(f"--set {item!r}: expected rule.param=value")
        rules = params.setdefault("settings", {}).setdefault("rules", {})
        rules.setdefault(rule, {}).setdefault("params", {})[name] = _value(raw)
    if stage == "transient":
        params.setdefault("level", 4)
    return params


def run(stage: str, board: str, out_dir: str, params: dict | None = None,
        on_progress: Callable[[str, float, str], None] | None = None):
    """Run one stage; returns (summary, paths of the artifacts written)."""
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {', '.join(STAGES)}")
    os.makedirs(out_dir, exist_ok=True)
    client = LocalClient(board, out_dir)
    ctx = LocalContext(client=client, params=dict(params or {}), on_progress=on_progress)
    if stage == "rules":
        from .stages.ingest import run_ingest as fn
    elif stage == "transient":
        from .stages.transient import run_transient as fn
    elif stage == "cable":
        from .stages.cable import run_cable as fn
    else:
        from .stages.conducted import run_conducted as fn
    result = fn(ctx)
    return result.summary, client.written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m emi_worker.local", description=__doc__.split("\n\n")[0])
    ap.add_argument("stage", choices=STAGES, help="rules = the ingest stage: board.json, nets.json, rules.json")
    ap.add_argument("board", help="a .kicad_pcb, or a zip of a KiCad project or Gerber output")
    ap.add_argument("--out", required=True, help="directory the artifacts are written to")
    ap.add_argument("--level", type=int, help="transient: 1-4 = 2/4/6/8 kV contact (default 4)")
    ap.add_argument("--polarity", choices=("both", "positive", "negative"))
    ap.add_argument("--set", action="append", default=[], metavar="RULE.PARAM=VALUE",
                    help="a rule parameter as a run setting, e.g. esd-protection.edge_mm=0 (repeatable)")
    ap.add_argument("--what-if", help="transient: the what_if list as JSON")
    ap.add_argument("--params", help="any other run parameters, as a JSON object")
    ap.add_argument("--quiet", action="store_true", help="no progress on stderr")
    a = ap.parse_args(argv)

    try:
        params = build_params(a.stage, a.level, a.polarity, a.set, a.what_if, a.params)
    except (ValueError, json.JSONDecodeError) as exc:
        ap.error(str(exc))

    def progress(stage: str, pct: float, message: str) -> None:
        print(f"[{pct:5.1f}%] {stage}: {message}", file=sys.stderr, flush=True)

    summary, written = run(a.stage, a.board, a.out, params, None if a.quiet else progress)
    print(json.dumps({"summary": summary, "artifacts": written}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
