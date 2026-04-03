import { useState, useEffect } from 'react';
import {
  User,
  Camera,
  Mail,
  Phone,
  MapPin,
  Edit,
  Key,
  Users,
  Calendar,
  Book,
  Star,
  GraduationCap,
  BookOpen,
  FileText,
  ClipboardCheck,
  MessageCircle,
  Loader2,
  Pencil,
  Trash2,
  Plus,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useCourse } from '../context/CourseContext';
import { getFullProfile, updateProfile, changePassword, getTeachingStats, getRecentActivities, getPreferences, savePreferences } from '../api/userService';
import { getClasses, getClassStudents, createClass, updateClass, deleteClass } from '../api/classService';
import { updateCourse, deleteCourse } from '../api/courseService';
import MemoList from '../components/MemoList';
import CreateCourseModal from '../components/CreateCourseModal';
import CourseOutlineEditor from '../components/CourseOutlineEditor';

export default function UserCenterPage() {
  const { user } = useAuth();
  const { courses, refreshCourses, refreshOutlines } = useCourse();

  const [profile, setProfile] = useState(null);
  const [classes, setClasses] = useState([]);
  const [stats, setStats] = useState(null);
  const [activities, setActivities] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showCourseModal, setShowCourseModal] = useState(false);
  const [editingProfile, setEditingProfile] = useState(false);
  const [editForm, setEditForm] = useState({ name: '', description: '', teaching_style: '' });
  const [changingPw, setChangingPw] = useState(false);
  const [pwForm, setPwForm] = useState({ old_password: '', new_password: '' });
  const [pwMsg, setPwMsg] = useState('');

  // Class CRUD state
  const [showClassModal, setShowClassModal] = useState(false);
  const [editingClass, setEditingClass] = useState(null);
  const [classForm, setClassForm] = useState({ class_name: '', semester: '2025-Spring' });

  // Course edit state
  const [editingCourse, setEditingCourse] = useState(null);
  const [courseForm, setCourseForm] = useState({ course_name: '', course_info: '', allowed_number: 80 });

  // Outline editor state
  const [outlineCourseId, setOutlineCourseId] = useState(null);

  // Preferences state
  const [prefs, setPrefs] = useState({
    dark_mode: false,
    notifications: true,
    default_course_id: '',
    teaching_style: '',
  });
  const [prefsSaving, setPrefsSaving] = useState(false);
  const [prefsMsg, setPrefsMsg] = useState('');

  async function fetchClasses() {
    try {
      const cls = await getClasses();
      setClasses(cls || []);
    } catch { /* ignore */ }
  }

  useEffect(() => {
    async function load() {
      try {
        const [p, cls, s, a, prf] = await Promise.all([
          getFullProfile().catch(() => null),
          getClasses().catch(() => []),
          getTeachingStats().catch(() => null),
          getRecentActivities(5).catch(() => []),
          getPreferences().catch(() => null),
        ]);
        setProfile(p);
        setClasses(cls || []);
        setStats(s);
        setActivities(a || []);
        if (p) {
          setEditForm({ name: p.name || '', description: p.description || '', teaching_style: p.teaching_style || '' });
        }
        if (prf) {
          setPrefs({
            dark_mode: prf.dark_mode ?? false,
            notifications: prf.notifications ?? true,
            default_course_id: prf.default_course_id ?? '',
            teaching_style: prf.teaching_style ?? '',
          });
        }
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  const handleSaveProfile = async () => {
    try {
      await updateProfile(editForm);
      setEditingProfile(false);
      const p = await getFullProfile();
      setProfile(p);
    } catch (err) {
      alert(err.message);
    }
  };

  const handleChangePassword = async () => {
    try {
      await changePassword(pwForm.old_password, pwForm.new_password);
      setPwMsg('密码修改成功');
      setChangingPw(false);
      setPwForm({ old_password: '', new_password: '' });
    } catch (err) {
      setPwMsg(err.message);
    }
  };

  // ---- Class handlers ----
  const openCreateClass = () => {
    setEditingClass(null);
    setClassForm({ class_name: '', semester: '2025-Spring' });
    setShowClassModal(true);
  };

  const openEditClass = (cls) => {
    setEditingClass(cls);
    setClassForm({ class_name: cls.class_name, semester: cls.semester || '2025-Spring' });
    setShowClassModal(true);
  };

  const handleSaveClass = async () => {
    try {
      if (editingClass) {
        await updateClass(editingClass.class_id, classForm);
      } else {
        await createClass(classForm);
      }
      setShowClassModal(false);
      await fetchClasses();
    } catch (err) {
      alert(err.message);
    }
  };

  const handleDeleteClass = async (classId) => {
    if (!confirm('确定要删除该班级吗？')) return;
    try {
      await deleteClass(classId);
      await fetchClasses();
    } catch (err) {
      alert(err.message);
    }
  };

  // ---- Course handlers ----
  const openEditCourse = (course) => {
    setEditingCourse(course);
    setCourseForm({
      course_name: course.course_name || '',
      course_info: course.course_info || '',
      allowed_number: course.allowed_number || 80,
    });
  };

  const handleSaveCourse = async () => {
    if (!editingCourse) return;
    try {
      await updateCourse(editingCourse.course_id, courseForm);
      setEditingCourse(null);
      refreshCourses?.();
    } catch (err) {
      alert(err.message);
    }
  };

  const handleDeleteCourse = async (courseId) => {
    if (!confirm('确定要删除该课程吗？')) return;
    try {
      await deleteCourse(courseId);
      refreshCourses?.();
    } catch (err) {
      alert(err.message);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="w-6 h-6 animate-spin text-indigo-500" />
      </div>
    );
  }

  const displayProfile = profile || { name: user?.name || '教师' };

  const statsData = [
    { icon: BookOpen, value: stats?.course_count ?? '-', label: '课程数量', color: 'text-amber-600 bg-amber-50 dark:bg-amber-900/30 dark:text-amber-400' },
    { icon: Users, value: stats?.student_count ?? '-', label: '学生总数', color: 'text-emerald-600 bg-emerald-50 dark:bg-emerald-900/30 dark:text-emerald-400' },
    { icon: FileText, value: stats?.plan_count ?? '-', label: '教案数', color: 'text-indigo-600 bg-indigo-50 dark:bg-indigo-900/30 dark:text-indigo-400' },
    { icon: GraduationCap, value: stats?.class_count ?? '-', label: '班级数', color: 'text-rose-600 bg-rose-50 dark:bg-rose-900/30 dark:text-rose-400' },
  ];

  const activityIcons = { '导入学生': Users, 'AI批改': ClipboardCheck, '教师修正分数': ClipboardCheck };

  return (
    <div className="flex-1 overflow-y-auto p-6">
      <div className="flex gap-6 max-w-[1400px] mx-auto">
        {/* ========== Left Column: Profile Card ========== */}
        <div className="w-72 shrink-0 space-y-4">
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-6 space-y-5">
            <div className="flex justify-center">
              <div className="relative">
                <div className="w-24 h-24 rounded-full bg-indigo-100 dark:bg-indigo-900/40 flex items-center justify-center">
                  <User className="w-12 h-12 text-indigo-400 dark:text-indigo-300" />
                </div>
                <button className="absolute bottom-0 right-0 w-8 h-8 bg-indigo-600 hover:bg-indigo-700 text-white rounded-full flex items-center justify-center shadow-lg transition">
                  <Camera className="w-4 h-4" />
                </button>
              </div>
            </div>
            <div className="text-center">
              <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">{displayProfile.name}</h2>
              <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">{displayProfile.teaching_style || '教师'}</p>
            </div>
            <div className="space-y-2 pt-2 border-t border-gray-100 dark:border-gray-700">
              <button
                onClick={() => setEditingProfile(!editingProfile)}
                className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-medium transition"
              >
                <Edit className="w-4 h-4" /> 编辑资料
              </button>
              <button
                onClick={() => setChangingPw(!changingPw)}
                className="w-full flex items-center justify-center gap-2 px-4 py-2.5 border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700 rounded-lg text-sm font-medium transition"
              >
                <Key className="w-4 h-4" /> 修改密码
              </button>
            </div>
          </div>

          {/* Edit Profile Form */}
          {editingProfile && (
            <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5 space-y-3">
              <h4 className="text-sm font-semibold">编辑资料</h4>
              <input value={editForm.name} onChange={e => setEditForm({ ...editForm, name: e.target.value })}
                placeholder="姓名" className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              <textarea value={editForm.description} onChange={e => setEditForm({ ...editForm, description: e.target.value })}
                placeholder="个人简介" rows={3} className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 resize-vertical" />
              <input value={editForm.teaching_style} onChange={e => setEditForm({ ...editForm, teaching_style: e.target.value })}
                placeholder="教学风格" className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              <button onClick={handleSaveProfile}
                className="w-full py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700">保存</button>
            </div>
          )}

          {/* Preferences Card */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5 space-y-3">
            <h4 className="text-sm font-semibold text-gray-800 dark:text-gray-100">偏好设置</h4>
            <div className="flex items-center justify-between">
              <span className="text-sm text-gray-700 dark:text-gray-300">深色模式</span>
              <button
                onClick={() => setPrefs({ ...prefs, dark_mode: !prefs.dark_mode })}
                className={`w-10 h-5 rounded-full transition ${prefs.dark_mode ? 'bg-indigo-600' : 'bg-gray-300 dark:bg-gray-600'}`}
              >
                <div className={`w-4 h-4 bg-white rounded-full transition-transform ${prefs.dark_mode ? 'translate-x-5' : 'translate-x-0.5'}`} />
              </button>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-sm text-gray-700 dark:text-gray-300">通知开关</span>
              <button
                onClick={() => setPrefs({ ...prefs, notifications: !prefs.notifications })}
                className={`w-10 h-5 rounded-full transition ${prefs.notifications ? 'bg-indigo-600' : 'bg-gray-300 dark:bg-gray-600'}`}
              >
                <div className={`w-4 h-4 bg-white rounded-full transition-transform ${prefs.notifications ? 'translate-x-5' : 'translate-x-0.5'}`} />
              </button>
            </div>
            <div>
              <label className="block text-sm text-gray-700 dark:text-gray-300 mb-1">默认课程</label>
              <select
                value={prefs.default_course_id}
                onChange={(e) => setPrefs({ ...prefs, default_course_id: e.target.value })}
                className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200"
              >
                <option value="">未选择</option>
                {courses.map((c) => (
                  <option key={c.course_id} value={c.course_id}>{c.course_name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-sm text-gray-700 dark:text-gray-300 mb-1">偏好教学风格</label>
              <input
                value={prefs.teaching_style}
                onChange={(e) => setPrefs({ ...prefs, teaching_style: e.target.value })}
                placeholder="如: 案例驱动, 互动式"
                className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200"
              />
            </div>
            {prefsMsg && <p className="text-xs text-gray-500">{prefsMsg}</p>}
            <button
              onClick={async () => {
                setPrefsSaving(true);
                setPrefsMsg('');
                try {
                  await savePreferences(prefs);
                  setPrefsMsg('偏好已保存');
                } catch (err) {
                  setPrefsMsg(err.message || '保存失败');
                } finally {
                  setPrefsSaving(false);
                }
              }}
              disabled={prefsSaving}
              className="w-full py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 disabled:opacity-50"
            >
              {prefsSaving ? '保存中...' : '保存偏好'}
            </button>
          </div>

          {/* Change Password Form */}
          {changingPw && (
            <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5 space-y-3">
              <h4 className="text-sm font-semibold">修改密码</h4>
              <input type="password" value={pwForm.old_password}
                onChange={e => setPwForm({ ...pwForm, old_password: e.target.value })}
                placeholder="旧密码" className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              <input type="password" value={pwForm.new_password}
                onChange={e => setPwForm({ ...pwForm, new_password: e.target.value })}
                placeholder="新密码" className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              {pwMsg && <p className="text-xs text-gray-500">{pwMsg}</p>}
              <button onClick={handleChangePassword}
                className="w-full py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700">确认修改</button>
            </div>
          )}
        </div>

        {/* ========== Center Column ========== */}
        <div className="flex-1 min-w-0 space-y-6">
          {/* Classes Card */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-gray-800 dark:text-gray-100">班级管理</h3>
              <button onClick={openCreateClass}
                className="flex items-center gap-1 text-sm text-indigo-600 hover:text-indigo-700 dark:text-indigo-400 font-medium">
                <Plus className="w-4 h-4" /> 添加班级
              </button>
            </div>
            <div className="space-y-3">
              {classes.length === 0 ? (
                <p className="text-sm text-gray-400 text-center py-4">暂无班级</p>
              ) : (
                classes.map((cls) => (
                  <div key={cls.class_id}
                    className="border border-gray-100 dark:border-gray-700 rounded-lg p-4 hover:shadow-sm transition">
                    <div className="flex items-center justify-between">
                      <div>
                        <h4 className="font-medium text-gray-800 dark:text-gray-100">{cls.class_name}</h4>
                        <div className="flex items-center gap-4 mt-2">
                          <span className="flex items-center gap-1.5 text-sm text-gray-500 dark:text-gray-400">
                            <Users className="w-3.5 h-3.5" /> {cls.student_count} 学生
                          </span>
                          <span className="flex items-center gap-1.5 text-sm text-gray-500 dark:text-gray-400">
                            <Calendar className="w-3.5 h-3.5" /> {cls.semester}
                          </span>
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <button onClick={() => openEditClass(cls)}
                          className="p-1.5 text-gray-400 hover:text-indigo-600 dark:hover:text-indigo-400 rounded transition"
                          title="编辑">
                          <Pencil className="w-4 h-4" />
                        </button>
                        <button onClick={() => handleDeleteClass(cls.class_id)}
                          className="p-1.5 text-gray-400 hover:text-red-600 dark:hover:text-red-400 rounded transition"
                          title="删除">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Courses Card */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-gray-800 dark:text-gray-100">课程管理</h3>
              <button onClick={() => setShowCourseModal(true)}
                className="flex items-center gap-1 text-sm text-indigo-600 hover:text-indigo-700 dark:text-indigo-400 font-medium">
                <Plus className="w-4 h-4" /> 新建课程
              </button>
            </div>
            <div className="space-y-3">
              {courses.length === 0 ? (
                <p className="text-sm text-gray-400 text-center py-4">暂无课程</p>
              ) : (
                courses.map((course) => (
                  <div key={course.course_id}
                    className="border border-gray-100 dark:border-gray-700 rounded-lg p-4 hover:shadow-sm transition">
                    <div className="flex items-center justify-between">
                      <div className="min-w-0 flex-1">
                        <h4 className="font-medium text-gray-800 dark:text-gray-100">{course.course_name}</h4>
                        <div className="flex items-center gap-4 mt-2">
                          <span className="text-sm text-gray-500 dark:text-gray-400">{course.semester}</span>
                          <span className="text-sm text-gray-500 dark:text-gray-400">
                            {course.total_students || course.enrolled_number || 0} 人
                          </span>
                          {course.class_names && (
                            <span className="text-sm text-gray-400 dark:text-gray-500 truncate">{course.class_names}</span>
                          )}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <button onClick={() => setOutlineCourseId(course.course_id)}
                          className="px-2 py-1 text-xs text-indigo-600 dark:text-indigo-400 border border-indigo-200 dark:border-indigo-700 rounded-md hover:bg-indigo-50 dark:hover:bg-indigo-900/30 transition"
                          title="编辑大纲">
                          <Book className="w-3.5 h-3.5 inline mr-1" style={{ verticalAlign: -2 }} />大纲
                        </button>
                        <button onClick={() => openEditCourse(course)}
                          className="p-1.5 text-gray-400 hover:text-indigo-600 dark:hover:text-indigo-400 rounded transition"
                          title="编辑">
                          <Pencil className="w-4 h-4" />
                        </button>
                        <button onClick={() => handleDeleteCourse(course.course_id)}
                          className="p-1.5 text-gray-400 hover:text-red-600 dark:hover:text-red-400 rounded transition"
                          title="删除">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Memo Management */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <MemoList />
          </div>
        </div>

        {/* ========== Right Column: Stats ========== */}
        <div className="w-80 shrink-0 space-y-6">
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <h3 className="font-semibold text-gray-800 dark:text-gray-100 mb-4">教学统计</h3>
            <div className="grid grid-cols-2 gap-3">
              {statsData.map((stat, i) => {
                const Icon = stat.icon;
                return (
                  <div key={i} className="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-3 text-center">
                    <div className={`w-10 h-10 rounded-lg ${stat.color} flex items-center justify-center mx-auto mb-2`}>
                      <Icon className="w-5 h-5" />
                    </div>
                    <div className="text-xl font-bold text-gray-800 dark:text-gray-100">{stat.value}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">{stat.label}</div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <h3 className="font-semibold text-gray-800 dark:text-gray-100 mb-4">最近活动</h3>
            <div className="space-y-4">
              {activities.length === 0 ? (
                <p className="text-sm text-gray-400 text-center">暂无活动</p>
              ) : (
                activities.map((a, i) => (
                  <div key={i} className="flex gap-3">
                    <div className="flex flex-col items-center">
                      <div className="w-8 h-8 rounded-full bg-gray-50 dark:bg-gray-700/50 flex items-center justify-center shrink-0">
                        <FileText className="w-4 h-4 text-indigo-500" />
                      </div>
                      {i < activities.length - 1 && <div className="w-px flex-1 bg-gray-200 dark:bg-gray-700 mt-1" />}
                    </div>
                    <div className="pb-4">
                      <p className="text-sm text-gray-700 dark:text-gray-300 leading-snug">{a.operation || a.text}</p>
                      <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">{a.details || ''}</p>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>

      <CreateCourseModal
        open={showCourseModal}
        onClose={() => setShowCourseModal(false)}
        onCreated={() => refreshCourses?.()}
      />

      {/* ===== Class Create/Edit Modal ===== */}
      {showClassModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white dark:bg-gray-800 rounded-xl shadow-xl w-full max-w-md p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-gray-800 dark:text-gray-100">
                {editingClass ? '编辑班级' : '添加班级'}
              </h3>
              <button onClick={() => setShowClassModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">班级名称</label>
                <input value={classForm.class_name}
                  onChange={e => setClassForm({ ...classForm, class_name: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">学期</label>
                <input value={classForm.semester}
                  onChange={e => setClassForm({ ...classForm, semester: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              </div>
            </div>
            <div className="flex justify-end gap-3 pt-2">
              <button onClick={() => setShowClassModal(false)}
                className="px-4 py-2 text-sm text-gray-700 dark:text-gray-300 border border-gray-300 dark:border-gray-600 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700">
                取消
              </button>
              <button onClick={handleSaveClass}
                disabled={!classForm.class_name.trim()}
                className="px-4 py-2 text-sm text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg disabled:opacity-50">
                {editingClass ? '保存' : '创建'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ===== Course Outline Editor ===== */}
      {outlineCourseId && (
        <CourseOutlineEditor
          courseId={outlineCourseId}
          onClose={() => { setOutlineCourseId(null); refreshOutlines(); }}
        />
      )}

      {/* ===== Course Edit Modal ===== */}
      {editingCourse && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white dark:bg-gray-800 rounded-xl shadow-xl w-full max-w-md p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-gray-800 dark:text-gray-100">编辑课程</h3>
              <button onClick={() => setEditingCourse(null)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">课程名称</label>
                <input value={courseForm.course_name}
                  onChange={e => setCourseForm({ ...courseForm, course_name: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">课程简介</label>
                <textarea value={courseForm.course_info}
                  onChange={e => setCourseForm({ ...courseForm, course_info: e.target.value })}
                  rows={3}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 resize-vertical" />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">课容量</label>
                <input type="number" value={courseForm.allowed_number}
                  onChange={e => setCourseForm({ ...courseForm, allowed_number: parseInt(e.target.value) || 0 })}
                  className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200" />
              </div>
            </div>
            <div className="flex justify-end gap-3 pt-2">
              <button onClick={() => setEditingCourse(null)}
                className="px-4 py-2 text-sm text-gray-700 dark:text-gray-300 border border-gray-300 dark:border-gray-600 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700">
                取消
              </button>
              <button onClick={handleSaveCourse}
                disabled={!courseForm.course_name.trim()}
                className="px-4 py-2 text-sm text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg disabled:opacity-50">
                保存
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
