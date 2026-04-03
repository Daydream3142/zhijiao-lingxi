/** API functions for teaching outlines. */

import { get, post, put, del, patch } from './client';

export async function getOutlines(courseId) {
  const res = await get(`/outlines?course_id=${courseId}`);
  return res.data || [];
}

export async function createOutline(data) {
  const res = await post('/outlines', data);
  return res.data;
}

export async function updateOutline(outlineId, data) {
  const res = await put(`/outlines/${outlineId}`, data);
  return res.data;
}

export async function deleteOutline(outlineId) {
  return del(`/outlines/${outlineId}`);
}

export async function reorderOutlines(courseId, order) {
  return patch('/outlines/reorder', { course_id: courseId, order });
}

export async function rematchOutline(outlineId) {
  const res = await post(`/outlines/${outlineId}/rematch`);
  return res.data?.matched_topic_ids || [];
}
