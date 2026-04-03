import { get, post, put, del } from './client';

export async function getSchedules(dateStr) {
  const params = dateStr ? `?date_str=${dateStr}` : '';
  const res = await get(`/schedules${params}`);
  return res.data;
}

export async function createSchedule(data) {
  const res = await post('/schedules', data);
  return res.data;
}

export async function updateSchedule(scheduleId, data) {
  const res = await put(`/schedules/${scheduleId}`, data);
  return res;
}

export async function deleteSchedule(scheduleId) {
  const res = await del(`/schedules/${scheduleId}`);
  return res;
}
