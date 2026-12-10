import { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Check, RefreshCw, X } from 'lucide-react';
import { DashboardLayout } from '../components/DashboardLayout';
import { ItemMedia } from '../components/ItemMedia';
import { ClaimStatusText, ItemStatusText, ItemTypeText } from '../components/StatusText';
import { adminApi, extractApiError, itemsApi } from '../services/api';
import type { AdminStats, ItemReport, OwnershipClaim } from '../types';

export function AdminDashboardPage() {
  const [tab, setTab] = useState<'claims' | 'recovered' | 'all'>('claims');
  const [stats, setStats] = useState<AdminStats>({
    totalReports: 0,
    totalLost: 0,
    totalFound: 0,
    pendingClaims: 0,
    recoveredItems: 0,
    recoveryRate: 0,
    totalUsers: 0,
    activeMatches: 0,
  });
  const [claims, setClaims] = useState<OwnershipClaim[]>([]);
  const [recovered, setRecovered] = useState<ItemReport[]>([]);
  const [allItems, setAllItems] = useState<ItemReport[]>([]);
  const [adminNotes, setAdminNotes] = useState<Record<string, string>>({});
  const [processingId, setProcessingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAdminData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [statsRes, claimsRes, recoveredRes, itemsRes] = await Promise.all([
        adminApi.getStats(),
        adminApi.listClaims(),
        adminApi.listRecovered(),
        itemsApi.list({ sort: 'newest' }),
      ]);
      setStats(statsRes.stats);
      setClaims(claimsRes.claims);
      setRecovered(recoveredRes.items);
      setAllItems(itemsRes.items);
    } catch (err) {
      setError(extractApiError(err, 'Unable to load administrator console data.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAdminData();
  }, [loadAdminData]);

  const handleDecision = async (claimId: string, decision: 'approved' | 'rejected') => {
    setProcessingId(claimId);
    setError(null);
    try {
      await adminApi.decideClaim(claimId, decision, adminNotes[claimId] || '');
      await loadAdminData();
    } catch (err) {
      setError(extractApiError(err, 'Unable to record claim decision.'));
    } finally {
      setProcessingId(null);
    }
  };

  const handleMarkRecovered = async (itemId: string) => {
    setProcessingId(itemId);
    setError(null);
    try {
      await adminApi.markRecovered(itemId);
      await loadAdminData();
    } catch (err) {
      setError(extractApiError(err, 'Could not mark item as recovered.'));
    } finally {
      setProcessingId(null);
    }
  };

  return (
    <DashboardLayout
      title="Admin Console"
      section="Campus Security & Operations"
      primaryAction={{
        label: 'Refresh Data',
        onClick: () => void loadAdminData(),
      }}
    >
      {/* KPI Statistics Row */}
      <section aria-label="Campus Lost and Found statistics" className="grid grid-cols-2 lg:grid-cols-5 gap-4 mb-8">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Total Reports</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {stats.totalReports}
          </p>
          <p className="mt-1 text-xs text-slate-500 font-mono tabular-nums">
            {stats.totalLost} Lost · {stats.totalFound} Found
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Pending Claims</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-amber-700 tabular-nums">
            {stats.pendingClaims}
          </p>
          <p className="mt-1 text-xs text-slate-500">Awaiting review</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Recovered Items</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-emerald-700 tabular-nums">
            {stats.recoveredItems}
          </p>
          <p className="mt-1 text-xs text-slate-500">Returned to owners</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Recovery Rate</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-blue-700 tabular-nums">
            {stats.recoveryRate}%
          </p>
          <p className="mt-1 text-xs text-slate-500">Resolved ratio</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 col-span-2 lg:col-span-1">
          <p className="text-xs font-medium text-slate-500">Campus Users</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {stats.totalUsers}
          </p>
          <p className="mt-1 text-xs text-slate-500 font-mono tabular-nums">
            {stats.activeMatches} AI Matches
          </p>
        </div>
      </section>

      {/* Sub-navigation Tabs */}
      <div className="mb-6 flex items-center justify-between gap-4">
        <div className="inline-flex rounded-lg bg-slate-200/70 p-1" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'claims'}
            onClick={() => setTab('claims')}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
              tab === 'claims'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Claims Queue ({claims.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'recovered'}
            onClick={() => setTab('recovered')}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
              tab === 'recovered'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Recovered Registry ({recovered.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'all'}
            onClick={() => setTab('all')}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
              tab === 'all'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            All Campus Items ({allItems.length})
          </button>
        </div>

        <button
          type="button"
          onClick={() => void loadAdminData()}
          className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-300 bg-white text-slate-600 hover:bg-slate-50"
          aria-label="Reload admin console"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {error ? (
        <div
          role="alert"
          className="mb-6 flex items-center gap-2.5 rounded-xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-800"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />
          <span>{error}</span>
        </div>
      ) : null}

      {loading ? (
        <div className="space-y-4">
          {[1, 2].map((n) => (
            <div key={n} className="h-44 rounded-xl border border-slate-200 bg-white animate-pulse" />
          ))}
        </div>
      ) : tab === 'claims' ? (
        claims.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
            <h2 className="font-display text-lg font-semibold text-slate-900">
              No ownership claims in the queue
            </h2>
            <p className="mt-2 text-sm text-slate-600 max-w-md mx-auto">
              When students complete ownership verification for a matched item, their responses and
              AI confidence scores will appear here for approval.
            </p>
          </div>
        ) : (
          <div className="space-y-6">
            {claims.map((claim) => (
              <article key={claim.id} className="rounded-xl border border-slate-200 bg-white overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/70 px-6 py-4">
                  <div className="flex flex-wrap items-center gap-3 text-xs">
                    <span className="font-mono font-bold text-slate-900 tabular-nums">
                      {claim.claimCode}
                    </span>
                    <span className="text-slate-300" aria-hidden="true">·</span>
                    <span className="font-medium text-slate-700">
                      Claimant: {claim.claimantName} ({claim.claimantEmail})
                    </span>
                    {claim.aiConfidence !== null ? (
                      <>
                        <span className="text-slate-300" aria-hidden="true">·</span>
                        <span className="font-mono font-semibold text-blue-700 tabular-nums">
                          AI Verification {claim.aiConfidence}%
                        </span>
                      </>
                    ) : null}
                  </div>
                  <ClaimStatusText status={claim.status} />
                </div>

                <div className="p-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
                  {/* Matched Items */}
                  <div className="lg:col-span-5 space-y-4">
                    {claim.foundItem ? (
                      <div className="flex gap-4">
                        <div className="w-28 shrink-0">
                          <ItemMedia
                            imageUrl={claim.foundItem.imageUrl}
                            alt={claim.foundItem.itemName}
                            category={claim.foundItem.category}
                            className="aspect-[4/3] rounded-lg border border-slate-200"
                          />
                        </div>
                        <div className="min-w-0">
                          <p className="text-xs font-semibold text-emerald-700">
                            Found · {claim.foundItem.reportCode}
                          </p>
                          <p className="text-sm font-semibold text-slate-900 mt-0.5">
                            {claim.foundItem.itemName}
                          </p>
                          <p className="text-xs text-slate-500 mt-0.5">
                            {claim.foundItem.location} · {claim.foundItem.date}
                          </p>
                          {claim.foundItem.hiddenDetail ? (
                            <p className="mt-2 text-xs text-slate-700 bg-amber-50 border border-amber-200 rounded px-2.5 py-1.5">
                              <strong>Finder private note:</strong> {claim.foundItem.hiddenDetail}
                            </p>
                          ) : null}
                        </div>
                      </div>
                    ) : null}

                    {claim.aiAssessment ? (
                      <div className="border-t border-slate-100 pt-3 text-xs text-slate-600 leading-relaxed">
                        <strong className="text-slate-900">AI Verification Summary: </strong>
                        {claim.aiAssessment}
                      </div>
                    ) : null}
                  </div>

                  {/* Verification Q&A + Decision Controls */}
                  <div className="lg:col-span-7 space-y-4 lg:border-l lg:border-slate-200 lg:pl-6">
                    <div className="space-y-3">
                      {claim.questions.map((qa, idx) => (
                        <div key={qa.id} className="text-sm">
                          <p className="text-xs font-medium text-slate-500">
                            Q{idx + 1}: {qa.question}
                          </p>
                          <p className="mt-0.5 text-slate-900">
                            {qa.answer || <span className="italic text-slate-400">Pending student response</span>}
                          </p>
                        </div>
                      ))}
                    </div>

                    {claim.status === 'pending_review' ? (
                      <div className="border-t border-slate-200 pt-4 space-y-3">
                        <input
                          type="text"
                          value={adminNotes[claim.id] || ''}
                          onChange={(e) =>
                            setAdminNotes((prev) => ({ ...prev, [claim.id]: e.target.value }))
                          }
                          placeholder="Optional handover instructions or reason note..."
                          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                        />
                        <div className="flex flex-wrap items-center gap-3">
                          <button
                            type="button"
                            disabled={processingId === claim.id}
                            onClick={() => void handleDecision(claim.id, 'approved')}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-60"
                          >
                            <Check className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Approve &amp; Mark Recovered</span>
                          </button>
                          <button
                            type="button"
                            disabled={processingId === claim.id}
                            onClick={() => void handleDecision(claim.id, 'rejected')}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-4 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:opacity-60"
                          >
                            <X className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Decline Claim</span>
                          </button>
                        </div>
                      </div>
                    ) : claim.reviewedBy ? (
                      <p className="border-t border-slate-100 pt-3 text-xs text-slate-500">
                        Reviewed by <strong className="text-slate-700">{claim.reviewedBy}</strong>
                        {claim.reviewedAt ? ` on ${new Date(claim.reviewedAt).toLocaleString()}` : ''}
                        {claim.adminNote ? ` — "${claim.adminNote}"` : ''}
                      </p>
                    ) : null}
                  </div>
                </div>
              </article>
            ))}
          </div>
        )
      ) : tab === 'recovered' ? (
        recovered.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
            <h2 className="font-display text-lg font-semibold text-slate-900">
              No recovered items logged yet
            </h2>
            <p className="mt-2 text-sm text-slate-600">
              Approved ownership claims and manually recovered campus items are archived here.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600">
                  <th className="px-5 py-3">Code</th>
                  <th className="px-5 py-3">Item</th>
                  <th className="px-5 py-3">Type</th>
                  <th className="px-5 py-3">Location</th>
                  <th className="px-5 py-3 text-right">Recovered On</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 text-sm">
                {recovered.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50">
                    <td className="px-5 py-3.5 font-mono text-xs text-slate-600 tabular-nums">
                      {item.reportCode}
                    </td>
                    <td className="px-5 py-3.5 font-medium text-slate-900">{item.itemName}</td>
                    <td className="px-5 py-3.5">
                      <ItemTypeText type={item.type} />
                    </td>
                    <td className="px-5 py-3.5 text-slate-600">{item.location}</td>
                    <td className="px-5 py-3.5 text-right font-mono text-xs text-slate-500 tabular-nums">
                      {new Date(item.updatedAt).toLocaleDateString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : allItems.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
          <h2 className="font-display text-lg font-semibold text-slate-900">No campus items yet</h2>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600">
                <th className="px-5 py-3">Code</th>
                <th className="px-5 py-3">Item</th>
                <th className="px-5 py-3">Type</th>
                <th className="px-5 py-3">Status</th>
                <th className="px-5 py-3">Reporter</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 text-sm">
              {allItems.map((item) => (
                <tr key={item.id} className="hover:bg-slate-50">
                  <td className="px-5 py-3.5 font-mono text-xs text-slate-600 tabular-nums">
                    {item.reportCode}
                  </td>
                  <td className="px-5 py-3.5">
                    <p className="font-medium text-slate-900">{item.itemName}</p>
                    <p className="text-xs text-slate-500">{item.location}</p>
                  </td>
                  <td className="px-5 py-3.5">
                    <ItemTypeText type={item.type} />
                  </td>
                  <td className="px-5 py-3.5">
                    <ItemStatusText status={item.status} />
                  </td>
                  <td className="px-5 py-3.5 text-slate-600">{item.reporterName}</td>
                  <td className="px-5 py-3.5 text-right">
                    {item.status !== 'recovered' ? (
                      <button
                        type="button"
                        disabled={processingId === item.id}
                        onClick={() => void handleMarkRecovered(item.id)}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap"
                      >
                        Mark Recovered
                      </button>
                    ) : (
                      <span className="text-xs text-slate-400">Completed</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </DashboardLayout>
  );
}
