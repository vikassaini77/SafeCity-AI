import React, { useState } from 'react';
import {
  BrainCircuit,
  ShieldCheck,
  AlertTriangle,
  Eye,
  RefreshCw,
  CheckCircle2,
  XCircle,
  AlertOctagon,
  Clock,
  Cpu,
  Lock,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Badge, Button, ProtectedImage } from '../ui';
import { fetchWithAuth } from '../../lib/api';
import { useAppStore } from '../../store';
import type { IncidentIntelligenceRecord, ReviewStatus } from '../../types';

const STATUS_BADGE: Record<string, { variant: 'success' | 'warning' | 'error' | 'info' | 'default'; label: string }> = {
  completed: { variant: 'success', label: 'Completed' },
  processing: { variant: 'info', label: 'Processing' },
  queued: { variant: 'default', label: 'Queued' },
  degraded: { variant: 'warning', label: 'Degraded' },
  failed: { variant: 'error', label: 'Failed' },
  skipped: { variant: 'warning', label: 'Skipped' },
};

const REVIEW_BADGE: Record<ReviewStatus, { variant: 'success' | 'warning' | 'error' | 'default'; label: string }> = {
  pending_review: { variant: 'warning', label: 'Pending Review' },
  confirmed: { variant: 'success', label: 'Confirmed' },
  escalated: { variant: 'error', label: 'Escalated' },
  false_positive: { variant: 'default', label: 'False Positive' },
};

export const IncidentIntelligencePanel: React.FC = () => {
  const {
    intelligenceRecords,
    providerHealth,
    intelligenceError,
    setIntelligenceRecords,
    upsertIntelligenceRecord,
    setProviderHealth,
    setIntelligenceError,
  } = useAppStore();

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [submittingReview, setSubmittingReview] = useState(false);

  const activeRecord: IncidentIntelligenceRecord | null =
    intelligenceRecords.find((r) => r.id === selectedId) || intelligenceRecords[0] || null;

  const handleRefresh = async () => {
    setIsRefreshing(true);
    try {
      const data = await fetchWithAuth('/api/intelligence/list');
      setIntelligenceRecords(data.records || []);
      if (data.providers) {
        setProviderHealth({ ...data.providers, queue: data.queue });
      }
      setIntelligenceError(null);
    } catch (err: any) {
      setIntelligenceError(err?.message || 'Failed to refresh incident intelligence');
      toast.error('Failed to refresh intelligence feed');
    } finally {
      setIsRefreshing(false);
    }
  };

  const handleReview = async (intelId: number, reviewStatus: ReviewStatus) => {
    setSubmittingReview(true);
    try {
      const updated = await fetchWithAuth(`/api/intelligence/${intelId}/review`, {
        method: 'POST',
        body: JSON.stringify({
          review_status: reviewStatus,
          reviewer: 'operator',
        }),
      });
      upsertIntelligenceRecord(updated);
      toast.success(`Marked as ${reviewStatus.replace('_', ' ')}`);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to submit review');
    } finally {
      setSubmittingReview(false);
    }
  };

  const handleReanalyze = async (eventId: number) => {
    setIsRefreshing(true);
    try {
      const updated = await fetchWithAuth(`/api/intelligence/events/${eventId}/analyze`, {
        method: 'POST',
      });
      upsertIntelligenceRecord(updated);
      setSelectedId(updated.id);
      toast.success('Incident re-analyzed');
    } catch (err: any) {
      toast.error(err?.message || 'Re-analysis unavailable');
    } finally {
      setIsRefreshing(false);
    }
  };

  const primaryProvider = providerHealth?.primary_provider || 'unconfigured';
  const primaryCfg = providerHealth?.providers?.[primaryProvider];
  const isNvidiaOperational = primaryProvider === 'nvidia' && Boolean(primaryCfg?.configured);
  const evidencePath = activeRecord?.redacted_snapshot_path || activeRecord?.raw_snapshot_path;

  return (
    <Card className="border-primary-500/20">
      {/* Header & Provider Telemetry */}
      <div className="flex flex-wrap items-center justify-between gap-4 mb-4 pb-4 border-b border-gray-800">
        <div>
          <h3 className="text-lg font-heading font-bold text-white flex items-center gap-2">
            <BrainCircuit className="w-5 h-5 text-primary-500" />
            AI Incident Intelligence
          </h3>
          <p className="text-xs text-gray-400 mt-0.5">
            Privacy-redacted multimodal reasoning with mandatory human verification
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-secondary-900 border border-gray-800 text-xs text-gray-300 font-mono">
            <Cpu className={`w-3.5 h-3.5 ${isNvidiaOperational ? 'text-accent-green' : 'text-primary-500'}`} />
            <span>{isNvidiaOperational ? 'NVIDIA NEMOTRON' : primaryProvider.toUpperCase()}</span>
            {primaryCfg?.model && (
              <span className="text-gray-500 hidden sm:inline">({primaryCfg.model})</span>
            )}
            {!primaryCfg?.configured && (
              <span className="text-accent-yellow ml-1">[Unconfigured]</span>
            )}
          </div>

          <Badge variant={providerHealth?.privacy_redaction_enabled !== false ? 'success' : 'warning'} size="sm">
            <Lock className="w-3 h-3 mr-1 inline" />
            {providerHealth?.privacy_redaction_enabled !== false ? 'Privacy Redaction On' : 'Redaction Off'}
          </Badge>

          {providerHealth?.queue && (
            <Badge variant="info" size="sm">
              Queue {providerHealth.queue.queue_depth}/{providerHealth.queue.max_queue_size}
            </Badge>
          )}

          <Button
            variant="secondary"
            size="sm"
            onClick={handleRefresh}
            disabled={isRefreshing}
          >
            <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${isRefreshing ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
        </div>
      </div>

      {/* Error State */}
      {intelligenceError && (
        <div className="mb-4 p-3 rounded-lg bg-accent-red/10 border border-accent-red/30 flex items-center justify-between text-xs text-accent-red">
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            Intelligence API unreachable ({intelligenceError}). Core CV detection and alerts remain active.
          </span>
          <button onClick={handleRefresh} className="underline hover:text-white">
            Retry
          </button>
        </div>
      )}

      {/* Main Split View */}
      {intelligenceRecords.length === 0 ? (
        <div className="py-10 text-center text-gray-500">
          <ShieldCheck className="w-10 h-10 mx-auto mb-2 opacity-40" />
          <p className="text-sm text-gray-300">No analyzed incidents queued yet</p>
          <p className="text-xs text-gray-500 mt-1">
            Candidate events from live streams or forensic video uploads appear here automatically.
          </p>
        </div>
      ) : (
        <div className="grid lg:grid-cols-5 gap-5">
          {/* Incident Queue List */}
          <div className="lg:col-span-2 space-y-2 max-h-[420px] overflow-y-auto pr-1">
            {intelligenceRecords.map((rec) => {
              const statusMeta = STATUS_BADGE[rec.status] || STATUS_BADGE.queued;
              const reviewMeta = REVIEW_BADGE[rec.review_status] || REVIEW_BADGE.pending_review;
              const isSelected = activeRecord?.id === rec.id;

              return (
                <button
                  key={rec.id}
                  onClick={() => setSelectedId(rec.id)}
                  className={`w-full text-left p-3 rounded-xl border transition-colors ${
                    isSelected
                      ? 'bg-primary-500/10 border-primary-500/50'
                      : 'bg-secondary-900/40 border-gray-800 hover:border-gray-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className="text-sm font-semibold text-white truncate">
                      {rec.event_type}
                    </span>
                    <Badge variant={statusMeta.variant} size="sm">
                      {statusMeta.label}
                    </Badge>
                  </div>
                  <div className="flex items-center justify-between text-xs text-gray-400">
                    <span className="font-mono">{rec.camera_id}</span>
                    <Badge variant={reviewMeta.variant} size="sm">
                      {reviewMeta.label}
                    </Badge>
                  </div>
                  {rec.analysis?.incident_summary && (
                    <p className="text-xs text-gray-400 mt-2 line-clamp-2">
                      {rec.analysis.incident_summary}
                    </p>
                  )}
                </button>
              );
            })}
          </div>

          {/* Selected Incident Detail */}
          {activeRecord && (
            <div className="lg:col-span-3 space-y-4 bg-secondary-900/30 border border-gray-800 rounded-xl p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Badge variant={(STATUS_BADGE[activeRecord.status] || STATUS_BADGE.queued).variant}>
                    {(STATUS_BADGE[activeRecord.status] || STATUS_BADGE.queued).label}
                  </Badge>
                  <Badge variant={(REVIEW_BADGE[activeRecord.review_status] || REVIEW_BADGE.pending_review).variant}>
                    {(REVIEW_BADGE[activeRecord.review_status] || REVIEW_BADGE.pending_review).label}
                  </Badge>
                  {activeRecord.fallback_used && (
                    <Badge variant="warning" size="sm">Authorized Fallback</Badge>
                  )}
                </div>

                <div className="flex items-center gap-2 text-xs text-gray-400 font-mono">
                  {activeRecord.provider && <span>{activeRecord.provider}</span>}
                  {activeRecord.latency_ms != null && (
                    <span className="flex items-center gap-1">
                      <Clock className="w-3 h-3" />
                      {activeRecord.latency_ms.toFixed(0)} ms
                    </span>
                  )}
                </div>
              </div>

              {/* Visual Evidence */}
              <div className="grid sm:grid-cols-2 gap-4">
                <div className="relative aspect-video rounded-lg overflow-hidden border border-gray-800 bg-black flex items-center justify-center">
                  {evidencePath ? (
                    <>
                      <ProtectedImage
                        srcPath={evidencePath}
                        alt="Privacy-redacted incident frame"
                        className="w-full h-full object-cover"
                      />
                      <span className="absolute bottom-2 left-2 px-2 py-0.5 rounded bg-black/70 text-[10px] font-mono text-accent-green border border-accent-green/30 flex items-center gap-1">
                        <Eye className="w-3 h-3" />
                        {activeRecord.redaction_applied ? 'Privacy Redacted' : 'Snapshot'}
                      </span>
                    </>
                  ) : (
                    <span className="text-xs text-gray-500">No visual snapshot stored</span>
                  )}
                </div>

                {/* Summary & Uncertainty */}
                <div className="space-y-2 text-xs">
                  <div>
                    <p className="text-gray-500 uppercase tracking-wider font-mono text-[10px]">
                      Structured Summary
                    </p>
                    <p className="text-gray-200 mt-1 leading-relaxed">
                      {activeRecord.analysis?.incident_summary || 'Analysis pending or unavailable.'}
                    </p>
                  </div>
                  {activeRecord.error_message && (
                    <div className="p-2 rounded bg-accent-yellow/10 border border-accent-yellow/30 text-accent-yellow">
                      {activeRecord.error_message}
                    </div>
                  )}
                  <p className="text-[11px] text-gray-500 italic">
                    {activeRecord.analysis?.calibration_disclaimer ||
                      'Qualitative AI assessment only; requires human operator verification.'}
                  </p>
                </div>
              </div>

              {/* Observations, Hazards, Uncertainty */}
              {activeRecord.analysis && (
                <div className="grid sm:grid-cols-3 gap-3 text-xs">
                  <div className="p-2.5 rounded-lg bg-black/30 border border-gray-800">
                    <p className="font-semibold text-primary-400 mb-1">Observations</p>
                    <ul className="space-y-1 text-gray-300 list-disc list-inside">
                      {activeRecord.analysis.visible_observations.slice(0, 4).map((obs, i) => (
                        <li key={i}>{obs}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="p-2.5 rounded-lg bg-black/30 border border-gray-800">
                    <p className="font-semibold text-accent-red mb-1">Potential Hazards</p>
                    <ul className="space-y-1 text-gray-300 list-disc list-inside">
                      {activeRecord.analysis.potential_hazards.slice(0, 4).map((haz, i) => (
                        <li key={i}>{haz}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="p-2.5 rounded-lg bg-black/30 border border-gray-800">
                    <p className="font-semibold text-accent-yellow mb-1">Uncertainty</p>
                    <ul className="space-y-1 text-gray-300 list-disc list-inside">
                      {activeRecord.analysis.uncertainty_notes.slice(0, 4).map((unc, i) => (
                        <li key={i}>{unc}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              {/* Human Review Actions */}
              <div className="pt-3 border-t border-gray-800 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={submittingReview}
                    onClick={() => handleReview(activeRecord.id, 'confirmed')}
                  >
                    <CheckCircle2 className="w-3.5 h-3.5 mr-1 text-accent-green" />
                    Confirm Incident
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={submittingReview}
                    onClick={() => handleReview(activeRecord.id, 'escalated')}
                  >
                    <AlertOctagon className="w-3.5 h-3.5 mr-1 text-accent-red" />
                    Escalate
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={submittingReview}
                    onClick={() => handleReview(activeRecord.id, 'false_positive')}
                  >
                    <XCircle className="w-3.5 h-3.5 mr-1 text-gray-400" />
                    False Positive
                  </Button>
                </div>

                {activeRecord.event_id != null && (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={isRefreshing}
                    onClick={() => handleReanalyze(activeRecord.event_id!)}
                  >
                    <RefreshCw className="w-3.5 h-3.5 mr-1" />
                    Re-analyze
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </Card>
  );
};
