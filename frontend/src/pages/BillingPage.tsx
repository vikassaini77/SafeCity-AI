import React, { useEffect, useState } from 'react';
import {
  CreditCard,
  Check,
  Sparkles,
  Camera,
  Clock,
  Receipt,
  ShieldCheck,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { Card, Button, Badge } from '../components/ui';
import { fetchWithAuth } from '../lib/api';
import { useAuthStore } from '../store';

interface PlanDef {
  tier: 'starter' | 'growth' | 'enterprise';
  name: string;
  price_monthly_usd: number;
  camera_quota: number;
  retention_days: number;
  features: string[];
}

interface BillingHistoryItem {
  id: number;
  webhook_event_id: string;
  provider: string;
  event_type: string;
  plan_tier: string;
  amount_usd: number;
  status: string;
  created_at: string;
}

export default function BillingPage() {
  const { activeOrgId, refreshOrgContext } = useAuthStore();
  const [plans, setPlans] = useState<PlanDef[]>([]);
  const [currentPlan, setCurrentPlan] = useState('starter');
  const [camerasUsed, setCamerasUsed] = useState(0);
  const [cameraQuota, setCameraQuota] = useState(4);
  const [retentionDays, setRetentionDays] = useState(7);
  const [aiCost30d, setAiCost30d] = useState(0);
  const [aiTokens30d, setAiTokens30d] = useState(0);
  const [history, setHistory] = useState<BillingHistoryItem[]>([]);
  const [provider, setProvider] = useState<'stripe_sandbox' | 'razorpay_sandbox'>('stripe_sandbox');
  const [upgradingTier, setUpgradingTier] = useState<string | null>(null);

  const loadBilling = async () => {
    try {
      const [planRes, histRes] = await Promise.all([
        fetchWithAuth('/api/billing/plans'),
        fetchWithAuth('/api/billing/history'),
      ]);
      setPlans(planRes.plans || []);
      setCurrentPlan(planRes.current_plan || 'starter');
      setCamerasUsed(planRes.entitlements?.cameras_used ?? 0);
      setCameraQuota(planRes.entitlements?.camera_quota ?? 4);
      setRetentionDays(planRes.entitlements?.retention_days ?? 7);
      setAiCost30d(planRes.ai_usage_30d?.estimated_cost_usd ?? 0);
      setAiTokens30d(planRes.ai_usage_30d?.total_tokens ?? 0);
      setHistory(histRes.events || []);
    } catch (err: any) {
      toast.error(err?.message || 'Unable to load subscription details');
    }
  };

  useEffect(() => {
    loadBilling();
  }, [activeOrgId]);

  const handleSandboxUpgrade = async (tier: 'starter' | 'growth' | 'enterprise') => {
    setUpgradingTier(tier);
    try {
      const res = await fetchWithAuth('/api/billing/sandbox-checkout', {
        method: 'POST',
        body: JSON.stringify({ plan_tier: tier, provider }),
      });
      toast.success(`Sandbox upgraded to ${tier.toUpperCase()} (session ${res.checkout_session_id})`);
      await Promise.all([loadBilling(), refreshOrgContext()]);
    } catch (err: any) {
      toast.error(err?.message || 'Checkout requires org_owner or org_admin role');
    } finally {
      setUpgradingTier(null);
    }
  };

  const quotaPct = Math.min(100, cameraQuota > 0 ? Math.round((camerasUsed / cameraQuota) * 100) : 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-heading font-bold text-white flex items-center gap-2">
            <CreditCard className="w-6 h-6 text-primary-500" />
            Subscription, Quotas & Sandbox Billing
          </h1>
          <p className="text-gray-400 text-sm mt-1">
            Manage camera entitlements, evidence retention, and AI inference metering (Sandbox test mode only)
          </p>
        </div>

        <div className="flex items-center gap-3">
          <Badge variant="warning">Sandbox Billing Active (No Real Charges)</Badge>
          <select
            value={provider}
            onChange={(e) => setProvider(e.target.value as any)}
            className="px-3 py-1.5 bg-secondary-900 border border-gray-700 rounded-lg text-xs text-white"
          >
            <option value="stripe_sandbox">Stripe Sandbox</option>
            <option value="razorpay_sandbox">Razorpay Sandbox</option>
          </select>
        </div>
      </div>

      {/* Current Entitlements & Metered Usage */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Card>
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-gray-400">Active Plan</span>
            <ShieldCheck className="w-4 h-4 text-primary-500" />
          </div>
          <p className="text-2xl font-heading font-bold text-white uppercase">{currentPlan}</p>
          <p className="text-xs text-gray-500 mt-1 flex items-center gap-1">
            <Clock className="w-3 h-3" /> {retentionDays}-day incident retention
          </p>
        </Card>

        <Card>
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-gray-400">Metered Camera Quota</span>
            <Camera className="w-4 h-4 text-accent-green" />
          </div>
          <p className="text-2xl font-heading font-bold text-white">
            {camerasUsed} / {cameraQuota}
          </p>
          <div className="w-full h-2 bg-secondary-900 rounded-full mt-2 overflow-hidden">
            <div
              className={`h-full rounded-full ${quotaPct >= 90 ? 'bg-accent-red' : 'bg-primary-500'}`}
              style={{ width: `${quotaPct}%` }}
            />
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-gray-400">30-Day AI Metering</span>
            <Sparkles className="w-4 h-4 text-accent-yellow" />
          </div>
          <p className="text-2xl font-heading font-bold text-white">
            ${aiCost30d.toFixed(4)}
          </p>
          <p className="text-xs text-gray-500 mt-1">{aiTokens30d.toLocaleString()} total tokens billed</p>
        </Card>
      </div>

      {/* Plan Catalog */}
      <div className="grid md:grid-cols-3 gap-6">
        {plans.map((p) => {
          const isCurrent = currentPlan === p.tier;
          return (
            <Card
              key={p.tier}
              className={`flex flex-col justify-between p-6 ${
                isCurrent ? 'border-primary-500/60 bg-primary-500/5' : ''
              }`}
            >
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-lg font-heading font-bold text-white">{p.name}</h2>
                  {isCurrent && <Badge variant="success">Current Plan</Badge>}
                </div>
                <div className="flex items-baseline gap-1">
                  <span className="text-3xl font-heading font-bold text-white">
                    ${p.price_monthly_usd}
                  </span>
                  <span className="text-xs text-gray-400">/ month</span>
                </div>
                <ul className="space-y-2 text-xs text-gray-300">
                  {p.features.map((feat) => (
                    <li key={feat} className="flex items-start gap-2">
                      <Check className="w-4 h-4 text-accent-green shrink-0" />
                      <span>{feat}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="pt-6">
                <Button
                  className="w-full"
                  variant={isCurrent ? 'secondary' : 'primary'}
                  disabled={isCurrent}
                  isLoading={upgradingTier === p.tier}
                  onClick={() => handleSandboxUpgrade(p.tier)}
                >
                  {isCurrent ? 'Active Tier' : `Switch via Sandbox Checkout`}
                </Button>
              </div>
            </Card>
          );
        })}
      </div>

      {/* Billing Ledger */}
      <Card>
        <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
          <Receipt className="w-5 h-5 text-primary-500" />
          Subscription & Webhook Ledger ({history.length})
        </h2>
        <div className="space-y-2">
          {history.map((item) => (
            <div
              key={item.id}
              className="p-3 rounded-lg bg-secondary-900/50 border border-gray-800 flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div>
                <span className="font-mono text-primary-400">{item.webhook_event_id}</span>{' '}
                <span className="text-white font-medium">• {item.plan_tier.toUpperCase()}</span>{' '}
                <span className="text-gray-400">({item.provider} / {item.event_type})</span>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-white font-mono">${item.amount_usd.toFixed(2)}</span>
                <Badge variant="success" size="sm">{item.status}</Badge>
                <span className="text-gray-500 font-mono">
                  {new Date(item.created_at).toLocaleString()}
                </span>
              </div>
            </div>
          ))}
          {history.length === 0 && (
            <p className="text-sm text-gray-500">No sandbox transactions recorded yet.</p>
          )}
        </div>
      </Card>
    </div>
  );
}
