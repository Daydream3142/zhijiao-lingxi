import { useState } from 'react';
import { ChevronDown, ChevronUp, CheckCircle, HelpCircle, FileText, PenTool, Save } from 'lucide-react';

const TYPE_LABELS = { choice: '选择题', fill: '填空题', short_answer: '简答题', essay: '论述题' };
const DIFF_STYLES = {
  easy: 'bg-green-100 text-green-700',
  medium: 'bg-yellow-100 text-yellow-700',
  hard: 'bg-red-100 text-red-700',
};
const DIFF_LABELS = { easy: '易', medium: '中', hard: '难' };
const BLOOM_LABELS = {
  remember: '记忆', understand: '理解', apply: '应用',
  analyze: '分析', evaluate: '评价', create: '创造',
};

function QuestionItem({ q, index }) {
  const [showAnswer, setShowAnswer] = useState(false);

  return (
    <div className="border border-gray-200 rounded-lg p-4">
      <div className="flex items-start gap-3">
        <span className="shrink-0 w-7 h-7 bg-indigo-100 text-indigo-700 rounded-full flex items-center justify-center text-xs font-semibold">
          {index + 1}
        </span>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-2 flex-wrap">
            <span className="text-xs bg-indigo-50 text-indigo-600 px-1.5 py-0.5 rounded">
              {TYPE_LABELS[q.type] || q.type}
            </span>
            <span className={`text-xs px-1.5 py-0.5 rounded ${DIFF_STYLES[q.difficulty] || ''}`}>
              {DIFF_LABELS[q.difficulty] || q.difficulty}
            </span>
            {q.bloom_level && (
              <span className="text-xs bg-gray-100 text-gray-600 px-1.5 py-0.5 rounded">
                {BLOOM_LABELS[q.bloom_level] || q.bloom_level}
              </span>
            )}
            <span className="text-xs text-gray-400 ml-auto">{q.score} 分</span>
          </div>

          <p className="text-sm text-gray-800 mb-2 whitespace-pre-wrap">{q.stem}</p>

          {q.options?.length > 0 && (
            <div className="space-y-1 mb-2">
              {q.options.map((opt, oi) => (
                <p key={oi} className="text-sm text-gray-600 pl-2">{opt}</p>
              ))}
            </div>
          )}

          <button
            onClick={() => setShowAnswer(!showAnswer)}
            className="text-xs text-indigo-600 hover:text-indigo-700 flex items-center gap-1"
          >
            {showAnswer ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
            {showAnswer ? '收起答案' : '查看答案'}
          </button>

          {showAnswer && (
            <div className="mt-2 p-3 bg-gray-50 rounded-lg text-sm space-y-1">
              <p className="text-gray-800"><span className="font-medium">答案：</span>{q.answer}</p>
              {q.explanation && (
                <p className="text-gray-500"><span className="font-medium text-gray-600">解析：</span>{q.explanation}</p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function QuestionSetCard({ questionSet, onSave }) {
  const [expanded, setExpanded] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  if (!questionSet) return null;

  const { questions = [], total_score, coverage_rate, knowledge_point_ids = [] } = questionSet;

  // Count by type
  const typeCounts = {};
  questions.forEach((q) => {
    const label = TYPE_LABELS[q.type] || q.type;
    typeCounts[label] = (typeCounts[label] || 0) + 1;
  });
  const typeSummary = Object.entries(typeCounts).map(([t, c]) => `${t} ${c} 题`).join('、');

  return (
    <div className="bg-white border border-amber-200 rounded-xl shadow-sm overflow-hidden w-full">
      <div
        className="flex items-center justify-between px-4 py-3 bg-amber-50 cursor-pointer"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center gap-2">
          <PenTool className="w-4 h-4 text-amber-600" />
          <h3 className="font-semibold text-amber-900 text-sm">
            试题集（{questions.length} 题，共 {total_score} 分）
          </h3>
        </div>
        <div className="flex items-center gap-2">
          {coverage_rate > 0 && (
            <span className="text-xs bg-amber-100 text-amber-700 px-2 py-0.5 rounded-full">
              覆盖率 {(coverage_rate * 100).toFixed(0)}%
            </span>
          )}
          {expanded ? <ChevronUp className="w-4 h-4 text-amber-400" /> : <ChevronDown className="w-4 h-4 text-amber-400" />}
        </div>
      </div>

      {expanded && (
        <div className="p-4 space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-xs text-gray-500">{typeSummary}</p>
            {onSave && (
              <button
                onClick={async () => {
                  if (saved || saving) return;
                  setSaving(true);
                  try {
                    await onSave(questionSet);
                    setSaved(true);
                  } catch (err) { alert(err?.message || '保存失败'); }
                  setSaving(false);
                }}
                disabled={saved || saving}
                className={`flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-lg transition ${
                  saved
                    ? 'bg-green-50 text-green-600 cursor-default'
                    : 'bg-amber-50 text-amber-700 hover:bg-amber-100'
                } disabled:opacity-50`}
              >
                <Save className="w-3 h-3" />
                {saving ? '保存中...' : saved ? '已保存' : '保存入库'}
              </button>
            )}
          </div>
          {questions.map((q, i) => (
            <QuestionItem key={q.question_id || i} q={q} index={i} />
          ))}
        </div>
      )}
    </div>
  );
}
