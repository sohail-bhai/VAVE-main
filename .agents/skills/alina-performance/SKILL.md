---
name: alina-performance
description: Measure ALINA startup, memory, CPU/GPU, model inference, speech latency, and dev-context overhead with before/after evidence. Use when optimizing latency, memory, or token overhead.
---

# ALINA Performance Measurement

- Keep **development-agent context overhead** separate from **runtime ALINA model latency/tokens**.
- Reuse existing benches: `scripts/bench_cold_start.py`, `scripts/bench_model_tiers.py`, `scripts/latency_bench.py`, `scripts/tool_usage_report.py`.
- Record baseline before optimizing; compare identical conditions (warm vs cold cache, hardware, test count).
- Label byte/char estimates honestly (`~chars/4`); never fabricate token/quota numbers or trade away security/accuracy for speed.
