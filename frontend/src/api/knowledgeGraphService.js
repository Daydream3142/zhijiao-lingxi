import { get, del, postForm } from './client';

export async function buildKnowledgeGraph(formData) {
  const res = await postForm('/knowledge-graph/build', formData);
  return res.data;
}

export async function getTopics(courseId) {
  const res = await get(`/knowledge-graph/topics/${courseId}`);
  return res.data;
}

export async function getRelationships(courseId) {
  const res = await get(`/knowledge-graph/relationships/${courseId}`);
  return res.data;
}

export async function getTextbooks(courseId) {
  const res = await get(`/knowledge-graph/textbooks/${courseId}`);
  return res.data;
}

export async function deleteTextbook(textbookId) {
  const res = await del(`/knowledge-graph/textbooks/${textbookId}`);
  return res;
}
