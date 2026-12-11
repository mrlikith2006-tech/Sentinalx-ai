import { Button, Card } from "@/components/ui";
import type { ReportChart, ReportSnapshot } from "./report-catalog";
import { reportMetadata } from "./report-export";

const formatter = new Intl.NumberFormat("en", { maximumSignificantDigits: 8 });
const format = (value: number) => formatter.format(value);

function ReportChartPreview({ chart }: { chart: ReportChart }) {
  const max = Math.max(
    1e-9,
    ...chart.points.map((point) => Math.abs(point.value)),
  );
  return (
    <figure className="report-chart">
      <figcaption>
        {chart.title} ({chart.unit})
      </figcaption>
      <ul>
        {chart.points.map((point, index) => (
          <li key={index}>
            <span>
              {point.label}
              {point.condition && <small>{point.condition}</small>}
            </span>
            <div aria-hidden="true">
              <i
                style={{
                  width: `${(50 * Math.abs(point.value)) / max}%`,
                  left: `${point.value < 0 ? 50 - (50 * Math.abs(point.value)) / max : 50}%`,
                }}
              />
            </div>
            <strong>
              {format(point.value)} {chart.unit}
            </strong>
          </li>
        ))}
      </ul>
    </figure>
  );
}

export type ExportAction = "csv" | "json" | "svg" | "print";

export function ReportPreview({
  report,
  onExport,
}: {
  report: ReportSnapshot;
  onExport: (action: ExportAction) => void;
}) {
  return (
    <div className="reports-stack">
      <Card
        title="Export selected preview"
        description="Download a file from this snapshot, or print it using the browser’s PDF option."
      >
        <div className="reports-actions">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => onExport("json")}
          >
            Download JSON
          </Button>
          <Button variant="secondary" size="sm" onClick={() => onExport("csv")}>
            Download CSV
          </Button>
          {Boolean(report.chart?.points.length) && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => onExport("svg")}
            >
              Download chart SVG
            </Button>
          )}
          <Button
            variant="secondary"
            size="sm"
            onClick={() => onExport("print")}
          >
            Print / Save as PDF
          </Button>
        </div>
      </Card>
      <article
        className="reports-print reports-stack"
        aria-label="Printable report preview"
      >
        <header>
          <h2>{report.title}</h2>
          <p>{report.subtitle}</p>
        </header>
        <dl className="reports-facts">
          {reportMetadata(report)
            .slice(1)
            .map(([key, value]) => (
              <div key={key}>
                <dt>{key}</dt>
                <dd>{value ?? "Unavailable"}</dd>
              </div>
            ))}
        </dl>
        {report.chart && report.chart.points.length > 0 && (
          <ReportChartPreview chart={report.chart} />
        )}
        <div className="reports-table">
          <table>
            <caption>Report data</caption>
            <thead>
              <tr>
                {report.columns.map((column, i) => (
                  <th scope="col" key={i}>
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {report.rows.length ? (
                report.rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((cell, at) => (
                      <td key={at}>
                        {typeof cell === "number"
                          ? format(cell)
                          : (cell ?? "Unavailable")}
                      </td>
                    ))}
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={report.columns.length}>
                    No matching records were returned for this snapshot.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <section>
          <h3>Limitations</h3>
          <ul>
            {report.limitations.map((value, index) => (
              <li key={index}>{value}</li>
            ))}
          </ul>
        </section>
      </article>
    </div>
  );
}
