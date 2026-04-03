import { useState, useEffect, useRef } from 'react';
import { BookOpen, ChevronDown, X } from 'lucide-react';
import { get } from '../api/client';

export default function PlanSelector({ courseId, currentPlan, onSelect }) {
  const [plans, setPlans] = useState([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!courseId) return;
    setLoading(true);
    get(`/teaching-design/plans?limit=20`)
      .then((res) => setPlans(Array.isArray(res.data) ? res.data : []))
      .catch(() => setPlans([]))
      .finally(() => setLoading(false));
  }, [courseId]);

  // Close on outside click
  useEffect(() => {
    function handleClick(e) {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    }
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  if (!courseId) return null;

  return (
    <div className="relative inline-block" ref={ref}>
      <div className="flex items-center gap-2">
        {currentPlan && (
          <span className="flex items-center gap-1.5 text-xs bg-indigo-50 text-indigo-700 px-2.5 py-1 rounded-lg">
            <BookOpen className="w-3 h-3" />
            <span className="max-w-[200px] truncate">{currentPlan.title || '当前教案'}</span>
            <button
              onClick={() => onSelect(null)}
              className="ml-0.5 hover:text-red-500 transition"
              title="取消教案参考"
            >
              <X className="w-3 h-3" />
            </button>
          </span>
        )}
        <button
          onClick={() => setOpen(!open)}
          className="flex items-center gap-1 text-xs text-gray-500 hover:text-indigo-600 transition px-2 py-1 rounded-lg hover:bg-gray-50"
        >
          <BookOpen className="w-3.5 h-3.5" />
          {currentPlan ? '切换教案' : '选择教案'}
          <ChevronDown className={`w-3 h-3 transition ${open ? 'rotate-180' : ''}`} />
        </button>
      </div>

      {open && (
        <div className="absolute bottom-full left-0 mb-1 w-80 bg-white border border-gray-200 rounded-xl shadow-lg z-50 max-h-64 overflow-y-auto">
          {loading && <p className="text-xs text-gray-400 text-center py-4">加载中...</p>}
          {!loading && plans.length === 0 && (
            <p className="text-xs text-gray-400 text-center py-4">暂无已保存教案</p>
          )}
          {plans.map((p) => (
            <button
              key={p.plan_id}
              onClick={() => {
                onSelect(p);
                setOpen(false);
              }}
              className={`w-full text-left px-4 py-2.5 hover:bg-indigo-50 transition border-b border-gray-50 last:border-b-0 ${
                currentPlan?.plan_id === p.plan_id ? 'bg-indigo-50' : ''
              }`}
            >
              <p className="text-sm font-medium text-gray-800 truncate">{p.title || '未命名教案'}</p>
              <div className="flex items-center gap-2 mt-0.5">
                {p.chapter && <span className="text-xs text-gray-400">{p.chapter}</span>}
                {p.status && (
                  <span className={`text-xs px-1.5 py-0.5 rounded ${
                    p.status === 'published' ? 'bg-green-50 text-green-600' : 'bg-gray-100 text-gray-500'
                  }`}>
                    {p.status === 'published' ? '已发布' : '草稿'}
                  </span>
                )}
                {p.created_at && (
                  <span className="text-xs text-gray-300 ml-auto">
                    {new Date(p.created_at).toLocaleDateString()}
                  </span>
                )}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
