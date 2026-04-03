import { useState, useRef, useEffect, useCallback } from 'react';
import {
  FileText, Loader2, Trash2, Clock, ChevronRight, ChevronLeft, Check, X,
  CircleHelp, MessageCircle, FlaskConical, Gamepad2, Cpu, Brain,
  Sparkles, Save, CheckCircle, Upload, BookOpen, FileQuestion, Eye,
  Plus, MessageSquare, Replace,
} from 'lucide-react';
import { useCourse } from '../context/CourseContext';
import { useChat } from '../hooks/useChat';
import { post, get, patch, postSSE } from '../api/client';
import { getClasses } from '../api/classService';
import TeachingPlanCard from '../components/TeachingPlanCard';
import ResourceList from '../components/ResourceList';
import ExamChatModal from '../components/ExamChatModal';

/* ------------------------------------------------------------------ */
/*  Static data                                                        */
/* ------------------------------------------------------------------ */

const INTERACTION_CATEGORIES = [
  {
    name: '问答类互动',
    icon: CircleHelp,
    items: [
      { title: '即时问答', desc: '举手抢答/随机点名' },
      { title: '苏格拉底式提问', desc: '层层递进追问' },
      { title: '是非题快速反馈', desc: '使用答题器/手机投票' },
      { title: '概念接龙', desc: '链式问答巩固知识点' },
      { title: '问题漂流瓶', desc: '匿名提问箱' },
    ],
  },
  {
    name: '讨论类互动',
    icon: MessageCircle,
    items: [
      { title: '小组轮值讨论', desc: '每组负责特定议题' },
      { title: '辩论擂台', desc: '正反方分组对抗' },
      { title: '思维碰撞墙', desc: '虚拟/实体便利贴脑暴' },
      { title: '角色扮演辩论', desc: '代入历史人物/职业角色' },
      { title: '跨组观点交换', desc: '小组代表互换讨论' },
    ],
  },
  {
    name: '实践类互动',
    icon: FlaskConical,
    items: [
      { title: '案例情景模拟', desc: '商业谈判/急救演练' },
      { title: '实物操作实验', desc: '科学实验/手工制作' },
      { title: '代码现场调试', desc: '编程课程实时纠错' },
      { title: '设计思维工作坊', desc: '用户画像/原型设计' },
      { title: '角色扮演模拟', desc: '医患沟通/商务洽谈' },
    ],
  },
  {
    name: '游戏化互动',
    icon: Gamepad2,
    items: [
      { title: '知识闯关游戏', desc: '积分制关卡挑战' },
      { title: '线索解密任务', desc: '剧情化知识探索' },
      { title: '课堂拍卖行', desc: '用积分竞拍学习资源' },
      { title: '盲盒挑战', desc: '随机抽取任务卡' },
      { title: '大富翁棋盘', desc: '知识点关联地图' },
    ],
  },
  {
    name: '技术增强型',
    icon: Cpu,
    items: [
      { title: 'AR虚拟解剖', desc: '医学课程可视化' },
      { title: 'VR实地考察', desc: '历史场景/太空探索' },
      { title: '实时弹幕讨论', desc: '投影屏幕互动' },
      { title: '在线协同文档', desc: '多人实时编辑' },
      { title: '智能语音反馈', desc: 'AI点评发音/语法' },
    ],
  },
  {
    name: '反思型互动',
    icon: Brain,
    items: [
      { title: '思维导图共创', desc: '集体绘制知识图谱' },
      { title: '学习日志漂流', desc: '小组内循环批注' },
      { title: '三维度自评卡', desc: '知识/能力/情感' },
      { title: '成长树可视化', desc: '学习进度追踪' },
      { title: '未来明信片', desc: '写给未来的自己' },
    ],
  },
];

const TOTAL_INTERACTIONS = 30;
const HOUR_TICKS = [15, 30, 45, 60, 75, 90];
const OBJECTIVE_TABS = [
  { key: 'knowledge', label: '知识' },
  { key: 'ability', label: '能力' },
  { key: 'quality', label: '素养' },
];

/* ------------------------------------------------------------------ */
/*  InteractionModal                                                   */
/* ------------------------------------------------------------------ */

function InteractionModal({ show, selected, onToggle, onConfirm, onCancel }) {
  if (!show) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="bg-white dark:bg-gray-800 rounded-xl w-[80%] max-w-[1200px] max-h-[80vh] flex flex-col shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-gray-200 dark:border-gray-700">
          <h3 className="text-lg font-semibold text-gray-800 dark:text-gray-100">选择互动环节</h3>
          <button
            onClick={onCancel}
            className="w-8 h-8 flex items-center justify-center rounded-full hover:bg-gray-100 dark:hover:bg-gray-700 transition text-gray-500"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-8">
          {INTERACTION_CATEGORIES.map((cat) => {
            const Icon = cat.icon;
            return (
              <div key={cat.name} className="bg-gray-50 dark:bg-gray-900/40 rounded-xl p-5">
                <h4 className="flex items-center gap-2.5 text-base font-semibold text-gray-800 dark:text-gray-100 mb-5">
                  <Icon className="w-5 h-5 text-indigo-500" />
                  {cat.name}
                </h4>
                <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-4">
                  {cat.items.map((item) => {
                    const checked = selected.has(item.title);
                    return (
                      <label
                        key={item.title}
                        className={`flex items-center gap-3 p-4 rounded-lg border cursor-pointer transition hover:-translate-y-0.5 hover:shadow-md ${
                          checked
                            ? 'border-indigo-400 bg-indigo-50 dark:bg-indigo-900/30'
                            : 'border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800'
                        }`}
                      >
                        <input
                          type="checkbox"
                          className="sr-only"
                          checked={checked}
                          onChange={() => onToggle(item.title)}
                        />
                        <span
                          className={`shrink-0 w-[18px] h-[18px] rounded flex items-center justify-center border-2 transition ${
                            checked
                              ? 'bg-indigo-500 border-indigo-500'
                              : 'border-indigo-400 bg-white dark:bg-gray-700'
                          }`}
                        >
                          {checked && <Check className="w-3 h-3 text-white" />}
                        </span>
                        <div className="flex-1 min-w-0">
                          <span className="block text-sm font-medium text-gray-800 dark:text-gray-100">
                            {item.title}
                          </span>
                          <span className="block text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                            {item.desc}
                          </span>
                        </div>
                      </label>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-gray-200 dark:border-gray-700">
          <button
            onClick={onConfirm}
            className="px-5 py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition"
          >
            确认选择
          </button>
          <button
            onClick={onCancel}
            className="px-5 py-2 bg-gray-500 text-white rounded-lg text-sm font-medium hover:bg-gray-600 transition"
          >
            取消
          </button>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  TeachingDesignPage                                                 */
/* ------------------------------------------------------------------ */

export default function TeachingDesignPage() {
  const { courses, selectedCourseId, setSelectedCourseId, chapters, outlines } = useCourse();
  const {
    messages, loading, teachingPlan, resources, currentAgent, planId,
    sessionId, sessions,
    sendMessage, refinePlan, setTeachingPlan, setPlanId,
    loadSessions, createNewSession, switchSession, deleteSession, saveCurrentMessages,
  } = useChat('td');

  // Class selector
  const [classes, setClasses] = useState([]);
  const [selectedClassId, setSelectedClassId] = useState('');
  useEffect(() => {
    getClasses()
      .then((data) => setClasses(Array.isArray(data) ? data : []))
      .catch(() => setClasses([]));
  }, []);

  // Left panel — persist selectedChapter in sessionStorage
  const [selectedChapter, _setSelectedChapter] = useState(
    () => sessionStorage.getItem('td_selectedChapter') || ''
  );
  // Selected outline object (lecture-based sidebar)
  const [selectedOutline, setSelectedOutline] = useState(null);
  function updateSelectedChapter(ch) {
    _setSelectedChapter(ch);
    if (ch) sessionStorage.setItem('td_selectedChapter', ch);
    else sessionStorage.removeItem('td_selectedChapter');
  }
  function handleSelectOutline(ol) {
    if (selectedOutline?.outline_id === ol.outline_id) {
      setSelectedOutline(null);
      updateSelectedChapter('');
    } else {
      setSelectedOutline(ol);
      updateSelectedChapter(ol.title);
    }
  }

  // Center panel
  const [classMinutes, setClassMinutes] = useState(45);
  const [activeObjectiveTab, setActiveObjectiveTab] = useState('knowledge');
  const [objectiveTabs, setObjectiveTabs] = useState({
    knowledge: '',
    ability: '',
    quality: '',
  });

  // Interactions
  const [selectedInteractions, setSelectedInteractions] = useState(new Set());
  const [showModal, setShowModal] = useState(false);

  // Right panel
  const [showHistory, setShowHistory] = useState(false);
  const [plans, setPlans] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);

  // Exam modal
  const [showExamModal, setShowExamModal] = useState(false);

  // Plan preview modal (multi-version)
  const [previewVersions, setPreviewVersions] = useState([]);
  const [previewIndex, setPreviewIndex] = useState(0);
  const [previewRefining, setPreviewRefining] = useState(false);
  const [previewPlanId, setPreviewPlanId] = useState(null);
  const [previewRefineText, setPreviewRefineText] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);

  // Session creation guard (Issue 3)
  const [sessionCreating, setSessionCreating] = useState(false);

  // Auto-save & draft recovery
  const [draftSaved, setDraftSaved] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [publishMsg, setPublishMsg] = useState('');
  const autoSaveTimerRef = useRef(null);

  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading, teachingPlan]);

  /* ---- Load sessions when course changes ---- */
  useEffect(() => {
    if (!selectedCourseId) return;
    (async () => {
      const list = await loadSessions(selectedCourseId);
      if (list.length === 0) {
        // Auto-create a default session
        await createNewSession(selectedCourseId, '默认对话');
      } else if (!sessionId || !list.find((s) => s.session_id === sessionId)) {
        // Switch to the first session if current is invalid
        await switchSession(list[0].session_id, selectedCourseId);
      }
    })();
  }, [selectedCourseId]);

  /* ---- Draft recovery on session change ---- */
  useEffect(() => {
    if (!sessionId) return;
    async function loadDraft() {
      try {
        const res = await get(`/teaching-design/drafts/${sessionId}`);
        if (res.data) {
          const draft = res.data;
          if (draft.classMinutes) setClassMinutes(draft.classMinutes);
          if (draft.objectiveTabs) setObjectiveTabs(draft.objectiveTabs);
          if (draft.selectedInteractions) setSelectedInteractions(new Set(draft.selectedInteractions));
          if (draft.teachingPlan) setTeachingPlan(draft.teachingPlan);
          if (draft.planId) setPlanId(draft.planId);
          setDraftSaved(true);
        }
      } catch (err) { console.warn('加载草稿失败', err); }
    }
    loadDraft();
  }, [sessionId]);

  /* ---- Auto-save debounce ---- */
  const draftData = useCallback(() => ({
    classMinutes,
    objectiveTabs,
    selectedInteractions: [...selectedInteractions],
    teachingPlan,
    planId,
  }), [classMinutes, objectiveTabs, selectedInteractions, teachingPlan, planId]);

  useEffect(() => {
    if (!sessionId) return;
    if (autoSaveTimerRef.current) clearTimeout(autoSaveTimerRef.current);
    autoSaveTimerRef.current = setTimeout(async () => {
      try {
        await post('/teaching-design/drafts/auto-save', {
          session_id: sessionId,
          course_id: selectedCourseId || '',
          chapter: selectedChapter || '全部章节',
          content: draftData(),
        });
        setDraftSaved(true);
      } catch (err) { console.warn('自动保存草稿失败', err); }
    }, 3000);
    return () => { if (autoSaveTimerRef.current) clearTimeout(autoSaveTimerRef.current); };
  }, [sessionId, selectedCourseId, selectedChapter, classMinutes, objectiveTabs, selectedInteractions, teachingPlan, planId, draftData]);

  /* ---- Publish plan ---- */
  async function handlePublishPlan(targetPlanId) {
    const pid = targetPlanId || planId;
    if (!pid || publishing) return;
    setPublishing(true);
    setPublishMsg('');
    try {
      await patch(`/teaching-design/plans/${pid}/publish`, {});
      setPublishMsg('已定稿发布');
    } catch (err) {
      setPublishMsg(err.message || '发布失败');
    } finally {
      setPublishing(false);
    }
  }

  /* ---- handlers ---- */

  function toggleInteraction(title) {
    setSelectedInteractions((prev) => {
      const next = new Set(prev);
      if (next.has(title)) {
        next.delete(title);
      } else {
        next.add(title);
      }
      return next;
    });
  }

  function handleObjectiveChange(value) {
    setObjectiveTabs((prev) => ({ ...prev, [activeObjectiveTab]: value }));
  }

  async function loadHistory() {
    setHistoryLoading(true);
    try {
      const { getPlans } = await import('../api/agentService');
      const data = await getPlans();
      setPlans(data || []);
    } catch {
      setPlans([]);
    } finally {
      setHistoryLoading(false);
    }
  }

  async function handleDeletePlan(id) {
    try {
      const { deletePlan } = await import('../api/agentService');
      await deletePlan(id);
      setPlans((prev) => prev.filter((p) => p.plan_id !== id));
    } catch { /* ignore */ }
  }

  async function handlePreviewPlan(plan) {
    setPreviewVersions([]);
    setPreviewIndex(0);
    setPreviewPlanId(plan.plan_id);
    setPreviewRefineText('');
    setPreviewLoading(true);
    try {
      const { getPlanDetail } = await import('../api/agentService');
      const data = await getPlanDetail(plan.plan_id);
      if (data?.content) {
        setPreviewVersions([data.content]);
      }
    } catch { /* ignore */ }
    finally { setPreviewLoading(false); }
  }

  async function handlePreviewRefine() {
    if (previewRefining || !previewRefineText.trim() || previewVersions.length === 0) return;
    setPreviewRefining(true);
    try {
      const current = previewVersions[previewIndex];
      const pid = current.plan_id || previewPlanId;
      const refBody = {
        refine_target: 'general',
        instruction: previewRefineText.trim(),
        session_id: sessionId || '',
      };
      // Collect reference plans from preview versions
      const previewRefRegex = /(?:v|V|版本\s*|version\s*)\s*(\d+)/gi;
      const previewRefs = new Set();
      let pm;
      while ((pm = previewRefRegex.exec(previewRefineText)) !== null) previewRefs.add(parseInt(pm[1], 10));
      if (previewRefs.size > 0) {
        const pvMap = {};
        for (const pv of previewVersions) {
          if (pv.version) pvMap[pv.version] = pv;
        }
        const refPlans = [...previewRefs].filter(v => pvMap[v]).map(v => pvMap[v]);
        if (refPlans.length > 0) refBody.reference_plans = refPlans;
      }
      const res = await patch(`/agent/lesson-plan/${pid}/refine`, refBody);
      if (res.data?.updated_plan) {
        setPreviewVersions((prev) => [...prev, res.data.updated_plan]);
        setPreviewIndex(previewVersions.length); // jump to new version
        setPreviewRefineText('');
      }
    } catch (err) {
      console.error('预览精调失败', err);
    } finally {
      setPreviewRefining(false);
    }
  }

  async function handlePreviewReplace() {
    if (previewVersions.length === 0) return;
    const current = previewVersions[previewIndex];
    const pid = current.plan_id || previewPlanId;
    try {
      const { put: putFn } = await import('../api/client');
      await putFn(`/teaching-design/plans/${pid}`, { content: current });
      loadHistory();
      setPreviewVersions([]);
    } catch (err) {
      console.error('替换教案失败', err);
    }
  }


  function handleGenerate() {
    if (loading || sessionCreating) return;
    const courseName = courses.find((c) => c.course_id === selectedCourseId)?.course_name || '工程师职业素养';
    const lectureLabel = selectedOutline
      ? `第${selectedOutline.lecture_number}讲「${selectedOutline.title}」`
      : (selectedChapter || '全部章节');

    let prompt = `请为课程"${courseName}"的"${lectureLabel}"`;
    prompt += `设计一份教学方案，课时${classMinutes}分钟`;

    // Include teacher topics from outline if available
    if (selectedOutline?.topics_text) {
      prompt += `。教学内容：${selectedOutline.topics_text}`;
    }

    const objectives = [];
    if (objectiveTabs.knowledge.trim()) objectives.push(`知识目标：${objectiveTabs.knowledge.trim()}`);
    if (objectiveTabs.ability.trim()) objectives.push(`能力目标：${objectiveTabs.ability.trim()}`);
    if (objectiveTabs.quality.trim()) objectives.push(`素养目标：${objectiveTabs.quality.trim()}`);
    if (objectives.length) prompt += `。教学目标：${objectives.join('；')}`;

    if (selectedInteractions.size > 0) {
      prompt += `。互动环节包括：${[...selectedInteractions].join('、')}`;
    }

    const context = {};
    if (planId && teachingPlan?.version) {
      context.prior_plan_id = planId;
      context.prior_version = teachingPlan.version;
    }
    // Pass outline fields for lecture-based generation
    if (selectedOutline) {
      context.outline_id = selectedOutline.outline_id;
      context.lecture_title = selectedOutline.title;
      context.lecture_description = selectedOutline.description || '';
      context.class_hours = selectedOutline.class_hours || 2;
      if (selectedOutline.topics_text) {
        context.teacher_topics = selectedOutline.topics_text.split('\n').filter(Boolean);
      }
      if (selectedOutline.matched_topic_ids) {
        try {
          context.matched_topic_ids = typeof selectedOutline.matched_topic_ids === 'string'
            ? JSON.parse(selectedOutline.matched_topic_ids)
            : selectedOutline.matched_topic_ids;
        } catch { /* ignore */ }
      }
    }
    if (teachingPlan) context.teaching_plan = teachingPlan;
    if (selectedClassId) context.class_id = selectedClassId;
    sendMessage(prompt, selectedCourseId, Object.keys(context).length > 0 ? context : undefined);
  }

  function collectReferencePlans(instruction) {
    const regex = /(?:v|V|版本\s*|version\s*)\s*(\d+)/gi;
    const refs = new Set();
    let m;
    while ((m = regex.exec(instruction)) !== null) refs.add(parseInt(m[1], 10));
    if (refs.size === 0) return [];

    const versionMap = {};
    for (const msg of messages) {
      if (msg.teachingPlan?.version) {
        versionMap[msg.teachingPlan.version] = msg.teachingPlan;
      }
    }
    return [...refs].filter(v => versionMap[v]).map(v => versionMap[v]);
  }

  function handleRecommendResources(plan) {
    const targetPlan = plan || teachingPlan;
    if (loading || !targetPlan) return;
    const topic = targetPlan.topic || targetPlan.title || '';
    const ctx = { teaching_plan: targetPlan };
    if (selectedClassId) ctx.class_id = selectedClassId;
    sendMessage(
      `请根据教案「${topic}」推荐相关教学资源`,
      selectedCourseId,
      ctx,
    );
  }

  // Pipeline (一键备课) state
  const [pipelineRunning, setPipelineRunning] = useState(false);
  const [pipelineResources, setPipelineResources] = useState([]);
  const [pipelineQuestionSet, setPipelineQuestionSet] = useState(null);

  async function handleOrchestratePipeline() {
    if (pipelineRunning || loading || !selectedCourseId) return;
    const outline = selectedOutline;
    const topic = outline?.title || '教学设计';
    const prompt = `请一键生成「${topic}」的完整备课方案（教案 + 资源推荐 + 配套测试题）`;

    setPipelineRunning(true);
    setPipelineResources([]);
    setPipelineQuestionSet(null);
    try {
      const body = {
        message: prompt,
        pipeline: ['teaching_design', 'resource', 'question'],
        session_id: sessionId || undefined,
        course_id: selectedCourseId,
      };
      const stream = postSSE('/orchestrate', body);
      for await (const { event, data } of stream) {
        if (event === 'agent_output') {
          if (data.agent === 'teaching_design' && data.output?.title) {
            setTeachingPlan(data.output);
            if (data.output.plan_id) setPlanId(data.output.plan_id);
          } else if ((data.agent === 'resource' || data.agent === 'resource_question_parallel') && Array.isArray(data.output)) {
            setPipelineResources(data.output);
          }
          if (data.question_set) {
            setPipelineQuestionSet(data.question_set);
          }
        } else if (event === 'final') {
          if (data.teaching_plan) {
            setTeachingPlan(data.teaching_plan);
            if (data.teaching_plan.plan_id) setPlanId(data.teaching_plan.plan_id);
          }
          if (data.resources?.length) setPipelineResources(data.resources);
          if (data.question_set) setPipelineQuestionSet(data.question_set);
        }
      }
    } catch { /* ignore */ }
    finally { setPipelineRunning(false); }
  }

  // Track which plan to pass to exam modal
  const [examPlan, setExamPlan] = useState(null);

  function handleGenerateQuestions(plan) {
    const targetPlan = plan || teachingPlan;
    if (!targetPlan) return;
    setExamPlan(targetPlan);
    setShowExamModal(true);
  }

  /* ---- render ---- */

  return (
    <div className="flex h-full bg-gray-50 dark:bg-gray-900">
      {/* ============================================================ */}
      {/* LEFT: Course Outline Panel (w-64)                            */}
      {/* ============================================================ */}
      <aside className="w-64 shrink-0 bg-white dark:bg-gray-800 border-r border-gray-200 dark:border-gray-700 flex flex-col overflow-hidden">
        {/* Course & class dropdown */}
        <div className="p-4 border-b border-gray-200 dark:border-gray-700 space-y-2">
          <select
            value={selectedCourseId}
            onChange={(e) => setSelectedCourseId(e.target.value)}
            className="w-full px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 shadow-sm focus:ring-2 focus:ring-indigo-400 focus:border-transparent outline-none"
          >
            <option value="">-- 请选择课程 --</option>
            {courses.map((c) => (
              <option key={c.course_id} value={c.course_id}>{c.course_name}</option>
            ))}
          </select>
          <select
            value={selectedClassId}
            onChange={(e) => setSelectedClassId(e.target.value)}
            className="w-full px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 shadow-sm focus:ring-2 focus:ring-indigo-400 focus:border-transparent outline-none"
          >
            <option value="">全部班级</option>
            {classes.map((cls) => (
              <option key={cls.class_id} value={cls.class_id}>{cls.class_name}</option>
            ))}
          </select>
        </div>

        {/* Lecture outline tree (fallback to chapters) */}
        <nav className="flex-1 overflow-y-auto p-3 space-y-1">
          {outlines.length > 0 ? (
            outlines.map((ol) => {
              const isActive = selectedOutline?.outline_id === ol.outline_id;
              return (
                <button
                  key={ol.outline_id}
                  onClick={() => handleSelectOutline(ol)}
                  className={`w-full text-left px-3 py-2.5 rounded-lg text-sm transition-all duration-200 flex items-center gap-2 ${
                    isActive
                      ? 'bg-indigo-50 dark:bg-indigo-900/30 border-l-4 border-indigo-500 text-indigo-700 dark:text-indigo-300 font-medium shadow-sm'
                      : 'text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 hover:translate-x-1'
                  }`}
                >
                  <ChevronRight className={`w-3.5 h-3.5 shrink-0 transition-transform ${isActive ? 'rotate-90 text-indigo-500' : 'text-gray-400'}`} />
                  <span className="leading-snug">第{ol.lecture_number}讲 {ol.title}</span>
                  {isActive && <Check className="w-4 h-4 ml-auto text-indigo-500 shrink-0" />}
                </button>
              );
            })
          ) : (
            <p className="text-center py-6 text-sm text-gray-400">
              {selectedCourseId ? '暂无讲次，请先在用户中心编辑教学大纲' : '请先选择课程'}
            </p>
          )}
        </nav>

        {/* 一键备课 button */}
        <div className="p-3 border-t border-gray-200 dark:border-gray-700">
          <button
            onClick={handleOrchestratePipeline}
            disabled={pipelineRunning || loading || !selectedCourseId || !selectedOutline}
            className="w-full flex items-center justify-center gap-2 py-2.5 bg-gradient-to-r from-indigo-500 to-purple-600 text-white rounded-lg text-sm font-medium hover:from-indigo-600 hover:to-purple-700 transition disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {pipelineRunning ? (
              <><Loader2 className="w-4 h-4 animate-spin" /> 备课中...</>
            ) : (
              <><Sparkles className="w-4 h-4" /> 一键备课</>
            )}
          </button>
        </div>
      </aside>

      {/* ============================================================ */}
      {/* CENTER: Core Interaction Panel (flex-1)                      */}
      {/* ============================================================ */}
      <section className="flex-1 overflow-y-auto p-6 space-y-6">
        {/* Core Parameters */}
        <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 shadow-sm p-6">
          <h3 className="text-base font-semibold text-gray-800 dark:text-gray-100 mb-5 pb-3 border-b border-gray-200 dark:border-gray-700">
            核心参数
          </h3>

          {/* Class hours slider */}
          <div className="mb-6 bg-gray-50 dark:bg-gray-900/40 rounded-xl p-5 shadow-inner">
            <div className="flex items-center gap-2 mb-4">
              <label className="font-semibold text-gray-800 dark:text-gray-100 text-[15px]">课时</label>
              <span className="text-indigo-500 text-sm font-medium">{classMinutes} 分钟</span>
            </div>
            <div className="px-2.5">
              <input
                type="range"
                min={15}
                max={90}
                step={15}
                value={classMinutes}
                onChange={(e) => setClassMinutes(Number(e.target.value))}
                className="w-full h-1.5 rounded-full appearance-none cursor-pointer bg-gray-200 dark:bg-gray-600
                  [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:w-5 [&::-webkit-slider-thumb]:h-5
                  [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-indigo-500
                  [&::-webkit-slider-thumb]:shadow-[0_2px_4px_rgba(99,102,241,0.3)] [&::-webkit-slider-thumb]:cursor-pointer
                  [&::-webkit-slider-thumb]:transition-all [&::-webkit-slider-thumb]:hover:scale-110
                  [&::-webkit-slider-thumb]:hover:bg-indigo-600
                  [&::-webkit-slider-thumb]:hover:shadow-[0_3px_6px_rgba(99,102,241,0.4)]"
              />
              {/* Tick marks */}
              <div className="flex justify-between px-1 mt-2">
                {HOUR_TICKS.map((t) => (
                  <span key={t} className="relative text-xs text-gray-500 dark:text-gray-400 text-center">
                    <span className="absolute -top-2.5 left-1/2 -translate-x-1/2 w-0.5 h-1.5 bg-gray-300 dark:bg-gray-500" />
                    {t}
                  </span>
                ))}
              </div>
            </div>
          </div>

          {/* Teaching objectives */}
          <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
            <h4 className="text-[15px] font-semibold text-gray-800 dark:text-gray-100 mb-4 pb-3 border-b border-gray-200 dark:border-gray-700">
              教学目标
            </h4>
            {/* Tabs */}
            <div className="flex gap-1.5 mb-4">
              {OBJECTIVE_TABS.map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setActiveObjectiveTab(tab.key)}
                  className={`flex-1 py-2 rounded-lg text-sm font-medium border transition ${
                    activeObjectiveTab === tab.key
                      ? 'bg-indigo-600 text-white border-indigo-600 shadow-sm'
                      : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 border-gray-200 dark:border-gray-600 hover:bg-gray-50 dark:hover:bg-gray-600'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <textarea
              value={objectiveTabs[activeObjectiveTab]}
              onChange={(e) => handleObjectiveChange(e.target.value)}
              placeholder="请输入教学目标..."
              rows={5}
              className="w-full px-3 py-3 border border-gray-200 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 focus:border-transparent outline-none resize-y leading-relaxed shadow-inner"
            />
          </div>
        </div>

        {/* Interaction selection button */}
        <div className="px-1">
          <button
            onClick={() => setShowModal(true)}
            className="w-full flex items-center justify-between px-5 py-3 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-medium transition shadow-md hover:shadow-lg"
          >
            <span className="flex items-center gap-2">
              <Sparkles className="w-4 h-4" />
              选择互动环节
            </span>
            <span className="bg-white/10 px-3 py-1 rounded text-xs">
              已选 {selectedInteractions.size}/{TOTAL_INTERACTIONS}
            </span>
          </button>
        </div>
      </section>

      {/* ============================================================ */}
      {/* RIGHT: Lesson Editor (w-96)                                  */}
      {/* ============================================================ */}
      <aside className="w-96 shrink-0 bg-white dark:bg-gray-800 border-l border-gray-200 dark:border-gray-700 flex flex-col overflow-hidden">
        {/* Top buttons */}
        <div className="flex gap-3 p-5 border-b border-gray-200 dark:border-gray-700">
          <button
            onClick={handleGenerate}
            disabled={loading}
            className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition shadow-md disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {loading ? (
              <><Loader2 className="w-4 h-4 animate-spin" /> 生成中...</>
            ) : (
              <><Sparkles className="w-4 h-4" /> 生成教案</>
            )}
          </button>
          <button
            onClick={async () => {
              if (!sessionId) {
                alert('请先创建会话');
                return;
              }
              try {
                await post('/teaching-design/drafts/auto-save', {
                  session_id: sessionId,
                  course_id: selectedCourseId || '',
                  chapter: selectedChapter || '全部章节',
                  content: draftData(),
                });
                setDraftSaved(true);
              } catch (err) {
                console.error('草稿保存失败', err);
                alert('草稿保存失败：' + (err.message || '未知错误'));
              }
            }}
            className="flex items-center justify-center gap-2 px-4 py-2.5 border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg text-sm font-medium hover:bg-gray-50 dark:hover:bg-gray-700 transition"
          >
            <Save className="w-4 h-4" />
            {draftSaved ? '已保存' : '保存草稿'}
          </button>
        </div>

        {/* Session tabs */}
        <div className="flex items-center gap-1 px-3 py-2 border-b border-gray-200 dark:border-gray-700 overflow-x-auto bg-gray-50 dark:bg-gray-900/40">
          {sessions.map((s) => (
            <div
              key={s.session_id}
              className={`group flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs cursor-pointer transition shrink-0 ${
                s.session_id === sessionId
                  ? 'bg-indigo-100 dark:bg-indigo-900/40 text-indigo-700 dark:text-indigo-300 font-medium'
                  : 'text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700'
              }`}
              onClick={() => switchSession(s.session_id, selectedCourseId)}
            >
              <MessageSquare className="w-3 h-3 shrink-0" />
              <span className="max-w-[80px] truncate">{s.title || '对话'}</span>
              {sessions.length > 1 && (
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    deleteSession(s.session_id, selectedCourseId);
                  }}
                  className="ml-0.5 p-0.5 rounded opacity-0 group-hover:opacity-100 hover:bg-red-100 dark:hover:bg-red-900/30 text-gray-400 hover:text-red-500 transition"
                >
                  <X className="w-3 h-3" />
                </button>
              )}
            </div>
          ))}
          <button
            onClick={async () => {
              if (sessionCreating) return;
              setSessionCreating(true);
              try {
                await createNewSession(selectedCourseId);
              } finally {
                setSessionCreating(false);
              }
            }}
            disabled={sessionCreating}
            className="shrink-0 w-6 h-6 flex items-center justify-center rounded-lg text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 hover:text-indigo-500 transition disabled:opacity-50"
            title="新建对话"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Lesson content area */}
        <div className="flex-1 overflow-y-auto p-5">
          <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg min-h-[200px] p-4">
            {!teachingPlan && messages.length === 0 && !loading && (
              <div className="flex flex-col items-center justify-center py-16 text-center">
                <div className="w-14 h-14 bg-indigo-100 dark:bg-indigo-900/30 rounded-2xl flex items-center justify-center mb-4">
                  <FileText className="w-7 h-7 text-indigo-500" />
                </div>
                <h3 className="text-base font-semibold text-gray-800 dark:text-gray-100 mb-2">
                  智能教学设计
                </h3>
                <p className="text-sm text-gray-500 dark:text-gray-400 max-w-xs">
                  选择讲次，配置课时与教学目标，点击"生成教案"开始。
                </p>
              </div>
            )}

            {messages.map((msg, i) => (
              <div key={i}>
                {/* Chat bubble */}
                <div className={`flex mb-3 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                  <div
                    className={`max-w-full rounded-xl px-4 py-3 text-sm ${
                      msg.role === 'user'
                        ? 'bg-indigo-600 text-white'
                        : 'bg-gray-100 dark:bg-gray-700 border border-gray-200 dark:border-gray-600 text-gray-700 dark:text-gray-200'
                    }`}
                  >
                    {msg.content}
                  </div>
                </div>

                {/* Interleaved TeachingPlanCard with action buttons on every version */}
                {msg.teachingPlan && (
                  <div className="mt-2 mb-3 space-y-3">
                    <TeachingPlanCard
                      plan={msg.teachingPlan}
                      onRefine={(target, instruction) => {
                        const refPlans = collectReferencePlans(instruction);
                        refinePlan(target, instruction, refPlans);
                      }}
                    />
                    <div className="flex items-center gap-2 flex-wrap">
                      <button
                        onClick={() => handleRecommendResources(msg.teachingPlan)}
                        disabled={loading}
                        className="flex items-center gap-1.5 px-3 py-2 bg-teal-600 text-white rounded-lg text-sm font-medium hover:bg-teal-700 transition disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        <BookOpen className="w-4 h-4" /> 推荐资源
                      </button>
                      <button
                        onClick={() => handleGenerateQuestions(msg.teachingPlan)}
                        disabled={loading}
                        className="flex items-center gap-1.5 px-3 py-2 bg-amber-600 text-white rounded-lg text-sm font-medium hover:bg-amber-700 transition disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        <FileQuestion className="w-4 h-4" /> 生成试题
                      </button>
                      {msg.teachingPlan.plan_id && (
                        <button
                          onClick={() => handlePublishPlan(msg.teachingPlan.plan_id)}
                          disabled={publishing}
                          className="flex items-center gap-2 px-4 py-2 bg-emerald-600 text-white rounded-lg text-sm font-medium hover:bg-emerald-700 transition disabled:opacity-50"
                        >
                          {publishing ? (
                            <><Loader2 className="w-4 h-4 animate-spin" /> 发布中...</>
                          ) : (
                            <><Upload className="w-4 h-4" /> 确认定稿</>
                          )}
                        </button>
                      )}
                      {publishMsg && (
                        <span className="text-xs text-gray-500">{publishMsg}</span>
                      )}
                    </div>
                  </div>
                )}

                {/* Interleaved ResourceList */}
                {msg.resources && msg.resources.length > 0 && (
                  <div className="mt-2 mb-3">
                    <ResourceList resources={msg.resources} />
                  </div>
                )}
              </div>
            ))}

            {loading && (
              <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400 py-4">
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>{currentAgent ? `${currentAgent} 处理中...` : '生成中...'}</span>
              </div>
            )}

            <div ref={bottomRef} />
          </div>
        </div>

        {/* History toggle */}
        <div className="p-4 border-t border-gray-200 dark:border-gray-700">
          <button
            onClick={() => { setShowHistory(!showHistory); if (!showHistory) loadHistory(); }}
            className="w-full flex items-center justify-center gap-2 px-4 py-2 border border-gray-200 dark:border-gray-600 rounded-lg text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700 transition"
          >
            <Clock className="w-4 h-4" />
            {showHistory ? '隐藏历史' : '查看历史教案'}
          </button>

          {showHistory && (
            <div className="mt-3 max-h-60 overflow-y-auto space-y-2">
              {historyLoading ? (
                <div className="flex justify-center py-6">
                  <Loader2 className="w-5 h-5 animate-spin text-gray-400" />
                </div>
              ) : plans.length === 0 ? (
                <p className="text-center py-6 text-sm text-gray-400">暂无历史教案</p>
              ) : (
                plans.map((plan) => (
                  <div
                    key={plan.plan_id}
                    className="bg-gray-50 dark:bg-gray-900/40 border border-gray-200 dark:border-gray-700 rounded-lg p-3 flex items-center justify-between"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium text-gray-700 dark:text-gray-200 truncate">
                        {plan.title || '未命名教案'}
                      </p>
                      <p className="text-xs text-gray-400 mt-0.5">
                        {plan.lecture_title || plan.chapter || ''}{' '}
                        {plan.created_at ? new Date(plan.created_at).toLocaleString() : ''}
                      </p>
                    </div>
                    <div className="flex items-center gap-1 ml-2">
                      <button
                        onClick={() => handlePreviewPlan(plan)}
                        className="text-gray-400 hover:text-indigo-500 transition"
                        title="预览"
                      >
                        <Eye className="w-4 h-4" />
                      </button>
                      <button
                        onClick={() => handleDeletePlan(plan.plan_id)}
                        className="text-gray-400 hover:text-red-500 transition"
                        title="删除"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      </aside>

      {/* ============================================================ */}
      {/* InteractionModal                                             */}
      {/* ============================================================ */}
      <InteractionModal
        show={showModal}
        selected={selectedInteractions}
        onToggle={toggleInteraction}
        onConfirm={() => setShowModal(false)}
        onCancel={() => setShowModal(false)}
      />

      {/* Plan Preview Modal — multi-version (#6) */}
      {(previewVersions.length > 0 || previewLoading) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-white dark:bg-gray-800 rounded-xl shadow-2xl w-full max-w-2xl mx-4 flex flex-col max-h-[85vh]">
            {/* Header */}
            <div className="flex items-center justify-between px-5 py-3 border-b border-gray-200 dark:border-gray-700">
              <div className="flex items-center gap-3">
                <h3 className="font-semibold text-gray-800 dark:text-gray-100">教案预览</h3>
                {previewVersions.length > 0 && (
                  <div className="flex items-center gap-1.5">
                    <button
                      onClick={() => setPreviewIndex((i) => Math.max(0, i - 1))}
                      disabled={previewIndex === 0}
                      className="p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 text-gray-500"
                    >
                      <ChevronLeft className="w-4 h-4" />
                    </button>
                    <span className="text-xs text-gray-500 font-mono">
                      v{previewVersions[previewIndex]?.version || previewIndex + 1} ({previewIndex + 1}/{previewVersions.length})
                    </span>
                    <button
                      onClick={() => setPreviewIndex((i) => Math.min(previewVersions.length - 1, i + 1))}
                      disabled={previewIndex >= previewVersions.length - 1}
                      className="p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 text-gray-500"
                    >
                      <ChevronRight className="w-4 h-4" />
                    </button>
                  </div>
                )}
              </div>
              <button onClick={() => { setPreviewVersions([]); setPreviewLoading(false); }} className="p-1 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 text-gray-500">
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto p-5">
              {previewLoading && previewVersions.length === 0 ? (
                <div className="flex items-center justify-center py-16">
                  <Loader2 className="w-6 h-6 animate-spin text-indigo-500" />
                </div>
              ) : previewVersions.length > 0 ? (
                <TeachingPlanCard plan={previewVersions[previewIndex]} />
              ) : (
                <p className="text-center text-sm text-gray-400 py-8">加载失败</p>
              )}
            </div>

            {/* Footer */}
            {previewVersions.length > 0 && (
              <div className="px-5 py-3 border-t border-gray-200 dark:border-gray-700 space-y-2">
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={previewRefineText}
                    onChange={(e) => setPreviewRefineText(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handlePreviewRefine()}
                    placeholder="输入精调指令，生成新版本..."
                    className="flex-1 px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
                  />
                  <button
                    onClick={handlePreviewRefine}
                    disabled={previewRefining || !previewRefineText.trim()}
                    className="px-3 py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition disabled:opacity-50"
                  >
                    {previewRefining ? <Loader2 className="w-4 h-4 animate-spin" /> : '精调'}
                  </button>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={handlePreviewReplace}
                    className="flex items-center gap-1.5 px-4 py-2 bg-emerald-600 text-white rounded-lg text-sm font-medium hover:bg-emerald-700 transition"
                  >
                    <Replace className="w-4 h-4" /> 替换已存教案
                  </button>
                  <button
                    onClick={() => {
                      const plan = previewVersions[previewIndex];
                      setPreviewVersions([]);
                      handleRecommendResources(plan);
                    }}
                    className="flex items-center gap-1.5 px-4 py-2 bg-teal-600 text-white rounded-lg text-sm font-medium hover:bg-teal-700 transition"
                  >
                    <BookOpen className="w-4 h-4" /> 推荐资源
                  </button>
                  <button
                    onClick={() => {
                      const plan = previewVersions[previewIndex];
                      setPreviewVersions([]);
                      handleGenerateQuestions(plan);
                    }}
                    className="flex items-center gap-1.5 px-4 py-2 bg-amber-600 text-white rounded-lg text-sm font-medium hover:bg-amber-700 transition"
                  >
                    <FileQuestion className="w-4 h-4" /> 生成试题
                  </button>
                  <button
                    onClick={() => setPreviewVersions([])}
                    className="px-4 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700 transition"
                  >
                    取消
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Exam Chat Modal (#4) */}
      <ExamChatModal
        visible={showExamModal}
        onClose={() => { setShowExamModal(false); setExamPlan(null); }}
        courseId={selectedCourseId}
        initialTopic={(examPlan || teachingPlan)?.topic || (examPlan || teachingPlan)?.title || ''}
        teachingPlan={examPlan || teachingPlan}
        onExamCreated={() => {}}
      />
    </div>
  );
}
