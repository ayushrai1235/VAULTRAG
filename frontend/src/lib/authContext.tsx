"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import {
  api,
  registerRefreshHandler,
  setInMemoryToken,
} from "./api";
import type { DemoPersona, MembershipSummary } from "./types";

interface AuthContextValue {
  isReady: boolean;
  isAuthenticated: boolean;
  hasSession: boolean;
  userEmail: string | null;
  userFullName: string | null;
  demoMode: boolean;
  activePersona: DemoPersona | null;
  memberships: MembershipSummary[];
  activeTenant: MembershipSummary | null;
  login: (email: string, password: string) => Promise<void>;
  registerCompany: (payload: {
    full_name: string;
    email: string;
    password: string;
    company_name: string;
    company_slug?: string;
  }) => Promise<void>;
  registerUser: (payload: {
    full_name: string;
    email: string;
    password: string;
    invite_token?: string;
  }) => Promise<void>;
  acceptInvite: (payload: {
    token: string;
    full_name?: string;
    password?: string;
  }) => Promise<void>;
  createTenant: (name: string, slug?: string) => Promise<void>;
  refreshMemberships: () => Promise<void>;
  demoSwitch: (persona: DemoPersona) => Promise<void>;
  activateTenant: (tenantId: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [isReady, setIsReady] = useState(false);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [userFullName, setUserFullName] = useState<string | null>(null);
  const [demoMode, setDemoMode] = useState(false);
  const [activePersona, setActivePersona] = useState<DemoPersona | null>(null);
  const [memberships, setMemberships] = useState<MembershipSummary[]>([]);
  const [activeTenant, setActiveTenant] = useState<MembershipSummary | null>(null);
  const [hasToken, setHasToken] = useState(false);

  const performRefresh = useCallback(async (): Promise<string | null> => {
    try {
      const res = await api.refresh();
      setInMemoryToken(res.access_token);
      setHasToken(true);
      return res.access_token;
    } catch {
      setInMemoryToken(null);
      setHasToken(false);
      return null;
    }
  }, []);

  useEffect(() => {
    registerRefreshHandler(performRefresh);
  }, [performRefresh]);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const cfg = await api.getAuthConfig();
        if (mounted) setDemoMode(cfg.demo_mode);
      } catch {
        if (mounted) setDemoMode(false);
      }

      const token = await performRefresh();
      if (token && mounted) {
        try {
          const list = await api.listTenants();
          if (mounted) {
            setMemberships(list);
            setHasToken(true);
            if (list.length > 0) {
              const activated = await api.activateTenant(list[0].tenant_id);
              setInMemoryToken(activated.access_token);
              setActiveTenant(activated.active_tenant);
            }
          }
        } catch {
          // Ignore if no active session
        }
      }
      if (mounted) setIsReady(true);
    })();
    return () => {
      mounted = false;
    };
  }, [performRefresh]);

  const activateTenant = useCallback(async (tenantId: string) => {
    const res = await api.activateTenant(tenantId);
    setInMemoryToken(res.access_token);
    setActiveTenant(res.active_tenant);
    setHasToken(true);
  }, []);

  const refreshMemberships = useCallback(async () => {
    const list = await api.listTenants();
    setMemberships(list);
    setActiveTenant((prev) => {
      if (!prev) return list[0] ?? null;
      const updated = list.find((m) => m.tenant_id === prev.tenant_id);
      return updated ?? list[0] ?? null;
    });
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      const res = await api.login(email, password);
      setInMemoryToken(res.access_token);
      setUserEmail(res.user?.email ?? email);
      setUserFullName(res.user?.full_name ?? null);
      setActivePersona(null);
      setMemberships(res.memberships);
      setHasToken(true);
      if (res.memberships.length > 0) {
        await activateTenant(res.memberships[0].tenant_id);
      } else {
        setActiveTenant(null);
      }
    },
    [activateTenant]
  );

  const registerCompany = useCallback(
    async (payload: {
      full_name: string;
      email: string;
      password: string;
      company_name: string;
      company_slug?: string;
    }) => {
      const res = await api.registerCompany(payload);
      setInMemoryToken(res.access_token);
      setUserEmail(res.user.email);
      setUserFullName(res.user.full_name);
      setActivePersona(null);
      setMemberships(res.memberships);
      setActiveTenant(res.active_tenant);
      setHasToken(true);
    },
    []
  );

  const registerUser = useCallback(
    async (payload: {
      full_name: string;
      email: string;
      password: string;
      invite_token?: string;
    }) => {
      const res = await api.registerUser(payload);
      setInMemoryToken(res.access_token);
      setUserEmail(res.user.email);
      setUserFullName(res.user.full_name);
      setActivePersona(null);
      setMemberships(res.memberships);
      setActiveTenant(res.active_tenant);
      setHasToken(true);
    },
    []
  );

  const acceptInvite = useCallback(
    async (payload: {
      token: string;
      full_name?: string;
      password?: string;
    }) => {
      const res = await api.acceptInvite(payload);
      setInMemoryToken(res.access_token);
      setUserEmail(res.user.email);
      setUserFullName(res.user.full_name);
      setActivePersona(null);
      setMemberships(res.memberships);
      setActiveTenant(res.active_tenant);
      setHasToken(true);
    },
    []
  );

  const createTenant = useCallback(async (name: string, slug?: string) => {
    const res = await api.createTenant({ name, slug: slug || undefined });
    setInMemoryToken(res.access_token);
    setActiveTenant(res.active_tenant);
    setHasToken(true);
    const list = await api.listTenants();
    setMemberships(list);
  }, []);

  const demoSwitch = useCallback(async (persona: DemoPersona) => {
    const res = await api.demoSwitch(persona);
    setInMemoryToken(res.access_token);
    setActivePersona(persona);
    setUserEmail(res.user?.email ?? persona);
    setUserFullName(res.user?.full_name ?? null);
    setMemberships(res.memberships);
    setActiveTenant(res.memberships[0] || null);
    setHasToken(true);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setInMemoryToken(null);
      setHasToken(false);
      setUserEmail(null);
      setUserFullName(null);
      setActivePersona(null);
      setMemberships([]);
      setActiveTenant(null);
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{
        isReady,
        isAuthenticated: hasToken && activeTenant !== null,
        hasSession: hasToken,
        userEmail,
        userFullName,
        demoMode,
        activePersona,
        memberships,
        activeTenant,
        login,
        registerCompany,
        registerUser,
        acceptInvite,
        createTenant,
        refreshMemberships,
        demoSwitch,
        activateTenant,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
