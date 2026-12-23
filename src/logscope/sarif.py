"""SARIF 2.1.0 export: incidents as code-scanning results.

GitHub code scanning, Azure DevOps and most CI dashboards ingest Static
Analysis Results Interchange Format (SARIF). Writing it from the same ranked
incidents the terminal and the HTML report show means ``--fail-on error`` no
longer has to be read from a log tail: the incidents appear in the "Security"
tab with the evidence attached.

One SARIF result is one incident. The rule id names the anomaly family that
opened it (a brand-new error class, an error burst, a rate spike, ...), the
severity maps to the SARIF level, and the ranked causes plus their evidence
lines travel in the result's ``properties`` bag, where nothing is truncated.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json

__all__ = ["SARIF_VERSION", "SARIF_SCHEMA", "sarif_report", "sarif_json"]

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
INFO_URI = "https://github.com/kele-tao/logscope"

#: kind -> (rule id suffix, rule name, level, short description)
_RULES: dict[str, tuple[str, str, str, str]] = {
    "new-errors": (
        "new-errors", "New error class", "error",
        "A warning-or-worse template fired for the first time after the warm-up window.",
    ),
    "error-burst": (
        "error-burst", "Error burst", "error",
        "One error template concentrated far more events into a bucket than its own average.",
    ),
    "spike": (
        "rate-spike", "Rate spike", "warning",
        "A template ran at least twice its EWMA baseline and several robust deviations above it.",
    ),
    "burst": (
        "sustained-burst", "Sustained burst", "warning",
        "A template's trailing volume is far above its file-wide average.",
    ),
    "new": (
        "new-template", "New warning class", "warning",
        "A warning template appeared for the first time after the warm-up window.",
    ),
    "first-seen": (
        "first-seen", "First seen template", "warning",
        "A template was first observed after the warm-up window.",
    ),
    "incident": (
        "incident", "Incident", "warning",
        "Anomalies grouped into an incident by time proximity and template relation.",
    ),
}

#: PascalCase rule names (SARIF wants an identifier, not a sentence).
_RULE_NAMES = {
    "new-errors": "NewErrorClass",
    "error-burst": "ErrorBurst",
    "spike": "RateSpike",
    "burst": "SustainedBurst",
    "new": "NewWarningClass",
    "first-seen": "FirstSeenTemplate",
    "incident": "Incident",
}

#: Which anomaly family names the incident when several fired together.
_PRIORITY = ("new-errors", "error-burst", "spike", "burst", "new", "first-seen")

_EPOCH = _dt.datetime(1970, 1, 1)


def _kind_for(incident) -> str:
    """Pick the most telling anomaly family of an incident."""
    kinds: set[str] = set()
    for cause in incident.root_causes:
        kinds.update(cause.kinds)
    for anomaly in incident.anomalies:
        kinds.add(anomaly.kind)
    for kind in _PRIORITY:
        if kind in kinds:
            return kind
    if incident.anomalies:
        return incident.anomalies[0].kind
    return "incident"


def _rule_id(kind: str) -> str:
    return "logscope/" + _RULES.get(kind, _RULES["incident"])[0]


def _rule(kind: str) -> dict[str, object]:
    suffix, name, level, text = _RULES.get(kind, _RULES["incident"])
    return {
        "id": "logscope/" + suffix,
        "name": _RULE_NAMES.get(kind, "Incident"),
        "shortDescription": {"text": name},
        "fullDescription": {"text": text},
        "helpUri": INFO_URI,
        "defaultConfiguration": {"level": level},
        "properties": {"tags": ["logging", "reliability", kind]},
    }


def _fingerprint(incident) -> str:
    """Stable identity of an incident across runs on the same log."""
    template = incident.root_causes[0].template if incident.root_causes else ""
    start = incident.start.isoformat() if incident.start else ""
    seed = "%s|%s|%s" % (incident.severity_label, template, start)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def _when(value: _dt.datetime | None) -> str | None:
    return value.isoformat(sep=" ") if value else None


def _cause(cause) -> dict[str, object]:
    return {
        "template": cause.template,
        "score": round(float(cause.score), 2),
        "level": cause.level,
        "events": cause.events,
        "kinds": list(cause.kinds),
        "reasons": list(cause.reasons),
        "evidence": list(cause.evidence),
    }


def _location(origin: str, causes: list[str]) -> dict[str, object]:
    """Physical file when there is exactly one file, logical templates always."""
    location: dict[str, object] = {}
    if origin and origin not in ("<stdin>", "<stream>", "<memory>") and " + " not in origin:
        location["physicalLocation"] = {
            "artifactLocation": {"uri": origin.replace("\\", "/")}
        }
    if causes:
        location["logicalLocations"] = [
            {"name": template, "kind": "function",
             "fullyQualifiedName": "logscope.template/" + template}
            for template in causes
        ]
    return location


def _result(analysis, incident, rule_index: int) -> dict[str, object]:
    kind = _kind_for(incident)
    causes = [_cause(cause) for cause in incident.root_causes[:5]]
    lead = incident.root_causes[0] if incident.root_causes else None
    message = incident.summary()
    if lead is not None and lead.reasons:
        message += " | top cause: " + lead.reasons[0]
    result: dict[str, object] = {
        "ruleId": _rule_id(kind),
        "ruleIndex": rule_index,
        "level": "error" if incident.severity == "CRITICAL" else "warning",
        "message": {"text": message},
        "fingerprints": {"logscope/v1": _fingerprint(incident)},
        "locations": [_location(analysis.origin, [str(c["template"]) for c in causes])],
        "properties": {
            "severity": incident.severity,
            "severity_label": incident.severity_label,
            "confidence": round(float(incident.confidence), 1),
            "start": _when(incident.start),
            "peak": _when(incident.peak),
            "end": _when(incident.end),
            "still_open": incident.still_open,
            "events": incident.events,
            "errors": incident.errors,
            "anomalies": len(incident.anomalies),
            "causes": causes,
        },
    }
    return result


def sarif_report(analysis, top: int = 10) -> dict[str, object]:
    """Build the SARIF 2.1.0 document for an :class:`Analysis`."""
    from logscope import __version__

    incidents = sorted(
        analysis.incidents,
        key=lambda incident: (
            0 if incident.severity == "CRITICAL" else 1,
            incident.start or _EPOCH,
            incident.incident_id,
        ),
    )[: max(1, top)]

    kinds = [_kind_for(incident) for incident in incidents]
    rule_kinds: list[str] = []
    for kind in kinds:
        if kind not in rule_kinds:
            rule_kinds.append(kind)
    rules = [_rule(kind) for kind in rule_kinds]
    results = [
        _result(analysis, incident, rule_kinds.index(kind))
        for incident, kind in zip(incidents, kinds, strict=True)
    ]

    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "logscope",
                        "version": __version__,
                        "informationUri": INFO_URI,
                        "rules": rules,
                    }
                },
                "invocations": [
                    {
                        "executionSuccessful": True,
                        "properties": {
                            "events": analysis.events,
                            "templates": analysis.template_count,
                            "anomalies": len(analysis.anomalies),
                            "incidents": len(analysis.incidents),
                        },
                    }
                ],
                "results": results,
            }
        ],
    }


def sarif_json(analysis, top: int = 10) -> str:
    """The SARIF document as formatted JSON text."""
    return json.dumps(sarif_report(analysis, top), indent=2, ensure_ascii=False)
