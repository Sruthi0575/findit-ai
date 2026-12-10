import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, Loader2, RefreshCw } from 'lucide-react';
import { DashboardLayout } from '../components/DashboardLayout';
import { ItemMedia } from '../components/ItemMedia';
import { ClaimStatusText, ItemStatusText } from '../components/StatusText';
import { extractApiError, matchesApi } from '../services/api';
import type { MatchItem } from '../types';

export function MatchesPage() {
  const navigate = useNavigate();
  const [matches, setMatches] = useState<MatchItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [minConfidence, setMinConfidence] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [scanMessage, setScanMessage] = useState<string | null>(null);

  const loadMatches = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await matchesApi.list(minConfidence);
      setMatches(data.matches);
    } catch (err) {
      setError(extractApiError(err, 'Unable to load AI match results.'));
    } finally {
      setLoading(false);
    }
  }, [minConfidence]);

  useEffect(() => {
    void loadMatches();
  }, [loadMatches]);

  const handleRunScan = async () => {
    setScanning(true);
    setError(null);
    setScanMessage(null);
    try {
      const result = await matchesApi.runScan();
      setScanMessage(result.message);
      await loadMatches();
    } catch (err) {
      setError(extractApiError(err, 'AI matching scan could not complete.'));
    } finally {
      setScanning(false);
    }
  };

  return (
    <DashboardLayout
      title="AI Match Results"
      section="Multi-Agent Matching"
      primaryAction={{
        label: scanning ? 'Scanning...' : 'Run AI Match Scan',
        onClick: () => {
          if (!scanning) void handleRunScan();
        },
      }}
    >
      {/* Controls Bar */}
      <div className="mb-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <p className="text-sm text-slate-600">
          Candidate lost and found pairs ranked by visual intelligence and campus context proximity.
        </p>

        <div className="flex items-center gap-3 shrink-0">
          <div className="inline-flex rounded-lg bg-slate-200/70 p-1" role="group" aria-label="Minimum match score">
            {[
              { label: 'All (35%+)', value: 0 },
              { label: '60%+', value: 60 },
              { label: '80%+', value: 80 },
            ].map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setMinConfidence(opt.value)}
                className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
                  minConfidence === opt.value
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => void loadMatches()}
            className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-300 bg-white text-slate-600 hover:bg-slate-50"
            aria-label="Refresh matches"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {scanMessage ? (
        <div className="mb-6 rounded-xl border border-blue-200 bg-blue-50 px-5 py-3.5 text-sm text-blue-900">
          {scanMessage}
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="mb-6 flex items-center justify-between gap-4 rounded-xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-800"
        >
          <div className="flex items-center gap-2.5">
            <AlertCircle className="h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />
            <span>{error}</span>
          </div>
          <button
            type="button"
            onClick={() => void loadMatches()}
            className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-red-800 border border-red-200 hover:bg-red-100 whitespace-nowrap"
          >
            Retry
          </button>
        </div>
      ) : null}

      {loading ? (
        <div className="space-y-4">
          {[1, 2].map((s) => (
            <div key={s} className="h-56 rounded-xl border border-slate-200 bg-white animate-pulse" />
          ))}
        </div>
      ) : matches.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
          <h2 className="font-display text-lg font-semibold text-slate-900">
            No AI matches available yet
          </h2>
          <p className="mt-2 text-sm text-slate-600 max-w-lg mx-auto">
            Once both lost and found reports are submitted, FindIt AI compares uploaded images and
            campus details automatically. You can also trigger a manual scan anytime.
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              disabled={scanning}
              onClick={() => void handleRunScan()}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-60"
            >
              {scanning ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              <span>Run AI Match Scan</span>
            </button>
            <Link
              to="/report-lost"
              className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Report Lost Item
            </Link>
          </div>
        </div>
      ) : (
        <div className="space-y-6">
          {matches.map((match) => {
            const scoreColor =
              match.matchPercentage >= 80
                ? 'text-emerald-700'
                : match.matchPercentage >= 60
                ? 'text-blue-700'
                : 'text-amber-700';
            const barColor =
              match.matchPercentage >= 80
                ? 'bg-emerald-600'
                : match.matchPercentage >= 60
                ? 'bg-blue-600'
                : 'bg-amber-600';

            return (
              <article
                key={match.id}
                className="rounded-xl border border-slate-200 bg-white overflow-hidden"
              >
                {/* Header Summary Strip */}
                <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4 border-b border-slate-200 px-6 py-4 bg-slate-50/60">
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    <div className="flex items-baseline gap-2">
                      <span className={`font-mono text-2xl font-bold tabular-nums ${scoreColor}`}>
                        {match.matchPercentage}%
                      </span>
                      <span className="text-xs font-medium text-slate-500">Match Confidence</span>
                    </div>
                    <span className="text-slate-300 hidden sm:inline" aria-hidden="true">|</span>
                    <div className="flex items-center gap-4 text-xs text-slate-600 font-mono tabular-nums">
                      <span>Visual {match.visualScore}%</span>
                      <span>Context {match.contextScore}%</span>
                    </div>
                  </div>

                  <div className="flex items-center gap-4">
                    {match.claimStatus ? <ClaimStatusText status={match.claimStatus} /> : null}
                    <button
                      type="button"
                      onClick={() => navigate(`/verify/${match.id}`)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-blue-700 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-800 transition-colors whitespace-nowrap"
                    >
                      <span>
                        {match.claimId ? 'View Verification' : 'Verify Ownership'}
                      </span>
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </div>

                {/* Progress Bar */}
                <div className="h-1 w-full bg-slate-100">
                  <div
                    className={`h-full ${barColor}`}
                    style={{ width: `${match.matchPercentage}%` }}
                  />
                </div>

                {/* Side-by-Side Comparison */}
                <div className="grid grid-cols-1 lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-slate-200">
                  {/* Lost Report */}
                  <div className="p-6 flex flex-col sm:flex-row gap-5">
                    <div className="w-full sm:w-40 shrink-0">
                      <ItemMedia
                        imageUrl={match.lostItem.imageUrl}
                        alt={match.lostItem.itemName}
                        category={match.lostItem.category}
                        className="aspect-[4/3] rounded-lg border border-slate-200"
                      />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-semibold text-red-700">Lost Report · {match.lostItem.reportCode}</span>
                        <ItemStatusText status={match.lostItem.status} />
                      </div>
                      <h3 className="mt-1.5 font-display text-base font-semibold text-slate-900">
                        {match.lostItem.itemName}
                      </h3>
                      <p className="mt-1 text-sm text-slate-600 line-clamp-2">
                        {match.lostItem.description}
                      </p>
                      <p className="mt-2.5 text-xs text-slate-500">
                        {match.lostItem.location} · <span className="font-mono tabular-nums">{match.lostItem.date} {match.lostItem.time}</span>
                      </p>
                    </div>
                  </div>

                  {/* Found Report */}
                  <div className="p-6 flex flex-col sm:flex-row gap-5">
                    <div className="w-full sm:w-40 shrink-0">
                      <ItemMedia
                        imageUrl={match.foundItem.imageUrl}
                        alt={match.foundItem.itemName}
                        category={match.foundItem.category}
                        className="aspect-[4/3] rounded-lg border border-slate-200"
                      />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-semibold text-emerald-700">Found Report · {match.foundItem.reportCode}</span>
                        <ItemStatusText status={match.foundItem.status} />
                      </div>
                      <h3 className="mt-1.5 font-display text-base font-semibold text-slate-900">
                        {match.foundItem.itemName}
                      </h3>
                      <p className="mt-1 text-sm text-slate-600 line-clamp-2">
                        {match.foundItem.description}
                      </p>
                      <p className="mt-2.5 text-xs text-slate-500">
                        {match.foundItem.location} · <span className="font-mono tabular-nums">{match.foundItem.date} {match.foundItem.time}</span>
                      </p>
                    </div>
                  </div>
                </div>

                {/* Agent Reasoning Footer */}
                <div className="border-t border-slate-200 px-6 py-4 bg-slate-50/40 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 text-xs">
                  <p className="text-slate-700 leading-relaxed">
                    <span className="font-semibold text-slate-900">Agent analysis: </span>
                    {match.agentReasoning}
                  </p>
                  {match.matchedAttributes.length > 0 ? (
                    <p className="text-slate-500 shrink-0">
                      {match.matchedAttributes.join(' · ')}
                    </p>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </DashboardLayout>
  );
}
