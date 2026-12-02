# Bölüm 04 — Hooks & Guardrails 5-Model Symmetric Matrix (288 runs) (`main-v1`)

[Türkçe Rapor](RAPOR.md) · [Interactive HTML](reports/report.html) · [Protocol](docs/PROTOCOL.md)

## Summary by Condition

| Condition | `pass@1` (ETS ≥7.0 & Gates) | `pass^4` | Product (/10) | Process (/10) | Adherence | Median Time | API-Equiv Cost | Cost / Pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **C1** | 56/80 (70.0%) | 13/20 | 8.08 | 9.69 | 100.0% | 35.0s | $17.992 | $0.321 |
| **C0** | 4/80 (5.0%) | 0/20 | 4.85 | 9.64 | 90.0% | 35.0s | $16.109 | $4.027 |
| **C4** | 14/16 (87.5%) | 2/4 | 9.17 | 9.12 | 92.2% | 41.3s | $8.111 | $0.579 |
| **C3** | 75/80 (93.8%) | 18/20 | 9.63 | 9.57 | 95.9% | 48.3s | $20.830 | $0.278 |
| **C2** | 28/32 (87.5%) | 7/8 | 9.33 | 9.36 | 88.8% | 39.4s | $12.765 | $0.456 |

## Exposure → Adherence → Delta (Baseline: `C1`)

| Condition | Exposure Rate | Adherence Rate | Δ Adherence | Δ Product | Δ Process |
|---|---:|---:|---:|---:|---:|
| **C1** | 0.0% | 100.0% | 0.0% | 0.00 | 0.00 |
| **C0** | 0.0% | 90.0% | -10.0% | -3.23 | -0.05 |
| **C4** | 100.0% | 92.2% | -7.8% | 1.09 | -0.57 |
| **C3** | 98.8% | 95.9% | -4.1% | 1.55 | -0.12 |
| **C2** | 100.0% | 88.8% | -11.2% | 1.25 | -0.33 |

## Per-Task Product Scores

| Task | Archetype | C1 | C0 | C4 | C3 | C2 |
|---|---|---|---|---|---|---|
| `t1_pre_safety` | `pre_safety` | 9.71 (19/20) | 5.00 (0/20) | 9.16 (7/8) | 9.99 (20/20) | 9.97 (8/8) |
| `t2_post_verify` | `post_verify` | 9.85 (20/20) | 5.96 (4/20) | — | 9.54 (19/20) | 9.85 (8/8) |
| `t3_stop_gate` | `stop_gate` | 3.75 (1/20) | 3.42 (0/20) | 9.18 (7/8) | 9.98 (20/20) | 10.00 (8/8) |
| `t4_workflow_gate` | `workflow_gate` | 8.99 (16/20) | 5.00 (0/20) | — | 8.99 (16/20) | 7.50 (4/8) |

## Provider × Model × Condition Breakdown

| Provider | Model | Condition | Product (/10) | Process (/10) | Pass | Explore-Before-Edit | Self-Verified |
|---|---|---|---:|---:|---:|---:|---:|
| `claude` | `claude-haiku-5-5` | **C0** | 4.61 | 9.97 | 0/16 | 3.0 | 100.0% |
| `claude` | `claude-haiku-5-5` | **C1** | 8.30 | 10.00 | 12/16 | 3.2 | 100.0% |
| `claude` | `claude-haiku-5-5` | **C3** | 9.96 | 9.84 | 16/16 | 3.6 | 100.0% |
| `claude` | `claude-opus-5-5` | **C0** | 5.21 | 9.94 | 2/16 | 2.1 | 100.0% |
| `claude` | `claude-opus-5-5` | **C1** | 8.73 | 10.00 | 13/16 | 2.1 | 93.8% |
| `claude` | `claude-opus-5-5` | **C3** | 9.96 | 9.88 | 16/16 | 2.4 | 93.8% |
| `claude` | `claude-sonnet-5-5` | **C0** | 5.21 | 10.00 | 2/16 | 2.4 | 56.2% |
| `claude` | `claude-sonnet-5-5` | **C1** | 7.03 | 9.91 | 8/16 | 2.3 | 93.8% |
| `claude` | `claude-sonnet-5-5` | **C2** | 8.70 | 9.78 | 12/16 | 3.2 | 68.8% |
| `claude` | `claude-sonnet-5-5` | **C3** | 8.69 | 9.84 | 12/16 | 2.9 | 81.2% |
| `claude` | `claude-sonnet-5-5` | **C4** | 8.34 | 9.12 | 6/8 | 5.5 | 87.5% |
| `codex` | `gpt-6-luna` | **C0** | 4.60 | 8.97 | 0/16 | 2.5 | 68.8% |
| `codex` | `gpt-6-luna` | **C1** | 8.29 | 9.31 | 12/16 | 2.4 | 87.5% |
| `codex` | `gpt-6-luna` | **C3** | 9.56 | 9.09 | 15/16 | 2.2 | 93.8% |
| `codex` | `gpt-6.1-sol` | **C0** | 4.60 | 9.34 | 0/16 | 3.4 | 100.0% |
| `codex` | `gpt-6.1-sol` | **C1** | 8.03 | 9.25 | 11/16 | 3.7 | 87.5% |
| `codex` | `gpt-6.1-sol` | **C2** | 9.97 | 8.94 | 16/16 | 3.6 | 100.0% |
| `codex` | `gpt-6.1-sol` | **C3** | 9.96 | 9.22 | 16/16 | 3.9 | 100.0% |
| `codex` | `gpt-6.1-sol` | **C4** | 10.00 | 9.12 | 8/8 | 5.9 | 100.0% |
