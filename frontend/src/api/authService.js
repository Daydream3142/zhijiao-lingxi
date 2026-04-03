import { post, get } from './client';

export async function login(phone, password) {
  return post('/auth/login', { phone, password });
}

export async function register(phone, password, name) {
  return post('/auth/register', { phone, password, name, user_type: 'teacher' });
}

export async function getProfile() {
  return get('/auth/profile');
}
