import { useState, useCallback, useRef } from 'react';
import { postSSE, patch, get, post, del } from '../api/client';
import { confirmQuestions } from '../api/questionService';

/**
 * Custom hook for SSE-based chat with the agent backend.
 * Supports multiple sessions with server-side persistence.
 */
export function useChat(pageKey = 'chat') {
  const [messages, setMessages] = useState(() => {
    try {
      const saved = sessionStorage.getItem(`${pageKey}_messages`);
      return saved ? JSON.parse(saved) : [];
    } catch { return []; }
  });
  const [loading, setLoading] = useState(false);
  const [teachingPlan, _setTeachingPlan] = useState(() => {
    try {
      const saved = sessionStorage.getItem(`${pageKey}_teachingPlan`);
      return saved ? JSON.parse(saved) : null;
    } catch { return null; }
  });
  const [resources, setResources] = useState([]);
  const [questionSet, setQuestionSet] = useState(null);
  const [analyticsReport, setAnalyticsReport] = useState(null);
  const [currentAgent, setCurrentAgent] = useState('');
  const [planVariants, setPlanVariants] = useState(null);
  const [planId, _setPlanId] = useState(() => sessionStorage.getItem(`${pageKey}_planId`) || null);

  // Multi-session state
  const [sessionId, setSessionId] = useState(() => sessionStorage.getItem(`${pageKey}_sessionId`) || null);
  const [sessions, setSessions] = useState([]);
  const sessionRef = useRef(null);

  // Keep sessionRef in sync
  if (sessionId) sessionRef.current = sessionId;

  // Wrapped setters that sync to sessionStorage
  function setTeachingPlan(plan) {
    _setTeachingPlan(plan);
    if (plan) {
      sessionStorage.setItem(`${pageKey}_teachingPlan`, JSON.stringify(plan));
    } else {
      sessionStorage.removeItem(`${pageKey}_teachingPlan`);
    }
  }

  function setPlanId(id) {
    _setPlanId(id);
    if (id) {
      sessionStorage.setItem(`${pageKey}_planId`, id);
    } else {
      sessionStorage.removeItem(`${pageKey}_planId`);
    }
  }

  function _setSessionIdPersist(id) {
    setSessionId(id);
    sessionRef.current = id;
    if (id) {
      sessionStorage.setItem(`${pageKey}_sessionId`, id);
    } else {
      sessionStorage.removeItem(`${pageKey}_sessionId`);
    }
  }

  function persistMessages(msgs) {
    try {
      sessionStorage.setItem(`${pageKey}_messages`, JSON.stringify(msgs));
    } catch { /* quota exceeded, ignore */ }
  }

  // ── Session management ──────────────────────────────────────

  const loadSessions = useCallback(async (courseId) => {
    try {
      const res = await get(`/teaching-design/sessions?course_id=${courseId}&scope=${pageKey}`);
      const list = res.data || [];
      setSessions(list);
      return list;
    } catch {
      setSessions([]);
      return [];
    }
  }, [pageKey]);

  const createNewSession = useCallback(async (courseId, title = '新对话') => {
    // Clear local state immediately before async call to prevent race conditions
    setMessages([]);
    persistMessages([]);
    setTeachingPlan(null);
    setPlanId(null);
    setResources([]);
    try {
      const res = await post('/teaching-design/sessions', { course_id: courseId, title, scope: pageKey });
      const newSession = res.data;
      setSessions((prev) => [...prev, newSession]);
      _setSessionIdPersist(newSession.session_id);
      return newSession;
    } catch (err) {
      console.error('创建会话失败', err);
      return null;
    }
  }, []);

  const saveCurrentMessages = useCallback(async (courseId, sid, msgs) => {
    if (!sid || !courseId) return;
    try {
      await post(`/teaching-design/sessions/${sid}/messages`, {
        course_id: courseId,
        messages: msgs,
      });
    } catch { /* ignore */ }
  }, []);

  const switchSession = useCallback(async (targetId, courseId) => {
    if (targetId === sessionRef.current) return;

    // Save current session messages first
    const currentMsgs = JSON.parse(sessionStorage.getItem(`${pageKey}_messages`) || '[]');
    if (sessionRef.current && courseId) {
      await saveCurrentMessages(courseId, sessionRef.current, currentMsgs);
    }

    // Load target session messages
    _setSessionIdPersist(targetId);
    try {
      const res = await get(`/teaching-design/sessions/${targetId}/messages`);
      const msgs = res.data || [];
      setMessages(msgs);
      persistMessages(msgs);

      // Restore teachingPlan and planId from the last assistant message with teachingPlan
      let restoredPlan = null;
      let restoredPlanId = null;
      for (let i = msgs.length - 1; i >= 0; i--) {
        if (msgs[i].teachingPlan) {
          restoredPlan = msgs[i].teachingPlan;
          restoredPlanId = restoredPlan.plan_id || null;
          break;
        }
      }
      setTeachingPlan(restoredPlan);
      setPlanId(restoredPlanId);
      setResources([]);
    } catch {
      setMessages([]);
      persistMessages([]);
      setTeachingPlan(null);
      setPlanId(null);
      setResources([]);
    }
  }, [saveCurrentMessages]);

  const deleteSession = useCallback(async (targetId, courseId) => {
    try {
      await del(`/teaching-design/sessions/${targetId}?course_id=${courseId}&scope=${pageKey}`);
      setSessions((prev) => prev.filter((s) => s.session_id !== targetId));
      // If deleting the active session, clear state
      if (targetId === sessionRef.current) {
        _setSessionIdPersist(null);
        setMessages([]);
        persistMessages([]);
        setTeachingPlan(null);
        setPlanId(null);
        setResources([]);
      }
    } catch (err) {
      console.error('删除会话失败', err);
    }
  }, []);

  // ── Send message ────────────────────────────────────────────

  const sendMessage = useCallback(async (text, courseId, context = undefined) => {
    setLoading(true);
    setCurrentAgent('orchestrator');

    // Add user message
    let updatedMessages;
    setMessages((prev) => {
      updatedMessages = [...prev, { role: 'user', content: text }];
      persistMessages(updatedMessages);
      return updatedMessages;
    });

    try {
      const body = {
        message: text,
        session_id: sessionRef.current,
        course_id: courseId,
      };
      if (context) body.context = context;
      const stream = postSSE('/agent/chat', body);

      let assistantMsg = '';
      let plan = null;
      let res = [];
      let qset = null;
      let analytics = null;
      let variantsLocal = null;

      for await (const { event, data } of stream) {
        switch (event) {
          case 'intent':
            // Do NOT override sessionRef from server — client session_id is authoritative
            setCurrentAgent(`${data.intent}`);
            break;

          case 'agent_start':
            setCurrentAgent(data.agent);
            break;

          case 'agent_output':
            if (data.action === 'plan_variants' && data.output) {
              variantsLocal = data.output;
              setPlanVariants(data.output);
            } else if (data.agent === 'teaching_design' && data.output && data.output.title) {
              plan = data.output;
              setTeachingPlan(plan);
              if (data.output.plan_id) setPlanId(data.output.plan_id);
            } else if ((data.agent === 'resource' || data.agent === 'resource_question_parallel') && Array.isArray(data.output)) {
              res = data.output;
              setResources(res);
              if (data.question_set) {
                qset = data.question_set;
                setQuestionSet(qset);
              }
            }
            break;

          case 'final':
            if (data.plan_variants) {
              variantsLocal = data.plan_variants;
              setPlanVariants(data.plan_variants);
            }
            if (data.teaching_plan) {
              plan = data.teaching_plan;
              setTeachingPlan(plan);
            }
            if (data.resources?.length) {
              res = data.resources;
              setResources(res);
            }
            if (data.question_set) {
              qset = data.question_set;
              setQuestionSet(qset);
            }
            if (data.analytics_report) {
              analytics = data.analytics_report;
              setAnalyticsReport(analytics);
            }
            if (data.messages?.length) {
              const last = data.messages[data.messages.length - 1];
              if (last.role === 'assistant') assistantMsg = last.content;
            }
            break;

          case 'error':
            assistantMsg = `[错误] ${data.message || '未知错误'}`;
            break;
        }
      }

      let finalMessages;
      setMessages((prev) => {
        finalMessages = [
          ...prev,
          {
            role: 'assistant',
            content: assistantMsg || '已完成处理。',
            teachingPlan: plan,
            planVariants: variantsLocal,
            resources: res.length > 0 ? res : undefined,
            questionSet: qset,
            analyticsReport: analytics,
          },
        ];
        persistMessages(finalMessages);
        return finalMessages;
      });

      // Auto-save messages to server
      if (sessionRef.current && courseId) {
        // Use a slight delay to ensure state update
        setTimeout(() => {
          const msgs = JSON.parse(sessionStorage.getItem(`${pageKey}_messages`) || '[]');
          saveCurrentMessages(courseId, sessionRef.current, msgs);
        }, 100);
      }
    } catch (err) {
      setMessages((prev) => {
        const next = [...prev, { role: 'assistant', content: `[请求失败] ${err.message}` }];
        persistMessages(next);
        return next;
      });
    } finally {
      setLoading(false);
      setCurrentAgent('');
    }
  }, [saveCurrentMessages]);

  const selectVariant = useCallback(async (index, courseId) => {
    if (!planVariants) return;
    sendMessage(
      `我选择方案 ${String.fromCharCode(65 + index)}`,
      courseId,
      { plan_variants: planVariants, selected_variant: index },
    );
    setPlanVariants(null);
  }, [planVariants, sendMessage]);

  const refinePlan = useCallback(async (target, instruction, referencePlans = []) => {
    if (!planId) return;
    setLoading(true);
    try {
      const body = {
        refine_target: target,
        instruction,
        session_id: sessionRef.current || '',
      };
      if (referencePlans.length > 0) {
        body.reference_plans = referencePlans;
      }
      const res = await patch(`/agent/lesson-plan/${planId}/refine`, body);
      if (res.data?.updated_plan) {
        setTeachingPlan(res.data.updated_plan);
        if (res.data.plan_id) setPlanId(res.data.plan_id);
        setMessages((prev) => {
          const next = [
            ...prev,
            { role: 'user', content: `[精调] ${instruction}` },
            {
              role: 'assistant',
              content: '教案已更新。',
              teachingPlan: res.data.updated_plan,
            },
          ];
          persistMessages(next);
          return next;
        });
      }
    } catch (err) {
      setMessages((prev) => {
        const next = [...prev, { role: 'assistant', content: `[精调失败] ${err.message}` }];
        persistMessages(next);
        return next;
      });
    } finally {
      setLoading(false);
    }
  }, [planId]);

  const publishPlan = useCallback(async (planId) => {
    await patch(`/teaching-design/plans/${planId}/publish`, {});
  }, []);

  const saveQuestions = useCallback(async (questionSet) => {
    const draftId = questionSet.draft_id;
    if (!draftId) throw new Error('无 draft_id，无法保存');
    await confirmQuestions({
      draft_id: draftId,
      course_id: questionSet.course_id || '',
      title: questionSet.chapter ? `${questionSet.chapter} 测试` : '测试题',
    });
  }, []);

  return {
    messages,
    loading,
    teachingPlan,
    resources,
    questionSet,
    analyticsReport,
    currentAgent,
    planId,
    sessionId,
    sessions,
    sendMessage,
    refinePlan,
    selectVariant,
    planVariants,
    setTeachingPlan,
    setPlanId,
    publishPlan,
    saveQuestions,
    loadSessions,
    createNewSession,
    switchSession,
    deleteSession,
    saveCurrentMessages,
  };
}
