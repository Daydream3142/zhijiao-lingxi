import { useState, useRef, useEffect } from 'react';
import { Send, Plus, X, MessageSquare } from 'lucide-react';
import { useChat } from '../hooks/useChat';
import { useCourse } from '../context/CourseContext';
import { getClasses } from '../api/classService';
import ChatMessage from '../components/ChatMessage';
import LoadingIndicator from '../components/LoadingIndicator';
import PlanSelector from '../components/PlanSelector';

const QUICK_PROMPTS = [
  { label: '教学设计', text: '帮我设计工程伦理这一章的教学方案' },
  { label: '查找资源', text: '有没有关于项目管理的视频资料' },
  { label: '课堂出题', text: '出一套关于团队协作的测试题' },
  { label: '学情分析', text: '看看班级最近的学习情况怎么样' },
];

export default function ChatPage() {
  const { messages, loading, currentAgent, sendMessage, refinePlan, sessionId, sessions, loadSessions, createNewSession, switchSession, deleteSession, selectVariant, teachingPlan, publishPlan, saveQuestions, setTeachingPlan, setPlanId } = useChat('chat');
  const { courses, selectedCourseId, setSelectedCourseId } = useCourse();
  const [input, setInput] = useState('');
  const bottomRef = useRef(null);
  const inputRef = useRef(null);
  const [sessionCreating, setSessionCreating] = useState(false);
  const [classes, setClasses] = useState([]);
  const [selectedClassId, setSelectedClassId] = useState('');

  // Load classes
  useEffect(() => {
    getClasses()
      .then((data) => setClasses(Array.isArray(data) ? data : []))
      .catch(() => setClasses([]));
  }, []);

  // Load or create session on mount / course change
  useEffect(() => {
    if (!selectedCourseId) return;
    (async () => {
      const list = await loadSessions(selectedCourseId);
      if (list.length === 0) {
        await createNewSession(selectedCourseId, '默认对话');
      } else if (!sessionId || !list.find((s) => s.session_id === sessionId)) {
        await switchSession(list[0].session_id, selectedCourseId);
      }
    })();
  }, [selectedCourseId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  function buildContext() {
    const ctx = {};
    if (selectedClassId) ctx.class_id = selectedClassId;
    if (teachingPlan) ctx.teaching_plan = teachingPlan;
    return Object.keys(ctx).length > 0 ? ctx : undefined;
  }

  function handleSend() {
    const text = input.trim();
    if (!text || loading || !selectedCourseId) return;
    setInput('');
    sendMessage(text, selectedCourseId, buildContext());
  }

  return (
    <div className="flex h-full">
      {/* Main chat area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Header */}
        <header className="shrink-0 h-14 border-b border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 flex items-center px-6 gap-3">
          <h2 className="text-base font-semibold text-gray-800 dark:text-gray-100">智能备课对话</h2>
          {currentAgent && (
            <span className="text-xs bg-indigo-100 dark:bg-indigo-900 text-indigo-700 dark:text-indigo-300 px-2 py-0.5 rounded-full">
              {currentAgent}
            </span>
          )}
          <div className="ml-auto flex items-center gap-2">
            <select
              value={selectedCourseId}
              onChange={(e) => setSelectedCourseId(e.target.value)}
              className="px-3 py-1.5 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
            >
              <option value="">选择课程</option>
              {courses.map((c) => (
                <option key={c.course_id} value={c.course_id}>{c.course_name}</option>
              ))}
            </select>
            <select
              value={selectedClassId}
              onChange={(e) => setSelectedClassId(e.target.value)}
              className="px-3 py-1.5 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-indigo-400 outline-none"
            >
              <option value="">全部班级</option>
              {classes.map((cls) => (
                <option key={cls.class_id} value={cls.class_id}>
                  {cls.class_name}
                </option>
              ))}
            </select>
          </div>
        </header>

        {/* Session tabs */}
        <div className="flex items-center gap-1 px-3 py-2 border-b border-gray-200 overflow-x-auto bg-gray-50">
          {sessions.map((s) => (
            <div
              key={s.session_id}
              className={`group flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs cursor-pointer transition shrink-0 ${
                s.session_id === sessionId
                  ? 'bg-indigo-100 text-indigo-700 font-medium'
                  : 'text-gray-500 hover:bg-gray-100'
              }`}
              onClick={() => switchSession(s.session_id, selectedCourseId)}
            >
              <MessageSquare className="w-3 h-3 shrink-0" />
              <span className="max-w-[80px] truncate">{s.title || '对话'}</span>
              {sessions.length > 1 && (
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    if (window.confirm('确定删除该会话？')) deleteSession(s.session_id, selectedCourseId);
                  }}
                  className="ml-0.5 p-0.5 rounded opacity-0 group-hover:opacity-100 hover:bg-red-100 text-gray-400 hover:text-red-500 transition"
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
              try { await createNewSession(selectedCourseId); }
              finally { setSessionCreating(false); }
            }}
            disabled={sessionCreating || !selectedCourseId}
            className="shrink-0 w-6 h-6 flex items-center justify-center rounded-lg text-gray-400 hover:bg-gray-100 hover:text-indigo-500 transition disabled:opacity-50"
            title="新建对话"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
          {messages.length === 0 && !loading && (
            <div className="flex flex-col items-center justify-center h-full text-center">
              <div className="w-16 h-16 bg-indigo-100 rounded-2xl flex items-center justify-center mb-4">
                <Send className="w-8 h-8 text-indigo-500" />
              </div>
              <h3 className="text-lg font-semibold text-gray-800 mb-2">开始备课</h3>
              <p className="text-sm text-gray-500 mb-6 max-w-md">
                我是智教灵犀，您的 AI 备课助手。您可以让我帮您设计教案、查找资源、出题、批改作业或分析学情。
              </p>
              <div className="flex flex-wrap gap-2 justify-center">
                {QUICK_PROMPTS.map(({ label, text }) => (
                  <button
                    key={label}
                    onClick={() => sendMessage(text, selectedCourseId, buildContext())}
                    className="px-4 py-2 bg-white border border-gray-200 rounded-lg text-sm text-gray-600 hover:border-indigo-300 hover:text-indigo-600 transition shadow-sm"
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg, i) => (
            <ChatMessage key={i} message={msg} onRefine={refinePlan} onSendMessage={(t) => sendMessage(t, selectedCourseId, buildContext())} onSelectVariant={selectVariant} onPublish={publishPlan} onSaveQuestions={saveQuestions} />
          ))}

          {loading && <LoadingIndicator currentAgent={currentAgent} />}

          <div ref={bottomRef} />
        </div>

        {/* Input */}
        <div className="shrink-0 border-t border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 px-6 py-3">
          <div className="max-w-4xl mx-auto mb-2">
            <PlanSelector
              courseId={selectedCourseId}
              currentPlan={teachingPlan}
              onSelect={(plan) => {
                setTeachingPlan(plan);
                setPlanId(plan?.plan_id || null);
              }}
            />
          </div>
          <div className="flex items-center gap-3 max-w-4xl mx-auto">
            <input
              ref={inputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && !e.shiftKey && handleSend()}
              placeholder="输入您的备课需求..."
              disabled={loading || !selectedCourseId}
              className="flex-1 px-4 py-2.5 border border-gray-300 dark:border-gray-600 rounded-xl focus:ring-2 focus:ring-indigo-400 focus:border-transparent outline-none text-sm bg-white dark:bg-gray-700 text-gray-900 dark:text-gray-100 disabled:bg-gray-50 dark:disabled:bg-gray-800 disabled:text-gray-400 transition"
            />
            <button
              onClick={handleSend}
              disabled={loading || !input.trim() || !selectedCourseId}
              className="w-10 h-10 bg-indigo-600 text-white rounded-xl flex items-center justify-center hover:bg-indigo-700 transition disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Send className="w-4.5 h-4.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
