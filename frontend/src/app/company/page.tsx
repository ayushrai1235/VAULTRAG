"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Building2,
  Check,
  CheckCircle2,
  Copy,
  KeyRound,
  MailPlus,
  Plus,
  RefreshCw,
  ScrollText,
  Settings,
  Shield,
  ShieldAlert,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { AuthGate } from "@/components/AuthGate";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import type {
  AuditLogItem,
  InviteCreateResponse,
  InviteItem,
  MemberItem,
  TenantDetailResponse,
} from "@/lib/types";

type CompanyTab = "members" | "roles" | "settings" | "audit";

function toggleRoleInList(current: string[], role: string): string[] {
  if (current.includes(role)) {
    const next = current.filter((r) => r !== role);
    return next.length > 0 ? next : ["public"];
  }
  return [...current, role];
}

function CompanyWorkspace() {
  const { activeTenant, refreshMemberships } = useAuth();
  const tenantId = activeTenant?.tenant_id ?? "";

  const [tab, setTab] = useState<CompanyTab>("members");
  const [detail, setDetail] = useState<TenantDetailResponse | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [invites, setInvites] = useState<InviteItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [auditTotal, setAuditTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Members filters & modals
  const [memberSearch, setMemberSearch] = useState("");
  const [showAddUser, setShowAddUser] = useState(false);
  const [addFullName, setAddFullName] = useState("");
  const [addEmail, setAddEmail] = useState("");
  const [addTempPass, setAddTempPass] = useState("");
  const [addRoles, setAddRoles] = useState<string[]>(["public"]);
  const [addIsAdmin, setAddIsAdmin] = useState(false);
  const [savingAdd, setSavingAdd] = useState(false);

  const [showInviteModal, setShowInviteModal] = useState(false);
  const [invEmail, setInvEmail] = useState("");
  const [invRoles, setInvRoles] = useState<string[]>(["public"]);
  const [invIsAdmin, setInvIsAdmin] = useState(false);
  const [invDays, setInvDays] = useState(7);
  const [createdInvite, setCreatedInvite] = useState<InviteCreateResponse | null>(null);
  const [copiedInvite, setCopiedInvite] = useState(false);
  const [savingInvite, setSavingInvite] = useState(false);

  // Edit member modal
  const [editMember, setEditMember] = useState<MemberItem | null>(null);
  const [editRoles, setEditRoles] = useState<string[]>([]);
  const [editIsAdmin, setEditIsAdmin] = useState(false);
  const [editStatus, setEditStatus] = useState<"active" | "suspended">("active");
  const [savingEdit, setSavingEdit] = useState(false);

  // Roles tab
  const [newRoleName, setNewRoleName] = useState("");
  const [savingRole, setSavingRole] = useState(false);

  // Settings tab
  const [companyNameInput, setCompanyNameInput] = useState("");
  const [savingCompany, setSavingCompany] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);

  // Audit Log tab
  const [auditAction, setAuditAction] = useState("");
  const [auditOutcome, setAuditOutcome] = useState("");
  const [auditOffset, setAuditOffset] = useState(0);
  const auditLimit = 25;

  const loadWorkspaceData = useCallback(async () => {
    if (!tenantId || !activeTenant?.is_admin) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [tDetail, tRoles, tMembers, tInvites] = await Promise.all([
        api.getTenantDetail(tenantId),
        api.listTenantRoles(tenantId),
        api.listMembers(tenantId),
        api.listInvites(tenantId),
      ]);
      setDetail(tDetail);
      setCompanyNameInput(tDetail.name);
      setRoles(tRoles.available_roles);
      setMembers(tMembers);
      setInvites(tInvites);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load company workspace");
    } finally {
      setLoading(false);
    }
  }, [tenantId, activeTenant?.is_admin]);

  const loadAuditLogs = useCallback(async () => {
    if (!tenantId || !activeTenant?.is_admin) return;
    try {
      const res = await api.listAuditLogs(tenantId, {
        action: auditAction.trim() || undefined,
        outcome: auditOutcome || undefined,
        limit: auditLimit,
        offset: auditOffset,
      });
      setAuditLogs(res.items);
      setAuditTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load audit logs");
    }
  }, [tenantId, activeTenant?.is_admin, auditAction, auditOutcome, auditOffset]);

  useEffect(() => {
    void loadWorkspaceData();
  }, [loadWorkspaceData]);

  useEffect(() => {
    if (tab === "audit") {
      void loadAuditLogs();
    }
  }, [tab, loadAuditLogs]);

  const selectableRoles = useMemo(() => {
    const merged = new Set(["public", ...roles, "admin"]);
    return Array.from(merged);
  }, [roles]);

  const filteredMembers = useMemo(() => {
    const q = memberSearch.trim().toLowerCase();
    if (!q) return members;
    return members.filter(
      (m) =>
        m.email.toLowerCase().includes(q) ||
        (m.full_name ?? "").toLowerCase().includes(q)
    );
  }, [members, memberSearch]);

  const showSuccessNotice = (msg: string) => {
    setNotice(msg);
    setError(null);
  };

  const handleAddUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId) return;
    setError(null);
    setSavingAdd(true);
    try {
      await api.createMember(tenantId, {
        full_name: addFullName.trim(),
        email: addEmail.trim(),
        temporary_password: addTempPass || undefined,
        roles: addRoles,
        is_tenant_admin: addIsAdmin,
      });
      setShowAddUser(false);
      setAddFullName("");
      setAddEmail("");
      setAddTempPass("");
      setAddRoles(["public"]);
      setAddIsAdmin(false);
      showSuccessNotice("User provisioned successfully.");
      await loadWorkspaceData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create member");
    } finally {
      setSavingAdd(false);
    }
  };

  const handleCreateInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId) return;
    setError(null);
    setSavingInvite(true);
    setCopiedInvite(false);
    try {
      const res = await api.createInvite(tenantId, {
        email: invEmail.trim(),
        roles: invRoles,
        is_tenant_admin: invIsAdmin,
        expires_in_days: invDays,
      });
      setCreatedInvite(res);
      setInvEmail("");
      setInvRoles(["public"]);
      setInvIsAdmin(false);
      await loadWorkspaceData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create invite");
    } finally {
      setSavingInvite(false);
    }
  };

  const getFullInviteUrl = (invitePath: string) => {
    if (typeof window === "undefined") return invitePath;
    return `${window.location.origin}${invitePath}`;
  };

  const handleCopyInviteUrl = async (invitePath: string) => {
    const url = getFullInviteUrl(invitePath);
    try {
      await navigator.clipboard.writeText(url);
      setCopiedInvite(true);
    } catch {
      setCopiedInvite(false);
    }
  };

  const handleRevokeInvite = async (inviteId: string) => {
    if (!tenantId) return;
    setError(null);
    try {
      await api.revokeInvite(tenantId, inviteId);
      showSuccessNotice("Invite revoked.");
      await loadWorkspaceData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke invite");
    }
  };

  const openEditMember = (m: MemberItem) => {
    setEditMember(m);
    setEditRoles(m.roles.length > 0 ? [...m.roles] : ["public"]);
    setEditIsAdmin(m.is_tenant_admin);
    setEditStatus(m.status === "suspended" ? "suspended" : "active");
    setError(null);
  };

  const handleSaveEditMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId || !editMember) return;
    setError(null);
    setSavingEdit(true);
    try {
      await api.updateMember(tenantId, editMember.user_id, {
        roles: editRoles,
        is_tenant_admin: editIsAdmin,
        status: editStatus,
      });
      setEditMember(null);
      showSuccessNotice("Member permissions updated immediately.");
      await loadWorkspaceData();
      await refreshMemberships();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update member");
    } finally {
      setSavingEdit(false);
    }
  };

  const handleQuickSuspendToggle = async (m: MemberItem) => {
    if (!tenantId) return;
    setError(null);
    const nextStatus = m.status === "active" ? "suspended" : "active";
    try {
      await api.updateMember(tenantId, m.user_id, { status: nextStatus });
      showSuccessNotice(
        `Member ${m.email} is now ${nextStatus}. Changes are active immediately.`
      );
      await loadWorkspaceData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update status");
    }
  };

  const handleRemoveMember = async (m: MemberItem) => {
    if (!tenantId) return;
    setError(null);
    try {
      await api.removeMember(tenantId, m.user_id);
      showSuccessNotice(`Removed ${m.email} from ${activeTenant?.tenant_name}.`);
      await loadWorkspaceData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove member");
    }
  };

  const handleAddRole = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId || !newRoleName.trim()) return;
    setError(null);
    setSavingRole(true);
    try {
      const res = await api.addTenantRole(tenantId, newRoleName.trim());
      setRoles(res.available_roles);
      setNewRoleName("");
      showSuccessNotice("Custom role added.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add role");
    } finally {
      setSavingRole(false);
    }
  };

  const handleDeleteRole = async (roleName: string) => {
    if (!tenantId) return;
    setError(null);
    try {
      const res = await api.deleteTenantRole(tenantId, roleName);
      setRoles(res.available_roles);
      showSuccessNotice(`Role '${roleName}' deleted and stripped from memberships/ACLs.`);
      await loadWorkspaceData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete role");
    }
  };

  const handleUpdateCompany = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId || !companyNameInput.trim()) return;
    setError(null);
    setSavingCompany(true);
    try {
      const updated = await api.updateTenant(tenantId, {
        name: companyNameInput.trim(),
      });
      setDetail(updated);
      await refreshMemberships();
      showSuccessNotice("Company name updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update company");
    } finally {
      setSavingCompany(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("New passwords do not match.");
      return;
    }
    setSavingPassword(true);
    try {
      await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      showSuccessNotice("Password updated successfully.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to change password");
    } finally {
      setSavingPassword(false);
    }
  };

  if (!activeTenant?.is_admin) {
    return (
      <AppShell>
        <div className="flex-1 flex items-center justify-center p-6">
          <div className="max-w-md rounded-xl border border-[var(--status-error)]/40 bg-[var(--bg-surface)] p-6 space-y-2 text-center">
            <ShieldAlert className="w-8 h-8 text-[var(--status-error)] mx-auto" />
            <h1 className="text-base font-semibold">Tenant Admin Access Required</h1>
            <p className="text-xs text-[var(--text-muted)]">
              Only active tenant administrators for {activeTenant?.tenant_name} can manage company members, roles, and security audit logs.
            </p>
          </div>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell>
      <div className="flex-1 flex flex-col min-w-0 overflow-y-auto p-6 space-y-5">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-lg font-semibold flex items-center gap-2">
              <Building2 className="w-5 h-5 text-[var(--status-verified)]" />
              <span>{detail?.name ?? activeTenant.tenant_name} — Company Workspace</span>
            </h1>
            <p className="text-xs text-[var(--text-muted)]">
              Manage team members, RBAC roles, workspace settings, and tenant security audit logs.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-mono-anchor px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)]">
              slug: {detail?.slug ?? activeTenant.tenant_slug}
            </span>
          </div>
        </div>

        {/* Tab Bar */}
        <div className="flex flex-wrap gap-1 border-b border-[var(--border-subtle)] pb-2">
          {(
            [
              { id: "members", label: "Members", icon: Users },
              { id: "roles", label: "Roles", icon: Shield },
              { id: "settings", label: "Settings", icon: Settings },
              { id: "audit", label: "Audit Log", icon: ScrollText },
            ] as const
          ).map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setTab(item.id);
                  setError(null);
                  setNotice(null);
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "bg-[var(--accent-interactive)]/15 text-[var(--text-primary)] border border-[var(--accent-interactive)]/40"
                    : "text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)]"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 px-3 py-2 text-xs text-[var(--status-error)]"
          >
            {error}
          </div>
        )}

        {notice && (
          <div className="flex items-center justify-between rounded-lg border border-[var(--status-verified)]/40 bg-[var(--status-verified)]/10 px-3 py-2 text-xs text-[var(--status-verified)]">
            <span className="flex items-center gap-1.5">
              <CheckCircle2 className="w-3.5 h-3.5" />
              {notice}
            </span>
            <button type="button" onClick={() => setNotice(null)}>
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {loading ? (
          <div className="text-xs text-[var(--text-muted)]">Loading workspace…</div>
        ) : (
          <>
            {/* MEMBERS TAB */}
            {tab === "members" && (
              <div className="space-y-5">
                <div className="flex items-start gap-2.5 rounded-lg border border-[var(--status-warning)]/40 bg-[var(--status-warning)]/10 px-3.5 py-2.5 text-xs text-[var(--status-warning)]">
                  <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>
                    Immediate-Effect Security Enforcement: role changes, admin grants, and account suspensions apply instantaneously on the user&apos;s next query, document list, or citation page view.
                  </span>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <input
                    type="search"
                    value={memberSearch}
                    onChange={(e) => setMemberSearch(e.target.value)}
                    placeholder="Search members by name or email…"
                    className="flex-1 min-w-[220px] max-w-md rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                  />
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setShowInviteModal(true);
                        setCreatedInvite(null);
                        setError(null);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium hover:border-[var(--accent-interactive)]"
                    >
                      <MailPlus className="w-3.5 h-3.5" />
                      <span>Invite User</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setShowAddUser(true);
                        setError(null);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent-interactive)] px-3 py-1.5 text-xs font-medium text-white hover:opacity-90"
                    >
                      <UserPlus className="w-3.5 h-3.5" />
                      <span>Add User</span>
                    </button>
                  </div>
                </div>

                {/* Members Table */}
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                      <tr>
                        <th className="px-4 py-3 font-medium">Name / Email</th>
                        <th className="px-4 py-3 font-medium">Roles</th>
                        <th className="px-4 py-3 font-medium">Admin</th>
                        <th className="px-4 py-3 font-medium">Status</th>
                        <th className="px-4 py-3 font-medium text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {filteredMembers.map((m) => (
                        <tr key={m.user_id}>
                          <td className="px-4 py-3">
                            <div className="font-medium text-sm">
                              {m.full_name || "—"}
                            </div>
                            <div className="font-mono-anchor text-[11px] text-[var(--text-muted)]">
                              {m.email}
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <div className="flex flex-wrap gap-1">
                              {m.roles.map((r) => (
                                <span
                                  key={r}
                                  className="px-1.5 py-0.5 rounded border border-[var(--border-subtle)] font-mono-anchor text-[11px]"
                                >
                                  role:{r}
                                </span>
                              ))}
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            {m.is_tenant_admin ? (
                              <span className="font-mono-anchor text-[11px] px-1.5 py-0.5 rounded bg-[var(--status-verified)]/15 text-[var(--status-verified)]">
                                ADMIN
                              </span>
                            ) : (
                              <span className="text-[var(--text-muted)]">Member</span>
                            )}
                          </td>
                          <td className="px-4 py-3">
                            <span
                              className={`inline-flex items-center gap-1 font-mono-anchor text-[11px] ${
                                m.status === "active"
                                  ? "text-[var(--status-verified)]"
                                  : "text-[var(--status-error)]"
                              }`}
                            >
                              {m.status}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                            <button
                              type="button"
                              onClick={() => openEditMember(m)}
                              className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-2 py-1 hover:border-[var(--accent-interactive)]"
                            >
                              <Shield className="w-3 h-3" />
                              <span>Edit Roles</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleQuickSuspendToggle(m)}
                              className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-2 py-1 hover:border-[var(--status-warning)]"
                            >
                              <Ban className="w-3 h-3" />
                              <span>{m.status === "active" ? "Suspend" : "Activate"}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleRemoveMember(m)}
                              className="inline-flex items-center gap-1 rounded border border-[var(--status-error)]/40 text-[var(--status-error)] px-2 py-1"
                            >
                              <Trash2 className="w-3 h-3" />
                              <span>Remove</span>
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Pending & Recent Invites */}
                <div className="space-y-2.5">
                  <h2 className="text-sm font-semibold">Workspace Invites</h2>
                  {invites.length === 0 ? (
                    <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 text-xs text-[var(--text-muted)]">
                      No invitations sent yet.
                    </div>
                  ) : (
                    <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                          <tr>
                            <th className="px-4 py-2.5 font-medium">Invited Email</th>
                            <th className="px-4 py-2.5 font-medium">Assigned Roles</th>
                            <th className="px-4 py-2.5 font-medium">Status</th>
                            <th className="px-4 py-2.5 font-medium">Expires</th>
                            <th className="px-4 py-2.5 font-medium text-right">Actions</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--border-subtle)]">
                          {invites.map((inv) => (
                            <tr key={inv.id}>
                              <td className="px-4 py-2.5 font-mono-anchor">{inv.email}</td>
                              <td className="px-4 py-2.5">
                                <div className="flex flex-wrap gap-1">
                                  {inv.roles.map((r) => (
                                    <span
                                      key={r}
                                      className="px-1.5 py-0.5 rounded border border-[var(--border-subtle)] font-mono-anchor text-[11px]"
                                    >
                                      {r}
                                    </span>
                                  ))}
                                  {inv.is_tenant_admin && (
                                    <span className="px-1.5 py-0.5 rounded bg-[var(--status-verified)]/15 text-[var(--status-verified)] font-mono-anchor text-[11px]">
                                      admin
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="px-4 py-2.5 font-mono-anchor capitalize">
                                {inv.status}
                              </td>
                              <td className="px-4 py-2.5 font-mono-anchor text-[var(--text-muted)]">
                                {new Date(inv.expires_at).toLocaleDateString()}
                              </td>
                              <td className="px-4 py-2.5 text-right">
                                {inv.status === "pending" && (
                                  <button
                                    type="button"
                                    onClick={() => void handleRevokeInvite(inv.id)}
                                    className="inline-flex items-center gap-1 rounded border border-[var(--status-error)]/40 text-[var(--status-error)] px-2 py-1"
                                  >
                                    <X className="w-3 h-3" />
                                    <span>Revoke</span>
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* ROLES TAB */}
            {tab === "roles" && (
              <div className="space-y-5 max-w-2xl">
                <form
                  onSubmit={handleAddRole}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3"
                >
                  <h2 className="text-sm font-semibold">Add Custom Role</h2>
                  <p className="text-xs text-[var(--text-muted)]">
                    Roles are lowercase identifiers (2–32 chars, e.g.{" "}
                    <span className="font-mono-anchor">legal</span>,{" "}
                    <span className="font-mono-anchor">sec-ops</span>) synced immediately to Document ACLs and member assignments.
                  </p>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      required
                      value={newRoleName}
                      onChange={(e) => setNewRoleName(e.target.value)}
                      placeholder="e.g. legal"
                      className="flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-xs font-mono-anchor focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                    />
                    <button
                      type="submit"
                      disabled={savingRole}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent-interactive)] px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>{savingRole ? "Adding…" : "Add Role"}</span>
                    </button>
                  </div>
                </form>

                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] divide-y divide-[var(--border-subtle)]">
                  {/* System-protected admin role */}
                  <div className="flex items-center justify-between px-4 py-3">
                    <div className="flex items-center gap-2.5">
                      <span className="font-mono-anchor text-xs font-medium">admin</span>
                      <span className="text-[10px] font-mono-anchor px-1.5 py-0.5 rounded bg-[var(--status-verified)]/15 text-[var(--status-verified)]">
                        SYSTEM PROTECTED
                      </span>
                    </div>
                    <span className="text-[11px] text-[var(--text-muted)]">
                      Full tenant administration
                    </span>
                  </div>

                  {roles.map((role) => {
                    const isSystem = role === "public" || role === "admin";
                    return (
                      <div
                        key={role}
                        className="flex items-center justify-between px-4 py-3"
                      >
                        <div className="flex items-center gap-2.5">
                          <span className="font-mono-anchor text-xs font-medium">
                            {role}
                          </span>
                          {isSystem ? (
                            <span className="text-[10px] font-mono-anchor px-1.5 py-0.5 rounded bg-[var(--status-verified)]/15 text-[var(--status-verified)]">
                              SYSTEM PROTECTED
                            </span>
                          ) : (
                            <span className="text-[10px] font-mono-anchor px-1.5 py-0.5 rounded border border-[var(--border-subtle)] text-[var(--text-muted)]">
                              CUSTOM
                            </span>
                          )}
                        </div>
                        {isSystem ? (
                          <span className="text-[11px] text-[var(--text-muted)]">
                            Default workspace access
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => void handleDeleteRole(role)}
                            className="inline-flex items-center gap-1 rounded border border-[var(--status-error)]/40 text-[var(--status-error)] px-2.5 py-1 text-xs"
                          >
                            <Trash2 className="w-3 h-3" />
                            <span>Delete</span>
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* SETTINGS TAB */}
            {tab === "settings" && (
              <div className="space-y-5 max-w-2xl">
                {/* Live Counts */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                    <div className="text-xs text-[var(--text-muted)]">Active Members</div>
                    <div className="text-2xl font-semibold font-mono-anchor mt-1">
                      {detail?.member_count ?? 0}
                    </div>
                  </div>
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                    <div className="text-xs text-[var(--text-muted)]">Documents</div>
                    <div className="text-2xl font-semibold font-mono-anchor mt-1">
                      {detail?.document_count ?? 0}
                    </div>
                  </div>
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                    <div className="text-xs text-[var(--text-muted)]">Indexed Chunks</div>
                    <div className="text-2xl font-semibold font-mono-anchor mt-1">
                      {detail?.chunk_count ?? 0}
                    </div>
                  </div>
                </div>

                {/* Company Profile Card */}
                <form
                  onSubmit={handleUpdateCompany}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4"
                >
                  <h2 className="text-sm font-semibold">Company Profile</h2>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                    <div>
                      <span className="text-[var(--text-muted)]">Company Slug</span>
                      <div className="mt-1 font-mono-anchor rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2">
                        {detail?.slug}
                      </div>
                    </div>
                    <div>
                      <span className="text-[var(--text-muted)]">Isolation Tier</span>
                      <div className="mt-1 font-mono-anchor rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2">
                        {detail?.isolation_tier} (PostgreSQL FORCE RLS)
                      </div>
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-xs text-[var(--text-muted)]" htmlFor="co-name-edit">
                      Company Name
                    </label>
                    <input
                      id="co-name-edit"
                      type="text"
                      required
                      value={companyNameInput}
                      onChange={(e) => setCompanyNameInput(e.target.value)}
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={savingCompany}
                    className="rounded-lg bg-[var(--accent-interactive)] px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                  >
                    {savingCompany ? "Saving…" : "Save Company Name"}
                  </button>
                </form>

                {/* Change Password Card */}
                <form
                  onSubmit={handleChangePassword}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4"
                >
                  <h2 className="text-sm font-semibold flex items-center gap-2">
                    <KeyRound className="w-4 h-4 text-[var(--accent-interactive)]" />
                    <span>Change Your Password</span>
                  </h2>
                  <div className="space-y-3">
                    <div className="space-y-1">
                      <label className="text-xs text-[var(--text-muted)]" htmlFor="cp-current">
                        Current Password
                      </label>
                      <input
                        id="cp-current"
                        type="password"
                        required
                        value={currentPassword}
                        onChange={(e) => setCurrentPassword(e.target.value)}
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                      />
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div className="space-y-1">
                        <label className="text-xs text-[var(--text-muted)]" htmlFor="cp-new">
                          New Password (min. 8 chars)
                        </label>
                        <input
                          id="cp-new"
                          type="password"
                          required
                          minLength={8}
                          value={newPassword}
                          onChange={(e) => setNewPassword(e.target.value)}
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                        />
                      </div>
                      <div className="space-y-1">
                        <label className="text-xs text-[var(--text-muted)]" htmlFor="cp-confirm">
                          Confirm New Password
                        </label>
                        <input
                          id="cp-confirm"
                          type="password"
                          required
                          minLength={8}
                          value={confirmPassword}
                          onChange={(e) => setConfirmPassword(e.target.value)}
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                        />
                      </div>
                    </div>
                  </div>
                  <button
                    type="submit"
                    disabled={savingPassword}
                    className="rounded-lg bg-[var(--accent-interactive)] px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                  >
                    {savingPassword ? "Updating…" : "Update Password"}
                  </button>
                </form>
              </div>
            )}

            {/* AUDIT LOG TAB */}
            {tab === "audit" && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-3">
                  <input
                    type="search"
                    value={auditAction}
                    onChange={(e) => {
                      setAuditAction(e.target.value);
                      setAuditOffset(0);
                    }}
                    placeholder="Filter by action (e.g. member_created, query, authz_denied)…"
                    className="flex-1 min-w-[220px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-mono-anchor"
                  />
                  <select
                    aria-label="Outcome filter"
                    value={auditOutcome}
                    onChange={(e) => {
                      setAuditOutcome(e.target.value);
                      setAuditOffset(0);
                    }}
                    className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs"
                  >
                    <option value="">All Outcomes</option>
                    <option value="allow">allow</option>
                    <option value="deny">deny</option>
                    <option value="error">error</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => void loadAuditLogs()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    <span>Refresh</span>
                  </button>
                </div>

                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                      <tr>
                        <th className="px-4 py-3 font-medium">Timestamp</th>
                        <th className="px-4 py-3 font-medium">Actor</th>
                        <th className="px-4 py-3 font-medium">Action</th>
                        <th className="px-4 py-3 font-medium">Resource</th>
                        <th className="px-4 py-3 font-medium">Outcome</th>
                        <th className="px-4 py-3 font-medium">Trace ID</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)] font-mono-anchor">
                      {auditLogs.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="px-4 py-6 text-center text-[var(--text-muted)]">
                            No audit log events match the current filter.
                          </td>
                        </tr>
                      ) : (
                        auditLogs.map((log) => (
                          <tr key={log.id}>
                            <td className="px-4 py-2.5 whitespace-nowrap text-[var(--text-muted)]">
                              {new Date(log.created_at).toLocaleString()}
                            </td>
                            <td className="px-4 py-2.5">
                              {log.actor_email || log.actor_user_id.slice(0, 8)}
                            </td>
                            <td className="px-4 py-2.5">{log.action}</td>
                            <td className="px-4 py-2.5 text-[var(--text-muted)]">
                              {log.resource_type}
                              {log.resource_ids.length > 0
                                ? ` (${log.resource_ids[0].slice(0, 12)})`
                                : ""}
                            </td>
                            <td className="px-4 py-2.5">
                              <span
                                className={
                                  log.outcome === "allow"
                                    ? "text-[var(--status-verified)]"
                                    : log.outcome === "deny"
                                    ? "text-[var(--status-warning)]"
                                    : "text-[var(--status-error)]"
                                }
                              >
                                {log.outcome}
                              </span>
                            </td>
                            <td className="px-4 py-2.5 text-[var(--text-muted)]">
                              {log.trace_id ? log.trace_id.slice(0, 8) : "—"}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>

                {auditTotal > auditLimit && (
                  <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
                    <span>
                      Showing {auditOffset + 1}–{Math.min(auditOffset + auditLimit, auditTotal)} of{" "}
                      {auditTotal}
                    </span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={auditOffset === 0}
                        onClick={() => setAuditOffset((o) => Math.max(0, o - auditLimit))}
                        className="rounded border border-[var(--border-subtle)] px-2.5 py-1 disabled:opacity-40"
                      >
                        Prev
                      </button>
                      <button
                        type="button"
                        disabled={auditOffset + auditLimit >= auditTotal}
                        onClick={() => setAuditOffset((o) => o + auditLimit)}
                        className="rounded border border-[var(--border-subtle)] px-2.5 py-1 disabled:opacity-40"
                      >
                        Next
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        )}

        {/* ADD USER MODAL */}
        {showAddUser && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
            <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">Add User Directly</h2>
                <button type="button" onClick={() => setShowAddUser(false)}>
                  <X className="w-4 h-4" />
                </button>
              </div>
              <form onSubmit={handleAddUser} className="space-y-3.5">
                <div className="space-y-1">
                  <label className="text-xs text-[var(--text-muted)]" htmlFor="add-fn">
                    Full Name
                  </label>
                  <input
                    id="add-fn"
                    type="text"
                    required
                    value={addFullName}
                    onChange={(e) => setAddFullName(e.target.value)}
                    placeholder="Samira Chen"
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs text-[var(--text-muted)]" htmlFor="add-em">
                    Work Email
                  </label>
                  <input
                    id="add-em"
                    type="email"
                    required
                    value={addEmail}
                    onChange={(e) => setAddEmail(e.target.value)}
                    placeholder="samira@company.com"
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs text-[var(--text-muted)]" htmlFor="add-pw">
                    Temporary Password{" "}
                    <span className="opacity-70">(required for new accounts, min 8 chars)</span>
                  </label>
                  <input
                    id="add-pw"
                    type="password"
                    value={addTempPass}
                    onChange={(e) => setAddTempPass(e.target.value)}
                    placeholder="••••••••••••"
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm"
                  />
                </div>
                <div className="space-y-1.5">
                  <span className="text-xs text-[var(--text-muted)]">Assign Roles</span>
                  <div className="flex flex-wrap gap-1.5">
                    {selectableRoles.map((r) => {
                      const active = addRoles.includes(r);
                      return (
                        <button
                          key={r}
                          type="button"
                          onClick={() => setAddRoles((prev) => toggleRoleInList(prev, r))}
                          className={`px-2 py-1 rounded text-xs font-mono-anchor border transition-colors ${
                            active
                              ? "border-[var(--accent-interactive)] bg-[var(--accent-interactive)]/15 text-[var(--text-primary)]"
                              : "border-[var(--border-subtle)] text-[var(--text-muted)]"
                          }`}
                        >
                          {r}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <label className="flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    checked={addIsAdmin}
                    onChange={(e) => setAddIsAdmin(e.target.checked)}
                  />
                  <span>Grant Tenant Admin privileges</span>
                </label>
                <div className="flex justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setShowAddUser(false)}
                    className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={savingAdd}
                    className="rounded-lg bg-[var(--accent-interactive)] px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                  >
                    {savingAdd ? "Provisioning…" : "Create Member"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* INVITE USER MODAL */}
        {showInviteModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
            <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">Invite User by Link</h2>
                <button type="button" onClick={() => setShowInviteModal(false)}>
                  <X className="w-4 h-4" />
                </button>
              </div>

              {createdInvite ? (
                <div className="space-y-3">
                  <div className="rounded-lg border border-[var(--status-verified)]/40 bg-[var(--status-verified)]/10 p-3 text-xs text-[var(--status-verified)]">
                    One-time invite link created for{" "}
                    <span className="font-mono-anchor">{createdInvite.email}</span>. Copy it now — the raw token cannot be retrieved later.
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      readOnly
                      value={getFullInviteUrl(createdInvite.invite_path)}
                      className="flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs font-mono-anchor"
                    />
                    <button
                      type="button"
                      onClick={() => void handleCopyInviteUrl(createdInvite.invite_path)}
                      className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent-interactive)] px-3 py-2 text-xs font-medium text-white"
                    >
                      {copiedInvite ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                      <span>{copiedInvite ? "Copied" : "Copy"}</span>
                    </button>
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => setShowInviteModal(false)}
                      className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                    >
                      Done
                    </button>
                  </div>
                </div>
              ) : (
                <form onSubmit={handleCreateInvite} className="space-y-3.5">
                  <div className="space-y-1">
                    <label className="text-xs text-[var(--text-muted)]" htmlFor="inv-em">
                      Invitee Email
                    </label>
                    <input
                      id="inv-em"
                      type="email"
                      required
                      value={invEmail}
                      onChange={(e) => setInvEmail(e.target.value)}
                      placeholder="colleague@company.com"
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <span className="text-xs text-[var(--text-muted)]">Initial Roles</span>
                    <div className="flex flex-wrap gap-1.5">
                      {selectableRoles.map((r) => {
                        const active = invRoles.includes(r);
                        return (
                          <button
                            key={r}
                            type="button"
                            onClick={() => setInvRoles((prev) => toggleRoleInList(prev, r))}
                            className={`px-2 py-1 rounded text-xs font-mono-anchor border transition-colors ${
                              active
                                ? "border-[var(--accent-interactive)] bg-[var(--accent-interactive)]/15 text-[var(--text-primary)]"
                                : "border-[var(--border-subtle)] text-[var(--text-muted)]"
                            }`}
                          >
                            {r}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-4">
                    <label className="flex items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        checked={invIsAdmin}
                        onChange={(e) => setInvIsAdmin(e.target.checked)}
                      />
                      <span>Tenant Admin</span>
                    </label>
                    <div className="flex items-center gap-2 text-xs">
                      <span className="text-[var(--text-muted)]">Expires in</span>
                      <input
                        type="number"
                        min={1}
                        max={30}
                        value={invDays}
                        onChange={(e) => setInvDays(Number(e.target.value) || 7)}
                        className="w-16 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1 font-mono-anchor"
                      />
                      <span className="text-[var(--text-muted)]">days</span>
                    </div>
                  </div>
                  <div className="flex justify-end gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => setShowInviteModal(false)}
                      className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={savingInvite}
                      className="rounded-lg bg-[var(--accent-interactive)] px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                    >
                      {savingInvite ? "Generating…" : "Generate Invite Link"}
                    </button>
                  </div>
                </form>
              )}
            </div>
          </div>
        )}

        {/* EDIT MEMBER MODAL */}
        {editMember && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
            <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">
                  Edit Member — {editMember.email}
                </h2>
                <button type="button" onClick={() => setEditMember(null)}>
                  <X className="w-4 h-4" />
                </button>
              </div>
              <p className="text-xs text-[var(--status-warning)]">
                Changes take effect immediately on the next query, document list, or citation preview.
              </p>
              <form onSubmit={handleSaveEditMember} className="space-y-3.5">
                <div className="space-y-1.5">
                  <span className="text-xs text-[var(--text-muted)]">Assigned Roles</span>
                  <div className="flex flex-wrap gap-1.5">
                    {selectableRoles.map((r) => {
                      const active = editRoles.includes(r);
                      return (
                        <button
                          key={r}
                          type="button"
                          onClick={() => setEditRoles((prev) => toggleRoleInList(prev, r))}
                          className={`px-2 py-1 rounded text-xs font-mono-anchor border transition-colors ${
                            active
                              ? "border-[var(--accent-interactive)] bg-[var(--accent-interactive)]/15 text-[var(--text-primary)]"
                              : "border-[var(--border-subtle)] text-[var(--text-muted)]"
                          }`}
                        >
                          {r}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <label className="flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    checked={editIsAdmin}
                    onChange={(e) => setEditIsAdmin(e.target.checked)}
                  />
                  <span>Tenant Admin</span>
                </label>
                <div className="space-y-1">
                  <label className="text-xs text-[var(--text-muted)]" htmlFor="edit-status">
                    Membership Status
                  </label>
                  <select
                    id="edit-status"
                    value={editStatus}
                    onChange={(e) =>
                      setEditStatus(e.target.value === "suspended" ? "suspended" : "active")
                    }
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-xs"
                  >
                    <option value="active">active</option>
                    <option value="suspended">suspended</option>
                  </select>
                </div>
                <div className="flex justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setEditMember(null)}
                    className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={savingEdit}
                    className="rounded-lg bg-[var(--accent-interactive)] px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                  >
                    {savingEdit ? "Saving…" : "Save Changes"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}

export default function CompanyPage() {
  return (
    <AuthGate>
      <CompanyWorkspace />
    </AuthGate>
  );
}
