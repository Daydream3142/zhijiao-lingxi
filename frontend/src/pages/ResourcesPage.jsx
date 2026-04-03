import { useState, useEffect, useRef, useCallback } from 'react';
import {
  Search,
  Heart,
  Loader2,
  Play,
  Pause,
  X,
  FileText,
  Image,
  Video,
  Music,
  Presentation,
  Bot,
  Send,
  MessageCircle,
  Upload,
  Download,
} from 'lucide-react';
import { useCourse } from '../context/CourseContext';
import { postSSE } from '../api/client';
import { getResourcePreviewUrl, downloadResource } from '../api/resourceService';

const TYPE_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'video', label: '视频' },
  { value: 'image', label: '图片' },
  { value: 'audio', label: '音频' },
  { value: 'document', label: '文档' },
  { value: 'ppt', label: 'PPT' },
];

const SPEED_OPTIONS = [0.5, 1.0, 1.5, 2.0];

/* ---------- type-based gradient helpers ---------- */
function typeGradient(type) {
  const t = (type || '').toLowerCase();
  if (t.includes('video')) return 'from-indigo-500 to-purple-600';
  if (t.includes('audio')) return 'from-orange-400 to-pink-500';
  if (t.includes('image')) return 'from-emerald-400 to-teal-500';
  if (t.includes('ppt') || t.includes('presentation')) return 'from-amber-400 to-orange-500';
  return 'from-blue-400 to-cyan-500'; // document / default
}

function typeIcon(type, className = 'w-8 h-8') {
  const t = (type || '').toLowerCase();
  if (t.includes('video')) return <Video className={className} />;
  if (t.includes('audio')) return <Music className={className} />;
  if (t.includes('image')) return <Image className={className} />;
  if (t.includes('ppt') || t.includes('presentation')) return <Presentation className={className} />;
  return <FileText className={className} />;
}

function typeLabel(type) {
  const t = (type || '').toLowerCase();
  if (t.includes('video')) return '视频';
  if (t.includes('audio')) return '音频';
  if (t.includes('image')) return '图片';
  if (t.includes('ppt') || t.includes('presentation')) return 'PPT';
  if (t.includes('doc') || t.includes('pdf')) return '文档';
  return '文档';
}

/* ---------- Inline Audio Player ---------- */
function AudioPlayer({ resource }) {
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(resource.duration || 180);
  const [playbackRate, setPlaybackRate] = useState(1.0);
  const timerRef = useRef(null);

  const tick = useCallback(() => {
    setCurrentTime((prev) => {
      const next = prev + 0.25 * playbackRate;
      if (next >= duration) {
        setPlaying(false);
        clearInterval(timerRef.current);
        setProgress(100);
        return duration;
      }
      setProgress((next / duration) * 100);
      return next;
    });
  }, [duration, playbackRate]);

  useEffect(() => {
    if (playing) {
      timerRef.current = setInterval(tick, 250);
    } else {
      clearInterval(timerRef.current);
    }
    return () => clearInterval(timerRef.current);
  }, [playing, tick]);

  function togglePlay() {
    if (currentTime >= duration) {
      setCurrentTime(0);
      setProgress(0);
    }
    setPlaying((p) => !p);
  }

  function fmt(sec) {
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
  }

  function handleBarClick(e) {
    const rect = e.currentTarget.getBoundingClientRect();
    const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const t = pct * duration;
    setCurrentTime(t);
    setProgress(pct * 100);
  }

  return (
    <div className="bg-gradient-to-br from-orange-400 to-pink-500 rounded-t-xl p-4 text-white">
      <div className="flex items-center gap-3 mb-3">
        <button
          onClick={togglePlay}
          className="w-10 h-10 rounded-full bg-white/20 backdrop-blur flex items-center justify-center hover:bg-white/30 transition"
        >
          {playing ? <Pause className="w-5 h-5" /> : <Play className="w-5 h-5 ml-0.5" />}
        </button>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium truncate">{resource.title || '音频资源'}</p>
          <p className="text-xs text-white/70">{resource.source || '教学音频'}</p>
        </div>
      </div>

      {/* Progress bar */}
      <div
        className="h-1.5 bg-white/20 rounded-full cursor-pointer mb-2"
        onClick={handleBarClick}
      >
        <div
          className="h-full bg-white rounded-full transition-all duration-200"
          style={{ width: `${progress}%` }}
        />
      </div>

      <div className="flex items-center justify-between text-xs text-white/80">
        <span>{fmt(currentTime)}</span>
        <div className="flex items-center gap-1.5">
          {SPEED_OPTIONS.map((s) => (
            <button
              key={s}
              onClick={() => setPlaybackRate(s)}
              className={`px-1.5 py-0.5 rounded text-[11px] transition ${
                playbackRate === s
                  ? 'bg-white/30 text-white font-semibold'
                  : 'text-white/60 hover:text-white'
              }`}
            >
              {s}x
            </button>
          ))}
        </div>
        <span>{fmt(duration)}</span>
      </div>
    </div>
  );
}

/* ---------- Resource Card ---------- */
function ResourceCard({ resource, onToggleFavorite, favoriteIds, onPreview }) {
  const rType = (resource.resource_type || resource.format || '').toLowerCase();
  const isVideo = rType.includes('video');
  const isAudio = rType.includes('audio');
  const isImage = rType.includes('image');
  const isFav = favoriteIds.has(resource.resource_id);

  return (
    <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden hover:shadow-lg transition-shadow group">
      {/* Thumbnail area */}
      {isAudio ? (
        <AudioPlayer resource={resource} />
      ) : (
        <div
          className={`relative h-40 bg-gradient-to-br ${typeGradient(rType)} flex items-center justify-center cursor-pointer`}
          onClick={() => onPreview(resource)}
        >
          {isImage && resource.thumbnail_url ? (
            <img
              src={resource.thumbnail_url}
              alt={resource.title}
              className="w-full h-full object-cover"
            />
          ) : (
            <div className="text-white/80">{typeIcon(rType, 'w-12 h-12')}</div>
          )}
          {/* Type badge */}
          <span className="absolute top-3 left-3 px-2 py-0.5 bg-black/30 backdrop-blur rounded text-xs text-white font-medium">
            {typeLabel(rType)}
          </span>
          {/* Play icon for video */}
          {isVideo && (
            <div className="absolute inset-0 flex items-center justify-center">
              <div className="w-12 h-12 rounded-full bg-white/20 backdrop-blur flex items-center justify-center group-hover:bg-white/30 transition">
                <Play className="w-6 h-6 text-white ml-0.5" />
              </div>
            </div>
          )}
        </div>
      )}

      {/* Info */}
      <div className="p-4">
        <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 line-clamp-1 mb-1">
          {resource.title || '未命名资源'}
        </h3>
        <p className="text-xs text-gray-500 dark:text-gray-400 line-clamp-2 mb-3 min-h-[2.5rem]">
          {resource.description || '暂无描述'}
        </p>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs text-gray-400">
            {resource.source && (
              <span className="px-2 py-0.5 bg-gray-100 dark:bg-gray-700 rounded">
                {resource.source}
              </span>
            )}
            {resource.duration && <span>{Math.floor(resource.duration / 60)}分钟</span>}
            {resource.file_size && <span>{(resource.file_size / 1024 / 1024).toFixed(1)}MB</span>}
          </div>
          <button
            onClick={() => onToggleFavorite(resource.resource_id)}
            className="shrink-0 transition hover:scale-110"
          >
            <Heart
              className={`w-5 h-5 transition ${
                isFav
                  ? 'text-red-500 fill-red-500'
                  : 'text-gray-300 dark:text-gray-600 hover:text-red-400'
              }`}
            />
          </button>
        </div>
      </div>
    </div>
  );
}

/* ---------- Resource Preview Modal ---------- */
function ResourcePreviewModal({ resource, onClose }) {
  if (!resource) return null;

  const fmt = (resource.format || '').toLowerCase();
  const rType = (resource.resource_type || '').toLowerCase();
  const previewUrl = getResourcePreviewUrl(resource.resource_id);

  const isPdf = fmt === 'pdf';
  const isImage = ['jpg', 'jpeg', 'png'].includes(fmt) || rType.includes('image');
  const isVideo = fmt === 'mp4' || rType.includes('video');
  const isAudio = ['mp3', 'wav', 'm4a'].includes(fmt) || rType.includes('audio');
  const isUnsupported = !isPdf && !isImage && !isVideo && !isAudio;

  function handleDownload() {
    downloadResource(resource.resource_id).catch(() => {});
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm">
      <div className="relative w-full max-w-4xl mx-4">
        <button
          onClick={onClose}
          className="absolute -top-10 right-0 text-white/80 hover:text-white transition"
        >
          <X className="w-6 h-6" />
        </button>
        <div className="bg-white dark:bg-gray-900 rounded-xl overflow-hidden">
          {/* Preview content */}
          {isPdf && (
            <iframe
              src={previewUrl}
              className="w-full h-[75vh] border-0"
              title={resource.title}
            />
          )}
          {isImage && (
            <div className="flex items-center justify-center bg-gray-100 dark:bg-gray-800 p-4 max-h-[75vh]">
              <img
                src={previewUrl}
                alt={resource.title}
                className="max-w-full max-h-[70vh] object-contain"
              />
            </div>
          )}
          {isVideo && (
            <video
              src={previewUrl}
              controls
              className="w-full max-h-[75vh]"
            />
          )}
          {isAudio && (
            <div className="flex flex-col items-center justify-center p-12 bg-gradient-to-br from-orange-400 to-pink-500">
              <Music className="w-16 h-16 text-white/60 mb-4" />
              <p className="text-lg font-semibold text-white mb-4">{resource.title}</p>
              <audio src={previewUrl} controls className="w-full max-w-md" />
            </div>
          )}
          {isUnsupported && (
            <div className="flex flex-col items-center justify-center py-16 px-8 text-center">
              <div className="w-20 h-20 bg-gray-100 dark:bg-gray-800 rounded-2xl flex items-center justify-center mb-4">
                {typeIcon(rType, 'w-10 h-10 text-gray-400')}
              </div>
              <p className="text-lg font-semibold text-gray-800 dark:text-gray-100 mb-1">
                {resource.title}
              </p>
              <p className="text-sm text-gray-500 dark:text-gray-400 mb-1">
                {fmt.toUpperCase()}{resource.file_size ? ` · ${(resource.file_size / 1024 / 1024).toFixed(1)} MB` : ''}
              </p>
              <p className="text-sm text-gray-400 dark:text-gray-500 mb-6">
                该格式不支持在线预览，请下载后查看
              </p>
              <button
                onClick={handleDownload}
                className="px-6 py-2.5 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition flex items-center gap-2"
              >
                <Download className="w-4 h-4" />
                下载文件
              </button>
            </div>
          )}

          {/* Bottom bar with download button (for supported formats) */}
          {!isUnsupported && (
            <div className="flex items-center justify-between px-4 py-3 border-t border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800">
              <p className="text-sm text-gray-600 dark:text-gray-300 truncate">
                {resource.title}
                {resource.file_size ? ` · ${(resource.file_size / 1024 / 1024).toFixed(1)} MB` : ''}
              </p>
              <button
                onClick={handleDownload}
                className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition flex items-center gap-2 shrink-0"
              >
                <Download className="w-4 h-4" />
                下载
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* ---------- Main Page ---------- */
export default function ResourcesPage() {
  const { courses, selectedCourseId, setSelectedCourseId, chapters } = useCourse();

  const [query, setQuery] = useState('');
  const [resourceType, setResourceType] = useState('');
  const [selectedChapterId, setSelectedChapterId] = useState('');
  const [resources, setResources] = useState([]);
  const [favoriteIds, setFavoriteIds] = useState(new Set());
  const [loading, setLoading] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const sentinelRef = useRef(null);
  const [previewResource, setPreviewResource] = useState(null);
  const [showUpload, setShowUpload] = useState(false);
  const [uploadFile, setUploadFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanMsg, setScanMsg] = useState('');

  // Load initial resources & re-search on filter change
  useEffect(() => {
    handleSearch();
    loadFavoriteIds();
  }, [selectedCourseId, selectedChapterId, resourceType]); // eslint-disable-line react-hooks/exhaustive-deps

  async function loadFavoriteIds() {
    try {
      const { getFavorites } = await import('../api/resourceService');
      const data = await getFavorites();
      if (Array.isArray(data)) {
        setFavoriteIds(new Set(data.map((r) => r.resource_id)));
      }
    } catch {
      /* ignore */
    }
  }

  const PAGE_SIZE = 20;

  async function handleSearch() {
    if (loading) return;
    setLoading(true);
    setResources([]);
    setHasMore(false);
    try {
      const { searchResources } = await import('../api/resourceService');
      const data = await searchResources(query, {
        resource_type: resourceType || undefined,
        course_id: selectedCourseId || undefined,
        chapter: selectedChapterId || undefined,
        limit: PAGE_SIZE,
        offset: 0,
      });
      setResources(data?.results || []);
      setHasMore(!!data?.has_more);
    } catch {
      setResources([]);
    } finally {
      setLoading(false);
    }
  }

  async function loadMore() {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    try {
      const { searchResources } = await import('../api/resourceService');
      const data = await searchResources(query, {
        resource_type: resourceType || undefined,
        course_id: selectedCourseId || undefined,
        chapter: selectedChapterId || undefined,
        limit: PAGE_SIZE,
        offset: resources.length,
      });
      setResources((prev) => [...prev, ...(data?.results || [])]);
      setHasMore(!!data?.has_more);
    } catch {
      /* ignore */
    } finally {
      setLoadingMore(false);
    }
  }

  // IntersectionObserver for infinite scroll
  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel) return;
    const observer = new IntersectionObserver(
      ([entry]) => { if (entry.isIntersecting) loadMore(); },
      { rootMargin: '200px' },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [hasMore, loadingMore, resources.length]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleUpload() {
    if (!uploadFile || !selectedCourseId || uploading) return;
    setUploading(true);
    try {
      const { uploadResource } = await import('../api/resourceService');
      const formData = new FormData();
      formData.append('file', uploadFile);
      formData.append('course_id', selectedCourseId);
      await uploadResource(formData);
      setShowUpload(false);
      setUploadFile(null);
      handleSearch();
    } catch {
      /* ignore */
    } finally {
      setUploading(false);
    }
  }

  async function handleToggleFavorite(resourceId) {
    try {
      const { toggleFavorite } = await import('../api/resourceService');
      await toggleFavorite(resourceId);
      setFavoriteIds((prev) => {
        const next = new Set(prev);
        if (next.has(resourceId)) {
          next.delete(resourceId);
        } else {
          next.add(resourceId);
        }
        return next;
      });
    } catch {
      /* ignore */
    }
  }

  const selectClass =
    'px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-emerald-400 focus:border-transparent outline-none';

  return (
    <div className="flex-1 overflow-y-auto bg-gray-50 dark:bg-gray-900">
      {/* Search section */}
      <div className="bg-white dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700 px-6 py-5">
        {/* Search bar */}
        <div className="flex items-center gap-3 max-w-3xl">
          <div className="flex-1 relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
              placeholder="搜索教学资源..."
              className="w-full pl-10 pr-3 py-2.5 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 focus:ring-2 focus:ring-emerald-400 focus:border-transparent outline-none"
            />
          </div>
          <button
            onClick={handleSearch}
            disabled={loading}
            className="px-5 py-2.5 bg-emerald-600 text-white rounded-lg text-sm font-medium hover:bg-emerald-700 transition disabled:opacity-50 flex items-center gap-2"
          >
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
            搜索
          </button>
          <button
            onClick={async () => {
              if (scanning || !selectedCourseId) return;
              setScanning(true);
              setScanMsg('');
              try {
                const { scanResources: scan } = await import('../api/resourceService');
                await scan(selectedCourseId);
                setScanMsg('扫描完成');
                handleSearch();
              } catch { setScanMsg('扫描失败'); }
              finally { setScanning(false); setTimeout(() => setScanMsg(''), 3000); }
            }}
            disabled={scanning || !selectedCourseId}
            className="px-5 py-2.5 bg-amber-500 text-white rounded-lg text-sm font-medium hover:bg-amber-600 transition disabled:opacity-50 flex items-center gap-2"
          >
            {scanning ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
            扫描资源
          </button>
          <button
            onClick={() => setShowUpload(true)}
            className="px-5 py-2.5 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition flex items-center gap-2"
          >
            <Upload className="w-4 h-4" />
            上传资源
          </button>
        </div>

        {/* Filter row */}
        <div className="flex items-center gap-4 mt-4 flex-wrap">
          <select
            value={resourceType}
            onChange={(e) => setResourceType(e.target.value)}
            className={selectClass}
          >
            {TYPE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>

          <select
            value={selectedCourseId}
            onChange={(e) => {
              setSelectedCourseId(e.target.value);
              setSelectedChapterId('');
            }}
            className={selectClass}
          >
            <option value="">全部课程</option>
            {courses.map((c) => (
              <option key={c.course_id} value={c.course_id}>
                {c.course_name}
              </option>
            ))}
          </select>

          <select
            value={selectedChapterId}
            onChange={(e) => setSelectedChapterId(e.target.value)}
            className={selectClass}
            disabled={!selectedCourseId}
          >
            <option value="">全部章节</option>
            {chapters.map((ch) => (
              <option key={ch.chapter_id} value={ch.chapter_id}>
                {ch.title}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Resources grid */}
      <div className="px-6 py-6">
        <div className="mb-5">
          <h2 className="text-lg font-bold text-gray-800 dark:text-gray-100">为您推荐</h2>
          <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">
            根据您的教学需求，智能推荐相关教学资源
          </p>
        </div>

        {loading ? (
          <div className="flex justify-center py-16">
            <Loader2 className="w-7 h-7 animate-spin text-gray-400" />
          </div>
        ) : resources.length === 0 ? (
          <div className="text-center py-20 text-gray-400 dark:text-gray-500">
            <Search className="w-12 h-12 mx-auto mb-3 opacity-30" />
            <p className="text-sm">搜索教学资源，或浏览分类</p>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
              {resources.map((item, i) => (
                <ResourceCard
                  key={item.resource_id || i}
                  resource={item}
                  onToggleFavorite={handleToggleFavorite}
                  favoriteIds={favoriteIds}
                  onPreview={setPreviewResource}
                />
              ))}
            </div>
            {hasMore && (
              <div ref={sentinelRef} className="flex justify-center py-8">
                {loadingMore && <Loader2 className="w-5 h-5 animate-spin text-gray-400" />}
              </div>
            )}
            {!hasMore && resources.length > 0 && (
              <p className="text-center text-sm text-gray-400 py-6">已加载全部资源</p>
            )}
          </>
        )}
      </div>

      {/* Upload modal */}
      {showUpload && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
          <div className="bg-white dark:bg-gray-800 rounded-xl shadow-2xl w-full max-w-md mx-4 p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-800 dark:text-gray-100">上传教学资源</h3>
              <button onClick={() => { setShowUpload(false); setUploadFile(null); }} className="text-gray-400 hover:text-gray-600 transition">
                <X className="w-5 h-5" />
              </button>
            </div>

            {!selectedCourseId && (
              <p className="text-sm text-amber-600 mb-3">请先在筛选栏中选择一个课程</p>
            )}

            <div className="mb-4">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">课程</label>
              <p className="text-sm text-gray-500 dark:text-gray-400">
                {courses.find((c) => c.course_id === selectedCourseId)?.course_name || '未选择课程'}
              </p>
            </div>

            <div className="mb-6">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">选择文件</label>
              <input
                type="file"
                accept=".pdf,.docx,.pptx,.mp4,.mp3,.jpg,.jpeg,.png"
                onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                className="block w-full text-sm text-gray-500 file:mr-3 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-medium file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100 dark:file:bg-indigo-900 dark:file:text-indigo-300"
              />
              {uploadFile && (
                <p className="text-xs text-gray-400 mt-1">{uploadFile.name} ({(uploadFile.size / 1024 / 1024).toFixed(1)} MB)</p>
              )}
            </div>

            <div className="flex gap-3">
              <button
                onClick={() => { setShowUpload(false); setUploadFile(null); }}
                className="flex-1 px-4 py-2.5 border border-gray-300 dark:border-gray-600 rounded-lg text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700 transition"
              >
                取消
              </button>
              <button
                onClick={handleUpload}
                disabled={!uploadFile || !selectedCourseId || uploading}
                className="flex-1 px-4 py-2.5 bg-indigo-600 text-white rounded-lg text-sm font-medium hover:bg-indigo-700 transition disabled:opacity-50 flex items-center justify-center gap-2"
              >
                {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                {uploading ? '上传中...' : '上传'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Resource preview modal */}
      <ResourcePreviewModal resource={previewResource} onClose={() => setPreviewResource(null)} />

      {/* Scan toast */}
      {scanMsg && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2 bg-gray-800 text-white rounded-lg text-sm shadow-lg">
          {scanMsg}
        </div>
      )}

      {/* AI Search Floating Bubble */}
      <AISearchBubble />
    </div>
  );
}

/* ---------- AI Search Floating Bubble ---------- */
function AISearchBubble() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [messages, setMessages] = useState([]);
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const chatEndRef = useRef(null);
  const [sessionId, setSessionId] = useState(null);
  const [turnCount, setTurnCount] = useState(0);
  const [sessions, setSessions] = useState([]);
  const [showSessions, setShowSessions] = useState(false);
  const [savingId, setSavingId] = useState(null);
  const [savedIds, setSavedIds] = useState(new Set());

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  async function loadSessions() {
    try {
      const { get: apiGet } = await import('../api/client');
      const res = await apiGet('/resources/ai-search/sessions');
      setSessions(res.data || []);
    } catch {
      /* ignore */
    }
  }

  function handleNewSession() {
    setSessionId(null);
    setTurnCount(0);
    setResults([]);
    setMessages([]);
  }

  async function handleSwitchSession(sid) {
    setSessionId(sid);
    setShowSessions(false);
    try {
      const { get: apiGet } = await import('../api/client');
      const res = await apiGet(`/resources/ai-search/sessions/${sid}`);
      const detail = res.data;
      setTurnCount(detail?.turn_count || 0);
      // Rebuild messages: each turn = user msg + ai msg with resources
      const rebuilt = [];
      const turns = detail?.turns || [];
      turns.forEach((turn) => {
        rebuilt.push({ role: 'user', content: turn.query });
        rebuilt.push({
          role: 'ai',
          content: `为您找到 ${turn.resources?.length || 0} 条相关资源。`,
          resources: turn.resources || [],
        });
      });
      setMessages(rebuilt);
      const lastTurn = turns[turns.length - 1];
      setResults(lastTurn?.resources || []);
    } catch {
      setMessages([]);
      setResults([]);
      setTurnCount(0);
    }
  }

  async function handleDeleteSession(sid) {
    try {
      const { del: apiDel } = await import('../api/client');
      await apiDel(`/resources/ai-search/sessions/${sid}`);
      setSessions((prev) => prev.filter((s) => s.session_id !== sid));
      if (sessionId === sid) {
        setSessionId(null);
        setTurnCount(0);
        setResults([]);
        setMessages([]);
      }
    } catch {
      /* ignore */
    }
  }

  async function handleSend() {
    const text = query.trim();
    if (!text || loading) return;
    setMessages((prev) => [...prev, { role: 'user', content: text }]);
    setQuery('');
    setLoading(true);

    let aiContent = '';
    setResults([]);
    try {
      const stream = postSSE('/resources/ai-search', { q: text, session_id: sessionId });
      for await (const { event, data } of stream) {
        if (event === 'chunk' && data.text) {
          aiContent += data.text;
          setMessages((prev) => {
            const copy = [...prev];
            if (copy.length > 0 && copy[copy.length - 1].role === 'ai' && copy[copy.length - 1].streaming) {
              copy[copy.length - 1] = { role: 'ai', content: aiContent, streaming: true };
            } else {
              copy.push({ role: 'ai', content: aiContent, streaming: true });
            }
            return copy;
          });
        } else if (event === 'results') {
          const resultItems = data.items || [];
          setResults(resultItems);
          if (data.session_id) setSessionId(data.session_id);
          if (data.turn_count) setTurnCount(data.turn_count);
          // Attach resources to the last AI message
          setMessages((prev) => {
            const copy = [...prev];
            if (copy.length > 0 && copy[copy.length - 1].role === 'ai') {
              copy[copy.length - 1] = { ...copy[copy.length - 1], resources: resultItems };
            }
            return copy;
          });
        } else if (event === 'done') {
          const finalContent = data.text || aiContent || '搜索完成';
          setMessages((prev) => {
            const copy = [...prev];
            if (copy.length > 0 && copy[copy.length - 1].role === 'ai') {
              copy[copy.length - 1] = { ...copy[copy.length - 1], role: 'ai', content: finalContent };
            } else {
              copy.push({ role: 'ai', content: finalContent });
            }
            return copy;
          });
        } else if (event === 'error') {
          setMessages((prev) => [...prev, { role: 'ai', content: `搜索失败: ${data.message || '未知错误'}` }]);
        }
      }
    } catch (err) {
      if (!aiContent) {
        setMessages((prev) => [...prev, { role: 'ai', content: `请求失败: ${err.message}` }]);
      }
    } finally {
      setLoading(false);
      setMessages((prev) => prev.map((m) => m.streaming ? { ...m, streaming: false } : m));
    }
  }

  return (
    <>
      {/* Floating button */}
      {!open && (
        <button
          onClick={() => setOpen(true)}
          className="fixed bottom-6 right-6 w-14 h-14 bg-emerald-600 hover:bg-emerald-700 text-white rounded-full shadow-lg flex items-center justify-center transition-transform hover:scale-110 z-40"
          title="AI 智能搜索"
        >
          <Bot className="w-6 h-6" />
        </button>
      )}

      {/* Chat panel */}
      {open && (
        <div className="fixed bottom-6 right-6 w-96 h-[500px] bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl shadow-2xl flex flex-col z-40 overflow-hidden">
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-gray-700 bg-emerald-600 text-white relative">
            <div className="flex items-center gap-2">
              <Bot className="w-5 h-5" />
              <span className="text-sm font-medium">AI 智能搜索</span>
              {turnCount > 1 && (
                <span className="text-[10px] bg-white/20 px-1.5 py-0.5 rounded">第{turnCount}轮</span>
              )}
            </div>
            <div className="flex items-center gap-1">
              <button
                onClick={handleNewSession}
                className="px-2 py-1 text-[11px] hover:bg-white/20 rounded transition"
                title="开始新的搜索会话"
              >
                新建搜索
              </button>
              <button
                onClick={() => { setShowSessions(!showSessions); if (!showSessions) loadSessions(); }}
                className="px-2 py-1 text-[11px] hover:bg-white/20 rounded transition"
                title="历史搜索会话"
              >
                历史会话
              </button>
              <button onClick={() => setOpen(false)} className="p-1 hover:bg-white/20 rounded transition">
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Session list dropdown */}
            {showSessions && (
              <div className="absolute top-full left-0 right-0 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-b-lg shadow-lg max-h-60 overflow-y-auto z-10">
                {sessions.length === 0 ? (
                  <p className="text-xs text-gray-400 text-center py-4">暂无历史会话</p>
                ) : (
                  sessions.map((s) => (
                    <div
                      key={s.session_id}
                      className={`flex items-center justify-between px-3 py-2 hover:bg-gray-50 dark:hover:bg-gray-700 cursor-pointer border-b border-gray-100 dark:border-gray-700 last:border-b-0 ${
                        sessionId === s.session_id ? 'bg-emerald-50 dark:bg-emerald-900/20' : ''
                      }`}
                      onClick={() => handleSwitchSession(s.session_id)}
                    >
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-medium text-gray-700 dark:text-gray-200 truncate">
                          {s.topic_focus || '未命名搜索'}
                        </p>
                        <p className="text-[10px] text-gray-400 truncate">
                          {s.previous_queries?.slice(-1)[0] || '—'} · {s.turn_count}轮
                        </p>
                      </div>
                      <button
                        onClick={(e) => { e.stopPropagation(); handleDeleteSession(s.session_id); }}
                        className="shrink-0 ml-2 p-1 text-gray-400 hover:text-red-500 transition"
                        title="删除会话"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
            {messages.length === 0 && (
              <p className="text-xs text-gray-400 text-center py-4">
                输入您想搜索的教学资源描述，AI 将为您智能推荐。
              </p>
            )}
            {messages.map((msg, i) => (
              <div key={i} className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}>
                <div
                  className={`max-w-[85%] px-3 py-2 rounded-lg text-sm leading-relaxed whitespace-pre-wrap ${
                    msg.role === 'user'
                      ? 'bg-emerald-500 text-white rounded-br-sm'
                      : 'bg-gray-100 dark:bg-gray-700 text-gray-800 dark:text-gray-200 rounded-bl-sm'
                  }`}
                >
                  {msg.content}
                </div>
                {/* Resource cards attached to AI messages */}
                {msg.role === 'ai' && msg.resources?.length > 0 && (
                  <div className="space-y-2 mt-2 max-w-[85%]">
                    {msg.resources.map((item, idx) => (
                      <a
                        key={idx}
                        href={item.source_url || '#'}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="block p-2.5 bg-white dark:bg-gray-750 border border-gray-200 dark:border-gray-600 rounded-lg hover:border-emerald-400 hover:shadow transition text-left"
                      >
                        <div className="flex items-start gap-2">
                          <div className="flex-1 min-w-0">
                            <p className="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">{item.title}</p>
                            <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5 line-clamp-2">{item.description}</p>
                          </div>
                          <span className="shrink-0 text-[10px] px-1.5 py-0.5 bg-emerald-100 text-emerald-700 dark:bg-emerald-900 dark:text-emerald-300 rounded">
                            {item.resource_type}
                          </span>
                        </div>
                        {item.match_reason && (
                          <p className="text-[11px] text-emerald-600 dark:text-emerald-400 mt-1">{item.match_reason}</p>
                        )}
                        <button
                          onClick={async (e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            if (savedIds.has(idx)) return;
                            setSavingId(idx);
                            try {
                              const { saveWebResource } = await import('../api/resourceService');
                              await saveWebResource({
                                title: item.title,
                                url: item.source_url,
                                resource_type: item.resource_type,
                                source_site: item.source_site || '',
                                snippet: item.description || '',
                                course_id: '',
                              });
                              setSavedIds((prev) => new Set([...prev, idx]));
                            } catch { /* ignore */ }
                            finally { setSavingId(null); }
                          }}
                          disabled={savingId === idx || savedIds.has(idx)}
                          className="mt-1.5 text-[11px] px-2 py-0.5 rounded border border-emerald-300 text-emerald-700 dark:border-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-900/20 transition disabled:opacity-50"
                        >
                          {savedIds.has(idx) ? '已保存' : savingId === idx ? '保存中...' : '保存'}
                        </button>
                      </a>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {loading && messages[messages.length - 1]?.role !== 'ai' && (
              <div className="flex justify-start">
                <div className="bg-gray-100 dark:bg-gray-700 px-3 py-2 rounded-lg rounded-bl-sm">
                  <Loader2 className="w-4 h-4 animate-spin text-emerald-500" />
                </div>
              </div>
            )}

            <div ref={chatEndRef} />
          </div>

          {/* Input */}
          <div className="px-3 py-2 border-t border-gray-200 dark:border-gray-700 flex gap-2">
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSend()}
              placeholder="描述您需要的资源..."
              className="flex-1 px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-lg text-sm bg-white dark:bg-gray-700 dark:text-gray-200 outline-none focus:ring-2 focus:ring-emerald-400"
            />
            <button
              onClick={handleSend}
              disabled={loading || !query.trim()}
              className="px-3 py-2 bg-emerald-600 text-white rounded-lg text-sm hover:bg-emerald-700 transition disabled:opacity-50"
            >
              <Send className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}
    </>
  );
}
