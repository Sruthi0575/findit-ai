import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, Trash2 } from 'lucide-react';
import { DashboardLayout } from '../components/DashboardLayout';
import { ItemMedia } from '../components/ItemMedia';
import { ClaimStatusText, ItemStatusText, ItemTypeText } from '../components/StatusText';
import { extractApiError, itemsApi } from '../services/api';
import type { ItemReport, OwnershipClaim } from '../types';

export function MyReportsPage() {
  const [tab, setTab] = useState<'reports' | 'claims'>('reports');
  const [items, setItems] = useState<ItemReport[]>([]);
  const [claims, setClaims] = useState<OwnershipClaim[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await itemsApi.myReports();
      setItems(data.items);
      setClaims(data.claims);
    } catch (err) {
      setError(extractApiError(err, 'Unable to load your reports and claims.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleDelete = async (itemId: string) => {
    setDeletingId(itemId);
    setError(null);
    try {
      await itemsApi.deleteReport(itemId);
      setItems((prev) => prev.filter((item) => item.id !== itemId));
      setClaims((prev) => prev.filter((c) => c.lostItemId !== itemId && c.foundItemId !== itemId));
    } catch (err) {
      setError(extractApiError(err, 'Failed to delete report.'));
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <DashboardLayout
      title="My Reports"
      section="Student Portal"
      primaryAction={{ label: 'Report Lost Item', to: '/report-lost' }}
    >
      <div className="mb-6 flex items-center justify-between gap-4">
        <div className="inline-flex rounded-lg bg-slate-200/70 p-1" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'reports'}
            onClick={() => setTab('reports')}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
              tab === 'reports'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Filed Reports ({items.length})
          </button>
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
            Ownership Claims ({claims.length})
          </button>
        </div>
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
          {[1, 2].map((s) => (
            <div key={s} className="h-28 rounded-xl border border-slate-200 bg-white animate-pulse" />
          ))}
        </div>
      ) : tab === 'reports' ? (
        items.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
            <h2 className="font-display text-lg font-semibold text-slate-900">
              You have not filed any reports yet
            </h2>
            <p className="mt-2 text-sm text-slate-600 max-w-md mx-auto">
              Submit a lost or found report to track its matching progress and recovery status here.
            </p>
            <div className="mt-6 flex flex-wrap justify-center gap-3">
              <Link
                to="/report-lost"
                className="rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-800"
              >
                Report Lost Item
              </Link>
              <Link
                to="/report-found"
                className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                Report Found Item
              </Link>
            </div>
          </div>
        ) : (
          <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white overflow-hidden">
            {items.map((item) => (
              <div
                key={item.id}
                className="p-5 flex flex-col md:flex-row md:items-center gap-5"
              >
                <div className="w-full md:w-32 shrink-0">
                  <ItemMedia
                    imageUrl={item.imageUrl}
                    alt={item.itemName}
                    category={item.category}
                    className="aspect-[4/3] rounded-lg border border-slate-200"
                  />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <ItemTypeText type={item.type} />
                    <span className="text-slate-300" aria-hidden="true">·</span>
                    <span className="font-mono text-slate-500 tabular-nums">{item.reportCode}</span>
                    <span className="text-slate-300" aria-hidden="true">·</span>
                    <ItemStatusText status={item.status} />
                  </div>
                  <h3 className="mt-1 font-display text-base font-semibold text-slate-900">
                    {item.itemName}
                  </h3>
                  <p className="mt-1 text-sm text-slate-600 line-clamp-2">{item.description}</p>
                  <p className="mt-2 text-xs text-slate-500">
                    {item.category} · {item.location} ·{' '}
                    <span className="font-mono tabular-nums">
                      {item.date} {item.time}
                    </span>
                  </p>
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <Link
                    to="/matches"
                    className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
                  >
                    AI Matches
                  </Link>
                  <button
                    type="button"
                    disabled={deletingId === item.id}
                    onClick={() => void handleDelete(item.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50 whitespace-nowrap"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{deletingId === item.id ? 'Removing...' : 'Delete'}</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )
      ) : claims.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
          <h2 className="font-display text-lg font-semibold text-slate-900">
            No ownership claims submitted yet
          </h2>
          <p className="mt-2 text-sm text-slate-600 max-w-md mx-auto">
            When you initiate ownership verification from AI Match Results, your claim progress
            appears here.
          </p>
          <Link
            to="/matches"
            className="mt-6 inline-block rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-800"
          >
            Browse AI Matches
          </Link>
        </div>
      ) : (
        <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white overflow-hidden">
          {claims.map((claim) => (
            <div key={claim.id} className="p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-mono font-semibold text-slate-700 tabular-nums">
                    {claim.claimCode}
                  </span>
                  <span className="text-slate-300" aria-hidden="true">·</span>
                  <ClaimStatusText status={claim.status} />
                  {claim.aiConfidence !== null ? (
                    <>
                      <span className="text-slate-300" aria-hidden="true">·</span>
                      <span className="font-mono text-slate-500 tabular-nums">
                        Verification Score {claim.aiConfidence}%
                      </span>
                    </>
                  ) : null}
                </div>
                <h3 className="font-display text-base font-semibold text-slate-900">
                  {claim.foundItem?.itemName || 'Matched Found Item'}
                </h3>
                {claim.adminNote ? (
                  <p className="text-xs text-slate-600">
                    <span className="font-semibold text-slate-800">Admin note: </span>
                    {claim.adminNote}
                  </p>
                ) : null}
              </div>

              <Link
                to={`/verify/${claim.matchId}`}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap shrink-0"
              >
                {claim.status === 'awaiting_answers' ? 'Complete Verification' : 'View Claim'}
              </Link>
            </div>
          ))}
        </div>
      )}
    </DashboardLayout>
  );
}
