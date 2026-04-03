import { get, post, put, del } from './client';

export async function getClasses() {
  const res = await get('/classes');
  return res.data;
}

export async function getClassStudents(classId) {
  const res = await get(`/classes/${classId}/students`);
  return res.data;
}

export async function createClass(data) {
  const res = await post('/classes', data);
  return res.data;
}

export async function updateClass(classId, data) {
  const res = await put(`/classes/${classId}`, data);
  return res.data;
}

export async function deleteClass(classId) {
  const res = await del(`/classes/${classId}`);
  return res;
}
