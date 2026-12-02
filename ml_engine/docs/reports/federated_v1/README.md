# Federated learning v1 measured evidence

Compact snapshot of the simulated federated-learning study. It is evidence for
[`../../federated_learning.md`](../../federated_learning.md), not a production
validation package. All clients are simulated locally; no external organization
or device is contacted.

- Run: `federated-learning-v1-20261202T042955Z`
- Reproducibility digest:
  `sha256:bde05b8abefe8b25df4e139cb3869fc5bd86fe7f86933894da734f3b82a0bd53`
- Seed 17; 2400 training rows, 1200 global test rows, 24 features, 6 classes
- 12 rounds, 8 local epochs, learning rate 0.4, participation 100% unless noted
- Environment: Python 3.11.9, NumPy 1.26.4, Windows 10, CPU-only, 24 logical CPUs
- Wall-clock duration: 1.3 s for ten scenarios

| File | Contents |
|---|---|
| `report.md` | Protocol, comparison tables, failure handling, communication, findings, privacy limitations. |
| `run.json` | Full recorded run: configuration, per-round metrics, failures, checkpoints, client accuracies. |
| `config.json` | The experiment configuration extracted from the run. |

## Headline measurements

- Centralized final accuracy 0.7333; federated IID 0.7342 (4 clients), 0.7358
  (8 and 16 clients). No final-accuracy penalty on this convex problem.
- Target accuracy 0.73 reached in round 2 (centralized) and round 3 (IID); round
  7 for `alpha=0.05` non-IID and round 9 for 4-client `alpha=0.3`.
- Label skew hurt individual clients far more than the aggregate: worst-client
  accuracy fell from 0.7333 (IID, 4 clients) to 0.6374 (`alpha=0.3`, 8 clients)
  while global accuracy moved by 0.0025.
- Communication grew linearly with clients: 101,872 bytes (4 clients) to
  407,488 bytes (16 clients) over 12 rounds; 43.5% of that was JSON envelope for
  the 600-byte model.
- 50% participation halved traffic to 203,744 bytes at 0.7375 final accuracy,
  with a mid-run dip to 0.7225.
- A 10% crash rate caused 8 client-round failures out of 96 and zero failed
  rounds; final accuracy was 0.7358, against 0.7325 for the same non-IID
  partition without failures and after a first-round loss of 5.7 points.

## Reproduction

```bash
python -m ml_engine.federated_learning.server --config ml_engine/configs/federated_v1.json
```

Local runs write to `ml_engine/experiments/` (git-ignored). The same
configuration reproduces the digest exactly; timing fields vary and are excluded
from it.

## Limitations

Synthetic convex data, one seed per scenario, label-skew-only non-IID,
deterministic simulated failures, simplified byte accounting, and no differential
privacy or secure aggregation. See the Limitations and Privacy limitations
sections of [`../../federated_learning.md`](../../federated_learning.md). This
module is optional experimental research and is not wired into production.
