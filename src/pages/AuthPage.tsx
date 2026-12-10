import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, Loader2, Shield } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { authApi, extractApiError } from '../services/api';
import type { AdminStatus } from '../types';

type AuthMode = 'login' | 'register' | 'admin';

export function AuthPage({ initialMode = 'login' }: { initialMode?: AuthMode }) {
  const navigate = useNavigate();
  const { login, register, setupAdmin, sessionNotice, clearSessionNotice } = useAuth();

  const [mode, setMode] = useState<AuthMode>(initialMode);
  const [loginPortal, setLoginPortal] = useState<'student' | 'admin'>('student');
  const [adminStatus, setAdminStatus] = useState<AdminStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Shared fields
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [campusId, setCampusId] = useState('');
  const [department, setDepartment] = useState('');
  const [phone, setPhone] = useState('');
  const [adminPasscode, setAdminPasscode] = useState('');

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  useEffect(() => {
    let active = true;
    authApi
      .getAdminStatus()
      .then((status) => {
        if (active) setAdminStatus(status);
      })
      .catch(() => {
        // Non-blocking
      });
    return () => {
      active = false;
    };
  }, []);

  const switchMode = (next: AuthMode) => {
    setMode(next);
    setError(null);
    clearSessionNotice();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    clearSessionNotice();
    setLoading(true);
    try {
      if (mode === 'login') {
        const user = await login(email, password, loginPortal);
        navigate(user.role === 'admin' ? '/admin' : '/dashboard', { replace: true });
      } else if (mode === 'register') {
        await register({ fullName, email, password, campusId, department, phone });
        navigate('/dashboard', { replace: true });
      } else {
        await setupAdmin({ fullName, email, password, adminPasscode, department, phone });
        navigate('/admin', { replace: true });
      }
    } catch (err) {
      setError(extractApiError(err, 'Authentication failed. Please check your details.'));
    } finally {
      setLoading(false);
    }
  };

  const canShowAdminForm =
    adminStatus === null || adminStatus.canClaimInitialAdmin || adminStatus.passcodeRequired;

  return (
    <div className="min-h-screen bg-slate-50 grid grid-cols-1 lg:grid-cols-12 items-stretch">
      {/* Editorial Campus Visual Column */}
      <div className="relative hidden lg:flex lg:col-span-5 flex-col justify-between overflow-hidden bg-slate-900 text-white">
        <img
          src="/src/assets/images/campus_library_atrium_1796886418264.jpg"
          alt="Sunlit university library atrium and student commons"
          referrerPolicy="no-referrer"
          className="absolute inset-0 h-full w-full object-cover"
        />
        <div
          className="absolute inset-0 bg-gradient-to-t from-slate-950/90 via-slate-950/45 to-slate-950/35"
          aria-hidden="true"
        />

        <div className="relative z-10 p-10">
          <span className="font-display text-xl font-bold tracking-tight text-white">
            FindIt AI
          </span>
        </div>

        <div className="relative z-10 p-10 space-y-6">
          <div className="space-y-3 max-w-md">
            <h2 className="font-display text-3xl font-bold tracking-tight leading-tight text-white">
              Campus recovery powered by visual intelligence.
            </h2>
            <p className="text-sm leading-relaxed text-slate-200">
              Report lost or found belongings with a photo. Multi-agent matching compares visual
              traits, campus locations, and timestamps while protecting ownership verification.
            </p>
          </div>

          <div className="grid grid-cols-3 gap-6 border-t border-white/20 pt-6 text-xs text-slate-200">
            <div>
              <p className="font-semibold text-white">Image Intelligence</p>
              <p className="mt-1 text-slate-300">Extracts color, brand, and wear markers.</p>
            </div>
            <div>
              <p className="font-semibold text-white">Automated Matching</p>
              <p className="mt-1 text-slate-300">Scores lost and found reports in real time.</p>
            </div>
            <div>
              <p className="font-semibold text-white">Verified Handover</p>
              <p className="mt-1 text-slate-300">Question-based checks before desk release.</p>
            </div>
          </div>
        </div>
      </div>

      {/* Form Column */}
      <div className="lg:col-span-7 flex flex-col justify-center px-6 py-10 sm:px-12 lg:px-16">
        <div className="w-full max-w-md mx-auto">
          <div className="mb-8">
            <div className="lg:hidden mb-6">
              <span className="font-display text-xl font-bold tracking-tight text-slate-900">
                FindIt AI
              </span>
            </div>
            <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">
              {mode === 'login'
                ? 'Sign in to FindIt AI'
                : mode === 'register'
                ? 'Create a student account'
                : 'Campus administrator setup'}
            </h1>
            <p className="mt-2 text-sm text-slate-600">
              {mode === 'login'
                ? 'Access campus lost & found reports, AI match results, and claim status.'
                : mode === 'register'
                ? 'Register with your campus email to report items and verify ownership.'
                : adminStatus?.canClaimInitialAdmin
                ? 'Claim the initial campus administrator account to manage claims and recoveries.'
                : 'Register a campus administrator account using your organization passcode.'}
            </p>
          </div>

          {/* Segmented Mode Control */}
          <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-200/70 p-1 mb-6" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'login'}
              onClick={() => switchMode('login')}
              className={`rounded-md px-3 py-2 text-xs font-semibold transition-colors whitespace-nowrap ${
                mode === 'login'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'register'}
              onClick={() => switchMode('register')}
              className={`rounded-md px-3 py-2 text-xs font-semibold transition-colors whitespace-nowrap ${
                mode === 'register'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Student Register
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'admin'}
              onClick={() => switchMode('admin')}
              className={`rounded-md px-3 py-2 text-xs font-semibold transition-colors whitespace-nowrap ${
                mode === 'admin'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Admin Setup
            </button>
          </div>

          {sessionNotice ? (
            <div className="mb-5 flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-amber-700" aria-hidden="true" />
              <span>{sessionNotice}</span>
            </div>
          ) : null}

          {error ? (
            <div
              role="alert"
              className="mb-5 flex items-start gap-2.5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
            >
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-700" aria-hidden="true" />
              <span>{error}</span>
            </div>
          ) : null}

          {mode === 'admin' && !canShowAdminForm ? (
            <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
              <div className="flex items-center gap-2 text-slate-900 font-semibold text-sm">
                <Shield className="h-4 w-4 text-blue-700" aria-hidden="true" />
                <span>Campus Administrator Already Configured</span>
              </div>
              <p className="text-sm text-slate-600 leading-relaxed">
                The initial administrator account has already been claimed on this server. Use the{' '}
                <strong>Sign In</strong> tab with your administrator email and password to access
                the Admin Console.
              </p>
              <button
                type="button"
                onClick={() => switchMode('login')}
                className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-800 transition-colors"
              >
                <span>Go to Sign In</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          ) : (
            <form
              onSubmit={handleSubmit}
              className="rounded-xl border border-slate-200 bg-white p-6 sm:p-7 space-y-4"
            >
              {mode === 'login' ? (
                <div>
                  <span className="block text-xs font-medium text-slate-600 mb-1.5">
                    Sign-in portal
                  </span>
                  <div className="grid grid-cols-2 gap-1 rounded-lg bg-slate-100 p-1" role="group" aria-label="Sign-in portal">
                    <button
                      type="button"
                      onClick={() => {
                        setLoginPortal('student');
                        setError(null);
                      }}
                      className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
                        loginPortal === 'student'
                          ? 'bg-white text-slate-900 shadow-sm'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      Student Portal
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setLoginPortal('admin');
                        setError(null);
                      }}
                      className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
                        loginPortal === 'admin'
                          ? 'bg-white text-slate-900 shadow-sm'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      Administrator Portal
                    </button>
                  </div>
                </div>
              ) : (
                <div>
                  <label htmlFor="auth-fullname" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Full Name
                  </label>
                  <input
                    id="auth-fullname"
                    type="text"
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Jordan Patel"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                  />
                </div>
              )}

              <div>
                <label htmlFor="auth-email" className="block text-sm font-medium text-slate-700 mb-1.5">
                  Campus Email
                </label>
                <input
                  id="auth-email"
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@university.edu"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                />
              </div>

              <div>
                <label htmlFor="auth-password" className="block text-sm font-medium text-slate-700 mb-1.5">
                  Password
                </label>
                <input
                  id="auth-password"
                  type="password"
                  required
                  minLength={mode === 'login' ? 1 : 8}
                  autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={mode === 'login' ? 'Enter your password' : 'Minimum 8 characters'}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                />
              </div>

              {mode === 'register' ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label htmlFor="auth-campus-id" className="block text-sm font-medium text-slate-700 mb-1.5">
                      Student ID
                    </label>
                    <input
                      id="auth-campus-id"
                      type="text"
                      value={campusId}
                      onChange={(e) => setCampusId(e.target.value)}
                      placeholder="STU-204819"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label htmlFor="auth-department" className="block text-sm font-medium text-slate-700 mb-1.5">
                      Department
                    </label>
                    <input
                      id="auth-department"
                      type="text"
                      value={department}
                      onChange={(e) => setDepartment(e.target.value)}
                      placeholder="Computer Science"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                    />
                  </div>
                </div>
              ) : null}

              {mode !== 'login' ? (
                <div>
                  <label htmlFor="auth-phone" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Phone Number (Optional)
                  </label>
                  <input
                    id="auth-phone"
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="+1 (555) 234-5678"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                  />
                </div>
              ) : null}

              {mode === 'admin' && adminStatus?.passcodeRequired ? (
                <div>
                  <label htmlFor="auth-passcode" className="block text-sm font-medium text-slate-700 mb-1.5">
                    Administrator Passcode
                  </label>
                  <input
                    id="auth-passcode"
                    type="password"
                    required
                    value={adminPasscode}
                    onChange={(e) => setAdminPasscode(e.target.value)}
                    placeholder="Enter server-configured admin passcode"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
                  />
                </div>
              ) : null}

              <button
                type="submit"
                disabled={loading}
                className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60 transition-colors"
              >
                {loading ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    <span>Authenticating...</span>
                  </>
                ) : (
                  <>
                    <span>
                      {mode === 'login'
                        ? 'Sign In'
                        : mode === 'register'
                        ? 'Create Student Account'
                        : 'Create Administrator Account'}
                    </span>
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </>
                )}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
