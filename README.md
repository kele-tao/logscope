# logscope

**English** | [简体中文](README.zh-CN.md)

**Point logscope at 20,000 lines of log and get back the incident, its ranked causes, and the exact lines that prove it.**

[![ci](https://github.com/kele-tao/logscope/actions/workflows/ci.yml/badge.svg)](https://github.com/kele-tao/logscope/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![tests](https://img.shields.io/badge/tests-177%20passing-brightgreen)
![deps](https://img.shields.io/badge/runtime%20deps-0-informational)

![logscope incidents](docs/screenshot.png)

`logscope incidents examples/app.log --top 2` -- the terminal view; `report` below.

## The problem

Something broke at 09:12. You have the log: 20,000 lines of mostly identical
`INFO` noise, the incident spread over four unrelated templates, and `grep ERROR`
giving you 2,098 hits that are 100% true and 0% useful. *When did this start,
what changed first, which template is the cause and which are symptoms* cannot be
answered by reading lines -- and by then the incident is an hour old.

`grep`/`awk` count lines but do not understand templates. Grafana/Loki and
Elastic need a cluster, an index and an ingest pipeline; paid APM products only
cover logs that already flow into them. There was no *read the file you already
have, on your laptop, in one command* option. `logscope` is that option: one
file, zero dependencies, no network, and a ranked answer before your coffee
finishes brewing.

## What it does

- **Streams five log dialects with constant memory.** JSON lines, RFC 5424/3164
  syslog, nginx/apache combined access logs, Python `logging` output, and a
  timestamp-scavenging fallback; auto-detection reports its work (`logscope formats`).
- **Mines templates Drain-style instead of grepping.** Variables are masked to
  `<*>`, so `user alice failed from 10.0.0.1` and `user bob failed from 10.0.0.2`
  collapse into one template; meaningful values such as `status=500` stay literal
  so an error class never merges with a success.
- **Detects four kinds of anomaly** against a rolling baseline: rate spikes
  (EWMA + robust z-score), trailing bursts, first-seen templates and brand-new
  error classes, each with a one-line explanation written for a human.
- **Groups anomalies into incidents** by time proximity *and* template relation,
  merging overlapping windows -- one outage with four symptoms is one incident
  with four ranked causes.
- **Ranks root causes with evidence.** Severity first, then novelty, first-mover
  timing and error density; every candidate says why it was chosen and quotes
  the raw lines that prove it.
- **Renders a self-contained dark HTML report.** Inline SVG charts with per-bucket
  hover readouts, a log-level breakdown, one card per incident with ranked causes
  and evidence, and anomaly rows flagged in the timeline. No CDN, no JavaScript.
- **Merges several logs into one timeline.** Each file keeps its own dialect
  detection, so one outage spanning two services stays one incident.
- **Fits a CI gate.** `--fail-on error` exits 1 on a critical incident; `--json`
  gives the same numbers to a script and `logscope sarif` writes SARIF 2.1.0 for
  GitHub code scanning.

## Install

logscope is **not on PyPI yet**. Install from source -- one package, no runtime
dependencies, Python 3.10+ only:

```bash
git clone https://github.com/kele-tao/logscope
cd logscope
pip install -e .
python -m logscope --help    # or run it without installing
```

## Usage

### 1. Get the picture in one command

```console
$ logscope analyze examples/app.log --top 4
  analyze  examples/app.log
format python | 20,000 events | 27 templates | 27m span | bucket 1m
  2098 errors (10.5%) | 1463 warnings | 7 anomalies in 2 incidents
  levels  ERROR 2,098 | WARNING 1,463 | INFO 9,927 | DEBUG 6,512

  volume ███████████████████████████   peak 741/bucket
  errors ▃▂▅▇███▇▆▄▄▃▂▁  peak 242/bucket

  TEMPLATES BY VOLUME
     count     err  level     first seen  template
     2,436       0  INFO      09:00:00    db query completed table=<*> rows=<*> duration=<*>
     1,834       0  INFO      09:00:02    request handled method=POST path=<*> status=200 duration=<*>
     1,826       0  INFO      09:00:01    cache hit key=<*> ttl=<*>
     1,819       0  INFO      09:00:00    request handled method=GET path=<*> status=200 duration=<*>
  ... 23 more templates (raise --top to see them)

  FINDINGS 2 incident(s), 7 anomalies -- run 'logscope incidents' for the timeline
  SEV-1  new error class: checkout failed user=<*> reason=upstream_timeout order=<*>
  SEV-3  rate spike: still degraded replicas=<*> target=<*>
```

### 2. Get the incident, its causes and the evidence

```console
$ logscope incidents examples/app.log --top 1
  SEV-1  new error class: checkout failed user=<*> reason=upstream_timeout order=<*>
       09:12:24 -> 09:25:58 (14m)  recovered  peak 09:13:00  1037 events / 2098 errors  confidence 90
       ▂▅▇███▇▆▄▄▃▂▁ errors across the incident

       -> cause 1 checkout failed user=<*> reason=upstream_timeout order=<*>  score 19.5
          - new error class -- this template never fired before the incident
          - first mover -- fired within a minute of the incident opening
          - 100% of its events are errors
          > 2026-05-12 09:13:04.971 ERROR checkout checkout failed user=bob reason=upstream_timeout order=f3d1f5e4
          > 2026-05-12 09:13:06.267 ERROR payments checkout failed user=carol reason=upstream_timeout order=e1015d0d
          cause 2 circuit breaker open dependency=<*> failures=<*>  score 19.5
          - new error class -- this template never fired before the incident
          - first mover -- fired within a minute of the incident opening
          - 100% of its events are errors
          > 2026-05-12 09:13:01.164 ERROR api circuit breaker open dependency=catalog failures=31
          > 2026-05-12 09:13:05.376 ERROR db circuit breaker open dependency=payments failures=51
          cause 3 connection pool exhausted pool=<*> waiting=<*>  score 17.0
          - new error class -- this template never fired before the incident
          - first mover -- fired within a minute of the incident opening
          - 100% of its events are errors
          > 2026-05-12 09:12:24.147 ERROR checkout connection pool exhausted pool=15004 waiting=32526
          > 2026-05-12 09:12:24.633 ERROR payments connection pool exhausted pool=/v1/search waiting=82057
          ... 2 more cause candidate(s)
       signals: new, new-errors
```

Note what it found without being told anything: the deploy moved first, the
checkout failure is a template that **never existed before minute 12** and is
100% errors. Nothing is hard-coded -- the same binary finds the equivalent story
in an nginx log, where `status=503` appears for the first time at minute 13.

### 3. Get a shareable HTML report

```console
$ logscope report examples/app.log --out report.html
wrote report.html (48,532 bytes, 2 incidents, 7 anomalies)
```

The file is one self-contained document: inline SVG charts, inline CSS, no
scripts, no external requests. The volume chart stacks the error share on total
traffic in red and gives every bar its exact counts as a native hover tooltip --
which is why the incident at 09:12 is visible at a glance even though total
throughput never moved. Each incident is a card holding its window, confidence,
an error sparkline and a ranked cause list whose score bars are drawn relative to
the top cause. Committed samples: [docs/report-sample.html](docs/report-sample.html)
(screenshotted below) and [docs/nginx-report.html](docs/nginx-report.html).

![logscope HTML report](docs/report.png)

### 4. Other workflows

```console
$ logscope timeline examples/app.log --since 09:12 --until 09:20
  bucket         events   errors   new  leading template
  05-12 09:12       741      103    19  ████████████████████████████ deploy starting version=<*> commit=<*>
  05-12 09:13       741       64     5  ████████████████████████████ db query completed table=<*> rows=<*> duratio…
  05-12 09:14       741      138     0  ████████████████████████████ db query completed table=<*> rows=<*> duratio…
  05-12 09:15       740      213     0  ████████████████████████████ retry scheduled attempt=<*> operation=<*> bac…
  05-12 09:16       741      242     0  ████████████████████████████ retry scheduled attempt=<*> operation=<*> bac…
  05-12 09:17       741      235     0  ████████████████████████████ retry scheduled attempt=<*> operation=<*> bac…
  05-12 09:18       741      241     0  ████████████████████████████ circuit breaker open dependency=<*> failures=…
  05-12 09:19       740      217     0  ████████████████████████████ retry scheduled attempt=<*> operation=<*> bac…

  8 buckets | 0 anomalies | 0 still open at end of log
```

In a terminal each bar is cyan with its error share painted red, so those rows
read as "same traffic, growing failure share".

```console
$ logscope formats examples/nginx.log
examples/nginx.log  (200 sampled lines)

     jsonl         0
     syslog        0
  -> cli         600
     python        0
     text        200

  detected: cli
```

Several files are one timeline -- dialects are detected per file and merged:

```console
$ logscope analyze examples/app.log examples/nginx.log --top 2
  analyze  examples/app.log + examples/nginx.log
format python+cli | 24,000 events | 41 templates | 27m span | bucket 1m
  2613 errors (10.9%) | 1465 warnings | 15 anomalies in 2 incidents
  levels  ERROR 2,613 | WARNING 1,465 | INFO 13,410 | DEBUG 6,512

  volume ███████████████████████████   peak 890/bucket
  errors ▃▂▅▇███▇▆▅▄▃▂▁  peak 311/bucket

  TEMPLATES BY VOLUME
     count     err  level     first seen  template
     2,436       0  INFO      09:00:00    db query completed table=<*> rows=<*> duration=<*>
     1,834       0  INFO      09:00:02    request handled method=POST path=<*> status=200 duration=<*>
  ... 39 more templates (raise --top to see them)

  FINDINGS 2 incident(s), 15 anomalies -- run 'logscope incidents' for the timeline
  SEV-1  new error class: checkout failed user=<*> reason=upstream_timeout order=<*>
  SEV-3  rate spike: still degraded replicas=<*> target=<*>
```

The same incidents as SARIF 2.1.0, for code scanning: one result per incident
whose rule id names the anomaly family (`logscope/new-errors` here), severity
mapped to the SARIF level, a stable fingerprint, the source file as physical
location, and the ranked causes with evidence lines in `properties`:

```console
$ logscope sarif examples/app.log --out findings.sarif
wrote findings.sarif (13,268 bytes, 2 SARIF result(s) from 2 incident(s))
```

```console
$ tail -f /var/log/app.log | logscope analyze - --grep timeout --min-level ERROR --json
$ logscope incidents app.log --fail-on error   # exits 1 when a SEV-1 exists
$ echo $?
1
```

### Flags that matter

| Flag | Meaning |
| --- | --- |
| `--format auto\|jsonl\|syslog\|cli\|python\|text` | force a dialect instead of auto-detecting |
| `--bucket 30s\|1m\|5m\|1h` | histogram width; default is chosen from the log span |
| `--since` / `--until` | ISO timestamps, or clock times like `09:12`, or relative `15m`/`2h`/`1d` |
| `--grep REGEX` / `--invert` | keep/drop events whose raw line matches |
| `--min-level LEVEL` | DEBUG, INFO, WARNING, ERROR, CRITICAL |
| `--threshold 0-1` | template similarity; lower merges more aggressively (default 0.7) |
| `--top N` | how many templates / incidents / rows to show |
| `--json` | machine-readable output on every analysis command |
| `--out FILE` | `report` writes HTML, `sarif` writes SARIF 2.1.0 (`--json` sends the SARIF to stdout) |
| `--fail-on warning\|error\|any` | exit 1 when findings reach that level |
| `--color auto\|always\|never` | ANSI control, honours `NO_COLOR` and `FORCE_COLOR` |

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | analysis completed, nothing crossed `--fail-on` |
| 1 | findings crossed the `--fail-on` threshold (CI gate failed) |
| 2 | usage error: bad flag, unreadable file, unparsable time, bad regex |

## How it works

```mermaid
flowchart LR
    A[log file / stdin] --> B{detect dialect}
    B --> C[jsonl | syslog | cli | python | text]
    C --> D[normalise Event: ts, level, message]
    D --> E[tokenize + mask variables]
    E --> F[template cluster bucket]
    F --> G[(per-template histogram)]
    G --> H[EWMA / z-score spike]
    G --> I[trailing burst]
    G --> J[first-seen template]
    G --> K[new error class]
    H --> L[anomaly + explanation]
    I --> L
    J --> L
    K --> L
    L --> M[group by time + template prefix]
    M --> N[rank root causes]
    N --> O[terminal | JSON | HTML | SARIF]
```

Each line becomes an `Event` (timestamp, level, message, source) and is folded
into a template cluster on the spot; nothing is retained per line, so memory
stays flat as the file grows. A cluster is keyed by its masked token sequence,
and a new sequence is compared against at most 64 live candidates in a bucket
keyed by token count and first token, using a positional similarity walk: above
`--threshold` merges, below becomes a new template. The hot path memoises the
variable detector and short-circuits repeats through an exact-match dictionary,
which keeps a 5 MB file under two seconds. Several files are read one after
another through the same pipeline, so a file boundary never splits a template
or an incident.

Detection is explainable rather than a black box; every template keeps a
per-minute histogram. The spike detector trains an EWMA over the first five
buckets, then flags any later bucket that is above the EWMA, several robust
deviations (MAD-based) away from it *and* at least twice the expected rate. The
burst detector compares the trailing 8% of buckets to the file-wide average. The
new-error detector fires when a WARNING-or-worse template's first occurrence
lands after the warm-up window -- the 'error class we have never seen'.

Incidents join anomalies that are within three buckets *and* related (same
template prefix, same template, a shared literal token, or both error-class),
merging overlapping windows. Root causes are ranked by an explicit rubric -- new
error class, first mover, error density, volume -- rather than by adding raw
scores, because a z-score of 20 and a count of 1000 are not the same unit and a
chatty warning template must not beat the error class that actually broke.

## Design decisions

**1. Zero runtime dependencies, including the report.** `jinja2` for the HTML and
`jsonschema` for config would double the install size and the audit surface for
output that is generated exactly once. The report is a few hundred lines of
`%`-formatting around an inline SVG chart builder, which is also why it opens
from a USB stick with no network; the cost is hand-composed HTML that must be
escaped carefully, which is why `test_html_report_escapes_untrusted_text` exists.

**2. Templates over full-text search.** Elasticsearch-style tokenisation would
be faster to write and much worse to read: the output is a hits list, not a
story. Masking to a skeleton turns 20,000 lines into 27 templates and makes
'this error class never existed before 09:13' a question you can ask. The
tradeoff: masking is heuristic, so a literal-looking variable needs the small
`_MASK_NEXT_AFTER` key list, and that list will never be complete.

**3. Explainable heuristics over a learned model.** A learned detector might
score better on a benchmark and be impossible to trust in an incident: 'why did
it flag this?' has to be an answer you can paste into a ticket. Every anomaly
names its statistic and threshold, every root cause names the rubric items that
earned it points. The tradeoff, recorded in [docs/ROADMAP.md](docs/ROADMAP.md):
this misses anomalies that do not look like a spike, a burst or a new class.

## Performance

Measured with `python benchmarks/run.py --scale` (median of 3 runs, in-process,
on a laptop that was busy with other work, so treat them as a lower bound).
The script generates its own inputs with `benchmarks/gen.py`:

```
| input | MB | median | throughput | templates | anomalies | incidents | peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5,000 lines | 0.46 | 0.15s | 3.0 MB/s | 27 | 5 | 1 | 0.2 |
| 20,000 lines | 1.85 | 0.62s | 3.0 MB/s | 27 | 7 | 2 | 0.2 |
| 60,000 lines | 5.56 | 1.84s | 3.0 MB/s | 27 | 7 | 2 | 0.8 |
```

Peak memory is `tracemalloc` for the small inputs; for the scale test the harness
spawns `logscope` and polls its working set through `psapi` (Windows) or
`getrusage` (POSIX), so it is the real high-water mark of a real process:

```
scale: 2,100,000 lines, 194.6 MB -> 66.9s end-to-end, 25.6 MiB peak RSS, 2.9 MB/s
```

A 195 MB log costs 67 seconds and **25.6 MiB of resident memory**, while
`tracemalloc` sees under 1 MiB of live objects at 60,000 lines: the resident cost
is the interpreter plus per-template state, not the file. Memory does not grow
with the file; time does. If you need to grep 200 MB in two seconds use
`ripgrep` -- logscope spends its time building templates and baselines.

The two hot spots were found by profiling and fixed rather than papered over: the
variable detector is memoised (`lru_cache`), and repeated masked sequences
short-circuit through a dictionary before the similarity walk.

## Comparison

| | logscope | [Drain3](https://github.com/logpai/Drain3) | [GoAccess](https://goaccess.io/) | Grafana Loki |
| --- | --- | --- | --- | --- |
| Install | `pip install -e .` (stdlib only) | pip + numpy/scipy | C binary | server + agents |
| Input | 5 dialects, auto-detected | text lines you pre-parse | web access logs only | needs a pipeline |
| Finds incidents | yes, grouped and ranked | no (templates only) | no (traffic stats) | via LogQL you write |
| Root-cause ranking | yes, with evidence and reasons | no | no | no |
| HTML report offline | yes, single file | no | yes | no |
| SARIF 2.1.0 export | yes (`logscope sarif`) | no | no | no |
| Runs on a laptop, no service | yes | yes (library) | yes | no |

Drain3 is the reference implementation of the mining algorithm this borrows
from, and a better *library* for embedding template extraction in a larger
pipeline -- more mature, more configurable, actively maintained. GoAccess beats
logscope at real-time web dashboards and understands more access-log formats.
Loki is the right answer once you need retention, cross-service queries and
alerting. logscope is what you run when you have a file -- or a handful -- and
five minutes.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md) for the full honest list:

1. **Stack folding** -- a multi-line traceback is currently N events, and that
   is the biggest quality gap for application logs.
2. **Per-host baselines** -- `--group-by host`, so api-01 spiking while api-02
   stays flat reads as a host problem rather than a service-wide one.
3. **JUnit / PR annotation output** next to the SARIF export.
4. **A `logscope.toml`** to pin or suppress known templates without lowering the
   global threshold.

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md):
no new dependencies without a justification, every behaviour gets a test, and
every number in this README comes from a command someone else can run. Security
policy in [SECURITY.md](SECURITY.md).

```bash
git clone https://github.com/kele-tao/logscope && cd logscope
pip install -e ".[dev]"
ruff check . && pytest -q
```

## License

MIT (c) 2026 kele. See [LICENSE](LICENSE).
