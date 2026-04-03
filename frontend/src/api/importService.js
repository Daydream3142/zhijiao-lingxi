const BASE = '/api/v1';

function authHeaders() {
  const token = localStorage.getItem('token');
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function importStudents(classId, file) {
  const form = new FormData();
  form.append('file', file);
  const res = await fetch(`${BASE}/import/students?class_id=${classId}`, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  });
  if (!res.ok) throw new Error(`Import failed: ${res.status}`);
  return res.json();
}

export async function importScores(courseId, file) {
  const form = new FormData();
  form.append('file', file);
  const res = await fetch(`${BASE}/import/scores?course_id=${courseId}`, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  });
  if (!res.ok) throw new Error(`Import failed: ${res.status}`);
  return res.json();
}

export async function importAnswers(examSetId, file) {
  const form = new FormData();
  form.append('file', file);
  const res = await fetch(`${BASE}/import/answers?exam_set_id=${examSetId}`, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  });
  if (!res.ok) throw new Error(`Import failed: ${res.status}`);
  return res.json();
}

export function getTemplateUrl(type) {
  return `${BASE}/import/templates/${type}`;
}
