import { Loader2 } from 'lucide-react';

const AGENT_LABELS = {
  orchestrator: '正在分析意图...',
  lesson_plan: '正在识别为教学设计...',
  find_resource: '正在查找资源...',
  teaching_design: '正在生成教案...',
  resource: '正在推荐资源...',
  chat: '正在回复...',
  question: '正在出题...',
  grading: '正在批改...',
  analytics: '正在分析学情...',
};

export default function LoadingIndicator({ currentAgent }) {
  const label = AGENT_LABELS[currentAgent] || '处理中...';

  return (
    <div className="flex items-center gap-3 px-4 py-3">
      <div className="w-8 h-8 bg-indigo-100 rounded-full flex items-center justify-center">
        <Loader2 className="w-4 h-4 text-indigo-600 animate-spin" />
      </div>
      <div className="bg-white border border-gray-200 rounded-2xl rounded-bl-md px-4 py-2.5 shadow-sm">
        <span className="text-sm text-gray-600">{label}</span>
        <span className="inline-flex ml-1 gap-0.5">
          <span className="loading-dot w-1 h-1 bg-gray-400 rounded-full inline-block" />
          <span className="loading-dot w-1 h-1 bg-gray-400 rounded-full inline-block" />
          <span className="loading-dot w-1 h-1 bg-gray-400 rounded-full inline-block" />
        </span>
      </div>
    </div>
  );
}
