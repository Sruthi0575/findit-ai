import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCheck } from 'lucide-react';
import { DashboardLayout } from '../components/DashboardLayout';
import { useAuth } from '../context/AuthContext';
import { extractApiError, notificationsApi } from '../services/api';
import type { NotificationItem } from '../types';

export function NotificationsPage() {
  const { refreshUnreadCount } = useAuth();
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [filter, setFilter] = useState<'all' | 'unread'>('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadNotifications = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await notificationsApi.list();
      setNotifications(data.notifications);
    } catch (err) {
      setError(extractApiError(err, 'Unable to load notifications.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadNotifications();
  }, [loadNotifications]);

  const handleMarkRead = async (id: string) => {
    try {
      await notificationsApi.markRead(id);
      setNotifications((prev) =>
        prev.map((item) => (item.id === id ? { ...item, isRead: true } : item))
      );
      void refreshUnreadCount();
    } catch (err) {
      setError(extractApiError(err, 'Could not update notification status.'));
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await notificationsApi.markAllRead();
      setNotifications((prev) => prev.map((item) => ({ ...item, isRead: true })));
      void refreshUnreadCount();
    } catch (err) {
      setError(extractApiError(err, 'Could not mark notifications as read.'));
    }
  };

  const visible = filter === 'unread' ? notifications.filter((n) => !n.isRead) : notifications;
  const unreadTotal = notifications.filter((n) => !n.isRead).length;

  return (
    <DashboardLayout
      title="Notifications"
      section="Activity Center"
      primaryAction={
        unreadTotal > 0
          ? {
              label: 'Mark All Read',
              onClick: () => void handleMarkAllRead(),
            }
          : undefined
      }
    >
      <div className="mb-6 flex items-center justify-between gap-4">
        <div className="inline-flex rounded-lg bg-slate-200/70 p-1" role="group">
          <button
            type="button"
            onClick={() => setFilter('all')}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
              filter === 'all'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            All ({notifications.length})
          </button>
          <button
            type="button"
            onClick={() => setFilter('unread')}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
              filter === 'unread'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Unread ({unreadTotal})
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
        <div className="space-y-3">
          {[1, 2, 3].map((n) => (
            <div key={n} className="h-20 rounded-xl border border-slate-200 bg-white animate-pulse" />
          ))}
        </div>
      ) : visible.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
          <h2 className="font-display text-lg font-semibold text-slate-900">
            {filter === 'unread' ? 'You are all caught up' : 'No notifications yet'}
          </h2>
          <p className="mt-2 text-sm text-slate-600 max-w-md mx-auto">
            Alerts appear here whenever FindIt AI identifies a candidate match or a campus
            administrator updates your claim status.
          </p>
        </div>
      ) : (
        <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white overflow-hidden">
          {visible.map((item) => (
            <div
              key={item.id}
              className={`p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 ${
                item.isRead ? 'bg-white' : 'bg-blue-50/35'
              }`}
            >
              <div className="min-w-0 space-y-1">
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <span className={`font-semibold ${item.isRead ? 'text-slate-500' : 'text-blue-700'}`}>
                    {item.isRead ? 'Read' : 'New'}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span className="font-mono tabular-nums">
                    {new Date(item.createdAt).toLocaleString()}
                  </span>
                </div>
                <h3 className="font-display text-sm font-semibold text-slate-900">{item.title}</h3>
                <p className="text-sm text-slate-600">{item.message}</p>
              </div>

              <div className="flex items-center gap-3 shrink-0">
                <Link
                  to={item.link || '/dashboard'}
                  className="text-xs font-semibold text-blue-700 hover:text-blue-800 whitespace-nowrap"
                >
                  Open Details
                </Link>
                {!item.isRead ? (
                  <button
                    type="button"
                    onClick={() => void handleMarkRead(item.id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
                  >
                    <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Mark Read</span>
                  </button>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      )}
    </DashboardLayout>
  );
}
