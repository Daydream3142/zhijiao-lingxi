import { CheckCircle } from 'lucide-react';

export default function PlanVariantSelector({ variants, onSelect }) {
  if (!variants?.length) return null;

  const labels = ['A', 'B', 'C', 'D', 'E'];

  return (
    <div className="space-y-3 mt-2">
      <p className="text-sm font-medium text-gray-700 dark:text-gray-300">
        已生成 {variants.length} 个教学方案，请选择：
      </p>
      {variants.map((v, i) => (
        <div
          key={i}
          className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-4 hover:border-indigo-400 hover:shadow-md transition"
        >
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-2">
              <span className="w-7 h-7 bg-indigo-100 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300 rounded-full flex items-center justify-center text-sm font-bold">
                {labels[i] || i + 1}
              </span>
              <h4 className="text-sm font-semibold text-gray-800 dark:text-gray-100">
                {v.title || `方案 ${labels[i]}`}
              </h4>
            </div>
            {v.style && (
              <span className="text-xs px-2 py-0.5 bg-gray-100 dark:bg-gray-700 text-gray-500 dark:text-gray-400 rounded">
                {v.style}
              </span>
            )}
          </div>

          {v.activities?.length > 0 && (
            <ul className="text-xs text-gray-500 dark:text-gray-400 space-y-1 mb-3 pl-9">
              {v.activities.slice(0, 4).map((act, j) => (
                <li key={j} className="flex items-start gap-1.5">
                  <span className="text-gray-300 mt-0.5">•</span>
                  <span>{typeof act === 'string' ? act : act.activity || act.title || JSON.stringify(act)}</span>
                </li>
              ))}
              {v.activities.length > 4 && (
                <li className="text-gray-400">...还有 {v.activities.length - 4} 个活动</li>
              )}
            </ul>
          )}

          <button
            onClick={() => onSelect(i)}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 text-white rounded-lg text-xs font-medium hover:bg-indigo-700 transition"
          >
            <CheckCircle className="w-3.5 h-3.5" />
            选择此方案
          </button>
        </div>
      ))}
    </div>
  );
}
