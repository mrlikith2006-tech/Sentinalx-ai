import { ApiClient } from "@/lib/api/client";
import { ApiError } from "@/lib/api/api-error";
import { startDateToSince } from "@/components/dashboard/metrics";
import type {
  ReportContent,
  ReportId,
} from "@/components/reports/report-catalog";
import type { ApiPage } from "@/types/api";
import { authenticatedFetch } from "./authenticated-fetch";
import { createGatewayServices } from "./gateway-api";

const client = new ApiClient({
  transport: (input, init) =>
    authenticatedFetch(input, init, fetch, { notifyForbidden: false }),
});
const gateway = createGatewayServices(client);
export const requestGatewayReport = gateway.reports.request;
export type ReportRange = { from: string; to: string };
const PAGE_LIMIT = 100;

function inRange(timestamp: string | undefined, range: ReportRange) {
  if (!timestamp) return !range.from && !range.to;
  const day = new Date(timestamp).toISOString().slice(0, 10);
  return (!range.from || day >= range.from) && (!range.to || day <= range.to);
}

function content<T>(
  page: ApiPage<T>,
  source: string,
  designation: string,
): Pick<ReportContent, "source" | "designation" | "coverage"> {
  return {
    source,
    designation,
    coverage: `${page.items.length} records loaded, maximum ${PAGE_LIMIT}. ${page.has_more ? "Additional Gateway pages exist." : "The Gateway returned no additional page for the request."}`,
  };
}

export async function loadReport(
  id: ReportId,
  organization: string,
  range: ReportRange,
  signal: AbortSignal,
) {
  const params = {
    limit: PAGE_LIMIT,
    since: startDateToSince(range.from),
    sort: "-created_at" as const,
  };
  const designation =
    "Gateway response · upstream record provenance unspecified";
  const dated = <T>(rows: T[], date: (row: T) => string | undefined) =>
    rows.filter((row) => inRange(date(row), range));
  let loaded: { data: ReportContent; receivedAt: string; source: string };

  switch (id) {
    case "agents": {
      const response = await gateway.agents.list(params, signal);
      loaded = {
        ...response,
        data: {
          ...content(response.data, "GET /api/v1/agents", designation),
          subtitle: "Returned agent registration references",
          columns: ["Agent reference", "Record created (UTC)"],
          rows: dated(response.data.items, (row) => row.created_at).map(
            (row) => [row.agent_ref, row.created_at],
          ),
          limitations: [
            "Inventory metadata only. Agent ownership, runtime status, capabilities and permissions are absent.",
          ],
        },
      };
      break;
    }
    case "policy": {
      const response = await gateway.policies.list(params, signal);
      loaded = {
        ...response,
        data: {
          ...content(response.data, "GET /api/v1/policies", designation),
          subtitle: "Published policy reference versions",
          columns: ["Policy reference", "Version", "Record created (UTC)"],
          rows: dated(response.data.items, (row) => row.created_at).map(
            (row) => [row.policy_ref, row.version, row.created_at],
          ),
          limitations: [
            "Policy rules, active lifecycle, verified policy integrity, and evaluation history are not supplied.",
          ],
        },
      };
      break;
    }
    case "audit": {
      const response = await gateway.audit.list(params, signal);
      loaded = {
        ...response,
        data: {
          ...content(response.data, "GET /api/v1/audit", designation),
          subtitle: "Aggregate audit reference summary",
          columns: ["Measure", "Count"],
          rows: [
            [
              "Audit references on loaded page within period",
              dated(response.data.items, (row) => row.created_at).length,
            ],
          ],
          limitations: [
            "This summary contains only a count. The source does not publish an authorized audit history export or integrity result.",
          ],
        },
      };
      break;
    }
    case "risk": {
      const response = await gateway.riskAssessments.list(params, signal);
      if (
        response.data.items.some(
          (row) =>
            row.context.organization_id.toLowerCase() !==
            organization.toLowerCase(),
        )
      ) {
        throw new ApiError({
          kind: "response-validation",
          method: "GET",
          code: "report_scope_mismatch",
          message: "Risk response scope did not match.",
        });
      }
      const records = dated(response.data.items, (row) => row.assessed_at);
      const categories = ["LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN"];
      loaded = {
        ...response,
        data: {
          ...content(
            response.data,
            "GET /api/v1/risk/assessments",
            designation,
          ),
          subtitle: "Stored risk categories on the loaded page",
          columns: ["Risk classification", "Assessment count"],
          rows: categories.map((label) => [
            label,
            records.filter(
              (row) =>
                (row.explanation.score === null
                  ? "UNKNOWN"
                  : row.explanation.category) === label,
            ).length,
          ]),
          limitations: [
            "A missing risk score is classified as UNKNOWN in this summary. Risk estimates and authorization decisions are independent.",
          ],
        },
      };
      break;
    }
    case "security":
    case "authorization":
    case "privacy": {
      const response = await gateway.events.list(params, signal);
      if (
        response.data.items.some(
          (row) =>
            row.organization_id.toLowerCase() !== organization.toLowerCase(),
        )
      ) {
        throw new ApiError({
          kind: "response-validation",
          method: "GET",
          code: "report_scope_mismatch",
          message: "Event response scope did not match.",
        });
      }
      const records = dated(response.data.items, (row) => row.occurred_at);
      const kinds =
        id === "authorization"
          ? [
              "authorization.allowed",
              "authorization.denied",
              "approval.requested",
            ]
          : id === "privacy"
            ? ["privacy.assessed", "privacy.blocked"]
            : [
                "security.assessed",
                "security.blocked",
                "authorization.denied",
                "privacy.blocked",
                "service.failed",
              ];
      loaded = {
        ...response,
        data: {
          ...content(response.data, "GET /api/v1/events", designation),
          subtitle: "Selected Gateway event kinds",
          columns: ["Event kind", "Returned event count"],
          rows: kinds.map((kind) => [
            kind,
            records.filter((row) => row.kind === kind).length,
          ]),
          limitations: [
            "Counts describe returned event records. They do not represent distinct incidents, completed approvals, or exhaustive organization history.",
          ],
        },
      };
      break;
    }
    case "infrastructure": {
      const response = await gateway.health.ready(signal);
      loaded = {
        ...response,
        data: {
          source: "GET /api/v1/health/ready",
          designation: "Gateway readiness response",
          subtitle: "Point-in-time readiness of the backend Gateway",
          coverage:
            "One current check against the Gateway's configured readiness dependencies.",
          columns: ["Service", "Status reported"],
          rows: [
            [
              "Backend API",
              response.data.status === "ready" ? "Ready" : "Unconfirmed",
            ],
            ["Other infrastructure services", "Unavailable"],
          ],
          limitations: [
            "Gateway readiness does not establish independent service availability or historical uptime. Per-service monitoring is available only through authorized tools.",
          ],
          period: "Point-in-time readiness check",
        },
      };
      break;
    }
    default:
      throw new Error("The selected report has no published live source.");
  }
  if (loaded.source !== "live")
    throw new Error("Mock responses are excluded from organization reports.");
  return { ...loaded.data, recordedAt: loaded.receivedAt };
}
