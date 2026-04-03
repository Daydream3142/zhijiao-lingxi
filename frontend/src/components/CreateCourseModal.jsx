import { useState, useEffect, useMemo } from 'react';
import { X } from 'lucide-react';
import { createCourseWithForm } from '../api/courseService';
import { getClasses } from '../api/classService';
import { useCourse } from '../context/CourseContext';
import CourseOutlineEditor from './CourseOutlineEditor';

function generateSemesterOptions() {
  const now = new Date();
  const year = now.getFullYear();
  const options = [];
  for (let y = year - 1; y <= year + 1; y++) {
    options.push({ value: `${y}-Spring`, label: `${y}年春季` });
    options.push({ value: `${y}-Fall`, label: `${y}年秋季` });
  }
  return options;
}

function getDefaultSemester() {
  const now = new Date();
  const month = now.getMonth() + 1;
  return month >= 8 || month <= 1
    ? `${now.getFullYear()}-Fall`
    : `${now.getFullYear()}-Spring`;
}

export default function CreateCourseModal({ open, onClose, onCreated }) {
  const { refreshOutlines } = useCourse();
  const semesterOptions = useMemo(() => generateSemesterOptions(), []);
  const [form, setForm] = useState({ course_name: '', subject_id: 'SUB001', semester: getDefaultSemester(), class_ids: [] });
  const [classes, setClasses] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [textbookFile, setTextbookFile] = useState(null);
  const [step, setStep] = useState(1); // 1 = info, 2 = outline editor
  const [createdCourseId, setCreatedCourseId] = useState(null);

  useEffect(() => {
    if (open) {
      getClasses().then(setClasses).catch(() => setClasses([]));
    }
  }, [open]);

  if (!open) return null;

  // Step 2: outline editor after course creation
  if (step === 2 && createdCourseId) {
    return <CourseOutlineEditor courseId={createdCourseId} onClose={handleCloseAll} />;
  }

  function toggleClass(classId) {
    setForm(prev => {
      const ids = prev.class_ids.includes(classId)
        ? prev.class_ids.filter(id => id !== classId)
        : [...prev.class_ids, classId];
      return { ...prev, class_ids: ids };
    });
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.course_name.trim()) { setError('请输入课程名称'); return; }
    setLoading(true);
    setError('');
    try {
      const formData = new FormData();
      formData.append('course_name', form.course_name);
      formData.append('class_ids', JSON.stringify(form.class_ids));
      formData.append('semester', form.semester);
      formData.append('subject_id', form.subject_id || 'SUB001');
      if (textbookFile) {
        formData.append('textbook', textbookFile);
      }
      const res = await createCourseWithForm(formData);
      const courseId = res?.data?.course_id;
      onCreated?.();
      if (courseId) {
        setCreatedCourseId(courseId);
        setStep(2);
      } else {
        onClose();
        setForm({ course_name: '', subject_id: 'SUB001', semester: getDefaultSemester(), class_ids: [] });
        setTextbookFile(null);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleCloseAll = () => {
    setStep(1);
    setCreatedCourseId(null);
    setForm({ course_name: '', subject_id: 'SUB001', semester: getDefaultSemester(), class_ids: [] });
    setTextbookFile(null);
    refreshOutlines();
    onClose();
  };

  return (
    <div style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.4)',
      display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 2000,
    }}>
      <div style={{
        background: '#fff', borderRadius: 16, padding: 24, width: 420,
        boxShadow: '0 8px 32px rgba(0,0,0,0.2)',
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <h3 style={{ margin: 0 }}>新建课程</h3>
          <button onClick={onClose} style={{ background: 'none', border: 'none', cursor: 'pointer' }}>
            <X size={20} />
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div style={{ marginBottom: 12 }}>
            <label style={{ display: 'block', fontSize: 13, fontWeight: 500, marginBottom: 4 }}>课程名称</label>
            <input
              value={form.course_name}
              onChange={e => setForm({ ...form, course_name: e.target.value })}
              placeholder="如：工程师职业素养（2025秋）"
              style={{ width: '100%', padding: 10, borderRadius: 8, border: '1px solid #d1d5db', fontSize: 14 }}
            />
          </div>

          <div style={{ marginBottom: 12 }}>
            <label style={{ display: 'block', fontSize: 13, fontWeight: 500, marginBottom: 4 }}>学期</label>
            <select
              value={form.semester}
              onChange={e => setForm({ ...form, semester: e.target.value })}
              style={{ width: '100%', padding: 10, borderRadius: 8, border: '1px solid #d1d5db', fontSize: 14, background: '#fff' }}
            >
              {semesterOptions.map(opt => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </div>

          <div style={{ marginBottom: 12 }}>
            <label style={{ display: 'block', fontSize: 13, fontWeight: 500, marginBottom: 4 }}>
              关联班级 {form.class_ids.length > 0 && <span style={{ color: '#6366f1' }}>（已选 {form.class_ids.length}）</span>}
            </label>
            {classes.length === 0 ? (
              <p style={{ fontSize: 13, color: '#9ca3af' }}>暂无可选班级</p>
            ) : (
              <div style={{ maxHeight: 160, overflowY: 'auto', border: '1px solid #e5e7eb', borderRadius: 8, padding: 8 }}>
                {classes.map(cls => (
                  <label
                    key={cls.class_id}
                    style={{
                      display: 'flex', alignItems: 'center', gap: 8, padding: '6px 4px',
                      cursor: 'pointer', borderRadius: 6,
                      background: form.class_ids.includes(cls.class_id) ? '#eef2ff' : 'transparent',
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={form.class_ids.includes(cls.class_id)}
                      onChange={() => toggleClass(cls.class_id)}
                      style={{ accentColor: '#6366f1' }}
                    />
                    <span style={{ fontSize: 14 }}>{cls.class_name}</span>
                    <span style={{ fontSize: 12, color: '#9ca3af', marginLeft: 'auto' }}>{cls.student_count} 人</span>
                  </label>
                ))}
              </div>
            )}
          </div>

          <div style={{ marginBottom: 12 }}>
            <label style={{ display: 'block', fontSize: 13, fontWeight: 500, marginBottom: 4 }}>
              上传教材（可选）
            </label>
            <input
              type="file"
              accept=".pdf,.pptx"
              onChange={e => setTextbookFile(e.target.files?.[0] || null)}
              style={{
                display: 'block', width: '100%', fontSize: 13, color: '#6b7280',
                padding: 6, borderRadius: 8, border: '1px solid #e5e7eb',
              }}
            />
            <p style={{ fontSize: 12, color: '#9ca3af', marginTop: 4 }}>
              支持 PDF 和 PPTX 格式。上传后将自动提取章节和知识点，构建知识图谱。
            </p>
            {textbookFile && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4, fontSize: 13, color: '#6366f1' }}>
                <span>{textbookFile.name}</span>
                <button
                  type="button"
                  onClick={() => setTextbookFile(null)}
                  style={{ background: 'none', border: 'none', color: '#ef4444', cursor: 'pointer', fontSize: 14 }}
                >
                  x
                </button>
              </div>
            )}
          </div>

          {error && <div style={{ color: '#ef4444', fontSize: 13, marginBottom: 8 }}>{error}</div>}

          <button
            type="submit"
            disabled={loading}
            style={{
              width: '100%', padding: 12, background: '#6366f1', color: '#fff',
              border: 'none', borderRadius: 8, cursor: 'pointer', fontSize: 14, fontWeight: 500,
            }}
          >
            {loading ? '创建中...' : '创建课程'}
          </button>
        </form>
      </div>
    </div>
  );
}
