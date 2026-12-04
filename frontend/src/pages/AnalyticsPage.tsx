import React, { useEffect, useState } from 'react';
import {
  Download,
  Camera,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  DollarSign,
  ShieldCheck,
  Building2,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Button, Badge } from '../components/ui';
import { downloadWithAuth, fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';
import {
  AreaChart,
  Area,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from 'recharts';

type DateRange = '1d' | '7d' | '30d';

interface AnalyticsSummary {
  total_incidents: number;
  all_time_incidents: number;
  active_cameras: number;
  total_cameras: number;
  enabled_rules: number;
  resolved_incidents: number;
  false_positives: number;
  by_severity: Record<string, number>;
  by_event_type: Record<string, number>;
  by_lifecycle: Record<string, number>;
  by_camera: Record<string, number>;
  facility_comparison: {
    site_name: string;
    total_incidents: number;
    critical: number;
    resolved: number;
    false_positive: number;
  }[];
  daily_trend: { date: string; count: number }[];
}

interface AiUsageSummary {
  total_requests: number;
  cache_hits: number;
  cache_hit_rate: number;
  total_tokens: number;
  estimated_cost_usd: number;
  circuits?: Record<string, { state: string; consecutive_failures: number }>;
}

export default function AnalyticsPage() {
  const { activeOrgId } = useAuthStore();
  const [dateRange, setDateRange] = useState<DateRange>('7d');
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [usage, setUsage] = useState<AiUsageSummary | null>(null);
  const [loading, setLoading] = useState(true);

  const days = dateRange === '1d' ? 1 : dateRange === '7d' ? 7 : 30;

  const loadAnalytics = async () => {
    setLoading(true);
    try {
      const [aRes, uRes] = await Promise.all([
        fetchWithAuth(`/api/analytics/summary?days=${days}`),
        fetchWithAuth(`/api/intelligence/usage?days=${days}`),
      ]);
      setSummary(aRes);
      setUsage(uRes);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to load analytics');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAnalytics();
  }, [days, activeOrgId]);

  const severities = Object.entries(summary?.by_severity || {}).map(([sev, count]) => ({
    name: sev.toUpperCase(),
    value: count,
    color:
      sev === 'critical'
        ? '#FF3B3B'
        : sev === 'high'
        ? '#FF6B35'
        : sev === 'medium'
        ? '#FFB800'
        : '#00FF88',
  }));

  const eventTypes = Object.entries(summary?.by_event_type || {})
    .map(([type, count]) => ({ type, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 8);

  const trendData = (summary?.daily_trend || []).map((d) => ({
    day: d.date,
    incidents: d.count,
  }));

  const handleExportCsv = async () => {
    try {
      await downloadWithAuth('/api/incidents/export/csv', `safecity_incidents_${dateRange}.csv`);
      toast.success('Incident CSV exported');
    } catch (err: any) {
      toast.error(err?.message || 'CSV export failed');
    }
  };

  const resolutionRate =
    summary && summary.total_incidents > 0
      ? Math.round((summary.resolved_incidents / summary.total_incidents) * 100)
      : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white">Operational & AI Analytics</h1>
          <p className="text-gray-400 text-sm mt-1">
            Real-time SQL incident telemetry, facility comparisons, and Nemotron usage ledger
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex bg-surface border border-gray-800 rounded-lg p-1">
            {(['1d', '7d', '30d'] as DateRange[]).map((range) => (
              <button
                key={range}
                onClick={() => setDateRange(range)}
                className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  dateRange === range
                    ? 'bg-primary-500 text-secondary-900'
                    : 'text-gray-400 hover:text-white'
                }`}
              >
                {range === '1d' ? '24h' : range === '7d' ? '7 Days' : '30 Days'}
              </button>
            ))}
          </div>

          <Button variant="secondary" size="sm" onClick={handleExportCsv}>
            <Download className="w-4 h-4 mr-1" />
            Export CSV
          </Button>
        </div>
      </div>

      {/* Primary KPI Row */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-gray-400 text-xs">Incidents ({dateRange})</p>
              <p className="text-2xl font-heading font-bold text-white mt-1">
                {loading ? '—' : summary?.total_incidents ?? 0}
              </p>
              <p className="text-xs text-gray-500 mt-1">
                All time: {summary?.all_time_incidents ?? 0}
              </p>
            </div>
            <div className="w-10 h-10 rounded-lg bg-accent-red/20 flex items-center justify-center">
              <AlertTriangle className="w-5 h-5 text-accent-red" />
            </div>
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-gray-400 text-xs">Resolved / Verified</p>
              <p className="text-2xl font-heading font-bold text-accent-green mt-1">
                {summary?.resolved_incidents ?? 0}
              </p>
              <p className="text-xs text-gray-500 mt-1">
                {resolutionRate}% resolved • {summary?.false_positives ?? 0} false positives
              </p>
            </div>
            <div className="w-10 h-10 rounded-lg bg-accent-green/20 flex items-center justify-center">
              <CheckCircle2 className="w-5 h-5 text-accent-green" />
            </div>
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-gray-400 text-xs">Cameras & Active Rules</p>
              <p className="text-2xl font-heading font-bold text-white mt-1">
                {summary?.active_cameras ?? 0} / {summary?.total_cameras ?? 0}
              </p>
              <p className="text-xs text-gray-500 mt-1">
                {summary?.enabled_rules ?? 0} active safety rules
              </p>
            </div>
            <div className="w-10 h-10 rounded-lg bg-primary-500/20 flex items-center justify-center">
              <Camera className="w-5 h-5 text-primary-500" />
            </div>
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-gray-400 text-xs">AI Usage & Cache</p>
              <p className="text-2xl font-heading font-bold text-white mt-1">
                {(usage?.total_tokens ?? 0).toLocaleString()} tok
              </p>
              <p className="text-xs text-gray-500 mt-1">
                Est. ${(usage?.estimated_cost_usd ?? 0).toFixed(4)} • {usage?.cache_hit_rate ?? 0}% cache
              </p>
            </div>
            <div className="w-10 h-10 rounded-lg bg-accent-yellow/20 flex items-center justify-center">
              <DollarSign className="w-5 h-5 text-accent-yellow" />
            </div>
          </div>
        </Card>
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="lg:col-span-2">
          <h3 className="text-base font-semibold text-white mb-4">Daily Incident Trend</h3>
          <div className="h-72">
            {trendData.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={trendData}>
                  <defs>
                    <linearGradient id="trendGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#00F2FF" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#00F2FF" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                  <XAxis dataKey="day" stroke="#64748B" fontSize={12} />
                  <YAxis stroke="#64748B" fontSize={12} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0F172A',
                      border: '1px solid #334155',
                      borderRadius: '8px',
                    }}
                  />
                  <Area type="monotone" dataKey="incidents" stroke="#00F2FF" fill="url(#trendGrad)" />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-sm text-gray-500">
                No incidents recorded in this time window yet.
              </div>
            )}
          </div>
        </Card>

        <Card>
          <h3 className="text-base font-semibold text-white mb-4">Severity Distribution</h3>
          <div className="h-64">
            {severities.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={severities} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80}>
                    {severities.map((entry, idx) => (
                      <Cell key={idx} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-sm text-gray-500">
                No severity samples yet.
              </div>
            )}
          </div>
        </Card>
      </div>

      {/* Facility Comparison & Event Types */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <h3 className="text-base font-semibold text-white mb-4 flex items-center gap-2">
            <Building2 className="w-4 h-4 text-primary-500" /> Facility Incident Comparison
          </h3>
          <div className="space-y-3">
            {(summary?.facility_comparison || []).map((site) => (
              <div
                key={site.site_name}
                className="p-3 rounded-lg bg-secondary-900/60 border border-gray-800 flex items-center justify-between text-xs"
              >
                <div>
                  <p className="text-sm font-semibold text-white">{site.site_name}</p>
                  <p className="text-gray-400">
                    Resolved: {site.resolved} • False Positive: {site.false_positive}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge variant="info">{site.total_incidents} total</Badge>
                  {site.critical > 0 && <Badge variant="error">{site.critical} critical</Badge>}
                </div>
              </div>
            ))}
            {(summary?.facility_comparison || []).length === 0 && (
              <p className="text-sm text-gray-500">No facility incidents in selected range.</p>
            )}
          </div>
        </Card>

        <Card>
          <h3 className="text-base font-semibold text-white mb-4">Incidents by Event Type</h3>
          <div className="h-64">
            {eventTypes.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={eventTypes} layout="vertical">
                  <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                  <XAxis type="number" stroke="#64748B" fontSize={12} allowDecimals={false} />
                  <YAxis type="category" dataKey="type" stroke="#64748B" fontSize={11} width={130} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0F172A',
                      border: '1px solid #334155',
                      borderRadius: '8px',
                    }}
                  />
                  <Bar dataKey="count" fill="#00F2FF" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-sm text-gray-500">
                No event types recorded yet.
              </div>
            )}
          </div>
        </Card>
      </div>

      {/* Circuit Breaker Telemetry */}
      {usage?.circuits && (
        <Card className="p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-xs font-semibold text-white flex items-center gap-2">
              <Cpu className="w-4 h-4 text-primary-500" /> AI Provider Circuit Breakers
            </span>
            <div className="flex flex-wrap gap-2">
              {Object.entries(usage.circuits).map(([prov, info]) => (
                <Badge
                  key={prov}
                  variant={info.state === 'closed' ? 'success' : info.state === 'half_open' ? 'warning' : 'error'}
                >
                  <ShieldCheck className="w-3 h-3 mr-1" />
                  {prov}: {info.state} (failures={info.consecutive_failures})
                </Badge>
              ))}
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}
