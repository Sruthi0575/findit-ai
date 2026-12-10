export type UserRole = 'student' | 'admin';

export interface UserRecord {
  id: string;
  fullName: string;
  email: string;
  passwordHash: string;
  role: UserRole;
  campusId: string;
  department: string;
  phone: string;
  createdAt: string;
}

export interface PublicUser {
  id: string;
  fullName: string;
  email: string;
  role: UserRole;
  campusId: string;
  department: string;
  phone: string;
  createdAt: string;
}

export type ItemType = 'lost' | 'found';
export type ItemStatus = 'open' | 'matched' | 'claim_pending' | 'recovered';

export interface VisualIntelligence {
  primaryColor: string;
  brandOrModel: string;
  distinctiveMarks: string[];
  material: string;
  visualSummary: string;
  analyzedAt: string;
}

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
  dropoffLocation?: string;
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

export interface MatchResult {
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
}

export type NotificationType = 'match_found' | 'claim_submitted' | 'claim_approved' | 'claim_rejected' | 'report_created';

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

export interface RevokedToken {
  jti: string;
  expiresAt: number;
  revokedAt: string;
}

export interface DatabaseSchema {
  users: UserRecord[];
  items: ItemReport[];
  matches: MatchResult[];
  claims: OwnershipClaim[];
  notifications: NotificationItem[];
  revokedTokens: RevokedToken[];
}
