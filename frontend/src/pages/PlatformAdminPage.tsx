import React, { useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import {
  Building2,
  Camera,
  Cpu,
  CreditCard,
  DollarSign,
  HardDrive,
  RefreshCw,
  Server,
  ShieldAlert,
} from 'lucide-react';
import { fetchWithAuth } from '../lib/api';

interface AdminOverview {
  organizations_total: number;
  organizations_active: number;
  organizations_by_plan: Record<string, number>;
  users_total: number;
  cameras_total: number;
  incidents_total: number;
  gateways_total: number;
  gateways_online: number;
  ai_requests_total: number;
  ai_tokens_total: number;
  ai_cost_usd_total: number;
}

interface AdminOrgRow {
  id: string;
  name: string;
  slug: string;
  industry: string;
  plan_tier: 'starter' | 'growth' | 'enterprise';
  camera_quota: number;
  retention_days: number;
  status: 'active' | 'suspended' | 'trial';
  cameras_count: number;
  incidents_count: number;
  gateways_count: number;
  members_count: number;
  ai_tokens_total: number;
  ai_cost_usd: number;
}

interface AdminGatewayRow {
  id: string;
  organization_id: string;
  site_name: string;
  name: string;
  gateway_version: string;
  runtime_backend: string;
  status: string;
  queue_depth: number;
  cameras_count: number;
  cpu_pct: number;
  ram_pct: number;
  gpu_name?: string | null;
  last_heartbeat_at: string;
}

interface AdminModelsHealth {
  plugins_total: number;
  plugin_availability: Record<string, number>;
  hardware: Record<string, any>;
  ai_circuits: Record<string, any>;
}

export default function PlatformAdminPage() {
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [orgs, setOrgs] = useState<AdminOrgRow[]>([]);
  const [gateways, setGateways] = useState<AdminGatewayRow[]>([]);
  const [models, setModels] = useState<AdminModelsHealth | null>(null);
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [ov, orgRes, gwRes, modRes] = await Promise.all([
        fetchWithAuth('/api/admin/overview'),
        fetchWithAuth('/api/admin/organizations'),
        fetchWithAuth('/api/admin/gateways'),
        fetchWithAuth('/api/admin/models'),
      ]);
      setOverview(ov.overview || null);
      setOrgs(orgRes.organizations || []);
      setGateways(gwRes.gateways || []);
      setModels(modRes || null);
      setForbidden(false);
    } catch (err: any) {
      const msg = String(err?.message || '');
      if (msg.includes('403') || msg.toLowerCase().includes('permission')) {
        setForbidden(true);
      } else {
        toast.error(msg || 'Failed to load platform admin telemetry');
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handlePlanChange = async (
    org: AdminOrgRow,
    plan_tier: 'starter' | 'growth' | 'enterprise',
    status: 'active' | 'suspended' | 'trial'
  ) => {
    try {
      await fetchWithAuth(`/api/admin/organizations/${org.id}/subscription`, {
        method: 'PATCH',
        body: JSON.stringify({ plan_tier, status }),
      });
      toast.success(`Updated ${org.name} to ${plan_tier} (${status})`);
      await loadAll();
    } catch (err: any) {
      toast.error(err?.message || 'Subscription update failed');
    }
  };

  if (forbidden) {
    return (
      <div className="p-6 max-w-3xl mx-auto">
        <div className="bg-surface border border-red-500/30 rounded-xl p-6 flex items-start gap-4">
          <ShieldAlert className="w-7 h-7 text-red-400 shrink-0 mt-0.5" />
          <div>
            <h1 className="text-xl font-heading font-bold text-white">Platform Super Admin Required</h1>
            <p className="text-sm text-gray-400 mt-1">
              Cross-tenant customer, subscription, and infrastructure controls are restricted to users with the{' '}
              <code className="text-primary-400">platform_super_admin</code> role.
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white">Platform Administration</h1>
          <p className="text-sm text-gray-400">
            Cross-tenant SaaS operations, subscription enforcement, edge fleet telemetry, and model health
          </p>
        </div>
        <button
          onClick={loadAll}
          disabled={loading}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-primary-500/15 border border-primary-500/30 text-primary-400 hover:bg-primary-500/25 transition text-sm"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh Telemetry
        </button>
      </div>

      {/* KPI Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-gray-400 text-xs uppercase tracking-wider">
            <span>Customer Orgs</span>
            <Building2 className="w-4 h-4 text-primary-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">
            {overview?.organizations_active ?? 0} / {overview?.organizations_total ?? 0}
          </div>
          <div className="text-xs text-gray-500 mt-1">Active / Total Tenants</div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-gray-400 text-xs uppercase tracking-wider">
            <span>Managed Cameras</span>
            <Camera className="w-4 h-4 text-cyan-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">{overview?.cameras_total ?? 0}</div>
          <div className="text-xs text-gray-500 mt-1">{overview?.incidents_total ?? 0} stored incidents</div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-gray-400 text-xs uppercase tracking-wider">
            <span>Edge Gateways</span>
            <Server className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">
            {overview?.gateways_online ?? 0} / {overview?.gateways_total ?? 0}
          </div>
          <div className="text-xs text-gray-500 mt-1">Online hybrid / on-prem nodes</div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-gray-400 text-xs uppercase tracking-wider">
            <span>Platform AI Spend</span>
            <DollarSign className="w-4 h-4 text-amber-400" />
          </div>
          <div className="text-2xl font-bold text-white mt-2">
            ${(overview?.ai_cost_usd_total ?? 0).toFixed(4)}
          </div>
          <div className="text-xs text-gray-500 mt-1">
            {(overview?.ai_tokens_total ?? 0).toLocaleString()} tokens across {overview?.ai_requests_total ?? 0} calls
          </div>
        </div>
      </div>

      {/* Customer Organizations & Subscriptions */}
      <div className="bg-surface border border-gray-800 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-gray-800 flex items-center gap-2">
          <CreditCard className="w-4 h-4 text-primary-400" />
          <h2 className="font-semibold text-white">Customer Organizations & Subscriptions</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-background/60 text-gray-400 text-xs uppercase">
              <tr>
                <th className="px-4 py-3">Organization</th>
                <th className="px-4 py-3">Plan</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Cameras / Quota</th>
                <th className="px-4 py-3">Gateways</th>
                <th className="px-4 py-3">AI Cost</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/80 text-gray-200">
              {orgs.map((org) => (
                <tr key={org.id} className="hover:bg-white/[0.02]">
                  <td className="px-4 py-3">
                    <div className="font-medium text-white">{org.name}</div>
                    <div className="text-xs text-gray-500">
                      {org.id} • {org.industry} • {org.members_count} members
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <select
                      aria-label={`Plan for ${org.name}`}
                      value={org.plan_tier}
                      onChange={(e) =>
                        handlePlanChange(org, e.target.value as AdminOrgRow['plan_tier'], org.status)
                      }
                      className="bg-background border border-gray-700 rounded-md px-2 py-1 text-xs text-white"
                    >
                      <option value="starter">starter</option>
                      <option value="growth">growth</option>
                      <option value="enterprise">enterprise</option>
                    </select>
                  </td>
                  <td className="px-4 py-3">
                    <select
                      aria-label={`Status for ${org.name}`}
                      value={org.status}
                      onChange={(e) =>
                        handlePlanChange(org, org.plan_tier, e.target.value as AdminOrgRow['status'])
                      }
                      className="bg-background border border-gray-700 rounded-md px-2 py-1 text-xs text-white"
                    >
                      <option value="active">active</option>
                      <option value="trial">trial</option>
                      <option value="suspended">suspended</option>
                    </select>
                  </td>
                  <td className="px-4 py-3">
                    {org.cameras_count} / {org.camera_quota}
                  </td>
                  <td className="px-4 py-3">{org.gateways_count}</td>
                  <td className="px-4 py-3">${org.ai_cost_usd.toFixed(4)}</td>
                </tr>
              ))}
              {orgs.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-gray-500">
                    No customer organizations found.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Edge Gateways & Model Health */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-surface border border-gray-800 rounded-xl p-5">
          <div className="flex items-center gap-2 mb-4">
            <HardDrive className="w-4 h-4 text-emerald-400" />
            <h2 className="font-semibold text-white">Gateway Fleet Monitoring</h2>
          </div>
          <div className="space-y-3">
            {gateways.map((gw) => (
              <div
                key={gw.id}
                className="p-3 rounded-lg bg-background/60 border border-gray-800 flex items-center justify-between text-sm"
              >
                <div>
                  <div className="font-medium text-white">
                    {gw.name} <span className="text-xs text-gray-400">({gw.organization_id})</span>
                  </div>
                  <div className="text-xs text-gray-500">
                    {gw.site_name} • {gw.runtime_backend} • Queue {gw.queue_depth} • CPU {gw.cpu_pct}% / RAM{' '}
                    {gw.ram_pct}%
                  </div>
                </div>
                <span
                  className={`px-2 py-0.5 rounded text-xs font-medium ${
                    gw.status === 'online'
                      ? 'bg-emerald-500/20 text-emerald-300'
                      : 'bg-amber-500/20 text-amber-300'
                  }`}
                >
                  {gw.status}
                </span>
              </div>
            ))}
            {gateways.length === 0 && (
              <p className="text-sm text-gray-500">No edge gateways have sent heartbeats yet.</p>
            )}
          </div>
        </div>

        <div className="bg-surface border border-gray-800 rounded-xl p-5">
          <div className="flex items-center gap-2 mb-4">
            <Cpu className="w-4 h-4 text-primary-400" />
            <h2 className="font-semibold text-white">Model & Runtime Health</h2>
          </div>
          <div className="grid grid-cols-3 gap-3 mb-4">
            {Object.entries(models?.plugin_availability || {}).map(([key, count]) => (
              <div key={key} className="p-3 rounded-lg bg-background/60 border border-gray-800 text-center">
                <div className="text-xl font-bold text-white">{count}</div>
                <div className="text-xs text-gray-400 capitalize">{key} plugins</div>
              </div>
            ))}
          </div>
          <div className="text-xs text-gray-400 space-y-1">
            <div>
              Recommended runtime:{' '}
              <span className="text-white">{models?.hardware?.recommended_backend || 'unknown'}</span>
            </div>
            <div>
              CUDA GPUs detected: <span className="text-white">{models?.hardware?.gpu_count ?? 0}</span>
            </div>
            <div>
              NVIDIA Nemotron circuit:{' '}
              <span className="text-white">
                {JSON.stringify(models?.ai_circuits || {})}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
