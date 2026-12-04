import React, { useEffect, useState } from 'react';
import {
  Building2,
  MapPin,
  Users,
  KeyRound,
  FileSearch,
  Plus,
  Trash2,
  Copy,
  Check,
  Shield,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Button, Badge, Input, Modal } from '../components/ui';
import { fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';
import type { ApiKeyRecord, AuditLogEntry, OrgMember, Site } from '../types';

type Tab = 'sites' | 'team' | 'keys' | 'audit';

export default function OrganizationPage() {
  const { organization, organizations, activeOrgId, switchOrganization, refreshOrgContext } = useAuthStore();
  const [tab, setTab] = useState<Tab>('sites');
  const [sites, setSites] = useState<Site[]>([]);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [apiKeys, setApiKeys] = useState<ApiKeyRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);

  const [siteName, setSiteName] = useState('');
  const [siteAddress, setSiteAddress] = useState('');
  const [siteTimezone, setSiteTimezone] = useState('UTC');

  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('safety_manager');
  const [acceptToken, setAcceptToken] = useState('');

  const [newKeyName, setNewKeyName] = useState('');
  const [revealedKey, setRevealedKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState(false);

  const [createOrgOpen, setCreateOrgOpen] = useState(false);
  const [newOrgName, setNewOrgName] = useState('');
  const [newOrgIndustry, setNewOrgIndustry] = useState('manufacturing');

  const loadWorkspaceData = async () => {
    try {
      const [sitesRes, membersRes] = await Promise.all([
        fetchWithAuth('/api/sites'),
        fetchWithAuth('/api/orgs/members'),
      ]);
      setSites(sitesRes.sites || []);
      setMembers(membersRes.members || []);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to load workspace');
    }

    try {
      const keysRes = await fetchWithAuth('/api/orgs/api-keys');
      setApiKeys(keysRes.api_keys || []);
    } catch {
      setApiKeys([]);
    }

    try {
      const auditRes = await fetchWithAuth('/api/orgs/audit-logs');
      setAuditLogs(auditRes.audit_logs || []);
    } catch {
      setAuditLogs([]);
    }
  };

  useEffect(() => {
    loadWorkspaceData();
  }, [activeOrgId]);

  const handleCreateSite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!siteName.trim()) return;
    try {
      await fetchWithAuth('/api/sites', {
        method: 'POST',
        body: JSON.stringify({
          name: siteName.trim(),
          address: siteAddress.trim(),
          timezone: siteTimezone || 'UTC',
        }),
      });
      toast.success('Site added');
      setSiteName('');
      setSiteAddress('');
      await refreshOrgContext();
      loadWorkspaceData();
    } catch (err: any) {
      toast.error(err?.message || 'Unable to add site');
    }
  };

  const handleInviteMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inviteEmail.trim()) return;
    try {
      const res = await fetchWithAuth('/api/orgs/invitations', {
        method: 'POST',
        body: JSON.stringify({ email: inviteEmail.trim(), role: inviteRole }),
      });
      toast.success(
        res.invitation?.dev_invitation_token
          ? `Invited! Dev token: ${res.invitation.dev_invitation_token}`
          : 'Invitation created'
      );
      setInviteEmail('');
      loadWorkspaceData();
    } catch (err: any) {
      toast.error(err?.message || 'Failed to invite member');
    }
  };

  const handleAcceptInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!acceptToken.trim()) return;
    try {
      const res = await fetchWithAuth('/api/orgs/invitations/accept', {
        method: 'POST',
        body: JSON.stringify({ token: acceptToken.trim() }),
      });
      toast.success('Joined organization');
      setAcceptToken('');
      await switchOrganization(res.organization_id);
      loadWorkspaceData();
    } catch (err: any) {
      toast.error(err?.message || 'Invalid invitation token');
    }
  };

  const handleCreateKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newKeyName.trim()) return;
    try {
      const res = await fetchWithAuth('/api/orgs/api-keys', {
        method: 'POST',
        body: JSON.stringify({ name: newKeyName.trim(), scopes: ['cameras:read', 'incidents:write'] }),
      });
      setRevealedKey(res.raw_key);
      setNewKeyName('');
      toast.success('API key generated');
      loadWorkspaceData();
    } catch (err: any) {
      toast.error(err?.message || 'Failed to generate API key');
    }
  };

  const handleRevokeKey = async (keyId: string) => {
    try {
      await fetchWithAuth(`/api/orgs/api-keys/${keyId}`, { method: 'DELETE' });
      toast.success('API key revoked');
      loadWorkspaceData();
    } catch (err: any) {
      toast.error(err?.message || 'Failed to revoke key');
    }
  };

  const handleCreateOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newOrgName.trim()) return;
    try {
      const res = await fetchWithAuth('/api/orgs', {
        method: 'POST',
        body: JSON.stringify({ name: newOrgName.trim(), industry: newOrgIndustry }),
      });
      toast.success(`Workspace "${res.organization.name}" created`);
      setCreateOrgOpen(false);
      setNewOrgName('');
      await switchOrganization(res.organization.id);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to create organization');
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white flex items-center gap-2">
            <Building2 className="w-6 h-6 text-primary-500" />
            {organization?.name || 'Organization Workspace'}
          </h1>
          <div className="flex flex-wrap items-center gap-2 mt-1 text-xs text-gray-400">
            <Badge variant="info">{(organization?.plan_tier || 'starter').toUpperCase()}</Badge>
            <span>Quota: {organization?.camera_quota ?? 4} cameras</span>
            <span>Retention: {organization?.retention_days ?? 7} days</span>
            {organizations.length > 1 && (
              <span>• {organizations.length} workspaces accessible</span>
            )}
          </div>
        </div>
        <Button onClick={() => setCreateOrgOpen(true)}>
          <Plus className="w-4 h-4 mr-1" /> New Organization
        </Button>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-gray-800 pb-3">
        {[
          { id: 'sites' as const, label: 'Sites & Facilities', icon: MapPin },
          { id: 'team' as const, label: 'Team & 7-Role RBAC', icon: Users },
          { id: 'keys' as const, label: 'API Keys', icon: KeyRound },
          { id: 'audit' as const, label: 'Audit Logs', icon: FileSearch },
        ].map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                tab === item.id
                  ? 'bg-primary-500/20 text-primary-400 border border-primary-500/30'
                  : 'text-gray-400 hover:text-white hover:bg-white/5'
              }`}
            >
              <Icon className="w-4 h-4" />
              {item.label}
            </button>
          );
        })}
      </div>

      {/* Sites Tab */}
      {tab === 'sites' && (
        <div className="grid lg:grid-cols-3 gap-6">
          <Card className="lg:col-span-2 space-y-4">
            <h2 className="text-lg font-semibold text-white">Facility Sites ({sites.length})</h2>
            <div className="space-y-3">
              {sites.map((s) => (
                <div
                  key={s.id}
                  className="p-4 rounded-xl bg-secondary-900/50 border border-gray-800 flex items-center justify-between"
                >
                  <div>
                    <p className="text-sm font-semibold text-white">{s.name}</p>
                    <p className="text-xs text-gray-400">{s.address || 'No physical address recorded'}</p>
                  </div>
                  <Badge variant="default">{s.timezone}</Badge>
                </div>
              ))}
              {sites.length === 0 && (
                <p className="text-sm text-gray-500">No sites configured yet.</p>
              )}
            </div>
          </Card>

          <Card>
            <h2 className="text-lg font-semibold text-white mb-4">Add Facility Site</h2>
            <form onSubmit={handleCreateSite} className="space-y-3">
              <Input
                label="Site Name"
                value={siteName}
                onChange={(e) => setSiteName(e.target.value)}
                placeholder="Plant North"
              />
              <Input
                label="Address"
                value={siteAddress}
                onChange={(e) => setSiteAddress(e.target.value)}
                placeholder="100 Logistics Way"
              />
              <Input
                label="Timezone"
                value={siteTimezone}
                onChange={(e) => setSiteTimezone(e.target.value)}
                placeholder="UTC"
              />
              <Button type="submit" className="w-full">
                Create Site
              </Button>
            </form>
          </Card>
        </div>
      )}

      {/* Team & RBAC Tab */}
      {tab === 'team' && (
        <div className="grid lg:grid-cols-3 gap-6">
          <Card className="lg:col-span-2 space-y-4">
            <h2 className="text-lg font-semibold text-white">Organization Members ({members.length})</h2>
            <div className="space-y-2">
              {members.map((m) => (
                <div
                  key={m.membership_id}
                  className="p-3 rounded-lg bg-secondary-900/50 border border-gray-800 flex items-center justify-between"
                >
                  <div>
                    <p className="text-sm font-medium text-white">{m.name || m.email}</p>
                    <p className="text-xs text-gray-400">{m.email}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="info">{m.role}</Badge>
                    <Badge variant={m.status === 'active' ? 'success' : 'warning'}>{m.status}</Badge>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <div className="space-y-6">
            <Card>
              <h2 className="text-base font-semibold text-white mb-3 flex items-center gap-2">
                <Shield className="w-4 h-4 text-primary-500" /> Invite Team Member
              </h2>
              <form onSubmit={handleInviteMember} className="space-y-3">
                <Input
                  label="Registered User Email"
                  type="email"
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  placeholder="operator@company.com"
                />
                <div>
                  <label className="block text-sm font-medium text-gray-300 mb-1">Role</label>
                  <select
                    value={inviteRole}
                    onChange={(e) => setInviteRole(e.target.value)}
                    className="w-full px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
                  >
                    <option value="org_owner">org_owner</option>
                    <option value="org_admin">org_admin</option>
                    <option value="safety_manager">safety_manager</option>
                    <option value="security_operator">security_operator</option>
                    <option value="analyst">analyst</option>
                    <option value="viewer">viewer</option>
                  </select>
                </div>
                <Button type="submit" className="w-full">Send Invitation</Button>
              </form>
            </Card>

            <Card>
              <h2 className="text-base font-semibold text-white mb-3">Accept Invitation Token</h2>
              <form onSubmit={handleAcceptInvite} className="space-y-3">
                <Input
                  label="Invitation Token"
                  value={acceptToken}
                  onChange={(e) => setAcceptToken(e.target.value)}
                  placeholder="Paste invite token"
                />
                <Button type="submit" variant="secondary" className="w-full">Accept & Switch Org</Button>
              </form>
            </Card>
          </div>
        </div>
      )}

      {/* API Keys Tab */}
      {tab === 'keys' && (
        <div className="space-y-4">
          <Card className="p-5">
            <form onSubmit={handleCreateKey} className="flex flex-col sm:flex-row gap-3">
              <input
                type="text"
                value={newKeyName}
                onChange={(e) => setNewKeyName(e.target.value)}
                placeholder="Edge Gateway / SIEM Key Name"
                className="flex-1 px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-sm text-white"
              />
              <Button type="submit">Generate Scoped API Key</Button>
            </form>
            {revealedKey && (
              <div className="mt-4 p-3 rounded-lg bg-accent-green/10 border border-accent-green/30 flex items-center justify-between gap-3">
                <span className="text-xs font-mono text-accent-green break-all">{revealedKey}</span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard.writeText(revealedKey);
                    setCopiedKey(true);
                    setTimeout(() => setCopiedKey(false), 2000);
                  }}
                  className="p-1.5 rounded bg-black/40 text-accent-green hover:bg-black/60"
                >
                  {copiedKey ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
                </button>
              </div>
            )}
          </Card>

          <Card>
            <h2 className="text-lg font-semibold text-white mb-4">Issued Keys ({apiKeys.length})</h2>
            <div className="space-y-2">
              {apiKeys.map((k) => (
                <div
                  key={k.id}
                  className="p-3 rounded-lg bg-secondary-900/50 border border-gray-800 flex items-center justify-between"
                >
                  <div>
                    <p className="text-sm font-medium text-white">{k.name}</p>
                    <p className="text-xs font-mono text-gray-400">
                      Prefix: {k.key_prefix} • Scopes: {k.scopes.join(', ')}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={k.revoked_at ? 'error' : 'success'}>
                      {k.revoked_at ? 'Revoked' : 'Active'}
                    </Badge>
                    {!k.revoked_at && (
                      <Button size="sm" variant="ghost" onClick={() => handleRevokeKey(k.id)}>
                        <Trash2 className="w-4 h-4 text-accent-red" />
                      </Button>
                    )}
                  </div>
                </div>
              ))}
              {apiKeys.length === 0 && (
                <p className="text-sm text-gray-500">No API keys created or insufficient permissions.</p>
              )}
            </div>
          </Card>
        </div>
      )}

      {/* Audit Logs Tab */}
      {tab === 'audit' && (
        <Card>
          <h2 className="text-lg font-semibold text-white mb-4">Tenant Audit Trail ({auditLogs.length})</h2>
          <div className="space-y-2 max-h-[500px] overflow-y-auto">
            {auditLogs.map((log) => (
              <div
                key={log.id}
                className="p-3 rounded-lg bg-secondary-900/50 border border-gray-800 flex flex-wrap items-center justify-between gap-2 text-xs"
              >
                <div>
                  <span className="font-mono text-primary-400">{log.action}</span>{' '}
                  <span className="text-gray-300">
                    ({log.resource_type}: {log.resource_id})
                  </span>
                </div>
                <span className="text-gray-500 font-mono">{new Date(log.created_at).toLocaleString()}</span>
              </div>
            ))}
            {auditLogs.length === 0 && (
              <p className="text-sm text-gray-500">No audit events recorded yet.</p>
            )}
          </div>
        </Card>
      )}

      {/* Create Organization Modal */}
      <Modal
        isOpen={createOrgOpen}
        onClose={() => setCreateOrgOpen(false)}
        title="Create Additional Organization Workspace"
      >
        <form onSubmit={handleCreateOrg} className="space-y-4">
          <Input
            label="Organization Name"
            value={newOrgName}
            onChange={(e) => setNewOrgName(e.target.value)}
            placeholder="Plant Beta Logistics"
          />
          <div>
            <label className="block text-sm font-medium text-gray-300 mb-1">Industry</label>
            <select
              value={newOrgIndustry}
              onChange={(e) => setNewOrgIndustry(e.target.value)}
              className="w-full px-3 py-2 bg-secondary-900 border border-gray-700 rounded-lg text-white"
            >
              <option value="manufacturing">Manufacturing</option>
              <option value="warehouse">Warehouse & Logistics</option>
              <option value="construction">Construction</option>
              <option value="commercial">Commercial</option>
            </select>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setCreateOrgOpen(false)}>
              Cancel
            </Button>
            <Button type="submit">Create Workspace</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
