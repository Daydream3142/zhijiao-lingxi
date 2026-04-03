import { BookOpen, MessageSquare, FileText, Search, PenTool, ClipboardCheck, BarChart3, LogOut } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, useLocation } from 'react-router-dom';

const NAV_ITEMS = [
  { icon: MessageSquare, label: '智能对话', path: '/' },
  { icon: FileText, label: '教学设计', path: '/', hint: 'lesson_plan' },
  { icon: Search, label: '资源推荐', path: '/', hint: 'find_resource' },
  { icon: PenTool, label: '智能出题', path: '/exam' },
  { icon: ClipboardCheck, label: '智能批改', path: '/grading' },
  { icon: BarChart3, label: '学情分析', path: '/analytics' },
];

export default function Sidebar({ onQuickAction }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  return (
    <aside className="w-64 bg-slate-800 text-white flex flex-col h-screen shrink-0">
      {/* Logo */}
      <div className="flex items-center gap-3 px-5 py-5 border-b border-slate-700">
        <div className="w-9 h-9 bg-indigo-500 rounded-lg flex items-center justify-center">
          <BookOpen className="w-5 h-5" />
        </div>
        <div>
          <h1 className="text-base font-semibold">智教灵犀</h1>
          <p className="text-xs text-slate-400">AI 备课助手</p>
        </div>
      </div>

      {/* Nav */}
      <nav className="flex-1 py-4 px-3 space-y-1 overflow-y-auto">
        {NAV_ITEMS.map(({ icon: Icon, label, path, hint }) => {
          const isActive = location.pathname === path && !hint;

          return (
            <button
              key={label}
              onClick={() => {
                if (hint && onQuickAction) {
                  onQuickAction(hint);
                } else {
                  navigate(path);
                }
              }}
              className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm transition-colors
                text-slate-300 hover:bg-slate-700 hover:text-white
                ${isActive ? 'bg-slate-700 text-white' : ''}
              `}
            >
              <Icon className="w-4.5 h-4.5" />
              <span>{label}</span>
            </button>
          );
        })}
      </nav>

      {/* User */}
      <div className="border-t border-slate-700 px-4 py-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 bg-indigo-500 rounded-full flex items-center justify-center text-sm font-medium">
              {user?.name?.[0] || 'T'}
            </div>
            <div>
              <p className="text-sm font-medium">{user?.name || '教师'}</p>
              <p className="text-xs text-slate-400">{user?.user_type === 'teacher' ? '教师' : '用户'}</p>
            </div>
          </div>
          <button
            onClick={() => { logout(); navigate('/login'); }}
            className="text-slate-400 hover:text-white transition"
            title="退出登录"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </div>
    </aside>
  );
}
