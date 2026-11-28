import type {
  AuditLogListResponse,
  AuthSessionResponse,
  ConversationDetailResponse,
  ConversationItem,
  DemoPersona,
  DocumentListResponse,
  DocumentPageResponse,
  EvalCaseItem,
  EvalRunItem,
  InviteCreateResponse,
  InviteItem,
  JobItem,
  JobListResponse,
  LoginResponse,
  MemberItem,
  PermissionGrant,
  TenantActivateResponse,
  TenantDetailResponse,
  TenantMembershipItem,
  TenantRolesResponse,
} from "./types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

let inMemoryToken: string | null = null;
let refreshHandler: (() => Promise<string | null>) | null = null;

export function setInMemoryToken(token: string | null): void {
  inMemoryToken = token;
}

export function getInMemoryToken(): string | null {
  return inMemoryToken;
}

export function registerRefreshHandler(fn: () => Promise<string | null>): void {
  refreshHandler = fn;
}

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  retryOn401 = true
): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (inMemoryToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${inMemoryToken}`);
  }
  if (
    init.body &&
    !(init.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  if (resp.status === 401 && retryOn401 && refreshHandler) {
    const newToken = await refreshHandler();
    if (newToken) {
      headers.set("Authorization", `Bearer ${newToken}`);
      const retried = await fetch(`${API_BASE_URL}${path}`, {
        ...init,
        headers,
        credentials: "include",
      });
      if (!retried.ok) {
        const errBody = await retried.json().catch(() => ({}));
        throw new ApiError(
          retried.status,
          errBody.detail || retried.statusText,
          errBody.code
        );
      }
      return (await retried.json()) as T;
    }
  }

  if (!resp.ok) {
    const errBody = await resp.json().catch(() => ({}));
    throw new ApiError(
      resp.status,
      errBody.detail || resp.statusText,
      errBody.code
    );
  }
  return (await resp.json()) as T;
}

export const api = {
  getAuthConfig: () => apiFetch<{ demo_mode: boolean }>("/auth/config", {}, false),

  login: (email: string, password: string) =>
    apiFetch<LoginResponse>(
      "/auth/login",
      {
        method: "POST",
        body: JSON.stringify({ email, password }),
      },
      false
    ),

  registerCompany: (payload: {
    full_name: string;
    email: string;
    password: string;
    company_name: string;
    company_slug?: string;
  }) =>
    apiFetch<AuthSessionResponse>(
      "/auth/register-company",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      false
    ),

  registerUser: (payload: {
    full_name: string;
    email: string;
    password: string;
    invite_token?: string;
  }) =>
    apiFetch<AuthSessionResponse>(
      "/auth/register",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      false
    ),

  acceptInvite: (payload: {
    token: string;
    full_name?: string;
    password?: string;
  }) =>
    apiFetch<AuthSessionResponse>("/auth/accept-invite", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  changePassword: (payload: {
    current_password: string;
    new_password: string;
  }) =>
    apiFetch<{ status: string }>("/auth/change-password", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  refresh: () =>
    apiFetch<{ access_token: string; token_type: string }>(
      "/auth/refresh",
      { method: "POST" },
      false
    ),

  logout: () =>
    apiFetch<{ status: string }>("/auth/logout", { method: "POST" }, false),

  demoSwitch: (demo_persona_id: DemoPersona) =>
    apiFetch<LoginResponse>(
      "/auth/demo-switch",
      {
        method: "POST",
        body: JSON.stringify({ demo_persona_id }),
      },
      false
    ),

  listTenants: () => apiFetch<TenantMembershipItem[]>("/tenants"),

  createTenant: (payload: { name: string; slug?: string }) =>
    apiFetch<TenantActivateResponse>("/tenants", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  activateTenant: (tenantId: string) =>
    apiFetch<TenantActivateResponse>(`/tenants/${tenantId}/activate`, {
      method: "POST",
    }),

  getTenantDetail: (tenantId: string) =>
    apiFetch<TenantDetailResponse>(`/tenants/${tenantId}`),

  updateTenant: (tenantId: string, payload: { name: string }) =>
    apiFetch<TenantDetailResponse>(`/tenants/${tenantId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listTenantRoles: (tenantId: string) =>
    apiFetch<TenantRolesResponse>(`/tenants/${tenantId}/roles`),

  addTenantRole: (tenantId: string, role: string) =>
    apiFetch<TenantRolesResponse>(`/tenants/${tenantId}/roles`, {
      method: "POST",
      body: JSON.stringify({ role }),
    }),

  deleteTenantRole: (tenantId: string, roleName: string) =>
    apiFetch<TenantRolesResponse>(
      `/tenants/${tenantId}/roles/${encodeURIComponent(roleName)}`,
      { method: "DELETE" }
    ),

  listMembers: (tenantId: string) =>
    apiFetch<MemberItem[]>(`/tenants/${tenantId}/members`),

  createMember: (
    tenantId: string,
    payload: {
      full_name: string;
      email: string;
      temporary_password?: string;
      roles: string[];
      is_tenant_admin: boolean;
    }
  ) =>
    apiFetch<MemberItem>(`/tenants/${tenantId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateMember: (
    tenantId: string,
    userId: string,
    payload: {
      roles?: string[];
      is_tenant_admin?: boolean;
      status?: "active" | "suspended";
    }
  ) =>
    apiFetch<MemberItem>(`/tenants/${tenantId}/members/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  removeMember: (tenantId: string, userId: string) =>
    apiFetch<{ status: string }>(`/tenants/${tenantId}/members/${userId}`, {
      method: "DELETE",
    }),

  listInvites: (tenantId: string) =>
    apiFetch<InviteItem[]>(`/tenants/${tenantId}/invites`),

  createInvite: (
    tenantId: string,
    payload: {
      email: string;
      roles: string[];
      is_tenant_admin: boolean;
      expires_in_days?: number;
    }
  ) =>
    apiFetch<InviteCreateResponse>(`/tenants/${tenantId}/invites`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  revokeInvite: (tenantId: string, inviteId: string) =>
    apiFetch<{ status: string }>(`/tenants/${tenantId}/invites/${inviteId}`, {
      method: "DELETE",
    }),

  listAuditLogs: (
    tenantId: string,
    params?: { action?: string; outcome?: string; limit?: number; offset?: number }
  ) => {
    const qs = new URLSearchParams();
    if (params?.action) qs.set("action", params.action);
    if (params?.outcome) qs.set("outcome", params.outcome);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<AuditLogListResponse>(`/tenants/${tenantId}/audit-logs${suffix}`);
  },

  listConversations: () => apiFetch<ConversationItem[]>("/conversations"),

  getConversation: (id: string) =>
    apiFetch<ConversationDetailResponse>(`/conversations/${id}`),

  listDocuments: (params?: { status?: string; limit?: number; offset?: number }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<DocumentListResponse>(`/documents${suffix}`);
  },

  uploadDocument: (
    file: File,
    options: {
      title?: string;
      permissions?: PermissionGrant[];
      overwrite?: boolean;
      idempotencyKey: string;
    }
  ) => {
    const form = new FormData();
    form.append("file", file);
    if (options.title) form.append("title", options.title);
    if (options.permissions) {
      form.append("permissions_json", JSON.stringify(options.permissions));
    }
    if (options.overwrite) form.append("overwrite", "true");
    return apiFetch<{ doc_id: string; job_id: string; status: string }>(
      "/documents/upload",
      {
        method: "POST",
        headers: { "Idempotency-Key": options.idempotencyKey },
        body: form,
      }
    );
  },

  getDocumentPage: (docId: string, page: number) =>
    apiFetch<DocumentPageResponse>(`/documents/${docId}/page/${page}`),

  updatePermissions: (docId: string, permissions: PermissionGrant[]) =>
    apiFetch<{ status: string }>(`/documents/${docId}/permissions`, {
      method: "PATCH",
      body: JSON.stringify({ permissions }),
    }),

  reindexDocument: (docId: string) =>
    apiFetch<{ doc_id: string; job_id: string; status: string }>(
      `/documents/${docId}/reindex`,
      { method: "POST" }
    ),

  deleteDocument: (docId: string) =>
    apiFetch<{ status: string }>(`/documents/${docId}`, { method: "DELETE" }),

  listJobs: () => apiFetch<JobListResponse>("/jobs"),

  retryJob: (jobId: string) =>
    apiFetch<JobItem>(`/jobs/${jobId}/retry`, { method: "POST" }),

  listEvals: () => apiFetch<EvalRunItem[]>("/evals"),

  getEvalRun: (runId: string) => apiFetch<EvalRunItem>(`/evals/${runId}`),

  getEvalCases: (runId: string, category?: string) => {
    const suffix = category ? `?category=${encodeURIComponent(category)}` : "";
    return apiFetch<EvalCaseItem[]>(`/evals/${runId}/cases${suffix}`);
  },

  triggerEvalRun: (payload: {
    dataset: string;
    pipeline_mode: string;
    split: string;
  }) =>
    apiFetch<{ run_id: string; job_id: string | null; status: string }>(
      "/evals/run",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
};
