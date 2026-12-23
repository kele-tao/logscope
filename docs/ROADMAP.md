# Roadmap

The honest list of what logscope does not do yet, in rough priority order.
Anything cut from a release is recorded here rather than quietly dropped.

## Next

- **Stack folding.** Continuation-line detection (no timestamp, indented or
  starting with "at " / "Traceback" / "Caused by") attached to the parent event.
  A multi-line traceback is currently N events, which is the single biggest
  quality gap for application logs.
- **Per-host baselines.** Detecting that api-01 spikes while api-02 stays flat is
  a much stronger signal than a service-wide spike. Needs a `--group-by` flag
  and a per-group EWMA.
- **Trend-aware novelty.** The current novelty score is count x novelty against
  the whole file. A template that is rare *and* rising fast should rank higher
  than one that is rare and dead.
- **JUnit / pull-request annotations** next to the SARIF export, so `--fail-on`
  findings also land in a test report or on the diff that caused them.
- **Template curation file** (`logscope.toml`) for teams that want to pin known
  templates or suppress a noisy one without lowering `--threshold` globally.

## Known limits of the current implementation

- **Merged files are compared by wall clock.** Several files are read as one
  timeline and every timestamp is used exactly as written; a log mixing UTC and
  local-time offsets buckets by wall-clock time, not by instant. `--tz` does not
  exist yet.
- **One time window per run.** `--since`/`--until` apply to the whole merged
  run, not to individual files.
- **Kubernetes / Docker log prefix unwrapping.** Docker JSON is supported as
  JSON lines, but the inner `log`/`stream` envelope of `docker logs` and the
  CRI `2016-... stdout F` prefix are not peeled before template mining.
- **Windows Event Log export.** Only text logs are read.

## Not planned

- Streaming/daemon mode tailing a live file. This is a batch analyser; for live
  tailing, pipe the last N lines through stdin.
- A web UI. The HTML report is deliberately a single static file, and the SARIF
  export is how the same findings reach a bigger console.
