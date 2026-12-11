export type ServiceState =
  "HEALTHY" | "DEGRADED" | "UNAVAILABLE" | "INITIALIZING" | "UNKNOWN";

export const services = [
  {
    id: "gateway",
    name: "Backend API",
    group: "Application",
    detail:
      "Gateway liveness and readiness cover the serving process and configured foundation checks.",
  },
  {
    id: "security",
    name: "Zero Trust security service",
    group: "Application",
    detail:
      "Independent readiness for identity and policy enforcement is not published to the application.",
  },
  {
    id: "ml",
    name: "ML inference service",
    group: "Application",
    detail:
      "Model registration metadata does not verify inference availability. No browser health operation is published.",
  },
  {
    id: "knowledge",
    name: "Knowledge security service",
    group: "Application",
    detail:
      "Assessment receipts do not establish service readiness or vector database availability.",
  },
  {
    id: "twin",
    name: "Digital twin service",
    group: "Application",
    detail:
      "The reference Twin health endpoint returns a process self-report. Its readiness flags are static in the current producer.",
  },
  {
    id: "postgres",
    name: "PostgreSQL",
    group: "Data",
    detail:
      "Gateway readiness can fail on database or migration dependencies. The aggregate signal cannot establish PostgreSQL availability independently.",
  },
  {
    id: "redis",
    name: "Redis",
    group: "Data",
    detail:
      "The configured cache exporter is internal. Its absence is not a cache failure.",
  },
  {
    id: "qdrant",
    name: "Qdrant",
    group: "Data",
    detail:
      "Vector database metrics are internal. Collection references alone do not verify availability.",
  },
  {
    id: "prometheus",
    name: "Prometheus",
    group: "Observability",
    detail:
      "Prometheus scrape and alert state are available only through authorized monitoring access.",
  },
  {
    id: "grafana",
    name: "Grafana",
    group: "Observability",
    detail:
      "Grafana is an authorized destination when configured. An available dashboard link supplies no service health evidence.",
  },
  {
    id: "mlflow",
    name: "MLflow",
    group: "Observability",
    detail:
      "Tracking infrastructure is private. Recorded experiments can originate from the local fallback.",
  },
] as const;

export const referenceDependencies = [
  ["Backend API", "PostgreSQL", "Reference startup dependency"],
  ["Backend API", "Redis", "Reference startup dependency"],
  ["Knowledge security service", "Qdrant", "Configured vector store"],
  ["ML inference service", "MLflow", "Optional research tracking"],
  ["Grafana", "Prometheus", "Provisioned dashboard data source"],
] as const;

export const grafanaDashboards = [
  ["sentinel-infra", "Infrastructure overview"],
  ["sentinel-services", "API and service telemetry"],
  ["sentinel-data", "Data tier"],
  ["sentinel-twin", "Digital Twin benchmarks"],
] as const;

export const alertCatalog = [
  ["ServiceUnavailable", "critical"],
  ["ElevatedErrorRate", "warning"],
  ["ExcessiveLatency", "warning"],
  ["HighCpuUtilization", "warning"],
  ["HighMemoryUtilization", "warning"],
  ["StorageCapacityWarning", "warning"],
  ["DatabaseUnavailable", "critical"],
  ["CacheUnavailable", "critical"],
  ["ModelInferenceFailure", "warning"],
  ["SimulationExecutionFailure", "warning"],
  ["SimulationResourceViolation", "warning"],
  ["EventProcessingDelay", "warning"],
  ["MonitoringServiceFailure", "warning"],
] as const;
