import ReactECharts from 'echarts-for-react';

function ScoreOverviewChart({ report }) {
  const option = {
    title: { text: '成绩概览', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'item' },
    series: [{
      type: 'gauge',
      startAngle: 180,
      endAngle: 0,
      min: 0,
      max: 100,
      radius: '100%',
      center: ['50%', '70%'],
      pointer: { show: true, length: '60%' },
      axisLine: {
        lineStyle: {
          width: 20,
          color: [[0.4, '#ef4444'], [0.7, '#f59e0b'], [1, '#22c55e']],
        },
      },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: { show: false },
      detail: { formatter: '{value}', fontSize: 24, offsetCenter: [0, '20%'] },
      data: [{ value: Math.round(report.overall_avg_score || 0), name: '班级平均分' }],
    }],
  };

  return <ReactECharts option={option} style={{ height: 200 }} />;
}

function KnowledgePointChart({ knowledgeScores }) {
  if (!knowledgeScores?.length) return null;

  const sorted = [...knowledgeScores].sort((a, b) => a.avg_score_rate - b.avg_score_rate);
  const data = sorted.slice(0, 10);

  const option = {
    title: { text: '知识点得分率', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'axis', formatter: '{b}: {c}%' },
    grid: { left: '25%', right: '10%', top: 40, bottom: 20 },
    xAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%' } },
    yAxis: {
      type: 'category',
      data: data.map((d) => d.title),
      axisLabel: { fontSize: 11, width: 80, overflow: 'truncate' },
    },
    series: [{
      type: 'bar',
      data: data.map((d) => ({
        value: Math.round(d.avg_score_rate * 100),
        itemStyle: { color: d.is_weak ? '#ef4444' : d.avg_score_rate < 0.7 ? '#f59e0b' : '#22c55e' },
      })),
      barWidth: 16,
      label: { show: true, position: 'right', formatter: '{c}%', fontSize: 11 },
    }],
  };

  return <ReactECharts option={option} style={{ height: Math.max(200, data.length * 36 + 60) }} />;
}

function ProgressChart({ progress }) {
  if (!progress) return null;

  const planned = Math.round((progress.planned_progress_rate || 0) * 100);
  const actual = Math.round((progress.actual_progress_rate || 0) * 100);

  const option = {
    title: { text: '教学进度对比', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: ['计划进度', '实际进度'] },
    yAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%' } },
    series: [{
      type: 'bar',
      data: [
        { value: planned, itemStyle: { color: '#6366f1' } },
        { value: actual, itemStyle: { color: actual < planned ? '#ef4444' : '#22c55e' } },
      ],
      barWidth: 40,
      label: { show: true, position: 'top', formatter: '{c}%' },
    }],
    grid: { top: 40, bottom: 20, left: 50, right: 20 },
  };

  return <ReactECharts option={option} style={{ height: 200 }} />;
}

function EngagementChart({ behavior }) {
  if (!behavior) return null;

  const option = {
    title: { text: '学习参与度', left: 'center', textStyle: { fontSize: 14 } },
    radar: {
      indicator: [
        { name: '参与度', max: 100 },
        { name: '活跃人数比', max: 100 },
        { name: '学习时长', max: 100 },
      ],
    },
    series: [{
      type: 'radar',
      data: [{
        value: [
          behavior.engagement_score || 0,
          Math.min(100, (behavior.active_student_count / Math.max(1, behavior.total_students || 20)) * 100),
          Math.min(100, (behavior.avg_study_minutes_per_student || 0) / 60 * 100),
        ],
        areaStyle: { color: 'rgba(99, 102, 241, 0.2)' },
        lineStyle: { color: '#6366f1' },
        itemStyle: { color: '#6366f1' },
      }],
    }],
  };

  return <ReactECharts option={option} style={{ height: 220 }} />;
}

function SuggestionList({ suggestions }) {
  if (!suggestions) return null;

  const sections = [
    { label: '进度建议', content: suggestions.pace_suggestion },
    { label: '内容建议', items: suggestions.content_suggestions },
    { label: '方法建议', items: suggestions.method_suggestions },
    { label: '资源建议', items: suggestions.resource_suggestions },
    { label: '参与度建议', items: suggestions.engagement_suggestions },
  ];

  return (
    <div className="space-y-3">
      <h4 className="font-semibold text-gray-800 text-sm">教学调整建议</h4>
      {sections.map(({ label, content, items }) => {
        if (!content && (!items || items.length === 0)) return null;
        return (
          <div key={label}>
            <p className="text-xs font-medium text-gray-500 mb-1">{label}</p>
            {content && <p className="text-sm text-gray-700">{content}</p>}
            {items?.length > 0 && (
              <ul className="space-y-1">
                {items.map((item, i) => (
                  <li key={i} className="text-sm text-gray-700 flex items-start gap-2">
                    <span className="shrink-0 w-1.5 h-1.5 rounded-full bg-indigo-400 mt-1.5" />
                    {item}
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}

export default function AnalyticsCharts({ report }) {
  if (!report) return null;

  return (
    <div className="space-y-6">
      {/* Summary */}
      <div className="grid grid-cols-4 gap-3">
        {[
          { label: '班级人数', value: report.student_count, unit: '人', color: 'bg-blue-50 text-blue-700' },
          { label: '平均分', value: report.overall_avg_score?.toFixed(1), unit: '分', color: 'bg-green-50 text-green-700' },
          { label: '薄弱知识点', value: report.weak_points?.length || 0, unit: '个', color: 'bg-red-50 text-red-700' },
          { label: '参与度', value: report.behavior?.engagement_score || 0, unit: '/100', color: 'bg-purple-50 text-purple-700' },
        ].map(({ label, value, unit, color }) => (
          <div key={label} className={`rounded-xl p-4 ${color}`}>
            <p className="text-xs opacity-70">{label}</p>
            <p className="text-xl font-bold mt-1">{value}<span className="text-sm font-normal ml-0.5">{unit}</span></p>
          </div>
        ))}
      </div>

      {/* Charts grid */}
      <div className="grid grid-cols-2 gap-4">
        <div className="bg-white border border-gray-200 rounded-xl p-4">
          <ScoreOverviewChart report={report} />
        </div>
        <div className="bg-white border border-gray-200 rounded-xl p-4">
          <ProgressChart progress={report.progress} />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div className="bg-white border border-gray-200 rounded-xl p-4">
          <KnowledgePointChart knowledgeScores={report.knowledge_scores} />
        </div>
        <div className="bg-white border border-gray-200 rounded-xl p-4">
          <EngagementChart behavior={report.behavior} />
        </div>
      </div>

      {/* Suggestions */}
      <div className="bg-white border border-gray-200 rounded-xl p-4">
        <SuggestionList suggestions={report.suggestions} />
      </div>

      {/* Summary text */}
      {report.summary && (
        <div className="bg-indigo-50 border border-indigo-200 rounded-xl p-4 text-sm text-indigo-800">
          {report.summary}
        </div>
      )}
    </div>
  );
}
