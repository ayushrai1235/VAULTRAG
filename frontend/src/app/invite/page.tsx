"use client";

import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { CheckCircle2, KeyRound, ShieldCheck } from "lucide-react";
import { useAuth } from "@/lib/authContext";

function InviteAcceptForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { isReady, hasSession, userEmail, acceptInvite, logout } = useAuth();

  const [token, setToken] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [joinedWorkspace, setJoinedWorkspace] = useState<string | null>(null);

  useEffect(() => {
    const urlToken = searchParams.get("token");
    if (urlToken) {
      setToken(urlToken);
    }
  }, [searchParams]);

  const handleAccept = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!hasSession && password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    try {
      await acceptInvite({
        token: token.trim(),
        full_name: hasSession ? undefined : fullName.trim(),
        password: hasSession ? undefined : password,
      });
      setJoinedWorkspace("Workspace joined! Redirecting to chat…");
      setTimeout(() => {
        router.push("/chat");
      }, 600);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to accept invitation");
    } finally {
      setBusy(false);
    }
  };

  if (!isReady) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--bg-canvas)] text-[var(--text-muted)] text-sm">
        Validating session…
      </div>
    );
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-6 bg-[var(--bg-canvas)]">
      <div className="w-full max-w-md rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 space-y-5">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 text-sm font-medium text-[var(--status-verified)]">
            <ShieldCheck className="w-4 h-4" />
            <span>VaultRAG Invitation</span>
          </div>
          <h1 className="text-xl font-semibold tracking-tight">
            Accept Workspace Invite
          </h1>
          <p className="text-xs text-[var(--text-muted)]">
            {hasSession
              ? `Signed in as ${userEmail || "your account"}. Accept to attach this workspace to your account.`
              : "Set your full name and password to activate your invited workspace membership."}
          </p>
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 px-3 py-2 text-xs text-[var(--status-error)]"
          >
            {error}
          </div>
        )}

        {joinedWorkspace && (
          <div className="flex items-center gap-2 rounded-lg border border-[var(--status-verified)]/40 bg-[var(--status-verified)]/10 px-3 py-2 text-xs text-[var(--status-verified)]">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{joinedWorkspace}</span>
          </div>
        )}

        <form onSubmit={handleAccept} className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="inv-token">
              Invite Token
            </label>
            <input
              id="inv-token"
              type="text"
              required
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Paste invite token"
              className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs font-mono-anchor focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
            />
          </div>

          {!hasSession && (
            <>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="inv-name">
                  Full Name
                </label>
                <input
                  id="inv-name"
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Alex Rivera"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-[var(--text-muted)]" htmlFor="inv-pass">
                  Password <span className="opacity-70">(min. 8 characters)</span>
                </label>
                <input
                  id="inv-pass"
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••••••"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
                />
              </div>
            </>
          )}

          <button
            type="submit"
            disabled={busy || Boolean(joinedWorkspace)}
            className="w-full flex items-center justify-center gap-2 rounded-lg bg-[var(--accent-interactive)] px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            <KeyRound className="w-4 h-4" />
            <span>
              {busy
                ? "Activating Membership…"
                : hasSession
                ? "Accept Invite & Join Workspace"
                : "Create Account & Join Workspace"}
            </span>
          </button>
        </form>

        <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-3 text-xs text-[var(--text-muted)]">
          <Link href="/chat" className="hover:text-[var(--text-primary)] underline underline-offset-2">
            Back to Sign In
          </Link>
          {hasSession && (
            <button
              type="button"
              onClick={() => void logout()}
              className="hover:text-[var(--text-primary)] underline underline-offset-2"
            >
              Sign out to use another account
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export default function InvitePage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen flex items-center justify-center bg-[var(--bg-canvas)] text-[var(--text-muted)] text-sm">
          Loading invitation…
        </div>
      }
    >
      <InviteAcceptForm />
    </Suspense>
  );
}
