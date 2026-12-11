import type { z } from "zod";
import {
  ApprovalSchema,
  AuditSchema,
  PolicySchema,
  SessionMetadataSchema,
} from "@/lib/api/schemas";

export type ApprovalRecord = z.infer<typeof ApprovalSchema>;
export type AuditRecord = z.infer<typeof AuditSchema>;
export type PolicyRecord = z.infer<typeof PolicySchema>;
export type SessionRecord = z.infer<typeof SessionMetadataSchema>;
