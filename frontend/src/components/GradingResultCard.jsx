import { useState } from 'react';
import { ChevronDown, ChevronUp, CheckCircle, XCircle, AlertTriangle, ClipboardCheck } from 'lucide-react';

const TYPE_LABELS = { choice: '选择题', fill: '填空题', short_answer: '简答题', essay: '论述题' };

function GradingItem({ item, index }) {
  const [expanded, setExpanded] = useState(false);
  const isCorrect = item.is_correct;
  const needsReview = item.needs_review;

  return (
    <div className={`border rounded-lg p-3 ${needsReview ? 'border-yellow-300 bg-yellow-50/50' : isCorrect ? 'border-green-200' : 'border-red-200'}`}>
      <div className="flex items-center gap-3 cursor-pointer" onClick={() => setExpanded(!expanded)}>
        <span className="shrink-0">
          {needsReview ? (
            <AlertTriangle className="w-4.5 h-4.5 text-yellow-500" />
          ) : isCorrect ? (
            <CheckCircle className="w-4.5 h-4.5 text-green-500" />
          ) : (
            <XCircle className="w-4.5 h-4.5 text-red-500" />
          )}
        </span>
        <span className="text-sm font-medium text-gray-800 flex-1">
          第 {index + 1} 题
          <span className="ml-2 text-xs text-gray-400">
            {TYPE_LABELS[item.question_type] || item.question_type}
          </span>
        </span>
        <span className="text-sm font-semibold text-gray-700">
          {item.score ?? item.score_given} / {item.max_score}
        </span>
        {item.grading_passes >= 2 && (
          <span className="text-xs bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 px-1.5 py-0.5 rounded">经过复审</span>
        )}
        {needsReview && (
          <span className="text-xs bg-yellow-200 text-yellow-800 px-1.5 py-0.5 rounded">需复核</span>
        )}
        {expanded ? <ChevronUp className="w-3.5 h-3.5 text-gray-400" /> : <ChevronDown className="w-3.5 h-3.5 text-gray-400" />}
      </div>

      {expanded && (
        <div className="mt-3 pl-7 space-y-2 text-sm">
          <p className="text-gray-600"><span className="font-medium text-gray-700">学生答案：</span>{item.student_answer || '（未作答）'}</p>
          <p className="text-gray-600"><span className="font-medium text-gray-700">正确答案：</span>{item.correct_answer}</p>
          {(item.student_feedback || item.feedback) && <p className="text-gray-500"><span className="font-medium text-gray-600">反馈：</span>{item.student_feedback || item.feedback}</p>}
          {item.confidence != null && (
            <p className="text-xs text-gray-400">置信度：{(item.confidence * 100).toFixed(0)}%</p>
          )}
          {item.dimension_scores && (
            <div className="grid grid-cols-2 gap-2 mt-1">
              {Object.entries(item.dimension_scores).map(([dim, score]) => (
                <div key={dim} className="flex items-center gap-2">
                  <span className="text-xs text-gray-500 w-12">{dim}</span>
                  <div className="flex-1 bg-gray-200 rounded-full h-1.5">
                    <div className="bg-indigo-400 h-1.5 rounded-full" style={{ width: `${score * 100}%` }} />
                  </div>
                  <span className="text-xs text-gray-400">{(score * 100).toFixed(0)}%</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function GradingResultCard({ gradingResult }) {
  const [expanded, setExpanded] = useState(true);

  if (!gradingResult) return null;

  const { results = [], total_score, max_total_score, accuracy_rate, needs_review_count } = gradingResult;

  return (
    <div className="bg-white border border-violet-200 rounded-xl shadow-sm overflow-hidden w-full">
      <div
        className="flex items-center justify-between px-4 py-3 bg-violet-50 cursor-pointer"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center gap-2">
          <ClipboardCheck className="w-4 h-4 text-violet-600" />
          <h3 className="font-semibold text-violet-900 text-sm">
            批改结果（{total_score}/{max_total_score} 分，正确率 {((accuracy_rate || 0) * 100).toFixed(0)}%）
          </h3>
        </div>
        <div className="flex items-center gap-2">
          {needs_review_count > 0 && (
            <span className="text-xs bg-yellow-200 text-yellow-800 px-2 py-0.5 rounded-full">
              {needs_review_count} 题需复核
            </span>
          )}
          {expanded ? <ChevronUp className="w-4 h-4 text-violet-400" /> : <ChevronDown className="w-4 h-4 text-violet-400" />}
        </div>
      </div>

      {expanded && (
        <div className="p-4 space-y-2">
          {results.map((item, i) => (
            <GradingItem key={item.question_id || i} item={item} index={i} />
          ))}
        </div>
      )}
    </div>
  );
}
