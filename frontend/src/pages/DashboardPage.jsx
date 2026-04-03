import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  FileText,
  Search,
  BarChart3,
  Users,
  BookOpen,
  Loader2,
  Bell,
  Plus,
  Upload,
  CheckCircle,
  AlertCircle,
  TrendingUp,
} from 'lucide-react';
import { useCourse } from '../context/CourseContext';
import CreateCourseModal from '../components/CreateCourseModal';

export default function DashboardPage() {
  const navigate = useNavigate();
  const { courses, refreshCourses } = useCourse();
  const [stats, setStats] = useState(null);
  const [activities, setActivities] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [recommendations, setRecommendations] = useState([]);
  const [efficiency, setEfficiency] = useState(null);
  const [notifications, setNotifications] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showCourseModal, setShowCourseModal] = useState(false);

  useEffect(() => {
    async function load() {
      try {
        const ds = await import('../api/dashboardService');
        const ns = await import('../api/notificationService');
        const [s, a, t, r, e, n] = await Promise.all([
          ds.getStats().catch(() => null),
          ds.getRecentActivities().catch(() => []),
          ds.getTasks().catch(() => []),
          ds.getRecommendations().catch(() => []),
          ds.getEfficiency().catch(() => null),
          ns.getNotifications(5).catch(() => []),
        ]);
        setStats(s);
        setActivities(a || []);
        setTasks(t || []);
        setRecommendations(r || []);
        setEfficiency(e);
        setNotifications(n || []);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="w-6 h-6 animate-spin text-indigo-500" />
      </div>
    );
  }

  const completionRate = efficiency?.completion_rate ?? 0;
  const onlineMinutes = efficiency?.online_minutes_today ?? 0;
  const ungradedCount = efficiency?.ungraded_count ?? 0;

  const priorityIcons = {
    high: <AlertCircle className="w-4 h-4 text-red-500" />,
    medium: <AlertCircle className="w-4 h-4 text-amber-500" />,
    low: <AlertCircle className="w-4 h-4 text-green-500" />,
  };

  return (
    <div className="p-6 space-y-6">
      {/* Three-column layout */}
      <div className="grid grid-cols-1 lg:grid-cols-[280px_1fr_280px] gap-6">

        {/* ========== LEFT: Course Cards ========== */}
        <div className="space-y-4">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">
            我的课程
          </h2>
          {courses.length === 0 ? (
            <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5 text-center text-sm text-gray-400">
              暂无课程
            </div>
          ) : (
            courses.map((course) => (
              <div
                key={course.course_id}
                className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl overflow-hidden"
              >
                <div className="px-4 py-3 flex items-center justify-between border-b border-gray-100 dark:border-gray-700">
                  <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 truncate">
                    {course.name || course.course_name}
                  </h3>
                  <span className="shrink-0 ml-2 px-2 py-0.5 text-xs rounded-full bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300">
                    备课中
                  </span>
                </div>
                <div className="px-4 py-3 space-y-3">
                  <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
                    <Users className="w-4 h-4" />
                    <span>{course.total_students || course.enrolled_number || 0} 名学生</span>
                  </div>
                  {course.class_names && (
                    <div className="text-xs text-gray-400 dark:text-gray-500 truncate" title={course.class_names}>
                      {course.class_names}
                    </div>
                  )}
                  <button
                    onClick={() => navigate('/teaching-design')}
                    className="w-full py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition"
                  >
                    教案设计
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        {/* ========== CENTER: Data Dashboard ========== */}
        <div className="space-y-6">

          {/* Task Reminders */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-4 flex items-center gap-2">
              <CheckCircle className="w-4 h-4 text-indigo-500" />
              任务提醒
            </h3>
            <div className="space-y-3">
              {tasks.length === 0 ? (
                <p className="text-sm text-gray-400 text-center py-2">暂无待办任务</p>
              ) : (
                tasks.map((task, i) => (
                  <div key={i} className="flex items-center gap-2 text-sm">
                    {priorityIcons[task.priority] || priorityIcons.medium}
                    <span className="text-gray-600 dark:text-gray-300 flex-1">{task.title}</span>
                    {task.due_date && (
                      <span className="text-xs text-gray-400">{task.due_date}</span>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Resource Recommendations */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-4 flex items-center gap-2">
              <BookOpen className="w-4 h-4 text-indigo-500" />
              资源推荐
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              {recommendations.length === 0 ? (
                <p className="text-sm text-gray-400 col-span-3 text-center py-2">暂无推荐</p>
              ) : (
                recommendations.slice(0, 3).map((rec, i) => (
                  <div
                    key={i}
                    className="border border-gray-100 dark:border-gray-700 rounded-lg p-3 space-y-2"
                  >
                    <div className="flex items-center gap-2">
                      <FileText className="w-4 h-4 text-indigo-500" />
                      <span className="text-sm font-medium text-gray-700 dark:text-gray-200 truncate">
                        {rec.title || rec.resource_type}
                      </span>
                    </div>
                    <p className="text-xs text-gray-500 dark:text-gray-400">
                      {rec.reason || rec.description || '推荐资源'}
                    </p>
                  </div>
                ))
              )}
            </div>
            <button
              onClick={() => navigate('/resources')}
              className="mt-4 text-sm text-indigo-600 dark:text-indigo-400 hover:underline"
            >
              查看更多
            </button>
          </div>

          {/* Efficiency Stats */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-4 flex items-center gap-2">
              <TrendingUp className="w-4 h-4 text-indigo-500" />
              备课效率统计
            </h3>
            <div className="flex items-center justify-around">
              <div className="flex flex-col items-center gap-2">
                <svg className="w-20 h-20" viewBox="0 0 80 80">
                  <circle cx="40" cy="40" r="34" fill="none" stroke="currentColor"
                    className="text-gray-200 dark:text-gray-700" strokeWidth="8" />
                  <circle cx="40" cy="40" r="34" fill="none" stroke="currentColor"
                    className="text-indigo-500" strokeWidth="8" strokeLinecap="round"
                    strokeDasharray={`${2 * Math.PI * 34}`}
                    strokeDashoffset={`${2 * Math.PI * 34 * (1 - completionRate)}`}
                    transform="rotate(-90 40 40)" />
                  <text x="40" y="40" textAnchor="middle" dominantBaseline="central"
                    className="fill-gray-800 dark:fill-gray-100 text-sm font-bold" fontSize="14">
                    {Math.round(completionRate * 100)}%
                  </text>
                </svg>
                <span className="text-xs text-gray-500 dark:text-gray-400">完成率</span>
              </div>
              <div className="flex flex-col items-center gap-1">
                <span className="text-2xl font-bold text-gray-800 dark:text-gray-100">
                  {onlineMinutes}m
                </span>
                <span className="text-xs text-gray-500 dark:text-gray-400">今日在线</span>
              </div>
              <div className="flex flex-col items-center gap-1">
                <span className="text-2xl font-bold text-amber-500">{ungradedCount}</span>
                <span className="text-xs text-gray-500 dark:text-gray-400">待批改</span>
              </div>
            </div>
          </div>
        </div>

        {/* ========== RIGHT: Action Panel ========== */}
        <div className="space-y-4">

          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5 space-y-3">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">新建课程</h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">创建新的课程并开始备课流程</p>
            <button
              onClick={() => setShowCourseModal(true)}
              className="w-full flex items-center justify-center gap-2 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition"
            >
              <Plus className="w-4 h-4" />
              新建课程
            </button>
          </div>

          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5 space-y-3">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">导入历史数据</h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">导入已有的教学资源和备课记录</p>
            <button
              onClick={() => navigate('/user-center')}
              className="w-full flex items-center justify-center gap-2 py-2 text-sm font-medium text-indigo-600 dark:text-indigo-400 border border-indigo-300 dark:border-indigo-700 hover:bg-indigo-50 dark:hover:bg-indigo-900/20 rounded-lg transition"
            >
              <Upload className="w-4 h-4" />
              导入数据
            </button>
          </div>

          {/* Notifications */}
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-3 flex items-center gap-2">
              <Bell className="w-4 h-4 text-indigo-500" />
              通知
            </h3>
            <div className="space-y-3">
              {notifications.length === 0 ? (
                <p className="text-xs text-gray-400 text-center">暂无通知</p>
              ) : (
                notifications.map((n, i) => (
                  <div key={n.notification_id || i} className="flex items-start gap-2">
                    <Bell className={`w-3.5 h-3.5 mt-0.5 shrink-0 ${n.is_read ? 'text-gray-300' : 'text-indigo-500'}`} />
                    <div>
                      <p className="text-xs text-gray-600 dark:text-gray-300">{n.title}: {n.message}</p>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Quick Access Bar */}
      <div className="flex items-center justify-center gap-4 pt-2">
        <button
          onClick={() => setShowCourseModal(true)}
          className="px-6 py-2.5 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition flex items-center gap-2"
        >
          <Plus className="w-4 h-4" /> 新建课程
        </button>
        <button
          onClick={() => navigate('/teaching-design')}
          className="px-6 py-2.5 text-sm font-medium text-white bg-emerald-600 hover:bg-emerald-700 rounded-lg transition flex items-center gap-2"
        >
          <FileText className="w-4 h-4" /> 生成教案
        </button>
        <button
          onClick={() => navigate('/analytics')}
          className="px-6 py-2.5 text-sm font-medium text-white bg-violet-600 hover:bg-violet-700 rounded-lg transition flex items-center gap-2"
        >
          <BarChart3 className="w-4 h-4" /> 查看学情
        </button>
      </div>

      <CreateCourseModal
        open={showCourseModal}
        onClose={() => setShowCourseModal(false)}
        onCreated={() => refreshCourses?.()}
      />
    </div>
  );
}
