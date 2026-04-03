import { useState } from 'react';
import { Clock, Target, BookOpen, ChevronDown, ChevronUp, Pencil, FileText, CheckCircle2, AlertTriangle, Lightbulb, Upload } from 'lucide-react';

const METHOD_LABELS = {
  lecture: '讲授', discussion: '讨论', case_study: '案例分析',
  group_work: '小组合作', practice: '实践', inquiry: '探究',
  flipped: '翻转课堂', demo: '演示',
};

const BLOOM_LABELS = {
  remember: '记忆', understand: '理解', apply: '应用',
  analyze: '分析', evaluate: '评价', create: '创造',
};

const BLOOM_COLORS = {
  remember: 'bg-gray-100 text-gray-700',
  understand: 'bg-blue-100 text-blue-700',
  apply: 'bg-green-100 text-green-700',
  analyze: 'bg-yellow-100 text-yellow-700',
  evaluate: 'bg-orange-100 text-orange-700',
  create: 'bg-red-100 text-red-700',
};

export default function TeachingPlanCard({ plan, onRefine, onPublish }) {
  const [expanded, setExpanded] = useState(true);
  const [refineInput, setRefineInput] = useState('');
  const [showRefine, setShowRefine] = useState(false);
  const [showSources, setShowSources] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [published, setPublished] = useState(plan?.status === 'published');

  if (!plan) return null;

  const { title, topic, objectives, activities, time_allocation, assessments, homework } = plan;

  function handleRefine() {
    if (refineInput.trim() && onRefine) {
      onRefine('general', refineInput.trim());
      setRefineInput('');
      setShowRefine(false);
    }
  }

  return (
    <div className="bg-white border border-indigo-200 rounded-xl shadow-sm overflow-hidden w-full">
      {/* Header */}
      <div
        className="flex items-center justify-between px-4 py-3 bg-indigo-50 cursor-pointer"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center gap-2">
          <BookOpen className="w-4 h-4 text-indigo-600" />
          <h3 className="font-semibold text-indigo-900 text-sm">{title || '教案'}</h3>
          {plan.version && (
            <span className="text-xs bg-indigo-200 text-indigo-700 px-1.5 py-0.5 rounded-full font-mono">
              v{plan.version}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {time_allocation && (
            <span className="flex items-center gap-1 text-xs text-indigo-600 bg-indigo-100 px-2 py-0.5 rounded-full">
              <Clock className="w-3 h-3" />
              {time_allocation.total_minutes}分钟
            </span>
          )}
          {expanded ? <ChevronUp className="w-4 h-4 text-indigo-400" /> : <ChevronDown className="w-4 h-4 text-indigo-400" />}
        </div>
      </div>

      {expanded && (
        <div className="p-4 space-y-4 text-sm">
          {/* Topic */}
          {topic && <p className="text-gray-600"><span className="font-medium text-gray-800">主题：</span>{topic}</p>}

          {/* Objectives */}
          {objectives?.length > 0 && (
            <div>
              <h4 className="font-medium text-gray-800 flex items-center gap-1.5 mb-2">
                <Target className="w-3.5 h-3.5 text-indigo-500" /> 教学目标
              </h4>
              <div className="space-y-1.5">
                {objectives.map((obj, i) => (
                  <div key={i} className="flex items-start gap-2 text-gray-600">
                    <span className={`shrink-0 text-xs px-1.5 py-0.5 rounded ${BLOOM_COLORS[obj.bloom_level] || 'bg-gray-100 text-gray-600'}`}>
                      {BLOOM_LABELS[obj.bloom_level] || obj.bloom_level}
                    </span>
                    <span>{obj.description}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Activities */}
          {activities?.length > 0 && (
            <div>
              <h4 className="font-medium text-gray-800 mb-2">教学活动</h4>
              <div className="space-y-2">
                {activities.map((act, i) => (
                  <div key={i} className="flex items-start gap-3 bg-gray-50 rounded-lg p-3">
                    <div className="shrink-0 w-6 h-6 bg-indigo-100 text-indigo-700 rounded-full flex items-center justify-center text-xs font-medium">
                      {i + 1}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 mb-0.5">
                        <span className="font-medium text-gray-800">{act.title}</span>
                        <span className="text-xs bg-blue-50 text-blue-600 px-1.5 py-0.5 rounded">
                          {METHOD_LABELS[act.method] || act.method}
                        </span>
                        <span className="text-xs text-gray-400">{act.duration_minutes}分钟</span>
                      </div>
                      {act.description && <p className="text-gray-500 text-xs">{act.description}</p>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Time allocation bar */}
          {time_allocation && (
            <div>
              <h4 className="font-medium text-gray-800 mb-2">时间分配</h4>
              <div className="flex h-3 rounded-full overflow-hidden">
                <div className="bg-blue-400" style={{ width: `${(time_allocation.lecture_minutes / time_allocation.total_minutes) * 100}%` }} title={`讲授 ${time_allocation.lecture_minutes}分`} />
                <div className="bg-green-400" style={{ width: `${(time_allocation.discussion_minutes / time_allocation.total_minutes) * 100}%` }} title={`讨论 ${time_allocation.discussion_minutes}分`} />
                <div className="bg-yellow-400" style={{ width: `${(time_allocation.practice_minutes / time_allocation.total_minutes) * 100}%` }} title={`练习 ${time_allocation.practice_minutes}分`} />
                <div className="bg-purple-400" style={{ width: `${(time_allocation.assessment_minutes / time_allocation.total_minutes) * 100}%` }} title={`评估 ${time_allocation.assessment_minutes}分`} />
              </div>
              <div className="flex gap-4 mt-1.5 text-xs text-gray-500">
                <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-blue-400" />讲授 {time_allocation.lecture_minutes}分</span>
                <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-green-400" />讨论 {time_allocation.discussion_minutes}分</span>
                <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-yellow-400" />练习 {time_allocation.practice_minutes}分</span>
                <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-purple-400" />评估 {time_allocation.assessment_minutes}分</span>
              </div>
            </div>
          )}

          {/* Assessments */}
          {assessments?.length > 0 && (
            <div>
              <h4 className="font-medium text-gray-800 mb-1">评估策略</h4>
              <ul className="space-y-1 text-gray-600 text-xs">
                {assessments.map((a, i) => (
                  <li key={i}>{a.method}：{a.description}（权重 {(a.weight * 100).toFixed(0)}%）</li>
                ))}
              </ul>
            </div>
          )}

          {/* Homework */}
          {homework && (
            <div>
              <h4 className="font-medium text-gray-800 mb-1">课后作业</h4>
              <p className="text-gray-600 text-xs">{homework}</p>
            </div>
          )}

          {/* Source References */}
          {plan.source_references?.length > 0 && (
            <div>
              <button
                onClick={() => setShowSources(!showSources)}
                className="flex items-center gap-1.5 text-xs text-gray-500 hover:text-gray-700 transition"
              >
                <FileText className="w-3.5 h-3.5" />
                查看来源 ({plan.source_references.length})
                {showSources ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
              </button>
              {showSources && (
                <div className="mt-2 space-y-1.5">
                  {plan.source_references.map((ref, i) => (
                    <div key={i} className="flex items-start gap-2 bg-gray-50 rounded-lg px-3 py-2 text-xs">
                      <span className="shrink-0 mt-0.5">
                        {ref.chunk_id === 'general_knowledge' ? (
                          <Lightbulb className="w-3.5 h-3.5 text-amber-500" />
                        ) : ref.verified ? (
                          <CheckCircle2 className="w-3.5 h-3.5 text-green-500" />
                        ) : (
                          <AlertTriangle className="w-3.5 h-3.5 text-yellow-500" />
                        )}
                      </span>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 text-gray-500">
                          <span className="font-mono text-[10px] bg-gray-200 px-1 rounded">
                            {ref.chunk_id === 'general_knowledge' ? '通用知识' : ref.chunk_id.slice(0, 8)}
                          </span>
                          <span className="text-gray-400">→ {ref.used_in}</span>
                          {!ref.verified && ref.chunk_id !== 'general_knowledge' && (
                            <span className="text-yellow-600">来源未验证</span>
                          )}
                        </div>
                        <p className="text-gray-600 mt-0.5 truncate">
                          {ref.text_excerpt.length > 30 ? ref.text_excerpt.slice(0, 30) + '...' : ref.text_excerpt}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Publish & Refine buttons */}
          <div className="pt-2 border-t border-gray-100 flex items-center gap-3">
            {onPublish && (
              <button
                onClick={async () => {
                  if (published || publishing) return;
                  setPublishing(true);
                  try {
                    await onPublish(plan.plan_id);
                    setPublished(true);
                  } catch { /* ignore */ }
                  setPublishing(false);
                }}
                disabled={published || publishing || !plan.plan_id}
                className={`flex items-center gap-1.5 text-sm transition ${
                  published
                    ? 'text-green-600 cursor-default'
                    : 'text-indigo-600 hover:text-indigo-700'
                } disabled:opacity-50`}
              >
                <Upload className="w-3.5 h-3.5" />
                {publishing ? '发布中...' : published ? '已发布' : '发布教案'}
              </button>
            )}
          </div>
          {onRefine && (
            <div>
              {showRefine ? (
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={refineInput}
                    onChange={(e) => setRefineInput(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handleRefine()}
                    className="flex-1 px-3 py-1.5 border border-gray-300 rounded-lg text-sm focus:ring-2 focus:ring-indigo-400 focus:border-transparent outline-none"
                    placeholder="输入修改指令，如：把讨论时间增加到40分钟"
                    autoFocus
                  />
                  <button onClick={handleRefine} className="px-3 py-1.5 bg-indigo-600 text-white rounded-lg text-sm hover:bg-indigo-700 transition">
                    修改
                  </button>
                  <button onClick={() => setShowRefine(false)} className="px-3 py-1.5 text-gray-500 hover:text-gray-700 text-sm">
                    取消
                  </button>
                </div>
              ) : (
                <button
                  onClick={() => setShowRefine(true)}
                  className="flex items-center gap-1.5 text-sm text-indigo-600 hover:text-indigo-700 transition"
                >
                  <Pencil className="w-3.5 h-3.5" /> 精调教案
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
