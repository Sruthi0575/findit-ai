export type UserRole = 'student' | 'admin';

export interface User {
  id: string;
  fullName: string;
  email: string;
  role: UserRole;
  campusId: string;
  department: string;
  phone: string;
  createdAt: string;
}

export interface AdminStatus {
  adminExists: boolean;
  passcodeRequired: boolean;
  canClaimInitialAdmin: boolean;
}

export interface VisualIntelligence {
  primaryColor: string;
  brandOrModel: string;
  distinctiveMarks: string[];
  material: string;
  visualSummary: string;
  analyzedAt: string;
}

export type ItemType = 'lost' | 'found';
export type ItemStatus = 'open' | 'matched' | 'claim_pending' | 'recovered';

export interface ItemReport {
  id: string;
  reportCode: string;
  type: ItemType;
  itemName: string;
  description: string;
  category: string;
  date: string;
  time: string;
  location: string;
  dropoffLocation?: string | null;
  hiddenDetail?: string;
  imageUrl: string | null;
  imageMimeType: string | null;
  status: ItemStatus;
  reportedBy: string;
  reporterName: string;
  reporterEmail: string;
  visualIntelligence: VisualIntelligence | null;
  createdAt: string;
  updatedAt: string;
}

export interface DashboardSummary {
  totalLost: number;
  totalFound: number;
  activeMatches: number;
  recoveredCount: number;
}

export interface MatchItem {
  id: string;
  lostItemId: string;
  foundItemId: string;
  matchPercentage: number;
  visualScore: number;
  contextScore: number;
  matchedAttributes: string[];
  agentReasoning: string;
  status: 'suggested' | 'claim_initiated' | 'resolved' | 'dismissed';
  createdAt: string;
  lostItem: ItemReport;
  foundItem: ItemReport;
  claimId: string | null;
  claimStatus: ClaimStatus | null;
}

export interface VerificationQA {
  id: string;
  question: string;
  answer: string;
}

export type ClaimStatus = 'awaiting_answers' | 'pending_review' | 'approved' | 'rejected';

export interface OwnershipClaim {
  id: string;
  claimCode: string;
  matchId: string;
  lostItemId: string;
  foundItemId: string;
  claimantId: string;
  claimantName: string;
  claimantEmail: string;
  questions: VerificationQA[];
  aiConfidence: number | null;
  aiAssessment: string | null;
  status: ClaimStatus;
  adminNote: string | null;
  reviewedBy: string | null;
  reviewedAt: string | null;
  createdAt: string;
  updatedAt: string;
  lostItem?: ItemReport | null;
  foundItem?: ItemReport | null;
  match?: {
    id: string;
    matchPercentage: number;
    visualScore: number;
    contextScore: number;
    agentReasoning: string;
  } | null;
}

export type NotificationType =
  | 'match_found'
  | 'claim_submitted'
  | 'claim_approved'
  | 'claim_rejected'
  | 'report_created';

export interface NotificationItem {
  id: string;
  userId: string;
  type: NotificationType;
  title: string;
  message: string;
  link: string;
  isRead: boolean;
  createdAt: string;
}

export interface AdminStats {
  totalReports: number;
  totalLost: number;
  totalFound: number;
  pendingClaims: number;
  recoveredItems: number;
  recoveryRate: number;
  totalUsers: number;
  activeMatches: number;
}

export interface ProfileStats {
  reportsFiled: number;
  lostReports: number;
  foundReports: number;
  claimsSubmitted: number;
  itemsRecovered: number;
}

export const ITEM_CATEGORIES = [
  'Electronics',
  'ID Cards & Keys',
  'Bags & Backpacks',
  'Books & Notes',
  'Clothing & Accessories',
  'Water Bottles & Gear',
  'Other',
] as const;

export const CAMPUS_LOCATIONS = [
  'Main Library Atrium',
  'Student Union Commons',
  'Science & Engineering Hall',
  'North Dining Hall',
  'Campus Recreation Center',
  'Lecture Hall Complex B',
  'Computer Science Lab Wing',
  'Campus Shuttle Stop — West Gate',
  'Residence Quad Courtyard',
  'Health & Wellness Center',
] as const;
