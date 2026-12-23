"""SARIF 2.1.0 export: shape, mapping and the `logscope sarif` command."""

from __future__ import annotations

import json

import pytest
from conftest import APP_LOG, analyse_lines

from logscope import __version__
from logscope.cli import main
from logscope.engine import AnalysisConfig, analyze
from logscope.sarif import SARIF_VERSION, sarif_json, sarif_report


def run(capsys, *argv):
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _driver(document):
    return document["runs"][0]["tool"]["driver"]


def test_document_header(app_analysis):
    document = sarif_report(app_analysis)
    assert document["version"] == SARIF_VERSION == "2.1.0"
    assert document["$schema"].endswith("sarif-2.1.0.json")
    driver = _driver(document)
    assert driver["name"] == "logscope"
    assert driver["version"] == __version__
    assert len(document["runs"]) == 1


def test_one_result_per_incident(app_analysis):
    document = sarif_report(app_analysis)
    results = document["runs"][0]["results"]
    assert len(results) == len(app_analysis.incidents)
    assert results, "the demo log contains incidents"


def test_results_point_at_declared_rules(app_analysis):
    document = sarif_report(app_analysis)
    rules = _driver(document)["rules"]
    assert rules
    assert len({rule["id"] for rule in rules}) == len(rules)
    for result in document["runs"][0]["results"]:
        assert result["ruleId"] == rules[result["ruleIndex"]]["id"]
        assert result["ruleId"].startswith("logscope/")
        assert result["level"] in ("error", "warning")
        assert result["message"]["text"]


def test_critical_incident_maps_to_error_level(app_analysis):
    document = sarif_report(app_analysis)
    results = document["runs"][0]["results"]
    critical = [i for i in app_analysis.incidents if i.severity == "CRITICAL"]
    assert critical
    assert results[0]["level"] == "error"
    assert results[0]["ruleId"] == "logscope/new-errors"
    assert results[0]["properties"]["severity_label"] == "SEV-1"


def test_result_carries_causes_and_evidence(app_analysis):
    result = sarif_report(app_analysis)["runs"][0]["results"][0]
    causes = result["properties"]["causes"]
    assert causes
    assert causes[0]["template"] == app_analysis.incidents[0].root_causes[0].template
    assert causes[0]["reasons"]
    assert causes[0]["evidence"]
    assert result["properties"]["errors"] > 0
    assert result["properties"]["start"]


def test_result_message_quotes_the_top_cause(app_analysis):
    result = sarif_report(app_analysis)["runs"][0]["results"][0]
    assert app_analysis.incidents[0].title in result["message"]["text"]
    assert "top cause" in result["message"]["text"]


def test_locations_name_the_file_and_the_templates(app_analysis):
    result = sarif_report(app_analysis)["runs"][0]["results"][0]
    location = result["locations"][0]
    uri = location["physicalLocation"]["artifactLocation"]["uri"]
    assert uri.endswith("examples/app.log")
    assert "\\" not in uri
    names = [entry["name"] for entry in location["logicalLocations"]]
    assert app_analysis.incidents[0].root_causes[0].template in names


def test_memory_origin_has_no_physical_location():
    lines = ["2026-05-12 10:%02d:00 ERROR api checkout failed order=%d" % (m, m)
             for m in range(12)]
    analysis = analyse_lines(lines)
    document = sarif_report(analysis)
    for result in document["runs"][0]["results"]:
        assert "physicalLocation" not in result["locations"][0]


def test_fingerprints_are_stable_across_runs(app_analysis):
    first = sarif_report(app_analysis)["runs"][0]["results"]
    again = sarif_report(analyze(str(APP_LOG), AnalysisConfig()))["runs"][0]["results"]
    assert [r["fingerprints"] for r in first] == [r["fingerprints"] for r in again]
    assert first[0]["fingerprints"]["logscope/v1"]
    assert first[0]["fingerprints"] != first[1]["fingerprints"]


def test_sarif_json_is_deterministic(app_analysis):
    assert sarif_json(app_analysis, 5) == sarif_json(app_analysis, 5)
    assert json.loads(sarif_json(app_analysis, 5))["version"] == "2.1.0"


def test_top_limits_the_number_of_results(app_analysis):
    document = sarif_report(app_analysis, top=1)
    assert len(document["runs"][0]["results"]) == 1
    assert len(_driver(document)["rules"]) >= 1


def test_clean_log_produces_no_results(tmp_path):
    lines = ["2026-05-12 10:%02d:00 INFO  api  steady heartbeat ok" % minute
             for minute in range(20)]
    path = tmp_path / "quiet.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    analysis = analyze(str(path), AnalysisConfig())
    document = sarif_report(analysis)
    assert document["runs"][0]["results"] == []
    assert _driver(document)["rules"] == []
    assert document["runs"][0]["invocations"][0]["executionSuccessful"] is True


def test_cli_sarif_writes_a_file(capsys, incident_log, tmp_path):
    path = tmp_path / "app.log"
    path.write_text("\n".join(incident_log) + "\n", encoding="utf-8")
    target = tmp_path / "nested" / "findings.sarif"
    code, out, err = run(capsys, "sarif", str(path), "--out", str(target))
    assert code == 0
    assert err == ""
    assert "wrote" in out and "SARIF result" in out
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["runs"][0]["results"]


def test_cli_sarif_json_goes_to_stdout(capsys, incident_log, tmp_path):
    path = tmp_path / "app.log"
    path.write_text("\n".join(incident_log) + "\n", encoding="utf-8")
    target = tmp_path / "unused.sarif"
    code, out, _ = run(capsys, "sarif", str(path), "--json", "--out", str(target))
    assert code == 0
    assert json.loads(out)["version"] == "2.1.0"
    assert not target.exists()


def test_cli_sarif_quiet_suppresses_summary(capsys, incident_log, tmp_path):
    path = tmp_path / "app.log"
    path.write_text("\n".join(incident_log) + "\n", encoding="utf-8")
    target = tmp_path / "quiet.sarif"
    code, out, _ = run(capsys, "sarif", str(path), "--out", str(target), "--quiet")
    assert code == 0
    assert out == ""
    assert target.exists()


def test_cli_sarif_honours_fail_on(capsys, incident_log, tmp_path):
    path = tmp_path / "app.log"
    path.write_text("\n".join(incident_log) + "\n", encoding="utf-8")
    target = tmp_path / "gate.sarif"
    code, _, _ = run(capsys, "sarif", str(path), "--out", str(target), "--fail-on", "error",
                     "--quiet")
    assert code == 1


def test_cli_sarif_rejects_unreadable_output(capsys, incident_log, tmp_path):
    path = tmp_path / "app.log"
    path.write_text("\n".join(incident_log) + "\n", encoding="utf-8")
    code, _, err = run(capsys, "sarif", str(path), "--out", str(tmp_path))
    assert code == 2
    assert "cannot write" in err


def test_cli_help_lists_sarif(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "sarif" in capsys.readouterr().out
