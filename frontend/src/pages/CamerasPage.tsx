import { useEffect, useState } from 'react';
import {
  Plus,
  Search,
  Trash2,
  Play,
  Pause,
  WifiOff,
  TestTube,
  Edit2,
  RefreshCw,
  Wrench,
  AlertTriangle,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Button, Badge, StatusBadge, Modal, Input } from '../components/ui';
import { fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';
import type { BackendCamera, CameraSourceType } from '../types';

export default function CamerasPage() {
  const { activeOrgId } = useAuthStore();
  const [cameras, setCameras] = useState<BackendCamera[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [selectedZone, setSelectedZone] = useState<string>('all');
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [editingCamera, setEditingCamera] = useState<BackendCamera | null>(null);
  const [testingCamera, setTestingCamera] = useState<string | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);

  const fetchCameras = async () => {
    setLoading(true);
    try {
      const data = await fetchWithAuth('/api/cameras');
      setCameras(data.cameras || []);
      setError(null);
    } catch (err: any) {
      setError(err?.message || 'Unable to load camera inventory');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchCameras();
  }, [activeOrgId]);

  const zones = ['all', ...new Set(cameras.map((c) => c.zone).filter(Boolean))];
  const filteredCameras = cameras.filter((c) => {
    const q = search.toLowerCase();
    const matchSearch =
      c.name.toLowerCase().includes(q) ||
      c.location.toLowerCase().includes(q) ||
      c.site_name.toLowerCase().includes(q);
    const matchZone = selectedZone === 'all' || c.zone === selectedZone;
    return matchSearch && matchZone;
  });

  const handleTestSavedCamera = async (cam: BackendCamera) => {
    setTestingCamera(cam.id);
    try {
      const health = await fetchWithAuth(`/api/cameras/${cam.id}/health`);
      toast.success(
        `${cam.name}: ${health.status} (${health.fps ?? 0} FPS, ${health.latency_ms ?? 0} ms)`
      );
      fetchCameras();
    } catch (err: any) {
      toast.error(err?.message || 'Connection check failed');
    } finally {
      setTestingCamera(null);
    }
  };

  const handleToggleStream = async (cam: BackendCamera) => {
    const action = cam.status === 'online' ? 'stop' : 'start';
    try {
      await fetchWithAuth(`/api/cameras/${cam.id}/${action}`, {
        method: 'POST',
      });
      toast.success(`Camera ${action === 'start' ? 'started' : 'stopped'}`);
      fetchCameras();
    } catch (err: any) {
      toast.error(err?.message || `Unable to ${action} camera`);
    }
  };

  const handleToggleMaintenance = async (cam: BackendCamera) => {
    try {
      await fetchWithAuth(`/api/cameras/${cam.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ maintenance_mode: !cam.maintenance_mode }),
      });
      toast.success(cam.maintenance_mode ? 'Maintenance mode disabled' : 'Maintenance mode enabled');
      fetchCameras();
    } catch (err: any) {
      toast.error(err?.message || 'Update failed');
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await fetchWithAuth(`/api/cameras/${id}`, { method: 'DELETE' });
      setCameras((prev) => prev.filter((c) => c.id !== id));
      setDeleteConfirm(null);
      toast.success('Camera removed');
    } catch (err: any) {
      toast.error(err?.message || 'Unable to delete camera');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white">Camera Management</h1>
          <p className="text-gray-400 text-sm mt-1">
            Register RTSP, ONVIF, NVR, USB, and demo cameras with encrypted credentials
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button variant="secondary" onClick={fetchCameras} disabled={loading}>
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
          <Button onClick={() => setIsAddModalOpen(true)}>
            <Plus className="w-4 h-4" />
            Add Camera
          </Button>
        </div>
      </div>

      {error && (
        <Card className="border-accent-red/40 bg-accent-red/10 p-4 flex items-center justify-between">
          <span className="text-sm text-accent-red flex items-center gap-2">
            <AlertTriangle className="w-4 h-4" />
            {error}
          </span>
          <Button size="sm" variant="secondary" onClick={fetchCameras}>
            Retry
          </Button>
        </Card>
      )}

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <Card padding="sm">
          <div className="text-center">
            <p className="text-2xl font-heading font-bold text-white">{cameras.length}</p>
            <p className="text-xs text-gray-500">Total Cameras</p>
          </div>
        </Card>
        <Card padding="sm">
          <div className="text-center">
            <p className="text-2xl font-heading font-bold text-accent-green">
              {cameras.filter((c) => c.status === 'online').length}
            </p>
            <p className="text-xs text-gray-500">Online</p>
          </div>
        </Card>
        <Card padding="sm">
          <div className="text-center">
            <p className="text-2xl font-heading font-bold text-accent-red">
              {cameras.filter((c) => c.status === 'offline' || c.status === 'degraded').length}
            </p>
            <p className="text-xs text-gray-500">Offline / Degraded</p>
          </div>
        </Card>
        <Card padding="sm">
          <div className="text-center">
            <p className="text-2xl font-heading font-bold text-accent-yellow">
              {cameras.filter((c) => c.maintenance_mode || c.status === 'maintenance').length}
            </p>
            <p className="text-xs text-gray-500">Maintenance</p>
          </div>
        </Card>
      </div>

      <Card>
        <div className="flex flex-col md:flex-row gap-4">
          <div className="flex-1 relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
            <input
              type="text"
              placeholder="Search cameras by name, site, or location..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-10 pr-4 py-2 bg-secondary-900/80 border border-gray-700 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-primary-500/50"
            />
          </div>
          <select
            value={selectedZone}
            onChange={(e) => setSelectedZone(e.target.value)}
            className="px-3 py-2 bg-secondary-900/80 border border-gray-700 rounded-lg text-white focus:outline-none focus:ring-2 focus:ring-primary-500/50"
          >
            {zones.map((zone) => (
              <option key={zone} value={zone}>
                {zone === 'all' ? 'All Zones' : zone}
              </option>
            ))}
          </select>
        </div>
      </Card>

      <div className="space-y-3">
        {filteredCameras.map((camera) => (
          <Card key={camera.id} className="flex flex-col lg:flex-row items-start lg:items-center gap-4 p-4">
            <div className="flex items-center gap-3 min-w-[200px]">
              <div
                className={`w-3 h-3 rounded-full shrink-0 ${
                  camera.status === 'online'
                    ? 'bg-accent-green animate-pulse'
                    : camera.status === 'maintenance'
                    ? 'bg-accent-yellow'
                    : 'bg-accent-red'
                }`}
              />
              <div>
                <p className="text-white font-medium">{camera.name}</p>
                <p className="text-xs text-gray-400">
                  {camera.site_name} · {camera.zone} · <span className="uppercase">{camera.source_type}</span>
                </p>
              </div>
            </div>

            <div className="flex-1 min-w-0">
              <p className="text-xs text-gray-400 font-mono truncate">{camera.masked_stream_url}</p>
              {camera.last_error && (
                <p className="text-xs text-accent-red truncate mt-0.5">{camera.last_error}</p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs font-mono text-gray-300">
              <StatusBadge status={camera.status === 'degraded' ? 'offline' : camera.status} />
              <Badge variant="default" size="sm">{camera.resolution}</Badge>
              <span>{camera.fps.toFixed(1)} FPS</span>
              <span>{camera.latency_ms.toFixed(0)} ms</span>
              <span>{camera.uptime_pct.toFixed(0)}% up</span>
            </div>

            <div className="flex items-center gap-1.5">
              <Button
                size="sm"
                variant="ghost"
                title="Check Health"
                onClick={() => handleTestSavedCamera(camera)}
                isLoading={testingCamera === camera.id}
              >
                <TestTube className="w-4 h-4" />
              </Button>
              <Button
                size="sm"
                variant="ghost"
                title="Toggle Maintenance"
                onClick={() => handleToggleMaintenance(camera)}
              >
                <Wrench className={`w-4 h-4 ${camera.maintenance_mode ? 'text-accent-yellow' : 'text-gray-400'}`} />
              </Button>
              <Button
                size="sm"
                variant="ghost"
                title="Edit Camera"
                onClick={() => setEditingCamera(camera)}
              >
                <Edit2 className="w-4 h-4" />
              </Button>
              <Button
                size="sm"
                variant="ghost"
                title={camera.status === 'online' ? 'Stop Stream' : 'Start Stream'}
                disabled={camera.maintenance_mode}
                onClick={() => handleToggleStream(camera)}
              >
                {camera.status === 'online' ? (
                  <Pause className="w-4 h-4 text-accent-yellow" />
                ) : (
                  <Play className="w-4 h-4 text-accent-green" />
                )}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                title="Delete Camera"
                onClick={() => setDeleteConfirm(camera.id)}
              >
                <Trash2 className="w-4 h-4 text-accent-red" />
              </Button>
            </div>
          </Card>
        ))}
      </div>

      {!loading && filteredCameras.length === 0 && (
        <Card className="text-center py-12">
          <WifiOff className="w-12 h-12 text-gray-600 mx-auto mb-4" />
          <p className="text-gray-300">No cameras registered yet</p>
          <p className="text-sm text-gray-500 mt-1">
            Add an RTSP, ONVIF, USB webcam, or authorized demo stream to begin monitoring.
          </p>
        </Card>
      )}

      <Modal
        isOpen={isAddModalOpen || !!editingCamera}
        onClose={() => {
          setIsAddModalOpen(false);
          setEditingCamera(null);
        }}
        title={editingCamera ? `Edit Camera: ${editingCamera.name}` : 'Register Camera'}
        size="lg"
      >
        <CameraForm
          camera={editingCamera}
          onSaved={() => {
            setIsAddModalOpen(false);
            setEditingCamera(null);
            fetchCameras();
          }}
          onClose={() => {
            setIsAddModalOpen(false);
            setEditingCamera(null);
          }}
        />
      </Modal>

      <Modal
        isOpen={!!deleteConfirm}
        onClose={() => setDeleteConfirm(null)}
        title="Delete Camera"
        size="sm"
      >
        <p className="text-gray-300 mb-6">
          Remove this camera and stop its isolated stream worker?
        </p>
        <div className="flex justify-end gap-3">
          <Button variant="ghost" onClick={() => setDeleteConfirm(null)}>
            Cancel
          </Button>
          <Button variant="danger" onClick={() => deleteConfirm && handleDelete(deleteConfirm)}>
            Delete
          </Button>
        </div>
      </Modal>
    </div>
  );
}

function CameraForm({
  camera,
  onSaved,
  onClose,
}: {
  camera: BackendCamera | null;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(camera?.name || '');
  const [siteName, setSiteName] = useState(camera?.site_name || 'Main Facility');
  const [cameraGroup, setCameraGroup] = useState(camera?.camera_group || 'Loading Bays');
  const [zone, setZone] = useState(camera?.zone || 'Zone A - Interior');
  const [location, setLocation] = useState(camera?.location || '');
  const [sourceType, setSourceType] = useState<CameraSourceType>(camera?.source_type || 'rtsp');
  const [streamUrl, setStreamUrl] = useState('');
  const [resolution, setResolution] = useState(camera?.resolution || '1280x720');
  const [targetFps, setTargetFps] = useState(camera?.target_fps || 10);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);

  const handleTest = async () => {
    if (!streamUrl.trim()) {
      toast.error('Enter a stream URL or device index first');
      return;
    }
    setTesting(true);
    try {
      const data = await fetchWithAuth('/api/cameras/test-connection', {
        method: 'POST',
        body: JSON.stringify({ source_type: sourceType, stream_url: streamUrl.trim() }),
      });
      if (data.reachable) {
        toast.success(`Reachable (${data.width}x${data.height}, ${data.latency_ms} ms)`);
      } else {
        toast.error(data.error || 'Stream unreachable');
      }
    } catch (err: any) {
      toast.error(err?.message || 'Connection test failed');
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    if (!name.trim() || (!camera && !streamUrl.trim())) {
      toast.error('Camera name and stream source are required');
      return;
    }
    setSaving(true);
    try {
      const payload: Record<string, any> = {
        name: name.trim(),
        site_name: siteName.trim(),
        camera_group: cameraGroup.trim(),
        zone: zone.trim(),
        location: location.trim(),
        source_type: sourceType,
        resolution,
        target_fps: targetFps,
      };
      if (streamUrl.trim()) {
        payload.stream_url = streamUrl.trim();
      }
      await fetchWithAuth(
        camera ? `/api/cameras/${camera.id}` : '/api/cameras',
        {
          method: camera ? 'PATCH' : 'POST',
          body: JSON.stringify(payload),
        }
      );
      toast.success(camera ? 'Camera updated' : 'Camera registered');
      onSaved();
    } catch (err: any) {
      toast.error(err?.message || 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid sm:grid-cols-2 gap-4">
        <Input label="Camera Name" value={name} onChange={(e) => setName(e.target.value)} />
        <Input label="Site Name" value={siteName} onChange={(e) => setSiteName(e.target.value)} />
      </div>

      <div className="grid sm:grid-cols-3 gap-4">
        <div>
          <label className="block text-sm font-medium text-gray-300 mb-1.5">Source Type</label>
          <select
            value={sourceType}
            onChange={(e) => setSourceType(e.target.value as CameraSourceType)}
            className="w-full px-3 py-2.5 bg-secondary-900/80 border border-gray-700 rounded-lg text-white"
          >
            <option value="rtsp">RTSP</option>
            <option value="onvif">ONVIF</option>
            <option value="ip_camera">IP Camera (HTTP)</option>
            <option value="nvr">NVR Channel</option>
            <option value="usb">USB Webcam Index</option>
            <option value="demo">Authorized Demo</option>
          </select>
        </div>
        <Input label="Group" value={cameraGroup} onChange={(e) => setCameraGroup(e.target.value)} />
        <Input label="Zone" value={zone} onChange={(e) => setZone(e.target.value)} />
      </div>

      <Input
        label={camera ? 'Stream URL (leave blank to keep encrypted URL)' : 'Stream URL / Device Index'}
        value={streamUrl}
        onChange={(e) => setStreamUrl(e.target.value)}
        placeholder={sourceType === 'usb' ? '0' : sourceType === 'demo' ? '/safecity_demo.html' : 'rtsp://user:pass@10.0.0.15:554/stream1'}
      />

      <div className="grid sm:grid-cols-3 gap-4">
        <Input label="Location" value={location} onChange={(e) => setLocation(e.target.value)} />
        <div>
          <label className="block text-sm font-medium text-gray-300 mb-1.5">Resolution</label>
          <select
            value={resolution}
            onChange={(e) => setResolution(e.target.value)}
            className="w-full px-3 py-2.5 bg-secondary-900/80 border border-gray-700 rounded-lg text-white"
          >
            <option value="640x480">640x480</option>
            <option value="1280x720">1280x720</option>
            <option value="1920x1080">1920x1080</option>
          </select>
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-300 mb-1.5">
            Sample FPS ({targetFps})
          </label>
          <input
            type="range"
            min="1"
            max="30"
            value={targetFps}
            onChange={(e) => setTargetFps(Number(e.target.value))}
            className="w-full mt-2"
          />
        </div>
      </div>

      <div className="flex flex-wrap justify-between gap-3 pt-4">
        <Button variant="secondary" onClick={handleTest} isLoading={testing}>
          <TestTube className="w-4 h-4 mr-1.5" />
          Test Connection
        </Button>
        <div className="flex gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={handleSave} isLoading={saving}>
            {camera ? 'Save Changes' : 'Register Camera'}
          </Button>
        </div>
      </div>
    </div>
  );
}
