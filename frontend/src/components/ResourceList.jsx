import { FileText, Video, Image, FileAudio, Presentation, File, Star, ExternalLink } from 'lucide-react';
import { getResourcePreviewUrl } from '../api/resourceService';

const TYPE_ICONS = {
  text: FileText,
  document: FileText,
  video: Video,
  image: Image,
  audio: FileAudio,
  ppt: Presentation,
};

const DIFFICULTY_LABELS = {
  easy: { text: '基础', color: 'bg-green-100 text-green-700' },
  medium: { text: '中等', color: 'bg-yellow-100 text-yellow-700' },
  hard: { text: '进阶', color: 'bg-red-100 text-red-700' },
};

function handleResourceClick(res) {
  if (res.source_url) {
    window.open(res.source_url, '_blank');
  } else if (res.has_local_file) {
    const previewUrl = getResourcePreviewUrl(res.resource_id);
    window.open(previewUrl, '_blank');
  }
}

export default function ResourceList({ resources }) {
  if (!resources?.length) return null;

  return (
    <div className="bg-white border border-emerald-200 rounded-xl shadow-sm overflow-hidden w-full">
      <div className="px-4 py-3 bg-emerald-50">
        <h3 className="font-semibold text-emerald-900 text-sm">
          推荐资源（{resources.length} 条）
        </h3>
      </div>
      <div className="divide-y divide-gray-100">
        {resources.map((res, i) => {
          const Icon = TYPE_ICONS[res.resource_type] || File;
          const diff = DIFFICULTY_LABELS[res.difficulty] || DIFFICULTY_LABELS.medium;
          const hasLink = !!(res.source_url || res.has_local_file);

          return (
            <div key={res.resource_id || i} className="px-4 py-3 hover:bg-gray-50 transition-colors">
              <div className="flex items-start gap-3">
                <div className="w-8 h-8 bg-emerald-100 rounded-lg flex items-center justify-center shrink-0">
                  <Icon className="w-4 h-4 text-emerald-600" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-0.5">
                    <span className="font-medium text-gray-800 text-sm truncate">
                      {res.title || res.resource_id}
                    </span>
                    {res.format && (
                      <span className="text-xs text-gray-400 uppercase">{res.format}</span>
                    )}
                    <span className={`text-xs px-1.5 py-0.5 rounded ${diff.color}`}>
                      {diff.text}
                    </span>
                    {res.origin === 'textbook' && <span className="text-xs px-1.5 py-0.5 rounded bg-blue-100 text-blue-700">教材</span>}
                    {res.origin === 'teacher_upload' && <span className="text-xs px-1.5 py-0.5 rounded bg-purple-100 text-purple-700">上传</span>}
                    {(res.origin === 'web_search' || res.origin === 'web_saved') && <span className="text-xs px-1.5 py-0.5 rounded bg-orange-100 text-orange-700">网络</span>}
                    {res.origin === 'preset' && <span className="text-xs px-1.5 py-0.5 rounded bg-teal-100 text-teal-700">预置</span>}
                  </div>
                  {res.match_reason && (
                    <p className="text-xs text-gray-500 mb-1">{res.match_reason}</p>
                  )}
                  <div className="flex items-center gap-3 text-xs text-gray-400">
                    {res.relevance_score > 0 && (
                      <span>相关度 {(res.relevance_score * 100).toFixed(0)}%</span>
                    )}
                    {res.rating > 0 && (
                      <span className="flex items-center gap-0.5">
                        <Star className="w-3 h-3 text-yellow-400 fill-yellow-400" />
                        {res.rating.toFixed(1)}
                      </span>
                    )}
                    {res.source && <span>来源: {res.source}</span>}
                  </div>
                </div>
                <button
                  onClick={() => handleResourceClick(res)}
                  disabled={!hasLink}
                  className={`shrink-0 transition ${
                    hasLink
                      ? 'text-gray-400 hover:text-indigo-600 cursor-pointer'
                      : 'text-gray-200 cursor-not-allowed'
                  }`}
                  title={hasLink ? (res.source_url ? '打开外部链接' : '预览资源') : '暂无可用链接'}
                >
                  <ExternalLink className="w-4 h-4" />
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
