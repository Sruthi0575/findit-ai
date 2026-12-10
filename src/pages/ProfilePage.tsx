import React, { useEffect, useState } from 'react';
import { AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';
import { DashboardLayout } from '../components/DashboardLayout';
import { useAuth } from '../context/AuthContext';
import { extractApiError, profileApi } from '../services/api';
import type { ProfileStats } from '../types';

export function ProfilePage() {
  const { user, updateLocalUser } = useAuth();
  const [fullName, setFullName] = useState(user?.fullName || '');
  const [campusId, setCampusId] = useState(user?.campusId || '');
  const [department, setDepartment] = useState(user?.department || '');
  const [phone, setPhone] = useState(user?.phone || '');
  const [stats, setStats] = useState<ProfileStats>({
    reportsFiled: 0,
    lostReports: 0,
    foundReports: 0,
    claimsSubmitted: 0,
    itemsRecovered: 0,
  });

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    profileApi
      .get()
      .then((res) => {
        if (!active) return;
        setFullName(res.user.fullName);
        setCampusId(res.user.campusId);
        setDepartment(res.user.department);
        setPhone(res.user.phone);
        setStats(res.stats);
        updateLocalUser(res.user);
      })
      .catch((err) => {
        if (active) setError(extractApiError(err, 'Unable to load profile details.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [updateLocalUser]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSavedNotice(null);
    try {
      const res = await profileApi.update({ fullName, campusId, department, phone });
      updateLocalUser(res.user);
      setSavedNotice('Profile information saved.');
    } catch (err) {
      setError(extractApiError(err, 'Failed to update profile.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <DashboardLayout title="User Profile" section="Account">
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
        {/* Editable Profile Form */}
        <form
          onSubmit={handleSave}
          className="lg:col-span-8 rounded-xl border border-slate-200 bg-white p-6 sm:p-8 space-y-5"
        >
          <div className="border-b border-slate-200 pb-4">
            <h2 className="font-display text-lg font-semibold text-slate-900">
              Campus Account Details
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Keep your campus ID and contact details up to date for desk pickup verification.
            </p>
          </div>

          {error ? (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
            >
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-700" aria-hidden="true" />
              <span>{error}</span>
            </div>
          ) : null}

          {savedNotice ? (
            <div className="flex items-center gap-2.5 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
              <span>{savedNotice}</span>
            </div>
          ) : null}

          {loading ? (
            <div className="space-y-4 animate-pulse">
              <div className="h-10 rounded-lg bg-slate-100" />
              <div className="h-10 rounded-lg bg-slate-100" />
              <div className="h-10 rounded-lg bg-slate-100" />
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
                <div>
                  <label htmlFor="prof-name" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Full Name
                  </label>
                  <input
                    id="prof-name"
                    type="text"
                    required
                    minLength={2}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="prof-email" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Campus Email
                  </label>
                  <input
                    id="prof-email"
                    type="email"
                    disabled
                    value={user?.email || ''}
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-500 cursor-not-allowed"
                  />
                </div>

                <div>
                  <label htmlFor="prof-id" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Campus ID
                  </label>
                  <input
                    id="prof-id"
                    type="text"
                    value={campusId}
                    onChange={(e) => setCampusId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm font-mono text-slate-900 focus:border-blue-600 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="prof-dept" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Department
                  </label>
                  <input
                    id="prof-dept"
                    type="text"
                    value={department}
                    onChange={(e) => setDepartment(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="prof-phone" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Phone Number
                  </label>
                  <input
                    id="prof-phone"
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="prof-role" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Account Role
                  </label>
                  <input
                    id="prof-role"
                    type="text"
                    disabled
                    value={user?.role === 'admin' ? 'Campus Administrator' : 'Student'}
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-500 cursor-not-allowed"
                  />
                </div>
              </div>

              <div className="pt-2 flex justify-end">
                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60"
                >
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
                  <span>{saving ? 'Saving...' : 'Save Changes'}</span>
                </button>
              </div>
            </>
          )}
        </form>

        {/* Personal Activity Summary */}
        <aside className="lg:col-span-4 rounded-xl border border-slate-200 bg-white p-6 space-y-5">
          <h3 className="font-display text-base font-semibold text-slate-900">Activity Summary</h3>
          <dl className="divide-y divide-slate-100 text-sm">
            <div className="py-3 flex items-center justify-between">
              <dt className="text-slate-600">Reports Filed</dt>
              <dd className="font-mono font-semibold text-slate-900 tabular-nums">
                {stats.reportsFiled}
              </dd>
            </div>
            <div className="py-3 flex items-center justify-between">
              <dt className="text-slate-600">Lost Reports</dt>
              <dd className="font-mono font-semibold text-slate-900 tabular-nums">
                {stats.lostReports}
              </dd>
            </div>
            <div className="py-3 flex items-center justify-between">
              <dt className="text-slate-600">Found Reports</dt>
              <dd className="font-mono font-semibold text-slate-900 tabular-nums">
                {stats.foundReports}
              </dd>
            </div>
            <div className="py-3 flex items-center justify-between">
              <dt className="text-slate-600">Claims Submitted</dt>
              <dd className="font-mono font-semibold text-slate-900 tabular-nums">
                {stats.claimsSubmitted}
              </dd>
            </div>
            <div className="py-3 flex items-center justify-between">
              <dt className="text-slate-600">Items Recovered</dt>
              <dd className="font-mono font-semibold text-emerald-700 tabular-nums">
                {stats.itemsRecovered}
              </dd>
            </div>
          </dl>
          {user?.createdAt ? (
            <p className="text-xs text-slate-500 pt-1">
              Member since{' '}
              <span className="font-mono tabular-nums">
                {new Date(user.createdAt).toLocaleDateString()}
              </span>
            </p>
          ) : null}
        </aside>
      </div>
    </DashboardLayout>
  );
}
