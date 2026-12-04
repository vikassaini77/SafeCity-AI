import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type {
  User,
  Organization,
  Site,
  Camera,
  Alert,
  Report,
  AppSettings,
  SystemMetrics,
  IncidentIntelligenceRecord,
  ProviderHealthSummary,
} from '../types';
import {
  API_URL,
  clearAuthTokens,
  fetchWithAuth,
  getAccessToken,
  getActiveOrgId,
  getRefreshToken,
  rawFetchWithAuth,
  setAuthTokens,
} from '../lib/api';

interface RegisterResult {
  message?: string;
  organization_id?: string | null;
  verification_required?: boolean;
  dev_verification_token?: string | null;
}

interface AuthState {
  user: User | null;
  organization: Organization | null;
  organizations: Organization[];
  sites: Site[];
  activeOrgId: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  setUser: (user: User | null) => void;
  logout: () => void;
  setLoading: (loading: boolean) => void;
  login: (credentials: { email: string; password: string }) => Promise<void>;
  register: (data: {
    name: string;
    email: string;
    password: string;
    organization_name?: string;
    industry?: string;
  }) => Promise<RegisterResult>;
  verifyEmail: (token: string) => Promise<void>;
  checkAuth: () => Promise<void>;
  refreshOrgContext: () => Promise<void>;
  switchOrganization: (orgId: string) => Promise<void>;
  updateProfile: (profileData: any) => Promise<void>;
  uploadProfilePicture: (file: File) => Promise<void>;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      user: null,
      organization: null,
      organizations: [],
      sites: [],
      activeOrgId: getActiveOrgId(),
      isAuthenticated: false,
      isLoading: false,
      setUser: (user) => set({ user, isAuthenticated: !!user, isLoading: false }),
      logout: () => {
        const refreshToken = getRefreshToken();
        const token = getAccessToken();
        if (token) {
          fetch(`${API_URL}/api/auth/logout`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify(refreshToken ? { refresh_token: refreshToken } : {}),
          }).catch(() => {});
        }
        clearAuthTokens();
        set({
          user: null,
          organization: null,
          organizations: [],
          sites: [],
          activeOrgId: null,
          isAuthenticated: false,
          isLoading: false,
        });
        useAppStore.getState().setAlerts([]);
        useAppStore.getState().setIntelligenceRecords([]);
      },
      setLoading: (isLoading) => set({ isLoading }),
      refreshOrgContext: async () => {
        if (!getAccessToken()) return;
        try {
          const [currentRes, listRes, sitesRes] = await Promise.all([
            fetchWithAuth('/api/orgs/current'),
            fetchWithAuth('/api/orgs'),
            fetchWithAuth('/api/sites'),
          ]);
          const currentOrg: Organization | null = currentRes?.organization || null;
          const orgList: Organization[] = listRes?.organizations || [];
          const sites: Site[] = sitesRes?.sites || [];
          const resolvedOrgId = currentOrg?.id || listRes?.active_organization_id || get().activeOrgId;
          if (resolvedOrgId) {
            localStorage.setItem('safecity-org-id', resolvedOrgId);
          }
          set((state) => ({
            organization: currentOrg,
            organizations: orgList,
            sites,
            activeOrgId: resolvedOrgId,
            user: state.user && currentRes?.role ? { ...state.user, role: currentRes.role } : state.user,
          }));
        } catch {
          // Non-fatal if user has no org membership yet
        }
      },
      switchOrganization: async (orgId: string) => {
        localStorage.setItem('safecity-org-id', orgId);
        set({ activeOrgId: orgId });
        useAppStore.getState().setAlerts([]);
        useAppStore.getState().setIntelligenceRecords([]);
        await get().refreshOrgContext();
      },
      login: async (credentials) => {
        set({ isLoading: true });
        try {
          const data = await fetchWithAuth('/api/auth/login', {
            method: 'POST',
            body: JSON.stringify(credentials),
          });
          const orgId = data?.user?.organization_id || null;
          setAuthTokens(data.access_token, data.refresh_token, orgId);
          set({
            user: data.user as User,
            activeOrgId: orgId,
            isAuthenticated: true,
            isLoading: false,
          });
          await get().refreshOrgContext();
        } catch (error) {
          set({ isLoading: false });
          throw error;
        }
      },
      register: async (userData) => {
        set({ isLoading: true });
        try {
          const res = await fetchWithAuth('/api/auth/register', {
            method: 'POST',
            body: JSON.stringify(userData),
          });
          set({ isLoading: false });
          return res as RegisterResult;
        } catch (error) {
          set({ isLoading: false });
          throw error;
        }
      },
      verifyEmail: async (token: string) => {
        await fetchWithAuth('/api/auth/verify-email', {
          method: 'POST',
          body: JSON.stringify({ token }),
        });
      },
      checkAuth: async () => {
        const token = getAccessToken();
        if (!token && !getRefreshToken()) {
          set({ user: null, isAuthenticated: false });
          return;
        }
        try {
          const user = await fetchWithAuth('/api/auth/me');
          const orgId = getActiveOrgId() || user.organization_id || null;
          if (orgId) {
            localStorage.setItem('safecity-org-id', orgId);
          }
          set({ user: user as User, activeOrgId: orgId, isAuthenticated: true });
          await get().refreshOrgContext();
        } catch {
          clearAuthTokens();
          set({
            user: null,
            organization: null,
            organizations: [],
            sites: [],
            activeOrgId: null,
            isAuthenticated: false,
          });
        }
      },
      updateProfile: async (profileData) => {
        const updatedUser = await fetchWithAuth('/api/auth/profile', {
          method: 'PUT',
          body: JSON.stringify(profileData),
        });
        set({ user: updatedUser as User });
      },
      uploadProfilePicture: async (file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const response = await rawFetchWithAuth('/api/auth/profile/picture', {
          method: 'POST',
          body: formData,
        });
        if (!response.ok) {
          let msg = 'Failed to upload picture';
          try {
            const err = await response.json();
            msg = err.detail || msg;
          } catch {
            // ignore
          }
          throw new Error(msg);
        }
        const data = await response.json();
        set((state) => ({
          user: state.user ? { ...state.user, profile_picture: data.profile_picture } : null,
        }));
      },
    }),
    {
      name: 'safecity-auth',
      partialize: (state) => ({
        user: state.user,
        organization: state.organization,
        activeOrgId: state.activeOrgId,
        isAuthenticated: state.isAuthenticated,
      }),
    }
  )
);

if (typeof window !== 'undefined') {
  window.addEventListener('safecity:auth-expired', () => {
    useAuthStore.setState({
      user: null,
      organization: null,
      organizations: [],
      sites: [],
      activeOrgId: null,
      isAuthenticated: false,
      isLoading: false,
    });
  });
}

interface AppState {
  sidebarCollapsed: boolean;
  cameras: Camera[];
  alerts: Alert[];
  intelligenceRecords: IncidentIntelligenceRecord[];
  providerHealth: ProviderHealthSummary | null;
  intelligenceError: string | null;
  reports: Report[];
  systemMetrics: SystemMetrics | null;
  settings: AppSettings | null;
  unreadAlerts: number;
  wsConnected: boolean;
  toggleSidebar: () => void;
  setCameras: (cameras: Camera[]) => void;
  setAlerts: (alerts: Alert[]) => void;
  addAlert: (alert: Alert) => void;
  setIntelligenceRecords: (records: IncidentIntelligenceRecord[]) => void;
  upsertIntelligenceRecord: (record: IncidentIntelligenceRecord) => void;
  setProviderHealth: (health: ProviderHealthSummary | null) => void;
  setIntelligenceError: (err: string | null) => void;
  setReports: (reports: Report[]) => void;
  setSystemMetrics: (metrics: SystemMetrics) => void;
  setSettings: (settings: AppSettings) => void;
  setWsConnected: (connected: boolean) => void;
  markAlertsRead: () => void;
}

export const useAppStore = create<AppState>()((set) => ({
  sidebarCollapsed: false,
  cameras: [],
  alerts: [],
  intelligenceRecords: [],
  providerHealth: null,
  intelligenceError: null,
  reports: [],
  systemMetrics: null,
  settings: null,
  unreadAlerts: 0,
  wsConnected: false,
  toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
  setCameras: (cameras) => set({ cameras }),
  setAlerts: (alerts) => set({ alerts }),
  addAlert: (alert) =>
    set((state) => ({
      alerts: [alert, ...state.alerts],
      unreadAlerts: state.unreadAlerts + 1,
    })),
  setIntelligenceRecords: (intelligenceRecords) => set({ intelligenceRecords }),
  upsertIntelligenceRecord: (record) =>
    set((state) => {
      const idx = state.intelligenceRecords.findIndex((r) => r.id === record.id);
      const nextRecords =
        idx >= 0
          ? state.intelligenceRecords.map((r) => (r.id === record.id ? record : r))
          : [record, ...state.intelligenceRecords];

      const nextAlerts =
        record.event_id != null
          ? state.alerts.map((a) =>
              a.event_id === record.event_id ? { ...a, intelligence: record } : a
            )
          : state.alerts;

      return { intelligenceRecords: nextRecords, alerts: nextAlerts };
    }),
  setProviderHealth: (providerHealth) => set({ providerHealth }),
  setIntelligenceError: (intelligenceError) => set({ intelligenceError }),
  setReports: (reports) => set({ reports }),
  setSystemMetrics: (systemMetrics) => set({ systemMetrics }),
  setSettings: (settings) => set({ settings }),
  setWsConnected: (wsConnected) => set({ wsConnected }),
  markAlertsRead: () => set({ unreadAlerts: 0 }),
}));
