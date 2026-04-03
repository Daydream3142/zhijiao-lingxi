import { post, get, del, put } from './client';

export async function generateQuestions(courseId, questionCount, topic) {
  const res = await post('/exam/generate', {
    course_id: courseId,
    question_count: questionCount,
    topic: topic || undefined,
  });
  return res;
}

export async function generateWithTemplate({ courseId, chapter, topic, examTemplate, teachingPlan }) {
  const body = {
    course_id: courseId,
    chapter,
    topic,
    exam_template: examTemplate,
  };
  if (teachingPlan) {
    body.teaching_plan = teachingPlan;
  }
  const res = await post('/exam/generate', body);
  return res;
}

export async function gradeAnswers(items, questionSetId = '', studentId = '') {
  const res = await post('/exam/grade', {
    question_set_id: questionSetId,
    student_id: studentId,
    items,
  });
  return res;
}

export async function saveExam(data) {
  const res = await post('/exam/save', data);
  return res;
}

export async function listExams(courseId = '') {
  const query = courseId ? `?course_id=${courseId}` : '';
  const res = await get(`/exam/sets${query}`);
  return res.data;
}

export async function getExamDetail(examId) {
  const res = await get(`/exam/sets/${examId}`);
  return res.data;
}

export async function deleteExam(examId) {
  const res = await del(`/exam/sets/${examId}`);
  return res;
}

export async function publishExam(examId) {
  const res = await post(`/exam/sets/${examId}/publish`);
  return res;
}

export async function updateExamQuestions(examId, questions) {
  const res = await put(`/exam/sets/${examId}/questions`, { questions });
  return res.data;
}
