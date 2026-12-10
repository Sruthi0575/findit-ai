import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';
import { DashboardLayout } from '../components/DashboardLayout';
import { ItemMedia } from '../components/ItemMedia';
import { ClaimStatusText } from '../components/StatusText';
import { useAuth } from '../context/AuthContext';
import { claimsApi, extractApiError, matchesApi } from '../services/api';
import type { ItemReport, MatchItem, OwnershipClaim } from '../types';

export function VerificationPage() {
  const { matchId } = useParams<{ matchId?: string }>();
  const navigate = useNavigate();
  const { refreshUnreadCount } = useAuth();

  const [availableMatches, setAvailableMatches] = useState<MatchItem[]>([]);
  const [loadingMatches, setLoadingMatches] = useState(!matchId);

  const [initiating, setInitiating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [claim, setClaim] = useState<OwnershipClaim | null>(null);
  const [lostItem, setLostItem] = useState<ItemReport | null>(null);
  const [foundItem, setFoundItem] = useState<ItemReport | null>(null);
  const [matchPercentage, setMatchPercentage] = useState<number | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});

  const initiateVerification = useCallback(async (targetMatchId: string) => {
    setInitiating(true);
    setError(null);
    try {
      const data = await claimsApi.initiate(targetMatchId);
      setClaim(data.claim);
      setLostItem(data.lostItem);
      setFoundItem(data.foundItem);
      setMatchPercentage(data.match.matchPercentage);
      const initialAnswers: Record<string, string> = {};
      for (const q of data.claim.questions) {
        initialAnswers[q.id] = q.answer || '';
      }
      setAnswers(initialAnswers);
    } catch (err) {
      setError(extractApiError(err, 'Could not generate ownership verification questions.'));
    } finally {
      setInitiating(false);
    }
  }, []);

  useEffect(() => {
    if (matchId) {
      void initiateVerification(matchId);
    } else {
      setClaim(null);
      setLoadingMatches(true);
      matchesApi
        .list(0)
        .then((res) => setAvailableMatches(res.matches))
        .catch((err) => setError(extractApiError(err, 'Unable to load candidate matches.')))
        .finally(() => setLoadingMatches(false));
    }
  }, [matchId, initiateVerification]);

  const handleSubmitAnswers = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!claim) return;
    setError(null);
    setSubmitting(true);
    try {
      const payload = claim.questions.map((q) => ({
        id: q.id,
        answer: (answers[q.id] || '').trim(),
      }));
      const res = await claimsApi.submitVerification(claim.id, payload);
      setClaim(res.claim);
      void refreshUnreadCount();
    } catch (err) {
      setError(extractApiError(err, 'Unable to submit verification responses.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <DashboardLayout
      title="Ownership Verification"
      section="Multi-Agent Verification"
      primaryAction={{ label: 'Back to AI Matches', to: '/matches' }}
    >
      {error ? (
        <div
          role="alert"
          className="mb-6 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-800"
        >
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-700" aria-hidden="true" />
          <span>{error}</span>
        </div>
      ) : null}

      {!matchId ? (
        <div className="space-y-6">
          <p className="text-sm text-slate-600">
            Select a matched pair below to launch the AI Ownership Verification questionnaire.
          </p>

          {loadingMatches ? (
            <div className="space-y-3">
              {[1, 2].map((n) => (
                <div key={n} className="h-24 rounded-xl border border-slate-200 bg-white animate-pulse" />
              ))}
            </div>
          ) : availableMatches.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
              <h2 className="font-display text-lg font-semibold text-slate-900">
                No matches ready for verification
              </h2>
              <p className="mt-2 text-sm text-slate-600 max-w-md mx-auto">
                File a lost or found report and run AI matching first. Once a match is detected,
                you can verify ownership right here.
              </p>
              <Link
                to="/matches"
                className="mt-6 inline-block rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-800"
              >
                Open AI Match Results
              </Link>
            </div>
          ) : (
            <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white">
              {availableMatches.map((m) => (
                <div
                  key={m.id}
                  className="p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 text-xs text-slate-500">
                      <span className="font-mono font-semibold text-blue-700 tabular-nums">
                        {m.matchPercentage}% Match
                      </span>
                      <span aria-hidden="true">·</span>
                      <span>{m.lostItem.category}</span>
                      {m.claimStatus ? (
                        <>
                          <span aria-hidden="true">·</span>
                          <ClaimStatusText status={m.claimStatus} />
                        </>
                      ) : null}
                    </div>
                    <h3 className="mt-1 font-display text-base font-semibold text-slate-900 truncate">
                      {m.lostItem.itemName} ↔ {m.foundItem.itemName}
                    </h3>
                    <p className="mt-0.5 text-xs text-slate-500 truncate">
                      Lost at {m.lostItem.location} · Found at {m.foundItem.location}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => navigate(`/verify/${m.id}`)}
                    className="rounded-lg bg-blue-700 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-800 transition-colors whitespace-nowrap shrink-0"
                  >
                    {m.claimId ? 'Open Claim' : 'Start Verification'}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : initiating ? (
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center space-y-3">
          <Loader2 className="h-6 w-6 animate-spin text-blue-700 mx-auto" aria-hidden="true" />
          <p className="text-sm font-medium text-slate-900">
            Generating tailored ownership verification questions...
          </p>
          <p className="text-xs text-slate-500">
            The Verification Agent is reviewing visual attributes and report context.
          </p>
        </div>
      ) : claim && lostItem && foundItem ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          {/* Questionnaire / Status Column */}
          <div className="lg:col-span-8 rounded-xl border border-slate-200 bg-white p-6 sm:p-8 space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-5">
              <div>
                <p className="text-xs font-mono text-slate-500 tabular-nums">
                  Claim {claim.claimCode}
                  {matchPercentage !== null ? ` · ${matchPercentage}% AI Match` : ''}
                </p>
                <h2 className="mt-1 font-display text-xl font-bold text-slate-900">
                  Verify Ownership of {foundItem.itemName}
                </h2>
              </div>
              <ClaimStatusText status={claim.status} />
            </div>

            {claim.status === 'awaiting_answers' ? (
              <form onSubmit={handleSubmitAnswers} className="space-y-6">
                <p className="text-sm text-slate-600 leading-relaxed">
                  Answer each question accurately based on your lost item. Your responses are
                  evaluated by FindIt AI and forwarded to a Campus Administrator for final release
                  approval.
                </p>

                {claim.questions.map((qa, index) => (
                  <div key={qa.id}>
                    <label
                      htmlFor={`q-${qa.id}`}
                      className="block text-sm font-semibold text-slate-900 mb-2"
                    >
                      {index + 1}. {qa.question}
                    </label>
                    <textarea
                      id={`q-${qa.id}`}
                      required
                      minLength={2}
                      rows={3}
                      value={answers[qa.id] ?? ''}
                      onChange={(e) =>
                        setAnswers((prev) => ({ ...prev, [qa.id]: e.target.value }))
                      }
                      placeholder="Provide specific details only the true owner would know..."
                      className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                    />
                  </div>
                ))}

                <div className="flex items-center justify-end gap-3 pt-2">
                  <Link
                    to="/matches"
                    className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Cancel
                  </Link>
                  <button
                    type="submit"
                    disabled={submitting}
                    className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        <span>Evaluating Responses...</span>
                      </>
                    ) : (
                      <span>Submit Verification Answers</span>
                    )}
                  </button>
                </div>
              </form>
            ) : (
              <div className="space-y-6">
                <div className="flex items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <CheckCircle2 className="h-5 w-5 text-emerald-700 shrink-0 mt-0.5" aria-hidden="true" />
                  <div className="text-sm">
                    <p className="font-semibold text-slate-900">
                      {claim.status === 'approved'
                        ? 'Ownership Verified & Approved'
                        : claim.status === 'rejected'
                        ? 'Claim Reviewed — Not Approved'
                        : 'Responses Submitted for Campus Admin Review'}
                    </p>
                    {claim.aiConfidence !== null ? (
                      <p className="mt-1 text-slate-600">
                        Verification Agent Confidence:{' '}
                        <span className="font-mono font-semibold text-slate-900 tabular-nums">
                          {claim.aiConfidence}%
                        </span>
                      </p>
                    ) : null}
                    {claim.aiAssessment ? (
                      <p className="mt-1.5 text-xs text-slate-600 leading-relaxed">
                        {claim.aiAssessment}
                      </p>
                    ) : null}
                    {claim.adminNote ? (
                      <p className="mt-2 text-xs text-slate-700">
                        <strong>Administrator note:</strong> {claim.adminNote}
                      </p>
                    ) : null}
                  </div>
                </div>

                <div className="space-y-4">
                  <h3 className="text-sm font-semibold text-slate-900">Submitted Q&amp;A</h3>
                  {claim.questions.map((qa, idx) => (
                    <div key={qa.id} className="border-b border-slate-100 pb-3 last:border-0">
                      <p className="text-xs font-medium text-slate-500">
                        {idx + 1}. {qa.question}
                      </p>
                      <p className="mt-1 text-sm text-slate-900">{qa.answer}</p>
                    </div>
                  ))}
                </div>

                <div className="flex items-center gap-3 pt-2">
                  <Link
                    to="/my-reports"
                    className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800"
                  >
                    Track in My Reports
                  </Link>
                  <Link
                    to="/dashboard"
                    className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Return to Dashboard
                  </Link>
                </div>
              </div>
            )}
          </div>

          {/* Matched Item Reference Column */}
          <aside className="lg:col-span-4 rounded-xl border border-slate-200 bg-white p-6 space-y-5">
            <h3 className="font-display text-base font-semibold text-slate-900">Matched Pair</h3>
            <div className="space-y-4">
              <div>
                <ItemMedia
                  imageUrl={foundItem.imageUrl}
                  alt={foundItem.itemName}
                  category={foundItem.category}
                  className="aspect-[4/3] rounded-lg border border-slate-200 mb-2.5"
                />
                <p className="text-xs font-semibold text-emerald-700">
                  Found Item · {foundItem.reportCode}
                </p>
                <p className="text-sm font-semibold text-slate-900 mt-0.5">{foundItem.itemName}</p>
                <p className="text-xs text-slate-500 mt-0.5">
                  {foundItem.location} · {foundItem.date}
                </p>
                {foundItem.dropoffLocation ? (
                  <p className="text-xs text-slate-600 mt-1">
                    Holding desk: {foundItem.dropoffLocation}
                  </p>
                ) : null}
              </div>

              <div className="border-t border-slate-200 pt-4">
                <p className="text-xs font-semibold text-red-700">
                  Your Lost Report · {lostItem.reportCode}
                </p>
                <p className="text-sm font-semibold text-slate-900 mt-0.5">{lostItem.itemName}</p>
                <p className="text-xs text-slate-500 mt-0.5">
                  {lostItem.location} · {lostItem.date}
                </p>
              </div>
            </div>
          </aside>
        </div>
      ) : null}
    </DashboardLayout>
  );
}
