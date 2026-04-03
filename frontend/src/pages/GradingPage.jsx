import { useState, useEffect, useRef } from 'react';
import {
  ClipboardCheck,
  Loader2,
  FileQuestion,
  CheckCircle,
  XCircle,
  AlertTriangle,
  ListChecks,
  Users,
  Play,
  Edit3,
  Save,
  ChevronDown,
  Upload,
  Download,
} from 'lucide-react';
import { listExams } from '../api/examService';
import {
  getAnswers,
  getAnswerDetail,
  gradeSingleAnswer,
  adjustScore,
  startBatchGrade,
  getBatchProgress,
} from '../api/gradingService';
import { importAnswers, getTemplateUrl } from '../api/importService';

const STATUS_MAP = {
  pending: { label: '待批', color: 'text-gray-400', icon: FileQuestion },
  graded: { label: '已批', color: 'text-emerald-500', icon: CheckCircle },
  adjusted: { label: '已修正', color: 'text-indigo-500', icon: Edit3 },
};

export default function GradingPage() {
  /* --- Left panel state --- */
  const [exams, setExams] = useState([]);
  const [selectedExamId, setSelectedExamId] = useState('');
  const [answers, setAnswers] = useState([]);
  const [selectedAnswerId, setSelectedAnswerId] = useState('');
  const [examsLoading, setExamsLoading] = useState(false);
  const [answersLoading, setAnswersLoading] = useState(false);

  /* --- Center panel state --- */
  const [answerDetail, setAnswerDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  /* --- Right panel state --- */
  const [grading, setGrading] = useState(false);
  const [gradingResult, setGradingResult] = useState(null);
  const [adjustments, setAdjustments] = useState({});
  const [adjustedTotal, setAdjustedTotal] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState('');

  /* --- Import answers state --- */
  const [importing, setImporting] = useState(false);
  const fileInputRef = useRef(null);

  /* --- Batch grading state --- */
  const [batchTaskId, setBatchTaskId] = useState(null);
  const [batchProgress, setBatchProgress] = useState(null);
  const batchTimerRef = useRef(null);

  const [error, setError] = useState('');
  const [toast, setToast] = useState('');

  /* --- Load exam list --- */
  useEffect(() => {
    async function load() {
      setExamsLoading(true);
      try {
        const data = await listExams();
        setExams(Array.isArray(data) ? data : []);
      } catch {
        setExams([]);
      } finally {
        setExamsLoading(false);
      }
    }
    load();
  }, []);

  /* --- Load answers when exam changes --- */
  useEffect(() => {
    if (!selectedExamId) {
      setAnswers([]);
      setSelectedAnswerId('');
      setAnswerDetail(null);
      setGradingResult(null);
      return;
    }
    async function load() {
      setAnswersLoading(true);
      setSelectedAnswerId('');
      setAnswerDetail(null);
      setGradingResult(null);
      try {
        const data = await getAnswers(selectedExamId);
        setAnswers(Array.isArray(data) ? data : []);
      } catch {
        setAnswers([]);
      } finally {
        setAnswersLoading(false);
      }
    }
    load();
  }, [selectedExamId]);

  /* --- Load answer detail --- */
  useEffect(() => {
    if (!selectedAnswerId) {
      setAnswerDetail(null);
      setGradingResult(null);
      setAdjustments({});
      setAdjustedTotal(null);
      setSaveMsg('');
      return;
    }
    async function load() {
      setDetailLoading(true);
      setGradingResult(null);
      setAdjustments({});
      setAdjustedTotal(null);
      setSaveMsg('');
      try {
        const data = await getAnswerDetail(selectedAnswerId);
        setAnswerDetail(data);
        if (data?.grading_detail) {
          try {
            const parsed = typeof data.grading_detail === 'string'
              ? JSON.parse(data.grading_detail)
              : data.grading_detail;
            setGradingResult(parsed);
          } catch { /* ignore */ }
        }
      } catch {
        setAnswerDetail(null);
      } finally {
        setDetailLoading(false);
      }
    }
    load();
  }, [selectedAnswerId]);

  /* --- Cleanup batch timer --- */
  useEffect(() => {
    return () => {
      if (batchTimerRef.current) clearInterval(batchTimerRef.current);
    };
  }, []);

  /* --- Handlers --- */

  async function handleImportFile(e) {
    const file = e.target.files?.[0];
    if (!file || !selectedExamId) return;
    setImporting(true);
    setError('');
    try {
      await importAnswers(selectedExamId, file);
      const data = await getAnswers(selectedExamId);
      setAnswers(Array.isArray(data) ? data : []);
    } catch (err) {
      setError('导入失败：' + (err.message || '未知错误'));
    } finally {
      setImporting(false);
      e.target.value = '';
    }
  }

  async function handleGradeSingle() {
    if (grading || !selectedAnswerId) return;
    setGrading(true);
    setError('');
    try {
      const data = await gradeSingleAnswer(selectedAnswerId);
      // API returns GradingResult dict directly (with results, total_score, etc.)
      if (data?.results) {
        setGradingResult(data);
      }
      // Refresh answer detail and list
      const updated = await getAnswerDetail(selectedAnswerId);
      setAnswerDetail(updated);
      // Fallback: parse from answerDetail if API response didn't have results
      if (!data?.results && updated?.grading_detail) {
        const parsed = typeof updated.grading_detail === 'string'
          ? JSON.parse(updated.grading_detail) : updated.grading_detail;
        setGradingResult(parsed);
      }
      const updatedList = await getAnswers(selectedExamId);
      setAnswers(Array.isArray(updatedList) ? updatedList : []);
      setToast('批改完成，学情数据已自动更新');
      setTimeout(() => setToast(''), 3000);
    } catch (err) {
      setError(err.message || 'AI 批改失败');
    } finally {
      setGrading(false);
    }
  }

  function handleAdjustmentChange(questionId, field, value) {
    setAdjustments((prev) => ({
      ...prev,
      [questionId]: { ...(prev[questionId] || {}), [field]: value },
    }));
  }

  async function handleSaveAdjustments() {
    if (saving || !selectedAnswerId) return;
    setSaving(true);
    setSaveMsg('');
    try {
      // Auto-compute total: use adjusted score if present, otherwise original score
      let computedTotal = adjustedTotal;
      if (computedTotal == null && gradingResult?.results) {
        computedTotal = gradingResult.results.reduce((sum, item) => {
          const qid = item.question_id;
          const adj = adjustments[qid];
          const score = (adj?.score != null && adj.score !== '')
            ? Number(adj.score)
            : (item.score ?? item.score_given ?? 0);
          return sum + score;
        }, 0);
      }
      await adjustScore(selectedAnswerId, adjustments, computedTotal);
      setSaveMsg('修正已保存');
      setAdjustments({});
      setAdjustedTotal(null);
      setToast('分数修正已保存');
      setTimeout(() => setToast(''), 3000);
      // Refresh and sync gradingResult
      const updated = await getAnswerDetail(selectedAnswerId);
      setAnswerDetail(updated);
      if (updated?.grading_detail) {
        const parsed = typeof updated.grading_detail === 'string'
          ? JSON.parse(updated.grading_detail) : updated.grading_detail;
        setGradingResult(parsed);
      }
      const updatedList = await getAnswers(selectedExamId);
      setAnswers(Array.isArray(updatedList) ? updatedList : []);
    } catch (err) {
      setSaveMsg(err.message || '保存失败');
    } finally {
      setSaving(false);
    }
  }

  async function handleBatchGrade() {
    if (!selectedExamId || batchTaskId) return;
    setError('');
    try {
      const data = await startBatchGrade(selectedExamId);
      const taskId = data?.task_id;
      if (!taskId) { setError('启动批量批改失败'); return; }
      setBatchTaskId(taskId);
      setBatchProgress({ total: 0, graded: 0, status: 'running' });

      batchTimerRef.current = setInterval(async () => {
        try {
          const prog = await getBatchProgress(taskId);
          setBatchProgress(prog);
          if (prog?.status === 'completed' || prog?.status === 'done' || prog?.status === 'error') {
            clearInterval(batchTimerRef.current);
            batchTimerRef.current = null;
            setBatchTaskId(null);
            // Refresh answers list
            const updatedList = await getAnswers(selectedExamId);
            setAnswers(Array.isArray(updatedList) ? updatedList : []);
            if (prog?.status === 'completed' || prog?.status === 'done') {
              setToast('批量批改完成，学情数据已自动更新');
              setTimeout(() => setToast(''), 3000);
            }
          }
        } catch { /* ignore */ }
      }, 2000);
    } catch (err) {
      setError(err.message || '启动批量批改失败');
    }
  }

  const pendingCount = answers.filter((a) => a.status === 'pending').length;
  const gradedCount = answers.filter((a) => a.status !== 'pending').length;

  return (
    <div className="flex-1 flex h-full overflow-hidden">
      {/* ========== Left Panel: Exam + Student List ========== */}
      <div className="w-72 shrink-0 border-r border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 flex flex-col">
        {/* Exam selector */}
        <div className="p-4 border-b border-gray-200 dark:border-gray-700 space-y-3">
          <div className="flex items-center gap-2">
            <ClipboardCheck className="w-4 h-4 text-violet-600" />
            <h3 className="font-semibold text-gray-800 dark:text-gray-100 text-sm">选择试卷</h3>
          </div>
          <div className="relative">
            <select
              value={selectedExamId}
              onChange={(e) => setSelectedExamId(e.target.value)}
              disabled={examsLoading}
              className="w-full appearance-none px-3 py-2 pr-8 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-violet-400 outline-none disabled:opacity-50"
            >
              <option value="">{examsLoading ? '加载中...' : '-- 请选择试卷 --'}</option>
              {exams.map((exam) => (
                <option key={exam.exam_id} value={exam.exam_id}>
                  {exam.title || `试卷 ${exam.exam_id}`}{exam.lecture_title ? ` (${exam.lecture_title})` : exam.chapter ? ` (${exam.chapter})` : ''}
                </option>
              ))}
            </select>
            <ChevronDown className="w-4 h-4 text-gray-400 absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          </div>

          {/* Batch grade button */}
          {selectedExamId && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs text-gray-500 dark:text-gray-400">
                <span>{answers.length} 份答卷</span>
                <span>{pendingCount} 待批 / {gradedCount} 已批</span>
              </div>
              <button
                onClick={handleBatchGrade}
                disabled={!!batchTaskId || pendingCount === 0}
                className="w-full flex items-center justify-center gap-2 py-2 bg-violet-600 text-white rounded-lg text-sm font-medium hover:bg-violet-700 transition disabled:opacity-50"
              >
                {batchTaskId ? (
                  <><Loader2 className="w-4 h-4 animate-spin" /> 批量批改中...</>
                ) : (
                  <><Play className="w-4 h-4" /> 一键全批</>
                )}
              </button>
              {batchProgress && batchTaskId && (
                <div className="space-y-1">
                  <div className="h-1.5 bg-gray-200 dark:bg-gray-600 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-violet-500 rounded-full transition-all"
                      style={{ width: `${batchProgress.total ? ((batchProgress.completed ?? batchProgress.graded ?? 0) / batchProgress.total * 100) : 0}%` }}
                    />
                  </div>
                  <p className="text-xs text-gray-400 text-center">
                    {batchProgress.completed ?? batchProgress.graded ?? 0}/{batchProgress.total}
                  </p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Import answers */}
        {selectedExamId && (
          <div className="px-4 pb-3 border-b border-gray-200 dark:border-gray-700 flex items-center gap-2">
            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={importing}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 text-white rounded-lg text-xs font-medium hover:bg-indigo-700 transition disabled:opacity-50"
            >
              {importing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
              导入答卷
            </button>
            <a
              href={getTemplateUrl('answers')}
              download
              className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg text-xs font-medium hover:bg-gray-50 dark:hover:bg-gray-700 transition"
            >
              <Download className="w-3.5 h-3.5" />
              下载模板
            </a>
            <input
              ref={fileInputRef}
              type="file"
              accept=".xlsx,.xls"
              hidden
              onChange={handleImportFile}
            />
          </div>
        )}

        {/* Student / Answer list */}
        <div className="flex-1 overflow-y-auto">
          {answersLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 className="w-5 h-5 animate-spin text-violet-500" />
            </div>
          ) : answers.length === 0 ? (
            <p className="text-sm text-gray-400 text-center py-8">
              {selectedExamId ? '暂无答卷' : '请先选择试卷'}
            </p>
          ) : (
            answers.map((ans) => {
              const isActive = selectedAnswerId === ans.answer_id;
              const statusInfo = STATUS_MAP[ans.status] || STATUS_MAP.pending;
              const StatusIcon = statusInfo.icon;
              return (
                <button
                  key={ans.answer_id}
                  onClick={() => setSelectedAnswerId(ans.answer_id)}
                  className={`w-full flex items-center gap-3 px-4 py-3 text-left border-b border-gray-100 dark:border-gray-700/50 transition ${
                    isActive
                      ? 'bg-violet-50 dark:bg-violet-900/20 border-l-2 border-l-violet-500'
                      : 'hover:bg-gray-50 dark:hover:bg-gray-700/50'
                  }`}
                >
                  <StatusIcon className={`w-4 h-4 shrink-0 ${statusInfo.color}`} />
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">
                      {ans.student_name || `学生 ${ans.student_id}`}
                    </p>
                    <div className="flex items-center gap-2 mt-0.5">
                      <span className="text-xs text-gray-400">{statusInfo.label}</span>
                      {ans.total_score != null && (
                        <span className="text-xs font-medium text-gray-600 dark:text-gray-300">
                          {ans.total_score} 分
                        </span>
                      )}
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </div>

      {/* ========== Center Panel: Answer Detail ========== */}
      <div className="flex-1 min-w-0 flex flex-col overflow-hidden bg-gray-50 dark:bg-gray-900">
        {detailLoading ? (
          <div className="flex-1 flex items-center justify-center">
            <Loader2 className="w-6 h-6 animate-spin text-violet-500" />
          </div>
        ) : !answerDetail ? (
          <div className="flex-1 flex items-center justify-center">
            <div className="text-center space-y-2">
              <FileQuestion className="w-12 h-12 text-gray-300 dark:text-gray-600 mx-auto" />
              <p className="text-sm text-gray-400">
                {selectedExamId ? '选择左侧学生查看答卷' : '请先选择试卷'}
              </p>
            </div>
          </div>
        ) : (
          <>
            {/* Header */}
            <div className="px-5 py-3 border-b border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shrink-0 flex items-center justify-between">
              <div>
                <h2 className="font-semibold text-gray-800 dark:text-gray-100 text-sm">
                  {answerDetail.student_name || '学生答卷'}
                </h2>
                <p className="text-xs text-gray-400 mt-0.5">
                  状态: {STATUS_MAP[answerDetail.status]?.label || answerDetail.status}
                  {answerDetail.total_score != null && ` · 得分: ${answerDetail.total_score}`}
                </p>
              </div>
              <button
                onClick={handleGradeSingle}
                disabled={grading}
                className="flex items-center gap-2 px-4 py-2 bg-violet-600 text-white rounded-lg text-sm font-medium hover:bg-violet-700 transition disabled:opacity-50"
              >
                {grading ? (
                  <><Loader2 className="w-4 h-4 animate-spin" /> 批改中...</>
                ) : (
                  <><ClipboardCheck className="w-4 h-4" /> AI 批改</>
                )}
              </button>
            </div>

            {/* Answer content */}
            <div className="flex-1 overflow-y-auto px-5 py-4 space-y-3">
              {answerDetail.answers ? (() => {
                let parsed;
                try {
                  parsed = typeof answerDetail.answers === 'string'
                    ? JSON.parse(answerDetail.answers)
                    : answerDetail.answers;
                } catch {
                  parsed = null;
                }
                if (!parsed) {
                  return (
                    <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4">
                      <pre className="text-sm text-gray-600 dark:text-gray-300 whitespace-pre-wrap">
                        {answerDetail.answers}
                      </pre>
                    </div>
                  );
                }
                const items = Array.isArray(parsed) ? parsed : Object.entries(parsed).map(([k, v]) => ({ question_id: k, answer: v }));
                return items.map((item, i) => (
                  <div key={item.question_id || i} className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4 space-y-2">
                    <div className="flex items-center gap-2">
                      <span className="w-6 h-6 bg-violet-100 dark:bg-violet-900/30 text-violet-700 dark:text-violet-300 rounded-full flex items-center justify-center text-xs font-medium">
                        {i + 1}
                      </span>
                      <span className="text-xs text-gray-400">{item.question_id}</span>
                    </div>
                    <p className="text-sm text-gray-700 dark:text-gray-300 pl-8">
                      {item.answer || item.student_answer || '（未作答）'}
                    </p>
                  </div>
                ));
              })() : (
                <p className="text-sm text-gray-400 text-center py-8">无答题内容</p>
              )}
            </div>
          </>
        )}
      </div>

      {/* ========== Right Panel: Grading Result ========== */}
      <div className="w-80 shrink-0 border-l border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 flex flex-col overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 dark:border-gray-700">
          <h3 className="font-semibold text-gray-800 dark:text-gray-100 text-sm flex items-center gap-2">
            <ListChecks className="w-4 h-4 text-violet-600" />
            批改结果
          </h3>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {error && (
            <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2 text-xs text-red-700 dark:text-red-300">
              {error}
            </div>
          )}

          {!gradingResult ? (
            <p className="text-sm text-gray-400 text-center py-8">
              {answerDetail ? '点击"AI 批改"开始' : '选择答卷后批改'}
            </p>
          ) : (
            <>
              {/* Summary */}
              <div className="grid grid-cols-3 gap-2">
                <div className="text-center p-2 bg-violet-50 dark:bg-violet-900/20 rounded-lg">
                  <div className="text-lg font-bold text-violet-600 dark:text-violet-400">
                    {gradingResult.total_score}
                    <span className="text-xs font-normal text-gray-400">/{gradingResult.max_total_score}</span>
                  </div>
                  <div className="text-[10px] text-gray-500">总分</div>
                </div>
                <div className="text-center p-2 bg-emerald-50 dark:bg-emerald-900/20 rounded-lg">
                  <div className="text-lg font-bold text-emerald-600 dark:text-emerald-400">
                    {((gradingResult.accuracy_rate || 0) * 100).toFixed(0)}%
                  </div>
                  <div className="text-[10px] text-gray-500">正确率</div>
                </div>
                <div className="text-center p-2 bg-amber-50 dark:bg-amber-900/20 rounded-lg">
                  <div className="text-lg font-bold text-amber-600 dark:text-amber-400">
                    {gradingResult.needs_review_count || 0}
                  </div>
                  <div className="text-[10px] text-gray-500">需复核</div>
                </div>
              </div>

              {/* Per-question results */}
              <div className="space-y-2">
                {(gradingResult.results || []).map((item, i) => {
                  const isCorrect = item.is_correct;
                  const needsReview = item.needs_review;
                  return (
                    <div
                      key={item.question_id || i}
                      className={`border rounded-lg p-3 space-y-2 ${
                        needsReview
                          ? 'border-amber-300 bg-amber-50/50 dark:bg-amber-900/10 dark:border-amber-700'
                          : isCorrect
                          ? 'border-emerald-200 dark:border-emerald-800'
                          : 'border-red-200 dark:border-red-800'
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        {needsReview ? (
                          <AlertTriangle className="w-4 h-4 text-amber-500" />
                        ) : isCorrect ? (
                          <CheckCircle className="w-4 h-4 text-emerald-500" />
                        ) : (
                          <XCircle className="w-4 h-4 text-red-500" />
                        )}
                        <span className="text-sm font-medium text-gray-800 dark:text-gray-200 flex-1">
                          第 {i + 1} 题
                        </span>
                        <span className="text-sm font-semibold text-gray-700 dark:text-gray-300">
                          {item.score ?? item.score_given}/{item.max_score}
                        </span>
                        {item.grading_passes >= 2 && (
                          <span className="text-xs bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 px-1.5 py-0.5 rounded">经过复审</span>
                        )}
                      </div>
                      {(item.student_feedback || item.feedback) && (
                        <p className="text-xs text-gray-500 dark:text-gray-400 pl-6">{item.student_feedback || item.feedback}</p>
                      )}

                      {/* Teacher adjustment */}
                      <div className="pl-6 flex items-center gap-2">
                        <label className="text-xs text-gray-400">修正分:</label>
                        <input
                          type="number"
                          min={0}
                          max={item.max_score}
                          value={adjustments[item.question_id]?.score ?? ''}
                          onChange={(e) => handleAdjustmentChange(item.question_id, 'score', e.target.value)}
                          placeholder={String(item.score ?? item.score_given ?? '')}
                          className="w-14 px-1.5 py-1 border border-gray-300 dark:border-gray-600 rounded text-xs text-center bg-white dark:bg-gray-700 dark:text-gray-200 outline-none"
                        />
                        <input
                          type="text"
                          value={adjustments[item.question_id]?.comment ?? ''}
                          onChange={(e) => handleAdjustmentChange(item.question_id, 'comment', e.target.value)}
                          placeholder="评语"
                          className="flex-1 px-1.5 py-1 border border-gray-300 dark:border-gray-600 rounded text-xs bg-white dark:bg-gray-700 dark:text-gray-200 outline-none"
                        />
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Save adjustments */}
              {Object.keys(adjustments).length > 0 && (
                <div className="space-y-2 pt-2 border-t border-gray-200 dark:border-gray-700">
                  <div className="flex items-center gap-2">
                    <label className="text-xs text-gray-500">修正总分:</label>
                    <input
                      type="number"
                      value={adjustedTotal ?? ''}
                      onChange={(e) => setAdjustedTotal(e.target.value ? Number(e.target.value) : null)}
                      placeholder="自动计算"
                      className="w-20 px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-xs text-center bg-white dark:bg-gray-700 dark:text-gray-200 outline-none"
                    />
                  </div>
                  <button
                    onClick={handleSaveAdjustments}
                    disabled={saving}
                    className="w-full flex items-center justify-center gap-2 py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition disabled:opacity-50"
                  >
                    {saving ? (
                      <><Loader2 className="w-4 h-4 animate-spin" /> 保存中...</>
                    ) : (
                      <><Save className="w-4 h-4" /> 保存修正</>
                    )}
                  </button>
                  {saveMsg && <p className="text-xs text-center text-gray-500">{saveMsg}</p>}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Toast notification */}
      {toast && (
        <div className="fixed bottom-6 right-6 z-50 flex items-center gap-2 px-4 py-3 bg-emerald-600 text-white rounded-lg shadow-lg text-sm animate-in fade-in">
          <CheckCircle className="w-4 h-4 shrink-0" />
          {toast}
        </div>
      )}
    </div>
  );
}
