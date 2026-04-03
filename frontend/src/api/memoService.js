import { get, post, patch, del } from './client';

export async function getMemos(status) {
  const params = status ? `?status=${status}` : '';
  const res = await get(`/memos${params}`);
  return res.data;
}

export async function createMemo(data) {
  const res = await post('/memos', data);
  return res.data;
}

export async function updateMemo(memoId, updates) {
  const res = await patch(`/memos/${memoId}`, updates);
  return res;
}

export async function deleteMemo(memoId) {
  const res = await del(`/memos/${memoId}`);
  return res;
}
