"""Renderers: ANSI terminal text and a self-contained dark HTML report.

Text output is deterministic and degrades to plain ASCII when stdout is not a TTY
or NO_COLOR is set.

The HTML report embeds inline SVG sparklines -- no CDN, no JavaScript, no fonts
to fetch. Open it on a plane.
"""

from __future__ import annotations

import datetime as _dt
import html
import json
from dataclasses import dataclass

from logscope.engine import Analysis
from logscope.incidents import Incident
from logscope.miner import Cluster

__all__ = [
    "Palette",
    "palette_for",
    "render_analyze",
    "render_incidents",
    "render_timeline",
    "render_templates",
    "render_json",
    "sparkline",
    "html_report",
    "svg_sparkline",
    "svg_bars",
]

SPARK_CHARS = " \u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588"


@dataclass(slots=True)
class Palette:
    """ANSI colour helper that can be switched off globally."""

    enabled: bool = True

    def wrap(self, text: str, *codes: str) -> str:
        if not self.enabled or not codes:
            return text
        return "\x1b[" + ";".join(codes) + "m" + text + "\x1b[0m"

    def bold(self, text: str) -> str:
        return self.wrap(text, "1")

    def dim(self, text: str) -> str:
        return self.wrap(text, "90")

    def red(self, text: str) -> str:
        return self.wrap(text, "1", "91")

    def yellow(self, text: str) -> str:
        return self.wrap(text, "93")

    def green(self, text: str) -> str:
        return self.wrap(text, "92")

    def cyan(self, text: str) -> str:
        return self.wrap(text, "96")

    def blue(self, text: str) -> str:
        return self.wrap(text, "94")

    def severity(self, label: str) -> str:
        if label == "SEV-1":
            return self.red(label)
        if label == "SEV-2":
            return self.yellow(label)
        return self.cyan(label)


def palette_for(stream, color: str = "auto", environ=None) -> Palette:
    """Resolve --color auto/always/never into a Palette.

    auto honours the conventions every CLI user already expects: NO_COLOR wins,
    FORCE_COLOR forces colour on for pipes and recorders, otherwise a TTY decides.
    """
    import os

    env = os.environ if environ is None else environ
    if color == "never":
        return Palette(False)
    if color == "always":
        return Palette(True)
    if env.get("NO_COLOR"):
        return Palette(False)
    if env.get("FORCE_COLOR") and env.get("FORCE_COLOR") != "0":
        return Palette(True)
    return Palette(bool(getattr(stream, "isatty", lambda: False)()))


def _num(value: float) -> str:
    return format(int(value), ",")


def _pct(part: int, whole: int) -> str:
    if not whole:
        return "0.0%"
    return "%.1f%%" % (100.0 * part / whole)


def _short(text: str, width: int) -> str:
    text = " ".join(text.split())
    if len(text) <= width:
        return text
    return text[: width - 1] + "\u2026"


def _bucket_label(seconds: int) -> str:
    if seconds % 3600 == 0:
        return "%dh" % (seconds // 3600)
    if seconds % 60 == 0:
        return "%dm" % (seconds // 60)
    return "%ds" % seconds


def _human_duration(seconds: float) -> str:
    if seconds < 1:
        return "<1s"
    if seconds < 90:
        return "%ds" % round(seconds)
    if seconds < 5400:
        return "%dm" % round(seconds / 60.0)
    return "%.1fh" % (seconds / 3600.0)


def sparkline(values: list[float], width: int = 48) -> str:
    """Block-character sparkline, downsampled to width buckets."""
    if not values:
        return ""
    if len(values) > width:
        step = len(values) / float(width)
        values = [
            sum(values[int(i * step): max(int(i * step) + 1, int((i + 1) * step))])
            for i in range(width)
        ]
    peak = max(values) or 1.0
    out = []
    for value in values:
        index = int(round((value / peak) * (len(SPARK_CHARS) - 1)))
        out.append(SPARK_CHARS[max(0, min(len(SPARK_CHARS) - 1, index))])
    return "".join(out)


def _header(analysis: Analysis, palette: Palette, title: str) -> list[str]:
    span = _human_duration(analysis.span_seconds)
    left = "  %s  %s" % (palette.bold(title), palette.dim(_short(analysis.origin, 70)))
    right = palette.dim(
        "format %s | %s events | %s templates | %s span | bucket %s"
        % (
            analysis.fmt,
            _num(analysis.events),
            _num(analysis.template_count),
            span,
            _bucket_label(analysis.bucket_seconds),
        )
    )
    errors = palette.red(str(analysis.errors)) if analysis.errors else "0"
    stats = "  %s errors (%s) | %s warnings | %s anomalies in %s incidents" % (
        errors,
        _pct(analysis.errors, analysis.events),
        analysis.warnings,
        palette.bold(str(len(analysis.anomalies))),
        palette.bold(str(len(analysis.incidents))),
    )
    lines = [left, right, stats]
    levels = _level_line(analysis, palette)
    if levels:
        lines.append(levels)
    lines.append("")
    return lines


def _level_line(analysis: Analysis, palette: Palette) -> str:
    """How the accepted events split across log levels, worst level first."""
    parts: list[str] = []
    for level in ("CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"):
        count = analysis.levels.get(level, 0)
        if not count:
            continue
        label = "%s %s" % (level, _num(count))
        if level in ("CRITICAL", "ERROR"):
            parts.append(palette.red(label))
        elif level == "WARNING":
            parts.append(palette.yellow(label))
        else:
            parts.append(palette.dim(label))
    if not parts:
        return ""
    return "  %s  %s" % (palette.dim("levels"), palette.dim(" | ").join(parts))


def render_analyze(analysis: Analysis, top: int = 10, palette: Palette | None = None) -> str:
    """The default summary: health line, ranked templates, incident count."""
    p = palette or Palette(False)
    lines = _header(analysis, p, "analyze")
    hist = analysis.histogram()
    if hist:
        values = list(hist.values())
        lines.append(
            "  %s %s  peak %s/bucket"
            % (p.dim("volume"), p.cyan(sparkline(values, 56)),
               _num(max(values) if values else 0))
        )
        errors_hist = analysis.error_histogram()
        if errors_hist and max(errors_hist.values()) > 0:
            error_values = [float(value) for value in errors_hist.values()]
            lines.append(
                "  %s %s  peak %s/bucket"
                % (p.dim("errors"), p.red(sparkline(error_values, 56)),
                   _num(max(error_values)))
            )
        lines.append("")

    lines.append("  %s" % p.bold("TEMPLATES BY VOLUME"))
    lines.append(
        "  %s  %s  %s  %s  %s"
        % (p.dim("count".rjust(8)), p.dim("err".rjust(6)),
           p.dim("level".ljust(8)), p.dim("first seen".ljust(10)), p.dim("template"))
    )
    for cluster in sorted(analysis.clusters, key=lambda c: (-c.count, c.cluster_id))[:top]:
        level = cluster.severity
        painted = p.red(level.ljust(8)) if level in ("ERROR", "CRITICAL") else (
            p.yellow(level.ljust(8)) if level == "WARNING" else p.dim(level.ljust(8)))
        first = cluster.first_seen.strftime("%H:%M:%S") if cluster.first_seen else "-"
        lines.append(
            "  %s  %s  %s  %s  %s"
            % (_num(cluster.count).rjust(8), str(cluster.error_count).rjust(6), painted,
               first.ljust(10), _short(cluster.template, 78))
        )
    if analysis.template_count > top:
        lines.append(p.dim("  ... %d more templates (raise --top to see them)"
                           % (analysis.template_count - top)))

    lines.append("")
    if analysis.incidents:
        lines.append(
            "  %s %d incident(s), %d anomal%s -- run 'logscope incidents' for the timeline"
            % (p.bold("FINDINGS"), len(analysis.incidents), len(analysis.anomalies),
               "y" if len(analysis.anomalies) == 1 else "ies")
        )
        for incident in analysis.incidents[:3]:
            lines.append("  %s  %s" % (p.severity(incident.severity_label),
                                       _short(incident.title, 88)))
    else:
        lines.append("  %s no incidents detected in %s events"
                     % (p.green("OK"), _num(analysis.events)))
    return "\n".join(lines)


def render_incidents(analysis: Analysis, top: int = 5, palette: Palette | None = None) -> str:
    """The headline view: ranked incidents with causes, evidence and timeline."""
    p = palette or Palette(False)
    lines = _header(analysis, p, "incidents")
    if not analysis.incidents:
        lines.append("  %s no incidents detected across %s events and %s templates."
                     % (p.green("OK"), _num(analysis.events), _num(analysis.template_count)))
        hints = ["  Try --grep, --since/--until, or a lower --threshold to widen the net."]
        buckets = len(analysis.histogram())
        if 0 < buckets <= 6:
            hints.append(
                "  Only %d time bucket(s) in this window; spike detection needs at least 6 "
                "to learn a baseline. Widen --since/--until." % buckets
            )
        lines.extend(p.dim(hint) for hint in hints)
        return "\n".join(lines)

    shown = analysis.incidents[: max(1, top)]
    for index, incident in enumerate(shown):
        if index:
            lines.append(p.dim("  " + "\u2500" * 76))
            lines.append("")
        lines.extend(_render_incident(incident, analysis, p))
    if len(analysis.incidents) > len(shown):
        lines.append(p.dim("  %d more incident(s) not shown (raise --top)"
                           % (len(analysis.incidents) - len(shown))))
    return "\n".join(lines)


def _render_incident(incident: Incident, analysis: Analysis, p: Palette) -> list[str]:
    out: list[str] = []
    out.append("  %s  %s" % (p.severity(incident.severity_label),
                             p.bold(_short(incident.title, 92))))
    window = "?"
    if incident.start and incident.end:
        window = "%s -> %s (%s)" % (
            incident.start.strftime("%H:%M:%S"),
            incident.end.strftime("%H:%M:%S"),
            _human_duration(incident.duration_seconds),
        )
    state = p.red("STILL OPEN") if incident.still_open else p.green("recovered")
    peak = incident.peak.strftime("%H:%M:%S") if incident.peak else "-"
    out.append(
        "       %s  %s  peak %s  %d events / %d errors  confidence %s"
        % (window, state, peak, incident.peak_events, incident.errors,
           "%.0f" % incident.confidence)
    )
    spark = _incident_spark(incident, analysis)
    if spark:
        out.append("       %s %s" % (p.cyan(spark), p.dim("errors across the incident")))
    out.append("")
    for index, cause in enumerate(incident.root_causes[:3], 1):
        marker = p.green("->") if index == 1 else p.dim("  ")
        out.append(
            "       %s %s %s  %s"
            % (marker, p.bold("cause %d" % index), _short(cause.template, 72),
               p.dim("score %.1f" % cause.score))
        )
        for reason in cause.reasons[:3]:
            out.append("          %s %s" % (p.dim("-"), p.dim(reason)))
        for line in cause.evidence[:2]:
            out.append("          %s %s" % (p.blue(">"), _short(line, 128)))
    extra = len(incident.root_causes) - 3
    if extra > 0:
        out.append(p.dim("          ... %d more cause candidate(s)" % extra))
    kinds = sorted({a.kind for a in incident.anomalies})
    out.append("       %s %s" % (p.dim("signals:"), p.dim(", ".join(kinds) if kinds else "none")))
    out.append("")
    return out


def _incident_spark(incident: Incident, analysis: Analysis) -> str:
    """Error volume across the incident window -- the shape of the outage.

    Total volume is useless here: a steady 700 lines/min log looks flat during a
    five-alarm fire. The sparkline therefore plots ERROR/CRITICAL counts only.
    """
    errors = analysis.error_histogram()
    if not errors:
        return sparkline([])
    keys = sorted(errors)
    start = incident.start or keys[0]
    end = incident.end or keys[-1]
    window = [count for key, count in errors.items() if start <= key <= end]
    if not window or max(window) == 0:
        return sparkline([])
    return sparkline([float(v) for v in window], 44)


def render_timeline(analysis: Analysis, limit: int | None = None,
                    palette: Palette | None = None) -> str:
    """Bucket-by-bucket table with anomaly buckets flagged."""
    p = palette or Palette(False)
    rows = analysis.timeline_rows()
    if not rows:
        return p.dim("  no events to plot")
    if limit:
        rows = rows[-limit:]
    lines = [
        "  %s  %s  %s  %s  %s"
        % (p.dim("bucket".ljust(11)), p.dim("events".rjust(8)),
           p.dim("errors".rjust(7)), p.dim("new".rjust(4)), p.dim("leading template"))
    ]
    peak = max((row["events"] for row in rows), default=0)
    anomaly_buckets = {a.bucket for a in analysis.anomalies if a.bucket}
    for row in rows:
        bucket = row["bucket"]
        assert isinstance(bucket, _dt.datetime)
        marker = p.red("!") if bucket in anomaly_buckets else " "
        events = float(row["events"])
        errors = float(row["errors"])
        bar_len = int(round(28.0 * events / peak)) if peak else 0
        # The error share of the bucket is painted red at the end of the bar, so a
        # mostly-red bar reads as "this minute was mostly failures".
        error_len = int(round(bar_len * min(1.0, errors / events))) if events else 0
        bar = (p.cyan("\u2588" * (bar_len - error_len))
               + p.red("\u2588" * error_len)
               + " " * max(0, 28 - bar_len))
        error_cell = _num(errors).rjust(7)
        new_cell = str(row["new_templates"]).rjust(4)
        lines.append(
            " %s%s  %s  %s  %s  %s %s"
            % (marker, bucket.strftime("%m-%d %H:%M").ljust(11),
               _num(events).rjust(8),
               p.red(error_cell) if errors else error_cell,
               p.cyan(new_cell) if row["new_templates"] else new_cell,
               bar,
               _short(str(row["top_template"]), 46))
        )
    reopened = sum(1 for incident in analysis.incidents if incident.still_open)
    lines.append("")
    lines.append(p.dim("  %d buckets | %d anomalies | %d still open at end of log"
                       % (len(rows), len(analysis.anomalies), reopened)))
    return "\n".join(lines)


def render_templates(analysis: Analysis, top: int = 20, palette: Palette | None = None) -> str:
    """Full template list with samples -- the 'what is in my log' view."""
    p = palette or Palette(False)
    lines = _header(analysis, p, "templates")
    ranked = sorted(analysis.clusters, key=lambda c: (-c.count, c.cluster_id))[:top]
    for index, cluster in enumerate(ranked, 1):
        level = cluster.severity
        painted = p.red(level) if level in ("ERROR", "CRITICAL") else (
            p.yellow(level) if level == "WARNING" else p.dim(level))
        lines.append(
            "  %s %s  %s  %s"
            % (p.dim("%2d." % index), p.bold(_short(cluster.template, 84)),
               _num(cluster.count).rjust(7), painted)
        )
        for sample in cluster.samples[:2]:
            lines.append("       %s %s" % (p.dim("-"), p.dim(_short(sample, 110))))
    lines.append("")
    lines.append(p.dim("  %d templates | %d events"
                       % (analysis.template_count, analysis.events)))
    return "\n".join(lines)


def render_json(analysis: Analysis, top: int = 10) -> str:
    """Stable JSON for piping into jq."""
    return json.dumps(analysis.to_dict(top), indent=2, ensure_ascii=False, sort_keys=False)


# --------------------------------------------------------------------------
# HTML report
# --------------------------------------------------------------------------

_CSS = """
:root{--bg:#070a12;--panel:#0f1624;--panel2:#0b1220;--line:#1e293b;--line2:#2a3648;
      --fg:#dbe3ee;--muted:#8896ab;--faint:#64748b;
      --red:#ff6b6b;--amber:#fbbf24;--green:#4ade80;--cyan:#22d3ee;--blue:#60a5fa}
*{box-sizing:border-box}
body{margin:0;color:var(--fg);background:
      radial-gradient(1100px 420px at 16% -8%,rgba(96,165,250,.13),transparent 62%),
      radial-gradient(900px 380px at 94% -6%,rgba(255,107,107,.10),transparent 62%),var(--bg);
     font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
code,pre,.mono{font-family:ui-monospace,SFMono-Regular,Consolas,"Cascadia Mono",monospace}
.wrap{max-width:1160px;margin:0 auto;padding:24px 26px 64px}
.top{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:28px;
     padding-bottom:14px;border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:15.5px;letter-spacing:-.2px}
.brand .glyph{width:20px;height:20px;border-radius:6px;
     background:linear-gradient(140deg,var(--cyan),var(--blue) 55%,#a78bfa);
     box-shadow:0 0 0 1px rgba(255,255,255,.09),0 6px 18px rgba(34,211,238,.18)}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{font-size:12px;color:var(--muted);border:1px solid var(--line);border-radius:999px;
      padding:3px 10px;background:rgba(255,255,255,.02)}
h1{font-size:28px;line-height:1.24;margin:0 0 8px;letter-spacing:-.5px;font-weight:680}
h2{font-size:18px;margin:40px 0 12px;letter-spacing:-.2px;display:flex;align-items:baseline;
   gap:10px;flex-wrap:wrap}
h2 .n{color:var(--muted);font-weight:500;font-size:13px}
.sub{color:var(--muted);font-size:13.5px;margin:0 0 22px;line-height:1.6}
.sub b{color:var(--fg);font-weight:600}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin:22px 0 10px}
.card{background:linear-gradient(180deg,rgba(255,255,255,.035),rgba(255,255,255,0)) ,var(--panel);
      border:1px solid var(--line);border-radius:12px;padding:13px 15px 12px}
.card .k{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.09em}
.card .v{font-size:25px;font-weight:660;margin-top:5px;line-height:1.1;font-variant-numeric:tabular-nums}
.card .h{color:var(--faint);font-size:11.5px;margin-top:4px}
.card.bad{border-color:rgba(255,107,107,.35)}.card.bad .v{color:var(--red)}
.card.warn{border-color:rgba(251,191,36,.28)}.card.warn .v{color:var(--amber)}
.card.good .v{color:var(--green)}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px 20px;
       margin:14px 0}
.lv-head{display:flex;align-items:baseline;gap:10px;margin-bottom:10px;font-size:14px}
.lv-head .n{color:var(--muted);font-size:12.5px}
.lv-bar{display:flex;height:10px;border-radius:6px;overflow:hidden;background:#16202f}
.lv-bar .seg{display:block;height:100%;min-width:2px}
.lv-bar .seg+.seg{margin-left:1px}
.lv-legend{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:11px;font-size:12.5px;color:var(--muted)}
.lv-legend .lg{display:inline-flex;align-items:center;gap:6px}
.lv-legend i{width:9px;height:9px;border-radius:3px;display:inline-block}
.lv-legend b{color:var(--fg);font-weight:600;font-variant-numeric:tabular-nums}
.lv-legend em{font-style:normal;color:var(--faint)}
.legend{display:flex;gap:16px;color:var(--muted);font-size:12.5px;margin-bottom:8px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.legend .sw.total{background:var(--blue);opacity:.8}.legend .sw.err{background:var(--red)}
.axis{display:flex;justify-content:space-between;gap:10px;color:var(--faint);font-size:12px;margin-top:7px}
.row{display:flex;gap:18px;flex-wrap:wrap;color:var(--muted);font-size:13px}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:11.5px;
       font-weight:700;letter-spacing:.04em;white-space:nowrap}
.badge.sev1{background:rgba(255,107,107,.14);color:var(--red);border:1px solid rgba(255,107,107,.42)}
.badge.sev2{background:rgba(251,191,36,.13);color:var(--amber);border:1px solid rgba(251,191,36,.4)}
.badge.sev3{background:rgba(34,211,238,.12);color:var(--cyan);border:1px solid rgba(34,211,238,.35)}
.badge.bad{background:rgba(255,107,107,.12);color:var(--red)}
.badge.ok{background:rgba(74,222,128,.12);color:var(--green)}
.incident{position:relative;padding-left:22px;overflow:hidden}
.incident:before{content:"";position:absolute;left:0;top:0;bottom:0;width:5px;background:var(--line2)}
.incident.sev1:before{background:linear-gradient(180deg,var(--red),rgba(255,107,107,.25))}
.incident.sev2:before{background:linear-gradient(180deg,var(--amber),rgba(251,191,36,.2))}
.incident.sev3:before{background:linear-gradient(180deg,var(--cyan),rgba(34,211,238,.2))}
.inc-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.inc-head h3{margin:0;font-size:16.5px;font-weight:640;letter-spacing:-.15px;flex:1 1 320px;min-width:0}
.meta{display:flex;flex-wrap:wrap;gap:8px 22px;margin:12px 0 4px}
.meta .m{display:flex;flex-direction:column;gap:2px}
.meta .mk{color:var(--faint);font-size:11px;text-transform:uppercase;letter-spacing:.07em}
.meta .mv{font-size:13px;font-variant-numeric:tabular-nums}
.inc-spark{display:flex;align-items:center;gap:12px;margin:10px 0 2px;max-width:560px}
.inc-spark svg{flex:1 1 auto}
.inc-spark .note{color:var(--faint);font-size:11.5px;white-space:nowrap}
.causes{margin-top:8px}
.cause{margin:12px 0 0;padding:11px 14px 12px;border-left:3px solid var(--line2);
       background:rgba(255,255,255,.022);border-radius:0 10px 10px 0}
.cause.first{border-left-color:var(--red);background:rgba(255,107,107,.045)}
.cause .ch{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.cause .rank{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;
       border-radius:50%;background:#1b2637;color:var(--muted);font-size:11.5px;font-weight:700}
.cause.first .rank{background:rgba(255,107,107,.2);color:var(--red)}
.cause .tmpl{color:#c7d2e0;font-size:13.5px;flex:1 1 300px;min-width:0;word-break:break-word}
.cause .score{position:relative;display:inline-flex;align-items:center;justify-content:center;
       min-width:74px;height:22px;border-radius:999px;overflow:hidden;
       border:1px solid var(--line2);background:#0d1524;font-size:11.5px}
.cause .score .m{position:absolute;left:0;top:0;bottom:0;background:rgba(96,165,250,.22)}
.cause.first .score .m{background:rgba(255,107,107,.24)}
.cause .score b{position:relative;font-weight:700;font-variant-numeric:tabular-nums}
.why{margin:7px 0 4px;padding-left:18px;color:var(--muted);font-size:12.5px}
.why li{margin:1px 0}
.why li::marker{color:var(--faint)}
.ev{margin:4px 0 0;padding:5px 9px;border-radius:6px;background:#0a111d;border:1px solid #16202f;
    color:#9fb0c6;font-size:12px;white-space:pre-wrap;word-break:break-word}
.ev .g{color:var(--blue)}
.more{color:var(--faint);font-size:12.5px;margin:10px 0 0}
.signals{color:var(--faint);font-size:12px;margin-top:12px;border-top:1px dashed var(--line);padding-top:9px}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th{text-align:left;color:var(--muted);font-weight:600;font-size:11.5px;text-transform:uppercase;
   letter-spacing:.07em;padding:8px 10px;border-bottom:1px solid var(--line2);white-space:nowrap}
td{padding:9px 10px;border-bottom:1px solid rgba(30,41,59,.7);vertical-align:top}
tr:last-child td{border-bottom:none}
tbody tr:hover td{background:rgba(96,165,250,.045)}
.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td.err{color:var(--red)}
td.new{color:var(--cyan)}
.tmpl{color:#c7d2e0;word-break:break-word}
td.muted{color:var(--muted);font-size:12.5px;white-space:nowrap}
.ev-note{color:var(--muted);font-size:12px;margin:3px 0 0;white-space:pre-wrap;word-break:break-word}
.shape{width:150px}
.hit td{background:rgba(255,107,107,.055)}
.hit td:first-child{box-shadow:inset 3px 0 0 var(--red)}
.flag{display:none;margin-left:6px;color:var(--red);font-weight:700}
.hit .flag{display:inline}
.barcell{width:170px}
.vb{height:8px;border-radius:4px;background:rgba(96,165,250,.55);overflow:hidden;min-width:2px}
.vb i{display:block;height:100%;background:var(--red)}
.foot{color:var(--muted);font-size:12.5px;margin-top:46px;border-top:1px solid var(--line);padding-top:14px}
@media (max-width:720px){.wrap{padding:18px 14px 44px}h1{font-size:23px}.shape,.barcell{display:none}}
"""

#: Level -> (segment colour, css token)
_LEVEL_STYLE = {
    "CRITICAL": "#e11d48",
    "ERROR": "#ff6b6b",
    "WARNING": "#fbbf24",
    "INFO": "#60a5fa",
    "DEBUG": "#64748b",
}
_LEVEL_ORDER = ("CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG")


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def svg_sparkline(values: list[float], width: int = 640, height: int = 64,
                  color: str = "#60a5fa", aria_label: str = "event volume sparkline") -> str:
    """Inline SVG area sparkline -- no JS, no external assets.

    The y axis gets 10% headroom so a flat series does not draw its line along
    the top edge and masquerade as a filled box.
    """
    if not values:
        return '<svg width="%d" height="%d"></svg>' % (width, height)
    peak = (max(values) or 1.0) * 1.1
    count = len(values)
    if count == 1:
        values = values * 2
        count = 2
    pad = 3
    usable = height - pad * 2
    step = (width - 2) / float(count - 1)
    points = []
    for index, value in enumerate(values):
        x = 1 + index * step
        y = height - pad - (value / peak) * usable
        points.append("%.1f,%.1f" % (x, y))
    line = " ".join(points)
    area = "1,%d %s %d,%d" % (height - pad, line, width - 1, height - pad)
    return (
        '<svg viewBox="0 0 %d %d" width="100%%" height="%d" preserveAspectRatio="none" '
        'xmlns="http://www.w3.org/2000/svg" role="img" aria-label="%s">'
        '<polygon points="%s" fill="%s" opacity="0.20"/>'
        '<polyline points="%s" fill="none" stroke="%s" stroke-width="1.7" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        "</svg>" % (width, height, height, _esc(aria_label), area, color, line, color)
    )


def _chart_grid(width: int, height: int, base_y: int) -> str:
    """Two dashed guide lines plus the baseline, drawn under the bars."""
    usable = height - 6
    lines = [
        '<line x1="0" y1="%.1f" x2="%d" y2="%.1f" stroke="#1e293b" stroke-width="1" '
        'stroke-dasharray="3 5"/>' % (base_y - usable, width, base_y - usable),
        '<line x1="0" y1="%.1f" x2="%d" y2="%.1f" stroke="#1e293b" stroke-width="1" '
        'stroke-dasharray="3 5"/>' % (base_y - usable * 0.5, width, base_y - usable * 0.5),
        '<line x1="0" y1="%.1f" x2="%d" y2="%.1f" stroke="#2a3648" stroke-width="1"/>'
        % (base_y, width, base_y),
    ]
    return "".join(lines)


def svg_bars(values: list[float], width: int = 1100, height: int = 96,
             bar_color: str = "#60a5fa", error_values: list[float] | None = None,
             error_color: str = "#ff6b6b", titles: list[str] | None = None,
             aria_label: str = "events per bucket") -> str:
    """Inline SVG bar chart -- reads correctly for flat and spiky series alike.

    When error_values is supplied, the error share of each bucket is drawn as a
    second bar stacked on top in a contrasting colour, so an incident reads as
    "traffic steady, errors climbing" instead of one flat line. Each bucket can
    carry a ``titles`` entry; rendered as an SVG ``<title>`` it gives a native
    hover tooltip with the exact numbers and costs no JavaScript.
    """
    if not values:
        return '<svg width="%d" height="%d"></svg>' % (width, height)
    count = len(values)
    peak = max(values) or 1.0
    slot = width / float(count)
    gap = min(2.0, slot * 0.25)
    base_y = height - 2
    usable = height - 6
    bars = []
    for index, value in enumerate(values):
        total_h = max(1.0, (value / peak) * usable)
        x = index * slot + gap / 2
        bar_w = max(1.0, slot - gap)
        errors = float(error_values[index]) if error_values and index < len(error_values) else 0.0
        error_h = total_h * min(1.0, errors / value) if value else 0.0
        normal_h = total_h - error_h
        parts = []
        if normal_h > 0:
            parts.append(
                '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" opacity="0.75"/>'
                % (x, base_y - total_h, bar_w, normal_h, bar_color)
            )
        if error_h > 0:
            parts.append(
                '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s"/>'
                % (x, base_y - error_h, bar_w, error_h, error_color)
            )
        tip = ""
        if titles and index < len(titles) and titles[index]:
            tip = "<title>%s</title>" % _esc(titles[index])
        bars.append("<g>%s%s</g>" % (tip, "".join(parts)))
    return (
        '<svg viewBox="0 0 %d %d" width="100%%" height="%d" preserveAspectRatio="none" '
        'xmlns="http://www.w3.org/2000/svg" role="img" aria-label="%s">'
        "%s%s</svg>"
        % (width, height, height, _esc(aria_label), _chart_grid(width, height, base_y),
           "".join(bars))
    )


def _cluster_svg(cluster: Cluster, analysis: Analysis, width: int = 150) -> str:
    buckets = sorted(
        (key, count) for key, count in cluster.buckets(analysis.bucket_seconds).items() if key
    )
    if len(buckets) < 2:
        return ""
    color = "#ff6b6b" if cluster.severity in ("ERROR", "CRITICAL") else "#60a5fa"
    return svg_sparkline([float(v) for _, v in buckets], width=width, height=34, color=color)


def _headline(analysis: Analysis) -> str:
    """One honest sentence: how many incidents there are and how bad the worst is."""
    incidents = analysis.incidents
    if not incidents:
        return "No incidents detected across %s events" % _num(analysis.events)
    critical = [incident for incident in incidents if incident.severity == "CRITICAL"]
    lead = critical[0] if critical else incidents[0]
    when = lead.start.strftime("%H:%M") if lead.start else "-"
    plural = "" if len(incidents) == 1 else "s"
    if critical:
        return "%d incident%s, %d critical &mdash; first SEV-1 at %s" % (
            len(incidents), plural, len(critical), when)
    return "%d incident%s, none critical &mdash; first at %s" % (len(incidents), plural, when)


def _cards_html(analysis: Analysis, peak: int) -> str:
    parsed, lines = analysis.stats.parsed, analysis.stats.lines
    kinds = len({anomaly.kind for anomaly in analysis.anomalies})
    critical = sum(1 for incident in analysis.incidents if incident.severity == "CRITICAL")
    cards = [
        ("events", _num(analysis.events),
         "parsed %s of %s lines" % (_pct(parsed, lines), _num(lines)), ""),
        ("templates", _num(analysis.template_count), "drain clusters", ""),
        ("errors", _num(analysis.errors), "%s of events" % _pct(analysis.errors, analysis.events),
         "bad" if analysis.errors else "good"),
        ("warnings", _num(analysis.warnings),
         "%s of events" % _pct(analysis.warnings, analysis.events),
         "warn" if analysis.warnings else ""),
        ("anomalies", _num(len(analysis.anomalies)),
         "%d detector kind%s" % (kinds, "" if kinds == 1 else "s"), ""),
        ("incidents", _num(len(analysis.incidents)),
         "%d critical" % critical if analysis.incidents else "none found",
         "warn" if analysis.incidents else "good"),
        ("span", _human_duration(analysis.span_seconds),
         "bucket " + _bucket_label(analysis.bucket_seconds), ""),
        ("peak / bucket", _num(peak), "events in the busiest bucket", ""),
    ]
    return "".join(
        '<div class="card %s"><div class="k">%s</div><div class="v">%s</div>'
        '<div class="h">%s</div></div>' % (cls, _esc(key), _esc(value), _esc(hint))
        for key, value, hint, cls in cards
    )


def _levels_html(analysis: Analysis) -> str:
    """Stacked bar of how the accepted events split across log levels."""
    total = analysis.events
    rows = [(level, analysis.levels.get(level, 0)) for level in _LEVEL_ORDER]
    rows = [(level, count) for level, count in rows if count]
    if not rows or not total:
        return ""
    segments: list[str] = []
    legend: list[str] = []
    for level, count in rows:
        colour = _LEVEL_STYLE[level]
        share = 100.0 * count / total
        segments.append(
            '<span class="seg" style="width:%.2f%%;background:%s" title="%s: %s events (%s)">'
            "</span>" % (share, colour, level, _num(count), _pct(count, total))
        )
        legend.append(
            '<span class="lg"><i style="background:%s"></i>%s <b>%s</b> <em>%s</em></span>'
            % (colour, level, _num(count), _pct(count, total))
        )
    return (
        '<div class="panel lv"><div class="lv-head"><b>Log levels</b>'
        '<span class="n">share of %s accepted events</span></div>'
        '<div class="lv-bar">%s</div><div class="lv-legend">%s</div></div>'
        % (_num(total), "".join(segments), "".join(legend))
    )


def _incident_svg(incident: Incident, analysis: Analysis) -> str:
    """Errors per bucket across the incident window -- the shape of the outage."""
    errors = analysis.error_histogram()
    if not errors:
        return ""
    keys = sorted(errors)
    start = incident.start or keys[0]
    end = incident.end or keys[-1]
    window = [float(errors[key]) for key in keys if start <= key <= end]
    if not window or max(window) == 0:
        return ""
    return svg_sparkline(window, width=480, height=44, color="#ff6b6b",
                         aria_label="errors per bucket across the incident")


def _cause_html(index: int, cause, top_score: float) -> str:
    meter = 0.0 if top_score <= 0 else max(6.0, 100.0 * float(cause.score) / top_score)
    reasons = "".join("<li>%s</li>" % _esc(reason) for reason in cause.reasons[:3])
    evidence = "".join(
        '<pre class="ev mono"><span class="g">&gt;</span> %s</pre>' % _esc(line)
        for line in cause.evidence[:2]
    )
    return (
        '<div class="cause%s">'
        '<div class="ch"><span class="rank">%d</span>'
        '<span class="tmpl mono">%s</span>'
        '<span class="score" title="rubric score: severity, novelty, first-mover, error density">'
        '<i class="m" style="width:%.0f%%"></i><b>%.1f</b></span></div>'
        '<ul class="why">%s</ul>%s</div>'
        % (" first" if index == 1 else "", index, _esc(_short(cause.template, 108)),
           meter, cause.score, reasons, evidence)
    )


def _render_incident_html(incident: Incident, analysis: Analysis) -> str:
    sev = "sev1" if incident.severity_label == "SEV-1" else (
        "sev2" if incident.severity_label == "SEV-2" else "sev3")
    state = ('<span class="badge bad">STILL OPEN</span>' if incident.still_open
             else '<span class="badge ok">recovered</span>')
    window = "unknown"
    if incident.start and incident.end:
        window = "%s &rarr; %s" % (
            incident.start.strftime("%Y-%m-%d %H:%M:%S"),
            incident.end.strftime("%H:%M:%S"),
        )
    meta = [
        ("window", window),
        ("duration", _human_duration(incident.duration_seconds)),
        ("peak", incident.peak.strftime("%H:%M:%S") if incident.peak else "-"),
        ("peak events", _num(incident.peak_events)),
        ("errors", _num(incident.errors)),
        ("confidence", "%.0f" % incident.confidence),
    ]
    meta_html = "".join(
        '<div class="m"><span class="mk">%s</span><span class="mv">%s</span></div>' % (key, value)
        for key, value in meta
    )
    causes = incident.root_causes[:4]
    top_score = float(causes[0].score) if causes else 0.0
    causes_html = "".join(
        _cause_html(index, cause, top_score) for index, cause in enumerate(causes, 1)
    )
    extra = len(incident.root_causes) - len(causes)
    if extra > 0:
        causes_html += ('<div class="more">%d more cause candidate(s) in the JSON export</div>'
                        % extra)
    kinds = sorted({anomaly.kind for anomaly in incident.anomalies})
    spark = _incident_svg(incident, analysis)
    spark_html = (
        '<div class="inc-spark">%s<span class="note">errors per bucket</span></div>' % spark
        if spark else ""
    )
    return (
        '<article class="panel incident %s">'
        '<div class="inc-head"><span class="badge %s">%s</span><h3>%s</h3>%s</div>'
        '<div class="meta">%s</div>%s<div class="causes">%s</div>'
        '<div class="signals">signals: %s</div></article>'
        % (
            sev, sev, incident.severity_label, _esc(incident.title), state, meta_html,
            spark_html, causes_html, _esc(", ".join(kinds) if kinds else "none"),
        )
    )


def _template_rows(analysis: Analysis, top: int) -> str:
    rows_html = []
    for cluster in sorted(analysis.clusters, key=lambda c: (-c.count, c.cluster_id))[:top]:
        level = cluster.severity
        badge = "sev1" if level in ("ERROR", "CRITICAL") else (
            "sev2" if level == "WARNING" else "sev3")
        first = cluster.first_seen.strftime("%m-%d %H:%M:%S") if cluster.first_seen else "-"
        samples = "".join('<p class="ev-note mono">&#183; %s</p>' % _esc(sample)
                          for sample in cluster.samples[:1])
        rows_html.append(
            '<tr><td class="num">%s</td><td class="num%s">%s</td>'
            '<td><span class="badge %s">%s</span></td><td class="muted mono">%s</td>'
            '<td><div class="tmpl mono">%s</div>%s</td><td class="shape">%s</td></tr>'
            % (
                _num(cluster.count), " err" if cluster.error_count else "",
                _num(cluster.error_count), badge, _esc(level), _esc(first),
                _esc(_short(cluster.template, 96)), samples, _cluster_svg(cluster, analysis),
            )
        )
    return "".join(rows_html)


def _timeline_rows(analysis: Analysis, limit: int = 40) -> str:
    rows = analysis.timeline_rows()[-limit:]
    if not rows:
        return ""
    peak = max((float(row["events"]) for row in rows), default=1.0) or 1.0
    anomaly_buckets = {anomaly.bucket for anomaly in analysis.anomalies if anomaly.bucket}
    out = []
    for row in rows:
        bucket = row["bucket"]
        events = float(row["events"])
        errors = float(row["errors"])
        width = 100.0 * events / peak
        error_width = width * min(1.0, errors / events) if events else 0.0
        hit = bucket in anomaly_buckets
        tip = "%s -- %s events, %s errors, %s new template(s)" % (
            bucket.strftime("%m-%d %H:%M"), _num(events), _num(errors), row["new_templates"])
        out.append(
            '<tr%s><td class="mono">%s<span class="flag">!</span></td><td class="num">%s</td>'
            '<td class="num%s">%s</td><td class="num%s">%s</td>'
            '<td class="barcell"><div class="vb" style="width:%.1f%%" title="%s">'
            '<i style="width:%.1f%%"></i></div></td>'
            '<td class="tmpl mono">%s</td></tr>'
            % (
                ' class="hit"' if hit else "", bucket.strftime("%m-%d %H:%M"), _num(events),
                " err" if errors else "", _num(errors),
                " new" if row["new_templates"] else "", str(row["new_templates"]),
                width, _esc(tip), error_width, _esc(_short(str(row["top_template"]), 78)),
            )
        )
    return "".join(out)


def html_report(analysis: Analysis, top: int = 10, title: str = "logscope report") -> str:
    """Build a single-file dark HTML report; returns the document as a string."""
    hist = analysis.histogram()
    errors_by_bucket = analysis.error_histogram()
    keys = list(hist.keys())
    peak = max(hist.values()) if hist else 0
    titles = [
        "%s -- %s events, %s errors (%s)"
        % (key.strftime("%m-%d %H:%M"), _num(hist[key]), _num(errors_by_bucket.get(key, 0)),
           _pct(errors_by_bucket.get(key, 0), hist[key]))
        for key in keys
    ]
    bars = svg_bars(
        [float(value) for value in hist.values()],
        width=1100,
        height=112,
        error_values=[float(errors_by_bucket.get(key, 0)) for key in keys],
        titles=titles,
        aria_label="events per bucket, error share stacked in red",
    )
    axis_html = (
        '<div class="axis"><span>%s</span><span>peak %s events/bucket &#183; %d buckets</span>'
        "<span>%s</span></div>"
        % (
            keys[0].strftime("%Y-%m-%d %H:%M") if keys else "-",
            _num(peak), len(keys),
            keys[-1].strftime("%Y-%m-%d %H:%M") if keys else "-",
        )
    )
    incidents_html = "".join(
        _render_incident_html(incident, analysis) for incident in analysis.incidents[:top]
    ) or ('<div class="panel"><b>No incidents detected.</b> Every template stayed inside '
          "its baseline.</div>")

    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%(title)s</title><style>%(css)s</style></head>
<body><div class="wrap">
<div class="top"><div class="brand"><span class="glyph"></span>logscope</div>
<div class="chips"><span class="chip">v%(version)s</span>
<span class="chip">offline report</span><span class="chip">bucket %(bucket)s</span></div></div>
<h1>%(headline)s</h1>
<p class="sub"><b>%(origin)s</b> &nbsp;&#183;&nbsp; format %(fmt)s
 &nbsp;&#183;&nbsp; %(events)s events &nbsp;&#183;&nbsp; %(template_count)s templates
 &nbsp;&#183;&nbsp; %(span)s span &nbsp;&#183;&nbsp; parsed %(parsed)s of %(lines)s lines</p>
<div class="cards">%(cards)s</div>
%(levels)s
<h2>Volume across the run <span class="n">per %(bucket)s bucket, gaps filled with zero;
hover a bar for its numbers</span></h2>
<div class="panel"><div class="legend"><span><i class="sw total"></i>events</span>
<span><i class="sw err"></i>errors</span></div>%(bars)s%(axis)s</div>
<h2>Incidents <span class="n">%(inc_count)d ranked, grouped by time + template prefix</span></h2>
%(incidents)s
<h2>Top templates <span class="n">drain-style clusters, &lt;*&gt; = masked variable</span></h2>
<div class="panel"><table><thead><tr><th class="num">count</th><th class="num">errors</th>
<th>level</th><th>first seen</th><th>template</th><th class="shape">volume shape</th></tr></thead>
<tbody>%(template_rows)s</tbody></table></div>
<h2>Timeline <span class="n">last %(nrows)d buckets, rows marked ! carry an anomaly</span></h2>
<div class="panel"><table><thead><tr><th>bucket</th><th class="num">events</th>
<th class="num">errors</th><th class="num">new</th><th class="barcell">relative volume</th>
<th>leading template</th></tr></thead>
<tbody>%(timeline)s</tbody></table></div>
<p class="foot">Generated by logscope %(version)s -- offline, zero dependencies, deterministic.
Every number above comes from the log you passed in; no template, sample or figure is synthesised.</p>
</div></body></html>""" % {
        "title": _esc(title),
        "css": _CSS,
        "version": _esc(__import__("logscope").__version__),
        "bucket": _esc(_bucket_label(analysis.bucket_seconds)),
        "headline": _headline(analysis),
        "origin": _esc(analysis.origin),
        "fmt": _esc(analysis.fmt),
        "events": _num(analysis.events),
        "template_count": _num(analysis.template_count),
        "span": _human_duration(analysis.span_seconds),
        "parsed": _pct(analysis.stats.parsed, analysis.stats.lines),
        "lines": _num(analysis.stats.lines),
        "cards": _cards_html(analysis, peak),
        "levels": _levels_html(analysis),
        "bars": bars,
        "axis": axis_html,
        "inc_count": len(analysis.incidents),
        "incidents": incidents_html,
        "template_rows": _template_rows(analysis, top),
        "timeline": _timeline_rows(analysis),
        "nrows": min(40, len(analysis.timeline_rows())),
    }
