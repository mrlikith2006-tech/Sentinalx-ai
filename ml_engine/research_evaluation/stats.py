"""Small-sample statistics used by the research-evaluation harness.

The harness reports both paired t intervals and Wilcoxon signed-rank p-values
whenever at least five paired seeds exist. With five seeds an exact two-sided
Wilcoxon test cannot reach p < 0.05; the report says so explicitly rather than
treating a non-significant result as evidence of no effect.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from scipy import stats


def _finite(values: Sequence[float | None]) -> list[float]:
    result: list[float] = []
    for value in values:
        if value is None:
            continue
        numeric = float(value)
        if math.isfinite(numeric):
            result.append(numeric)
    return result


def summarize(values: Sequence[float | None], *, level: float = 0.95) -> dict[str, Any]:
    """Mean, standard deviation and a t-based confidence interval."""
    finite = _finite(values)
    n = len(finite)
    if n == 0:
        return {
            "mean": None,
            "sd": None,
            "se": None,
            "ci_low": None,
            "ci_high": None,
            "min": None,
            "max": None,
            "n": 0,
        }
    array = np.asarray(finite, dtype=np.float64)
    mean = float(array.mean())
    sd = float(array.std(ddof=1)) if n > 1 else None
    se = float(sd / math.sqrt(n)) if sd is not None else None
    ci_low: float | None = None
    ci_high: float | None = None
    if se is not None and se > 0.0:
        critical = float(stats.t.ppf(0.5 + level / 2.0, n - 1))
        ci_low = mean - critical * se
        ci_high = mean + critical * se
    elif se is not None:
        ci_low = mean
        ci_high = mean
    return {
        "mean": mean,
        "sd": sd,
        "se": se,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "min": float(array.min()),
        "max": float(array.max()),
        "n": n,
    }


def paired_t_test(
    a_values: Sequence[float | None],
    b_values: Sequence[float | None],
) -> dict[str, Any]:
    """Two-sided paired t test with Cohen's dz on complete pairs."""
    pairs = [
        (float(a), float(b))
        for a, b in zip(a_values, b_values, strict=True)
        if a is not None and b is not None
    ]
    if len(pairs) < 2:
        return {
            "n_pairs": len(pairs),
            "mean_difference": None,
            "ci_low": None,
            "ci_high": None,
            "t_statistic": None,
            "p_value": None,
            "cohens_dz": None,
        }
    left = np.asarray([pair[0] for pair in pairs], dtype=np.float64)
    right = np.asarray([pair[1] for pair in pairs], dtype=np.float64)
    differences = left - right
    interval = summarize(differences.tolist())
    sd = float(differences.std(ddof=1))
    dz = float(differences.mean() / sd) if sd > 0.0 else 0.0
    if np.allclose(differences, differences[0]):
        statistic = 0.0
        p_value = 1.0
    else:
        result = stats.ttest_rel(left, right)
        statistic = float(result.statistic)
        p_value = float(result.pvalue)
    return {
        "n_pairs": len(pairs),
        "mean_difference": interval["mean"],
        "ci_low": interval["ci_low"],
        "ci_high": interval["ci_high"],
        "t_statistic": statistic,
        "p_value": p_value,
        "cohens_dz": dz,
    }


def wilcoxon_test(
    a_values: Sequence[float | None],
    b_values: Sequence[float | None],
) -> dict[str, Any]:
    """Two-sided Wilcoxon signed-rank test for paired seeds."""
    pairs = [
        (float(a), float(b))
        for a, b in zip(a_values, b_values, strict=True)
        if a is not None and b is not None
    ]
    if len(pairs) < 5:
        return {"n_pairs": len(pairs), "statistic": None, "p_value": None}
    left = np.asarray([pair[0] for pair in pairs], dtype=np.float64)
    right = np.asarray([pair[1] for pair in pairs], dtype=np.float64)
    differences = left - right
    if np.allclose(differences, 0.0):
        return {"n_pairs": len(pairs), "statistic": 0.0, "p_value": 1.0}
    try:
        result = stats.wilcoxon(
            left,
            right,
            zero_method="wilcox",
            alternative="two-sided",
            method="exact" if len(pairs) <= 25 else "auto",
        )
    except ValueError:
        return {"n_pairs": len(pairs), "statistic": None, "p_value": None}
    return {
        "n_pairs": len(pairs),
        "statistic": float(result.statistic),
        "p_value": float(result.pvalue),
    }


def mcnemar_exact(
    correct_a: Sequence[bool],
    correct_b: Sequence[bool],
) -> dict[str, Any]:
    """Exact McNemar test for paired per-record correctness."""
    if len(correct_a) != len(correct_b):
        raise ValueError("correct_a and correct_b must have equal length")
    a_only = sum(1 for a, b in zip(correct_a, correct_b, strict=True) if a and not b)
    b_only = sum(1 for a, b in zip(correct_a, correct_b, strict=True) if b and not a)
    discordant = a_only + b_only
    if discordant == 0:
        p_value = 1.0
    else:
        p_value = min(
            1.0,
            2.0 * float(stats.binom.cdf(min(a_only, b_only), discordant, 0.5)),
        )
    return {
        "a_only": int(a_only),
        "b_only": int(b_only),
        "discordant": int(discordant),
        "p_value": p_value,
    }


def holm(p_values: Sequence[float | None], *, alpha: float = 0.05) -> list[dict[str, Any]]:
    """Holm step-down adjustment, preserving the input order."""
    indexed = sorted(
        (float(value), index)
        for index, value in enumerate(p_values)
        if value is not None
    )
    adjusted: list[float | None] = [None] * len(p_values)
    previous = 0.0
    total = len(indexed)
    for rank, (value, index) in enumerate(indexed):
        candidate = min(1.0, max(previous, (total - rank) * value))
        adjusted[index] = candidate
        previous = candidate
    return [
        {
            "p_value": None if value is None else float(value),
            "p_holm": adjusted[index],
            "reject": (
                adjusted[index] is not None and float(adjusted[index]) < alpha
            ),
        }
        for index, value in enumerate(p_values)
    ]


def significance_label(
    p_value: float | None,
    n_pairs: int,
    *,
    alpha: float = 0.05,
) -> str:
    """Classify a result without overstating low-power evidence."""
    if p_value is None or n_pairs < 5:
        return "inconclusive"
    return "significant" if p_value < alpha else "not_significant"


def format_p(value: float | None, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if value < 10 ** (-digits):
        return f"<{10 ** (-digits):.{digits}f}"
    return f"{value:.{digits}f}"
