import { createContext, useContext, useState, useEffect } from 'react';
import { post, get } from '../api/client';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = localStorage.getItem('token');
    if (token) {
      get('/auth/profile')
        .then((res) => setUser(res.data))
        .catch(() => localStorage.removeItem('token'))
        .finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, []);

  async function login(phone, password) {
    const res = await post('/auth/login', { phone, password });
    localStorage.setItem('token', res.data.token);
    setUser(res.data);
    return res.data;
  }

  async function register(phone, password, name) {
    const res = await post('/auth/register', {
      phone,
      password,
      name,
      user_type: 'teacher',
    });
    localStorage.setItem('token', res.data.token);
    setUser(res.data);
    return res.data;
  }

  function logout() {
    localStorage.removeItem('token');
    setUser(null);
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
