"""Dependency-free SVG charts for the research-evaluation report.

``matplotlib`` is not installed in this environment. These helpers emit plain
SVG strings with explicit axes, tick labels, a legend and accessible titles.
They are intentionally small: the report needs honest, inspectable charts, not
a plotting framework.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from html import escape
from pathlib import Path
from typing import Any

PALETTE = (
    "#2f6fed",
    "#d97706",
    "#16835b",
    "#b42352",
    "#6b4fbb",
    "#0e7490",
    "#8a5a00",
    "#475569",
)
BACKGROUND = "#ffffff"
INK = "#172033"
MUTED = "#5c667a"
GRID = "#dde3ec"


def _fmt(value: float | None, digits: int = 3) -> str:
    if value is None or not math.isfinite(float(value)):
        return "n/a"
    return f"{float(value):.{digits}f}"


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _truncate(value: str, limit: int = 20) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _bounds(values: Sequence[float | None], *, include_zero: bool = True) -> tuple[float, float]:
    finite = [float(value) for value in values if value is not None and math.isfinite(float(value))]
    if not finite:
        return (0.0, 1.0)
    low = min(finite)
    high = max(finite)
    if include_zero:
        low = min(0.0, low)
        high = max(0.0, high)
    if math.isclose(low, high):
        high = low + (1.0 if math.isclose(low, 0.0) else abs(low) * 0.1)
    span = high - low
    return (low - span * 0.05, high + span * 0.05)


def _ticks(low: float, high: float, count: int = 5) -> list[float]:
    if count < 2:
        return [low]
    return [low + (high - low) * index / (count - 1) for index in range(count)]


def _legend(series: Sequence[dict[str, Any]], *, x: float, y: float) -> str:
    if not series:
        return ""
    entries: list[str] = []
    cursor = x
    for index, item in enumerate(series):
        color = item.get("color") or PALETTE[index % len(PALETTE)]
        name = _truncate(str(item.get("name", f"series {index + 1}")), 26)
        entries.append(
            f'<rect x="{cursor:.1f}" y="{y - 9:.1f}" width="11" height="11" '
            f'rx="2" fill="{color}"/>'
            f'<text x="{cursor + 16:.1f}" y="{y:.1f}" font-size="12" '
            f'fill="{INK}">{escape(name)}</text>'
        )
        cursor += 24 + len(name) * 6.8
    return "".join(entries)


def _frame(
    *,
    title: str,
    description: str,
    width: int,
    height: int,
    plot_left: float,
    plot_top: float,
    plot_width: float,
    plot_height: float,
    low: float,
    high: float,
    y_label: str,
    x_label: str,
) -> tuple[list[str], float]:
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="chart-title">',
        f"<title id=\"chart-title\">{escape(title)}</title>",
        f"<desc>{escape(description)}</desc>",
        f'<rect width="{width}" height="{height}" fill="{BACKGROUND}"/>',
        f'<text x="24" y="28" font-size="17" font-weight="700" fill="{INK}">'
        f"{escape(title)}</text>",
    ]
    ticks = _ticks(low, high)
    for tick in ticks:
        fraction = (tick - low) / (high - low)
        y = plot_top + plot_height - fraction * plot_height
        parts.append(
            f'<line x1="{plot_left:.1f}" y1="{y:.1f}" '
            f'x2="{plot_left + plot_width:.1f}" y2="{y:.1f}" '
            f'stroke="{GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{plot_left - 10:.1f}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-size="11" fill="{MUTED}">{_fmt(tick, 2)}</text>'
        )
    parts.append(
        f'<line x1="{plot_left:.1f}" y1="{plot_top:.1f}" '
        f'x2="{plot_left:.1f}" y2="{plot_top + plot_height:.1f}" '
        f'stroke="{MUTED}" stroke-width="1"/>'
    )
    parts.append(
        f'<line x1="{plot_left:.1f}" y1="{plot_top + plot_height:.1f}" '
        f'x2="{plot_left + plot_width:.1f}" y2="{plot_top + plot_height:.1f}" '
        f'stroke="{MUTED}" stroke-width="1"/>'
    )
    parts.append(
        f'<text x="{plot_left + plot_width / 2:.1f}" y="{height - 14}" '
        f'text-anchor="middle" font-size="12" fill="{MUTED}">{escape(x_label)}</text>'
    )
    parts.append(
        f'<text x="18" y="{plot_top + plot_height / 2:.1f}" '
        f'text-anchor="middle" font-size="12" fill="{MUTED}" '
        f'transform="rotate(-90 18 {plot_top + plot_height / 2:.1f})">'
        f"{escape(y_label)}</text>"
    )
    return parts, plot_top + plot_height


def grouped_bar_chart(
    *,
    title: str,
    description: str,
    categories: Sequence[str],
    series: Sequence[dict[str, Any]],
    y_label: str,
    width: int = 920,
    height: int = 500,
    y_low: float | None = None,
    y_high: float | None = None,
    value_digits: int = 3,
) -> str:
    """Grouped bars with optional 95% error bars."""
    if not categories or not series:
        raise ValueError("grouped_bar_chart requires categories and series")
    for item in series:
        if len(item.get("values", ())) != len(categories):
            raise ValueError("each series needs one value per category")
    plot_left, plot_top = 72.0, 82.0
    plot_width, plot_height = width - plot_left - 28.0, height - plot_top - 92.0
    all_values = [
        value for item in series for value in item.get("values", ()) if _finite(value) is not None
    ]
    upper_with_error: list[float] = []
    for item in series:
        values = item.get("values", ())
        errors = item.get("errors", ()) or ()
        for index, value in enumerate(values):
            numeric = _finite(value)
            if numeric is None:
                continue
            error = _finite(errors[index]) if index < len(errors) else None
            upper_with_error.append(numeric + (error or 0.0))
    low = y_low if y_low is not None else _bounds(all_values)[0]
    if y_high is not None:
        high = y_high
    else:
        high = _bounds(all_values)[1]
        if upper_with_error:
            high = max(high, max(upper_with_error) * 1.04)
    if math.isclose(low, high):
        high = low + 1.0
    parts, baseline = _frame(
        title=title,
        description=description,
        width=width,
        height=height,
        plot_left=plot_left,
        plot_top=plot_top,
        plot_width=plot_width,
        plot_height=plot_height,
        low=low,
        high=high,
        y_label=y_label,
        x_label="System",
    )
    parts.append(_legend(series, x=plot_left, y=52))
    group_width = plot_width / len(categories)
    bar_width = group_width * 0.78 / len(series)
    for category_index, category in enumerate(categories):
        group_start = plot_left + category_index * group_width
        center = group_start + group_width / 2.0
        for series_index, item in enumerate(series):
            value = _finite(item["values"][category_index])
            if value is None:
                continue
            bar_left = (
                group_start
                + group_width * 0.11
                + series_index * bar_width
            )
            ratio = (value - low) / (high - low)
            bar_height = max(0.0, ratio * plot_height)
            bar_top = baseline - bar_height
            color = item.get("color") or PALETTE[series_index % len(PALETTE)]
            parts.append(
                f'<rect x="{bar_left:.1f}" y="{bar_top:.1f}" '
                f'width="{max(1.0, bar_width - 3):.1f}" height="{bar_height:.1f}" '
                f'rx="2" fill="{color}" opacity="0.9"/>'
            )
            error = None
            errors = item.get("errors") or ()
            if category_index < len(errors):
                error = _finite(errors[category_index])
            if error is not None:
                error_height = error / (high - low) * plot_height
                top = max(plot_top, bar_top - error_height)
                bottom = min(baseline, bar_top + error_height)
                center_x = bar_left + max(1.0, bar_width - 3) / 2.0
                parts.append(
                    f'<line x1="{center_x:.1f}" y1="{top:.1f}" '
                    f'x2="{center_x:.1f}" y2="{bottom:.1f}" '
                    f'stroke="{INK}" stroke-width="1.1"/>'
                )
                cap = min(4.0, bar_width / 4.0)
                parts.append(
                    f'<line x1="{center_x - cap:.1f}" y1="{top:.1f}" '
                    f'x2="{center_x + cap:.1f}" y2="{top:.1f}" '
                    f'stroke="{INK}" stroke-width="1.1"/>'
                )
                parts.append(
                    f'<line x1="{center_x - cap:.1f}" y1="{bottom:.1f}" '
                    f'x2="{center_x + cap:.1f}" y2="{bottom:.1f}" '
                    f'stroke="{INK}" stroke-width="1.1"/>'
                )
            parts.append(
                f'<text x="{bar_left + max(1.0, bar_width - 3) / 2.0:.1f}" '
                f'y="{max(plot_top + 12, bar_top - 5):.1f}" text-anchor="middle" '
                f'font-size="9" fill="{MUTED}">{_fmt(value, value_digits)}</text>'
            )
        parts.append(
            f'<text x="{center:.1f}" y="{baseline + 20:.1f}" text-anchor="end" '
            f'font-size="11" fill="{INK}" '
            f'transform="rotate(-24 {center:.1f} {baseline + 20:.1f})">'
            f"{escape(_truncate(category, 24))}</text>"
        )
    parts.append("</svg>")
    return "\n".join(parts)


def bar_chart(
    *,
    title: str,
    description: str,
    categories: Sequence[str],
    values: Sequence[float | None],
    y_label: str,
    errors: Sequence[float | None] | None = None,
    width: int = 920,
    height: int = 500,
    color: str = PALETTE[0],
) -> str:
    return grouped_bar_chart(
        title=title,
        description=description,
        categories=categories,
        series=[{"name": y_label, "values": list(values), "errors": list(errors or ()), "color": color}],
        y_label=y_label,
        width=width,
        height=height,
    )


def line_chart(
    *,
    title: str,
    description: str,
    x_values: Sequence[float],
    series: Sequence[dict[str, Any]],
    x_label: str,
    y_label: str,
    width: int = 920,
    height: int = 500,
    y_low: float | None = None,
    y_high: float | None = None,
) -> str:
    """Line chart with one point per x value; missing points break the line."""
    if not x_values or not series:
        raise ValueError("line_chart requires x values and series")
    if len(x_values) < 2:
        raise ValueError("line_chart requires at least two x values")
    plot_left, plot_top = 72.0, 82.0
    plot_width, plot_height = width - plot_left - 28.0, height - plot_top - 92.0
    low_x, high_x = float(x_values[0]), float(x_values[-1])
    if math.isclose(low_x, high_x):
        high_x = low_x + 1.0
    all_values = [value for item in series for value in item.get("values", ()) if _finite(value) is not None]
    low = y_low if y_low is not None else _bounds(all_values)[0]
    high = y_high if y_high is not None else _bounds(all_values)[1]
    if math.isclose(low, high):
        high = low + 1.0
    parts, baseline = _frame(
        title=title,
        description=description,
        width=width,
        height=height,
        plot_left=plot_left,
        plot_top=plot_top,
        plot_width=plot_width,
        plot_height=plot_height,
        low=low,
        high=high,
        y_label=y_label,
        x_label=x_label,
    )
    parts.append(_legend(series, x=plot_left, y=52))

    def point(x_value: float, y_value: float) -> tuple[float, float]:
        px = plot_left + (x_value - low_x) / (high_x - low_x) * plot_width
        py = baseline - (y_value - low) / (high - low) * plot_height
        return px, py

    for x_value in x_values:
        px, _ = point(float(x_value), low)
        parts.append(
            f'<text x="{px:.1f}" y="{baseline + 20:.1f}" text-anchor="middle" '
            f'font-size="10" fill="{MUTED}">{escape(str(int(x_value)))}</text>'
        )
    for series_index, item in enumerate(series):
        color = item.get("color") or PALETTE[series_index % len(PALETTE)]
        values = list(item.get("values", ()))
        if len(values) != len(x_values):
            raise ValueError("each line series needs one value per x value")
        segment: list[str] = []
        for x_value, y_value in zip(x_values, values, strict=True):
            numeric = _finite(y_value)
            if numeric is None:
                if len(segment) > 1:
                    parts.append(
                        f'<polyline points="{" ".join(segment)}" fill="none" '
                        f'stroke="{color}" stroke-width="2.2"/>'
                    )
                segment = []
                continue
            px, py = point(float(x_value), numeric)
            segment.append(f"{px:.1f},{py:.1f}")
            parts.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="{color}" '
                f'stroke="{BACKGROUND}" stroke-width="1"/>'
            )
        if len(segment) > 1:
            parts.append(
                f'<polyline points="{" ".join(segment)}" fill="none" '
                f'stroke="{color}" stroke-width="2.2"/>'
            )
    parts.append("</svg>")
    return "\n".join(parts)


def scatter_chart(
    *,
    title: str,
    description: str,
    series: Sequence[dict[str, Any]],
    x_label: str,
    y_label: str,
    width: int = 920,
    height: int = 520,
) -> str:
    """Scatter plot for cost/fidelity trade-offs with point labels."""
    if not series:
        raise ValueError("scatter_chart requires series")
    plot_left, plot_top = 72.0, 82.0
    plot_width, plot_height = width - plot_left - 28.0, height - plot_top - 92.0
    points = [
        point
        for item in series
        for point in item.get("points", ())
        if _finite(point.get("x")) is not None and _finite(point.get("y")) is not None
    ]
    if not points:
        raise ValueError("scatter_chart requires at least one finite point")
    low_x, high_x = _bounds([point["x"] for point in points], include_zero=False)
    low_y, high_y = _bounds([point["y"] for point in points])
    parts, baseline = _frame(
        title=title,
        description=description,
        width=width,
        height=height,
        plot_left=plot_left,
        plot_top=plot_top,
        plot_width=plot_width,
        plot_height=plot_height,
        low=low_y,
        high=high_y,
        y_label=y_label,
        x_label=x_label,
    )
    parts.append(_legend(series, x=plot_left, y=52))
    for point in points:
        px = plot_left + (float(point["x"]) - low_x) / (high_x - low_x) * plot_width
        py = baseline - (float(point["y"]) - low_y) / (high_y - low_y) * plot_height
        series_index = next(
            index
            for index, item in enumerate(series)
            if point in item.get("points", ())
        )
        color = series[series_index].get("color") or PALETTE[series_index % len(PALETTE)]
        parts.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="{color}" '
            f'stroke="{BACKGROUND}" stroke-width="1"/>'
        )
        if point.get("label"):
            parts.append(
                f'<text x="{px + 8:.1f}" y="{py - 7:.1f}" font-size="10" '
                f'fill="{INK}">{escape(_truncate(str(point["label"]), 18))}</text>'
            )
    parts.append("</svg>")
    return "\n".join(parts)


def write_svg(path: str | Path, svg: str) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(svg, encoding="utf-8")
    return target
