import type { Cell, ReportSnapshot } from "./report-catalog";
import { spreadsheetCell } from "../../lib/privacy-presentation";

export function reportMetadata(report: ReportSnapshot): [string, Cell][] {
  return [
    ["Report", report.title],
    ["Generated (UTC)", report.generatedAt],
    ["Source", report.source],
    ["Reporting period", report.reportingPeriod],
    ["Organization", report.organization?.name ?? "Not applicable"],
    ["Organization reference", report.organization?.id ?? null],
    ["Model version", report.modelVersion ?? null],
    ["Dataset version", report.datasetVersion ?? null],
    ["Data freshness", report.freshness],
    ["Source recorded / received (UTC)", report.recordedAt ?? null],
    ["Designation", report.designation],
    ["Coverage", report.coverage],
  ];
}

function reportCsv(report: ReportSnapshot) {
  const metadata = [
    ...reportMetadata(report),
    ["Limitations", report.limitations.join(" | ")] as [string, Cell],
  ];
  const rows = report.rows.length
    ? report.rows
    : [report.columns.map(() => null)];
  return (
    [
      [...metadata.map(([key]) => key), ...report.columns],
      ...rows.map((row) => [...metadata.map(([, value]) => value), ...row]),
    ]
      .map((row) => row.map(spreadsheetCell).join(","))
      .join("\r\n") + "\r\n"
  );
}

const xml = (value: string) =>
  value
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&apos;");
const wrap = (value: string, size: number) => {
  const lines: string[] = [];
  let current = "";
  for (const word of value.split(/\s+/u)) {
    if (current && current.length + word.length + 1 > size) {
      lines.push(current);
      current = "";
    }
    current += (current ? " " : "") + word;
  }
  if (current) lines.push(current);
  return lines;
};

function reportSvg(report: ReportSnapshot) {
  const chart = report.chart;
  if (!chart?.points.length)
    throw new Error("This report has no chart to export.");
  const width = 1120;
  const left = 460;
  const axisWidth = 465;
  const valueMin = Math.min(0, ...chart.points.map((point) => point.value));
  const valueMax = Math.max(
    0,
    ...chart.points.map((point) => point.value),
    valueMin + 1e-9,
  );
  const x = (value: number) =>
    left + ((value - valueMin) / (valueMax - valueMin)) * axisWidth;
  const values = new Intl.NumberFormat("en", { maximumSignificantDigits: 6 });
  const label = (text: string, x: number, y: number, style = "") =>
    `<text x="${x}" y="${y}" ${style}>${xml(text)}</text>`;
  const heading = [
    `${report.title} · ${chart.title} (${chart.unit})`,
    report.subtitle,
    `${report.designation} · ${report.reportingPeriod}`,
    `Source: ${report.source} · Generated: ${report.generatedAt}`,
    ...report.limitations.filter((note) =>
      note.startsWith("Recorded configuration:"),
    ),
  ].flatMap((line) => wrap(line, 118));
  const elements = heading.map((line, i) =>
    label(
      line,
      25,
      35 + i * 23,
      i === 0 ? 'font-size="19" font-weight="700"' : 'font-size="13"',
    ),
  );
  let y = 58 + heading.length * 23;
  const top = y - 18;
  for (const point of chart.points) {
    const lines = wrap(
      [point.label, point.condition].filter(Boolean).join(" · "),
      52,
    );
    const start = Math.min(x(0), x(point.value));
    const barWidth = Math.abs(x(0) - x(point.value));
    lines.forEach((line, i) => elements.push(label(line, 26, y + i * 16)));
    elements.push(
      `<rect x="${start}" y="${y - 12}" width="${barWidth}" height="13" fill="#036987"/>`,
    );
    elements.push(
      label(
        `${values.format(point.value)} ${chart.unit}`,
        940,
        y,
        'font-size="13"',
      ),
    );
    y += Math.max(30, 16 * lines.length + 8);
  }
  elements.push(
    `<line x1="${x(0)}" x2="${x(0)}" y1="${top}" y2="${y - 16}" stroke="#64748b"/>`,
  );
  const title = xml(`${report.title}: ${chart.title} (${chart.unit})`);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${y + 12}" viewBox="0 0 ${width} ${y + 12}" role="img" aria-labelledby="title desc"><title id="title">${title}</title><desc id="desc">${xml([report.subtitle, report.coverage, ...report.limitations].join(" "))}</desc><rect width="100%" height="100%" fill="#ffffff"/><g fill="#172235" font-family="sans-serif" font-size="13">${elements.join("")}</g></svg>`;
}

export function downloadReport(
  report: ReportSnapshot,
  format: "csv" | "json" | "svg",
) {
  const data =
    format === "json"
      ? JSON.stringify({ schemaVersion: "1.0.0", ...report }, null, 2)
      : format === "csv"
        ? reportCsv(report)
        : reportSvg(report);
  const mime =
    format === "json"
      ? "application/json"
      : format === "csv"
        ? "text/csv;charset=utf-8"
        : "image/svg+xml";
  const url = URL.createObjectURL(new Blob([data], { type: mime }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `sentinelai-${report.templateId}-${report.generatedAt.slice(0, 10)}.${format}`;
  try {
    link.click();
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
