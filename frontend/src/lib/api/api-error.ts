export type ApiErrorKind =
  | "http"
  | "network"
  | "timeout"
  | "cancelled"
  | "request-validation"
  | "response-validation"
  | "configuration";

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status?: number;
  readonly code: string;
  readonly requestId?: string;
  readonly retryable: boolean;
  readonly method: string;

  constructor(input: {
    kind: ApiErrorKind;
    message: string;
    code: string;
    method: string;
    status?: number;
    requestId?: string;
    retryable?: boolean;
    cause?: unknown;
  }) {
    super(input.message);
    this.name = "ApiError";
    this.kind = input.kind;
    this.status = input.status;
    this.code = input.code;
    this.requestId = input.requestId;
    this.retryable = input.retryable ?? false;
    this.method = input.method;
  }

  get userMessage(): string {
    if (this.status === 401)
      return "Your session is no longer valid. Sign in again.";
    if (this.status === 403)
      return "The server denied access to this resource.";
    if (this.status === 501)
      return "This service operation is not implemented yet.";
    if (this.status === 503) return "The service is temporarily unavailable.";
    if (this.kind === "timeout") return "The request timed out.";
    if (this.kind === "network") return "The service could not be reached.";
    if (this.kind === "response-validation")
      return "The service returned data that does not match its contract.";
    return "The request could not be completed.";
  }
}
