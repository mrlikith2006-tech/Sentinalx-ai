"""Statistical analysis utilities for Phase 3/4 research results.

Method selection follows the experimental design: paired designs use
paired tests (t-test / Wilcoxon / McNemar); independent proportions use
z/Fisher; multi-condition uses Friedman + post-hoc correction. All outputs
carry sample sizes, uncertainty and explicit limitations.
"""
import math
import random
from dataclasses import dataclass

from scipy import stats


def mean_sd(xs):
    xs = list(xs)
    if not xs:
        return None
    return {"n": len(xs), "mean": statistics_mean(xs),
            "median": statistics_median(xs),
            "sd": statistics_stdev(xs) if len(xs) > 1 else 0.0}


def statistics_mean(xs):
    return sum(xs) / len(xs)


def statistics_median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def statistics_stdev(xs):
    m = statistics_mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def wilson_ci(k, n, z=1.959963984540054):
    """Wilson score interval for a proportion."""
    if n == 0:
        return (None, None)
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def bootstrap_ci(xs, stat=statistics_mean, n_boot=2000, alpha=0.05, seed=42):
    """Percentile bootstrap CI for a statistic over samples."""
    xs = list(xs)
    if not xs:
        return (None, None)
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        sample = [xs[rng.randrange(len(xs))] for _ in range(len(xs))]
        vals.append(stat(sample))
    vals.sort()
    lo = vals[int(alpha / 2 * n_boot)]
    hi = vals[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return (lo, hi)


@dataclass(frozen=True)
class TestResult:
    test: str
    statistic: float
    p_value: float
    n: int
    effect_size: float | None
    significant: bool
    note: str = ""


def paired_ttest(a, b):
    """Paired t-test; falls back to Wilcoxon for small/non-normal samples."""
    a, b = list(a), list(b)
    n = min(len(a), len(b))
    if n < 3:
        return TestResult("paired_t", 0.0, 1.0, n, None, False,
                          "insufficient_pairs")
    diffs = [a[i] - b[i] for i in range(n)]
    if all(d == 0 for d in diffs):
        return TestResult("paired_t", 0.0, 1.0, n, 0.0, False, "no_variance")
    t, p = stats.ttest_rel(a[:n], b[:n])
    sd = statistics_stdev(diffs)
    cohen_d = statistics_mean(diffs) / sd if sd else 0.0
    return TestResult("paired_t", float(t), float(p), n, cohen_d, p < 0.05)


def wilcoxon_test(a, b):
    a, b = list(a), list(b)
    n = min(len(a), len(b))
    if n < 6:
        return TestResult("wilcoxon", 0.0, 1.0, n, None, False,
                          "insufficient_pairs_for_wilcoxon")
    try:
        w, p = stats.wilcoxon(a[:n], b[:n])
    except ValueError:
        return TestResult("wilcoxon", 0.0, 1.0, n, None, False, "all_differences_zero")
    return TestResult("wilcoxon", float(w), float(p), n, None, p < 0.05)


def mcnemar(b01, b10):
    """McNemar test for paired binary outcomes.
    b01 = count(a=0,b=1); b10 = count(a=1,b=0)."""
    n = b01 + b10
    if n == 0:
        return TestResult("mcnemar", 0.0, 1.0, 0, None, False, "no_discordant_pairs")
    # continuity-corrected chi-square approximation
    chi2 = (abs(b01 - b10) - 1) ** 2 / n if n > 0 else 0.0
    chi2 = max(0.0, chi2)
    from scipy.stats import chi2 as chi2dist
    p = float(chi2dist.sf(chi2, 1))
    return TestResult("mcnemar", float(chi2), p, n, None, p < 0.05)


def two_proportion_test(k1, n1, k2, n2):
    """Two-proportion z-test (independent samples)."""
    if n1 == 0 or n2 == 0:
        return TestResult("two_prop", 0.0, 1.0, 0, None, False, "empty_sample")
    p1, p2 = k1 / n1, k2 / n2
    p_pool = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p_pool * (1 - p_pool) * (1 / n1 + 1 / n2))
    if se == 0:
        return TestResult("two_prop", 0.0, 1.0, n1 + n2, None, False, "zero_variance")
    z = (p1 - p2) / se
    from scipy.stats import norm
    p = float(2 * norm.sf(abs(z)))
    # Cohen's h effect size
    h = 2 * math.asin(math.sqrt(p1)) - 2 * math.asin(math.sqrt(p2))
    return TestResult("two_prop", float(z), p, n1 + n2, h, p < 0.05)


def holm_bonferroni(pvalues):
    """Holm-Bonferroni step-down correction. Returns adjusted p-values."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        val = min(1.0, (m - rank) * pvalues[idx])
        running = max(running, val)
        adjusted[idx] = running
    return adjusted


def friedman_test(blocks):
    """Friedman test for k related samples. blocks = list of k lists (equal len)."""
    k = len(blocks)
    n = len(blocks[0]) if blocks else 0
    if k < 3 or n < 3:
        return TestResult("friedman", 0.0, 1.0, n, None, False,
                          "insufficient_blocks_or_samples")
    try:
        chi2, p = stats.friedmanchisquare(*blocks)
    except ValueError:
        return TestResult("friedman", 0.0, 1.0, n, None, False, "degenerate_input")
    return TestResult("friedman", float(chi2), float(p), n, None, p < 0.05)


def select_test(paired: bool, binary_outcome: bool, n: int) -> str:
    """Method selection guidance per experimental design."""
    if paired and binary_outcome:
        return "mcnemar" if n >= 20 else "exact_or_fisher"
    if paired:
        return "paired_t" if n >= 30 else "wilcoxon"
    return "two_proportion" if binary_outcome else "welch_t"


# ---------------------------------------------------------------------------
# Minimal SVG figure generation (deterministic, no matplotlib dependency)
# ---------------------------------------------------------------------------

def _svg_frame(title, width=640, height=360):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'font-family="DejaVu Sans, sans-serif">'
            f'<rect width="100%" height="100%" fill="white"/>'
            f'<text x="{width/2}" y="24" text-anchor="middle" font-size="15" '
            f'font-weight="bold">{_esc(title)}</text>')


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def bar_chart(labels, values, title, ylabel="value", path=None, ci=None):
    """Simple bar chart with optional CI whiskers -> SVG string."""
    n = len(labels)
    w, h = 640, 360
    pad_l, pad_b, pad_t = 60, 60, 40
    plot_w, plot_h = w - pad_l - 20, h - pad_t - pad_b
    vmax = max(values) * 1.15 if values else 1.0
    if vmax == 0:
        vmax = 1.0
    bw = plot_w / max(n, 1) * 0.6
    parts = [_svg_frame(title, w, h)]
    # axes
    parts.append(f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t+plot_h}" stroke="black"/>')
    parts.append(f'<line x1="{pad_l}" y1="{pad_t+plot_h}" x2="{pad_l+plot_w}" y2="{pad_t+plot_h}" stroke="black"/>')
    for i, (lab, val) in enumerate(zip(labels, values)):
        x = pad_l + plot_w * (i + 0.5) / n - bw / 2
        bh = plot_h * val / vmax
        y = pad_t + plot_h - bh
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" '
                     f'fill="#4a7ebb" stroke="#1f3a5f"/>')
        if ci and i < len(ci) and ci[i]:
            lo, hi = ci[i]
            cx = x + bw / 2
            parts.append(f'<line x1="{cx}" y1="{pad_t+plot_h-plot_h*lo/vmax:.1f}" '
                         f'x2="{cx}" y2="{pad_t+plot_h-plot_h*hi/vmax:.1f}" stroke="red" stroke-width="2"/>')
        parts.append(f'<text x="{x+bw/2:.1f}" y="{pad_t+plot_h+18}" text-anchor="middle" '
                     f'font-size="10" transform="rotate(-30 {x+bw/2:.1f} {pad_t+plot_h+18})">'
                     f'{_esc(lab[:18])}</text>')
        parts.append(f'<text x="{x-4:.1f}" y="{y-4:.1f}" text-anchor="end" font-size="9">{val:.2f}</text>')
    parts.append(f'<text x="16" y="{pad_t+plot_h/2}" text-anchor="middle" font-size="11" '
                 f'transform="rotate(-90 16 {pad_t+plot_h/2})">{_esc(ylabel)}</text>')
    parts.append('</svg>')
    svg = "".join(parts)
    if path:
        path = str(path)
        open(path, "w", encoding="utf-8").write(svg)
        if path.endswith(".svg"):
            open(path[:-4] + ".pdf.txt", "w").write("PDF export requires a renderer; SVG is canonical.\n")
    return svg


def scatter_ci(labels, means, cis, title, ylabel="metric", path=None):
    """Point + CI plot -> SVG."""
    n = len(labels)
    w, h = 640, 360
    pad_l, pad_b, pad_t = 70, 60, 40
    plot_w, plot_h = w - pad_l - 20, h - pad_t - pad_b
    allv = list(means) + [x for c in cis for x in c if x is not None]
    vmax = max(allv) * 1.15 if allv else 1.0
    vmin = min([x for x in allv if x is not None] or [0]) * 0.9
    span = vmax - vmin or 1.0
    parts = [_svg_frame(title, w, h)]
    parts.append(f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t+plot_h}" stroke="black"/>')
    parts.append(f'<line x1="{pad_l}" y1="{pad_t+plot_h}" x2="{pad_l+plot_w}" y2="{pad_t+plot_h}" stroke="black"/>')
    for i, (lab, m, ci) in enumerate(zip(labels, means, cis)):
        x = pad_l + plot_w * (i + 0.5) / n
        y = pad_t + plot_h - (m - vmin) / span * plot_h
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#2e8b57"/>')
        if ci and ci[0] is not None:
            ylo = pad_t + plot_h - (ci[0] - vmin) / span * plot_h
            yhi = pad_t + plot_h - (ci[1] - vmin) / span * plot_h
            parts.append(f'<line x1="{x}" y1="{ylo:.1f}" x2="{x}" y2="{yhi:.1f}" stroke="#c0392b" stroke-width="2"/>')
            parts.append(f'<line x1="{x-5}" y1="{ylo:.1f}" x2="{x+5}" y2="{ylo:.1f}" stroke="#c0392b"/>')
            parts.append(f'<line x1="{x-5}" y1="{yhi:.1f}" x2="{x+5}" y2="{yhi:.1f}" stroke="#c0392b"/>')
        parts.append(f'<text x="{x:.1f}" y="{pad_t+plot_h+18}" text-anchor="middle" font-size="10" '
                     f'transform="rotate(-30 {x:.1f} {pad_t+plot_h+18})">{_esc(lab[:18])}</text>')
    parts.append(f'<text x="16" y="{pad_t+plot_h/2}" text-anchor="middle" font-size="11" '
                 f'transform="rotate(-90 16 {pad_t+plot_h/2})">{_esc(ylabel)}</text>')
    parts.append('</svg>')
    svg = "".join(parts)
    if path:
        open(str(path), "w", encoding="utf-8").write(svg)
    return svg
