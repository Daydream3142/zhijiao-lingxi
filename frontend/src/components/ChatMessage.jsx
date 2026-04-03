import { User, Bot } from 'lucide-react';
import TeachingPlanCard from './TeachingPlanCard';
import ResourceList from './ResourceList';
import QuestionSetCard from './QuestionSetCard';
import GradingResultCard from './GradingResultCard';
import AnalyticsCharts from './AnalyticsCharts';
import PlanVariantSelector from './PlanVariantSelector';

function parseOptions(content) {
  if (!content) return [];
  const matches = [...content.matchAll(/^\d+[.\、]\s*(.+)$/gm)];
  return matches.length >= 2 ? matches.map((m) => m[1].trim()) : [];
}

export default function ChatMessage({ message, onRefine, onSendMessage, onSelectVariant, onPublish, onSaveQuestions }) {
  const isUser = message.role === 'user';
  const options = !isUser ? parseOptions(message.content) : [];

  return (
    <div className={`flex gap-3 ${isUser ? 'justify-end' : 'justify-start'}`}>
      {!isUser && (
        <div className="w-8 h-8 bg-indigo-100 rounded-full flex items-center justify-center shrink-0 mt-1">
          <Bot className="w-4.5 h-4.5 text-indigo-600" />
        </div>
      )}

      <div className={`max-w-[75%] space-y-3 ${isUser ? 'items-end' : 'items-start'}`}>
        {/* Text bubble */}
        <div
          className={`px-4 py-2.5 rounded-2xl text-sm leading-relaxed ${
            isUser
              ? 'bg-indigo-600 text-white rounded-br-md'
              : 'bg-white text-gray-800 border border-gray-200 rounded-bl-md shadow-sm'
          }`}
        >
          {message.content}
        </div>

        {/* Clarify option buttons */}
        {options.length > 0 && onSendMessage && (
          <div className="flex flex-wrap gap-2">
            {options.map((opt, i) => (
              <button
                key={i}
                onClick={() => onSendMessage(opt)}
                className="px-3 py-1.5 border border-indigo-200 text-indigo-600 rounded-lg text-sm hover:bg-indigo-50 transition"
              >
                {opt}
              </button>
            ))}
          </div>
        )}

        {/* Plan variant selector */}
        {!isUser && message.planVariants?.length > 0 && !message.teachingPlan && onSelectVariant && (
          <PlanVariantSelector variants={message.planVariants} onSelect={onSelectVariant} />
        )}

        {/* Teaching plan card */}
        {!isUser && message.teachingPlan && (
          <TeachingPlanCard plan={message.teachingPlan} onRefine={onRefine} onPublish={onPublish} />
        )}

        {/* Resource list */}
        {!isUser && message.resources?.length > 0 && (
          <ResourceList resources={message.resources} />
        )}

        {/* Question set card */}
        {!isUser && message.questionSet && (
          <QuestionSetCard questionSet={message.questionSet} onSave={onSaveQuestions} />
        )}

        {/* Grading result card */}
        {!isUser && message.gradingResult && (
          <GradingResultCard gradingResult={message.gradingResult} />
        )}

        {/* Analytics report charts */}
        {!isUser && message.analyticsReport && (
          <AnalyticsCharts report={message.analyticsReport} />
        )}
      </div>

      {isUser && (
        <div className="w-8 h-8 bg-gray-200 rounded-full flex items-center justify-center shrink-0 mt-1">
          <User className="w-4.5 h-4.5 text-gray-600" />
        </div>
      )}
    </div>
  );
}
