import React, { useEffect, useState } from 'react';
import { Video, AlertTriangle, Zap, Activity, ChevronRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Card, Badge, LiveBadge } from '../components/ui';
import { KPICard, CameraFeed, AlertFeed, VideoUpload, IncidentIntelligencePanel } from '../components/dashboard';
import { fetchWithAuth } from '../lib/api';
import { useAppStore, useAuthStore } from '../store';
import type { Camera } from '../types';
import { XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Area, AreaChart } from 'recharts';

export default function DashboardPage() {
  const { alerts } = useAppStore();
  const { activeOrgId } = useAuthStore();
  const [registeredCameras, setRegisteredCameras] = useState<Camera[]>([]);
  const [summary, setSummary] = useState<any>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      fetchWithAuth('/api/cameras').catch(() => ({ cameras: [] })),
      fetchWithAuth('/api/analytics/summary?days=7').catch(() => null),
    ]).then(([camRes, sumRes]) => {
      if (!active) return;
      const mapped: Camera[] = (camRes?.cameras || []).map((c: any) => ({
        id: c.id,
        name: c.name,
        location: c.location || c.site_name || 'Main Facility',
        stream_url: c.masked_stream_url || c.stream_url || '',
        zone: c.zone || 'General',
        status: c.status || 'offline',
        sensitivity: 0.75,
        confidence_threshold: 0.5,
        owner_id: c.organization_id || 'org-default',
        created_at: c.created_at || '',
        updated_at: c.updated_at || '',
      }));
      setRegisteredCameras(mapped);
      if (sumRes) setSummary(sumRes);
    });
    return () => {
      active = false;
    };
  }, [activeOrgId]);

  const onlineCameras = registeredCameras.filter((c) => c.status === 'online');
  const displayCameras = (onlineCameras.length > 0 ? onlineCameras : registeredCameras).slice(0, 4);
  const recentAlerts = alerts.slice(0, 10);

  const totalAlertsCount = summary?.total_incidents ?? alerts.length;
  const sevCounts: Record<string, number> = {
    low: summary?.by_severity?.low ?? alerts.filter((a) => a.severity === 'low').length,
    medium: summary?.by_severity?.medium ?? alerts.filter((a) => a.severity === 'medium').length,
    high: summary?.by_severity?.high ?? alerts.filter((a) => a.severity === 'high').length,
    critical: summary?.by_severity?.critical ?? alerts.filter((a) => a.severity === 'critical').length,
  };
  const trendData = (summary?.daily_trend || []).map((t: any) => ({
    timestamp: t.date,
    count: t.count,
  }));

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white">Dashboard Overview</h1>
          <p className="text-gray-400 text-sm mt-1">Monitor your facility cameras & AI safety alerts in real-time</p>
        </div>
        <div className="flex items-center gap-3">
          <LiveBadge className="ml-2" />
          <span className="text-sm text-gray-400 font-mono">
            Last updated: {new Date().toLocaleTimeString()}
          </span>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <KPICard
          title="Active Cameras"
          value={`${summary?.active_cameras ?? onlineCameras.length}/${summary?.total_cameras ?? registeredCameras.length}`}
          subtitle="Cameras streaming"
          icon={Video}
          iconColor="text-primary-500"
        />
        <KPICard
          title="Incidents (7d)"
          value={totalAlertsCount}
          subtitle="Stored incidents"
          icon={AlertTriangle}
          iconColor="text-accent-red"
        />
        <KPICard
          title="Active Rules"
          value={summary?.enabled_rules ?? 0}
          subtitle="Polygon & threshold rules"
          icon={Zap}
          iconColor="text-accent-green"
        />
        <KPICard
          title="Resolved Incidents"
          value={summary?.resolved_incidents ?? 0}
          subtitle="Operator verified"
          icon={Activity}
          iconColor="text-accent-yellow"
        />
      </div>

      {/* Main Content Grid */}
      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-heading font-bold text-white">Camera Feeds</h2>
            <Link
              to="/dashboard/cameras"
              className="flex items-center gap-1 text-sm text-primary-500 hover:text-primary-400 transition-colors"
            >
              Manage Cameras
              <ChevronRight className="w-4 h-4" />
            </Link>
          </div>

          {displayCameras.length > 0 ? (
            <div className="grid grid-cols-2 gap-4">
              {displayCameras.map((camera) => (
                <CameraFeed
                  key={camera.id}
                  camera={camera}
                  compact
                  alerts={alerts.filter((a) => a.camera_id === camera.id && a.status === 'active').slice(0, 3)}
                />
              ))}
            </div>
          ) : (
            <Card className="p-8 text-center space-y-3">
              <p className="text-sm text-gray-300">No cameras registered for this organization yet.</p>
              <Link to="/dashboard/onboarding" className="inline-block text-xs text-primary-400 hover:underline">
                Launch Setup Wizard to connect your first camera →
              </Link>
            </Card>
          )}
        </div>

        <div className="lg:col-span-1">
          <Card padding="none" className="h-[500px] overflow-hidden">
            <AlertFeed alerts={recentAlerts} maxItems={8} />
          </Card>
        </div>
      </div>

      <IncidentIntelligencePanel />

      {/* Analytics Row */}
      <div className="grid lg:grid-cols-2 gap-6">
        <Card>
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-lg font-heading font-bold text-white">Incident Trend (7d)</h3>
            <span className="text-sm text-gray-500">Real SQL telemetry</span>
          </div>
          <div className="h-64">
            {trendData.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={trendData}>
                  <defs>
                    <linearGradient id="colorAnomalies" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#00F2FF" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#00F2FF" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.1)" />
                  <XAxis dataKey="timestamp" stroke="#6b7280" fontSize={12} />
                  <YAxis stroke="#6b7280" fontSize={12} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#1a1a2e',
                      border: '1px solid rgba(0, 242, 255, 0.2)',
                      borderRadius: '8px',
                    }}
                  />
                  <Area type="monotone" dataKey="count" stroke="#00F2FF" strokeWidth={2} fillOpacity={1} fill="url(#colorAnomalies)" />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-xs text-gray-500">
                No trend data recorded in this window.
              </div>
            )}
          </div>
        </Card>

        <VideoUpload />

        <Card>
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-lg font-heading font-bold text-white">Camera Inventory Status</h3>
            <Link
              to="/dashboard/cameras"
              className="flex items-center gap-1 text-sm text-primary-500 hover:text-primary-400 transition-colors"
            >
              Manage
              <ChevronRight className="w-4 h-4" />
            </Link>
          </div>
          <div className="grid grid-cols-3 gap-3">
            {registeredCameras.slice(0, 12).map((camera) => (
              <div key={camera.id} className="flex items-center gap-2 p-2 rounded-lg bg-secondary-900/50">
                <div
                  className={`w-2 h-2 rounded-full ${
                    camera.status === 'online'
                      ? 'bg-accent-green animate-pulse'
                      : camera.status === 'offline'
                      ? 'bg-accent-red'
                      : 'bg-accent-yellow'
                  }`}
                />
                <span className="text-xs text-gray-400 truncate flex-1">{camera.name}</span>
              </div>
            ))}
            {registeredCameras.length === 0 && (
              <p className="col-span-3 text-xs text-gray-500">No cameras registered.</p>
            )}
          </div>
          <div className="mt-4 flex items-center gap-4 text-sm">
            <span className="flex items-center gap-1.5 text-accent-green">
              <div className="w-2 h-2 rounded-full bg-accent-green" />
              {registeredCameras.filter((c) => c.status === 'online').length} Online
            </span>
            <span className="flex items-center gap-1.5 text-accent-red">
              <div className="w-2 h-2 rounded-full bg-accent-red" />
              {registeredCameras.filter((c) => c.status === 'offline').length} Offline
            </span>
            <span className="flex items-center gap-1.5 text-accent-yellow">
              <div className="w-2 h-2 rounded-full bg-accent-yellow" />
              {registeredCameras.filter((c) => c.status === 'maintenance').length} Maintenance
            </span>
          </div>
        </Card>
      </div>

      {/* Severity Breakdown */}
      <Card>
        <h3 className="text-lg font-heading font-bold text-white mb-4">Alert Severity Breakdown</h3>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          {Object.entries(sevCounts).map(([severity, count]) => (
            <div
              key={severity}
              className={`p-4 rounded-lg border ${
                severity === 'low'
                  ? 'border-severity-low/30 bg-severity-low/10'
                  : severity === 'medium'
                  ? 'border-severity-medium/30 bg-severity-medium/10'
                  : severity === 'high'
                  ? 'border-severity-high/30 bg-severity-high/10'
                  : 'border-severity-critical/30 bg-severity-critical/10'
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <Badge variant={severity as any}>{severity.toUpperCase()}</Badge>
                <span className="text-2xl font-heading font-bold text-white">{count}</span>
              </div>
              <div className="text-xs text-gray-500">
                {totalAlertsCount > 0 ? ((count / totalAlertsCount) * 100).toFixed(0) : 0}% of incidents
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
