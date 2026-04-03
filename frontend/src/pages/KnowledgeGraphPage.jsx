import { useState, useEffect } from 'react';
import { Share2, BookOpen, Upload, Trash2, Loader2, ChevronDown, ChevronRight } from 'lucide-react';
import { useCourse } from '../context/CourseContext';
import {
  buildKnowledgeGraph,
  getTopics,
  getRelationships,
  getTextbooks,
  deleteTextbook,
} from '../api/knowledgeGraphService';

export default function KnowledgeGraphPage() {
  const { courses, selectedCourseId, setSelectedCourseId } = useCourse();

  const [activeTab, setActiveTab] = useState('textbooks');
  const [textbooks, setTextbooks] = useState([]);
  const [topics, setTopics] = useState([]);
  const [relationships, setRelationships] = useState([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [expandedChapters, setExpandedChapters] = useState(new Set());

  useEffect(() => {
    if (!selectedCourseId) return;
    setLoading(true);
    Promise.all([
      getTextbooks(selectedCourseId).catch(() => []),
      getTopics(selectedCourseId).catch(() => []),
      getRelationships(selectedCourseId).catch(() => []),
    ]).then(([tb, tp, rel]) => {
      setTextbooks(tb || []);
      setTopics(tp || []);
      setRelationships(rel || []);
    }).finally(() => setLoading(false));
  }, [selectedCourseId]);

  async function handleUpload(e) {
    const file = e.target.files?.[0];
    if (!file || !selectedCourseId) return;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('course_id', selectedCourseId);
      await buildKnowledgeGraph(formData);
      const [tb, tp, rel] = await Promise.all([
        getTextbooks(selectedCourseId).catch(() => []),
        getTopics(selectedCourseId).catch(() => []),
        getRelationships(selectedCourseId).catch(() => []),
      ]);
      setTextbooks(tb || []);
      setTopics(tp || []);
      setRelationships(rel || []);
    } catch { /* ignore */ }
    finally {
      setUploading(false);
      e.target.value = '';
    }
  }

  async function handleDeleteTextbook(tbId) {
    if (!window.confirm('确定删除该教材？')) return;
    try {
      await deleteTextbook(tbId);
      setTextbooks((prev) => prev.filter((t) => (t.textbook_id || t.id) !== tbId));
    } catch { /* ignore */ }
  }

  function toggleChapter(ch) {
    setExpandedChapters((prev) => {
      const next = new Set(prev);
      if (next.has(ch)) next.delete(ch);
      else next.add(ch);
      return next;
    });
  }

  // Group topics by chapter
  const topicsByChapter = {};
  topics.forEach((t) => {
    const ch = t.chapter || t.chapter_title || '未分类';
    if (!topicsByChapter[ch]) topicsByChapter[ch] = [];
    topicsByChapter[ch].push(t);
  });

  const tabs = [
    { key: 'textbooks', label: '教材管理' },
    { key: 'topics', label: '知识点' },
    { key: 'relationships', label: '知识关系' },
  ];

  return (
    <div className="flex-1 overflow-y-auto bg-gray-50 dark:bg-gray-900 p-6">
      {/* Header */}
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-4 mb-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <Share2 className="w-5 h-5 text-indigo-600" />
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">知识图谱</h2>
          </div>
          <select
            value={selectedCourseId}
            onChange={(e) => setSelectedCourseId(e.target.value)}
            className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 w-48"
          >
            <option value="">选择课程</option>
            {courses.map((c) => (
              <option key={c.course_id} value={c.course_id}>{c.course_name}</option>
            ))}
          </select>
        </div>

        {/* Tabs */}
        <div className="flex gap-1">
          {tabs.map((tab) => (
            <button
              key={tab.key}
              onClick={() => setActiveTab(tab.key)}
              className={`px-4 py-2 text-sm font-medium rounded-lg transition ${
                activeTab === tab.key
                  ? 'bg-indigo-100 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300'
                  : 'text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {!selectedCourseId ? (
        <div className="text-center py-20">
          <Share2 className="w-12 h-12 text-gray-300 dark:text-gray-600 mx-auto mb-3" />
          <p className="text-sm text-gray-400">请先选择课程</p>
        </div>
      ) : loading ? (
        <div className="flex justify-center py-16">
          <Loader2 className="w-6 h-6 animate-spin text-indigo-500" />
        </div>
      ) : (
        <>
          {/* Textbooks tab */}
          {activeTab === 'textbooks' && (
            <div className="space-y-4">
              <div className="flex justify-end">
                <label className="flex items-center gap-1.5 px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition cursor-pointer">
                  {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                  {uploading ? '上传中...' : '上传教材'}
                  <input type="file" hidden accept=".pdf,.docx,.txt" onChange={handleUpload} disabled={uploading} />
                </label>
              </div>

              {textbooks.length === 0 ? (
                <p className="text-sm text-gray-400 text-center py-8">暂无教材，请上传教材触发知识图谱构建</p>
              ) : (
                <div className="space-y-3">
                  {textbooks.map((tb) => {
                    const tbId = tb.textbook_id || tb.id;
                    return (
                      <div key={tbId} className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4 flex items-center justify-between">
                        <div className="flex items-center gap-3 min-w-0">
                          <BookOpen className="w-5 h-5 text-indigo-500 shrink-0" />
                          <div className="min-w-0">
                            <p className="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">
                              {tb.filename || tb.title || '未知文件'}
                            </p>
                            <div className="flex items-center gap-3 mt-0.5 text-xs text-gray-400">
                              <span>{tb.status || '已处理'}</span>
                              <span>{tb.topic_count || 0} 个知识点</span>
                              {tb.created_at && <span>{new Date(tb.created_at).toLocaleDateString('zh-CN')}</span>}
                            </div>
                          </div>
                        </div>
                        <button
                          onClick={() => handleDeleteTextbook(tbId)}
                          className="p-1.5 text-gray-400 hover:text-red-500 transition"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Topics tab */}
          {activeTab === 'topics' && (
            <div className="space-y-3">
              {Object.keys(topicsByChapter).length === 0 ? (
                <p className="text-sm text-gray-400 text-center py-8">暂无知识点数据</p>
              ) : (
                Object.entries(topicsByChapter).map(([chapter, items]) => {
                  const isExpanded = expandedChapters.has(chapter);
                  return (
                    <div key={chapter} className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden">
                      <button
                        onClick={() => toggleChapter(chapter)}
                        className="w-full flex items-center gap-2 px-4 py-3 hover:bg-gray-50 dark:hover:bg-gray-700/50 transition"
                      >
                        {isExpanded ? <ChevronDown className="w-4 h-4 text-gray-400" /> : <ChevronRight className="w-4 h-4 text-gray-400" />}
                        <span className="text-sm font-semibold text-gray-800 dark:text-gray-100">{chapter}</span>
                        <span className="text-xs text-gray-400 ml-auto">{items.length} 个知识点</span>
                      </button>
                      {isExpanded && (
                        <div className="border-t border-gray-100 dark:border-gray-700 divide-y divide-gray-50 dark:divide-gray-700/50">
                          {items.map((t, i) => (
                            <div key={t.topic_id || i} className="px-4 py-3 pl-10">
                              <p className="text-sm font-medium text-gray-700 dark:text-gray-200">{t.title || t.name}</p>
                              <div className="flex items-center gap-3 mt-1 text-xs text-gray-400">
                                {t.difficulty && <span>难度: {t.difficulty}</span>}
                                {t.bloom_level && <span>Bloom: {t.bloom_level}</span>}
                                {t.keywords?.length > 0 && (
                                  <span className="truncate">{t.keywords.join(', ')}</span>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          )}

          {/* Relationships tab */}
          {activeTab === 'relationships' && (
            <div className="space-y-2">
              {relationships.length === 0 ? (
                <p className="text-sm text-gray-400 text-center py-8">暂无知识关系数据</p>
              ) : (
                relationships.map((rel, i) => (
                  <div key={i} className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg px-4 py-3 flex items-center gap-3">
                    <span className="text-sm font-medium text-indigo-600 dark:text-indigo-400 shrink-0">
                      {rel.from_title || rel.source}
                    </span>
                    <span className="text-xs px-2 py-0.5 bg-gray-100 dark:bg-gray-700 text-gray-500 rounded">
                      {rel.relation || rel.relationship_type || '→'}
                    </span>
                    <span className="text-sm font-medium text-emerald-600 dark:text-emerald-400 shrink-0">
                      {rel.to_title || rel.target}
                    </span>
                    {rel.reason && (
                      <span className="text-xs text-gray-400 ml-auto truncate max-w-[200px]">
                        ({rel.reason})
                      </span>
                    )}
                  </div>
                ))
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
