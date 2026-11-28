"use client";

import React, { useState } from "react";
import {
  Building2,
  KeyRound,
  Lock,
  LogOut,
  ShieldCheck,
  UserCheck,
  UserPlus,
} from "lucide-react";
import { useAuth } from "@/lib/authContext";
import type { DemoPersona } from "@/lib/types";

const DEMO_PERSONAS: Array<{ id: DemoPersona; label: string; scope: string }> = [
  { id: "acme_admin", label: "Acme Tenant Admin", scope: "acme • roles: admin, hr, finance, public" },
  { id: "acme_hr_user", label: "Acme HR User", scope: "acme • roles: hr, public" },
  { id: "acme_restricted_user", label: "Acme Restricted User", scope: "acme • roles: public only" },
  { id: "globex_admin", label: "Globex Tenant Admin", scope: "globex • roles: admin, public" },
];

type AuthTab = "signin" | "company" | "signup";
type OnboardingTab = "create" | "invite";

function NoCompanyOnboarding() {
  const { userEmail, userFullName, createTenant, acceptInvite, logout } = useAuth();
  const [tab, setTab] = useState<OnboardingTab>("create");
  const [companyName, setCompanyName] = useState("");
  const [companySlug, setCompanySlug] = useState("");
  const [inviteToken, setInviteToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleCreateCompany = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await createTenant(companyName.trim(), companySlug.trim() || undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create company");
    } finally {
      setBusy(false);
    }
  };

  const handleJoinInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await acceptInvite({ token: inviteToken.trim() });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to accept invite");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-6 bg-[var(--bg-canvas)]">
      <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 space-y-5">
        <div className="flex items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-sm font-medium text-[var(--status-verified)]">
              <ShieldCheck className="w-4 h-4" />
              <span>VaultRAG Onboarding</span>
            </div>
            <h1 className="text-lg font-semibold tracking-tight">
              Set Up Your Workspace
            </h1>
            <p className="text-xs text-[var(--text-muted)]">
              Signed in as{" "}
              <span className="font-mono-anchor text-[var(--text-primary)]">
                {userFullName ? `${userFullName} (${userEmail})` : userEmail || "authenticated user"}
              </span>
              . You don&apos;t belong to a company yet.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void logout()}
            className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] px-2.5 py-1 text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span>Sign Out</span>
          </button>
        </div>

        <div className="grid grid-cols-2 gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-1 text-xs">
          <button
            type="button"
            onClick={() => {
              setTab("create");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition-colors ${
              tab === "create"
                ? "bg-[var(--bg-surface)] text-[var(--text-primary)] border border-[var(--border-subtle)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            <Building2 className="w-3.5 h-3.5" />
            <span>Create a Company</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("invite");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition-colors ${
              tab === "invite"
                ? "bg-[var(--bg-surface)] text-[var(--text-primary)] border border-[var(--border-subtle)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            <KeyRound className="w-3.5 h-3.5" />
            <span>Join with Invite</span>
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 px-3 py-2 text-xs text-[var(--status-error)]"
          >
            {error}
          </div>
        )}

        {tab === "create" ? (
          <form onSubmit={handleCreateCompany} className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="onboard-company">
                Company Name
              </label>
              <input
                id="onboard-company"
                type="text"
                required
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
                placeholder="Acme Security Inc."
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="onboard-slug">
                Company Slug <span className="opacity-70">(optional)</span>
              </label>
              <input
                id="onboard-slug"
                type="text"
                value={companySlug}
                onChange={(e) => setCompanySlug(e.target.value)}
                placeholder="acme-security"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm font-mono-anchor focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-[var(--accent-interactive)] px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              <Building2 className="w-4 h-4" />
              <span>{busy ? "Creating Workspace…" : "Create Company Workspace"}</span>
            </button>
          </form>
        ) : (
          <form onSubmit={handleJoinInvite} className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="onboard-token">
                Invite Token
              </label>
              <input
                id="onboard-token"
                type="text"
                required
                value={inviteToken}
                onChange={(e) => setInviteToken(e.target.value)}
                placeholder="Paste your one-time invite token"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm font-mono-anchor focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-[var(--accent-interactive)] px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              <KeyRound className="w-4 h-4" />
              <span>{busy ? "Joining Workspace…" : "Accept Invite"}</span>
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

export function AuthGate({ children }: { children: React.ReactNode }) {
  const {
    isReady,
    isAuthenticated,
    hasSession,
    demoMode,
    login,
    registerCompany,
    registerUser,
    demoSwitch,
  } = useAuth();
  const [tab, setTab] = useState<AuthTab>("signin");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [companySlug, setCompanySlug] = useState("");
  const [inviteToken, setInviteToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!isReady) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--bg-canvas)] text-[var(--text-muted)] text-sm">
        Verifying session…
      </div>
    );
  }

  if (isAuthenticated) {
    return <>{children}</>;
  }

  if (hasSession) {
    return <NoCompanyOnboarding />;
  }

  const switchTab = (next: AuthTab) => {
    setTab(next);
    setError(null);
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRegisterCompany = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    try {
      await registerCompany({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
        company_name: companyName.trim(),
        company_slug: companySlug.trim() || undefined,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Company registration failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRegisterUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    try {
      await registerUser({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
        invite_token: inviteToken.trim() || undefined,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setBusy(false);
    }
  };

  const handleDemo = async (persona: DemoPersona) => {
    setError(null);
    setBusy(true);
    try {
      await demoSwitch(persona);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo switch failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-6 bg-[var(--bg-canvas)]">
      <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 space-y-5">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 text-sm font-medium text-[var(--status-verified)]">
            <ShieldCheck className="w-4 h-4" />
            <span>VaultRAG</span>
          </div>
          <h1 className="text-xl font-semibold tracking-tight">
            {tab === "signin"
              ? "Sign in to Verifiable Workspace"
              : tab === "company"
              ? "Create Your Company Workspace"
              : "Create a VaultRAG Account"}
          </h1>
          <p className="text-sm text-[var(--text-muted)]">
            Tenant memberships and document ACLs are derived strictly server-side.
          </p>
        </div>

        {/* Mode Tabs */}
        <div
          role="tablist"
          aria-label="Authentication mode"
          className="grid grid-cols-3 gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-1 text-xs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === "signin"}
            onClick={() => switchTab("signin")}
            className={`rounded-md py-1.5 font-medium transition-colors ${
              tab === "signin"
                ? "bg-[var(--bg-surface)] text-[var(--text-primary)] border border-[var(--border-subtle)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "company"}
            onClick={() => switchTab("company")}
            className={`rounded-md py-1.5 font-medium transition-colors ${
              tab === "company"
                ? "bg-[var(--bg-surface)] text-[var(--text-primary)] border border-[var(--border-subtle)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            Create Company
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "signup"}
            onClick={() => switchTab("signup")}
            className={`rounded-md py-1.5 font-medium transition-colors ${
              tab === "signup"
                ? "bg-[var(--bg-surface)] text-[var(--text-primary)] border border-[var(--border-subtle)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            Sign Up
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 px-3 py-2 text-xs text-[var(--status-error)]"
          >
            {error}
          </div>
        )}

        {tab === "signin" && (
          <form onSubmit={handleLogin} className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="email">
                Work Email
              </label>
              <input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="password">
                Password
              </label>
              <input
                id="password"
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-[var(--accent-interactive)] px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              <Lock className="w-4 h-4" />
              <span>{busy ? "Authenticating…" : "Sign In"}</span>
            </button>
          </form>
        )}

        {tab === "company" && (
          <form onSubmit={handleRegisterCompany} className="space-y-3.5">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="co-fullname">
                Full Name
              </label>
              <input
                id="co-fullname"
                type="text"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Jane Founder"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="co-email">
                Work Email
              </label>
              <input
                id="co-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="founder@company.com"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="co-password">
                Password <span className="opacity-70">(min. 8 characters)</span>
              </label>
              <input
                id="co-password"
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="co-name">
                  Company Name
                </label>
                <input
                  id="co-name"
                  type="text"
                  required
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                  placeholder="Northwind Labs"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="co-slug">
                  Slug <span className="opacity-70">(optional)</span>
                </label>
                <input
                  id="co-slug"
                  type="text"
                  value={companySlug}
                  onChange={(e) => setCompanySlug(e.target.value)}
                  placeholder="northwind-labs"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm font-mono-anchor focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                />
              </div>
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-[var(--accent-interactive)] px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              <Building2 className="w-4 h-4" />
              <span>{busy ? "Creating Company…" : "Create Company & Enter"}</span>
            </button>
          </form>
        )}

        {tab === "signup" && (
          <form onSubmit={handleRegisterUser} className="space-y-3.5">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="su-fullname">
                Full Name
              </label>
              <input
                id="su-fullname"
                type="text"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Alex Rivera"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="su-email">
                Work Email
              </label>
              <input
                id="su-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="alex@company.com"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="su-password">
                Password <span className="opacity-70">(min. 8 characters)</span>
              </label>
              <input
                id="su-password"
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="su-invite">
                Invite Token <span className="opacity-70">(optional)</span>
              </label>
              <input
                id="su-invite"
                type="text"
                value={inviteToken}
                onChange={(e) => setInviteToken(e.target.value)}
                placeholder="Paste invite token if joining an existing company"
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm font-mono-anchor focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-[var(--accent-interactive)] px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              <UserPlus className="w-4 h-4" />
              <span>{busy ? "Creating Account…" : "Create Account"}</span>
            </button>
          </form>
        )}

        {demoMode && (
          <div className="border-t border-[var(--border-subtle)] pt-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium uppercase tracking-wider text-[var(--status-warning)]">
                Isolated Demo Mode
              </span>
              <span className="text-[11px] font-mono-anchor text-[var(--text-muted)]">
                APP_ENV=demo
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2">
              {DEMO_PERSONAS.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  disabled={busy}
                  onClick={() => handleDemo(p.id)}
                  className="flex items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-left hover:border-[var(--accent-interactive)] focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                >
                  <div>
                    <div className="text-xs font-medium flex items-center gap-1.5">
                      <UserCheck className="w-3.5 h-3.5 text-[var(--accent-interactive)]" />
                      <span>{p.label}</span>
                    </div>
                    <div className="text-[11px] font-mono-anchor text-[var(--text-muted)]">
                      {p.scope}
                    </div>
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
