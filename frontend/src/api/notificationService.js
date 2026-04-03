import { get, patch, post } from './client';

export async function getNotifications(limit = 10, unreadOnly = false) {
  const params = new URLSearchParams({ limit });
  if (unreadOnly) params.set('unread_only', 'true');
  const res = await get(`/notifications?${params}`);
  return res.data;
}

export async function markAsRead(notificationId) {
  const res = await patch(`/notifications/${notificationId}/read`, {});
  return res;
}

export async function markAllAsRead() {
  const res = await post('/notifications/read-all', {});
  return res.data;
}

export async function getUnreadCount() {
  const res = await get('/notifications/unread-count');
  return res.data?.unread_count ?? 0;
}
