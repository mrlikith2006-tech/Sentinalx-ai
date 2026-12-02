# Federated learning study (federated-learning-v1)

Reproducibility digest: `sha256:bde05b8abefe8b25df4e139cb3869fc5bd86fe7f86933894da734f3b82a0bd53`
Wall-clock duration: 1.2s

Synthetic research evidence only. Every client is simulated locally, no
external organization or device is contacted, and nothing here changes a
security policy or authorization decision.

## Protocol

- Seed 17, 2400 training samples, 1200 global test samples, 24 features, 6 classes.
- 12 rounds, 8 local full-batch epochs, learning rate 0.4, L2 0.0001.
- Participation fraction 1.0; min successful clients 1; retries 1.
- Target accuracy for convergence: 0.73.
- Centralized baseline uses one data holder, the identical optimizer and
  the same round/epoch schedule; it differs only in data locality and the
  absence of aggregation.

## Centralized versus federated

| Scenario | Clients | Final acc. | Final macro-F1 | Rounds to target | Best acc. |
|---|---:|---:|---:|---:|---:|
| centralized | 1 | 0.7333 | 0.7321 | 2 | 0.7392 |
| federated_iid_4 | 4 | 0.7342 | 0.7330 | 3 | 0.7383 |
| federated_iid_8 | 8 | 0.7358 | 0.7348 | 3 | 0.7383 |
| federated_iid_16 | 16 | 0.7358 | 0.7349 | 3 | 0.7392 |
| federated_iid_16_partial0.5 | 16 | 0.7375 | 0.7368 | 2 | 0.7375 |

## IID versus non-IID

| Scenario | Clients | Alpha | Mean label share | Missing labels | Final acc. | Final macro-F1 | Worst client acc. |
|---|---:|---:|---:|---:|---:|---:|---:|
| federated_iid_4 | 4 | n/a | 0.1829 | 0 | 0.7342 | 0.7330 | 0.7333 |
| federated_iid_8 | 8 | n/a | 0.1867 | 0 | 0.7358 | 0.7348 | 0.7133 |
| federated_iid_16 | 16 | n/a | 0.2004 | 0 | 0.7358 | 0.7349 | 0.6867 |
| federated_iid_16_partial0.5 | 16 | n/a | 0.2004 | 0 | 0.7375 | 0.7368 | 0.6800 |
| federated_noniid_4_a0.3 | 4 | 0.30 | 0.5355 | 2 | 0.7308 | 0.7294 | 0.6786 |
| federated_noniid_8_a0.3 | 8 | 0.30 | 0.5240 | 6 | 0.7325 | 0.7314 | 0.6374 |
| federated_noniid_16_a0.3 | 16 | 0.30 | 0.5366 | 11 | 0.7358 | 0.7341 | 0.6604 |
| federated_noniid_8_a0.05 | 8 | 0.05 | 0.8074 | 7 | 0.7333 | 0.7331 | 0.6473 |

## Client-count and participation scaling

| Scenario | Clients | Participation | Final acc. | Convergence round | Bytes total | Round time (s) |
|---|---:|---:|---:|---:|---:|---:|
| federated_failure_8_rate0.1 | 8 | 100% | 0.7358 | 6 | 190.6 KiB | 0.009 |
| federated_iid_4 | 4 | 100% | 0.7342 | 3 | 99.5 KiB | 0.007 |
| federated_iid_8 | 8 | 100% | 0.7358 | 3 | 199.0 KiB | 0.008 |
| federated_iid_16 | 16 | 100% | 0.7358 | 3 | 397.9 KiB | 0.013 |
| federated_iid_16_partial0.5 | 16 | 50% | 0.7375 | 2 | 199.0 KiB | 0.007 |
| federated_noniid_4_a0.3 | 4 | 100% | 0.7308 | 9 | 99.5 KiB | 0.007 |
| federated_noniid_8_a0.3 | 8 | 100% | 0.7325 | 2 | 199.0 KiB | 0.009 |
| federated_noniid_8_a0.05 | 8 | 100% | 0.7333 | 7 | 198.9 KiB | 0.009 |
| federated_noniid_16_a0.3 | 16 | 100% | 0.7358 | 4 | 397.9 KiB | 0.013 |

## Client failure handling

| Scenario | Failure rate | Client failures | Failed rounds | Rejected updates | Final acc. |
|---|---:|---:|---:|---:|---:|
| federated_failure_8_rate0.1 | 0.10 | 8 | 0 | 0 | 0.7358 |

## Communication and compute

| Scenario | Payload (KiB) | Envelope (KiB) | Total (KiB) | Per round (KiB) | Client train (ms) | Aggregation (s) |
|---|---:|---:|---:|---:|---:|---:|
| federated_iid_4 | 56.2 | 43.2 | 99.5 | 8.29 | 0.80 | 0.054 |
| federated_iid_8 | 112.5 | 86.5 | 199.0 | 16.58 | 0.45 | 0.072 |
| federated_iid_16 | 225.0 | 172.9 | 397.9 | 33.16 | 0.30 | 0.116 |
| federated_noniid_4_a0.3 | 56.2 | 43.2 | 99.5 | 8.29 | 0.80 | 0.054 |
| federated_noniid_8_a0.3 | 112.5 | 86.5 | 199.0 | 16.58 | 0.49 | 0.078 |
| federated_noniid_16_a0.3 | 225.0 | 172.9 | 397.9 | 33.16 | 0.32 | 0.123 |
| federated_noniid_8_a0.05 | 112.5 | 86.4 | 198.9 | 16.58 | 0.44 | 0.071 |
| federated_iid_16_partial0.5 | 112.5 | 86.5 | 199.0 | 16.58 | 0.31 | 0.059 |
| federated_failure_8_rate0.1 | 107.8 | 82.8 | 190.6 | 15.88 | 0.50 | 0.072 |

## Measured findings

- Centralized final accuracy was 0.7333; the best full-participation federated IID run (federated_iid_8) reached 0.7358, a difference of +0.0025.
- Mean final accuracy across IID runs was 0.7358 and across label-skewed runs 0.7331 (-0.0027).
- The weakest non-IID configuration was federated_noniid_4_a0.3 (alpha 0.3) at 0.7308 with mean majority-label share 0.5355.
- Full-participation IID accuracy by client count: 4 clients 0.7342, 8 clients 0.7358, 16 clients 0.7358.
- At 50% participation (federated_iid_16_partial0.5) final accuracy was 0.7375 versus 0.7358 at full participation.
- With 10% simulated crashes, 8 client-round failures and 0 failed rounds occurred; final accuracy was 0.7358 versus 0.7325 for federated_noniid_8_a0.3 without failures.
- The study moved 1981.2 KiB of simulated traffic across 9 federated scenarios; 43.5% was JSON envelope rather than parameter payload.
- Largest model payload was 57600 bytes per direction for 6 classes x 24 features plus intercepts.

## Privacy limitations

- **Federated averaging does not guarantee privacy.** It avoids sending raw
  records, but each update is a function of the client's local data.
- No differential privacy noise, secure aggregation, or confidential
  computing is applied here. A server, or any observer of the channel,
  sees each client's parameter update.
- Model updates can leak training examples through gradient inversion and
  membership-inference attacks, especially with small models and many
  rounds. Update validation checks integrity and scale, not privacy.
- Deterministic training and full participation make linkage easier. The
  study does not measure leakage; it only documents the assumption.
- The module is optional research code and is not wired into gateway
  authorization, policy decisions or production model promotion.

## Reproduction

```bash
python -m ml_engine.federated_learning.server --config ml_engine/configs/federated_v1.json
```

The configuration is committed; the digest reproduces exactly, while
timing fields legitimately vary between runs.

## Limitations

- All clients are simulated in one process; no network, device or external organization participates.
- Synthetic class-conditional Gaussian data with a linearly separable structure; it does not represent real security telemetry.
- Federated averaging is not a privacy guarantee: updates are sent in the clear and carry information about local records.
- No differential privacy, secure aggregation, or trusted execution environment is applied.
- The model is a small multinomial-logistic reference learner; convergence behaviour will differ for deeper models.
- Client failures are injected deterministically as crash, timeout or corrupt-update events, not taken from real infrastructure.
- Timing and byte counts use a float32 payload plus a JSON envelope model; they exclude TLS, framing and retransmission overhead.
- One seed and one synthetic problem per scenario; comparisons are descriptive and not significance tests.
- Adaptive thresholds, authorization and policy decisions are outside this module and are never modified by it.
