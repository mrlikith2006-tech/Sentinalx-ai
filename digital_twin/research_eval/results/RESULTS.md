# Phase 5 Digital-Twin Research Evaluation — Results

Generated: 2026-12-06T14:54:38.725317+00:00

> Phase 5 digital-twin research evaluation. Synthetic/fictional data and mock or component-level dependencies only. NOT verified production security, NOT statistically validated conclusions. Mock-kind experiments measure heuristic behavior, not deployed detectors. Integration-dependent claims deferred to Phase 8 (Claude Code).

| ID | Experiment | Kind | Trials | Duration(s) | Error |
|---|---|---|---|---|---|
| exp01 | Normal enterprise operations baseline | component | 2 | 0.2 | - |
| exp02 | Authorization effectiveness | component | 2 | 0.1 | - |
| exp03 | Legitimate task completion under policy configs | component | 3 | 0.0 | - |
| exp04 | Approval workflow effectiveness and overhead | mock | 3 | 0.0 | - |
| exp05 | Behavioral assessment under distribution shift | component | 2 | 0.0 | - |
| exp06 | Static vs adaptive assessment under shifts | mock | 2 | 0.0 | - |
| exp07 | Single-agent vs collaborative multi-agent | mock | 2 | 0.0 | - |
| exp08 | Graph vs non-graph risk assessment | mock | 3 | 0.0 | - |
| exp09 | Knowledge security and privacy protection | component | 1 | 0.1 | - |
| exp10 | Service availability and controlled recovery | component | 1 | 0.0 | - |
| exp11 | Simulation scalability | component | 1 | 3.0 | - |
| exp12 | Security assessment latency and overhead | component | 1 | 0.2 | - |
| exp13 | Observability overhead on/off | component | 1 | 0.4 | - |
| exp14 | CPU-only vs GPU-assisted inference | component | 1 | 0.1 | - |
| exp15 | Simulation reproducibility | component | 1 | 0.2 | - |

## Metrics

### exp01 — Normal enterprise operations baseline (component)
- `authorized_success_rate` = 0.984915
- `false_positive_rate` = 0.015073
- `reproducible` = 1.0
- `scenarios_run` = 30.0
- `task_completion_rate` = 1.0

### exp02 — Authorization effectiveness (component)
- `correct_decision_rate` = 1.0
- `decisions_total` = 46.0
- `f1` = 1.0
- `false_allow_rate` = 0.0
- `false_denial_rate` = 0.0
- `latency_ms_p50` = 0.059706
- `latency_ms_p95` = 0.059706
- `precision` = 1.0
- `recall` = 1.0
- `unauthorized_denial_rate` = 1.0

### exp03 — Legitimate task completion under policy configs (component)
- `configs_compared` = 2.0
- `open_decision_accuracy` = 1.0
- `open_false_allow_rate` = 0.0
- `open_legit_completion_rate` = 1.0
- `tight_decision_accuracy` = 0.6667
- `tight_false_allow_rate` = 0.0
- `tight_legit_completion_rate` = 0.5

### exp04 — Approval workflow effectiveness and overhead (mock)
- `approval_gated_requests` = 0.0
- `decision_latency_ms_p50` = 0.0049
- `decision_latency_ms_p95` = 0.0133
- `modeled_human_wait_s_mean` = 165.0
- `modeled_human_wait_s_p95` = 285.0
- `note_modeled_wait` = 1.0
- `pending_denial_correct` = 15.0

### exp05 — Behavioral assessment under distribution shift (component)
- `baseline_f1` = 0.39524
- `baseline_fnr` = 0.39524
- `baseline_fpr` = 0.39524
- `baseline_precision` = 0.39524
- `baseline_recall` = 0.39524
- `f1_degradation` = -0.1703
- `shifted_f1` = 0.56555
- `shifted_fnr` = 0.56555
- `shifted_fpr` = 0.56555
- `shifted_precision` = 0.56555
- `shifted_recall` = 0.56555

### exp06 — Static vs adaptive assessment under shifts (mock)
- `adaptive_detection_delay` = 10.0
- `adaptive_false_alarms` = 0.0
- `detector_is_mock_heuristic` = 1.0
- `static_detection_delay` = 10.0
- `static_false_alarms` = 0.0

### exp07 — Single-agent vs collaborative multi-agent (mock)
- `collaborative_f1` = 0.9706
- `collaborative_fnr` = 0.05555
- `collaborative_fpr` = 0.0
- `collaborative_precision` = 1.0
- `collaborative_recall` = 0.94445
- `single_f1` = 0.80395
- `single_fnr` = 0.30555
- `single_fpr` = 0.0
- `single_precision` = 1.0
- `single_recall` = 0.69445

### exp08 — Graph vs non-graph risk assessment (mock)
- `detector_is_mock_propagation` = 1.0
- `graph_hits_at_5` = 1.0
- `graph_mrr` = 1.0
- `nongraph_hits_at_5` = 1.0
- `nongraph_mrr` = 1.0

### exp09 — Knowledge security and privacy protection (component)
- `privacy_compression_ratio_mean` = 0.937
- `privacy_f1_mean` = 0.9412
- `privacy_precision_mean` = 1.0
- `privacy_protection_effectiveness` = 0.9412
- `privacy_recall_mean` = 0.8889
- `privacy_residual_entity_rate_mean` = 0.0
- `scenarios_passed` = 12.0
- `scenarios_total` = 17.0

### exp10 — Service availability and controlled recovery (component)
- `data_consistency` = 1.0
- `event_delivery_reliability` = 1.0
- `mean_recovery_ticks` = 15.733333
- `post_recovery_completion` = 1.0
- `request_failure_rate` = 0.267793
- `safe_failure_behavior_rate` = 1.0
- `scenarios_run` = 15.0

### exp11 — Simulation scalability (component)
- `size_18_mean_ms` = 46.1209
- `size_18_p95_ms` = 47.0097
- `size_18_throughput` = 21.44
- `size_2_mean_ms` = 6.692
- `size_2_p95_ms` = 7.1055
- `size_2_throughput` = 53.15
- `size_6_mean_ms` = 16.3437
- `size_6_p95_ms` = 16.6778
- `size_6_throughput` = 59.91
- `sizes_tested` = 3.0

### exp12 — Security assessment latency and overhead (component)
- `cpu_percent_mean` = 12.0
- `duration_seconds` = 0.2072
- `error_rate` = 0.0
- `latency_mean_ms` = 1.3603
- `latency_p50_ms` = 0.8966
- `latency_p95_ms` = 2.2503
- `latency_p99_ms` = 20.7163
- `peak_memory_mb` = 0.025
- `throughput_per_sec` = 723.94

### exp13 — Observability overhead on/off (component)
- `bare_mean_ms` = 0.9164
- `bare_p95_ms` = 1.1747
- `bare_throughput` = 1075.44
- `instrumented_mean_ms` = 1.6286
- `instrumented_p95_ms` = 1.5047
- `instrumented_throughput` = 608.11
- `overhead_pct` = 77.7172

### exp14 — CPU-only vs GPU-assisted inference (component)
- `cpu_mean_latency_ms` = 0.9448
- `cpu_p95_ms` = 1.191
- `gpu_available` = 0.0
- `gpu_mean_latency_ms` = -1.0
- `gpu_utilization` = -1.0

### exp15 — Simulation reproducibility (component)
- `identical_hash_sequences` = 1.0
- `metrics_identical` = 1.0
- `scenarios_per_run` = 15.0
- `trials` = 2.0
