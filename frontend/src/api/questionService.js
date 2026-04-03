import { get, post, put, del, postSSE } from './client';

/** GET /questions/templates — preset exam templates */
export async function fetchTemplates() {
  const res = await get('/questions/templates');
  return res.data;
}

/** POST /questions/outline — generate question outline */
export async function createOutline(body) {
  const res = await post('/questions/outline', body);
  return res.data;
}

/** POST /questions/generate (SSE) — stream question generation */
export function generateQuestionsSSE(body, options = {}) {
  return postSSE('/questions/generate', body, options);
}

/** GET /questions/draft/{draftId} */
export async function getDraft(draftId) {
  const res = await get(`/questions/draft/${draftId}`);
  return res.data;
}

/** PUT /questions/{questionId} — edit a draft question */
export async function updateQuestion(questionId, body) {
  const res = await put(`/questions/${questionId}`, body);
  return res;
}

/** POST /questions/{questionId}/regenerate */
export async function regenerateQuestion(questionId, body) {
  const res = await post(`/questions/${questionId}/regenerate`, body);
  return res.data;
}

/** DELETE /questions/{questionId}?draft_id=... */
export async function deleteQuestion(questionId, draftId) {
  const res = await del(`/questions/${questionId}?draft_id=${encodeURIComponent(draftId)}`);
  return res;
}

/** POST /questions/confirm — save draft to bank */
export async function confirmQuestions(body) {
  const res = await post('/questions/confirm', body);
  return res.data;
}

/** GET /knowledge-graph/topics/{courseId} */
export async function fetchTopics(courseId) {
  const res = await get(`/knowledge-graph/topics/${courseId}`);
  return res.data;
}

/** GET /questions/bank — list questions from bank */
export async function fetchBankQuestions({ course_id, question_type, kp_id, difficulty, page = 1, size = 20 }) {
  const params = new URLSearchParams();
  if (course_id) params.set('course_id', course_id);
  if (question_type) params.set('question_type', question_type);
  if (kp_id) params.set('kp_id', kp_id);
  if (difficulty) params.set('difficulty', difficulty);
  params.set('page', String(page));
  params.set('size', String(size));
  const res = await get(`/questions/bank?${params.toString()}`);
  return res.data;
}

/** GET /questions/bank/stats — bank statistics */
export async function fetchBankStats(courseId) {
  const res = await get(`/questions/bank/stats?course_id=${courseId}`);
  return res.data;
}

/** DELETE /questions/bank/{questionId} */
export async function deleteBankQuestion(questionId, courseId) {
  const res = await del(`/questions/bank/${questionId}?course_id=${encodeURIComponent(courseId)}`);
  return res;
}
