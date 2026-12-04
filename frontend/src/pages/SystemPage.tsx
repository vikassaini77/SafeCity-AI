import React, { useEffect, useState } from 'react';
import {
  Activity,
  Cpu,
  HardDrive,
  Wifi,
  Server,
  RefreshCw,
  CheckCircle,
  AlertTriangle,
  XCircle,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Badge, Button } from '../components/ui';
import { MetricGauge } from '../components/dashboard';
import { fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';

interface EdgeGatewayItem {
  id: string;
  name: string;
  site_name: string;
  gateway_version: string;
  runtime_backend: string;
  status: 'online' | 'offline' | 'degraded';
  queue_depth: number;
  cameras_count: number;
  cpu_pct: number;
  ram_pct: number;
  gpu_name?: string | null;
  last_heartbeat_at: string;
}

interface SystemHealthPayload {
  hardware: {
    os: string;
    arch: string;
    cpu_cores: number;
    cpu_pct: number;
    ram_total_gb: number;
    ram_pct: number;
    cuda_available: boolean;
    gpu_name?: string | null;
    gpu_vram_gb?: number;
    onnx_providers: string[];
    tensorrt_available: boolean;
    recommended_runtime: string;
  };
  active_cameras: number;
  total_cameras: number;
  websocket_connections: number;
  incident_queue: {
    enqueued: number;
    processed: number;
    queue_depth: number;
    max_queue_size: number;
    running: boolean;
  };
  edge_gateways: EdgeGatewayItem[];
}

interface AiInferenceEvent {
  id: number;
  provider: string;
  requested_model: string;
  returned_model: string;
  request_id?: string | null;
  operation: string;
  latency_ms: number;
  total_tokens: number;
  status: string;
  fallback_used: boolean;
  error_category?: string | null;
  cached: boolean;
  timestamp: string;
}

interface SystemAiStatusPayload {
  active_provider: string;
  active_model: string;
  nvidia_configured: boolean;
  nvidia_operational: boolean;
  connectivity_status: string;
  last_successful_inference_at?: string | null;
  total_requests: number;
  total_successful_requests: number;
  total_failed_requests: number;
  success_rate_pct: number;
  avg_latency_ms: number;
  fallback_enabled: boolean;
  fallback_providers: string[];
  text_supported: boolean;
  multimodal_supported: boolean;
  recent_inference_events: AiInferenceEvent[];
}

export default function SystemPage() {
  const { activeOrgId } = useAuthStore();
  const [health, setHealth] = useState<SystemHealthPayload | null>(null);
  const [aiStatus, setAiStatus] = useState<SystemAiStatusPayload | null>(null);
  const [aiStatusRestricted, setAiStatusRestricted] = useState(false);
  const [lastUpdate, setLastUpdate] = useState(new Date());
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [loading, setLoading] = useState(true);

  const loadHealth = async () => {
    try {
      const [healthRes, aiRes] = await Promise.allSettled([
        fetchWithAuth('/api/system/health'),
        fetchWithAuth('/api/system/ai-status'),
      ]);
      if (healthRes.status === 'fulfilled') {
        setHealth(healthRes.value);
      } else {
        throw healthRes.reason;
      }
      if (aiRes.status === 'fulfilled') {
        setAiStatus(aiRes.value);
        setAiStatusRestricted(false);
      } else {
        const msg = String(aiRes.reason?.message || '');
        if (msg.includes('403') || msg.toLowerCase().includes('permission')) {
          setAiStatusRestricted(true);
        }
      }
      setLastUpdate(new Date());
    } catch (err: any) {
      toast.error(err?.message || 'Unable to load system health');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadHealth();
  }, [activeOrgId]);

  useEffect(() => {
    if (!autoRefresh) return;
    const interval = setInterval(() => {
      loadHealth();
    }, 5000);
    return () => clearInterval(interval);
  }, [autoRefresh, activeOrgId]);

  const hw = health?.hardware;

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white">System & Edge Gateway Health</h1>
          <p className="text-gray-400 text-sm mt-1">
            Live hardware runtime detection, queue telemetry, and connected hybrid Edge AI nodes
          </p>
        </div>

        <div className="flex items-center gap-4">
          <label className="flex items-center gap-2 text-sm text-gray-400 cursor-pointer">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="w-4 h-4 rounded border-gray-600 bg-secondary-900 text-primary-500"
            />
            Auto-refresh (5s)
          </label>
          <span className="text-xs text-gray-500 font-mono">
            Updated: {lastUpdate.toLocaleTimeString()}
          </span>
          <Button variant="secondary" size="sm" onClick={loadHealth} isLoading={loading}>
            <RefreshCw className="w-4 h-4 mr-1" />
            Refresh
          </Button>
        </div>
      </div>

      {/* Hardware & Runtime Gauges */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
        <MetricGauge label="Host CPU Usage" value={Math.round(hw?.cpu_pct ?? 0)} />
        <MetricGauge
          label="Host Memory Usage"
          value={Math.round(hw?.ram_pct ?? 0)}
          color={((hw?.ram_pct ?? 0) > 85 ? 'red' : 'cyan') as any}
        />

        <Card>
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs text-gray-400">Inference Runtime</span>
            <Cpu className="w-4 h-4 text-primary-500" />
          </div>
          <p className="text-lg font-mono font-bold text-white">
            {hw?.recommended_runtime || 'detecting...'}
          </p>
          <p className="text-xs text-gray-400 mt-1">
            {hw?.gpu_name ? `${hw.gpu_name} (${hw.gpu_vram_gb} GB)` : `${hw?.cpu_cores ?? 0} CPU cores • ${hw?.ram_total_gb ?? 0} GB RAM`}
          </p>
        </Card>

        <Card>
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs text-gray-400">Streams & WebSockets</span>
            <Wifi className="w-4 h-4 text-accent-green" />
          </div>
          <p className="text-lg font-mono font-bold text-white">
            {health?.active_cameras ?? 0} / {health?.total_cameras ?? 0} cams
          </p>
          <p className="text-xs text-gray-400 mt-1">
            {health?.websocket_connections ?? 0} tenant WS clients • Queue: {health?.incident_queue?.queue_depth ?? 0}/{health?.incident_queue?.max_queue_size ?? 32}
          </p>
        </Card>
      </div>

      {/* Runtime Capabilities */}
      {hw && (
        <Card className="p-4 flex flex-wrap items-center gap-3 text-xs">
          <span className="text-gray-400 font-semibold">Detected Accelerators:</span>
          <Badge variant={hw.cuda_available ? 'success' : 'default'}>
            CUDA: {hw.cuda_available ? 'Available' : 'CPU Fallback'}
          </Badge>
          <Badge variant={hw.tensorrt_available ? 'success' : 'default'}>
            TensorRT: {hw.tensorrt_available ? 'Available' : 'Not Installed'}
          </Badge>
          <Badge variant={hw.onnx_providers.length > 0 ? 'info' : 'default'}>
            ONNX Providers: {hw.onnx_providers.length > 0 ? hw.onnx_providers.join(', ') : 'None'}
          </Badge>
          <Badge variant="default">
            OS: {hw.os} ({hw.arch})
          </Badge>
        </Card>
      )}

      {/* AI Provider & Model Runtime Transparency */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-white flex items-center gap-2">
              <Activity className="w-5 h-5 text-primary-500" />
              AI Provider & Model Runtime Status
            </h2>
            <p className="text-xs text-gray-400 mt-0.5">
              Live backend provider telemetry (secret keys redacted)
            </p>
          </div>
          {aiStatus &&
            aiStatus.active_provider === 'nvidia' &&
            aiStatus.nvidia_configured &&
            aiStatus.connectivity_status !== 'unconfigured' && (
              <Badge variant={aiStatus.connectivity_status === 'operational' ? 'success' : 'info'}>
                NVIDIA Nemotron Active
              </Badge>
            )}
        </div>

        {aiStatusRestricted && !aiStatus ? (
          <div className="p-4 rounded-lg bg-secondary-900/50 border border-gray-800 text-xs text-gray-400">
            Detailed AI runtime status requires an administrator role (org_owner, org_admin, or platform_super_admin).
          </div>
        ) : aiStatus ? (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-sm">
              <div className="p-3 rounded-lg bg-secondary-900/60 border border-gray-800">
                <div className="text-xs text-gray-400">Active Provider & Model</div>
                <div className="font-mono font-semibold text-white mt-1 uppercase">
                  {aiStatus.active_provider}
                </div>
                <div className="text-xs font-mono text-primary-400 truncate" title={aiStatus.active_model}>
                  {aiStatus.active_model}
                </div>
              </div>

              <div className="p-3 rounded-lg bg-secondary-900/60 border border-gray-800">
                <div className="text-xs text-gray-400">Connection & Last Inference</div>
                <div className="mt-1">
                  <Badge
                    variant={
                      aiStatus.connectivity_status === 'operational'
                        ? 'success'
                        : aiStatus.connectivity_status === 'degraded'
                        ? 'error'
                        : 'warning'
                    }
                  >
                    {aiStatus.connectivity_status}
                  </Badge>
                </div>
                <div className="text-xs text-gray-400 mt-1">
                  {aiStatus.last_successful_inference_at
                    ? `Last OK: ${new Date(aiStatus.last_successful_inference_at).toLocaleTimeString()}`
                    : 'No live inference recorded yet'}
                </div>
              </div>

              <div className="p-3 rounded-lg bg-secondary-900/60 border border-gray-800">
                <div className="text-xs text-gray-400">Success Rate & Latency</div>
                <div className="font-mono font-semibold text-white mt-1">
                  {aiStatus.total_requests > 0
                    ? `${aiStatus.success_rate_pct}% (${aiStatus.total_successful_requests}/${aiStatus.total_requests})`
                    : 'No calls yet'}
                </div>
                <div className="text-xs text-gray-400 mt-1 font-mono">
                  Avg Latency: {aiStatus.avg_latency_ms} ms
                </div>
              </div>

              <div className="p-3 rounded-lg bg-secondary-900/60 border border-gray-800">
                <div className="text-xs text-gray-400">Fallback & Modalities</div>
                <div className="flex flex-wrap gap-1.5 mt-1">
                  <Badge variant={aiStatus.text_supported ? 'success' : 'default'}>
                    Text: {aiStatus.text_supported ? 'On' : 'Off'}
                  </Badge>
                  <Badge variant={aiStatus.multimodal_supported ? 'success' : 'default'}>
                    Vision: {aiStatus.multimodal_supported ? 'On' : 'Off'}
                  </Badge>
                </div>
                <div className="text-xs text-gray-400 mt-1">
                  Fallback:{' '}
                  {aiStatus.fallback_enabled
                    ? `Authorized (${aiStatus.fallback_providers.join(', ') || 'none'})`
                    : 'Disabled'}
                </div>
              </div>
            </div>

            {aiStatus.recent_inference_events.length > 0 && (
              <div className="overflow-x-auto border border-gray-800 rounded-lg">
                <table className="w-full text-left text-xs">
                  <thead className="bg-secondary-900/80 text-gray-400 uppercase">
                    <tr>
                      <th className="px-3 py-2">Provider</th>
                      <th className="px-3 py-2">Requested → Returned Model</th>
                      <th className="px-3 py-2">Request ID</th>
                      <th className="px-3 py-2">Status</th>
                      <th className="px-3 py-2">Latency</th>
                      <th className="px-3 py-2">Tokens</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-800 text-gray-300 font-mono">
                    {aiStatus.recent_inference_events.slice(0, 8).map((ev) => (
                      <tr key={ev.id}>
                        <td className="px-3 py-2">{ev.provider}{ev.fallback_used ? ' (fallback)' : ''}</td>
                        <td className="px-3 py-2">
                          {ev.requested_model}
                          {ev.returned_model && ev.returned_model !== ev.requested_model
                            ? ` → ${ev.returned_model}`
                            : ''}
                        </td>
                        <td className="px-3 py-2">{ev.request_id || '—'}</td>
                        <td className="px-3 py-2">
                          {ev.status}
                          {ev.error_category ? ` (${ev.error_category})` : ''}
                        </td>
                        <td className="px-3 py-2">{ev.latency_ms} ms</td>
                        <td className="px-3 py-2">{ev.total_tokens}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        ) : (
          <div className="text-xs text-gray-500">Loading live AI provider status...</div>
        )}
      </Card>

      {/* Edge Gateways */}
      <Card>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold text-white flex items-center gap-2">
            <Server className="w-5 h-5 text-primary-500" />
            Connected Edge AI Gateways ({health?.edge_gateways?.length ?? 0})
          </h2>
          <Badge variant="info">Idempotent Offline Spool Sync Enabled</Badge>
        </div>

        <div className="space-y-3">
          {(health?.edge_gateways || []).map((gw) => (
            <div
              key={gw.id}
              className="p-4 rounded-xl bg-secondary-900/50 border border-gray-800 flex flex-col md:flex-row md:items-center justify-between gap-4"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  {gw.status === 'online' ? (
                    <CheckCircle className="w-4 h-4 text-accent-green" />
                  ) : gw.status === 'degraded' ? (
                    <AlertTriangle className="w-4 h-4 text-accent-yellow" />
                  ) : (
                    <XCircle className="w-4 h-4 text-accent-red" />
                  )}
                  <span className="font-semibold text-white">{gw.name}</span>
                  <span className="text-xs font-mono text-gray-500">({gw.id})</span>
                  <Badge variant={gw.status === 'online' ? 'success' : gw.status === 'degraded' ? 'warning' : 'error'}>
                    {gw.status}
                  </Badge>
                </div>
                <p className="text-xs text-gray-400">
                  Site: {gw.site_name} • Runtime: {gw.runtime_backend} • Version: {gw.gateway_version}
                  {gw.gpu_name ? ` • GPU: ${gw.gpu_name}` : ''}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-4 text-xs font-mono text-gray-300">
                <span>Cams: {gw.cameras_count}</span>
                <span>Spool Queue: {gw.queue_depth}</span>
                <span>CPU: {gw.cpu_pct.toFixed(0)}%</span>
                <span>RAM: {gw.ram_pct.toFixed(0)}%</span>
                <span className="text-gray-500">
                  Heartbeat: {new Date(gw.last_heartbeat_at).toLocaleTimeString()}
                </span>
              </div>
            </div>
          ))}

          {(health?.edge_gateways || []).length === 0 && (
            <div className="py-8 text-center text-sm text-gray-500">
              No external Edge Gateways have sent a heartbeat to this organization yet.
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
