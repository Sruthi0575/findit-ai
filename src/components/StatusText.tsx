import type { ClaimStatus, ItemStatus, ItemType } from '../types';

const ITEM_STATUS_CONFIG: Record<ItemStatus, { label: string; colorClass: string }> = {
  open: { label: 'Open', colorClass: 'text-slate-700' },
  matched: { label: 'AI Matched', colorClass: 'text-blue-700' },
  claim_pending: { label: 'Claim Under Review', colorClass: 'text-amber-700' },
  recovered: { label: 'Recovered', colorClass: 'text-emerald-700' },
};

const CLAIM_STATUS_CONFIG: Record<ClaimStatus, { label: string; colorClass: string }> = {
  awaiting_answers: { label: 'Awaiting Answers', colorClass: 'text-slate-700' },
  pending_review: { label: 'Pending Admin Review', colorClass: 'text-amber-700' },
  approved: { label: 'Approved & Recovered', colorClass: 'text-emerald-700' },
  rejected: { label: 'Declined', colorClass: 'text-red-700' },
};

export function ItemStatusText({ status }: { status: ItemStatus }) {
  const cfg = ITEM_STATUS_CONFIG[status] ?? ITEM_STATUS_CONFIG.open;
  return <span className={`text-xs font-semibold whitespace-nowrap ${cfg.colorClass}`}>{cfg.label}</span>;
}

export function ItemTypeText({ type }: { type: ItemType }) {
  return (
    <span
      className={`text-xs font-semibold whitespace-nowrap ${
        type === 'lost' ? 'text-red-700' : 'text-emerald-700'
      }`}
    >
      {type === 'lost' ? 'Lost Item' : 'Found Item'}
    </span>
  );
}

export function ClaimStatusText({ status }: { status: ClaimStatus }) {
  const cfg = CLAIM_STATUS_CONFIG[status] ?? CLAIM_STATUS_CONFIG.pending_review;
  return <span className={`text-xs font-semibold whitespace-nowrap ${cfg.colorClass}`}>{cfg.label}</span>;
}
