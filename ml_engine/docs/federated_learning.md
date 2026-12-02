# Federated learning (experimental)

Optional research module for simulated cross-silo federated learning in
SentinelAI X. It is **not** a dependency of the core security platform: nothing
outside this package imports it, it adds no entry to `requirements.txt`, and it
is not wired into gateway authorization, policy evaluation or model promotion.

Every client in this study is simulated in one process. No network connection,
device or external organization is contacted, and no real dataset is used.

**Federated averaging is not a privacy guarantee.** See
[Privacy limitations](#privacy-limitations) before reading the results.

| Path | Contents |
|---|---|
| [`federated_learning/aggregation.py`](../federated_learning/aggregation.py) | Parameter container, hash-bound client updates, untrusted-update validation, sample-weighted FedAvg, atomic hash-addressed checkpoints. |
| [`federated_learning/client.py`](../federated_learning/client.py) | Synthetic dataset, IID and Dirichlet partitioning, deterministic local training, local evaluation, crash/timeout/corrupt failure injection. |
| [`federated_learning/server.py`](../federated_learning/server.py) | Round coordination, participation, failure handling, federated evaluation, communication accounting, study runner, report and CLI. |
| [`configs/federated_v1.json`](../configs/federated_v1.json) | Committed study configuration. |
| [`tests/test_federated_learning.py`](../tests/test_federated_learning.py) | 23 tests for aggregation, validation, partitioning, failures, checkpoints and reproducibility. |
| [`reports/federated_v1/README.md`](reports/federated_v1/README.md) | Committed evidence snapshot of the measured run. |

## Feasibility assessment

Assessed before implementation, on the development host:

| Question | Finding |
|---|---|
| Is a local FL simulation computationally feasible? | Yes. The reference model has 150 parameters (6 classes x 24 features + 6 intercepts, 600 bytes as float32). Ten scenarios x 12 rounds x up to 16 clients ran in 1.3 s wall clock on a CPU-only host with 24 logical CPUs, Python 3.11.9 and NumPy 1.26.4. No GPU is used. |
| Is real cross-organization FL in scope? | No. The project forbids connecting to real organizations or devices, and the platform has no client identity, transport, secure aggregation or data-sharing agreement. Only an in-process simulation is implemented. |
| Is Flower appropriate? | Flower (`flwr`) is a maintained framework and the natural choice for a real gRPC deployment, but it is not installed here. It would add gRPC/protobuf (and, for simulation, additional runtime) dependencies to an optional research module, its in-process simulation does not expose per-message byte counts, and its client abstraction would still need this module's update validation and checkpoint layer. The study therefore uses a dependency-free simulator; `FederatedClient` and `FedAvgAggregator` are deliberately strategy-shaped so a `flwr` `Strategy`/`NumPyClient` adapter can replace the transport later. |
| What would a real deployment still require? | Authenticated transport and client identity, secure aggregation or differential privacy with an accounting budget, poisoning defences, governance agreements, and independent model approval. None of that is implemented or claimed. |

The module is retained as clearly labelled experimental research code rather than
a production capability.

## Architecture

```
synthetic pooled data
  -> global test partition (server only, never sent to clients)
  -> client partitions (IID or Dirichlet label skew)
       client.train(global weights) -> hash-bound ModelUpdate
  -> server.validate_update (schema, round, hash, finiteness, scale)
  -> FedAvgAggregator (sample-weighted mean)
  -> global evaluation + hash-chained checkpoint + prune
```

Properties enforced in code:

- The server never sees a client's records or a client's shard metadata; the
  update envelope contains only identifiers, schema, sample count, parameters
  and a content hash.
- Each update's `weights_hash` is recomputed on receipt, so an edited payload is
  rejected (`hash_mismatch`), as are stale rounds, schema drift, NaN/infinite
  parameters and out-of-scale weights.
- An `UpdateDecision` cannot claim acceptance while carrying validation issues.
  The schema requires `accepted` to be true exactly when `issues` is empty, so
  the round audit trail cannot contradict its own reasons.
- Clients train only from the global parameters and their own shard.
- A round with fewer than `min_successful_clients` accepted updates fails closed:
  the global model is unchanged, no checkpoint is written, and the round is
  recorded as failed.
- Checkpoints are immutable JSON files named by round and content hash; loading
  one recomputes both the weight hash and the checkpoint hash, so an edited file
  is rejected.

Model promotion is intentionally **not** part of this module. A federated
candidate is experimental output; any promotion would have to go through the
separate approval lifecycle in
[`adaptive_learning/model_update.py`](../adaptive_learning/model_update.py).

## Data and protocol

- Synthetic class-conditional Gaussian data: 6 classes, 24 features, 2400
  training rows, 1200 global test rows, class centres separated by 1.3 with unit
  noise. The problem is linearly separable, so accuracy reflects the training
  protocol rather than model capacity.
- IID partitioning shuffles and splits evenly. Dirichlet partitioning draws
  per-class proportions from `Dirichlet(alpha)`; smaller alpha concentrates
  classes on fewer clients, and clients below `min_client_samples` are topped up
  deterministically. At `alpha=0.3` the mean majority-label share is ~0.53 and up
  to 11 of 16 clients have at least one missing class; at `alpha=0.05` it is
  0.81.
- Local training: 8 full-batch epochs of multinomial-logistic SGD per round,
  learning rate 0.4, L2 1e-4, identical on every client and on the centralized
  baseline. Training is deterministic (no shuffling or random initialisation),
  so a fixed configuration reproduces the same weights.
- The centralized baseline holds all training rows and uses the same optimizer
  and round/epoch schedule. It differs only in data locality and the absence of
  aggregation.
- Participation is uniform random without replacement, seeded per round;
  scenarios may override the global fraction.
- Convergence round = first round whose global test accuracy reaches the
  pre-registered target 0.73.

## Measured results

Command:

```bash
python -m ml_engine.federated_learning.server --config ml_engine/configs/federated_v1.json
```

Run `federated-learning-v1-20261202T042955Z`, digest
`sha256:bde05b8abefe8b25df4e139cb3869fc5bd86fe7f86933894da734f3b82a0bd53`,
total duration 1.2 s.

### Centralized versus federated (IID)

| Scenario | Clients | Final accuracy | Macro-F1 | Rounds to 0.73 | Best accuracy | Worst client |
|---|---:|---:|---:|---:|---:|---:|
| centralized | 1 | 0.7333 | 0.7321 | 2 | 0.7392 | n/a |
| federated IID | 4 | 0.7342 | 0.7330 | 3 | 0.7383 | 0.7333 |
| federated IID | 8 | 0.7358 | 0.7348 | 3 | 0.7383 | 0.7133 |
| federated IID | 16 | 0.7358 | 0.7349 | 3 | 0.7392 | 0.6867 |

### IID versus non-IID

| Partition | Clients | Alpha | Mean majority share | Clients with missing labels | Final accuracy | Rounds to 0.73 | Worst client |
|---|---:|---:|---:|---:|---:|---:|---:|
| IID | 4 | n/a | 0.18 | 0 | 0.7342 | 3 | 0.7333 |
| IID | 8 | n/a | 0.19 | 0 | 0.7358 | 3 | 0.7133 |
| IID | 16 | n/a | 0.20 | 0 | 0.7358 | 3 | 0.6867 |
| non-IID | 4 | 0.3 | 0.54 | 2 | 0.7308 | 9 | 0.6786 |
| non-IID | 8 | 0.3 | 0.52 | 6 | 0.7325 | 2 | 0.6374 |
| non-IID | 16 | 0.3 | 0.54 | 11 | 0.7358 | 4 | 0.6604 |
| non-IID | 8 | 0.05 | 0.81 | 7 | 0.7333 | 7 | 0.6473 |

The 8-client `alpha=0.3` run converged in round 2 by this target but ended
0.0033 below the IID-16 run; single-seed convergence rounds are therefore noisy
and should not be ranked.

### Participation, failure handling and communication

| Scenario | Participation | Client-round failures | Failed rounds | Rejected updates | Final accuracy | Total bytes |
|---|---:|---:|---:|---:|---:|---:|
| IID 16 | 100% | 0 | 0 | 0 | 0.7358 | 407,488 |
| IID 16 partial | 50% | 0 | 0 | 0 | 0.7375 | 203,744 |
| non-IID 8, 10% crashes | 100% | 8 / 96 client-rounds | 0 | 0 | 0.7358 | 195,189 |

For reference, the same non-IID 8-client partition without failures ended at
0.7325, so the crash scenario's +0.0033 difference is within single-seed noise.

| Scenario | Payload (B) | Envelope (B) | Total (B) | Per round (B) | Envelope share |
|---|---:|---:|---:|---:|---:|
| IID 4 | 57,600 | 44,272 | 101,872 | 8,489 | 43.5% |
| IID 8 | 115,200 | 88,544 | 203,744 | 16,979 | 43.5% |
| IID 16 | 230,400 | 177,088 | 407,488 | 33,957 | 43.5% |
| IID 16 partial | 115,200 | 88,544 | 203,744 | 16,979 | 43.5% |

### Computational requirements

| Measurement | Value |
|---|---|
| Total wall clock, 10 scenarios | 1.23 s |
| Mean client training per round | 0.31-0.83 ms (shard training, 8 epochs) |
| Centralized training per round | 17.0 ms (2400 pooled rows, 8 epochs) |
| Aggregation time per scenario | 0.054-0.120 s over 12 rounds |
| Parameter payload per message | 600 B (float32, 150 parameters) |
| Peak memory | Not instrumented; all data is in-memory NumPy arrays well below 100 MB |
| Accelerator | None; CPU only |

## Findings

1. **The simulation is feasible on commodity CPU hardware.** Ten scenarios with
   up to 16 clients and 12 rounds complete in about one second, so the study
   measures protocol behaviour rather than waiting on compute.
2. **Federated averaging did not lose final accuracy on this convex problem.**
   Federated IID runs ended within 0.0025 of the centralized model
   (0.7333), and the best IID run (0.7358) was marginally higher. The
   pre-registered target was reached one round later than centralized.
3. **Label skew slows convergence and harms individual clients more than the
   aggregate suggests.**    The aggregate moved by at most 0.0025, while the worst
   client fell from 0.7333 (IID, 4 clients) to 0.6374 (alpha=0.3, 8 clients) and
   0.6473 (alpha=0.05, 8 clients). Reporting only global accuracy would hide this
   degradation.
4. **Aggressive skew delayed the target by several rounds.** alpha=0.05 needed 7
   rounds versus 3 for IID, and the 4-client alpha=0.3 run needed 9. Single-seed
   round counts are noisy (the 8-client alpha=0.3 run needed 2), so the honest
   claim is slower early progress, not a precise ranking.
5. **Communication grows linearly with participating clients**, from 99.5 KiB
   (4 clients) to 398 KiB (16 clients) per 12 rounds. With a 600-byte model the
   JSON envelope is 43.5% of traffic, so protocol metadata dominates for small
   models; larger models shift the balance toward parameter payload.
6. **Halving participation halved traffic with comparable final accuracy but
   visible round-to-round variance.** The 50% run ended at 0.7375 yet dipped to
   0.7225 at round 7, which is the cost of sampling fewer clients.
7. **Client crashes were tolerated without a failed round.** With a 10% crash
   rate, 8 of 96 client-rounds failed and `min_successful_clients=2` kept
   every round alive. The first round lost 5.7 accuracy points (0.6483 versus
   0.7058 for the same non-IID partition without failures) and recovered by
   round 4. Final accuracy was 0.7358 versus 0.7325 for that partition without
   failures, a difference within single-seed noise.
8. **Client-side compute is small but aggregation dominates server time** in
   this pure-Python reference implementation (about 5-10 ms per round for
   validation and averaging versus sub-millisecond local training).

These are descriptive measurements from one seed per scenario, not significance
tests. The synthetic problem is convex, so all protocols converge to nearly the
same optimum given enough rounds; the study cannot show the accuracy gaps that
non-IID federated training produces on harder, non-convex models.

## Privacy limitations

Federated learning is a training architecture, not a privacy technology. This
module makes no privacy claim.

- **Updates are transmitted in the clear.** The server, and any observer of the
  channel, receives each client's full parameter update. No TLS, secure
  aggregation or trusted execution environment is applied.
- **Updates carry information about local records.** Gradient-inversion and
  membership-inference attacks can reconstruct or identify training examples
  from model updates, especially with small models, many rounds and deterministic
  training. Passing validation only means the update is well formed and in
  scale; it says nothing about leakage.
- **No differential privacy.** There is no noise, clipping, privacy budget or
  accounting. Adding DP-SGD would bound, not eliminate, leakage and would change
  the measured accuracy and convergence.
- **Aggregate statistics leak too.** Sample counts and per-client label skew are
  visible in this simulation; a real deployment would treat them as sensitive.
- **Small client populations are not anonymous.** With 4-16 clients, an update
  is attributable to a known participant, and repeated rounds enable linkage.
- **The synthetic data is not personal data**, so this study measures mechanics
  only. It cannot demonstrate privacy properties on real telemetry.
- **No real organizations or devices participate.** Running the module opens no
  socket and reads no external dataset.

Any production use would require secure aggregation or differential privacy, an
authenticated client identity and transport, poisoning defences, legal data
agreements, and independent review. None of those exist here.

## Tests actually run

```bash
python -m pytest ml_engine/tests/test_federated_learning.py -q
# 23 passed
python -m ruff check ml_engine/federated_learning ml_engine/tests/test_federated_learning.py
# All checks passed!
python -m compileall -q ml_engine/federated_learning
# exit 0
```

Coverage includes parameter hashing and change detection, sample-weighted
averaging, rejection of empty/duplicate/non-finite/tampered/stale/schema-drifted/
out-of-scale updates, accepted/issue consistency in the audit trail, IID coverage,
deterministic Dirichlet skew and minimum
shard size, local-training improvement, deterministic failure schedules, round
checkpoints and parent chain, tamper detection when loading a checkpoint, crash
tolerance, corrupt-update rejection, fail-closed rounds with no successful
client, participation subset selection, payload/envelope accounting, centralized
zero-communication, committed-config fidelity and digest reproducibility. Two
consecutive runs produced the same digest.

The digest excludes timing fields; wall-clock and per-round timings vary between
runs and are reported only descriptively.

## Limitations

- **Synthetic and convex.** Class-conditional Gaussians with a linear model; no
  image, text or security telemetry, and no non-convex model where non-IID
  federated training is known to lose substantial accuracy.
- **One seed per scenario.** No confidence intervals or significance claims;
  convergence-round differences of one or two rounds are within run-to-run noise.
- **Label skew only.** Non-IID is created by class proportions; feature shift,
  differing label noise and client-specific concept drift are not modelled.
- **Simulated failures only.** Crash, timeout and corrupt updates are injected
  deterministically; no real straggler timing, bandwidth heterogeneity or
  reconnection behaviour is simulated.
- **Simplified accounting.** Communication is float32 payload plus a canonical
  JSON envelope; TLS records, framing, retransmission and compression are
  excluded.
- **No DP or secure aggregation**, as described above.
- **Python-level reference implementation.** Aggregation and validation are
  single-threaded in-process code; timings will differ under a real server or
  framework.
- **Local JSON checkpoints.** No model registry, object store or signed
  artifacts; checkpoint retention is a local directory prune.
- **Not integrated.** No monitoring worker, gateway scoring hook, approval queue
  or deployment path consumes this module.
