import { get, post } from './client';

export async function getStats() {
  const res = await get('/dashboard/stats');
  return res.data;
}

export async function getRecentActivities(limit = 10) {
  const res = await get(`/dashboard/recent-activities?limit=${limit}`);
  return res.data;
}

export async function getQuickActions() {
  const res = await get('/dashboard/quick-actions');
  return res.data;
}

export async function getTasks() {
  const res = await get('/dashboard/tasks');
  return res.data;
}

export async function getRecommendations() {
  const res = await get('/dashboard/recommendations');
  return res.data;
}

export async function getEfficiency() {
  const res = await get('/dashboard/efficiency');
  return res.data;
}

export async function recordHeartbeat() {
  const res = await post('/dashboard/heartbeat', {});
  return res;
}
