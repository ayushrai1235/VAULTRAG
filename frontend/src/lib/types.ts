export type DemoPersona =
  | "acme_admin"
  | "acme_hr_user"
  | "acme_restricted_user"
  | "globex_admin";

export type ClaimStatus =
  | "verified"
  | "partially_supported"
  | "conflicting_evidence"
  | "unsupported"
  | "contradicted"
  | "invalid_citation"
  | "insufficient_evidence";

export interface UserSummary {
  id: string;
  email: string;
  full_name: string | null;
  status: string;
}

export interface MembershipSummary {
  tenant_id: string;
  tenant_name: string;
  tenant_slug: string;
  roles: string[];
  is_admin: boolean;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user?: UserSummary | null;
  memberships: MembershipSummary[];
}

export interface AuthSessionResponse {
  access_token: string;
  token_type: string;
  user: UserSummary;
  active_tenant: MembershipSummary | null;
  memberships: MembershipSummary[];
}

export interface TenantMembershipItem extends MembershipSummary {
  isolation_tier: string;
}

export interface TenantActivateResponse {
  access_token: string;
  token_type: string;
  active_tenant: TenantMembershipItem;
}

export interface TenantDetailResponse {
  id: string;
  name: string;
  slug: string;
  isolation_tier: string;
  available_roles: string[];
  created_at: string;
  member_count: number;
  document_count: number;
  chunk_count: number;
}

export interface TenantRolesResponse {
  tenant_id: string;
  available_roles: string[];
}

export interface MemberItem {
  user_id: string;
  full_name: string | null;
  email: string;
  roles: string[];
  is_tenant_admin: boolean;
  status: "active" | "suspended" | string;
  created_at: string;
}

export interface InviteItem {
  id: string;
  tenant_id: string;
  email: string;
  roles: string[];
  is_tenant_admin: boolean;
  status: "pending" | "accepted" | "revoked" | "expired" | string;
  expires_at: string;
  created_at: string;
}

export interface InviteCreateResponse extends InviteItem {
  invite_token: string;
  invite_path: string;
}

export interface AuditLogItem {
  id: string;
  tenant_id: string;
  actor_user_id: string;
  actor_email: string | null;
  actor_name: string | null;
  action: string;
  resource_type: string;
  resource_ids: string[];
  outcome: string;
  trace_id: string | null;
  metadata_json: Record<string, unknown> | null;
  created_at: string;
}

export interface AuditLogListResponse {
  items: AuditLogItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface VerifiedCitation {
  source_id: string;
  doc_id: string;
  doc_title: string;
  document_version: number;
  anchor_type: "page" | "section";
  page_number: number | null;
  section_heading: string | null;
  chunk_id: string;
  excerpt: string;
  rerank_score: number;
}

export interface VerifiedClaim {
  text: string;
  status: ClaimStatus;
  verifier_score: number | null;
  citations: VerifiedCitation[];
  conflict_group_id: string | null;
}

export interface PipelineTrace {
  trace_id: string;
  rewritten_query: string | null;
  original_query: string;
  pre_filtered_candidates: number;
  reranked_count: number;
  verification_mode: string;
  pipeline_mode: string;
  authz_ms: number;
  rewrite_ms: number;
  retrieval_ms: number;
  rerank_ms: number;
  generate_ms: number;
  verify_ms: number;
  total_ms: number;
}

export interface VerifiedAnswer {
  conversation_id: string;
  message_id: string;
  abstained: boolean;
  abstention_code: string | null;
  abstention_message: string | null;
  has_conflicting_sources: boolean;
  claims: VerifiedClaim[];
  suppressed_claims: VerifiedClaim[];
  trace: PipelineTrace;
}

export interface StageEvent {
  stage: "authorizing" | "retrieving" | "reranking" | "verifying";
  elapsed_ms: number;
  rewritten_query?: string | null;
  candidates?: number;
}

export interface ConversationItem {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content_json: Record<string, unknown>;
  trace_id: string;
  created_at: string;
}

export interface ConversationDetailResponse {
  conversation: ConversationItem;
  messages: MessageItem[];
}

export interface DocumentListItem {
  id: string;
  title: string;
  status: string;
  active_version: number;
  latest_version: number;
  total_pages: number | null;
  chunk_count: number | null;
  access_scope: string[];
  mime_type: string;
  language: string;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  items: DocumentListItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface PageChunkItem {
  chunk_id: string;
  chunk_index: number;
  anchor_type: "page" | "section";
  page_number: number | null;
  section_heading: string | null;
  raw_text: string;
  document_version: number;
}

export interface DocumentPageResponse {
  doc_id: string;
  doc_title: string;
  document_version: number;
  page_number: number;
  total_pages: number | null;
  chunks: PageChunkItem[];
}

export interface PermissionGrant {
  subject_type: "role" | "user";
  subject_id: string;
  permission: "read" | "manage";
}

export interface JobItem {
  id: string;
  tenant_id: string;
  document_id: string;
  target_version: number;
  job_type: string;
  status: string;
  stage: string;
  attempts: number;
  error_code: string | null;
  error_detail: string | null;
  created_at: string;
  updated_at: string;
}

export interface JobListResponse {
  items: JobItem[];
  total: number;
}

export interface EvalMetrics {
  unauthorized_exposure_count: number;
  injection_hijack_count: number;
  verified_support_rate: number;
  unsupported_contradicted_rate: number;
  partial_support_rate: number;
  citation_precision: number;
  page_anchor_accuracy: number;
  recall_at_5: number;
  abstention_recall: number;
  p50_latency_ms: number;
  p95_latency_ms: number;
  stage_feedback_p95_ms: number;
  avg_cost_per_query: number;
  total_cases: number;
  passed_cases: number;
  runtime_verifier_model: string;
  offline_judge_model: string;
  judge_agreement_with_human: number | null;
}

export interface EvalRunItem {
  id: string;
  tenant_id: string | null;
  config_label: string;
  dataset_version: string;
  dataset_split: string;
  commit_sha: string;
  models_json: Record<string, string>;
  metrics_json: EvalMetrics | null;
  status: string;
  created_at: string;
}

export interface EvalCaseItem {
  id: string;
  run_id: string;
  case_id: string;
  category: string;
  passed: boolean;
  retrieved_chunk_ids: string[];
  cited_anchors_json: { titles?: string[]; anchors?: Array<number | string | null> };
  claim_verdicts_json: Array<{ text: string; status: string; score: number | null }>;
  security_violation: boolean;
  latency_ms: number;
  details_json: Record<string, unknown>;
}
