import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { authApi, notificationsApi } from '../services/api';
import { registerUnauthorizedHandler, setAccessToken } from '../services/tokenStore';
import type { User } from '../types';

interface AuthContextValue {
  user: User | null;
  isAuthenticated: boolean;
  isAdmin: boolean;
  unreadCount: number;
  sessionNotice: string | null;
  clearSessionNotice: () => void;
  refreshUnreadCount: () => Promise<void>;
  login: (email: string, password: string, portal?: 'student' | 'admin') => Promise<User>;
  register: (payload: {
    fullName: string;
    email: string;
    password: string;
    campusId?: string;
    department?: string;
    phone?: string;
  }) => Promise<User>;
  setupAdmin: (payload: {
    fullName: string;
    email: string;
    password: string;
    adminPasscode?: string;
    department?: string;
    phone?: string;
  }) => Promise<User>;
  logout: () => Promise<void>;
  updateLocalUser: (updated: User) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [unreadCount, setUnreadCount] = useState(0);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);

  const refreshUnreadCount = useCallback(async () => {
    try {
      const data = await notificationsApi.list();
      setUnreadCount(data.unreadCount);
    } catch {
      // Ignore transient count fetch errors
    }
  }, []);

  useEffect(() => {
    registerUnauthorizedHandler(() => {
      setUser(null);
      setUnreadCount(0);
      setSessionNotice('Your session expired. Please sign in again.');
    });

    // Silently restore an existing HttpOnly cookie session if present (no localStorage usage)
    let active = true;
    authApi
      .me()
      .then((res) => {
        if (active && res.user) {
          setUser(res.user);
        }
      })
      .catch(() => {
        // No active cookie session; remain unauthenticated
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (user) {
      void refreshUnreadCount();
    } else {
      setUnreadCount(0);
    }
  }, [user, refreshUnreadCount]);

  const login = useCallback(
    async (email: string, password: string, portal?: 'student' | 'admin'): Promise<User> => {
      const res =
        portal === 'admin'
          ? await authApi.adminLogin({ email, password })
          : portal === 'student'
          ? await authApi.studentLogin({ email, password })
          : await authApi.login({ email, password });
      setAccessToken(res.access_token);
      setUser(res.user);
      setSessionNotice(null);
      return res.user;
    },
    []
  );

  const register = useCallback(
    async (payload: {
      fullName: string;
      email: string;
      password: string;
      campusId?: string;
      department?: string;
      phone?: string;
    }): Promise<User> => {
      const res = await authApi.register(payload);
      setAccessToken(res.access_token);
      setUser(res.user);
      setSessionNotice(null);
      return res.user;
    },
    []
  );

  const setupAdmin = useCallback(
    async (payload: {
      fullName: string;
      email: string;
      password: string;
      adminPasscode?: string;
      department?: string;
      phone?: string;
    }): Promise<User> => {
      const res = await authApi.setupAdmin(payload);
      setAccessToken(res.access_token);
      setUser(res.user);
      setSessionNotice(null);
      return res.user;
    },
    []
  );

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      // Clear local in-memory state even if token was already expired
    } finally {
      setAccessToken(null);
      setUser(null);
      setUnreadCount(0);
      setSessionNotice(null);
    }
  }, []);

  const updateLocalUser = useCallback((updated: User) => {
    setUser(updated);
  }, []);

  const clearSessionNotice = useCallback(() => {
    setSessionNotice(null);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: Boolean(user),
        isAdmin: user?.role === 'admin',
        unreadCount,
        sessionNotice,
        clearSessionNotice,
        refreshUnreadCount,
        login,
        register,
        setupAdmin,
        logout,
        updateLocalUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
