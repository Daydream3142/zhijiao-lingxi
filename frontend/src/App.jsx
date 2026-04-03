import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ThemeProvider } from './context/ThemeContext';
import { CourseProvider } from './context/CourseContext';
import LoginPage from './pages/LoginPage';
import AppLayout from './components/AppLayout';
import DashboardPage from './pages/DashboardPage';
import TeachingDesignPage from './pages/TeachingDesignPage';
import ExamPage from './pages/ExamPage';
import ResourcesPage from './pages/ResourcesPage';
import GradingPage from './pages/GradingPage';
import AnalyticsPage from './pages/AnalyticsPage';
import UserCenterPage from './pages/UserCenterPage';
import ChatPage from './pages/ChatPage';
import SchedulePage from './pages/SchedulePage';
import KnowledgeGraphPage from './pages/KnowledgeGraphPage';
import HelpPage from './pages/HelpPage';

function ProtectedRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="w-8 h-8 border-4 border-indigo-200 border-t-indigo-600 rounded-full animate-spin" />
      </div>
    );
  }
  return user ? children : <Navigate to="/login" replace />;
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <ThemeProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              element={
                <ProtectedRoute>
                  <CourseProvider>
                    <AppLayout />
                  </CourseProvider>
                </ProtectedRoute>
              }
            >
              <Route index element={<DashboardPage />} />
              <Route path="chat" element={<ChatPage />} />
              <Route path="teaching-design" element={<TeachingDesignPage />} />
              <Route path="exam" element={<ExamPage />} />
              <Route path="resources" element={<ResourcesPage />} />
              <Route path="knowledge-graph" element={<KnowledgeGraphPage />} />
              <Route path="grading" element={<GradingPage />} />
              <Route path="analytics" element={<AnalyticsPage />} />
              <Route path="schedule" element={<SchedulePage />} />
              <Route path="user-center" element={<UserCenterPage />} />
              <Route path="help" element={<HelpPage />} />
            </Route>
          </Routes>
        </ThemeProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
