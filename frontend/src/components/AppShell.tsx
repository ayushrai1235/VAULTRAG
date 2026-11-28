"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BarChart3,
  Building2,
  FileText,
  LogOut,
  Menu,
  MessageSquare,
  Moon,
  Plus,
  ShieldCheck,
  Sun,
  X,
} from "lucide-react";
import { useAuth } from "@/lib/authContext";
import type { DemoPersona } from "@/lib/types";

const BASE_NAV_ITEMS = [
  { href: "/chat", label: "Chat", icon: MessageSquare, adminOnly: false },
  { href: "/documents", label: "Documents", icon: FileText, adminOnly: false },
  { href: "/evals", label: "Evaluations", icon: BarChart3, adminOnly: false },
  { href: "/jobs", label: "Jobs", icon: Activity, adminOnly: false },
  { href: "/company", label: "Company", icon: Building2, adminOnly: true },
];

const DEMO_OPTIONS: Array<{ id: DemoPersona; label: string }> = [
  { id: "acme_admin", label: "Acme Admin" },
  { id: "acme_hr_user", label: "Acme HR User" },
  { id: "acme_restricted_user", label: "Acme Restricted" },
  { id: "globex_admin", label: "Globex Admin" },
];

export function AppShell({
  children,
  sidebarExtra,
  rightPanel,
}: {
  children: React.ReactNode;
  sidebarExtra?: React.ReactNode;
  rightPanel?: React.ReactNode;
}) {
  const pathname = usePathname();
  const {
    activeTenant,
    memberships,
    demoMode,
    activePersona,
    demoSwitch,
    activateTenant,
    createTenant,
    logout,
  } = useAuth();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">("dark");

  // "+ New Company" modal state
  const [showNewCompany, setShowNewCompany] = useState(false);
  const [newCompanyName, setNewCompanyName] = useState("");
  const [newCompanySlug, setNewCompanySlug] = useState("");
  const [creatingCompany, setCreatingCompany] = useState(false);
  const [newCompanyError, setNewCompanyError] = useState<string | null>(null);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
  };

  const handleCreateCompany = async (e: React.FormEvent) => {
    e.preventDefault();
    setNewCompanyError(null);
    setCreatingCompany(true);
    try {
      await createTenant(newCompanyName.trim(), newCompanySlug.trim() || undefined);
      setShowNewCompany(false);
      setNewCompanyName("");
      setNewCompanySlug("");
    } catch (err) {
      setNewCompanyError(err instanceof Error ? err.message : "Failed to create company");
    } finally {
      setCreatingCompany(false);
    }
  };

  const navItems = BASE_NAV_ITEMS.filter(
    (item) => !item.adminOnly || Boolean(activeTenant?.is_admin)
  );

  const RailContent = (
    <div className="flex h-full flex-col justify-between p-3 space-y-4">
      <div className="space-y-4">
        <div className="flex items-center justify-between px-1">
          <div className="flex items-center gap-2 font-semibold text-sm">
            <ShieldCheck className="w-4 h-4 text-[var(--status-verified)]" />
            <span>VaultRAG</span>
          </div>
          <button
            type="button"
            onClick={toggleTheme}
            aria-label="Toggle color theme"
            className="p-1.5 rounded-md border border-[var(--border-subtle)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            {theme === "dark" ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
          </button>
        </div>

        {/* Identity & Scope Card */}
        {activeTenant && (
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2.5 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold truncate">
                {activeTenant.tenant_name}
              </span>
              {activeTenant.is_admin && (
                <span className="text-[10px] font-mono-anchor px-1.5 py-0.5 rounded bg-[var(--status-verified)]/15 text-[var(--status-verified)]">
                  ADMIN
                </span>
              )}
            </div>

            {memberships.length > 1 && (
              <select
                aria-label="Active tenant"
                value={activeTenant.tenant_id}
                onChange={(e) => void activateTenant(e.target.value)}
                className="w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-xs"
              >
                {memberships.map((m) => (
                  <option key={m.tenant_id} value={m.tenant_id}>
                    {m.tenant_name}
                  </option>
                ))}
              </select>
            )}

            <div className="flex flex-wrap gap-1">
              {activeTenant.roles.map((role) => (
                <span
                  key={role}
                  className="text-[10px] font-mono-anchor px-1.5 py-0.5 rounded border border-[var(--border-subtle)] text-[var(--text-muted)]"
                >
                  role:{role}
                </span>
              ))}
            </div>

            <button
              type="button"
              onClick={() => {
                setShowNewCompany(true);
                setNewCompanyError(null);
              }}
              className="w-full flex items-center justify-center gap-1 rounded border border-dashed border-[var(--border-subtle)] px-2 py-1 text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:border-[var(--accent-interactive)] transition-colors"
            >
              <Plus className="w-3 h-3" />
              <span>New Company</span>
            </button>
          </div>
        )}

        {/* Isolated Demo Switcher — ONLY rendered when APP_ENV=demo */}
        {demoMode && (
          <div className="rounded-lg border border-[var(--status-warning)]/40 bg-[var(--status-warning)]/10 p-2 space-y-1.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--status-warning)]">
              Demo Persona Switcher
            </div>
            <select
              aria-label="Demo Persona Switcher"
              value={activePersona ?? ""}
              onChange={(e) => {
                if (e.target.value) {
                  void demoSwitch(e.target.value as DemoPersona);
                }
              }}
              className="w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-xs"
            >
              <option value="" disabled>
                Switch persona…
              </option>
              {DEMO_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Primary Navigation */}
        <nav aria-label="Primary" className="space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = pathname?.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileNavOpen(false)}
                className={`flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors ${
                  active
                    ? "bg-[var(--accent-interactive)]/15 text-[var(--text-primary)] font-medium border border-[var(--accent-interactive)]/30"
                    : "text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-canvas)]"
                }`}
              >
                <Icon className="w-4 h-4" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        {sidebarExtra}
      </div>

      <button
        type="button"
        onClick={() => void logout()}
        className="flex items-center gap-2 rounded-md border border-[var(--border-subtle)] px-2.5 py-1.5 text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)]"
      >
        <LogOut className="w-3.5 h-3.5" />
        <span>Sign Out</span>
      </button>
    </div>
  );

  return (
    <div className="flex h-screen overflow-hidden bg-[var(--bg-canvas)]">
      {/* Desktop Left Rail (248px) */}
      <aside className="hidden lg:block w-[248px] shrink-0 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-y-auto">
        {RailContent}
      </aside>

      {/* Mobile Left Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/60"
            onClick={() => setMobileNavOpen(false)}
          />
          <aside className="relative z-10 w-[260px] bg-[var(--bg-surface)] border-r border-[var(--border-subtle)] h-full overflow-y-auto">
            <button
              type="button"
              aria-label="Close navigation"
              onClick={() => setMobileNavOpen(false)}
              className="absolute top-3 right-3 p-1 text-[var(--text-muted)]"
            >
              <X className="w-4 h-4" />
            </button>
            {RailContent}
          </aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <header className="flex lg:hidden items-center justify-between px-4 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          <button
            type="button"
            aria-label="Open navigation"
            onClick={() => setMobileNavOpen(true)}
            className="p-1.5 rounded border border-[var(--border-subtle)]"
          >
            <Menu className="w-4 h-4" />
          </button>
          <span className="text-sm font-semibold">VaultRAG</span>
          <span className="text-xs font-mono-anchor text-[var(--text-muted)]">
            {activeTenant?.tenant_slug}
          </span>
        </header>

        <main className="flex-1 flex min-h-0 overflow-hidden">{children}</main>
      </div>

      {rightPanel}

      {/* + New Company Modal */}
      {showNewCompany && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <Building2 className="w-4 h-4 text-[var(--accent-interactive)]" />
                <span>Create New Company Workspace</span>
              </h2>
              <button
                type="button"
                aria-label="Close modal"
                onClick={() => setShowNewCompany(false)}
                className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {newCompanyError && (
              <div className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 px-3 py-2 text-xs text-[var(--status-error)]">
                {newCompanyError}
              </div>
            )}

            <form onSubmit={handleCreateCompany} className="space-y-3.5">
              <div className="space-y-1">
                <label className="text-xs text-[var(--text-muted)]" htmlFor="new-co-name">
                  Company Name
                </label>
                <input
                  id="new-co-name"
                  type="text"
                  required
                  value={newCompanyName}
                  onChange={(e) => setNewCompanyName(e.target.value)}
                  placeholder="Stark R&D"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs text-[var(--text-muted)]" htmlFor="new-co-slug">
                  Company Slug <span className="opacity-70">(optional)</span>
                </label>
                <input
                  id="new-co-slug"
                  type="text"
                  value={newCompanySlug}
                  onChange={(e) => setNewCompanySlug(e.target.value)}
                  placeholder="stark-rd"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm font-mono-anchor focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                />
              </div>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setShowNewCompany(false)}
                  className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creatingCompany}
                  className="rounded-lg bg-[var(--accent-interactive)] px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                >
                  {creatingCompany ? "Creating…" : "Create Company"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
