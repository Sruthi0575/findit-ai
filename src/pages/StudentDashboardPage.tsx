import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, ArrowUpDown, RefreshCw, Search } from 'lucide-react';
import { DashboardLayout } from '../components/DashboardLayout';
import { ItemMedia } from '../components/ItemMedia';
import { ItemStatusText, ItemTypeText } from '../components/StatusText';
import { extractApiError, itemsApi } from '../services/api';
import {
  ITEM_CATEGORIES,
  type DashboardSummary,
  type ItemReport,
} from '../types';

export function StudentDashboardPage() {
  const [items, setItems] = useState<ItemReport[]>([]);
  const [summary, setSummary] = useState<DashboardSummary>({
    totalLost: 0,
    totalFound: 0,
    activeMatches: 0,
    recoveredCount: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [typeFilter, setTypeFilter] = useState<'all' | 'lost' | 'found'>('all');
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [sortOrder, setSortOrder] = useState<'newest' | 'oldest' | 'name'>('newest');
  const [searchQuery, setSearchQuery] = useState('');

  const fetchItems = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await itemsApi.list({
        type: typeFilter,
        category: categoryFilter,
        search: searchQuery.trim() || undefined,
        sort: sortOrder,
      });
      setItems(data.items);
      setSummary(data.summary);
    } catch (err) {
      setError(extractApiError(err, 'Unable to load campus lost & found reports.'));
    } finally {
      setLoading(false);
    }
  }, [typeFilter, categoryFilter, searchQuery, sortOrder]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void fetchItems();
    }, 150);
    return () => clearTimeout(timer);
  }, [fetchItems]);

  return (
    <DashboardLayout
      title="Campus Dashboard"
      section="Student Portal"
      primaryAction={{ label: 'Report Lost Item', to: '/report-lost' }}
    >
      {/* Summary Strip */}
      <section aria-label="Campus recovery overview" className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Lost Reports</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {summary.totalLost}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Found Items Logged</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {summary.totalFound}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Active AI Matches</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-blue-700 tabular-nums">
            {summary.activeMatches}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Items Recovered</p>
          <p className="mt-2 font-mono text-2xl font-semibold text-emerald-700 tabular-nums">
            {summary.recoveredCount}
          </p>
        </div>
      </section>

      {/* Filter & Search Toolbar */}
      <section className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <div className="inline-flex rounded-lg bg-slate-200/70 p-1" role="group" aria-label="Filter by report type">
            {(['all', 'lost', 'found'] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setTypeFilter(tab)}
                className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
                  typeFilter === tab
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {tab === 'all' ? 'All Reports' : tab === 'lost' ? 'Lost' : 'Found'}
              </button>
            ))}
          </div>

          <select
            aria-label="Filter by category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 focus:border-blue-600 focus:outline-none"
          >
            <option value="all">All Categories</option>
            {ITEM_CATEGORIES.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>

          <div className="relative inline-flex items-center">
            <ArrowUpDown className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
            <select
              aria-label="Sort reports"
              value={sortOrder}
              onChange={(e) => setSortOrder(e.target.value as 'newest' | 'oldest' | 'name')}
              className="rounded-lg border border-slate-300 bg-white pl-8 pr-3 py-2 text-xs font-medium text-slate-700 focus:border-blue-600 focus:outline-none"
            >
              <option value="newest">Newest First</option>
              <option value="oldest">Oldest First</option>
              <option value="name">Item Name (A–Z)</option>
            </select>
          </div>
        </div>

        <div className="flex items-center gap-2 w-full lg:w-80">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" aria-hidden="true" />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search item, location, or code..."
              className="w-full rounded-lg border border-slate-300 bg-white pl-9 pr-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
            />
          </div>
          <button
            type="button"
            onClick={() => void fetchItems()}
            className="flex h-10 w-10 items-center justify-center rounded-lg border border-slate-300 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900 shrink-0"
            aria-label="Refresh reports"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </section>

      {/* Error State */}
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
            onClick={() => void fetchItems()}
            className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-red-800 border border-red-200 hover:bg-red-100 whitespace-nowrap"
          >
            Retry
          </button>
        </div>
      ) : null}

      {/* Loading Skeletons */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
          {[1, 2, 3].map((slot) => (
            <div key={slot} className="rounded-xl border border-slate-200 bg-white overflow-hidden animate-pulse">
              <div className="aspect-[4/3] bg-slate-200" />
              <div className="p-5 space-y-3">
                <div className="h-4 w-2/3 rounded bg-slate-200" />
                <div className="h-3 w-full rounded bg-slate-100" />
                <div className="h-3 w-1/2 rounded bg-slate-100" />
              </div>
            </div>
          ))}
        </div>
      ) : items.length === 0 ? (
        /* Empty State */
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
          <h2 className="font-display text-lg font-semibold text-slate-900">
            No lost or found items recorded yet
          </h2>
          <p className="mt-2 text-sm text-slate-600 max-w-md mx-auto">
            {searchQuery || categoryFilter !== 'all' || typeFilter !== 'all'
              ? 'No campus reports match your current search and filter criteria.'
              : 'File a lost or found report with a photo to activate FindIt AI image analysis and cross-campus matching.'}
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <Link
              to="/report-lost"
              className="rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-800 transition-colors whitespace-nowrap"
            >
              Report Lost Item
            </Link>
            <Link
              to="/report-found"
              className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 transition-colors whitespace-nowrap"
            >
              Report Found Item
            </Link>
          </div>
        </div>
      ) : (
        /* Populated Reports Grid */
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
          {items.map((item) => (
            <article
              key={item.id}
              className="flex flex-col rounded-xl border border-slate-200 bg-white overflow-hidden"
            >
              <ItemMedia imageUrl={item.imageUrl} alt={item.itemName} category={item.category} />

              <div className="flex flex-1 flex-col p-5">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2 min-w-0">
                    <ItemTypeText type={item.type} />
                    <span className="text-slate-300" aria-hidden="true">·</span>
                    <span className="font-mono text-slate-500 tabular-nums">{item.reportCode}</span>
                  </div>
                  <ItemStatusText status={item.status} />
                </div>

                <h2 className="mt-2 font-display text-base font-semibold text-slate-900 line-clamp-1">
                  {item.itemName}
                </h2>

                <p className="mt-1.5 text-sm text-slate-600 line-clamp-2 leading-relaxed">
                  {item.description}
                </p>

                <div className="mt-4 pt-3 border-t border-slate-100 space-y-1 text-xs text-slate-500">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate">{item.location}</span>
                    <span className="font-mono tabular-nums shrink-0">{item.date}</span>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate">{item.category}</span>
                    <span className="font-mono tabular-nums shrink-0">{item.time}</span>
                  </div>
                </div>

                {item.visualIntelligence ? (
                  <p className="mt-3 text-xs text-slate-500 line-clamp-2">
                    <span className="font-medium text-slate-700">Visual note: </span>
                    {item.visualIntelligence.visualSummary}
                  </p>
                ) : null}

                <div className="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between gap-3">
                  <span className="text-xs text-slate-500 truncate">
                    By {item.reporterName}
                  </span>
                  <Link
                    to="/matches"
                    className="text-xs font-semibold text-blue-700 hover:text-blue-800 whitespace-nowrap"
                  >
                    Inspect AI Matches
                  </Link>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </DashboardLayout>
  );
}
