import { useState, useEffect, useMemo, useCallback } from 'react';
import {
  BookOpen,
  Plus,
  Search,
  Eye,
  Trash2,
  Loader2,
  CheckCircle,
  FileText,
  Database,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react';
import { useCourse } from '../context/CourseContext';
import {
  listExams,
  getExamDetail,
  deleteExam,
  gradeAnswers,
  updateExamQuestions,
  publishExam,
} from '../api/examService';
import { getClasses } from '../api/classService';
import ExamChatModal, { QuestionReviewPanel } from '../components/ExamChatModal';
import { fetchBankQuestions, fetchBankStats, deleteBankQuestion } from '../api/questionService';

/* ------------------------------------------------------------------ */
/*  ExamDetail                                                         */
/* ------------------------------------------------------------------ */

function ExamDetail({ exam, onExamUpdated }) {
  const [questions, setQuestions] = useState([]);
  const [publishing, setPublishing] = useState(false);
  const examId = exam?.exam_id || exam?.id || exam?._id;

  useEffect(() => {
    setQuestions(exam?.questions || []);
  }, [exam]);

  const handleUpdateQuestion = useCallback(async (qid, changes) => {
    const updated = questions.map((q) =>
      q.question_id === qid ? { ...q, ...changes } : q,
    );
    setQuestions(updated);
    await updateExamQuestions(examId, updated);
    if (onExamUpdated) onExamUpdated();
  }, [questions, examId, onExamUpdated]);

  const handleDeleteQuestion = useCallback(async (qid) => {
    const updated = questions.filter((q) => q.question_id !== qid);
    setQuestions(updated);
    await updateExamQuestions(examId, updated);
    if (onExamUpdated) onExamUpdated();
  }, [questions, examId, onExamUpdated]);

  if (!exam) {
    return (
      <div className="flex-1 flex items-center justify-center text-gray-400 dark:text-gray-500 text-sm">
        <div className="text-center space-y-2">
          <FileText className="w-10 h-10 mx-auto opacity-40" />
          <p>选择左侧测试查看详情</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
      {/* Header */}
      <div className="px-5 py-3 border-b border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shrink-0 flex items-center justify-between">
        <div>
          <h2 className="font-semibold text-gray-800 dark:text-gray-100 text-sm">
            测试详情
          </h2>
          <p className="text-xs text-gray-400 mt-0.5">
            {exam.title} &mdash; {questions.length} 题 / {exam.total_score ?? '?'} 分
          </p>
        </div>
        <div className="flex items-center gap-2">
          {exam.published ? (
            <span className="px-2.5 py-1 bg-emerald-100 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-300 text-xs font-medium rounded-full">
              已发布
            </span>
          ) : (
            <button
              onClick={async () => {
                setPublishing(true);
                try {
                  await publishExam(examId);
                  if (onExamUpdated) onExamUpdated();
                } catch { /* ignore */ }
                finally { setPublishing(false); }
              }}
              disabled={publishing}
              className="px-3 py-1.5 bg-emerald-600 text-white text-xs font-medium rounded-lg hover:bg-emerald-700 transition disabled:opacity-50"
            >
              {publishing ? '发布中...' : '发布试卷'}
            </button>
          )}
        </div>
      </div>

      {/* Questions list using QuestionReviewPanel */}
      <div className="flex-1 overflow-y-auto px-5 py-4">
        <QuestionReviewPanel
          questions={questions}
          onUpdateQuestion={handleUpdateQuestion}
          onDeleteQuestion={handleDeleteQuestion}
        />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Main ExamPage                                                      */
/* ------------------------------------------------------------------ */

export default function ExamPage() {
  const { courses, selectedCourseId, setSelectedCourseId } = useCourse();

  const [exams, setExams] = useState([]);
  const [selectedExamId, setSelectedExamId] = useState(null);
  const [selectedExam, setSelectedExam] = useState(null);
  const [showChatModal, setShowChatModal] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [loadingExams, setLoadingExams] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [gradingId, setGradingId] = useState(null);

  /* Class selector */
  const [classes, setClasses] = useState([]);
  const [selectedClassId, setSelectedClassId] = useState('');
  useEffect(() => {
    getClasses()
      .then((data) => setClasses(Array.isArray(data) ? data : []))
      .catch(() => setClasses([]));
  }, []);

  /* Question bank state */
  const [activeTab, setActiveTab] = useState('exams');
  const [bankQuestions, setBankQuestions] = useState([]);
  const [bankTotal, setBankTotal] = useState(0);
  const [bankPage, setBankPage] = useState(1);
  const [bankStats, setBankStats] = useState(null);
  const [bankFilters, setBankFilters] = useState({ question_type: '', difficulty: '' });
  const [selectedBankQuestion, setSelectedBankQuestion] = useState(null);
  const [loadingBank, setLoadingBank] = useState(false);

  /* Load exams list */
  async function fetchExams() {
    setLoadingExams(true);
    try {
      const data = await listExams(selectedCourseId || '');
      setExams(data || []);
    } catch {
      setExams([]);
    } finally {
      setLoadingExams(false);
    }
  }

  useEffect(() => {
    fetchExams();
  }, [selectedCourseId]);

  /* Load exam detail */
  useEffect(() => {
    if (!selectedExamId) {
      setSelectedExam(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    getExamDetail(selectedExamId)
      .then((data) => {
        if (!cancelled) setSelectedExam(data);
      })
      .catch(() => {
        if (!cancelled) setSelectedExam(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedExamId]);

  /* Filter exams by search */
  const filteredExams = useMemo(() => {
    if (!searchQuery.trim()) return exams;
    const q = searchQuery.trim().toLowerCase();
    return exams.filter(
      (e) =>
        (e.title || '').toLowerCase().includes(q) ||
        (e.topic || '').toLowerCase().includes(q),
    );
  }, [exams, searchQuery]);

  /* Delete exam */
  async function handleDelete(examId, e) {
    e.stopPropagation();
    if (!window.confirm('确定要删除该试卷吗？')) return;
    try {
      await deleteExam(examId);
      if (selectedExamId === examId) {
        setSelectedExamId(null);
        setSelectedExam(null);
      }
      fetchExams();
    } catch {
      // ignore
    }
  }

  /* Auto-grade */
  async function handleGrade(examId, e) {
    e.stopPropagation();
    setGradingId(examId);
    try {
      await gradeAnswers([], examId);
    } catch {
      // ignore
    } finally {
      setGradingId(null);
    }
  }

  /* Load bank questions */
  async function loadBank(page = 1) {
    if (!selectedCourseId) return;
    setLoadingBank(true);
    try {
      const data = await fetchBankQuestions({
        course_id: selectedCourseId,
        question_type: bankFilters.question_type || undefined,
        difficulty: bankFilters.difficulty || undefined,
        page,
        size: 20,
      });
      setBankQuestions(data?.items || data?.questions || []);
      setBankTotal(data?.total || 0);
      setBankPage(page);
    } catch {
      setBankQuestions([]);
    } finally {
      setLoadingBank(false);
    }
  }

  async function loadBankStats() {
    if (!selectedCourseId) return;
    try {
      const data = await fetchBankStats(selectedCourseId);
      setBankStats(data);
    } catch { /* ignore */ }
  }

  useEffect(() => {
    if (activeTab === 'bank' && selectedCourseId) {
      loadBank(1);
      loadBankStats();
    }
  }, [activeTab, selectedCourseId, bankFilters]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleDeleteBankQuestion(qid) {
    if (!window.confirm('确定删除该题目？')) return;
    try {
      await deleteBankQuestion(qid, selectedCourseId);
      setBankQuestions((prev) => prev.filter((q) => (q.question_id || q.id) !== qid));
      if ((selectedBankQuestion?.question_id || selectedBankQuestion?.id) === qid) {
        setSelectedBankQuestion(null);
      }
    } catch { /* ignore */ }
  }

  /* After exam created in modal */
  function handleExamCreated() {
    fetchExams();
  }

  return (
    <div className="flex-1 flex h-full overflow-hidden">
      {/* -------- Left column: Course list -------- */}
      <div className="w-56 shrink-0 border-r border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 flex flex-col">
        <div className="px-4 py-3 border-b border-gray-200 dark:border-gray-700">
          <h2 className="font-semibold text-gray-800 dark:text-gray-100 text-sm">
            我的课程
          </h2>
        </div>
        <div className="flex-1 overflow-y-auto py-1">
          {courses.map((c) => {
            const isActive = selectedCourseId === c.course_id;
            return (
              <button
                key={c.course_id}
                onClick={() => setSelectedCourseId(c.course_id)}
                className={`w-full flex items-center gap-2.5 px-4 py-2.5 text-sm text-left transition ${
                  isActive
                    ? 'bg-indigo-50 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300 font-medium'
                    : 'text-gray-600 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-700/50'
                }`}
              >
                <BookOpen
                  className={`w-4 h-4 shrink-0 ${
                    isActive
                      ? 'text-indigo-500'
                      : 'text-gray-400 dark:text-gray-500'
                  }`}
                />
                <span className="truncate">{c.course_name}</span>
              </button>
            );
          })}
          {courses.length === 0 && (
            <p className="text-xs text-gray-400 text-center py-6">
              暂无课程
            </p>
          )}
        </div>
        {/* Class selector */}
        <div className="px-4 py-2 border-t border-gray-200 dark:border-gray-700">
          <label className="block text-[10px] text-gray-400 mb-1">班级</label>
          <select
            value={selectedClassId}
            onChange={(e) => setSelectedClassId(e.target.value)}
            className="w-full px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded-lg text-xs bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
          >
            <option value="">全部班级</option>
            {classes.map((cls) => (
              <option key={cls.class_id} value={cls.class_id}>{cls.class_name}</option>
            ))}
          </select>
        </div>
      </div>

      {/* -------- Center column: Exam list / Bank -------- */}
      <div className="flex-1 max-w-sm border-r border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900 flex flex-col">
        {/* Header with tabs */}
        <div className="px-4 py-3 border-b border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
          <div className="flex items-center justify-between mb-2">
            <div className="flex gap-1">
              <button
                onClick={() => setActiveTab('exams')}
                className={`px-3 py-1.5 text-xs font-medium rounded-lg transition ${
                  activeTab === 'exams'
                    ? 'bg-indigo-100 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300'
                    : 'text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700'
                }`}
              >
                测试列表
              </button>
              <button
                onClick={() => setActiveTab('bank')}
                className={`px-3 py-1.5 text-xs font-medium rounded-lg transition flex items-center gap-1 ${
                  activeTab === 'bank'
                    ? 'bg-indigo-100 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300'
                    : 'text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700'
                }`}
              >
                <Database className="w-3 h-3" />
                题库
              </button>
            </div>
            {activeTab === 'exams' && (
              <button
                onClick={() => setShowChatModal(true)}
                disabled={!selectedCourseId}
                title={selectedCourseId ? '新建测试' : '请先选择课程'}
                className="flex items-center gap-1 px-3 py-1.5 bg-indigo-500 text-white rounded-lg text-xs font-medium hover:bg-indigo-600 transition disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Plus className="w-3.5 h-3.5" />
                新建测试
              </button>
            )}
          </div>
        </div>

        {activeTab === 'exams' ? (
          <>
            {/* Search */}
            <div className="px-4 py-2 bg-white dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700">
              <div className="relative">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="搜索测试..."
                  className="w-full pl-8 pr-3 py-1.5 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
                />
              </div>
            </div>

            {/* Exam items */}
            <div className="flex-1 overflow-y-auto">
              {loadingExams && (
                <div className="flex items-center justify-center py-8">
                  <Loader2 className="w-5 h-5 animate-spin text-indigo-500" />
                </div>
              )}

              {!loadingExams && filteredExams.length === 0 && (
                <p className="text-sm text-gray-400 text-center py-8">
                  {searchQuery ? '无匹配结果' : '暂无测试，点击「新建测试」开始'}
                </p>
              )}

              {!loadingExams &&
                filteredExams.map((exam) => {
                  const examId = exam.exam_id || exam.id || exam._id;
                  const isActive = selectedExamId === examId;
                  const qCount = exam.question_count ?? exam.questions?.length ?? 0;
                  const createdAt = exam.created_at
                    ? new Date(exam.created_at).toLocaleDateString('zh-CN')
                    : '';

                  return (
                    <div
                      key={examId}
                      onClick={() => setSelectedExamId(examId)}
                      className={`px-4 py-3 border-b border-gray-100 dark:border-gray-700/50 cursor-pointer transition ${
                        isActive
                          ? 'bg-indigo-50 dark:bg-indigo-900/20 border-l-2 border-l-indigo-500'
                          : 'hover:bg-white dark:hover:bg-gray-800'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <h4 className="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">
                            {exam.title || '未命名测试'}
                          </h4>
                          <div className="flex items-center gap-3 mt-1 text-xs text-gray-400">
                            <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${
                              exam.published
                                ? 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-300'
                                : 'bg-gray-100 dark:bg-gray-700 text-gray-500 dark:text-gray-400'
                            }`}>
                              {exam.published ? '已发布' : '草稿'}
                            </span>
                            <span>{qCount} 题</span>
                            {exam.total_score != null && (
                              <span>{exam.total_score} 分</span>
                            )}
                            {(exam.lecture_title || exam.chapter) && (
                              <span>{exam.lecture_title || exam.chapter}</span>
                            )}
                            {createdAt && <span>{createdAt}</span>}
                          </div>
                        </div>

                        {/* Action buttons */}
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              setSelectedExamId(examId);
                            }}
                            title="查看"
                            className="p-1.5 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 text-gray-400 hover:text-indigo-500 transition"
                          >
                            <Eye className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={(e) => handleGrade(examId, e)}
                            title="自动批改"
                            className="p-1.5 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 text-gray-400 hover:text-green-500 transition"
                          >
                            {gradingId === examId ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <CheckCircle className="w-3.5 h-3.5" />
                            )}
                          </button>
                          <button
                            onClick={(e) => handleDelete(examId, e)}
                            title="删除"
                            className="p-1.5 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 text-gray-400 hover:text-red-500 transition"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
            </div>
          </>
        ) : (
          <>
            {/* Bank stats */}
            {bankStats && (
              <div className="px-4 py-3 bg-white dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700">
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="bg-indigo-50 dark:bg-indigo-900/20 rounded-lg p-2">
                    <p className="text-lg font-bold text-indigo-600 dark:text-indigo-400">{bankStats.total || 0}</p>
                    <p className="text-[10px] text-gray-500">总题数</p>
                  </div>
                  <div className="bg-emerald-50 dark:bg-emerald-900/20 rounded-lg p-2">
                    <p className="text-lg font-bold text-emerald-600 dark:text-emerald-400">{bankStats.by_type?.choice || 0}</p>
                    <p className="text-[10px] text-gray-500">选择题</p>
                  </div>
                  <div className="bg-amber-50 dark:bg-amber-900/20 rounded-lg p-2">
                    <p className="text-lg font-bold text-amber-600 dark:text-amber-400">{bankStats.by_type?.short_answer || 0}</p>
                    <p className="text-[10px] text-gray-500">简答题</p>
                  </div>
                </div>
              </div>
            )}

            {/* Bank filters */}
            <div className="px-4 py-2 bg-white dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700 flex gap-2">
              <select
                value={bankFilters.question_type}
                onChange={(e) => setBankFilters((f) => ({ ...f, question_type: e.target.value }))}
                className="flex-1 px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded-lg text-xs bg-white dark:bg-gray-700 dark:text-gray-200"
              >
                <option value="">全部题型</option>
                <option value="single_choice">单选题</option>
                <option value="multiple_choice">多选题</option>
                <option value="true_false">判断题</option>
                <option value="short_answer">简答题</option>
                <option value="essay">论述题</option>
              </select>
              <select
                value={bankFilters.difficulty}
                onChange={(e) => setBankFilters((f) => ({ ...f, difficulty: e.target.value }))}
                className="flex-1 px-2 py-1.5 border border-gray-300 dark:border-gray-600 rounded-lg text-xs bg-white dark:bg-gray-700 dark:text-gray-200"
              >
                <option value="">全部难度</option>
                <option value="easy">简单</option>
                <option value="medium">中等</option>
                <option value="hard">困难</option>
              </select>
            </div>

            {/* Bank questions list */}
            <div className="flex-1 overflow-y-auto">
              {loadingBank && (
                <div className="flex items-center justify-center py-8">
                  <Loader2 className="w-5 h-5 animate-spin text-indigo-500" />
                </div>
              )}

              {!loadingBank && bankQuestions.length === 0 && (
                <p className="text-sm text-gray-400 text-center py-8">暂无题目</p>
              )}

              {!loadingBank && bankQuestions.map((q) => {
                const qid = q.question_id || q.id;
                const isActive = (selectedBankQuestion?.question_id || selectedBankQuestion?.id) === qid;
                return (
                  <div
                    key={qid}
                    onClick={() => setSelectedBankQuestion(q)}
                    className={`px-4 py-3 border-b border-gray-100 dark:border-gray-700/50 cursor-pointer transition ${
                      isActive
                        ? 'bg-indigo-50 dark:bg-indigo-900/20 border-l-2 border-l-indigo-500'
                        : 'hover:bg-white dark:hover:bg-gray-800'
                    }`}
                  >
                    <p className="text-sm text-gray-800 dark:text-gray-200 line-clamp-2">{q.stem || q.question_text || '无题干'}</p>
                    <div className="flex items-center gap-2 mt-1">
                      <span className="text-[10px] px-1.5 py-0.5 bg-gray-100 dark:bg-gray-700 text-gray-500 rounded">
                        {q.question_type || q.type || '未知'}
                      </span>
                      {q.difficulty && (
                        <span className={`text-[10px] px-1.5 py-0.5 rounded ${
                          q.difficulty === 'hard' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300'
                            : q.difficulty === 'medium' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300'
                            : 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300'
                        }`}>
                          {q.difficulty === 'easy' ? '简单' : q.difficulty === 'medium' ? '中等' : '困难'}
                        </span>
                      )}
                      <button
                        onClick={(e) => { e.stopPropagation(); handleDeleteBankQuestion(qid); }}
                        className="ml-auto p-1 text-gray-400 hover:text-red-500 transition"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Bank pagination */}
            {bankTotal > 20 && (
              <div className="px-4 py-2 border-t border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 flex items-center justify-between">
                <button
                  onClick={() => loadBank(bankPage - 1)}
                  disabled={bankPage <= 1}
                  className="p-1 text-gray-500 hover:text-indigo-600 disabled:opacity-30"
                >
                  <ChevronLeft className="w-4 h-4" />
                </button>
                <span className="text-xs text-gray-500">
                  {bankPage} / {Math.ceil(bankTotal / 20)}
                </span>
                <button
                  onClick={() => loadBank(bankPage + 1)}
                  disabled={bankPage >= Math.ceil(bankTotal / 20)}
                  className="p-1 text-gray-500 hover:text-indigo-600 disabled:opacity-30"
                >
                  <ChevronRight className="w-4 h-4" />
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {/* -------- Right column: Exam detail / Bank question detail -------- */}
      <div className="flex-1 flex flex-col bg-gray-50 dark:bg-gray-900 min-w-0 overflow-hidden">
        {activeTab === 'bank' && selectedBankQuestion ? (
          <div className="flex-1 overflow-y-auto p-5 space-y-4">
            <h2 className="font-semibold text-gray-800 dark:text-gray-100 text-sm">题目详情</h2>
            <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4 space-y-3">
              <p className="text-sm text-gray-800 dark:text-gray-200 leading-relaxed">
                {selectedBankQuestion.stem || selectedBankQuestion.question_text}
              </p>
              {selectedBankQuestion.options?.length > 0 && (
                <div className="space-y-1.5 pl-2">
                  {selectedBankQuestion.options.map((opt, i) => (
                    <p key={i} className="text-sm text-gray-600 dark:text-gray-400">
                      {String.fromCharCode(65 + i)}. {typeof opt === 'string' ? opt : opt.text || opt.content}
                    </p>
                  ))}
                </div>
              )}
              <div className="pt-3 border-t border-gray-100 dark:border-gray-700 space-y-2">
                <p className="text-sm"><span className="font-medium text-gray-700 dark:text-gray-300">答案：</span>
                  <span className="text-emerald-600 dark:text-emerald-400">{selectedBankQuestion.answer || selectedBankQuestion.correct_answer || '-'}</span>
                </p>
                {selectedBankQuestion.explanation && (
                  <p className="text-sm"><span className="font-medium text-gray-700 dark:text-gray-300">解析：</span>
                    <span className="text-gray-500 dark:text-gray-400">{selectedBankQuestion.explanation}</span>
                  </p>
                )}
              </div>
            </div>
          </div>
        ) : activeTab === 'bank' ? (
          <div className="flex-1 flex items-center justify-center text-gray-400 dark:text-gray-500 text-sm">
            <div className="text-center space-y-2">
              <Database className="w-10 h-10 mx-auto opacity-40" />
              <p>选择左侧题目查看详情</p>
            </div>
          </div>
        ) : loadingDetail ? (
          <div className="flex-1 flex items-center justify-center">
            <Loader2 className="w-6 h-6 animate-spin text-indigo-500" />
          </div>
        ) : (
          <ExamDetail exam={selectedExam} onExamUpdated={fetchExams} />
        )}
      </div>

      {/* -------- Chat Modal -------- */}
      <ExamChatModal
        visible={showChatModal}
        onClose={() => setShowChatModal(false)}
        courseId={selectedCourseId}
        classId={selectedClassId}
        onExamCreated={handleExamCreated}
      />
    </div>
  );
}
