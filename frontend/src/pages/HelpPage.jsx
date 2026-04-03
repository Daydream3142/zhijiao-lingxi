import { useState } from 'react';
import {
  Rocket,
  GraduationCap,
  BarChart3,
  BookOpen,
  HelpCircle,
  ChevronDown,
  Mail,
  Phone,
  MessageCircle,
  Headphones,
} from 'lucide-react';

/* --- Quick Start Features --- */
const FEATURES = [
  {
    icon: GraduationCap,
    title: '智能备课',
    description: '基于AI技术，快速生成个性化教案，支持多种教学模式，让备课更高效。',
    color: 'bg-indigo-100 dark:bg-indigo-900/30 text-indigo-600 dark:text-indigo-400',
  },
  {
    icon: BarChart3,
    title: '学情分析',
    description: '实时跟踪学生学习数据，智能分析知识点掌握情况，精准定位薄弱环节。',
    color: 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-600 dark:text-emerald-400',
  },
  {
    icon: BookOpen,
    title: '资源管理',
    description: '海量教学资源库，支持智能推荐和快速检索，轻松管理教学素材。',
    color: 'bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400',
  },
];

/* --- FAQ Items --- */
const FAQ_ITEMS = [
  {
    question: '如何开始使用智能备课功能？',
    answer:
      '进入"教学设计"页面，选择目标课程和章节，配置课时数与教学模式，点击"生成教案"按钮即可。AI 将根据您的需求自动生成完整的教学方案，生成后还可通过精调功能进行微调。',
  },
  {
    question: '如何查看学生的学习情况？',
    answer:
      '在"学情分析"页面中，您可以查看班级整体学习进度、知识点掌握度分布、成绩趋势、高频错题分析等多维度数据，帮助您精准了解学生的学习状态。',
  },
  {
    question: '如何管理和使用教学资源？',
    answer:
      '在"资源管理"页面中，您可以通过关键词搜索或按类型筛选资源。系统内置了丰富的教学资源库，包括文档、视频、PPT、图片等多种格式，还可以将常用资源加入收藏。',
  },
];

/* --- Contact Cards --- */
const CONTACTS = [
  {
    icon: Mail,
    title: '邮件支持',
    detail: 'support@example.com',
    color: 'bg-indigo-100 dark:bg-indigo-900/30 text-indigo-600 dark:text-indigo-400',
  },
  {
    icon: Phone,
    title: '电话支持',
    detail: '400-888-8888',
    color: 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-600 dark:text-emerald-400',
  },
  {
    icon: MessageCircle,
    title: '在线客服',
    detail: '工作日 9:00-18:00',
    color: 'bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400',
  },
];

/* --- Accordion Item --- */
function FaqItem({ item }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden">
      <button
        onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between px-5 py-4 text-left bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-750 transition"
      >
        <span className="text-sm font-medium text-gray-700 dark:text-gray-200">
          {item.question}
        </span>
        <ChevronDown
          className={`w-4 h-4 text-gray-400 shrink-0 transition-transform duration-200 ${
            open ? 'rotate-180' : ''
          }`}
        />
      </button>
      {open && (
        <div className="px-5 pb-4 bg-white dark:bg-gray-800 text-sm text-gray-500 dark:text-gray-400 leading-relaxed">
          {item.answer}
        </div>
      )}
    </div>
  );
}

export default function HelpPage() {
  return (
    <div className="p-6 max-w-[1200px] mx-auto space-y-10">

      {/* ========== Quick Start Section ========== */}
      <section className="space-y-5">
        <div className="flex items-center gap-2">
          <Rocket className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">
            快速入门
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {FEATURES.map((feat) => {
            const Icon = feat.icon;
            return (
              <div
                key={feat.title}
                className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-6 space-y-4"
              >
                <div
                  className={`w-12 h-12 rounded-lg flex items-center justify-center ${feat.color}`}
                >
                  <Icon className="w-6 h-6" />
                </div>
                <h3 className="text-base font-semibold text-gray-800 dark:text-gray-100">
                  {feat.title}
                </h3>
                <p className="text-sm text-gray-500 dark:text-gray-400 leading-relaxed">
                  {feat.description}
                </p>
              </div>
            );
          })}
        </div>
      </section>

      {/* ========== FAQ Section ========== */}
      <section className="space-y-5">
        <div className="flex items-center gap-2">
          <HelpCircle className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">
            常见问题
          </h2>
        </div>

        <div className="space-y-3">
          {FAQ_ITEMS.map((item, i) => (
            <FaqItem key={i} item={item} />
          ))}
        </div>
      </section>

      {/* ========== Contact Section ========== */}
      <section className="space-y-5">
        <div className="flex items-center gap-2">
          <Headphones className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">
            联系我们
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {CONTACTS.map((contact) => {
            const Icon = contact.icon;
            return (
              <div
                key={contact.title}
                className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl p-6 flex flex-col items-center text-center space-y-3"
              >
                <div
                  className={`w-12 h-12 rounded-lg flex items-center justify-center ${contact.color}`}
                >
                  <Icon className="w-6 h-6" />
                </div>
                <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100">
                  {contact.title}
                </h3>
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  {contact.detail}
                </p>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
