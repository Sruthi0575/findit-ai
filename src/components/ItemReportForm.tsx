import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCircle2, ImagePlus, Loader2, Trash2 } from 'lucide-react';
import { extractApiError, itemsApi } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { CAMPUS_LOCATIONS, ITEM_CATEGORIES, type ItemReport } from '../types';

interface ItemReportFormProps {
  mode: 'lost' | 'found';
}

export function ItemReportForm({ mode }: ItemReportFormProps) {
  const { refreshUnreadCount } = useAuth();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const today = new Date().toISOString().slice(0, 10);
  const nowTime = new Date().toTimeString().slice(0, 5);

  const [itemName, setItemName] = useState('');
  const [category, setCategory] = useState<string>(ITEM_CATEGORIES[0]);
  const [date, setDate] = useState(today);
  const [time, setTime] = useState(nowTime);
  const [location, setLocation] = useState<string>(CAMPUS_LOCATIONS[0]);
  const [customLocation, setCustomLocation] = useState('');
  const [dropoffLocation, setDropoffLocation] = useState('Campus Security Desk — Main Hall');
  const [description, setDescription] = useState('');
  const [hiddenDetail, setHiddenDetail] = useState('');

  const [imageFile, setImageFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submittedResult, setSubmittedResult] = useState<{
    item: ItemReport;
    matchesFoundCount: number;
    aiWarning: string | null;
  } | null>(null);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setError(null);
    const file = e.target.files?.[0];
    if (!file) return;

    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      setError('Unsupported image format. Please select a JPEG, PNG, or WebP photo.');
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError('Image size must be 5 MB or smaller.');
      return;
    }

    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setImageFile(file);
    setPreviewUrl(URL.createObjectURL(file));
  };

  const clearImage = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setImageFile(null);
    setPreviewUrl(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const resolvedLocation = location === '__custom__' ? customLocation.trim() : location;
      if (!resolvedLocation) {
        setError('Please enter a campus location.');
        setSubmitting(false);
        return;
      }

      const formData = new FormData();
      formData.append('itemName', itemName.trim());
      formData.append('description', description.trim());
      formData.append('category', category);
      formData.append('date', date);
      formData.append('time', time);
      formData.append('location', resolvedLocation);
      if (mode === 'found') {
        formData.append('dropoffLocation', dropoffLocation.trim());
      }
      if (hiddenDetail.trim()) {
        formData.append('hiddenDetail', hiddenDetail.trim());
      }
      if (imageFile) {
        formData.append('image', imageFile);
      }

      const result =
        mode === 'lost'
          ? await itemsApi.createLost(formData)
          : await itemsApi.createFound(formData);

      setSubmittedResult(result);
      void refreshUnreadCount();
    } catch (err) {
      setError(extractApiError(err, 'Could not submit item report. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  const resetForm = () => {
    setSubmittedResult(null);
    setItemName('');
    setDescription('');
    setHiddenDetail('');
    clearImage();
    setError(null);
  };

  if (submittedResult) {
    const { item, matchesFoundCount, aiWarning } = submittedResult;
    return (
      <div className="max-w-2xl rounded-xl border border-slate-200 bg-white p-6 sm:p-8 space-y-6">
        <div className="flex items-start gap-3">
          <CheckCircle2 className="h-6 w-6 text-emerald-700 shrink-0 mt-0.5" aria-hidden="true" />
          <div>
            <h2 className="font-display text-xl font-bold text-slate-900">
              {mode === 'lost' ? 'Lost Item Report Filed' : 'Found Item Report Filed'}
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Reference code <span className="font-mono font-semibold text-slate-900">{item.reportCode}</span> —{' '}
              {item.itemName} at {item.location}.
            </p>
          </div>
        </div>

        {item.visualIntelligence ? (
          <div className="border-t border-slate-200 pt-5 space-y-2">
            <h3 className="text-sm font-semibold text-slate-900">
              AI Image Intelligence Extraction
            </h3>
            <p className="text-sm text-slate-600">{item.visualIntelligence.visualSummary}</p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 text-xs text-slate-600">
              <div>
                <span className="text-slate-400 block">Primary Color</span>
                <span className="font-medium text-slate-900">{item.visualIntelligence.primaryColor}</span>
              </div>
              <div>
                <span className="text-slate-400 block">Brand / Model</span>
                <span className="font-medium text-slate-900">{item.visualIntelligence.brandOrModel}</span>
              </div>
              <div>
                <span className="text-slate-400 block">Material</span>
                <span className="font-medium text-slate-900">{item.visualIntelligence.material}</span>
              </div>
            </div>
          </div>
        ) : null}

        {aiWarning ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
            Report saved, though AI processing returned a notice: {aiWarning}
          </div>
        ) : null}

        <div className="border-t border-slate-200 pt-5 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-slate-700">
            {matchesFoundCount > 0 ? (
              <>
                Multi-agent matching detected{' '}
                <strong className="font-mono tabular-nums text-blue-700">{matchesFoundCount}</strong>{' '}
                candidate match{matchesFoundCount === 1 ? '' : 'es'}.
              </>
            ) : (
              'Your report is now active in the campus index for continuous AI matching.'
            )}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Link
              to="/matches"
              className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800 transition-colors whitespace-nowrap"
            >
              View AI Matches
            </Link>
            <button
              type="button"
              onClick={resetForm}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 transition-colors whitespace-nowrap"
            >
              File Another Report
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
      {/* Main Form Column */}
      <div className="lg:col-span-8 rounded-xl border border-slate-200 bg-white p-6 sm:p-8 space-y-6">
        <div>
          <h2 className="font-display text-lg font-semibold text-slate-900">
            {mode === 'lost' ? 'Lost Item Details' : 'Found Item Details'}
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Provide clear details so the image intelligence and matching agents can compare reports
            accurately.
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

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
          <div className="sm:col-span-2">
            <label htmlFor="item-name" className="block text-sm font-medium text-slate-700 mb-1.5">
              Item Name
            </label>
            <input
              id="item-name"
              type="text"
              required
              minLength={2}
              value={itemName}
              onChange={(e) => setItemName(e.target.value)}
              placeholder={
                mode === 'lost'
                  ? 'e.g., Silver 14-inch MacBook Pro in navy sleeve'
                  : 'e.g., Matte black wireless headphones'
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="item-category" className="block text-sm font-medium text-slate-700 mb-1.5">
              Category
            </label>
            <select
              id="item-category"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
            >
              {ITEM_CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="item-location" className="block text-sm font-medium text-slate-700 mb-1.5">
              Campus Location
            </label>
            <select
              id="item-location"
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
            >
              {CAMPUS_LOCATIONS.map((loc) => (
                <option key={loc} value={loc}>
                  {loc}
                </option>
              ))}
              <option value="__custom__">Other campus building...</option>
            </select>
          </div>

          {location === '__custom__' ? (
            <div className="sm:col-span-2">
              <label htmlFor="custom-location" className="block text-sm font-medium text-slate-700 mb-1.5">
                Specify Building or Room
              </label>
              <input
                id="custom-location"
                type="text"
                required
                value={customLocation}
                onChange={(e) => setCustomLocation(e.target.value)}
                placeholder="e.g., Fine Arts Studio Room 204"
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
              />
            </div>
          ) : null}

          <div>
            <label htmlFor="item-date" className="block text-sm font-medium text-slate-700 mb-1.5">
              Date {mode === 'lost' ? 'Lost' : 'Found'}
            </label>
            <input
              id="item-date"
              type="date"
              required
              value={date}
              onChange={(e) => setDate(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm font-mono text-slate-900 focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="item-time" className="block text-sm font-medium text-slate-700 mb-1.5">
              Approximate Time
            </label>
            <input
              id="item-time"
              type="time"
              required
              value={time}
              onChange={(e) => setTime(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm font-mono text-slate-900 focus:border-blue-600 focus:outline-none"
            />
          </div>

          {mode === 'found' ? (
            <div className="sm:col-span-2">
              <label htmlFor="dropoff-location" className="block text-sm font-medium text-slate-700 mb-1.5">
                Drop-Off / Holding Desk
              </label>
              <input
                id="dropoff-location"
                type="text"
                value={dropoffLocation}
                onChange={(e) => setDropoffLocation(e.target.value)}
                placeholder="e.g., Campus Security Desk — Main Hall"
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
              />
            </div>
          ) : null}

          <div className="sm:col-span-2">
            <label htmlFor="item-description" className="block text-sm font-medium text-slate-700 mb-1.5">
              Detailed Description
            </label>
            <textarea
              id="item-description"
              required
              minLength={10}
              rows={4}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Include brand, color, condition, protective case, visible accessories, or exact table/bench area..."
              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="hidden-detail" className="block text-sm font-medium text-slate-700 mb-1.5">
              Private Identifying Detail (Confidential — Used Only for Verification)
            </label>
            <input
              id="hidden-detail"
              type="text"
              value={hiddenDetail}
              onChange={(e) => setHiddenDetail(e.target.value)}
              placeholder={
                mode === 'lost'
                  ? 'e.g., Engraved initials on bottom lid or wallpaper photo'
                  : 'e.g., Serial suffix, item inside pocket, or sticker hidden inside cover'
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
            />
            <p className="mt-1.5 text-xs text-slate-500">
              Hidden from public listings. Only administrators and the verification agent can access
              this detail.
            </p>
          </div>
        </div>

        <div className="pt-2 flex items-center justify-end gap-3">
          <Link
            to="/dashboard"
            className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 transition-colors"
          >
            Cancel
          </Link>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60 transition-colors"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                <span>Analyzing &amp; Submitting...</span>
              </>
            ) : (
              <span>{mode === 'lost' ? 'Submit Lost Report' : 'Submit Found Report'}</span>
            )}
          </button>
        </div>
      </div>

      {/* Image Upload & Preview Column */}
      <div className="lg:col-span-4 rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div>
          <h3 className="font-display text-base font-semibold text-slate-900">Item Photograph</h3>
          <p className="mt-1 text-xs text-slate-500">
            JPEG, PNG, or WebP up to 5 MB. Clear photos improve visual match accuracy.
          </p>
        </div>

        {previewUrl ? (
          <div className="space-y-3">
            <div className="aspect-[4/3] overflow-hidden rounded-lg border border-slate-200 bg-slate-100">
              <img
                src={previewUrl}
                alt="Selected item preview"
                className="h-full w-full object-cover"
              />
            </div>
            <div className="flex items-center justify-between gap-2 text-xs text-slate-600">
              <span className="truncate">{imageFile?.name}</span>
              <button
                type="button"
                onClick={clearImage}
                className="inline-flex items-center gap-1 font-medium text-red-700 hover:text-red-800 shrink-0"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Remove</span>
              </button>
            </div>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="flex w-full aspect-[4/3] flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 text-center hover:border-blue-500 hover:bg-blue-50/40 transition-colors"
          >
            <ImagePlus className="h-7 w-7 text-slate-400" aria-hidden="true" />
            <span className="text-sm font-medium text-slate-700">Select Item Photo</span>
            <span className="text-xs text-slate-500">Click to browse from your device</span>
          </button>
        )}

        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          onChange={handleFileChange}
          className="hidden"
          aria-label="Upload item photograph"
        />
      </div>
    </form>
  );
}
