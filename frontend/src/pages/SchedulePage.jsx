import { useState, useEffect } from 'react';
import { Plus, X, Loader2, Pencil, Trash2, Calendar } from 'lucide-react';
import { useCourse } from '../context/CourseContext';
import { getSchedules, createSchedule, updateSchedule, deleteSchedule } from '../api/scheduleService';

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

export default function SchedulePage() {
  const { courses } = useCourse();
  const [schedules, setSchedules] = useState([]);
  const [loading, setLoading] = useState(false);
  const [semester, setSemester] = useState('2025-Spring');
  const [showModal, setShowModal] = useState(false);
  const [editingSchedule, setEditingSchedule] = useState(null);
  const [form, setForm] = useState({
    course_id: '',
    weekday: 1,
    start_time: '08:00',
    end_time: '09:40',
    location: '',
    semester: '2025-Spring',
    week_start: 1,
    week_end: 16,
  });

  async function fetchSchedules() {
    setLoading(true);
    try {
      const data = await getSchedules();
      setSchedules(Array.isArray(data) ? data : []);
    } catch {
      setSchedules([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    fetchSchedules();
  }, []);

  function openCreate(weekday) {
    setEditingSchedule(null);
    setForm({
      course_id: courses[0]?.course_id || '',
      weekday: weekday || 1,
      start_time: '08:00',
      end_time: '09:40',
      location: '',
      semester,
      week_start: 1,
      week_end: 16,
    });
    setShowModal(true);
  }

  function openEdit(schedule) {
    setEditingSchedule(schedule);
    setForm({
      course_id: schedule.course_id || '',
      weekday: schedule.weekday || 1,
      start_time: schedule.start_time || '08:00',
      end_time: schedule.end_time || '09:40',
      location: schedule.location || '',
      semester: schedule.semester || semester,
      week_start: schedule.week_start || 1,
      week_end: schedule.week_end || 16,
    });
    setShowModal(true);
  }

  async function handleSave() {
    try {
      if (editingSchedule) {
        await updateSchedule(editingSchedule.schedule_id || editingSchedule.id, form);
      } else {
        await createSchedule(form);
      }
      setShowModal(false);
      fetchSchedules();
    } catch { /* ignore */ }
  }

  async function handleDelete(scheduleId) {
    if (!window.confirm('确定删除该课表？')) return;
    try {
      await deleteSchedule(scheduleId);
      fetchSchedules();
    } catch { /* ignore */ }
  }

  // Group schedules by weekday
  const byWeekday = {};
  for (let i = 1; i <= 7; i++) byWeekday[i] = [];
  schedules.forEach((s) => {
    const wd = s.weekday || 1;
    if (byWeekday[wd]) byWeekday[wd].push(s);
  });

  function getCourseName(courseId) {
    return courses.find((c) => c.course_id === courseId)?.course_name || courseId;
  }

  const inputClass = 'w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200';

  return (
    <div className="flex-1 overflow-y-auto bg-gray-50 dark:bg-gray-900 p-6">
      {/* Top bar */}
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-4 mb-6 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Calendar className="w-5 h-5 text-indigo-600" />
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">课表管理</h2>
          <select
            value={semester}
            onChange={(e) => setSemester(e.target.value)}
            className="px-3 py-1.5 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200"
          >
            <option value="2024-Fall">2024 秋季</option>
            <option value="2025-Spring">2025 春季</option>
            <option value="2025-Fall">2025 秋季</option>
          </select>
        </div>
        <button
          onClick={() => openCreate(1)}
          className="flex items-center gap-1.5 px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition"
        >
          <Plus className="w-4 h-4" />
          添加课程
        </button>
      </div>

      {/* Week view */}
      {loading ? (
        <div className="flex justify-center py-16">
          <Loader2 className="w-6 h-6 animate-spin text-indigo-500" />
        </div>
      ) : (
        <div className="grid grid-cols-7 gap-3">
          {WEEKDAYS.map((label, i) => {
            const wd = i + 1;
            const items = byWeekday[wd] || [];
            return (
              <div key={wd} className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl overflow-hidden min-h-[300px]">
                <div className="px-3 py-2 bg-gray-50 dark:bg-gray-700/50 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
                  <span className="text-sm font-semibold text-gray-700 dark:text-gray-200">{label}</span>
                  <button
                    onClick={() => openCreate(wd)}
                    className="p-1 text-gray-400 hover:text-indigo-600 transition"
                    title="添加"
                  >
                    <Plus className="w-3.5 h-3.5" />
                  </button>
                </div>
                <div className="p-2 space-y-2">
                  {items.map((s) => {
                    const sid = s.schedule_id || s.id;
                    return (
                      <div
                        key={sid}
                        onClick={() => openEdit(s)}
                        className="group bg-indigo-50 dark:bg-indigo-900/20 border border-indigo-200 dark:border-indigo-800 rounded-lg p-2.5 cursor-pointer hover:shadow-md transition"
                      >
                        <p className="text-xs font-semibold text-indigo-700 dark:text-indigo-300 truncate">
                          {getCourseName(s.course_id)}
                        </p>
                        <p className="text-[10px] text-gray-500 dark:text-gray-400 mt-1">
                          {s.start_time} - {s.end_time}
                        </p>
                        {s.location && (
                          <p className="text-[10px] text-gray-400 dark:text-gray-500">{s.location}</p>
                        )}
                        <div className="flex justify-end gap-1 mt-1 opacity-0 group-hover:opacity-100 transition">
                          <button
                            onClick={(e) => { e.stopPropagation(); openEdit(s); }}
                            className="p-0.5 text-gray-400 hover:text-indigo-600"
                          >
                            <Pencil className="w-3 h-3" />
                          </button>
                          <button
                            onClick={(e) => { e.stopPropagation(); handleDelete(sid); }}
                            className="p-0.5 text-gray-400 hover:text-red-500"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm">
          <div className="bg-white dark:bg-gray-800 rounded-xl shadow-2xl w-full max-w-md mx-4 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-gray-800 dark:text-gray-100">
                {editingSchedule ? '编辑课表' : '添加课表'}
              </h3>
              <button onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">课程</label>
                <select value={form.course_id} onChange={(e) => setForm({ ...form, course_id: e.target.value })} className={inputClass}>
                  <option value="">选择课程</option>
                  {courses.map((c) => (
                    <option key={c.course_id} value={c.course_id}>{c.course_name}</option>
                  ))}
                </select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">星期</label>
                  <select value={form.weekday} onChange={(e) => setForm({ ...form, weekday: parseInt(e.target.value) })} className={inputClass}>
                    {WEEKDAYS.map((d, i) => (
                      <option key={i} value={i + 1}>{d}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">教室</label>
                  <input value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })}
                    placeholder="如: A301" className={inputClass} />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">开始时间</label>
                  <input type="time" value={form.start_time} onChange={(e) => setForm({ ...form, start_time: e.target.value })} className={inputClass} />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">结束时间</label>
                  <input type="time" value={form.end_time} onChange={(e) => setForm({ ...form, end_time: e.target.value })} className={inputClass} />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">起始周</label>
                  <input type="number" min={1} max={20} value={form.week_start} onChange={(e) => setForm({ ...form, week_start: parseInt(e.target.value) || 1 })} className={inputClass} />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">结束周</label>
                  <input type="number" min={1} max={20} value={form.week_end} onChange={(e) => setForm({ ...form, week_end: parseInt(e.target.value) || 16 })} className={inputClass} />
                </div>
              </div>
            </div>
            <div className="flex justify-end gap-3 pt-2">
              <button onClick={() => setShowModal(false)}
                className="px-4 py-2 text-sm text-gray-700 dark:text-gray-300 border border-gray-300 dark:border-gray-600 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700">
                取消
              </button>
              <button onClick={handleSave}
                disabled={!form.course_id}
                className="px-4 py-2 text-sm text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg disabled:opacity-50">
                {editingSchedule ? '保存' : '创建'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
