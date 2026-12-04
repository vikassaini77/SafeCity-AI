import React, { useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import {
  Activity,
  Ban,
  Globe,
  KeyRound,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { fetchWithAuth } from '../lib/api';

interface SecurityOverview {
  scope: string;
  organization_id: string;
  telemetry: {
    failed_logins: number;
    blocked_unauthorized_requests: number;
    cross_tenant_attempts: number;
    dlp_violations: number;
    egress_blocked: number;
    blocked_external_ai_requests: number;
    camera_access_events: number;
    active_sessions: number;
    revoked_sessions: number;
    audit_events_total: number;
    mfa_enrolled_users: number;
    total_users: number;
    gateways_total: number;
    gateways_online: number;
  };
  ai_policy: {
    effective_mode: 'local_only' | 'privacy_redacted_cloud' | 'enterprise_private_inference';
    org_kill_switch: boolean;
    global_kill_switch: boolean;
    external_vlm_authorized: boolean;
    privacy_redaction_enabled: boolean;
  };
  egress_allowlist: string[];
}

interface SecurityEventItem {
  id: number;
  organization_id: string;
  event_type: string;
  severity: string;
  actor_email?: string | null;
  destination?: string | null;
  resource?: string | null;
  blocked: boolean;
  details: Record<string, any>;
  created_at: string;
}

export default function SecurityOpsPage() {
  const [data, setData] = useState<SecurityOverview | null>(null);
  const [events, setEvents] = useState<SecurityEventItem[]>([]);
  const [forbidden, setForbidden] = useState(false);
  const [loading, setLoading] = useState(true);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [ov, ev] = await Promise.all([
        fetchWithAuth('/api/security/overview'),
        fetchWithAuth('/api/security/events?limit=30'),
      ]);
      setData(ov);
      setEvents(ev.events || []);
      setForbidden(false);
    } catch (err: any) {
      const msg = String(err?.message || '');
      if (msg.includes('403') || msg.toLowerCase().includes('permission')) {
        setForbidden(true);
      } else {
        toast.error(msg || 'Failed to load Security Operations telemetry');
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const updateAiPolicy = async (patch: Record<string, any>) => {
    try {
      await fetchWithAuth('/api/security/ai-policy', {
        method: 'POST',
        body: JSON.stringify(patch),
      });
      toast.success('AI Data Protection policy updated');
      await loadAll();
    } catch (err: any) {
      toast.error(err?.message || 'Policy update failed');
    }
  };

  if (forbidden) {
    return (
      <div className="p-6 max-w-3xl mx-auto">
        <div className="bg-surface border border-red-500/30 rounded-xl p-6 flex items-start gap-4">
          <ShieldAlert className="w-7 h-7 text-red-400 shrink-0 mt-0.5" />
          <div>
            <h1 className="text-xl font-heading font-bold text-white">Security Administrator Role Required</h1>
            <p className="text-sm text-gray-400 mt-1">
              Access to DLP telemetry, blocked cross-tenant attempts, and external AI kill-switch controls is restricted to{' '}
              <code className="text-primary-400">org_owner</code>, <code className="text-primary-400">org_admin</code>, or{' '}
              <code className="text-primary-400">platform_super_admin</code>.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const tel = data?.telemetry;
  const pol = data?.ai_policy;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white">Security Operations & DLP</h1>
          <p className="text-sm text-gray-400">
            Zero-trust telemetry, AI confidentiality gateway, session state, and blocked policy violations
          </p>
        </div>
        <button
          onClick={loadAll}
          disabled={loading}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-primary-500/15 border border-primary-500/30 text-primary-400 hover:bg-primary-500/25 transition text-sm"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Security KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-xs text-gray-400 uppercase">
            <span>Blocked Access / Cross-Tenant</span>
            <Ban className="w-4 h-4 text-red-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">
            {tel?.blocked_unauthorized_requests ?? 0}
          </div>
          <div className="text-xs text-gray-500 mt-1">
            {tel?.cross_tenant_attempts ?? 0} cross-tenant • {tel?.failed_logins ?? 0} failed logins
          </div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-xs text-gray-400 uppercase">
            <span>DLP & Egress Blocks</span>
            <ShieldAlert className="w-4 h-4 text-amber-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">
            {(tel?.dlp_violations ?? 0) + (tel?.egress_blocked ?? 0)}
          </div>
          <div className="text-xs text-gray-500 mt-1">
            {tel?.blocked_external_ai_requests ?? 0} AI calls blocked by policy
          </div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-xs text-gray-400 uppercase">
            <span>Sessions & MFA</span>
            <KeyRound className="w-4 h-4 text-cyan-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">
            {tel?.active_sessions ?? 0} active / {tel?.revoked_sessions ?? 0} revoked
          </div>
          <div className="text-xs text-gray-500 mt-1">
            MFA enrolled: {tel?.mfa_enrolled_users ?? 0} / {tel?.total_users ?? 0} users
          </div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-xs text-gray-400 uppercase">
            <span>Gateways & Audit Trail</span>
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">
            {tel?.gateways_online ?? 0} / {tel?.gateways_total ?? 0} online
          </div>
          <div className="text-xs text-gray-500 mt-1">{tel?.audit_events_total ?? 0} immutable audit logs</div>
        </div>
      </div>

      {/* AI Data Protection Policy & Emergency Kill Switch */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-surface border border-gray-800 rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-white flex items-center gap-2">
              <Lock className="w-4 h-4 text-primary-400" />
              AI Data Protection Gateway Mode
            </h2>
            {pol?.org_kill_switch && (
              <span className="px-2 py-0.5 rounded bg-red-500/20 text-red-300 text-xs font-medium">
                Kill Switch Engaged
              </span>
            )}
          </div>

          <div className="space-y-2 text-sm">
            <label className="text-xs text-gray-400 block">Organization AI Processing Mode</label>
            <select
              aria-label="AI Processing Mode"
              value={pol?.effective_mode || 'privacy_redacted_cloud'}
              onChange={(e) => updateAiPolicy({ ai_mode: e.target.value })}
              className="w-full bg-background border border-gray-700 rounded-lg px-3 py-2 text-white text-sm"
            >
              <option value="local_only">local_only — Zero external AI traffic (local CV preserved)</option>
              <option value="privacy_redacted_cloud">
                privacy_redacted_cloud — Faces blurred + DLP scrubbed prompts only
              </option>
              <option value="enterprise_private_inference">
                enterprise_private_inference — Private NIM / allowlisted enterprise host only
              </option>
            </select>
          </div>

          <div className="flex items-center justify-between pt-2 border-t border-gray-800">
            <div>
              <div className="text-sm font-medium text-white">Emergency External AI Kill Switch</div>
              <div className="text-xs text-gray-400">
                Immediately halts all external AI transmission while preserving local CV detection.
              </div>
            </div>
            <button
              onClick={() => updateAiPolicy({ ai_kill_switch: !pol?.org_kill_switch })}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                pol?.org_kill_switch
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                  : 'bg-red-500/20 text-red-300 border border-red-500/40'
              }`}
            >
              {pol?.org_kill_switch ? 'Resume AI Gateway' : 'Engage Kill Switch'}
            </button>
          </div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-5 space-y-3">
          <h2 className="font-semibold text-white flex items-center gap-2">
            <Globe className="w-4 h-4 text-cyan-400" />
            Approved Outbound Egress Allowlist
          </h2>
          <p className="text-xs text-gray-400">
            All outbound AI and notification requests must match an approved HTTPS host below:
          </p>
          <div className="flex flex-wrap gap-2">
            {(data?.egress_allowlist || []).map((host) => (
              <span
                key={host}
                className="px-2.5 py-1 rounded-md bg-background border border-gray-700 text-xs font-mono text-gray-200"
              >
                {host}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Security Event Feed */}
      <div className="bg-surface border border-gray-800 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-gray-800 flex items-center gap-2">
          <Activity className="w-4 h-4 text-primary-400" />
          <h2 className="font-semibold text-white">Recent Security & DLP Events ({events.length})</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-background/60 text-gray-400 uppercase">
              <tr>
                <th className="px-4 py-2.5">Type</th>
                <th className="px-4 py-2.5">Severity</th>
                <th className="px-4 py-2.5">Actor / Resource</th>
                <th className="px-4 py-2.5">Blocked</th>
                <th className="px-4 py-2.5">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800 text-gray-300 font-mono">
              {events.map((ev) => (
                <tr key={ev.id}>
                  <td className="px-4 py-2.5 text-white">{ev.event_type}</td>
                  <td className="px-4 py-2.5 uppercase">{ev.severity}</td>
                  <td className="px-4 py-2.5">{ev.actor_email || ev.resource || ev.destination || '—'}</td>
                  <td className="px-4 py-2.5">{ev.blocked ? 'BLOCKED' : 'LOGGED'}</td>
                  <td className="px-4 py-2.5">{new Date(ev.created_at).toLocaleString()}</td>
                </tr>
              ))}
              {events.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-6 text-center text-gray-500 font-sans">
                    No security or DLP policy violations recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
