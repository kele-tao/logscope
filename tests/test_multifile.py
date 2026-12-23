"""Multi-file ingestion: several logs analysed as one timeline."""

from __future__ import annotations

import json

from conftest import JSONL_LOG, NGINX_LOG, analyse_lines

from logscope.cli import main
from logscope.engine import AnalysisConfig, analyze_paths
from logscope.formats import MultiReader, Reader, open_events, open_events_many


def run(capsys, *argv):
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _write(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def test_multi_file_events_add_up(incident_log, tmp_path):
    first = _write(tmp_path / "api.log", incident_log[:60])
    second = _write(tmp_path / "worker.log", incident_log[60:])
    analysis = analyze_paths([first, second], AnalysisConfig())
    assert analysis.events == len(incident_log)
    assert analysis.fmt == "python"
    assert "api.log" in analysis.origin
    assert "worker.log" in analysis.origin


def test_multi_file_keeps_the_incident_whole(incident_log, tmp_path):
    """An incident that straddles the file boundary is still one incident."""
    single = analyse_lines(incident_log)
    first = _write(tmp_path / "api.log", incident_log[:60])
    second = _write(tmp_path / "worker.log", incident_log[60:])
    merged = analyze_paths([first, second], AnalysisConfig())
    assert single.incidents
    assert merged.incidents
    assert merged.incidents[0].severity_label == single.incidents[0].severity_label
    assert merged.errors == single.errors


def test_multi_file_mixed_dialects_are_detected_per_file():
    analysis = analyze_paths([str(JSONL_LOG), str(NGINX_LOG)], AnalysisConfig())
    assert analysis.fmt == "jsonl+cli"
    assert analysis.events == 800 + 4000
    assert analysis.errors > 400


def test_multi_file_parse_stats_are_merged(incident_log, tmp_path):
    first = _write(tmp_path / "a.log", incident_log[:10])
    second = _write(tmp_path / "b.log", incident_log[10:20])
    analysis = analyze_paths([first, second], AnalysisConfig())
    assert analysis.stats.lines == 20
    assert analysis.stats.parsed == 20
    assert analysis.stats.by_format == {"python": 20}


def test_origin_shortens_long_file_lists(tmp_path):
    paths = [_write(tmp_path / ("part%d.log" % index), ["2026-05-12 10:00:00 INFO api ok"])
             for index in range(5)]
    analysis = analyze_paths(paths, AnalysisConfig())
    assert analysis.origin.endswith("+ 3 more")
    assert "part0.log" in analysis.origin
    assert "part4.log" not in analysis.origin


def test_open_events_many_single_path_is_a_plain_reader(tmp_path):
    path = tmp_path / "one.log"
    path.write_text("2026-05-12 10:00:00 INFO api ok\n", encoding="utf-8")
    reader = open_events_many([str(path)])
    try:
        assert isinstance(reader, Reader)
        assert not isinstance(reader, MultiReader)
        assert reader.origin == str(path)
    finally:
        reader.close()


def test_open_events_many_wraps_several_readers(tmp_path):
    first = tmp_path / "a.log"
    second = tmp_path / "b.log"
    first.write_text("2026-05-12 10:00:00 INFO api ok\n", encoding="utf-8")
    second.write_text("2026-05-12 10:00:01 INFO api ok\n", encoding="utf-8")
    reader = open_events_many([str(first), str(second)])
    try:
        assert isinstance(reader, MultiReader)
        events = list(reader)
        assert len(events) == 2
        assert reader.format == "python"
        assert reader.stats.parsed == 2
    finally:
        reader.close()


def test_open_events_many_reports_missing_file(tmp_path):
    first = tmp_path / "a.log"
    first.write_text("2026-05-12 10:00:00 INFO api ok\n", encoding="utf-8")
    missing = tmp_path / "absent.log"
    try:
        open_events_many([str(first), str(missing)])
    except FileNotFoundError as exc:
        assert "absent.log" in (exc.filename or "")
    else:
        raise AssertionError("a missing file must not be swallowed")


def test_cli_analyze_accepts_several_files(capsys, incident_log, tmp_path):
    first = _write(tmp_path / "api.log", incident_log[:60])
    second = _write(tmp_path / "worker.log", incident_log[60:])
    code, out, err = run(capsys, "analyze", first, second, "--json", "--quiet")
    payload = json.loads(out)
    assert code == 0
    assert err == ""
    assert payload["events"] == len(incident_log)
    assert "api.log" in payload["origin"] and "worker.log" in payload["origin"]


def test_cli_incidents_accepts_several_files(capsys, incident_log, tmp_path):
    first = _write(tmp_path / "api.log", incident_log[:60])
    second = _write(tmp_path / "worker.log", incident_log[60:])
    code, out, _ = run(capsys, "incidents", first, second, "--json", "--quiet")
    payload = json.loads(out)
    assert code == 0
    assert payload["incidents"]
    assert "api.log" in payload["origin"]
    assert "worker.log" in payload["origin"]


def test_cli_report_accepts_several_files(capsys, incident_log, tmp_path):
    first = _write(tmp_path / "api.log", incident_log[:60])
    second = _write(tmp_path / "worker.log", incident_log[60:])
    target = tmp_path / "merged.html"
    code, _, _ = run(capsys, "report", first, second, "--out", str(target), "--quiet")
    body = target.read_text(encoding="utf-8")
    assert code == 0
    assert "api.log + " in body
    assert "worker.log" in body


def test_cli_missing_one_of_several_files_exits_two(capsys, tmp_path):
    first = tmp_path / "a.log"
    first.write_text("2026-05-12 10:00:00 INFO api ok\n", encoding="utf-8")
    code, _, err = run(capsys, "analyze", str(first), str(tmp_path / "absent.log"))
    assert code == 2
    assert "no such log file" in err


def test_cli_formats_accepts_several_files(capsys, tmp_path):
    code, out, _ = run(capsys, "formats", str(JSONL_LOG), str(NGINX_LOG))
    assert code == 0
    assert out.count("detected:") == 2
    assert "detected: jsonl" in out
    assert "detected: cli" in out


def test_reader_close_leaves_closed_stream_closed(tmp_path):
    path = tmp_path / "one.log"
    path.write_text("2026-05-12 10:00:00 INFO api ok\n", encoding="utf-8")
    reader = open_events(str(path))
    reader.close()
    assert reader.stream.closed
