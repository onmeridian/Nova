import React, { createContext, useContext, useState, useEffect } from 'react';
import { getAccessToken, clearTokens } from '../services/api';

const AuthContext = createContext();

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    try {
      const savedUser = localStorage.getItem('meridian_user');
      const token = getAccessToken();
      if (savedUser && token) return JSON.parse(savedUser);
    } catch (_) {}
    return null;
  });

  const login = (userData) => {
    setUser(userData);
    localStorage.setItem('meridian_user', JSON.stringify(userData));
  };

  // The stored copy can hold a newer avatar than this state, so merge into it
  const updateUser = (changes) => {
    let saved = null;
    try {
      saved = JSON.parse(localStorage.getItem('meridian_user') || 'null');
    } catch {
      // Unreadable copy: rebuild it from the current state
    }
    login({ ...user, ...saved, ...changes });
  };

  const logout = () => {
    setUser(null);
    localStorage.removeItem('meridian_user');
    clearTokens();
  };

  useEffect(() => {
    const handleAuthExpired = () => {
      setUser(null);
    };
    window.addEventListener('meridian:auth_expired', handleAuthExpired);
    return () => window.removeEventListener('meridian:auth_expired', handleAuthExpired);
  }, []);

  return (
    <AuthContext.Provider value={{ user, login, logout, updateUser, isAuthenticated: !!user }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
