# Stage 0 experiments

This directory contains the cleaned, reproducible Stage 0 investigation that
shaped WebHands v0.1:

- [`REPORT.md`](REPORT.md) — findings, setup, comparisons and conclusions;
- [`scripts/`](scripts/) — local fixture server, model-request proxy, runner and
  probes (`test1`–`test7`);
- [`results/summary.json`](results/summary.json) — cleaned per-run metrics
  (no page content, no raw logs, no model request bodies).

All data is fake. The archived probes are historical experiments; the current
project tests live in [`tests/`](../../../tests/).
