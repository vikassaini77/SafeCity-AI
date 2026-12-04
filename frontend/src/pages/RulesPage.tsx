import React, { useEffect, useState } from 'react';
import {
  ShieldAlert,
  Plus,
  Trash2,
  Play,
  Power,
  RotateCcw,
  History,
  Cpu,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Badge, Button, Input, ProtectedImage } from '../components/ui';
import { fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';
import type { AlertSeverity, BackendCamera, DetectionPluginInfo, SafetyRule } from '../types';

const RULE_TYPES = [
  { value: 'restricted_zone', label: 'Restricted Zone Intrusion (Polygon)', mode: 'polygon' },
  { value: 'unauthorized_zone', label: 'Unauthorized Zone Entry (Polygon)', mode: 'polygon' },
  { value: 'blocked_exit', label: 'Blocked Emergency Exit (Polygon)', mode: 'polygon' },
  { value: 'line_crossing', label: 'Line-Crossing Tripwire (2 Points)', mode: 'line' },
  { value: 'forklift_proximity', label: 'Forklift-Pedestrian Proximity', mode: 'none' },
  { value: 'worker_fall', label: 'Worker Fall Detection (Experimental)', mode: 'none' },
  { value: 'violence_detection', label: 'Physical Altercation', mode: 'none' },
  { value: 'unattended_object', label: 'Unattended Object', mode: 'none' },
];

export default function RulesPage() {
  const { activeOrgId } = useAuthStore();
  const [cameras, setCameras] = useState<BackendCamera[]>([]);
  const [rules, setRules] = useState<SafetyRule[]>([]);
  const [plugins, setPlugins] = useState<DetectionPluginInfo[]>([]);
  const [loading, setLoading] = useState(true);

  const [selectedCameraId, setSelectedCameraId] = useState('cam-main');
  const [name, setName] = useState('Loading Bay Restricted Zone');
  const [ruleType, setRuleType] = useState('restricted_zone');
  const [points, setPoints] = useState<[number, number][]>([
    [0.2, 0.25],
    [0.75, 0.25],
    [0.75, 0.8],
    [0.2, 0.8],
  ]);
  const [minDuration, setMinDuration] = useState(2);
  const [confidence, setConfidence] = useState(0.45);
  const [scheduleMode, setScheduleMode] = useState<'always' | 'working_hours' | 'after_hours'>('always');
  const [severity, setSeverity] = useState<AlertSeverity>('high');
  const [classesInput, setClassesInput] = useState('person');
  const [recipientsInput, setRecipientsInput] = useState('safety-ops@facility.local');
  const [historyItems, setHistoryItems] = useState<any[]>([]);
  const [historyRuleId, setHistoryRuleId] = useState<string | null>(null);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [camData, ruleData, plugData] = await Promise.all([
        fetchWithAuth('/api/cameras'),
        fetchWithAuth('/api/rules'),
        fetchWithAuth('/api/detection/plugins'),
      ]);
      const camList: BackendCamera[] = camData.cameras || [];
      setCameras(camList);
      if (camList.length > 0 && !camList.some((c) => c.id === selectedCameraId)) {
        setSelectedCameraId(camList[0].id);
      }
      setRules(ruleData.rules || []);
      setPlugins(plugData.plugins || []);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to load rules & plugins');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [activeOrgId]);

  const currentMode = RULE_TYPES.find((r) => r.value === ruleType)?.mode || 'none';

  const handleCanvasClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (currentMode === 'none') return;
    const rect = e.currentTarget.getBoundingClientRect();
    const nx = Number(((e.clientX - rect.left) / rect.width).toFixed(3));
    const ny = Number(((e.clientY - rect.top) / rect.height).toFixed(3));
    if (currentMode === 'line') {
      setPoints((prev) => (prev.length >= 2 ? [[nx, ny]] : [...prev, [nx, ny]]));
    } else {
      setPoints((prev) => [...prev, [nx, ny]]);
    }
  };

  const handleCreateRule = async () => {
    if (!name.trim()) {
      toast.error('Rule name is required');
      return;
    }
    if (currentMode === 'polygon' && points.length < 3) {
      toast.error('Click at least 3 points on the camera view for a polygon zone');
      return;
    }
    if (currentMode === 'line' && points.length < 2) {
      toast.error('Click 2 endpoints on the camera view for a tripwire');
      return;
    }

    const geometry =
      currentMode === 'line'
        ? { line: points.slice(0, 2), direction: 'any' }
        : currentMode === 'polygon'
        ? { points }
        : {};

    try {
      const data = await fetchWithAuth('/api/rules', {
        method: 'POST',
        body: JSON.stringify({
          camera_id: selectedCameraId,
          name: name.trim(),
          rule_type: ruleType,
          geometry,
          classes: classesInput
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
          min_duration_seconds: minDuration,
          confidence_threshold: confidence,
          schedule: { mode: scheduleMode },
          severity,
          recipients: recipientsInput
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
        }),
      });
      toast.success(`Rule "${data.rule.name}" created (v${data.rule.version})`);
      loadAll();
    } catch (err: any) {
      toast.error(err?.message || 'Unable to create rule');
    }
  };

  const handleToggleRule = async (rule: SafetyRule) => {
    try {
      await fetchWithAuth(`/api/rules/${rule.id}/toggle?enabled=${!rule.enabled}`, {
        method: 'POST',
      });
      toast.success(rule.enabled ? 'Rule disabled' : 'Rule enabled');
      loadAll();
    } catch (err: any) {
      toast.error(err?.message || 'Unable to toggle rule');
    }
  };

  const handleTestRule = async (rule: SafetyRule) => {
    try {
      const data = await fetchWithAuth(`/api/rules/${rule.id}/test`, {
        method: 'POST',
        body: JSON.stringify({
          detections: [{ label: rule.classes[0] || 'person', confidence: 0.9, bbox: [280, 140, 340, 300], track_id: 1 }],
          simulated_duration_seconds: Math.max(1, rule.min_duration_seconds + 0.5),
        }),
      });
      if (data.triggered) {
        toast.success(`Rule "${rule.name}" triggered (${data.events[0]?.event_type})`);
      } else {
        toast(data.reason || 'Rule evaluated cleanly (no trigger for sample)', { icon: 'ℹ️' });
      }
    } catch (err: any) {
      toast.error(err?.message || 'Test failed');
    }
  };

  const handleViewHistory = async (ruleId: string) => {
    try {
      const data = await fetchWithAuth(`/api/rules/${ruleId}/history`);
      setHistoryRuleId(ruleId);
      setHistoryItems(data.history || []);
    } catch {
      toast.error('Failed to fetch rule audit history');
    }
  };

  const handleDeleteRule = async (ruleId: string) => {
    try {
      await fetchWithAuth(`/api/rules/${ruleId}`, { method: 'DELETE' });
      toast.success('Rule deleted');
      loadAll();
    } catch {
      toast.error('Failed to delete rule');
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-heading font-bold text-white flex items-center gap-2">
          <ShieldAlert className="w-6 h-6 text-primary-500" />
          No-Code Safety Rule Builder
        </h1>
        <p className="text-gray-400 text-sm mt-1">
          Draw restricted zones or tripwires over camera views, set shift schedules, and test rules
        </p>
      </div>

      {/* Visual Builder */}
      <div className="grid lg:grid-cols-5 gap-6">
        <Card className="lg:col-span-3 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Interactive Zone / Tripwire Canvas ({points.length} points)
            </h2>
            <Button size="sm" variant="ghost" onClick={() => setPoints([])}>
              <RotateCcw className="w-3.5 h-3.5 mr-1" />
              Clear Points
            </Button>
          </div>

          <div className="relative aspect-video rounded-xl overflow-hidden border border-gray-700 bg-secondary-900">
            <ProtectedImage
              srcPath={selectedCameraId ? `/api/cameras/${selectedCameraId}/snapshot` : null}
              alt="Camera calibration view"
              className="w-full h-full object-cover opacity-70"
            />
            <div className="absolute inset-0 pointer-events-none bg-[radial-gradient(circle_at_center,rgba(0,242,255,0.06),transparent)]" />
            <svg
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              onClick={handleCanvasClick}
              className="absolute inset-0 w-full h-full cursor-crosshair"
            >
              {currentMode === 'polygon' && points.length >= 3 && (
                <polygon
                  points={points.map(([x, y]) => `${x * 100},${y * 100}`).join(' ')}
                  fill="rgba(0, 242, 255, 0.18)"
                  stroke="#00F2FF"
                  strokeWidth="0.6"
                />
              )}
              {currentMode === 'line' && points.length === 2 && (
                <line
                  x1={points[0][0] * 100}
                  y1={points[0][1] * 100}
                  x2={points[1][0] * 100}
                  y2={points[1][1] * 100}
                  stroke="#FF3B3B"
                  strokeWidth="0.9"
                />
              )}
              {points.map(([x, y], idx) => (
                <circle key={idx} cx={x * 100} cy={y * 100} r="1.4" fill="#00F2FF" />
              ))}
            </svg>
            <div className="absolute bottom-2 left-2 px-2.5 py-1 rounded bg-black/75 text-[11px] font-mono text-gray-300">
              {currentMode === 'none'
                ? 'Geometry optional for this rule type'
                : `Click canvas to add ${currentMode === 'line' ? '2 tripwire points' : 'polygon vertices'}`}
            </div>
          </div>
        </Card>

        <Card className="lg:col-span-2 space-y-3">
          <Input label="Rule Name" value={name} onChange={(e) => setName(e.target.value)} />

          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1">Camera</label>
            <select
              value={selectedCameraId}
              onChange={(e) => setSelectedCameraId(e.target.value)}
              className="w-full px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
            >
              {cameras.length === 0 && <option value="cam-main">cam-main (Default)</option>}
              {cameras.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.site_name})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1">Detection Rule Type</label>
            <select
              value={ruleType}
              onChange={(e) => setRuleType(e.target.value)}
              className="w-full px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
            >
              {RULE_TYPES.map((rt) => (
                <option key={rt.value} value={rt.value}>
                  {rt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1">Schedule</label>
              <select
                value={scheduleMode}
                onChange={(e) => setScheduleMode(e.target.value as any)}
                className="w-full px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
              >
                <option value="always">24/7 Always</option>
                <option value="working_hours">Working Hours (08–18)</option>
                <option value="after_hours">After Hours / Nights</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1">Severity</label>
              <select
                value={severity}
                onChange={(e) => setSeverity(e.target.value as AlertSeverity)}
                className="w-full px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Input
              label="Min Duration (sec)"
              type="number"
              value={String(minDuration)}
              onChange={(e) => setMinDuration(Number(e.target.value))}
            />
            <Input
              label="Confidence (0.1–0.99)"
              type="number"
              value={String(confidence)}
              onChange={(e) => setConfidence(Number(e.target.value))}
            />
          </div>

          <Input
            label="Object Classes (comma-separated)"
            value={classesInput}
            onChange={(e) => setClassesInput(e.target.value)}
          />
          <Input
            label="Recipients"
            value={recipientsInput}
            onChange={(e) => setRecipientsInput(e.target.value)}
          />

          <Button className="w-full" onClick={handleCreateRule}>
            <Plus className="w-4 h-4 mr-1.5" />
            Save Safety Rule
          </Button>
        </Card>
      </div>

      {/* Active Rules List */}
      <Card>
        <h3 className="text-lg font-heading font-bold text-white mb-4">
          Configured Safety Rules ({rules.length})
        </h3>
        {!loading && rules.length === 0 ? (
          <p className="text-sm text-gray-500">No safety rules configured yet.</p>
        ) : (
          <div className="space-y-3">
            {rules.map((r) => (
              <div
                key={r.id}
                className="p-3 rounded-xl bg-secondary-900/40 border border-gray-800 flex flex-wrap items-center justify-between gap-3"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-white">{r.name}</span>
                    <Badge variant={r.severity as any} size="sm">{r.severity.toUpperCase()}</Badge>
                    <Badge variant={r.enabled ? 'success' : 'default'} size="sm">
                      {r.enabled ? 'Active' : 'Disabled'}
                    </Badge>
                    <span className="text-xs font-mono text-gray-500">v{r.version}</span>
                  </div>
                  <p className="text-xs text-gray-400 mt-1">
                    {r.camera_id} · {r.rule_type} · schedule: {r.schedule.mode} · min {r.min_duration_seconds}s
                  </p>
                </div>

                <div className="flex items-center gap-1.5">
                  <Button size="sm" variant="secondary" onClick={() => handleTestRule(r)}>
                    <Play className="w-3.5 h-3.5 mr-1" />
                    Test
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => handleViewHistory(r.id)}>
                    <History className="w-3.5 h-3.5" />
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => handleToggleRule(r)}>
                    <Power className={`w-3.5 h-3.5 ${r.enabled ? 'text-accent-green' : 'text-gray-500'}`} />
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => handleDeleteRule(r.id)}>
                    <Trash2 className="w-3.5 h-3.5 text-accent-red" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      {historyRuleId && (
        <Card>
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-bold text-white">Rule Audit History ({historyRuleId})</h3>
            <Button size="sm" variant="ghost" onClick={() => setHistoryRuleId(null)}>
              Close
            </Button>
          </div>
          <div className="space-y-2 text-xs">
            {historyItems.map((h) => (
              <div key={h.id} className="p-2 rounded bg-secondary-900/50 border border-gray-800 flex justify-between">
                <span className="text-gray-200 font-mono">
                  v{h.version} · {h.action} by {h.actor}
                </span>
                <span className="text-gray-500">{h.created_at}</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Detection Plugin Capability Matrix */}
      <Card>
        <h3 className="text-lg font-heading font-bold text-white mb-3 flex items-center gap-2">
          <Cpu className="w-5 h-5 text-primary-500" />
          CV Detection Plugin Availability
        </h3>
        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-3">
          {plugins.map((p) => (
            <div key={p.plugin_id} className="p-3 rounded-lg bg-secondary-900/40 border border-gray-800">
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className="text-sm font-medium text-white truncate">{p.display_name}</span>
                <Badge
                  variant={p.availability === 'active' ? 'success' : p.availability === 'experimental' ? 'warning' : 'error'}
                  size="sm"
                >
                  {p.availability}
                </Badge>
              </div>
              <p className="text-[11px] text-gray-400">{p.availability_note || p.category}</p>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
