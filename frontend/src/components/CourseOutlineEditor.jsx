import { useState, useEffect } from 'react';
import { Plus, Trash2, Edit, Save, X, RefreshCw, GripVertical } from 'lucide-react';
import { getOutlines, createOutline, updateOutline, deleteOutline, rematchOutline } from '../api/outlineService';

export default function CourseOutlineEditor({ courseId, onClose }) {
  const [outlines, setOutlines] = useState([]);
  const [loading, setLoading] = useState(true);
  const [editingId, setEditingId] = useState(null);
  const [editForm, setEditForm] = useState({});
  const [adding, setAdding] = useState(false);
  const [newForm, setNewForm] = useState({ title: '', topics_text: '', class_hours: 2 });
  const [matchingIds, setMatchingIds] = useState(new Set());
  const [saving, setSaving] = useState(false);

  const reload = async () => {
    setLoading(true);
    try {
      const data = await getOutlines(courseId);
      setOutlines(data);
    } catch { /* ignore */ }
    setLoading(false);
  };

  useEffect(() => { reload(); }, [courseId]);

  const handleAdd = async () => {
    if (!newForm.title.trim() || saving) return;
    setSaving(true);
    try {
      const newOutline = await createOutline({
        course_id: courseId,
        lecture_number: outlines.length + 1,
        title: newForm.title,
        topics_text: newForm.topics_text,
        class_hours: newForm.class_hours,
        sort_order: outlines.length + 1,
      });
      setOutlines(prev => [...prev, newOutline]);
      setNewForm({ title: '', topics_text: '', class_hours: 2 });
      setAdding(false);

      // Fire-and-update: trigger matching asynchronously
      const oid = newOutline.outline_id;
      setMatchingIds(prev => new Set(prev).add(oid));
      rematchOutline(oid).then(matchedIds => {
        setOutlines(prev => prev.map(o => o.outline_id === oid ? { ...o, matched_topic_ids: matchedIds } : o));
        setMatchingIds(prev => { const s = new Set(prev); s.delete(oid); return s; });
      }).catch(() => {
        setMatchingIds(prev => { const s = new Set(prev); s.delete(oid); return s; });
      });
    } catch (err) { console.error('创建大纲失败:', err); }
    setSaving(false);
  };

  const handleUpdate = async (outlineId) => {
    if (saving) return;
    setSaving(true);
    try {
      const updated = await updateOutline(outlineId, editForm);
      setOutlines(prev => prev.map(o => o.outline_id === outlineId ? updated : o));
      setEditingId(null);

      // If title/topics changed, matched_topic_ids is null — trigger rematch
      if (updated.matched_topic_ids === null) {
        setMatchingIds(prev => new Set(prev).add(outlineId));
        rematchOutline(outlineId).then(matchedIds => {
          setOutlines(prev => prev.map(o => o.outline_id === outlineId ? { ...o, matched_topic_ids: matchedIds } : o));
          setMatchingIds(prev => { const s = new Set(prev); s.delete(outlineId); return s; });
        }).catch(() => {
          setMatchingIds(prev => { const s = new Set(prev); s.delete(outlineId); return s; });
        });
      }
    } catch (err) { console.error('更新大纲失败:', err); }
    setSaving(false);
  };

  const handleDelete = async (outlineId) => {
    if (!confirm('确认删除此讲次？')) return;
    try {
      await deleteOutline(outlineId);
      setOutlines(prev => prev.filter(o => o.outline_id !== outlineId));
    } catch (err) { console.error('删除大纲失败:', err); }
  };

  const startEdit = (o) => {
    setEditingId(o.outline_id);
    setEditForm({ title: o.title, topics_text: o.topics_text, class_hours: o.class_hours, description: o.description });
  };

  return (
    <div style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.4)',
      display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 2000,
    }}>
      <div style={{
        background: '#fff', borderRadius: 16, padding: 24, width: 560, maxHeight: '80vh',
        boxShadow: '0 8px 32px rgba(0,0,0,0.2)', display: 'flex', flexDirection: 'column',
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
          <h3 style={{ margin: 0 }}>编辑教学大纲</h3>
          <button onClick={onClose} style={{ background: 'none', border: 'none', cursor: 'pointer' }}>
            <X size={20} />
          </button>
        </div>
        <p style={{ margin: '0 0 16px', fontSize: 13, color: '#6b7280' }}>
          添加讲次并描述知识点，系统将自动匹配知识图谱。
        </p>

        <div style={{ flex: 1, overflowY: 'auto', marginBottom: 16 }}>
          {loading ? (
            <p style={{ textAlign: 'center', color: '#9ca3af' }}>加载中...</p>
          ) : outlines.length === 0 && !adding ? (
            <p style={{ textAlign: 'center', color: '#9ca3af' }}>暂无讲次，点击下方添加</p>
          ) : (
            outlines.map((o, idx) => (
              <div key={o.outline_id} style={{
                border: '1px solid #e5e7eb', borderRadius: 10, padding: 12, marginBottom: 8,
                background: editingId === o.outline_id ? '#f9fafb' : '#fff',
              }}>
                {editingId === o.outline_id ? (
                  <div>
                    <input
                      value={editForm.title}
                      onChange={e => setEditForm({ ...editForm, title: e.target.value })}
                      placeholder="讲次标题"
                      style={{ width: '100%', padding: 8, borderRadius: 6, border: '1px solid #d1d5db', marginBottom: 6, fontSize: 14 }}
                    />
                    <textarea
                      value={editForm.topics_text}
                      onChange={e => setEditForm({ ...editForm, topics_text: e.target.value })}
                      placeholder="教学内容/知识点（用于自动匹配知识图谱）"
                      rows={2}
                      style={{ width: '100%', padding: 8, borderRadius: 6, border: '1px solid #d1d5db', marginBottom: 6, fontSize: 13, resize: 'vertical' }}
                    />
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                      <label style={{ fontSize: 13 }}>课时:</label>
                      <input
                        type="number" min={1} max={8}
                        value={editForm.class_hours}
                        onChange={e => setEditForm({ ...editForm, class_hours: parseInt(e.target.value) || 2 })}
                        style={{ width: 60, padding: 6, borderRadius: 6, border: '1px solid #d1d5db', fontSize: 13 }}
                      />
                      <div style={{ flex: 1 }} />
                      <button onClick={() => handleUpdate(o.outline_id)} disabled={saving}
                        style={{ padding: '6px 12px', background: saving ? '#a5b4fc' : '#6366f1', color: '#fff', border: 'none', borderRadius: 6, cursor: saving ? 'not-allowed' : 'pointer', fontSize: 13 }}>
                        <Save size={14} style={{ marginRight: 4, verticalAlign: -2 }} />保存
                      </button>
                      <button onClick={() => setEditingId(null)}
                        style={{ padding: '6px 12px', background: '#e5e7eb', border: 'none', borderRadius: 6, cursor: 'pointer', fontSize: 13 }}>
                        取消
                      </button>
                    </div>
                  </div>
                ) : (
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                    <span style={{ fontWeight: 600, color: '#6366f1', minWidth: 36, fontSize: 14 }}>第{o.lecture_number}讲</span>
                    <div style={{ flex: 1 }}>
                      <div style={{ fontWeight: 500, fontSize: 14 }}>{o.title}</div>
                      {o.topics_text && <div style={{ fontSize: 12, color: '#6b7280', marginTop: 2 }}>{o.topics_text}</div>}
                      <div style={{ fontSize: 12, color: '#9ca3af', marginTop: 2 }}>
                        {o.class_hours} 课时
                        {(o.matched_topic_ids === null || o.matched_topic_ids === undefined || matchingIds.has(o.outline_id))
                          ? <span style={{ color: '#6366f1' }}> · <RefreshCw size={12} style={{ verticalAlign: -2, animation: 'spin 1s linear infinite' }} /> 匹配中...</span>
                          : o.matched_topic_ids.length > 0
                            ? ` · 匹配 ${o.matched_topic_ids.length} 个知识点`
                            : <span style={{ color: '#9ca3af' }}> · 无匹配知识点</span>
                        }
                      </div>
                    </div>
                    <button onClick={() => startEdit(o)}
                      style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#6b7280', padding: 4 }}>
                      <Edit size={16} />
                    </button>
                    <button onClick={() => handleDelete(o.outline_id)}
                      style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#ef4444', padding: 4 }}>
                      <Trash2 size={16} />
                    </button>
                  </div>
                )}
              </div>
            ))
          )}

          {adding && (
            <div style={{ border: '1px solid #6366f1', borderRadius: 10, padding: 12, marginBottom: 8, background: '#f5f3ff' }}>
              <input
                value={newForm.title}
                onChange={e => setNewForm({ ...newForm, title: e.target.value })}
                placeholder="讲次标题"
                autoFocus
                style={{ width: '100%', padding: 8, borderRadius: 6, border: '1px solid #d1d5db', marginBottom: 6, fontSize: 14 }}
              />
              <textarea
                value={newForm.topics_text}
                onChange={e => setNewForm({ ...newForm, topics_text: e.target.value })}
                placeholder="教学内容/知识点（用于自动匹配知识图谱）"
                rows={2}
                style={{ width: '100%', padding: 8, borderRadius: 6, border: '1px solid #d1d5db', marginBottom: 6, fontSize: 13, resize: 'vertical' }}
              />
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <label style={{ fontSize: 13 }}>课时:</label>
                <input
                  type="number" min={1} max={8}
                  value={newForm.class_hours}
                  onChange={e => setNewForm({ ...newForm, class_hours: parseInt(e.target.value) || 2 })}
                  style={{ width: 60, padding: 6, borderRadius: 6, border: '1px solid #d1d5db', fontSize: 13 }}
                />
                <div style={{ flex: 1 }} />
                <button onClick={handleAdd} disabled={saving}
                  style={{ padding: '6px 12px', background: saving ? '#a5b4fc' : '#6366f1', color: '#fff', border: 'none', borderRadius: 6, cursor: saving ? 'not-allowed' : 'pointer', fontSize: 13 }}>
                  添加
                </button>
                <button onClick={() => setAdding(false)}
                  style={{ padding: '6px 12px', background: '#e5e7eb', border: 'none', borderRadius: 6, cursor: 'pointer', fontSize: 13 }}>
                  取消
                </button>
              </div>
            </div>
          )}
        </div>

        {!adding && (
          <div style={{ display: 'flex', gap: 10 }}>
            <button onClick={() => setAdding(true)} style={{
              flex: 1, padding: 10, background: '#f5f3ff', color: '#6366f1',
              border: '1px dashed #6366f1', borderRadius: 8, cursor: 'pointer', fontSize: 14,
              display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
            }}>
              <Plus size={16} /> 添加讲次
            </button>
            <button onClick={onClose} style={{
              flex: 1, padding: 10, background: '#6366f1', color: '#fff',
              border: 'none', borderRadius: 8, cursor: 'pointer', fontSize: 14, fontWeight: 500,
            }}>
              完成
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
