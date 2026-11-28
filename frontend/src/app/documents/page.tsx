"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  RefreshCw,
  Shield,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { AuthGate } from "@/components/AuthGate";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import type { DocumentListItem, PermissionGrant } from "@/lib/types";

function StatusBadge({ status }: { status: string }) {
  if (status === "indexed") {
    return (
      <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--status-verified)]">
        <CheckCircle2 className="w-3.5 h-3.5" />
        <span>Indexed</span>
      </span>
    );
  }
  if (status === "failed") {
    return (
      <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--status-error)]">
        <AlertCircle className="w-3.5 h-3.5" />
        <span>Failed</span>
      </span>
    );
  }
  if (status === "deleting") {
    return (
      <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--status-warning)]">
        <Trash2 className="w-3.5 h-3.5" />
        <span>Deleting</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent-interactive)]">
      <Loader2 className="w-3.5 h-3.5 animate-spin" />
      <span className="capitalize">{status}</span>
    </span>
  );
}

function DocumentsWorkspace() {
  const { activeTenant } = useAuth();
  const [docs, setDocs] = useState<DocumentListItem[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Dynamic tenant roles
  const [availableRoles, setAvailableRoles] = useState<string[]>([
    "public",
    "hr",
    "finance",
    "engineering",
  ]);

  // Upload modal state
  const [showUpload, setShowUpload] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadRoles, setUploadRoles] = useState("public");
  const [duplicateConflict, setDuplicateConflict] = useState(false);
  const [uploading, setUploading] = useState(false);

  // Permission modal state
  const [permDoc, setPermDoc] = useState<DocumentListItem | null>(null);
  const [permRolesInput, setPermRolesInput] = useState("");

  // Delete confirmation modal state
  const [deleteDocTarget, setDeleteDocTarget] = useState<DocumentListItem | null>(null);

  const loadRoles = useCallback(async () => {
    if (!activeTenant?.tenant_id) return;
    try {
      const res = await api.listTenantRoles(activeTenant.tenant_id);
      setAvailableRoles(res.available_roles);
    } catch {
      // Keep default fallback if roles fetch fails
    }
  }, [activeTenant?.tenant_id]);

  const loadDocs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listDocuments({
        status: statusFilter || undefined,
        limit: 100,
      });
      setDocs(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load documents");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void loadDocs();
    void loadRoles();
  }, [activeTenant?.tenant_id, loadDocs, loadRoles]);

  const parseRoleList = (csv: string): string[] =>
    csv
      .split(",")
      .map((r) => r.trim())
      .filter(Boolean);

  const toggleCsvRole = (csv: string, role: string): string => {
    const list = parseRoleList(csv);
    if (list.includes(role)) {
      const next = list.filter((r) => r !== role);
      return next.join(", ");
    }
    return [...list, role].join(", ");
  };

  const roleChoices = Array.from(new Set([...availableRoles, "admin"]));

  const filtered = docs.filter((d) => {
    const matchesSearch =
      !search.trim() || d.title.toLowerCase().includes(search.toLowerCase());
    const matchesRole =
      !roleFilter || d.access_scope.some((s) => s.includes(roleFilter));
    return matchesSearch && matchesRole;
  });

  const handleUpload = async (overwrite = false) => {
    if (!uploadFile) return;
    setUploading(true);
    setError(null);
    const grants: PermissionGrant[] = uploadRoles
      .split(",")
      .map((r) => r.trim())
      .filter(Boolean)
      .map((r) => ({ subject_type: "role", subject_id: r, permission: "read" }));

    try {
      await api.uploadDocument(uploadFile, {
        title: uploadFile.name,
        permissions: grants,
        overwrite,
        idempotencyKey: `ui-${uploadFile.name}-${Date.now()}`,
      });
      setShowUpload(false);
      setUploadFile(null);
      setDuplicateConflict(false);
      await loadDocs();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setDuplicateConflict(true);
      } else {
        setError(err instanceof Error ? err.message : "Upload failed");
      }
    } finally {
      setUploading(false);
    }
  };

  const handleSavePermissions = async () => {
    if (!permDoc) return;
    const grants: PermissionGrant[] = permRolesInput
      .split(",")
      .map((r) => r.trim())
      .filter(Boolean)
      .map((r) => ({ subject_type: "role", subject_id: r, permission: "read" }));
    await api.updatePermissions(permDoc.id, grants);
    setPermDoc(null);
    await loadDocs();
  };

  const handleReindex = async (docId: string) => {
    await api.reindexDocument(docId);
    await loadDocs();
  };

  const handleConfirmDelete = async () => {
    if (!deleteDocTarget) return;
    await api.deleteDocument(deleteDocTarget.id);
    setDeleteDocTarget(null);
    await loadDocs();
  };

  return (
    <AppShell>
      <div className="flex-1 flex flex-col min-w-0 overflow-y-auto p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-lg font-semibold">Documents & ACLs</h1>
            <p className="text-xs text-[var(--text-muted)]">
              Authoritative access scopes for {activeTenant?.tenant_name}.
            </p>
          </div>
          {activeTenant?.is_admin && (
            <button
              type="button"
              onClick={() => {
                setShowUpload(true);
                setDuplicateConflict(false);
              }}
              className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent-interactive)] px-3.5 py-2 text-xs font-medium text-white hover:opacity-90"
            >
              <Upload className="w-3.5 h-3.5" />
              <span>Upload Document</span>
            </button>
          )}
        </div>

        {/* Filter Bar */}
        <div className="flex flex-wrap gap-3">
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by title…"
            className="flex-1 min-w-[200px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-sm"
          />
          <select
            aria-label="Status filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs"
          >
            <option value="">All Statuses</option>
            <option value="indexed">Indexed</option>
            <option value="queued">Queued</option>
            <option value="parsing">Parsing</option>
            <option value="failed">Failed</option>
            <option value="deleting">Deleting</option>
          </select>
          <select
            aria-label="Role scope filter"
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs"
          >
            <option value="">All Scopes</option>
            {roleChoices.map((role) => (
              <option key={role} value={role}>
                role:{role}
              </option>
            ))}
          </select>
        </div>

        {error && (
          <div className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 p-3 text-xs text-[var(--status-error)]">
            {error}
          </div>
        )}

        {loading ? (
          <div className="text-xs text-[var(--text-muted)]">Loading documents…</div>
        ) : filtered.length === 0 ? (
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-xs text-[var(--text-muted)]">
            No authorized documents match your filter.
          </div>
        ) : (
          <>
            {/* Desktop Table */}
            <div className="hidden md:block rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                  <tr>
                    <th className="px-4 py-3 font-medium">Title & Version</th>
                    <th className="px-4 py-3 font-medium">Pages</th>
                    <th className="px-4 py-3 font-medium">Chunks</th>
                    <th className="px-4 py-3 font-medium">Access Scope</th>
                    <th className="px-4 py-3 font-medium">Lifecycle</th>
                    <th className="px-4 py-3 font-medium">Updated</th>
                    {activeTenant?.is_admin && (
                      <th className="px-4 py-3 font-medium text-right">Actions</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {filtered.map((doc) => (
                    <tr key={doc.id}>
                      <td className="px-4 py-3">
                        <div className="font-medium text-sm">{doc.title}</div>
                        <div className="font-mono-anchor text-[11px] text-[var(--text-muted)]">
                          v{doc.active_version} • {doc.mime_type}
                        </div>
                        {doc.error_code && (
                          <div className="mt-1 text-[11px] font-mono-anchor text-[var(--status-error)]">
                            {doc.error_code}: {doc.error_message}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 font-mono-anchor">
                        {doc.total_pages ?? "—"}
                      </td>
                      <td className="px-4 py-3 font-mono-anchor">
                        {doc.chunk_count ?? "—"}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {doc.access_scope.map((s) => (
                            <span
                              key={s}
                              className="px-1.5 py-0.5 rounded border border-[var(--border-subtle)] font-mono-anchor text-[11px]"
                            >
                              {s}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={doc.status} />
                      </td>
                      <td className="px-4 py-3 text-[var(--text-muted)] font-mono-anchor">
                        {new Date(doc.updated_at).toLocaleDateString()}
                      </td>
                      {activeTenant?.is_admin && (
                        <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => {
                              setPermDoc(doc);
                              setPermRolesInput(
                                doc.access_scope
                                  .map((s) => s.replace(/^role:/, ""))
                                  .join(", ")
                              );
                            }}
                            className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-2 py-1 hover:border-[var(--accent-interactive)]"
                          >
                            <Shield className="w-3 h-3" />
                            <span>Permissions</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleReindex(doc.id)}
                            className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-2 py-1 hover:border-[var(--accent-interactive)]"
                          >
                            <RefreshCw className="w-3 h-3" />
                            <span>{doc.status === "failed" ? "Retry" : "Reindex"}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteDocTarget(doc)}
                            className="inline-flex items-center gap-1 rounded border border-[var(--status-error)]/40 text-[var(--status-error)] px-2 py-1"
                          >
                            <Trash2 className="w-3 h-3" />
                            <span>Delete</span>
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile Stacked Cards */}
            <div className="grid grid-cols-1 gap-3 md:hidden">
              {filtered.map((doc) => (
                <div
                  key={doc.id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="font-medium text-sm">{doc.title}</div>
                    <StatusBadge status={doc.status} />
                  </div>
                  <div className="text-xs font-mono-anchor text-[var(--text-muted)]">
                    v{doc.active_version} • {doc.total_pages ?? 0} pages • {doc.chunk_count ?? 0} chunks
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {doc.access_scope.map((s) => (
                      <span
                        key={s}
                        className="px-1.5 py-0.5 rounded border border-[var(--border-subtle)] font-mono-anchor text-[11px]"
                      >
                        {s}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}

        {/* Upload Modal */}
        {showUpload && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
            <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">Upload Document</h2>
                <button type="button" onClick={() => setShowUpload(false)}>
                  <X className="w-4 h-4" />
                </button>
              </div>
              <div className="rounded-lg border border-dashed border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4 text-center space-y-2">
                <p className="text-xs text-[var(--text-muted)]">
                  PDF, Markdown • Max 25 MB • Max 200 pages • English baseline
                </p>
                <input
                  type="file"
                  accept=".pdf,.md,.markdown"
                  onChange={(e) => {
                    setUploadFile(e.target.files?.[0] || null);
                    setDuplicateConflict(false);
                  }}
                  className="text-xs"
                />
              </div>
              <div className="space-y-2">
                <label className="text-xs text-[var(--text-muted)]">
                  Required Roles (click chips or comma-separated)
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {roleChoices.map((role) => {
                    const selected = parseRoleList(uploadRoles).includes(role);
                    return (
                      <button
                        key={role}
                        type="button"
                        onClick={() => setUploadRoles((prev) => toggleCsvRole(prev, role))}
                        className={`px-2 py-1 rounded text-xs font-mono-anchor border transition-colors ${
                          selected
                            ? "border-[var(--accent-interactive)] bg-[var(--accent-interactive)]/15 text-[var(--text-primary)]"
                            : "border-[var(--border-subtle)] text-[var(--text-muted)]"
                        }`}
                      >
                        {role}
                      </button>
                    );
                  })}
                </div>
                <input
                  type="text"
                  value={uploadRoles}
                  onChange={(e) => setUploadRoles(e.target.value)}
                  className="w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-xs font-mono-anchor"
                />
              </div>

              {duplicateConflict && (
                <div className="rounded border border-[var(--status-warning)]/50 bg-[var(--status-warning)]/10 p-3 text-xs space-y-2">
                  <p>
                    Duplicate content hash detected for this tenant. Create a new version?
                  </p>
                  <button
                    type="button"
                    onClick={() => void handleUpload(true)}
                    className="rounded bg-[var(--status-warning)] px-3 py-1 text-black font-medium"
                  >
                    Create New Version
                  </button>
                </div>
              )}

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowUpload(false)}
                  className="rounded border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={!uploadFile || uploading}
                  onClick={() => void handleUpload(false)}
                  className="rounded bg-[var(--accent-interactive)] px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40"
                >
                  {uploading ? "Uploading…" : "Upload"}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Permission Editor Modal */}
        {permDoc && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
            <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
              <h2 className="text-sm font-semibold">Edit Permissions — {permDoc.title}</h2>
              <p className="text-xs text-[var(--status-warning)]">
                Permission changes apply immediately to all queries and historical citations.
              </p>
              <div className="flex flex-wrap gap-1.5">
                {roleChoices.map((role) => {
                  const selected = parseRoleList(permRolesInput).includes(role);
                  return (
                    <button
                      key={role}
                      type="button"
                      onClick={() =>
                        setPermRolesInput((prev) => toggleCsvRole(prev, role))
                      }
                      className={`px-2 py-1 rounded text-xs font-mono-anchor border transition-colors ${
                        selected
                          ? "border-[var(--accent-interactive)] bg-[var(--accent-interactive)]/15 text-[var(--text-primary)]"
                          : "border-[var(--border-subtle)] text-[var(--text-muted)]"
                      }`}
                    >
                      {role}
                    </button>
                  );
                })}
              </div>
              <input
                type="text"
                value={permRolesInput}
                onChange={(e) => setPermRolesInput(e.target.value)}
                placeholder="public, hr, finance"
                className="w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs font-mono-anchor"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setPermDoc(null)}
                  className="rounded border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleSavePermissions()}
                  className="rounded bg-[var(--accent-interactive)] px-3 py-1.5 text-xs font-medium text-white"
                >
                  Save Permissions
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Delete Confirmation Modal */}
        {deleteDocTarget && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
            <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
              <h2 className="text-sm font-semibold text-[var(--status-error)]">
                Delete {deleteDocTarget.title}?
              </h2>
              <p className="text-xs text-[var(--text-muted)]">
                This immediately blocks all search queries and citation previews in PostgreSQL and schedules asynchronous vector and object-storage cleanup.
              </p>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setDeleteDocTarget(null)}
                  className="rounded border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleConfirmDelete()}
                  className="rounded bg-[var(--status-error)] px-3 py-1.5 text-xs font-medium text-white"
                >
                  Confirm Delete
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}

export default function DocumentsPage() {
  return (
    <AuthGate>
      <DocumentsWorkspace />
    </AuthGate>
  );
}
