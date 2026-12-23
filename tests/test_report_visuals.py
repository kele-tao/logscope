"""Visual behaviour of the HTML report and the terminal renderers."""

from __future__ import annotations

import re

from conftest import analyse_lines

from logscope.render import (
    Palette,
    html_report,
    render_analyze,
    render_incidents,
    render_timeline,
    svg_bars,
)

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _quiet_lines():
    return ["2026-05-12 10:%02d:00 INFO  api  steady heartbeat ok" % minute
            for minute in range(20)]


# -- SVG primitives ---------------------------------------------------------

def test_svg_bars_titles_become_hover_tooltips():
    svg = svg_bars([2.0, 4.0], width=200, height=60, titles=["first bucket", "second bucket"])
    assert "<title>first bucket</title>" in svg
    assert "<title>second bucket</title>" in svg
    assert svg.count("<rect") == 2


def test_svg_bars_titles_are_escaped():
    svg = svg_bars([1.0], width=100, height=40, titles=["<script>x</script>"])
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg


def test_svg_bars_tolerates_missing_titles():
    svg = svg_bars([1.0, 2.0, 3.0], width=300, height=60, titles=["only one"])
    assert "<title>only one</title>" in svg
    assert svg.count("<title>") == 1
    svg_bars([1.0, 2.0], width=300, height=60, titles=None)


def test_svg_bars_draws_grid_lines_under_the_bars():
    svg = svg_bars([3.0, 6.0], width=300, height=80)
    assert svg.count("<line") == 3
    assert svg.index("<line") < svg.index("<rect")


# -- HTML report ------------------------------------------------------------

def test_report_headline_states_the_damage(app_analysis):
    document = html_report(app_analysis, 5)
    assert "2 incidents, 1 critical" in document
    assert "first SEV-1 at 09:12" in document


def test_report_headline_without_incidents():
    document = html_report(analyse_lines(_quiet_lines()))
    assert "No incidents detected" in document
    assert '<div class="cards">' in document


def test_report_bars_carry_real_hover_titles(app_analysis):
    document = html_report(app_analysis, 5)
    assert "<title>05-12 09:12 -- 741 events, 103 errors" in document
    assert "<title>05-12 09:10 -- 741 events" in document


def test_report_marks_anomaly_buckets(app_analysis):
    document = html_report(app_analysis, 5)
    assert 'class="hit"' in document
    assert '<span class="flag">!</span>' in document


def test_report_shows_the_level_breakdown(app_analysis):
    document = html_report(app_analysis, 5)
    assert "Log levels" in document
    assert "ERROR <b>2,098</b>" in document
    assert "INFO <b>9,927</b>" in document


def test_report_incident_card_has_meta_and_sparkline(app_analysis):
    document = html_report(app_analysis, 5)
    assert 'class="panel incident sev1"' in document
    assert 'aria-label="errors per bucket across the incident"' in document
    assert 'class="cause first"' in document
    assert 'class="badge ok">recovered' in document


def test_report_incident_card_shows_still_open():
    lines = list(_quiet_lines())
    for second in range(30):
        lines.append("2026-05-12 10:19:%02d ERROR api checkout failed order=%d" % (second, second))
    document = html_report(analyse_lines(lines), 5)
    assert "STILL OPEN" in document


def test_report_timeline_has_new_column_and_tooltips(app_analysis):
    document = html_report(app_analysis, 5)
    assert ">new</th>" in document
    assert 'title="05-12 09:12 -- 741 events, 103 errors, 6 new template(s)"' in document


def test_report_template_table_lists_first_seen(app_analysis):
    document = html_report(app_analysis, 5)
    assert "<th>first seen</th>" in document
    assert "05-12 09:00:00" in document


def test_report_is_offline_even_with_new_markup(app_analysis):
    document = html_report(app_analysis, 5)
    assert "<script" not in document
    assert "<link" not in document
    assert "src=" not in document
    assert "href=" not in document
    assert document.count("http") == document.count('xmlns="http://www.w3.org/2000/svg"')
    assert "hover a bar" in document


def test_report_survives_an_empty_log():
    document = html_report(analyse_lines([]))
    assert document.startswith("<!doctype html>")
    assert document.rstrip().endswith("</html>")
    assert "<svg" in document


# -- Terminal renderers -----------------------------------------------------

def test_header_has_a_level_line(app_analysis):
    text = render_analyze(app_analysis, 3)
    assert "  levels  ERROR 2,098 | WARNING 1,463 | INFO 9,927 | DEBUG 6,512" in text


def test_header_level_line_skips_absent_levels():
    text = render_analyze(analyse_lines(_quiet_lines()), 3)
    assert "  levels  INFO 20" in text
    assert "ERROR" not in text.split("levels")[1]


def test_analyze_plots_an_error_sparkline_when_there_are_errors(app_analysis):
    lines = render_analyze(app_analysis, 3).splitlines()
    assert any(line.startswith("  errors ") and "peak 242/bucket" in line for line in lines)


def test_analyze_skips_the_error_sparkline_when_clean():
    lines = render_analyze(analyse_lines(_quiet_lines()), 3).splitlines()
    assert not any(line.startswith("  errors ") for line in lines)
    assert any(line.startswith("  volume ") for line in lines)


def test_incidents_are_separated_by_a_rule(app_analysis):
    text = render_incidents(app_analysis, 2)
    separators = [line for line in text.splitlines() if line.strip().startswith("\u2500\u2500")]
    assert len(separators) == 1


def test_timeline_paints_the_error_share_red(app_analysis):
    text = render_timeline(app_analysis, None, Palette(True))
    assert "\x1b[1;91m\u2588" in text
    assert "\x1b[96m\u2588" in text


def test_timeline_columns_keep_alignment_in_colour_mode(app_analysis):
    """Colour codes must sit around the padding, never inside it."""
    coloured = render_timeline(app_analysis, None, Palette(True)).splitlines()
    plain = render_timeline(app_analysis, None, Palette(False)).splitlines()
    assert len(coloured) == len(plain)
    checked = 0
    for left, right in zip(coloured, plain, strict=True):
        assert ANSI_RE.sub("", left) == right
        if "05-12" in right:
            checked += 1
    assert checked == 28
