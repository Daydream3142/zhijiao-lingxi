import { useState, useEffect, useRef, useMemo, useReducer } from 'react';
import {
  X,
  Loader2,
  Check,
  ChevronDown,
  ChevronRight,
  AlertTriangle,
  RefreshCw,
  Trash2,
  Edit3,
  Save,
  XCircle,
  CheckCircle2,
  ArrowLeft,
  ArrowRight,
  ToggleLeft,
  ToggleRight,
} from 'lucide-react';
import {
  fetchTemplates,
  createOutline,
  generateQuestionsSSE,
  updateQuestion,
  regenerateQuestion,
  deleteQuestion,
  confirmQuestions,
  fetchTopics,
} from '../api/questionService';

/* ------------------------------------------------------------------ */
/*  Constants (exported for ExamPage and others)                       */
/* ------------------------------------------------------------------ */

export const QUESTION_TYPES = [
  { key: 'choice', label: '选择题', defaultCount: 5, defaultScore: 5 },
  { key: 'fill', label: '填空题', defaultCount: 5, defaultScore: 5 },
  { key: 'true_false', label: '判断题', defaultCount: 5, defaultScore: 3 },
  { key: 'short_answer', label: '简答题', defaultCount: 2, defaultScore: 10 },
  { key: 'essay', label: '论述题', defaultCount: 1, defaultScore: 20 },
];

export const TYPE_LABEL_MAP = {
  choice: '选择题',
  fill: '填空题',
  true_false: '判断题',
  short_answer: '简答题',
  essay: '论述题',
};

export const TYPE_COLOR_MAP = {
  choice: 'bg-blue-100 text-blue-700',
  fill: 'bg-green-100 text-green-700',
  true_false: 'bg-yellow-100 text-yellow-700',
  short_answer: 'bg-purple-100 text-purple-700',
  essay: 'bg-rose-100 text-rose-700',
};

export function buildDefaultTemplate() {
  const tpl = {};
  QUESTION_TYPES.forEach((t) => {
    tpl[t.key] = { count: t.defaultCount, score: t.defaultScore };
  });
  return tpl;
}

/* ------------------------------------------------------------------ */
/*  ExamTemplateConfig (reused in Stage 1 custom mode)                 */
/* ------------------------------------------------------------------ */

export function ExamTemplateConfig({ template, setTemplate }) {
  const totalScore = useMemo(() => {
    return Object.values(template).reduce(
      (sum, v) => sum + (v.count || 0) * (v.score || 0),
      0,
    );
  }, [template]);

  const totalCount = useMemo(() => {
    return Object.values(template).reduce((sum, v) => sum + (v.count || 0), 0);
  }, [template]);

  function updateField(key, field, value) {
    const num = Math.max(0, parseInt(value, 10) || 0);
    setTemplate((prev) => ({
      ...prev,
      [key]: { ...prev[key], [field]: num },
    }));
  }

  return (
    <div className="space-y-3">
      <div className="space-y-2">
        {QUESTION_TYPES.map((t) => (
          <div
            key={t.key}
            className="flex items-center gap-3 text-sm text-gray-600 dark:text-gray-300"
          >
            <span className="w-16 shrink-0">{t.label}</span>
            <input
              type="number"
              min={0}
              max={50}
              value={template[t.key]?.count ?? 0}
              onChange={(e) => updateField(t.key, 'count', e.target.value)}
              className="w-16 px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-center text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
            />
            <span className="text-gray-400">题</span>
            <input
              type="number"
              min={0}
              max={100}
              value={template[t.key]?.score ?? 0}
              onChange={(e) => updateField(t.key, 'score', e.target.value)}
              className="w-16 px-2 py-1 border border-gray-300 dark:border-gray-600 rounded text-center text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
            />
            <span className="text-gray-400">分/题</span>
          </div>
        ))}
      </div>

      <div className="flex items-center justify-between text-sm pt-1 border-t border-gray-200 dark:border-gray-600">
        <span className="text-gray-500 dark:text-gray-400">
          共 <span className="font-medium text-gray-700 dark:text-gray-200">{totalCount}</span> 题
        </span>
        <span className="text-gray-500 dark:text-gray-400">
          总分：
          <span className="font-semibold text-indigo-600 dark:text-indigo-400">
            {totalScore}
          </span>{' '}
          分
        </span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Reducer                                                            */
/* ------------------------------------------------------------------ */

const DIFFICULTY_OPTIONS = ['easy', 'medium', 'hard'];
const DIFFICULTY_LABEL = { easy: '简单', medium: '中等', hard: '困难' };
const COGNITIVE_OPTIONS = ['remember', 'understand', 'apply', 'analyze', 'evaluate', 'create'];
const COGNITIVE_LABEL = {
  remember: '记忆', understand: '理解', apply: '应用',
  analyze: '分析', evaluate: '评价', create: '创造',
};

function initialState(initialTopic, teachingPlan) {
  return {
    stage: 1,
    // Stage 1
    presetTemplates: [],
    selectedTemplateId: '',
    customTemplate: buildDefaultTemplate(),
    topic: initialTopic || teachingPlan?.chapter || '',
    knowledgePoints: [],
    allTopics: [],
    useBank: true,
    // Stage 2
    outline: [],
    outlineMeta: null,
    // Stage 3
    generating: false,
    progress: { stage: '', message: '', completed: 0, total: 0 },
    streamedQuestions: [],
    // Stage 4
    draftId: '',
    questions: [],
    validationSummary: null,
    editingQuestionId: null,
    // General
    loading: false,
    error: null,
  };
}

function reducer(state, action) {
  switch (action.type) {
    case 'SET_FIELD':
      return { ...state, [action.field]: action.value };
    case 'SET_TEMPLATES':
      return { ...state, presetTemplates: action.payload };
    case 'SELECT_TEMPLATE': {
      const tpl = state.presetTemplates.find((t) => t.template_id === action.payload);
      if (tpl) {
        const custom = {};
        // Map template question_types to our format
        QUESTION_TYPES.forEach((qt) => {
          custom[qt.key] = {
            count: tpl.question_types?.[qt.key] || 0,
            score: qt.defaultScore,
          };
        });
        return { ...state, selectedTemplateId: action.payload, customTemplate: custom };
      }
      return { ...state, selectedTemplateId: action.payload };
    }
    case 'SET_ALL_TOPICS':
      return { ...state, allTopics: action.payload };
    case 'TOGGLE_KP': {
      const kpId = action.payload;
      const exists = state.knowledgePoints.find((k) => k.id === kpId);
      if (exists) {
        return { ...state, knowledgePoints: state.knowledgePoints.filter((k) => k.id !== kpId) };
      }
      const topic = state.allTopics.find((t) => t.topic_id === kpId);
      if (topic) {
        return {
          ...state,
          knowledgePoints: [...state.knowledgePoints, { id: topic.topic_id, name: topic.title }],
        };
      }
      return state;
    }
    case 'SET_OUTLINE':
      return {
        ...state,
        outline: action.payload.outline,
        outlineMeta: action.payload.meta,
        loading: false,
        error: null,
      };
    case 'UPDATE_OUTLINE_ITEM': {
      const newOutline = [...state.outline];
      newOutline[action.index] = { ...newOutline[action.index], ...action.changes };
      return { ...state, outline: newOutline };
    }
    case 'DELETE_OUTLINE_ITEM':
      return {
        ...state,
        outline: state.outline
          .filter((_, i) => i !== action.index)
          .map((item, i) => ({ ...item, index: i + 1 })),
      };
    case 'START_GENERATION':
      return {
        ...state,
        stage: 3,
        generating: true,
        progress: { stage: '', message: '准备生成...', completed: 0, total: 0 },
        streamedQuestions: [],
        error: null,
      };
    case 'GENERATION_PROGRESS':
      return { ...state, progress: action.payload };
    case 'QUESTION_READY':
      return { ...state, streamedQuestions: [...state.streamedQuestions, action.payload] };
    case 'GENERATION_COMPLETE':
      return {
        ...state,
        stage: 4,
        generating: false,
        draftId: action.payload.draft_id,
        questions: action.payload.questions,
        validationSummary: action.payload.validation_summary,
      };
    case 'GENERATION_ERROR':
      return {
        ...state,
        generating: false,
        error: action.payload.message || action.payload,
      };
    case 'UPDATE_QUESTION': {
      const qs = state.questions.map((q) =>
        q.question_id === action.questionId ? { ...q, ...action.changes } : q,
      );
      return { ...state, questions: qs };
    }
    case 'REPLACE_QUESTION': {
      const qs = state.questions.map((q) =>
        q.question_id === action.oldId ? action.newQuestion : q,
      );
      return { ...state, questions: qs };
    }
    case 'REMOVE_QUESTION':
      return { ...state, questions: state.questions.filter((q) => q.question_id !== action.questionId) };
    case 'SET_EDITING':
      return { ...state, editingQuestionId: action.questionId };
    case 'GO_STAGE':
      return { ...state, stage: action.stage, error: null };
    case 'SET_LOADING':
      return { ...state, loading: action.value };
    case 'SET_ERROR':
      return { ...state, error: action.value, loading: false };
    case 'RESET':
      return initialState(action.initialTopic, action.teachingPlan);
    default:
      return state;
  }
}

/* ------------------------------------------------------------------ */
/*  Stage Indicator                                                    */
/* ------------------------------------------------------------------ */

const STAGES = [
  { num: 1, label: '配置模板' },
  { num: 2, label: '预览大纲' },
  { num: 3, label: '生成题目' },
  { num: 4, label: '审核确认' },
];

function StageIndicator({ current }) {
  return (
    <div className="flex items-center justify-center gap-1 px-6 py-3 border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/50">
      {STAGES.map((s, i) => (
        <div key={s.num} className="flex items-center">
          <div className="flex items-center gap-1.5">
            <div
              className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-semibold transition-colors ${
                s.num < current
                  ? 'bg-green-500 text-white'
                  : s.num === current
                    ? 'bg-indigo-500 text-white'
                    : 'bg-gray-200 dark:bg-gray-600 text-gray-500 dark:text-gray-400'
              }`}
            >
              {s.num < current ? <Check className="w-3.5 h-3.5" /> : s.num}
            </div>
            <span
              className={`text-xs ${
                s.num === current
                  ? 'text-indigo-600 dark:text-indigo-400 font-medium'
                  : 'text-gray-400 dark:text-gray-500'
              }`}
            >
              {s.label}
            </span>
          </div>
          {i < STAGES.length - 1 && (
            <div className={`w-8 h-px mx-1 ${s.num < current ? 'bg-green-400' : 'bg-gray-300 dark:bg-gray-600'}`} />
          )}
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Stage 1: Template Config                                           */
/* ------------------------------------------------------------------ */

function Stage1({ state, dispatch, courseId, teachingPlan }) {
  const [loadingTemplates, setLoadingTemplates] = useState(false);
  const [loadingTopics, setLoadingTopics] = useState(false);
  const [expandedChapters, setExpandedChapters] = useState({});

  // Load templates on mount
  useEffect(() => {
    let cancelled = false;
    setLoadingTemplates(true);
    fetchTemplates()
      .then((data) => { if (!cancelled) dispatch({ type: 'SET_TEMPLATES', payload: data || [] }); })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoadingTemplates(false); });
    return () => { cancelled = true; };
  }, [dispatch]);

  // Load topics on mount
  useEffect(() => {
    if (!courseId) return;
    let cancelled = false;
    setLoadingTopics(true);
    fetchTopics(courseId)
      .then((data) => {
        if (cancelled) return;
        dispatch({ type: 'SET_ALL_TOPICS', payload: data || [] });
        // Auto-select topics matching teaching plan chapter
        if (teachingPlan?.chapter && data?.length) {
          data.forEach((t) => {
            if (t.chapter_title === teachingPlan.chapter) {
              dispatch({ type: 'TOGGLE_KP', payload: t.topic_id });
            }
          });
        }
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoadingTopics(false); });
    return () => { cancelled = true; };
  }, [courseId, dispatch, teachingPlan]);

  // Group topics by chapter
  const groupedTopics = useMemo(() => {
    const groups = {};
    (state.allTopics || []).forEach((t) => {
      const chapter = t.chapter_title || '未分类';
      if (!groups[chapter]) groups[chapter] = [];
      groups[chapter].push(t);
    });
    return groups;
  }, [state.allTopics]);

  const selectedKpIds = new Set(state.knowledgePoints.map((k) => k.id));

  const TEMPLATE_ICONS = { TPL_QUIZ: '📝', TPL_HOMEWORK: '📚', TPL_MIDTERM: '📋', TPL_FINAL: '🎓' };

  async function handleCreateOutline() {
    if (state.knowledgePoints.length === 0) {
      dispatch({ type: 'SET_ERROR', value: '请至少选择一个知识点' });
      return;
    }
    // Immediately transition to Stage 2 with loading state
    // Note: GO_STAGE already clears error; do NOT dispatch SET_ERROR here
    // because SET_ERROR unconditionally resets loading to false.
    dispatch({ type: 'GO_STAGE', stage: 2 });
    dispatch({ type: 'SET_LOADING', value: true });
    try {
      const body = {
        course_id: courseId,
        lecture_title: state.topic,
        knowledge_points: state.knowledgePoints,
        use_bank: state.useBank,
      };
      if (state.selectedTemplateId && state.selectedTemplateId !== 'custom') {
        body.template_id = state.selectedTemplateId;
      } else {
        // Custom: build question_types from template config
        const qt = {};
        Object.entries(state.customTemplate).forEach(([key, val]) => {
          if (val.count > 0) qt[key] = val.count;
        });
        body.question_types = qt;
      }
      const data = await createOutline(body);
      dispatch({
        type: 'SET_OUTLINE',
        payload: {
          outline: data.outline,
          meta: {
            bank_available: data.bank_available,
            need_generate: data.need_generate,
            cost_estimate: data.cost_estimate,
            template: data.template,
          },
        },
      });
    } catch (err) {
      dispatch({ type: 'SET_ERROR', value: err.message || '生成大纲失败' });
      dispatch({ type: 'GO_STAGE', stage: 1 });
    }
  }

  function toggleChapter(chapter) {
    setExpandedChapters((prev) => ({ ...prev, [chapter]: !prev[chapter] }));
  }

  function selectAllInChapter(chapter, topics) {
    const allSelected = topics.every((t) => selectedKpIds.has(t.topic_id));
    topics.forEach((t) => {
      const isSelected = selectedKpIds.has(t.topic_id);
      if (allSelected && isSelected) {
        dispatch({ type: 'TOGGLE_KP', payload: t.topic_id });
      } else if (!allSelected && !isSelected) {
        dispatch({ type: 'TOGGLE_KP', payload: t.topic_id });
      }
    });
  }

  return (
    <div className="flex-1 overflow-y-auto px-6 py-4 space-y-5">
      {/* Preset templates */}
      <div>
        <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">预设模板</h4>
        {loadingTemplates ? (
          <div className="flex items-center justify-center py-4">
            <Loader2 className="w-5 h-5 animate-spin text-indigo-500" />
          </div>
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            {state.presetTemplates.map((tpl) => (
              <button
                key={tpl.template_id}
                onClick={() => dispatch({ type: 'SELECT_TEMPLATE', payload: tpl.template_id })}
                className={`p-3 rounded-lg border text-left transition text-sm ${
                  state.selectedTemplateId === tpl.template_id
                    ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-900/30 ring-1 ring-indigo-500'
                    : 'border-gray-200 dark:border-gray-600 hover:border-gray-300 dark:hover:border-gray-500'
                }`}
              >
                <div className="text-lg mb-1">{TEMPLATE_ICONS[tpl.template_id] || '📄'}</div>
                <div className="font-medium text-gray-800 dark:text-gray-200">{tpl.name}</div>
                <div className="text-xs text-gray-400 mt-0.5">{tpl.description}</div>
                <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">
                  {Object.values(tpl.question_types || {}).reduce((a, b) => a + b, 0)} 题 / {tpl.total_score} 分
                </div>
              </button>
            ))}
            <button
              onClick={() => dispatch({ type: 'SELECT_TEMPLATE', payload: 'custom' })}
              className={`p-3 rounded-lg border text-left transition text-sm ${
                state.selectedTemplateId === 'custom'
                  ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-900/30 ring-1 ring-indigo-500'
                  : 'border-gray-200 dark:border-gray-600 hover:border-gray-300 dark:hover:border-gray-500'
              }`}
            >
              <div className="text-lg mb-1">⚙️</div>
              <div className="font-medium text-gray-800 dark:text-gray-200">自定义</div>
              <div className="text-xs text-gray-400 mt-0.5">手动配置题型和数量</div>
            </button>
          </div>
        )}
      </div>

      {/* Custom template config */}
      {state.selectedTemplateId === 'custom' && (
        <div className="p-3 bg-gray-50 dark:bg-gray-800/50 rounded-lg border border-gray-200 dark:border-gray-700">
          <ExamTemplateConfig
            template={state.customTemplate}
            setTemplate={(fn) => {
              const newTpl = typeof fn === 'function' ? fn(state.customTemplate) : fn;
              dispatch({ type: 'SET_FIELD', field: 'customTemplate', value: newTpl });
            }}
          />
        </div>
      )}

      {/* Topic input */}
      <div>
        <label className="block text-sm font-semibold text-gray-700 dark:text-gray-200 mb-1">
          主题 / 讲次标题
        </label>
        <input
          type="text"
          value={state.topic}
          onChange={(e) => dispatch({ type: 'SET_FIELD', field: 'topic', value: e.target.value })}
          placeholder="如：工程伦理、第三章团队协作"
          className="w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
        />
      </div>

      {/* Knowledge points selection */}
      <div>
        <div className="flex items-center justify-between mb-2">
          <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-200">
            知识点选择
            <span className="ml-2 text-xs font-normal text-gray-400">
              已选 {state.knowledgePoints.length} 个
            </span>
          </h4>
        </div>
        {loadingTopics ? (
          <div className="flex items-center justify-center py-4">
            <Loader2 className="w-5 h-5 animate-spin text-indigo-500" />
          </div>
        ) : Object.keys(groupedTopics).length === 0 ? (
          <p className="text-xs text-gray-400 py-3">暂无知识点数据，请先构建知识图谱</p>
        ) : (
          <div className="space-y-1 max-h-52 overflow-y-auto border border-gray-200 dark:border-gray-700 rounded-lg p-2">
            {Object.entries(groupedTopics).map(([chapter, topics]) => {
              const expanded = expandedChapters[chapter] !== false; // default expanded
              const allSelected = topics.every((t) => selectedKpIds.has(t.topic_id));
              const someSelected = topics.some((t) => selectedKpIds.has(t.topic_id));
              return (
                <div key={chapter}>
                  <div className="flex items-center gap-1.5 py-1">
                    <button
                      onClick={() => toggleChapter(chapter)}
                      className="text-gray-400 hover:text-gray-600"
                    >
                      {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                    </button>
                    <button
                      onClick={() => selectAllInChapter(chapter, topics)}
                      className={`w-3.5 h-3.5 rounded border flex items-center justify-center ${
                        allSelected
                          ? 'bg-indigo-500 border-indigo-500'
                          : someSelected
                            ? 'border-indigo-400 bg-indigo-100'
                            : 'border-gray-300 dark:border-gray-500'
                      }`}
                    >
                      {allSelected && <Check className="w-2.5 h-2.5 text-white" />}
                      {someSelected && !allSelected && <div className="w-1.5 h-1.5 bg-indigo-500 rounded-sm" />}
                    </button>
                    <span className="text-xs font-medium text-gray-700 dark:text-gray-300">{chapter}</span>
                    <span className="text-xs text-gray-400">({topics.length})</span>
                  </div>
                  {expanded && (
                    <div className="ml-7 flex flex-wrap gap-1.5 pb-1">
                      {topics.map((t) => {
                        const selected = selectedKpIds.has(t.topic_id);
                        return (
                          <button
                            key={t.topic_id}
                            onClick={() => dispatch({ type: 'TOGGLE_KP', payload: t.topic_id })}
                            className={`px-2 py-0.5 rounded-full text-xs transition ${
                              selected
                                ? 'bg-indigo-100 dark:bg-indigo-900/40 text-indigo-700 dark:text-indigo-300 ring-1 ring-indigo-400'
                                : 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400 hover:bg-gray-200 dark:hover:bg-gray-600'
                            }`}
                          >
                            {t.title}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Use bank toggle */}
      <div className="flex items-center gap-2">
        <button
          onClick={() => dispatch({ type: 'SET_FIELD', field: 'useBank', value: !state.useBank })}
          className="text-gray-500"
        >
          {state.useBank ? (
            <ToggleRight className="w-8 h-8 text-indigo-500" />
          ) : (
            <ToggleLeft className="w-8 h-8 text-gray-400" />
          )}
        </button>
        <span className="text-sm text-gray-600 dark:text-gray-300">优先复用题库已有题目</span>
      </div>

      {/* Error */}
      {state.error && (
        <div className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg text-sm text-red-700 dark:text-red-300">
          {state.error}
        </div>
      )}

      {/* Action */}
      <div className="flex justify-end pt-2">
        <button
          onClick={handleCreateOutline}
          disabled={state.loading || state.knowledgePoints.length === 0 || !state.selectedTemplateId}
          className="px-5 py-2 bg-indigo-500 text-white rounded-lg text-sm font-medium hover:bg-indigo-600 transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
        >
          {state.loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowRight className="w-4 h-4" />}
          生成大纲
        </button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Stage 2: Outline Preview                                           */
/* ------------------------------------------------------------------ */

function Stage2({ state, dispatch, courseId, abortControllerRef }) {
  // Loading state: outline not yet received
  if (state.loading && state.outline.length === 0) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center py-16 gap-4">
        <Loader2 className="w-8 h-8 animate-spin text-indigo-500" />
        <p className="text-sm text-gray-500 dark:text-gray-400">正在生成出题大纲...</p>
        <p className="text-xs text-gray-400">正在分析知识点并规划题目分布</p>
      </div>
    );
  }

  const totalScore = state.outline.reduce((s, item) => s + (item.score || 0), 0);
  const totalCount = state.outline.length;

  function handleChange(index, field, value) {
    dispatch({ type: 'UPDATE_OUTLINE_ITEM', index, changes: { [field]: value } });
  }

  function handleDelete(index) {
    dispatch({ type: 'DELETE_OUTLINE_ITEM', index });
  }

  async function handleStartGeneration() {
    const controller = new AbortController();
    if (abortControllerRef) abortControllerRef.current = controller;
    dispatch({ type: 'START_GENERATION' });
    try {
      const stream = generateQuestionsSSE(
        { course_id: courseId, outline: state.outline, use_bank: state.useBank },
        { signal: controller.signal },
      );
      for await (const { event, data } of stream) {
        if (controller.signal.aborted) break;
        switch (event) {
          case 'progress':
            dispatch({ type: 'GENERATION_PROGRESS', payload: data });
            break;
          case 'question_ready':
            dispatch({ type: 'QUESTION_READY', payload: data });
            break;
          case 'complete':
            dispatch({ type: 'GENERATION_COMPLETE', payload: data });
            break;
          case 'error':
            dispatch({ type: 'GENERATION_ERROR', payload: data });
            break;
        }
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        dispatch({ type: 'GENERATION_ERROR', payload: { message: err.message } });
      }
    }
  }

  return (
    <div className="flex-1 flex flex-col min-h-0">
      <div className="flex-1 overflow-y-auto px-6 py-4">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-gray-500 dark:text-gray-400 border-b border-gray-200 dark:border-gray-700">
                <th className="pb-2 w-10">#</th>
                <th className="pb-2 w-24">题型</th>
                <th className="pb-2">知识点</th>
                <th className="pb-2 w-20">难度</th>
                <th className="pb-2 w-20">认知层次</th>
                <th className="pb-2">出题方向</th>
                <th className="pb-2 w-16">分值</th>
                <th className="pb-2 w-12"></th>
              </tr>
            </thead>
            <tbody>
              {state.outline.map((item, i) => (
                <tr key={i} className="border-b border-gray-100 dark:border-gray-700/50">
                  <td className="py-2 text-gray-400">{item.index || i + 1}</td>
                  <td className="py-2">
                    <select
                      value={item.question_type}
                      onChange={(e) => handleChange(i, 'question_type', e.target.value)}
                      className="w-full px-1 py-0.5 text-xs border border-gray-200 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200"
                    >
                      {QUESTION_TYPES.map((qt) => (
                        <option key={qt.key} value={qt.key}>{qt.label}</option>
                      ))}
                    </select>
                  </td>
                  <td className="py-2 text-xs text-gray-600 dark:text-gray-400 truncate max-w-[120px]">
                    {item.knowledge_point_name || '-'}
                  </td>
                  <td className="py-2">
                    <select
                      value={item.difficulty}
                      onChange={(e) => handleChange(i, 'difficulty', e.target.value)}
                      className="w-full px-1 py-0.5 text-xs border border-gray-200 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200"
                    >
                      {DIFFICULTY_OPTIONS.map((d) => (
                        <option key={d} value={d}>{DIFFICULTY_LABEL[d]}</option>
                      ))}
                    </select>
                  </td>
                  <td className="py-2">
                    <select
                      value={item.cognitive_level}
                      onChange={(e) => handleChange(i, 'cognitive_level', e.target.value)}
                      className="w-full px-1 py-0.5 text-xs border border-gray-200 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200"
                    >
                      {COGNITIVE_OPTIONS.map((c) => (
                        <option key={c} value={c}>{COGNITIVE_LABEL[c]}</option>
                      ))}
                    </select>
                  </td>
                  <td className="py-2">
                    <input
                      value={item.description_hint || ''}
                      onChange={(e) => handleChange(i, 'description_hint', e.target.value)}
                      className="w-full px-1 py-0.5 text-xs border border-gray-200 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200"
                    />
                  </td>
                  <td className="py-2">
                    <input
                      type="number"
                      min={1}
                      value={item.score || 0}
                      onChange={(e) => handleChange(i, 'score', parseInt(e.target.value, 10) || 0)}
                      className="w-14 px-1 py-0.5 text-xs border border-gray-200 dark:border-gray-600 rounded text-center bg-white dark:bg-gray-700 dark:text-gray-200"
                    />
                  </td>
                  <td className="py-2">
                    <button
                      onClick={() => handleDelete(i)}
                      className="p-1 text-gray-400 hover:text-red-500 transition"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {state.outline.length === 0 && (
          <p className="text-sm text-gray-400 text-center py-8">大纲为空</p>
        )}
      </div>

      {/* Summary bar */}
      <div className="px-6 py-3 border-t border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/50 text-xs text-gray-500 dark:text-gray-400 flex flex-wrap items-center gap-4">
        <span>共 <strong className="text-gray-700 dark:text-gray-200">{totalCount}</strong> 题</span>
        <span>总分 <strong className="text-gray-700 dark:text-gray-200">{totalScore}</strong> 分</span>
        {state.outlineMeta && (
          <>
            <span>题库可复用 <strong className="text-green-600">{state.outlineMeta.bank_available}</strong> 题</span>
            <span>需新生成 <strong className="text-orange-600">{state.outlineMeta.need_generate}</strong> 题</span>
            {state.outlineMeta.cost_estimate?.estimated_seconds && (
              <span>预计 ~{state.outlineMeta.cost_estimate.estimated_seconds}s</span>
            )}
          </>
        )}
      </div>

      {/* Error */}
      {state.error && (
        <div className="px-6 py-2">
          <div className="p-2 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded text-sm text-red-700 dark:text-red-300">
            {state.error}
          </div>
        </div>
      )}

      {/* Actions */}
      <div className="px-6 py-3 border-t border-gray-200 dark:border-gray-700 flex justify-between">
        <button
          onClick={() => dispatch({ type: 'GO_STAGE', stage: 1 })}
          className="px-4 py-2 text-sm text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200 flex items-center gap-1"
        >
          <ArrowLeft className="w-4 h-4" /> 返回修改
        </button>
        <button
          onClick={handleStartGeneration}
          disabled={state.outline.length === 0}
          className="px-5 py-2 bg-indigo-500 text-white rounded-lg text-sm font-medium hover:bg-indigo-600 transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
        >
          <ArrowRight className="w-4 h-4" /> 开始生成
        </button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Stage 3: Generation Progress                                       */
/* ------------------------------------------------------------------ */

function Stage3({ state, dispatch }) {
  const pct = state.progress.total > 0
    ? Math.round((state.progress.completed / state.progress.total) * 100)
    : 0;

  return (
    <div className="flex-1 flex flex-col min-h-0 px-6 py-4">
      {/* Progress bar */}
      <div className="mb-4">
        <div className="flex items-center justify-between text-xs text-gray-500 dark:text-gray-400 mb-1.5">
          <span>{state.progress.message || '准备中...'}</span>
          <span>{pct}%</span>
        </div>
        <div className="w-full h-2 bg-gray-200 dark:bg-gray-700 rounded-full overflow-hidden">
          <div
            className="h-full bg-indigo-500 transition-all duration-500 rounded-full"
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>

      {/* Streamed questions */}
      <div className="flex-1 overflow-y-auto space-y-2">
        {state.streamedQuestions.map((q, i) => {
          const typeColor = TYPE_COLOR_MAP[q.type] || 'bg-gray-100 text-gray-600';
          return (
            <div
              key={q.question_id || i}
              className="flex items-center gap-2 p-2 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg text-sm"
            >
              <span className={`shrink-0 px-2 py-0.5 rounded text-xs font-medium ${typeColor}`}>
                {TYPE_LABEL_MAP[q.type] || q.type}
              </span>
              <span className="text-xs text-gray-400">{DIFFICULTY_LABEL[q.difficulty] || q.difficulty}</span>
              <span className="flex-1 text-gray-700 dark:text-gray-300 truncate text-xs">
                {(q.stem || '').slice(0, 60)}{(q.stem || '').length > 60 ? '...' : ''}
              </span>
              <CheckCircle2 className="w-4 h-4 text-green-500 shrink-0" />
            </div>
          );
        })}

        {state.generating && (
          <div className="flex items-center justify-center py-4">
            <Loader2 className="w-5 h-5 animate-spin text-indigo-500" />
          </div>
        )}
      </div>

      {/* Error with retry */}
      {state.error && !state.generating && (
        <div className="mt-4 p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg text-sm text-red-700 dark:text-red-300 flex items-center justify-between">
          <span>{state.error}</span>
          <button
            onClick={() => dispatch({ type: 'GO_STAGE', stage: 2 })}
            className="px-3 py-1 bg-red-100 dark:bg-red-800 text-red-700 dark:text-red-200 rounded text-xs hover:bg-red-200 dark:hover:bg-red-700"
          >
            返回重试
          </button>
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  QuestionReviewPanel (reusable in Stage 4 and ExamPage)             */
/* ------------------------------------------------------------------ */

export function QuestionReviewPanel({
  questions,
  onUpdateQuestion,
  onDeleteQuestion,
  onRegenerateQuestion = null,
  readOnly = false,
  showValidation = false,
}) {
  const [expandedIds, setExpandedIds] = useState({});
  const [editingId, setEditingId] = useState(null);
  const [editState, setEditState] = useState({});
  const [actionLoading, setActionLoading] = useState({});

  function toggleExpand(qid) {
    setExpandedIds((prev) => ({ ...prev, [qid]: !prev[qid] }));
  }

  function startEdit(q) {
    setEditState({
      question_id: q.question_id,
      stem: q.stem,
      options: q.options ? [...q.options] : [],
      answer: q.answer,
      explanation: q.explanation || '',
      difficulty: q.difficulty,
      score: q.score,
    });
    setEditingId(q.question_id);
  }

  function cancelEdit() {
    setEditState({});
    setEditingId(null);
  }

  async function saveEdit() {
    const qid = editState.question_id;
    setActionLoading((prev) => ({ ...prev, [qid]: true }));
    try {
      const changes = {
        stem: editState.stem,
        options: editState.options,
        answer: editState.answer,
        explanation: editState.explanation,
        difficulty: editState.difficulty,
        score: editState.score,
        is_teacher_edited: true,
      };
      await onUpdateQuestion(qid, changes);
      cancelEdit();
    } catch (err) {
      alert('保存失败: ' + (err.message || '未知错误'));
    } finally {
      setActionLoading((prev) => ({ ...prev, [qid]: false }));
    }
  }

  async function handleRegenerate(q) {
    if (!onRegenerateQuestion) return;
    const qid = q.question_id;
    setActionLoading((prev) => ({ ...prev, [qid]: true }));
    try {
      await onRegenerateQuestion(q);
    } catch (err) {
      alert('重新生成失败: ' + (err.message || '未知错误'));
    } finally {
      setActionLoading((prev) => ({ ...prev, [qid]: false }));
    }
  }

  async function handleDelete(qid) {
    if (!window.confirm('确定删除该题目？')) return;
    setActionLoading((prev) => ({ ...prev, [qid]: true }));
    try {
      await onDeleteQuestion(qid);
    } catch (err) {
      alert('删除失败: ' + (err.message || '未知错误'));
    } finally {
      setActionLoading((prev) => ({ ...prev, [qid]: false }));
    }
  }

  return (
    <div className="space-y-2">
      {questions.map((q, idx) => {
        const qid = q.question_id;
        const expanded = expandedIds[qid];
        const isEditing = editingId === qid;
        const loading = actionLoading[qid];
        const typeColor = TYPE_COLOR_MAP[q.type || q.question_type] || 'bg-gray-100 text-gray-600';
        const typeKey = q.type || q.question_type || 'choice';
        const isValid = q.validation_result?.is_valid !== false;

        return (
          <div
            key={qid || idx}
            className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden"
          >
            {/* Collapsed row */}
            <div
              className="flex items-center gap-2 px-4 py-2.5 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700/50"
              onClick={() => toggleExpand(qid)}
            >
              <span className="text-xs text-gray-400 w-6">{idx + 1}</span>
              <span className={`shrink-0 px-2 py-0.5 rounded text-xs font-medium ${typeColor}`}>
                {TYPE_LABEL_MAP[typeKey] || typeKey}
              </span>
              <span className="text-xs text-gray-400">{DIFFICULTY_LABEL[q.difficulty] || q.difficulty}</span>
              <span className="flex-1 text-sm text-gray-700 dark:text-gray-300 truncate">
                {(q.stem || '').slice(0, 60)}{(q.stem || '').length > 60 ? '...' : ''}
              </span>
              <span className="text-xs text-gray-400">{q.score}分</span>
              {showValidation && (
                isValid ? (
                  <CheckCircle2 className="w-4 h-4 text-green-500 shrink-0" />
                ) : (
                  <AlertTriangle className="w-4 h-4 text-red-500 shrink-0" />
                )
              )}
              {expanded ? (
                <ChevronDown className="w-4 h-4 text-gray-400 shrink-0" />
              ) : (
                <ChevronRight className="w-4 h-4 text-gray-400 shrink-0" />
              )}
            </div>

            {/* Expanded detail */}
            {expanded && (
              <div className="px-4 pb-4 pt-1 border-t border-gray-100 dark:border-gray-700/50 space-y-3">
                {isEditing && !readOnly ? (
                  /* Edit mode */
                  <div className="space-y-3">
                    <div>
                      <label className="block text-xs text-gray-500 mb-1">题干</label>
                      <textarea
                        value={editState.stem}
                        onChange={(e) => setEditState((s) => ({ ...s, stem: e.target.value }))}
                        rows={3}
                        className="w-full px-2 py-1.5 text-sm border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200 resize-y"
                      />
                    </div>
                    {(typeKey === 'choice' || typeKey === 'true_false') && (
                      <div>
                        <label className="block text-xs text-gray-500 mb-1">选项</label>
                        {editState.options.map((opt, oi) => (
                          <div key={oi} className="flex items-center gap-2 mb-1">
                            <span className="text-xs text-gray-400 w-5">{String.fromCharCode(65 + oi)}</span>
                            <input
                              value={opt}
                              onChange={(e) => {
                                const newOpts = [...editState.options];
                                newOpts[oi] = e.target.value;
                                setEditState((s) => ({ ...s, options: newOpts }));
                              }}
                              className="flex-1 px-2 py-1 text-sm border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200"
                            />
                          </div>
                        ))}
                      </div>
                    )}
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-xs text-gray-500 mb-1">答案</label>
                        <textarea
                          value={editState.answer}
                          onChange={(e) => setEditState((s) => ({ ...s, answer: e.target.value }))}
                          rows={2}
                          className="w-full px-2 py-1.5 text-sm border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200 resize-y"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-gray-500 mb-1">解析</label>
                        <textarea
                          value={editState.explanation}
                          onChange={(e) => setEditState((s) => ({ ...s, explanation: e.target.value }))}
                          rows={2}
                          className="w-full px-2 py-1.5 text-sm border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200 resize-y"
                        />
                      </div>
                    </div>
                    <div className="flex items-center gap-4">
                      <div>
                        <label className="block text-xs text-gray-500 mb-1">难度</label>
                        <select
                          value={editState.difficulty}
                          onChange={(e) => setEditState((s) => ({ ...s, difficulty: e.target.value }))}
                          className="px-2 py-1 text-sm border border-gray-300 dark:border-gray-600 rounded bg-white dark:bg-gray-700 dark:text-gray-200"
                        >
                          {DIFFICULTY_OPTIONS.map((d) => (
                            <option key={d} value={d}>{DIFFICULTY_LABEL[d]}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs text-gray-500 mb-1">分值</label>
                        <input
                          type="number"
                          min={1}
                          value={editState.score}
                          onChange={(e) => setEditState((s) => ({ ...s, score: parseInt(e.target.value, 10) || 0 }))}
                          className="w-16 px-2 py-1 text-sm border border-gray-300 dark:border-gray-600 rounded text-center bg-white dark:bg-gray-700 dark:text-gray-200"
                        />
                      </div>
                    </div>
                    <div className="flex items-center gap-2 pt-1">
                      <button
                        onClick={saveEdit}
                        disabled={loading}
                        className="px-3 py-1.5 bg-green-500 text-white rounded text-xs hover:bg-green-600 transition disabled:opacity-50 flex items-center gap-1"
                      >
                        {loading ? <Loader2 className="w-3 h-3 animate-spin" /> : <Save className="w-3 h-3" />}
                        保存
                      </button>
                      <button
                        onClick={cancelEdit}
                        className="px-3 py-1.5 text-gray-500 border border-gray-300 dark:border-gray-600 rounded text-xs hover:bg-gray-100 dark:hover:bg-gray-700 flex items-center gap-1"
                      >
                        <XCircle className="w-3 h-3" /> 取消
                      </button>
                    </div>
                  </div>
                ) : (
                  /* View mode */
                  <>
                    <div className="text-sm text-gray-800 dark:text-gray-200 leading-relaxed whitespace-pre-wrap">
                      {q.stem}
                    </div>
                    {(typeKey === 'choice' || typeKey === 'true_false') && q.options?.length > 0 && (
                      <div className="space-y-1 pl-2">
                        {q.options.map((opt, oi) => (
                          <div key={oi} className="text-sm text-gray-600 dark:text-gray-400 flex items-start gap-2">
                            <span className="shrink-0 w-5 h-5 rounded-full border border-gray-300 dark:border-gray-600 flex items-center justify-center text-xs text-gray-500">
                              {String.fromCharCode(65 + oi)}
                            </span>
                            <span>{typeof opt === 'string' ? opt : JSON.stringify(opt)}</span>
                          </div>
                        ))}
                      </div>
                    )}
                    <div className="p-2 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded text-sm">
                      <span className="font-medium text-green-700 dark:text-green-300">答案：</span>
                      <span className="text-green-800 dark:text-green-200">{q.answer}</span>
                    </div>
                    {q.explanation && (
                      <div className="p-2 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded text-sm">
                        <span className="font-medium text-blue-700 dark:text-blue-300">解析：</span>
                        <span className="text-blue-800 dark:text-blue-200">{q.explanation}</span>
                      </div>
                    )}
                    {/* Validation details */}
                    {showValidation && q.validation_result && (
                      <div className={`p-2 rounded text-xs ${
                        q.validation_result.is_valid
                          ? 'bg-green-50 dark:bg-green-900/10 text-green-700 dark:text-green-400'
                          : 'bg-red-50 dark:bg-red-900/10 text-red-700 dark:text-red-400'
                      }`}>
                        <div className="flex items-center gap-2 mb-1">
                          <span>锚定度: {(q.validation_result.grounding_score * 100).toFixed(0)}%</span>
                          {q.validation_result.similarity_score > 0 && (
                            <span>相似度: {(q.validation_result.similarity_score * 100).toFixed(0)}%</span>
                          )}
                        </div>
                        {q.validation_result.issues?.length > 0 && (
                          <ul className="list-disc list-inside space-y-0.5">
                            {q.validation_result.issues.map((issue, ii) => (
                              <li key={ii}>{issue}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                    {/* Action buttons */}
                    {!readOnly && (
                      <div className="flex items-center gap-2 pt-1">
                        <button
                          onClick={() => startEdit(q)}
                          className="px-3 py-1.5 text-indigo-600 border border-indigo-300 dark:border-indigo-600 rounded text-xs hover:bg-indigo-50 dark:hover:bg-indigo-900/30 flex items-center gap-1"
                        >
                          <Edit3 className="w-3 h-3" /> 编辑
                        </button>
                        {onRegenerateQuestion && (
                          <button
                            onClick={() => handleRegenerate(q)}
                            disabled={loading}
                            className="px-3 py-1.5 text-orange-600 border border-orange-300 dark:border-orange-600 rounded text-xs hover:bg-orange-50 dark:hover:bg-orange-900/30 flex items-center gap-1 disabled:opacity-50"
                          >
                            {loading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                            重新生成
                          </button>
                        )}
                        <button
                          onClick={() => handleDelete(qid)}
                          disabled={loading}
                          className="px-3 py-1.5 text-red-600 border border-red-300 dark:border-red-600 rounded text-xs hover:bg-red-50 dark:hover:bg-red-900/30 flex items-center gap-1 disabled:opacity-50"
                        >
                          <Trash2 className="w-3 h-3" /> 删除
                        </button>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        );
      })}

      {questions.length === 0 && (
        <p className="text-sm text-gray-400 text-center py-8">暂无题目</p>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Stage 4: Review & Confirm                                          */
/* ------------------------------------------------------------------ */

function Stage4({ state, dispatch, courseId, onExamCreated, onClose }) {
  const [confirmLoading, setConfirmLoading] = useState(false);

  const validCount = state.questions.filter(
    (q) => q.validation_result?.is_valid !== false,
  ).length;
  const invalidCount = state.questions.filter(
    (q) => q.validation_result?.is_valid === false,
  ).length;

  async function handleUpdateQuestion(qid, changes) {
    await updateQuestion(qid, {
      draft_id: state.draftId,
      stem: changes.stem,
      options: changes.options?.length > 0 ? changes.options : undefined,
      answer: changes.answer,
      explanation: changes.explanation || undefined,
      difficulty: changes.difficulty,
      score: changes.score,
    });
    dispatch({ type: 'UPDATE_QUESTION', questionId: qid, changes });
  }

  async function handleRegenerateQuestion(q) {
    const outlineItem = state.outline?.find(
      (o) =>
        o.knowledge_point_id === q.knowledge_point_id &&
        o.question_type === q.type,
    ) || state.outline?.[0];
    if (!outlineItem) {
      throw new Error('未找到对应大纲条目');
    }
    const data = await regenerateQuestion(q.question_id, {
      draft_id: state.draftId,
      outline_item: outlineItem,
    });
    dispatch({ type: 'REPLACE_QUESTION', oldId: q.question_id, newQuestion: data.question });
  }

  async function handleDeleteQuestion(qid) {
    await deleteQuestion(qid, state.draftId);
    dispatch({ type: 'REMOVE_QUESTION', questionId: qid });
  }

  async function handleConfirm() {
    setConfirmLoading(true);
    try {
      await confirmQuestions({
        draft_id: state.draftId,
        course_id: courseId,
        title: `测试 - ${state.topic || new Date().toLocaleDateString('zh-CN')}`,
      });
      if (onExamCreated) onExamCreated();
      onClose();
    } catch (err) {
      alert('入库失败: ' + (err.message || '未知错误'));
    } finally {
      setConfirmLoading(false);
    }
  }

  return (
    <div className="flex-1 flex flex-col min-h-0">
      {/* Validation summary */}
      <div className="px-6 py-2 border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/50 flex items-center gap-4 text-xs">
        <span className="flex items-center gap-1 text-green-600">
          <CheckCircle2 className="w-3.5 h-3.5" /> {validCount} 题通过
        </span>
        {invalidCount > 0 && (
          <span className="flex items-center gap-1 text-red-500">
            <AlertTriangle className="w-3.5 h-3.5" /> {invalidCount} 题需审核
          </span>
        )}
        <span className="text-gray-400">共 {state.questions.length} 题</span>
      </div>

      {/* Question cards */}
      <div className="flex-1 overflow-y-auto px-6 py-4">
        <QuestionReviewPanel
          questions={state.questions}
          onUpdateQuestion={handleUpdateQuestion}
          onDeleteQuestion={handleDeleteQuestion}
          onRegenerateQuestion={handleRegenerateQuestion}
          showValidation
        />
      </div>

      {/* Bottom action bar */}
      <div className="px-6 py-3 border-t border-gray-200 dark:border-gray-700 flex justify-between">
        <button
          onClick={() => {
            if (window.confirm('返回将丢弃当前草稿，确定吗？')) {
              dispatch({ type: 'GO_STAGE', stage: 2 });
            }
          }}
          className="px-4 py-2 text-sm text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200 flex items-center gap-1"
        >
          <ArrowLeft className="w-4 h-4" /> 返回修改大纲
        </button>
        <button
          onClick={handleConfirm}
          disabled={confirmLoading || state.questions.length === 0}
          className="px-5 py-2 bg-green-500 text-white rounded-lg text-sm font-medium hover:bg-green-600 transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
        >
          {confirmLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
          确认入库 ({state.questions.length}题)
        </button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  ExamChatModal (wizard container)                                   */
/* ------------------------------------------------------------------ */

export default function ExamChatModal({
  visible,
  onClose,
  courseId,
  classId = '',
  onExamCreated,
  initialTopic = '',
  teachingPlan = null,
}) {
  const [state, dispatch] = useReducer(reducer, null, () => initialState(initialTopic, teachingPlan));
  const abortControllerRef = useRef(null);

  // Reset when modal opens
  useEffect(() => {
    if (visible) {
      dispatch({ type: 'RESET', initialTopic, teachingPlan });
    }
  }, [visible, initialTopic, teachingPlan]);

  // Cleanup on unmount
  useEffect(() => {
    return () => { abortControllerRef.current?.abort(); };
  }, []);

  function handleClose() {
    abortControllerRef.current?.abort();
    onClose();
  }

  if (!visible) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div className="bg-white dark:bg-gray-800 rounded-xl shadow-2xl w-full max-w-5xl mx-4 flex flex-col max-h-[85vh]">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3 border-b border-gray-200 dark:border-gray-700">
          <h3 className="font-semibold text-gray-800 dark:text-gray-100">
            智能出题向导
          </h3>
          <button
            onClick={handleClose}
            className="p-1 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 text-gray-500"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Stage indicator */}
        <StageIndicator current={state.stage} />

        {/* Stage content */}
        {state.stage === 1 && (
          <Stage1 state={state} dispatch={dispatch} courseId={courseId} teachingPlan={teachingPlan} />
        )}
        {state.stage === 2 && (
          <Stage2 state={state} dispatch={dispatch} courseId={courseId} abortControllerRef={abortControllerRef} />
        )}
        {state.stage === 3 && (
          <Stage3 state={state} dispatch={dispatch} />
        )}
        {state.stage === 4 && (
          <Stage4 state={state} dispatch={dispatch} courseId={courseId} onExamCreated={onExamCreated} onClose={handleClose} />
        )}
      </div>
    </div>
  );
}
