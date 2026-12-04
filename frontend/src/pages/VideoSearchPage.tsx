import React, { useEffect, useState } from 'react';
import {
  Search,
  Sparkles,
  Filter,
  Camera,
  MapPin,
  Clock,
  FileText,
  AlertTriangle,
  Video,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Button, Badge, ProtectedImage } from '../components/ui';
import { downloadWithAuth, fetchWithAuth, resolveSignedMediaUrl } from '../lib/api';
import { useAuthStore } from '../store';
import type { BackendCamera } from '../types';

interface HybridMatch {
  source_type: 'event_db' | 'incident_rag';
  record_id: string;
  event_id?: number | null;
  event_type?: string | null;
  camera_id?: string | null;
  site_name?: string | null;
  severity?: string | null;
  timestamp?: string | null;
  snapshot_path?: string | null;
  video_clip_path?: string | null;
  summary: string;
  score: number;
}

interface Citation {
  ref_id: string;
  source_type: string;
  record_id: string;
  snippet: string;
  location?: string | null;
  timestamp?: string | null;
}

const EXAMPLE_QUERIES = [
  'Show forklift proximity incidents',
  'Summarize safety incidents from the last 7 days',
  'Find restricted zone entries after hours',
  'Compare incident frequency across facilities',
];

export default function VideoSearchPage() {
  const { activeOrgId, sites } = useAuthStore();
  const [query, setQuery] = useState('Show critical safety incidents');
  const [siteName, setSiteName] = useState('');
  const [cameraId, setCameraId] = useState('');
  const [eventType, setEventType] = useState('');
  const [severity, setSeverity] = useState('');
  const [startTime, setStartTime] = useState('');
  const [endTime, setEndTime] = useState('');
  const [includeAiSummary, setIncludeAiSummary] = useState(true);

  const [cameras, setCameras] = useState<BackendCamera[]>([]);
  const [loading, setLoading] = useState(false);
  const [answer, setAnswer] = useState<string | null>(null);
  const [degraded, setDegraded] = useState(false);
  const [citations, setCitations] = useState<Citation[]>([]);
  const [matches, setMatches] = useState<HybridMatch[]>([]);
  const [activeClipUrl, setActiveClipUrl] = useState<string | null>(null);

  useEffect(() => {
    fetchWithAuth('/api/cameras')
      .then((d) => setCameras(d.cameras || []))
      .catch(() => setCameras([]));
  }, [activeOrgId]);

  const runSearch = async (overrideQuery?: string) => {
    const q = (overrideQuery ?? query).trim();
    if (!q) {
      toast.error('Enter a natural language search query');
      return;
    }
    setLoading(true);
    setActiveClipUrl(null);
    try {
      const data = await fetchWithAuth('/search/hybrid', {
        method: 'POST',
        body: JSON.stringify({
          query: q,
          site_name: siteName || undefined,
          camera_id: cameraId || undefined,
          event_type: eventType || undefined,
          severity: severity || undefined,
          start_time: startTime || undefined,
          end_time: endTime || undefined,
          top_k: 20,
          include_ai_summary: includeAiSummary,
        }),
      });
      setAnswer(data.answer || null);
      setDegraded(Boolean(data.degraded));
      setCitations(data.citations || []);
      setMatches(data.matches || []);
    } catch (err: any) {
      toast.error(err?.message || 'Hybrid video search failed');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    runSearch();
  }, [activeOrgId]);

  const handlePlayClip = async (clipPath?: string | null) => {
    if (!clipPath) return;
    const url = await resolveSignedMediaUrl(clipPath);
    if (!url) {
      toast.error('Unable to authorize video clip');
      return;
    }
    setActiveClipUrl(url);
  };

  const severityVariant = (sev?: string | null): 'error' | 'warning' | 'info' | 'default' => {
    if (sev === 'critical') return 'error';
    if (sev === 'high') return 'warning';
    if (sev === 'medium') return 'info';
    return 'default';
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-heading font-bold text-white flex items-center gap-2">
          <Search className="w-6 h-6 text-primary-500" />
          Natural Language Video Intelligence Search
        </h1>
        <p className="text-gray-400 text-sm mt-1">
          Tenant-isolated semantic Endee + SQL search with grounded incident citations and timestamp evidence
        </p>
      </div>

      {/* Search & Filters */}
      <Card className="p-5 space-y-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            runSearch();
          }}
          className="flex flex-col sm:flex-row gap-3"
        >
          <div className="relative flex-1">
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ask e.g. 'Show forklift proximity incidents near Dock 1'..."
              className="w-full pl-10 pr-4 py-2.5 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white focus:outline-none focus:border-primary-500"
            />
          </div>
          <Button type="submit" isLoading={loading}>
            <Sparkles className="w-4 h-4 mr-1.5" />
            Search Footage
          </Button>
        </form>

        {/* Example Prompts */}
        <div className="flex flex-wrap gap-2">
          {EXAMPLE_QUERIES.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => {
                setQuery(ex);
                runSearch(ex);
              }}
              className="px-2.5 py-1 rounded-full bg-secondary-900 border border-gray-800 text-xs text-gray-300 hover:border-primary-500/50 hover:text-primary-400 transition-colors"
            >
              {ex}
            </button>
          ))}
        </div>

        {/* Metadata Filters */}
        <div className="grid sm:grid-cols-2 lg:grid-cols-6 gap-3 pt-2 border-t border-gray-800/80">
          <div>
            <label className="text-[11px] text-gray-500 flex items-center gap-1 mb-1">
              <MapPin className="w-3 h-3" /> Facility Site
            </label>
            <select
              value={siteName}
              onChange={(e) => setSiteName(e.target.value)}
              className="w-full px-2.5 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-xs text-white"
            >
              <option value="">All Sites</option>
              {sites.map((s) => (
                <option key={s.id} value={s.name}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="text-[11px] text-gray-500 flex items-center gap-1 mb-1">
              <Camera className="w-3 h-3" /> Camera
            </label>
            <select
              value={cameraId}
              onChange={(e) => setCameraId(e.target.value)}
              className="w-full px-2.5 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-xs text-white"
            >
              <option value="">All Cameras</option>
              {cameras.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.id})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="text-[11px] text-gray-500 flex items-center gap-1 mb-1">
              <Filter className="w-3 h-3" /> Event Type
            </label>
            <input
              type="text"
              value={eventType}
              onChange={(e) => setEventType(e.target.value)}
              placeholder="e.g. FORKLIFT_PROXIMITY"
              className="w-full px-2.5 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-xs text-white"
            />
          </div>

          <div>
            <label className="text-[11px] text-gray-500 flex items-center gap-1 mb-1">
              <AlertTriangle className="w-3 h-3" /> Severity
            </label>
            <select
              value={severity}
              onChange={(e) => setSeverity(e.target.value)}
              className="w-full px-2.5 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-xs text-white"
            >
              <option value="">Any Severity</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
          </div>

          <div>
            <label className="text-[11px] text-gray-500 flex items-center gap-1 mb-1">
              <Clock className="w-3 h-3" /> From (ISO Date)
            </label>
            <input
              type="date"
              value={startTime}
              onChange={(e) => setStartTime(e.target.value)}
              className="w-full px-2.5 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-xs text-white"
            />
          </div>

          <div className="flex flex-col justify-end">
            <label className="flex items-center gap-2 text-xs text-gray-300 cursor-pointer pb-2">
              <input
                type="checkbox"
                checked={includeAiSummary}
                onChange={(e) => setIncludeAiSummary(e.target.checked)}
                className="rounded border-gray-700 bg-secondary-900 text-primary-500"
              />
              AI Grounded Brief
            </label>
          </div>
        </div>
      </Card>

      {/* AI Evidence-Grounded Summary */}
      {answer && (
        <Card className="p-5 border-primary-500/30 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-primary-400" />
              Evidence-Grounded Intelligence Summary
            </h2>
            {degraded && <Badge variant="warning">Degraded Retrieval-Only Mode</Badge>}
          </div>
          <p className="text-sm text-gray-200 whitespace-pre-line leading-relaxed">{answer}</p>
          {citations.length > 0 && (
            <div className="flex flex-wrap gap-2 pt-2 border-t border-gray-800">
              {citations.map((c) => (
                <span
                  key={c.ref_id}
                  className="px-2 py-0.5 rounded bg-secondary-900 border border-gray-700 text-[11px] font-mono text-primary-400"
                  title={c.snippet}
                >
                  [{c.ref_id}] {c.location || c.source_type}
                </span>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Optional Clip Player */}
      {activeClipUrl && (
        <Card className="p-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-mono text-primary-400">Authorized Incident Clip Playback</span>
            <Button size="sm" variant="ghost" onClick={() => setActiveClipUrl(null)}>
              Close Clip
            </Button>
          </div>
          <video src={activeClipUrl} controls autoPlay className="w-full max-h-96 rounded-lg bg-black" />
        </Card>
      )}

      {/* Matched Records */}
      <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-5">
        {matches.map((m) => (
          <Card key={`${m.source_type}-${m.record_id}`} className="flex flex-col justify-between space-y-3">
            <div className="space-y-3">
              <div className="aspect-video rounded-lg overflow-hidden bg-black border border-gray-800 relative">
                {m.snapshot_path ? (
                  <ProtectedImage
                    srcPath={m.snapshot_path}
                    alt={m.event_type || 'Incident frame'}
                    className="w-full h-full object-cover"
                    fallback={
                      <div className="w-full h-full flex items-center justify-center text-xs text-gray-500">
                        Snapshot unavailable
                      </div>
                    }
                  />
                ) : (
                  <div className="w-full h-full flex items-center justify-center text-xs text-gray-500">
                    Vector index record ({m.record_id})
                  </div>
                )}
                <span className="absolute top-2 left-2 px-2 py-0.5 rounded bg-black/75 text-[10px] font-mono text-primary-400 border border-primary-500/30">
                  {m.record_id}
                </span>
              </div>

              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold text-white truncate">
                  {m.event_type || 'SEMANTIC_MATCH'}
                </span>
                <Badge variant={severityVariant(m.severity)} size="sm">
                  {(m.severity || 'medium').toUpperCase()}
                </Badge>
              </div>

              <p className="text-xs text-gray-300 line-clamp-3">{m.summary}</p>

              <div className="text-[11px] text-gray-500 font-mono space-y-0.5">
                <div>
                  Site: {m.site_name || 'Main Facility'} • Cam: {m.camera_id || 'cam-main'}
                </div>
                <div>Timestamp: {m.timestamp || 'N/A'} • Score: {m.score.toFixed(2)}</div>
              </div>
            </div>

            <div className="flex flex-wrap gap-2 pt-3 border-t border-gray-800">
              {m.video_clip_path && (
                <Button size="sm" variant="secondary" onClick={() => handlePlayClip(m.video_clip_path)}>
                  <Video className="w-3.5 h-3.5 mr-1" /> Play Clip
                </Button>
              )}
              {m.event_id != null && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={async () => {
                    try {
                      await downloadWithAuth(
                        `/api/incidents/${m.event_id}/report.pdf`,
                        `incident_${m.event_id}_report.pdf`
                      );
                    } catch (err: any) {
                      toast.error(err?.message || 'PDF download failed');
                    }
                  }}
                >
                  <FileText className="w-3.5 h-3.5 mr-1" /> PDF Report
                </Button>
              )}
            </div>
          </Card>
        ))}

        {!loading && matches.length === 0 && (
          <Card className="md:col-span-2 lg:col-span-3 py-12 text-center">
            <p className="text-gray-400 text-sm">
              No matching incident records found for the current filters in this organization.
            </p>
          </Card>
        )}
      </div>
    </div>
  );
}
