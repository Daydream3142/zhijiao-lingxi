/** Read-only memo card for Dashboard display. */

const priorityColors = { high: '#ef4444', medium: '#f59e0b', low: '#22c55e' };

export default function MemoCard({ memo }) {
  return (
    <div style={{
      background: '#fff', borderRadius: 8, padding: 12,
      border: '1px solid #e5e7eb',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{
          width: 8, height: 8, borderRadius: '50%',
          background: priorityColors[memo.priority] || '#9ca3af',
          display: 'inline-block', flexShrink: 0,
        }} />
        <span style={{ fontWeight: 500, fontSize: 13, flex: 1 }}>{memo.title}</span>
      </div>
      {memo.description && (
        <div style={{ fontSize: 12, color: '#6b7280', marginTop: 4, paddingLeft: 16 }}>
          {memo.description.length > 60 ? memo.description.slice(0, 60) + '...' : memo.description}
        </div>
      )}
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 6, paddingLeft: 16 }}>
        <div style={{
          flex: 1, height: 4, background: '#e5e7eb', borderRadius: 2,
          overflow: 'hidden', maxWidth: 120,
        }}>
          <div style={{
            width: `${memo.progress || 0}%`, height: '100%',
            background: '#6366f1', borderRadius: 2,
          }} />
        </div>
        {memo.due_date && (
          <span style={{ fontSize: 11, color: '#9ca3af' }}>截止: {memo.due_date}</span>
        )}
      </div>
    </div>
  );
}
