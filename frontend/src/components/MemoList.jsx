import { useState, useEffect, useCallback } from 'react';
import { Plus, Trash2, Check } from 'lucide-react';
import * as memoService from '../api/memoService';

export default function MemoList() {
  const [memos, setMemos] = useState([]);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ title: '', description: '', priority: 'medium', due_date: '' });
  const [loading, setLoading] = useState(false);

  const fetchMemos = useCallback(async () => {
    try {
      const data = await memoService.getMemos();
      setMemos(data || []);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => { fetchMemos(); }, [fetchMemos]);

  const handleCreate = async () => {
    if (!form.title.trim()) return;
    setLoading(true);
    try {
      await memoService.createMemo(form);
      setForm({ title: '', description: '', priority: 'medium', due_date: '' });
      setShowForm(false);
      await fetchMemos();
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (memoId) => {
    await memoService.deleteMemo(memoId);
    setMemos(prev => prev.filter(m => m.memo_id !== memoId));
  };

  const handleComplete = async (memoId) => {
    await memoService.updateMemo(memoId, { status: 'completed', progress: 100 });
    await fetchMemos();
  };

  const handleProgressChange = async (memoId, progress) => {
    await memoService.updateMemo(memoId, { progress: parseInt(progress) });
    setMemos(prev => prev.map(m => m.memo_id === memoId ? { ...m, progress: parseInt(progress) } : m));
  };

  const priorityColors = { high: '#ef4444', medium: '#f59e0b', low: '#22c55e' };
  const priorityLabels = { high: '高', medium: '中', low: '低' };

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <h3 style={{ margin: 0, fontSize: 16 }}>备忘录</h3>
        <button
          onClick={() => setShowForm(!showForm)}
          style={{
            background: '#6366f1', color: '#fff', border: 'none', borderRadius: 8,
            padding: '6px 12px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4,
            fontSize: 13,
          }}
        >
          <Plus size={14} /> 新建
        </button>
      </div>

      {showForm && (
        <div style={{
          background: '#f9fafb', borderRadius: 8, padding: 16, marginBottom: 16,
          border: '1px solid #e5e7eb',
        }}>
          <input
            value={form.title} onChange={e => setForm({ ...form, title: e.target.value })}
            placeholder="标题" style={{ width: '100%', padding: 8, borderRadius: 6, border: '1px solid #d1d5db', marginBottom: 8 }}
          />
          <textarea
            value={form.description} onChange={e => setForm({ ...form, description: e.target.value })}
            placeholder="描述" rows={2}
            style={{ width: '100%', padding: 8, borderRadius: 6, border: '1px solid #d1d5db', marginBottom: 8, resize: 'vertical' }}
          />
          <div style={{ display: 'flex', gap: 8, marginBottom: 8 }}>
            <select
              value={form.priority} onChange={e => setForm({ ...form, priority: e.target.value })}
              style={{ padding: 8, borderRadius: 6, border: '1px solid #d1d5db' }}
            >
              <option value="low">低优先级</option>
              <option value="medium">中优先级</option>
              <option value="high">高优先级</option>
            </select>
            <input
              type="date" value={form.due_date}
              onChange={e => setForm({ ...form, due_date: e.target.value })}
              style={{ padding: 8, borderRadius: 6, border: '1px solid #d1d5db' }}
            />
          </div>
          <button
            onClick={handleCreate} disabled={loading}
            style={{
              background: '#6366f1', color: '#fff', border: 'none', borderRadius: 6,
              padding: '8px 16px', cursor: 'pointer', fontSize: 13,
            }}
          >
            {loading ? '创建中...' : '创建'}
          </button>
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {memos.map(m => (
          <div
            key={m.memo_id}
            style={{
              background: '#fff', borderRadius: 8, padding: 12,
              border: '1px solid #e5e7eb',
              opacity: m.status === 'completed' ? 0.6 : 1,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{
                  width: 8, height: 8, borderRadius: '50%',
                  background: priorityColors[m.priority] || '#9ca3af',
                  display: 'inline-block',
                }} />
                <span style={{ fontWeight: 500, fontSize: 14 }}>{m.title}</span>
                <span style={{ fontSize: 11, color: '#9ca3af' }}>
                  {priorityLabels[m.priority]}
                </span>
              </div>
              <div style={{ display: 'flex', gap: 4 }}>
                {m.status !== 'completed' && (
                  <button onClick={() => handleComplete(m.memo_id)} title="完成"
                    style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#22c55e' }}>
                    <Check size={14} />
                  </button>
                )}
                <button onClick={() => handleDelete(m.memo_id)} title="删除"
                  style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#ef4444' }}>
                  <Trash2 size={14} />
                </button>
              </div>
            </div>
            {m.description && (
              <div style={{ fontSize: 12, color: '#6b7280', marginTop: 4 }}>{m.description}</div>
            )}
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}>
              <div style={{
                flex: 1, height: 4, background: '#e5e7eb', borderRadius: 2, overflow: 'hidden',
              }}>
                <div style={{
                  width: `${m.progress || 0}%`, height: '100%',
                  background: '#6366f1', borderRadius: 2, transition: 'width 0.3s',
                }} />
              </div>
              <input
                type="range" min={0} max={100} value={m.progress || 0}
                onChange={e => handleProgressChange(m.memo_id, e.target.value)}
                style={{ width: 60, accentColor: '#6366f1' }}
              />
              <span style={{ fontSize: 11, color: '#9ca3af', minWidth: 30 }}>{m.progress || 0}%</span>
            </div>
            {m.due_date && (
              <div style={{ fontSize: 11, color: '#9ca3af', marginTop: 4 }}>
                截止: {m.due_date}
              </div>
            )}
          </div>
        ))}
        {memos.length === 0 && (
          <div style={{ textAlign: 'center', color: '#9ca3af', padding: 24, fontSize: 13 }}>
            暂无备忘
          </div>
        )}
      </div>
    </div>
  );
}
