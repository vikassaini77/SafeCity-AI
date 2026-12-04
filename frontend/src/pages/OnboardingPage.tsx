import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Building2,
  MapPin,
  Camera,
  Users,
  CheckCircle2,
  ArrowRight,
  ArrowLeft,
  ShieldCheck,
  TestTube,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Button, Badge, Input } from '../components/ui';
import { fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';

const STEPS = [
  { id: 1, title: 'Organization & Policy', icon: Building2 },
  { id: 2, title: 'Facility Site Setup', icon: MapPin },
  { id: 3, title: 'Connect First Camera', icon: Camera },
  { id: 4, title: 'Safety Team & API Key', icon: Users },
];

export default function OnboardingPage() {
  const navigate = useNavigate();
  const { organization, sites, refreshOrgContext } = useAuthStore();
  const [step, setStep] = useState(1);

  // Step 1: Org settings
  const [orgName, setOrgName] = useState(organization?.name || '');
  const [industry, setIndustry] = useState(organization?.industry || 'manufacturing');
  const [retentionDays, setRetentionDays] = useState(organization?.retention_days || 14);

  // Step 2: Site creation
  const [siteName, setSiteName] = useState('Warehouse Alpha - Dock 1');
  const [siteAddress, setSiteAddress] = useState('');
  const [siteTimezone, setSiteTimezone] = useState('UTC');

  // Step 3: Camera registration
  const [camName, setCamName] = useState('Forklift Aisle North');
  const [sourceType, setSourceType] = useState<'demo' | 'rtsp' | 'ip_camera' | 'usb'>('demo');
  const [streamUrl, setStreamUrl] = useState('/safecity_demo.html');
  const [zoneName, setZoneName] = useState('Loading Bay');
  const [testPassed, setTestPassed] = useState(false);

  // Step 4: Team & Key
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('safety_manager');
  const [keyName, setKeyName] = useState('Edge Gateway Primary');
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSaveOrg = async () => {
    setBusy(true);
    try {
      await fetchWithAuth('/api/orgs/current', {
        method: 'PATCH',
        body: JSON.stringify({
          name: orgName.trim() || undefined,
          industry,
          retention_days: Number(retentionDays),
        }),
      });
      await refreshOrgContext();
      toast.success('Organization configuration saved');
      setStep(2);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to update organization');
    } finally {
      setBusy(false);
    }
  };

  const handleAddSite = async () => {
    if (!siteName.trim()) {
      toast.error('Enter a facility site name');
      return;
    }
    setBusy(true);
    try {
      await fetchWithAuth('/api/sites', {
        method: 'POST',
        body: JSON.stringify({
          name: siteName.trim(),
          address: siteAddress.trim(),
          timezone: siteTimezone,
        }),
      });
      await refreshOrgContext();
      toast.success(`Site "${siteName}" created`);
      setStep(3);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to create site');
    } finally {
      setBusy(false);
    }
  };

  const handleTestCamera = async () => {
    setBusy(true);
    try {
      const data = await fetchWithAuth('/api/cameras/test-connection', {
        method: 'POST',
        body: JSON.stringify({ source_type: sourceType, stream_url: streamUrl.trim() }),
      });
      if (data.reachable) {
        setTestPassed(true);
        toast.success(`Stream reachable (${data.width}x${data.height})`);
      } else {
        setTestPassed(false);
        toast.error(data.error || 'Stream unreachable');
      }
    } catch (err: any) {
      toast.error(err?.message || 'Connection check failed');
    } finally {
      setBusy(false);
    }
  };

  const handleRegisterCamera = async () => {
    if (!camName.trim() || !streamUrl.trim()) {
      toast.error('Camera name and source URL are required');
      return;
    }
    setBusy(true);
    try {
      await fetchWithAuth('/api/cameras', {
        method: 'POST',
        body: JSON.stringify({
          name: camName.trim(),
          source_type: sourceType,
          stream_url: streamUrl.trim(),
          site_name: sites[0]?.name || siteName || 'Main Facility',
          zone: zoneName.trim() || 'General',
        }),
      });
      toast.success('Camera onboarded to organization');
      setStep(4);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to register camera');
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateKey = async () => {
    if (!keyName.trim()) return;
    setBusy(true);
    try {
      const data = await fetchWithAuth('/api/orgs/api-keys', {
        method: 'POST',
        body: JSON.stringify({
          name: keyName.trim(),
          scopes: ['cameras:read', 'incidents:write'],
        }),
      });
      setCreatedKey(data.raw_key);
      toast.success('Edge API key issued');
    } catch (err: any) {
      toast.error(err?.message || 'Failed to create API key');
    } finally {
      setBusy(false);
    }
  };

  const handleInviteMember = async () => {
    if (!inviteEmail.trim()) return;
    setBusy(true);
    try {
      const data = await fetchWithAuth('/api/orgs/invitations', {
        method: 'POST',
        body: JSON.stringify({
          email: inviteEmail.trim(),
          role: inviteRole,
        }),
      });
      toast.success(`Invitation sent to ${data.invitation.email}`);
      setInviteEmail('');
    } catch (err: any) {
      toast.error(err?.message || 'Invitation failed (user must register first)');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white flex items-center gap-2">
            <ShieldCheck className="w-6 h-6 text-primary-500" />
            Enterprise Onboarding Wizard
          </h1>
          <p className="text-gray-400 text-sm mt-1">
            Configure your organization, facility sites, initial CCTV stream, and safety team
          </p>
        </div>
        <Badge variant="info">{organization?.name || 'Active Workspace'}</Badge>
      </div>

      {/* Stepper */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {STEPS.map((s) => {
          const Icon = s.icon;
          const active = step === s.id;
          const completed = step > s.id;
          return (
            <button
              key={s.id}
              type="button"
              onClick={() => setStep(s.id)}
              className={`p-3 rounded-xl border text-left transition-all ${
                active
                  ? 'bg-primary-500/10 border-primary-500/50 text-white'
                  : completed
                  ? 'bg-accent-green/10 border-accent-green/30 text-accent-green'
                  : 'bg-surface border-gray-800 text-gray-400 hover:border-gray-700'
              }`}
            >
              <div className="flex items-center justify-between mb-1">
                <Icon className="w-4 h-4" />
                {completed && <CheckCircle2 className="w-4 h-4" />}
              </div>
              <p className="text-xs font-mono uppercase text-gray-500">Step {s.id}</p>
              <p className="text-sm font-medium truncate">{s.title}</p>
            </button>
          );
        })}
      </div>

      {/* Step Panels */}
      <Card className="p-6 space-y-5">
        {step === 1 && (
          <div className="space-y-4">
            <h2 className="text-lg font-semibold text-white">1. Organization Profile & Privacy Retention</h2>
            <div className="grid sm:grid-cols-2 gap-4">
              <Input
                label="Organization Name"
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                placeholder="Acme Logistics Inc."
              />
              <div>
                <label className="block text-sm font-medium text-gray-300 mb-1.5">Industry Vertical</label>
                <select
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                  className="w-full px-3 py-2.5 bg-secondary-900 border border-gray-700 rounded-lg text-white"
                >
                  <option value="manufacturing">Manufacturing & Industrial</option>
                  <option value="warehouse">Warehouse & Logistics</option>
                  <option value="construction">Construction</option>
                  <option value="commercial">Commercial Property</option>
                  <option value="security_service">Security Operations</option>
                </select>
              </div>
            </div>
            <div className="max-w-xs">
              <Input
                label="Incident Evidence Retention (Days)"
                type="number"
                min={1}
                max={365}
                value={String(retentionDays)}
                onChange={(e) => setRetentionDays(Number(e.target.value))}
              />
            </div>
            <div className="flex justify-end gap-3 pt-2">
              <Button variant="ghost" onClick={() => setStep(2)}>Skip</Button>
              <Button onClick={handleSaveOrg} isLoading={busy}>
                Save & Continue <ArrowRight className="w-4 h-4 ml-1" />
              </Button>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-4">
            <h2 className="text-lg font-semibold text-white">2. Register Facility Site</h2>
            {sites.length > 0 && (
              <div className="p-3 rounded-lg bg-secondary-900/60 border border-gray-800 text-xs text-gray-300">
                Existing sites: {sites.map((s) => `${s.name} (${s.timezone})`).join(', ')}
              </div>
            )}
            <div className="grid sm:grid-cols-2 gap-4">
              <Input
                label="Site Name"
                value={siteName}
                onChange={(e) => setSiteName(e.target.value)}
                placeholder="Warehouse B"
              />
              <Input
                label="Timezone"
                value={siteTimezone}
                onChange={(e) => setSiteTimezone(e.target.value)}
                placeholder="America/Chicago"
              />
            </div>
            <Input
              label="Physical Address (Optional)"
              value={siteAddress}
              onChange={(e) => setSiteAddress(e.target.value)}
              placeholder="400 Industrial Pkwy"
            />
            <div className="flex justify-between pt-2">
              <Button variant="ghost" onClick={() => setStep(1)}>
                <ArrowLeft className="w-4 h-4 mr-1" /> Back
              </Button>
              <div className="flex gap-2">
                <Button variant="ghost" onClick={() => setStep(3)}>Continue</Button>
                <Button onClick={handleAddSite} isLoading={busy}>
                  Create Site & Next <ArrowRight className="w-4 h-4 ml-1" />
                </Button>
              </div>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4">
            <h2 className="text-lg font-semibold text-white">3. Connect First Camera Stream</h2>
            <p className="text-xs text-gray-400">
              Quota: <span className="text-white font-mono">{organization?.camera_quota ?? 4}</span> active cameras on{' '}
              <span className="text-primary-400 font-mono">{organization?.plan_tier || 'starter'}</span> plan.
            </p>
            <div className="grid sm:grid-cols-2 gap-4">
              <Input
                label="Camera Name"
                value={camName}
                onChange={(e) => setCamName(e.target.value)}
              />
              <div>
                <label className="block text-sm font-medium text-gray-300 mb-1.5">Source Protocol</label>
                <select
                  value={sourceType}
                  onChange={(e) => setSourceType(e.target.value as any)}
                  className="w-full px-3 py-2.5 bg-secondary-900 border border-gray-700 rounded-lg text-white"
                >
                  <option value="demo">Authorized Demo Stream</option>
                  <option value="rtsp">RTSP CCTV / NVR</option>
                  <option value="ip_camera">IP Camera (HTTP)</option>
                  <option value="usb">USB Local Webcam</option>
                </select>
              </div>
            </div>
            <div className="grid sm:grid-cols-2 gap-4">
              <Input
                label="Stream URL or Device Index"
                value={streamUrl}
                onChange={(e) => {
                  setStreamUrl(e.target.value);
                  setTestPassed(false);
                }}
              />
              <Input
                label="Monitored Zone"
                value={zoneName}
                onChange={(e) => setZoneName(e.target.value)}
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
              <Button variant="ghost" onClick={() => setStep(2)}>
                <ArrowLeft className="w-4 h-4 mr-1" /> Back
              </Button>
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" onClick={handleTestCamera} isLoading={busy}>
                  <TestTube className="w-4 h-4 mr-1" />
                  {testPassed ? 'Verified Reachable' : 'Test Connection'}
                </Button>
                <Button variant="ghost" onClick={() => setStep(4)}>Skip</Button>
                <Button onClick={handleRegisterCamera} isLoading={busy}>
                  Register Camera <ArrowRight className="w-4 h-4 ml-1" />
                </Button>
              </div>
            </div>
          </div>
        )}

        {step === 4 && (
          <div className="space-y-6">
            <h2 className="text-lg font-semibold text-white">4. Invite Safety Team & Issue Edge API Key</h2>

            <div className="p-4 rounded-xl bg-secondary-900/50 border border-gray-800 space-y-3">
              <p className="text-sm font-medium text-white">Invite Team Member</p>
              <div className="grid sm:grid-cols-3 gap-3">
                <input
                  type="email"
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  placeholder="safety.lead@company.com"
                  className="sm:col-span-2 px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
                />
                <select
                  value={inviteRole}
                  onChange={(e) => setInviteRole(e.target.value)}
                  className="px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
                >
                  <option value="org_admin">Org Admin</option>
                  <option value="safety_manager">Safety Manager</option>
                  <option value="security_operator">Security Operator</option>
                  <option value="analyst">Analyst</option>
                  <option value="viewer">Viewer</option>
                </select>
              </div>
              <Button size="sm" variant="secondary" onClick={handleInviteMember} isLoading={busy}>
                Send Invitation
              </Button>
            </div>

            <div className="p-4 rounded-xl bg-secondary-900/50 border border-gray-800 space-y-3">
              <p className="text-sm font-medium text-white">Edge / Integration API Key</p>
              <div className="flex gap-3">
                <input
                  type="text"
                  value={keyName}
                  onChange={(e) => setKeyName(e.target.value)}
                  placeholder="Edge Gateway Key Name"
                  className="flex-1 px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
                />
                <Button size="sm" onClick={handleGenerateKey} isLoading={busy}>
                  Generate Key
                </Button>
              </div>
              {createdKey && (
                <div className="p-3 rounded-lg bg-accent-green/10 border border-accent-green/30 text-xs font-mono text-accent-green break-all">
                  Save this API key now (shown once): {createdKey}
                </div>
              )}
            </div>

            <div className="flex justify-between pt-2">
              <Button variant="ghost" onClick={() => setStep(3)}>
                <ArrowLeft className="w-4 h-4 mr-1" /> Back
              </Button>
              <div className="flex gap-2">
                <Button variant="secondary" onClick={() => navigate('/dashboard/rules')}>
                  Build Safety Rules
                </Button>
                <Button onClick={() => navigate('/dashboard')}>
                  Go to Command Dashboard <ArrowRight className="w-4 h-4 ml-1" />
                </Button>
              </div>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
