"""python -m emi_worker.local: one stage on a board file, no server."""

from __future__ import annotations

import json
import os

import pytest

from emi_worker import local
from emi_worker.transient import ngspice

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "sample.kicad_pcb")


def test_set_becomes_a_run_setting_and_values_parse_as_json():
    p = local.build_params("transient", 2, "positive", ["esd-protection.edge_mm=0", "radiator.note=long"],
                           '[{"series_ohm": 2.2}]', '{"lines": ["/USB_D+"]}')
    assert p["level"] == 2 and p["polarity"] == "positive" and p["lines"] == ["/USB_D+"]
    assert p["settings"]["rules"]["esd-protection"]["params"]["edge_mm"] == 0
    assert p["settings"]["rules"]["radiator"]["params"]["note"] == "long"
    assert p["what_if"] == [{"series_ohm": 2.2}]
    assert local.build_params("transient", None, None, [], None, None) == {"level": 4}
    assert local.build_params("rules", None, None, [], None, None) == {}


@pytest.mark.parametrize("bad", ["edge_mm=0", "esd-protection=0", ".x=1"])
def test_a_malformed_set_is_refused(bad):
    with pytest.raises(ValueError, match="rule.param=value"):
        local.build_params("rules", None, None, [bad], None, None)


def test_the_rules_stage_writes_its_artifacts(tmp_path):
    summary, written = local.run("rules", FIXTURE, str(tmp_path))
    names = sorted(os.path.basename(p) for p in written)
    assert {"board.json", "nets.json", "rules.json"} <= set(names)
    assert summary["findings"] == json.loads((tmp_path / "rules.json").read_text())["summary"]


def test_a_rule_setting_reaches_the_rules(tmp_path):
    local.run("rules", FIXTURE, str(tmp_path / "a"))
    local.run("rules", FIXTURE, str(tmp_path / "b"), local.build_params("rules", None, None, ["decoupling.max_distance_mm=100"], None, None))
    count = lambda d: sum(f["rule"] == "decoupling" for f in json.loads((tmp_path / d / "rules.json").read_text())["findings"])  # noqa: E731
    assert count("a") > 0 and count("b") == 0


@pytest.mark.skipif(not ngspice.available(), reason="ngspice is not installed")
def test_the_transient_stage_runs_with_a_setting_and_a_what_if(tmp_path):
    params = local.build_params("transient", 1, "positive", ["esd-protection.edge_mm=0"], '[{"series_ohm": 10}]', None)
    summary, written = local.run("transient", FIXTURE, str(tmp_path), params)
    assert [os.path.basename(p) for p in written] == ["transient.json"]
    doc = json.loads((tmp_path / "transient.json").read_text())
    assert summary["level"] == 1 and doc["level"] == 1


def test_main_prints_the_summary(tmp_path, capsys):
    assert local.main(["rules", FIXTURE, "--out", str(tmp_path), "--quiet"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "findings" in out["summary"] and out["artifacts"]
