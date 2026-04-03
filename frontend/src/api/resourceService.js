import { get, post, postForm, del } from './client';

export async function searchResources(query = '', filters = {}) {
  const params = new URLSearchParams();
  if (query) params.set('q', query);
  if (filters.resource_type) params.set('resource_type', filters.resource_type);
  if (filters.course_id) params.set('course_id', filters.course_id);
  if (filters.difficulty) params.set('difficulty', filters.difficulty);
  if (filters.chapter) params.set('chapter', filters.chapter);
  if (filters.limit) params.set('limit', String(filters.limit));
  if (filters.offset) params.set('offset', String(filters.offset));
  const res = await get(`/resources/search?${params.toString()}`);
  return res.data;
}

export async function getFavorites(limit = 50) {
  const res = await get(`/resources/favorites?limit=${limit}`);
  return res.data;
}

export async function toggleFavorite(resourceId) {
  const res = await post(`/resources/${resourceId}/favorite`);
  return res.data;
}

export async function getCategories() {
  const res = await get('/resources/categories');
  return res.data;
}

export async function uploadResource(formData) {
  const res = await postForm('/resources/upload', formData);
  return res.data;
}

export function getResourcePreviewUrl(resourceId) {
  const token = localStorage.getItem('token') || '';
  return `/api/v1/resources/${resourceId}/file?preview=true&token=${encodeURIComponent(token)}`;
}

export async function saveWebResource({ title, url, resource_type, source_site, snippet, course_id }) {
  const res = await post('/resources/save-web', { title, url, resource_type, source_site, snippet, course_id });
  return res.data;
}

export async function scanResources(courseId) {
  const res = await post('/resources/scan', { course_id: courseId });
  return res.data;
}

export async function downloadResource(resourceId) {
  const token = localStorage.getItem('token') || '';
  const res = await fetch(`/api/v1/resources/${resourceId}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error(`Download failed: ${res.status}`);
  const blob = await res.blob();
  const disposition = res.headers.get('content-disposition') || '';
  const match = disposition.match(/filename\*?=(?:UTF-8''|"?)([^";]+)/i);
  const filename = match ? decodeURIComponent(match[1]) : `resource-${resourceId}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
