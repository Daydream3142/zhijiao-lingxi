import { useState, useEffect } from 'react';
import { Outlet, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import NotificationBell from './NotificationBell';
import { recordHeartbeat } from '../api/dashboardService';
import {
  LayoutDashboard,
  FileText,
  PenTool,
  Search,
  ClipboardCheck,
  BarChart3,
  UserCircle,
  HelpCircle,
  BookOpen,
  LogOut,
  Moon,
  Sun,
  ChevronLeft,
  ChevronRight,
  MessageSquare,
  Calendar,
  Share2,
} from 'lucide-react';

const NAV_ITEMS = [
  { icon: LayoutDashboard, label: '工作台', path: '/' },
  { icon: MessageSquare, label: '智能对话', path: '/chat' },
  { icon: FileText, label: '教学设计', path: '/teaching-design' },
  { icon: PenTool, label: '智能出题', path: '/exam' },
  { icon: Search, label: '教学资源', path: '/resources' },
  { icon: Share2, label: '知识图谱', path: '/knowledge-graph' },
  { icon: ClipboardCheck, label: '智能批改', path: '/grading' },
  { icon: BarChart3, label: '学情分析', path: '/analytics' },
  { icon: Calendar, label: '课表管理', path: '/schedule' },
  { icon: UserCircle, label: '个人中心', path: '/user-center' },
  { icon: HelpCircle, label: '帮助中心', path: '/help' },
];

const BREADCRUMB_MAP = {
  '/': '工作台',
  '/chat': '智能对话',
  '/teaching-design': '教学设计',
  '/exam': '智能出题',
  '/resources': '教学资源',
  '/knowledge-graph': '知识图谱',
  '/grading': '智能批改',
  '/analytics': '学情分析',
  '/schedule': '课表管理',
  '/user-center': '个人中心',
  '/help': '帮助中心',
};

export default function AppLayout() {
  const { user, logout } = useAuth();
  const { darkMode, toggleDarkMode } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(() => {
    return localStorage.getItem('sidebarCollapsed') === 'true';
  });

  function handleCollapse() {
    const next = !collapsed;
    setCollapsed(next);
    localStorage.setItem('sidebarCollapsed', next);
  }

  function handleLogout() {
    logout();
    navigate('/login');
  }

  const currentBreadcrumb = BREADCRUMB_MAP[location.pathname] || '页面';

  // Global heartbeat every 60s
  useEffect(() => {
    const interval = setInterval(() => {
      recordHeartbeat().catch(() => {});
    }, 60000);
    recordHeartbeat().catch(() => {});
    return () => clearInterval(interval);
  }, []);

  return (
    <div className="flex h-screen overflow-hidden bg-gray-50 dark:bg-gray-900">
      {/* Sidebar */}
      <aside
        className={`${
          collapsed ? 'w-16' : 'w-60'
        } bg-slate-800 dark:bg-slate-900 text-white flex flex-col h-screen shrink-0 transition-all duration-200`}
      >
        {/* Logo */}
        <div className="flex items-center gap-3 px-4 py-4 border-b border-slate-700">
          <div className="w-8 h-8 bg-indigo-500 rounded-lg flex items-center justify-center shrink-0">
            <BookOpen className="w-4.5 h-4.5" />
          </div>
          {!collapsed && (
            <div className="overflow-hidden">
              <h1 className="text-sm font-semibold truncate">智教灵犀</h1>
              <p className="text-[10px] text-slate-400">AI 备课助手</p>
            </div>
          )}
        </div>

        {/* Nav */}
        <nav className="flex-1 py-3 px-2 space-y-0.5 overflow-y-auto">
          {NAV_ITEMS.map(({ icon: Icon, label, path }) => {
            const isActive = location.pathname === path;
            return (
              <button
                key={path}
                onClick={() => navigate(path)}
                title={collapsed ? label : undefined}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors
                  ${isActive
                    ? 'bg-indigo-600 text-white'
                    : 'text-slate-300 hover:bg-slate-700 hover:text-white'}
                `}
              >
                <Icon className="w-4.5 h-4.5 shrink-0" />
                {!collapsed && <span className="truncate">{label}</span>}
              </button>
            );
          })}
        </nav>

        {/* Collapse toggle */}
        <button
          onClick={handleCollapse}
          className="mx-2 mb-2 flex items-center justify-center h-8 rounded-lg text-slate-400 hover:text-white hover:bg-slate-700 transition"
        >
          {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
        </button>

        {/* User */}
        <div className="border-t border-slate-700 px-3 py-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 overflow-hidden">
              <div className="w-7 h-7 bg-indigo-500 rounded-full flex items-center justify-center text-xs font-medium shrink-0">
                {user?.name?.[0] || 'T'}
              </div>
              {!collapsed && (
                <div className="overflow-hidden">
                  <p className="text-xs font-medium truncate">{user?.name || '教师'}</p>
                  <p className="text-[10px] text-slate-400">
                    {user?.user_type === 'teacher' ? '教师' : '用户'}
                  </p>
                </div>
              )}
            </div>
            {!collapsed && (
              <button
                onClick={handleLogout}
                className="text-slate-400 hover:text-white transition"
                title="退出登录"
              >
                <LogOut className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>
      </aside>

      {/* Main content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="shrink-0 h-12 border-b border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 flex items-center justify-between px-5">
          <div className="flex items-center gap-2 text-sm">
            <span className="text-gray-400 dark:text-gray-500">智教灵犀</span>
            <span className="text-gray-300 dark:text-gray-600">/</span>
            <span className="text-gray-700 dark:text-gray-200 font-medium">{currentBreadcrumb}</span>
          </div>
          <div className="flex items-center gap-3">
            <NotificationBell />
            <button
              onClick={toggleDarkMode}
              className="w-8 h-8 flex items-center justify-center rounded-lg text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 transition"
              title={darkMode ? '切换到亮色模式' : '切换到深色模式'}
            >
              {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            <div className="flex items-center gap-2">
              <div className="w-7 h-7 bg-indigo-500 rounded-full flex items-center justify-center text-white text-xs font-medium">
                {user?.name?.[0] || 'T'}
              </div>
              <span className="text-sm text-gray-700 dark:text-gray-200 hidden sm:block">
                {user?.name || '教师'}
              </span>
            </div>
          </div>
        </header>

        {/* Page content */}
        <main className="flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
