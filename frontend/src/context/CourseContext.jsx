import { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { useAuth } from './AuthContext';

const CourseContext = createContext(null);

export function CourseProvider({ children }) {
  const { user } = useAuth();
  const [courses, setCourses] = useState([]);
  const [selectedCourseId, setSelectedCourseId] = useState('');
  const [chapters, setChapters] = useState([]);
  const [outlines, setOutlines] = useState([]);
  const [selectedChapterId, setSelectedChapterId] = useState('');
  const [loading, setLoading] = useState(false);

  const fetchCourses = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    try {
      const { getCourses } = await import('../api/courseService');
      const data = await getCourses();
      setCourses(data || []);
      if (data?.length && !selectedCourseId) {
        setSelectedCourseId(data[0].course_id);
      }
    } catch {
      setCourses([]);
    } finally {
      setLoading(false);
    }
  }, [user, selectedCourseId]);

  const fetchChapters = useCallback(async (courseId) => {
    if (!courseId) {
      setChapters([]);
      return;
    }
    try {
      const { getChapters } = await import('../api/courseService');
      const data = await getChapters(courseId);
      setChapters(data || []);
    } catch {
      setChapters([]);
    }
  }, []);

  const fetchOutlines = useCallback(async (courseId) => {
    if (!courseId) {
      setOutlines([]);
      return;
    }
    try {
      const { getOutlines } = await import('../api/outlineService');
      const data = await getOutlines(courseId);
      setOutlines(data || []);
    } catch {
      setOutlines([]);
    }
  }, []);

  useEffect(() => {
    fetchCourses();
  }, [fetchCourses]);

  useEffect(() => {
    if (selectedCourseId) {
      fetchChapters(selectedCourseId);
      fetchOutlines(selectedCourseId);
      setSelectedChapterId('');
    }
  }, [selectedCourseId, fetchChapters, fetchOutlines]);

  return (
    <CourseContext.Provider
      value={{
        courses,
        selectedCourseId,
        setSelectedCourseId,
        chapters,
        outlines,
        selectedChapterId,
        setSelectedChapterId,
        loading,
        refreshCourses: fetchCourses,
        refreshOutlines: () => fetchOutlines(selectedCourseId),
      }}
    >
      {children}
    </CourseContext.Provider>
  );
}

export function useCourse() {
  const ctx = useContext(CourseContext);
  if (!ctx) throw new Error('useCourse must be used within CourseProvider');
  return ctx;
}
