import { useState, useEffect } from 'react';
import {
  BarChart3,
  TrendingUp,
  TrendingDown,
  AlertTriangle,
  Info,
  CheckCircle2,
  BookOpen,
  Target,
  Award,
  ArrowDown,
  Loader2,
  RefreshCw,
  ChevronRight,
} from 'lucide-react';
import { useCourse } from '../context/CourseContext';
import { get } from '../api/client';
import { getClasses } from '../api/classService';
import { listExams } from '../api/examService';

/* ========== Stat Card ========== */
function StatCard({ stat }) {
  const Icon = stat.icon;
  return (
    <div className={`rounded-xl p-4 ${stat.color}`}>
      <div className="flex items-start justify-between">
        <div className={`w-9 h-9 rounded-lg flex items-center justify-center ${stat.iconBg}`}>
          <Icon className="w-4.5 h-4.5" />
        </div>
        {stat.trend && (
          <span className={`flex items-center gap-0.5 text-xs font-medium ${stat.up ? 'text-green-600 dark:text-green-400' : 'text-red-500 dark:text-red-400'}`}>
            {stat.up ? <TrendingUp className="w-3.5 h-3.5" /> : <TrendingDown className="w-3.5 h-3.5" />}
            {stat.trend}
          </span>
        )}
      </div>
      <p className="text-2xl font-bold mt-3">{stat.value}</p>
      <p className="text-xs opacity-70 mt-0.5">{stat.label}</p>
    </div>
  );
}

/* ========== Behavior Bar Chart ========== */
function BehaviorBars({ items }) {
  return (
    <div className="space-y-4">
      {items.map((item) => (
        <div key={item.label}>
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-sm text-gray-700 dark:text-gray-300">{item.label}</span>
            <span className="text-sm font-semibold text-gray-800 dark:text-gray-200">{item.value}%</span>
          </div>
          <div className="h-2.5 bg-gray-100 dark:bg-gray-700 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full ${item.color} transition-all duration-700`}
              style={{ width: `${item.value}%` }}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

/* ========== Knowledge Mastery ========== */
function KnowledgeMastery({ items }) {
  function masteryColor(val) {
    if (val >= 85) return 'bg-emerald-500';
    if (val >= 75) return 'bg-blue-500';
    if (val >= 65) return 'bg-amber-500';
    return 'bg-red-500';
  }

  function masteryBg(val) {
    if (val >= 85) return 'bg-emerald-50 dark:bg-emerald-900/20';
    if (val >= 75) return 'bg-blue-50 dark:bg-blue-900/20';
    if (val >= 65) return 'bg-amber-50 dark:bg-amber-900/20';
    return 'bg-red-50 dark:bg-red-900/20';
  }

  if (items.length === 0) {
    return <p className="text-sm text-gray-400 text-center py-4">暂无知识点数据</p>;
  }

  return (
    <div className="space-y-3">
      {items.map((kp) => (
        <div key={kp.name} className={`rounded-lg p-3 ${masteryBg(kp.mastery)}`}>
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-medium text-gray-800 dark:text-gray-200">{kp.name}</span>
            <span className={`text-sm font-bold ${kp.mastery >= 80 ? 'text-emerald-600 dark:text-emerald-400' : kp.mastery >= 70 ? 'text-amber-600 dark:text-amber-400' : 'text-red-600 dark:text-red-400'}`}>
              {kp.mastery}%
            </span>
          </div>
          <div className="h-2 bg-gray-200 dark:bg-gray-600 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full ${masteryColor(kp.mastery)} transition-all duration-700`}
              style={{ width: `${kp.mastery}%` }}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

/* ========== Suggestion Cards ========== */
function SuggestionCards({ items }) {
  if (items.length === 0) {
    return <p className="text-sm text-gray-400 text-center py-4">暂无建议</p>;
  }

  return (
    <div className="space-y-3">
      {items.map((s, i) => {
        const Icon = s.icon;
        return (
          <div
            key={i}
            className={`bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4 border-l-4 ${s.borderColor}`}
          >
            <div className="flex items-start gap-3">
              <Icon className={`w-5 h-5 shrink-0 mt-0.5 ${s.iconColor}`} />
              <div>
                <h4 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-1">
                  {s.title}
                </h4>
                {s.desc && (
                  <p className="text-xs text-gray-500 dark:text-gray-400 leading-relaxed">
                    {s.desc}
                  </p>
                )}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

/* ============================================================
   Main AnalyticsPage
   ============================================================ */
export default function AnalyticsPage() {
  const { courses, selectedCourseId, setSelectedCourseId } = useCourse();
  const [classes, setClasses] = useState([]);
  const [classId, setClassId] = useState('');
  const [exams, setExams] = useState([]);
  const [selectedExamId, setSelectedExamId] = useState('');
  const [loading, setLoading] = useState(false);
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    async function loadClasses() {
      try {
        const data = await getClasses();
        setClasses(Array.isArray(data) ? data : []);
        if (data?.length > 0 && !classId) {
          setClassId(data[0].class_id);
        }
      } catch { /* ignore */ }
    }
    loadClasses();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Load exams when course changes
  useEffect(() => {
    if (!selectedCourseId) { setExams([]); setSelectedExamId(''); return; }
    listExams(selectedCourseId).then(data => {
      const published = (data || []).filter(e => e.status === 'published');
      setExams(published);
      setSelectedExamId('');
    }).catch(() => { setExams([]); });
  }, [selectedCourseId]);

  // Auto-load cached report when course or class changes
  useEffect(() => {
    if (!selectedCourseId || !classId) return;
    setReport(null);  // clear stale report immediately on filter change
    let cancelled = false;
    async function loadCached() {
      try {
        const examParam = selectedExamId ? `&exam_id=${selectedExamId}` : '';
        const res = await get(`/analytics/class/${classId}/latest?course_id=${selectedCourseId}${examParam}`);
        if (!cancelled && res.code === 200 && res.data?.analytics_report) {
          setReport(res.data.analytics_report);
        }
      } catch { /* ignore */ }
    }
    loadCached();
    return () => { cancelled = true; };
  }, [selectedCourseId, classId, selectedExamId]);

  async function handleFetch() {
    if (loading || !classId || !selectedCourseId) return;
    setLoading(true);
    setError('');
    try {
      const examParam = selectedExamId ? `&exam_id=${selectedExamId}` : '';
      const res = await get(`/analytics/class/${classId}?course_id=${selectedCourseId}${examParam}`);
      if (res.code === 200 && res.data?.analytics_report) {
        setReport(res.data.analytics_report);
      } else {
        setError(res.message || '获取学情数据失败');
      }
    } catch (err) {
      setError(err.message || '请求失败');
    } finally {
      setLoading(false);
    }
  }

  /* Build display data from API report */
  const overviewStats = report
    ? [
        {
          label: '全班平均分', value: report.overall_avg_score?.toFixed(1) || '-',
          icon: BarChart3, trend: '', up: true,
          color: 'bg-blue-50 dark:bg-blue-900/20 text-blue-600 dark:text-blue-400',
          iconBg: 'bg-blue-100 dark:bg-blue-800',
        },
        {
          label: '及格率', value: report.pass_rate != null ? `${Math.round(report.pass_rate * 100)}%` : '-',
          icon: Target, trend: '', up: true,
          color: 'bg-green-50 dark:bg-green-900/20 text-green-600 dark:text-green-400',
          iconBg: 'bg-green-100 dark:bg-green-800',
        },
        {
          label: '最高分', value: report.overall_max_score?.toString() || '-',
          icon: Award, trend: '', up: true,
          color: 'bg-purple-50 dark:bg-purple-900/20 text-purple-600 dark:text-purple-400',
          iconBg: 'bg-purple-100 dark:bg-purple-800',
        },
        {
          label: '最低分', value: report.overall_min_score?.toString() || '-',
          icon: ArrowDown, trend: '', up: false,
          color: 'bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400',
          iconBg: 'bg-red-100 dark:bg-red-800',
        },
      ]
    : [];

  const behaviorItems = report?.behavior
    ? [
        { label: '课堂参与度', value: report.behavior.engagement_score || 0, color: 'bg-blue-500' },
        { label: '作业完成率', value: report.behavior.homework_completion || 0, color: 'bg-green-500' },
        { label: '讨论活跃度', value: report.behavior.discussion_activity || 0, color: 'bg-amber-500' },
        { label: '自主学习时长', value: report.behavior.self_study || 0, color: 'bg-purple-500' },
      ]
    : [];

  const knowledgeItems = report?.knowledge_scores
    ? report.knowledge_scores.map((k) => ({
        name: k.title || k.knowledge_point_name || '未知知识点',
        mastery: Math.round((k.avg_score_rate || 0) * 100),
      }))
    : [];

  const suggestionItems = report?.suggestions
    ? [
        ...(report.suggestions.content_suggestions || []).map((s) => ({
          icon: AlertTriangle,
          title: s,
          desc: '',
          borderColor: 'border-l-amber-400',
          iconColor: 'text-amber-500',
        })),
        ...(report.suggestions.method_suggestions || []).map((s) => ({
          icon: Info,
          title: s,
          desc: '',
          borderColor: 'border-l-blue-400',
          iconColor: 'text-blue-500',
        })),
        ...(report.suggestions.praise || []).map((s) => ({
          icon: CheckCircle2,
          title: s,
          desc: '',
          borderColor: 'border-l-emerald-400',
          iconColor: 'text-emerald-500',
        })),
      ]
    : [];

  const hasData = !!report;

  return (
    <div className="flex-1 overflow-y-auto bg-gray-50 dark:bg-gray-900 p-6">
      {/* Controls bar */}
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-4 mb-6 flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">课程</label>
          <select
            value={selectedCourseId}
            onChange={(e) => setSelectedCourseId(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-teal-400 focus:border-transparent outline-none w-48"
          >
            <option value="">选择课程</option>
            {courses.map((c) => (
              <option key={c.course_id} value={c.course_id}>{c.course_name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">班级</label>
          <select
            value={classId}
            onChange={(e) => setClassId(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-teal-400 focus:border-transparent outline-none w-48"
          >
            <option value="">选择班级</option>
            {classes.map((cls) => (
              <option key={cls.class_id} value={cls.class_id}>
                {cls.class_name} ({cls.student_count || 0}人)
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">试卷（可选）</label>
          <select
            value={selectedExamId}
            onChange={(e) => setSelectedExamId(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-teal-400 focus:border-transparent outline-none w-48"
          >
            <option value="">全部试卷</option>
            {exams.map((ex) => (
              <option key={ex.exam_id} value={ex.exam_id}>{ex.title}</option>
            ))}
          </select>
        </div>
        <button
          onClick={handleFetch}
          disabled={loading || !classId || !selectedCourseId}
          className="flex items-center gap-2 px-5 py-2 bg-teal-600 text-white rounded-lg text-sm font-medium hover:bg-teal-700 transition disabled:opacity-50"
        >
          {loading ? (
            <><Loader2 className="w-4 h-4 animate-spin" /> 分析中...</>
          ) : (
            <><RefreshCw className="w-4 h-4" /> 重新分析</>
          )}
        </button>
      </div>

      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg px-4 py-3 text-sm text-red-700 dark:text-red-300 mb-6">
          {error}
        </div>
      )}

      {!hasData ? (
        <div className="text-center py-20">
          <BarChart3 className="w-12 h-12 text-gray-300 dark:text-gray-600 mx-auto mb-3" />
          <p className="text-sm text-gray-400">选择课程和班级后将自动加载历史报告，或点击"重新分析"生成最新报告</p>
        </div>
      ) : (
        /* Three-column grid */
        <div className="grid gap-6" style={{ gridTemplateColumns: '340px 1fr 320px' }}>
          {/* -------- Left column -------- */}
          <div className="space-y-6">
            {/* Overview stats 2x2 */}
            <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
              <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                <BarChart3 className="w-4 h-4 text-teal-500" />
                成绩概览
              </h3>
              <div className="grid grid-cols-2 gap-3">
                {overviewStats.map((s) => (
                  <StatCard key={s.label} stat={s} />
                ))}
              </div>
            </div>

            {/* Teaching progress */}
            {report?.progress && (
              <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
                <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                  <Target className="w-4 h-4 text-teal-500" />
                  教学进度
                </h3>
                {report.progress.is_behind && (
                  <div className="mb-3 px-3 py-1.5 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg text-xs text-red-700 dark:text-red-300 flex items-center gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5" />
                    进度滞后
                  </div>
                )}
                <div className="space-y-3">
                  <div>
                    <div className="flex items-center justify-between mb-1.5">
                      <span className="text-sm text-gray-700 dark:text-gray-300">计划进度</span>
                      <span className="text-sm font-semibold text-blue-600 dark:text-blue-400">
                        {report.progress.planned_chapters ?? 0} 章
                      </span>
                    </div>
                    <div className="h-2.5 bg-gray-100 dark:bg-gray-700 rounded-full overflow-hidden">
                      <div
                        className="h-full rounded-full bg-blue-500 transition-all duration-700"
                        style={{ width: `${Math.min(100, (report.progress.planned_progress ?? 0) * 100)}%` }}
                      />
                    </div>
                  </div>
                  <div>
                    <div className="flex items-center justify-between mb-1.5">
                      <span className="text-sm text-gray-700 dark:text-gray-300">实际进度</span>
                      <span className={`text-sm font-semibold ${report.progress.is_behind ? 'text-red-600 dark:text-red-400' : 'text-emerald-600 dark:text-emerald-400'}`}>
                        {report.progress.completed_chapters ?? 0} 章
                      </span>
                    </div>
                    <div className="h-2.5 bg-gray-100 dark:bg-gray-700 rounded-full overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-700 ${report.progress.is_behind ? 'bg-red-500' : 'bg-emerald-500'}`}
                        style={{ width: `${Math.min(100, (report.progress.actual_progress ?? 0) * 100)}%` }}
                      />
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* Learning behavior bars */}
            {behaviorItems.length > 0 && (
              <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
                <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                  <BookOpen className="w-4 h-4 text-teal-500" />
                  学习行为
                </h3>
                <BehaviorBars items={behaviorItems} />
              </div>
            )}
          </div>

          {/* -------- Center column -------- */}
          <div className="space-y-6">
            {/* Knowledge mastery */}
            <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
              <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                <Target className="w-4 h-4 text-teal-500" />
                知识点掌握度
              </h3>
              <KnowledgeMastery items={knowledgeItems} />
            </div>

            {/* Weak points highlight */}
            {report?.weak_points?.length > 0 && (() => {
              const allAttention = report.weak_points.every(wp => !wp.is_weak);
              return (
              <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
                <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-500" />
                  {allAttention ? '需关注知识点' : '薄弱知识点'}
                </h3>
                <div className="space-y-2">
                  {report.weak_points.map((wp, i) => (
                    <div key={i} className="flex items-center gap-2 bg-amber-50 dark:bg-amber-900/20 rounded-lg p-3">
                      <AlertTriangle className="w-4 h-4 text-amber-500 shrink-0" />
                      <span className="text-sm text-gray-700 dark:text-gray-300 flex-1">{wp.title || wp.knowledge_point_name}</span>
                      <span className="text-sm font-medium text-amber-600 dark:text-amber-400">
                        {Math.round((wp.avg_score_rate || 0) * 100)}%
                      </span>
                    </div>
                  ))}
                </div>
              </div>
              );
            })()}
            {/* Per-lecture mastery */}
            {report?.lecture_mastery?.length > 0 && (
              <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
                <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                  <Target className="w-4 h-4 text-indigo-500" />
                  按讲次掌握度
                </h3>
                <div className="space-y-2">
                  {report.lecture_mastery.map((lm, i) => {
                    const pct = Math.round((lm.avg_score_rate || 0) * 100);
                    const color = pct >= 80 ? 'bg-emerald-500' : pct >= 60 ? 'bg-amber-500' : 'bg-red-500';
                    const textColor = pct >= 80 ? 'text-emerald-600 dark:text-emerald-400' : pct >= 60 ? 'text-amber-600 dark:text-amber-400' : 'text-red-600 dark:text-red-400';
                    return (
                      <div key={lm.outline_id || i} className="rounded-lg p-3 bg-gray-50 dark:bg-gray-900/40">
                        <div className="flex justify-between items-center mb-1">
                          <span className="text-sm text-gray-700 dark:text-gray-300">第{lm.lecture_number}讲 {lm.lecture_title}</span>
                          <span className={`text-sm font-bold ${textColor}`}>{pct}%</span>
                        </div>
                        <div className="h-2 bg-gray-200 dark:bg-gray-700 rounded-full overflow-hidden">
                          <div className={`h-full rounded-full ${color} transition-all duration-700`} style={{ width: `${pct}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* -------- Right column -------- */}
          <div className="space-y-6">
            {/* Learning suggestions */}
            <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
              <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-teal-500" />
                学习建议
              </h3>
              <SuggestionCards items={suggestionItems} />
            </div>

            {/* Student count summary */}
            {report?.student_count != null && (
              <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-5">
                <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 mb-4 flex items-center gap-2">
                  <BarChart3 className="w-4 h-4 text-teal-500" />
                  分析概要
                </h3>
                <div className="space-y-2 text-sm text-gray-600 dark:text-gray-400">
                  <p>参与学生数: <span className="font-medium text-gray-800 dark:text-gray-200">{report.student_count}</span></p>
                  <p>已批试卷数: <span className="font-medium text-gray-800 dark:text-gray-200">{report.exam_count || '-'}</span></p>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
