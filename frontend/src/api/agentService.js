import { get, del, postSSE } from './client';

export async function streamChat(message, sessionId, courseId) {
  return postSSE('/agent/chat', { message, session_id: sessionId, course_id: courseId });
}

export async function streamTeachingDesign(message, sessionId, courseId) {
  return postSSE('/teaching-design/chat', { message, session_id: sessionId, course_id: courseId });
}

export function streamOrchestrate({ message, pipeline, session_id, course_id }, options = {}) {
  return postSSE('/orchestrate', { message, pipeline, session_id, course_id }, options);
}

export async function getPlans(limit = 20) {
  const res = await get(`/teaching-design/plans?limit=${limit}`);
  return res.data;
}

export async function getPlanDetail(planId) {
  const res = await get(`/teaching-design/plans/${planId}`);
  return res.data;
}

export async function deletePlan(planId) {
  const res = await del(`/teaching-design/plans/${planId}`);
  return res;
}
