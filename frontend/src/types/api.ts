import type { components, operations, paths } from "@/types/generated-api";

export type ApiComponents = components["schemas"];
export type ApiOperations = operations;
export type ApiPaths = paths;

export type ApiSchemaName = keyof ApiComponents;
export type ApiSchema<Name extends ApiSchemaName> = ApiComponents[Name];

export type PageEnvelopeName =
  | "Envelope_Page_Agent__"
  | "Envelope_Page_Session__"
  | "Envelope_Page_AssessmentRecord__"
  | "Envelope_Page_Approval__"
  | "Envelope_Page_Policy__"
  | "Envelope_Page_Audit__"
  | "Envelope_Page_Model__"
  | "Envelope_Page_Experiment__"
  | "Envelope_Page_Benchmark__"
  | "Envelope_Page_Event__"
  | "Envelope_Page_Assessment__";

export type ApiPageEnvelope<Name extends PageEnvelopeName> = ApiSchema<Name>;

export interface ApiResult<T> {
  data: T;
  requestId: string;
  receivedAt: string;
  source: "live" | "development-mock";
}

export interface ApiPage<T> {
  items: T[];
  offset: number;
  limit: number;
  has_more: boolean;
}

export interface CollectionParams {
  limit?: number;
  offset?: number;
  sort?: "created_at" | "-created_at";
  since?: string;
  id?: string;
}

export type RequestBodyFor<Operation> = Operation extends {
  requestBody?: { content?: { "application/json"?: infer Body } };
}
  ? Body
  : never;

export type ResponseBodyFor<
  Operation,
  Status extends number = 200,
> = Operation extends {
  responses: infer Responses;
}
  ? Status extends keyof Responses
    ? Responses[Status] extends {
        content?: { "application/json"?: infer Body };
      }
      ? Body
      : never
    : never
  : never;

export type Provenance = "live" | "development-mock";
