import { get, patch, put } from './client';

export async function getFullProfile() {
  const res = await get('/users/me/profile');
  return res.data;
}

export async function updateProfile(data) {
  const res = await patch('/users/me/profile', data);
  return res;
}

export async function changePassword(oldPassword, newPassword) {
  const res = await patch('/users/me/password', {
    old_password: oldPassword,
    new_password: newPassword,
  });
  return res;
}

export async function getPreferences() {
  const res = await get('/users/me/preferences');
  return res.data;
}

export async function savePreferences(prefs) {
  const res = await put('/users/me/preferences', prefs);
  return res;
}

export async function getTeachingStats() {
  const res = await get('/users/me/teaching-stats');
  return res.data;
}

export async function getRecentActivities(limit = 10) {
  const res = await get(`/users/me/recent-activities?limit=${limit}`);
  return res.data;
}
