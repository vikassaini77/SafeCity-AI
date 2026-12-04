import React, { useEffect, useState } from 'react';
import {
  FileText,
  Download,
  Sparkles,
  Database,
  CheckCircle2,
  ShieldAlert,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Button, Badge, Modal } from '../components/ui';
import { downloadWithAuth, fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';

interface IncidentItem {
  id: number;
  type: string;
  camera_id: string;
  site_name: string;
  severity: string;
  lifecycle_status: string;
  timestamp: string;
  intelligence?: {
    analysis?: {
      incident_summary?: string;
    };
  } | null;
}

export default function ReportsPage() {
  const { activeOrgId } = useAuthStore();
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [briefOpen, setBriefOpen] = useState(false);
  const [briefText, setBriefText] = useState('');
  const [generatingBrief, setGeneratingBrief] = useState(false);

  const loadIncidents = async () => {
    setLoading(true);
    try {
      const data = await fetchWithAuth('/api/incidents?limit=50');
      setIncidents(data.incidents || []);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to load incident reports');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadIncidents();
  }, [activeOrgId]);

  const handleDownloadPdf = async (eventId: number) => {
    try {
      await downloadWithAuth(`/api/incidents/${eventId}/report.pdf`, `incident_${eventId}_report.pdf`);
      toast.success(`Downloaded incident #${eventId} PDF report`);
    } catch (err: any) {
      toast.error(err?.message || 'PDF download failed');
    }
  };

  const handleDownloadCsv = async () => {
    try {
      await downloadWithAuth('/api/incidents/export/csv', 'safecity_incidents.csv');
      toast.success('Exported CSV report');
    } catch (err: any) {
      toast.error(err?.message || 'CSV export failed');
    }
  };

  const handleExportFeedbackDataset = async () => {
    try {
      const data = await fetchWithAuth('/api/incidents/export/feedback-dataset');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'safecity_verified_feedback_dataset.json';
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success(`Exported ${data.count ?? 0} human-verified training records`);
    } catch (err: any) {
      toast.error(err?.message || 'Feedback export requires manager or analyst role');
    }
  };

  const handleGenerateExecutiveBrief = async () => {
    setGeneratingBrief(true);
    setBriefOpen(true);
    setBriefText('Generating grounded safety report from stored incident records...');
    try {
      const res = await fetchWithAuth('/ask', {
        method: 'POST',
        body: JSON.stringify({
          query:
            'Generate an executive workplace safety report summarizing recent incidents, severity breakdown, site trends, and recommended corrective actions with exact [EVT-*] citations.',
        }),
      });
      setBriefText(res.response || 'No summary returned.');
    } catch (err: any) {
      setBriefText(`Unable to generate executive brief: ${err?.message || 'error'}`);
    } finally {
      setGeneratingBrief(false);
    }
  };

  const confirmedCount = incidents.filter((i) => i.lifecycle_status === 'confirmed' || i.lifecycle_status === 'resolved').length;
  const criticalCount = incidents.filter((i) => i.severity === 'critical').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white">Safety Reports & Compliance Exports</h1>
          <p className="text-gray-400 text-sm mt-1">
            Download PDF incident dossiers, CSV audit exports, and human-verified ML evaluation datasets
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={handleDownloadCsv}>
            <Download className="w-4 h-4 mr-1.5" /> Export CSV
          </Button>
          <Button variant="secondary" onClick={handleExportFeedbackDataset}>
            <Database className="w-4 h-4 mr-1.5" /> Verified ML Dataset
          </Button>
          <Button onClick={handleGenerateExecutiveBrief} isLoading={generatingBrief}>
            <Sparkles className="w-4 h-4 mr-1.5" /> AI Safety Brief
          </Button>
        </div>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Card padding="sm" className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs text-gray-400">Available Incident Dossiers</p>
            <p className="text-2xl font-heading font-bold text-white mt-1">{incidents.length}</p>
          </div>
          <FileText className="w-6 h-6 text-primary-500" />
        </Card>
        <Card padding="sm" className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs text-gray-400">Confirmed / Resolved</p>
            <p className="text-2xl font-heading font-bold text-accent-green mt-1">{confirmedCount}</p>
          </div>
          <CheckCircle2 className="w-6 h-6 text-accent-green" />
        </Card>
        <Card padding="sm" className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs text-gray-400">Critical Incidents</p>
            <p className="text-2xl font-heading font-bold text-accent-red mt-1">{criticalCount}</p>
          </div>
          <ShieldAlert className="w-6 h-6 text-accent-red" />
        </Card>
      </div>

      {/* Reports List */}
      <Card>
        <h2 className="text-lg font-semibold text-white mb-4">Per-Incident PDF Investigation Reports</h2>
        <div className="space-y-3">
          {incidents.map((ev) => (
            <div
              key={ev.id}
              className="p-4 rounded-xl bg-secondary-900/50 border border-gray-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-primary-400">EVT-{ev.id}</span>
                  <span className="text-sm font-semibold text-white">{ev.type}</span>
                  <Badge variant={ev.severity === 'critical' ? 'error' : ev.severity === 'high' ? 'warning' : 'info'} size="sm">
                    {ev.severity.toUpperCase()}
                  </Badge>
                  <Badge variant="default" size="sm">
                    {ev.lifecycle_status}
                  </Badge>
                </div>
                <p className="text-xs text-gray-400">
                  {ev.site_name} • {ev.camera_id} • {ev.timestamp}
                </p>
                {ev.intelligence?.analysis?.incident_summary && (
                  <p className="text-xs text-gray-300 line-clamp-2">
                    {ev.intelligence.analysis.incident_summary}
                  </p>
                )}
              </div>

              <Button size="sm" variant="secondary" onClick={() => handleDownloadPdf(ev.id)}>
                <Download className="w-4 h-4 mr-1.5" /> PDF Dossier
              </Button>
            </div>
          ))}

          {!loading && incidents.length === 0 && (
            <p className="text-sm text-gray-500 py-6 text-center">
              No incident reports generated yet for this organization.
            </p>
          )}
        </div>
      </Card>

      <Modal
        isOpen={briefOpen}
        onClose={() => setBriefOpen(false)}
        title="Executive Safety Report (Grounded in Tenant Records)"
        size="lg"
      >
        <div className="space-y-4">
          <p className="text-xs text-gray-400">
            Generated from tenant-isolated incident logs and Endee vector search. Requires human sign-off.
          </p>
          <div className="p-4 rounded-lg bg-secondary-900 border border-gray-800 text-sm text-gray-200 whitespace-pre-line max-h-96 overflow-y-auto">
            {briefText}
          </div>
          <div className="flex justify-end">
            <Button variant="ghost" onClick={() => setBriefOpen(false)}>
              Close
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
