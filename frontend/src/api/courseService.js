import { get, post, postForm, put, del } from './client';

export async function getCourses() {
  const res = await get('/courses');
  return res.data;
}

export async function getCourseDetail(courseId) {
  const res = await get(`/courses/${courseId}`);
  return res.data;
}

export async function getChapters(courseId) {
  const res = await get(`/courses/${courseId}/chapters`);
  return res.data;
}

export async function createCourse(data) {
  // Legacy JSON version — still works if backend accepts JSON
  const res = await post('/courses', data);
  return res.data;
}

export async function createCourseWithForm(formData) {
  const res = await postForm('/courses', formData);
  return res.data;
}

export async function updateCourse(courseId, data) {
  const res = await put(`/courses/${courseId}`, data);
  return res.data;
}

export async function deleteCourse(courseId) {
  const res = await del(`/courses/${courseId}`);
  return res;
}
