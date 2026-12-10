import axios, { AxiosError } from 'axios';
import { getAccessToken, notifyUnauthorized } from './tokenStore';
import type {
  AdminStats,
  AdminStatus,
  DashboardSummary,
  ItemReport,
  MatchItem,
  NotificationItem,
  OwnershipClaim,
  ProfileStats,
  User,
} from '../types';

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim() || '/api';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 60000,
  withCredentials: true,
});

apiClient.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    const requestUrl = error.config?.url || '';
    const isAuthEndpoint =
      requestUrl.includes('/auth/login') ||
      requestUrl.includes('/auth/student/login') ||
      requestUrl.includes('/auth/admin/login') ||
      requestUrl.includes('/auth/register') ||
      requestUrl.includes('/auth/admin-setup') ||
      requestUrl.includes('/auth/me');

    if (error.response?.status === 401 && !isAuthEndpoint) {
      notifyUnauthorized();
    }
    return Promise.reject(error);
  }
);

export function resolveAssetUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  if (path.startsWith('http://') || path.startsWith('https://')) {
    return path;
  }
  if (API_BASE_URL.startsWith('http://') || API_BASE_URL.startsWith('https://')) {
    const origin = new URL(API_BASE_URL).origin;
    return `${origin}${path.startsWith('/') ? path : `/${path}`}`;
  }
  return path;
}

export function extractApiError(error: unknown, fallback = 'Request failed. Please try again.'): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as { detail?: unknown; message?: string } | undefined;
    if (typeof data?.detail === 'string' && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data?.detail) && data.detail.length > 0) {
      const first = data.detail[0] as { msg?: string };
      if (first?.msg) return first.msg;
    }
    if (typeof data?.message === 'string' && data.message.trim()) {
      return data.message;
    }
    if (error.message) {
      return error.message;
    }
  }
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export const authApi = {
  getAdminStatus: async (): Promise<AdminStatus> => {
    const { data } = await apiClient.get<AdminStatus>('/auth/admin-status');
    return data;
  },
  register: async (payload: {
    fullName: string;
    email: string;
    password: string;
    campusId?: string;
    department?: string;
    phone?: string;
  }): Promise<AuthResponse> => {
    const { data } = await apiClient.post<AuthResponse>('/auth/register', payload);
    return data;
  },
  setupAdmin: async (payload: {
    fullName: string;
    email: string;
    password: string;
    adminPasscode?: string;
    department?: string;
    phone?: string;
  }): Promise<AuthResponse> => {
    const { data } = await apiClient.post<AuthResponse>('/auth/admin-setup', payload);
    return data;
  },
  login: async (payload: { email: string; password: string }): Promise<AuthResponse> => {
    const { data } = await apiClient.post<AuthResponse>('/auth/login', payload);
    return data;
  },
  studentLogin: async (payload: { email: string; password: string }): Promise<AuthResponse> => {
    const { data } = await apiClient.post<AuthResponse>('/auth/student/login', payload);
    return data;
  },
  adminLogin: async (payload: { email: string; password: string }): Promise<AuthResponse> => {
    const { data } = await apiClient.post<AuthResponse>('/auth/admin/login', payload);
    return data;
  },
  logout: async (): Promise<{ message: string }> => {
    const { data } = await apiClient.post<{ message: string }>('/auth/logout');
    return data;
  },
  me: async (): Promise<{ user: User }> => {
    const { data } = await apiClient.get<{ user: User }>('/auth/me');
    return data;
  },
};

export const itemsApi = {
  list: async (params: {
    type?: string;
    category?: string;
    status?: string;
    search?: string;
    sort?: string;
  }): Promise<{ items: ItemReport[]; summary: DashboardSummary }> => {
    const { data } = await apiClient.get<{ items: ItemReport[]; summary: DashboardSummary }>('/items', {
      params,
    });
    return data;
  },
  createLost: async (
    formData: FormData
  ): Promise<{ item: ItemReport; matchesFoundCount: number; aiWarning: string | null }> => {
    const { data } = await apiClient.post<{
      item: ItemReport;
      matchesFoundCount: number;
      aiWarning: string | null;
    }>('/items/lost', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return data;
  },
  createFound: async (
    formData: FormData
  ): Promise<{ item: ItemReport; matchesFoundCount: number; aiWarning: string | null }> => {
    const { data } = await apiClient.post<{
      item: ItemReport;
      matchesFoundCount: number;
      aiWarning: string | null;
    }>('/items/found', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return data;
  },
  myReports: async (): Promise<{ items: ItemReport[]; claims: OwnershipClaim[] }> => {
    const { data } = await apiClient.get<{ items: ItemReport[]; claims: OwnershipClaim[] }>(
      '/items/my-reports'
    );
    return data;
  },
  deleteReport: async (itemId: string): Promise<{ message: string }> => {
    const { data } = await apiClient.delete<{ message: string }>(`/items/${itemId}`);
    return data;
  },
};

export const matchesApi = {
  list: async (minConfidence = 0): Promise<{ matches: MatchItem[] }> => {
    const { data } = await apiClient.get<{ matches: MatchItem[] }>('/matches', {
      params: { minConfidence },
    });
    return data;
  },
  runScan: async (itemId?: string): Promise<{ matchesCreated: number; message: string }> => {
    const { data } = await apiClient.post<{ matchesCreated: number; message: string }>(
      '/matches/run',
      itemId ? { itemId } : {}
    );
    return data;
  },
};

export const claimsApi = {
  initiate: async (matchId: string): Promise<{
    claim: OwnershipClaim;
    lostItem: ItemReport;
    foundItem: ItemReport;
    match: {
      id: string;
      matchPercentage: number;
      visualScore: number;
      contextScore: number;
      agentReasoning: string;
    };
  }> => {
    const { data } = await apiClient.post('/claims/initiate', { matchId });
    return data;
  },
  submitVerification: async (
    claimId: string,
    answers: Array<{ id: string; answer: string }>
  ): Promise<{ claim: OwnershipClaim }> => {
    const { data } = await apiClient.post<{ claim: OwnershipClaim }>(`/claims/${claimId}/verify`, {
      answers,
    });
    return data;
  },
};

export const notificationsApi = {
  list: async (): Promise<{ notifications: NotificationItem[]; unreadCount: number; pushEnabled?: boolean }> => {
    const { data } = await apiClient.get<{
      notifications: NotificationItem[];
      unreadCount: number;
      pushEnabled?: boolean;
    }>('/notifications');
    return data;
  },
  markRead: async (id: string): Promise<{ notification: NotificationItem }> => {
    const { data } = await apiClient.patch<{ notification: NotificationItem }>(
      `/notifications/${id}/read`
    );
    return data;
  },
  markAllRead: async (): Promise<{ message: string }> => {
    const { data } = await apiClient.patch<{ message: string }>('/notifications/read-all');
    return data;
  },
  registerDeviceToken: async (token: string): Promise<{ registered: boolean; pushEnabled: boolean }> => {
    const { data } = await apiClient.post<{ registered: boolean; pushEnabled: boolean }>(
      '/notifications/device-token',
      { token }
    );
    return data;
  },
  unregisterDeviceToken: async (token: string): Promise<{ unregistered: boolean }> => {
    const { data } = await apiClient.delete<{ unregistered: boolean }>('/notifications/device-token', {
      data: { token },
    });
    return data;
  },
};

export const adminApi = {
  getStats: async (): Promise<{ stats: AdminStats }> => {
    const { data } = await apiClient.get<{ stats: AdminStats }>('/admin/stats');
    return data;
  },
  listClaims: async (): Promise<{ claims: OwnershipClaim[] }> => {
    const { data } = await apiClient.get<{ claims: OwnershipClaim[] }>('/admin/claims');
    return data;
  },
  decideClaim: async (
    claimId: string,
    decision: 'approved' | 'rejected',
    adminNote: string
  ): Promise<{ claim: OwnershipClaim }> => {
    const { data } = await apiClient.patch<{ claim: OwnershipClaim }>(
      `/admin/claims/${claimId}/decision`,
      { decision, adminNote }
    );
    return data;
  },
  markRecovered: async (itemId: string): Promise<{ item: ItemReport }> => {
    const { data } = await apiClient.patch<{ item: ItemReport }>(`/admin/items/${itemId}/recover`);
    return data;
  },
  listRecovered: async (): Promise<{ items: ItemReport[] }> => {
    const { data } = await apiClient.get<{ items: ItemReport[] }>('/admin/recovered');
    return data;
  },
};

export const profileApi = {
  get: async (): Promise<{ user: User; stats: ProfileStats }> => {
    const { data } = await apiClient.get<{ user: User; stats: ProfileStats }>('/profile');
    return data;
  },
  update: async (payload: {
    fullName: string;
    campusId: string;
    department: string;
    phone: string;
  }): Promise<{ user: User }> => {
    const { data } = await apiClient.put<{ user: User }>('/profile', payload);
    return data;
  },
};
