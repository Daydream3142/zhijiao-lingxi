import { get, post, patch } from './client';

export async function getAnswers(examSetId, status) {
  const params = new URLSearchParams({ exam_set_id: examSetId });
  if (status) params.set('status', status);
  const res = await get(`/grading/answers?${params}`);
  return res.data;
}

export async function getAnswerDetail(answerId) {
  const res = await get(`/grading/answers/${answerId}`);
  return res.data;
}

export async function gradeSingleAnswer(answerId) {
  const res = await post(`/grading/answers/${answerId}/grade`, {});
  return res.data;
}

export async function adjustScore(answerId, adjustments, totalScore) {
  const res = await patch(`/grading/answers/${answerId}/adjust`, {
    adjustments,
    total_score: totalScore,
  });
  return res;
}

export async function startBatchGrade(examSetId) {
  const res = await post('/grading/batch-grade', { exam_set_id: examSetId });
  return res.data;
}

export async function getBatchProgress(taskId) {
  const res = await get(`/grading/batch-grade/${taskId}/progress`);
  return res.data;
}
