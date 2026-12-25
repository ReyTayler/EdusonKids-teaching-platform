import { Suspense, lazy } from 'react';
import type { ReactNode } from 'react';
import { createBrowserRouter, createRoutesFromElements, RouterProvider, Route, Navigate } from 'react-router-dom';
import { AuthGate } from './components/shell/AuthGate';
import { TeacherShell } from './components/shell/TeacherShell';
import CalendarPage from './pages/calendar/CalendarPage';
import GroupsPage from './pages/groups/GroupsPage';
import GroupDetailPage from './pages/groups/GroupDetailPage';
import MyLessonsPage from './pages/lessons/MyLessonsPage';
import PayrollPage from './pages/payroll/PayrollPage';

// Wiki грузится отдельным чанком: её читалка тянет рендерер документов
// (@tiptap/static-renderer) и подсветку кода — 120+ КБ, которые не нужны ни в
// календаре, ни в отчёте, то есть на пяти экранах из шести.
const KnowledgeLibraryPage = lazy(() => import('./pages/knowledge/KnowledgeLibraryPage'));
const KnowledgeDocumentPage = lazy(() => import('./pages/knowledge/KnowledgeDocumentPage'));
const MethodicsPage = lazy(() => import('./pages/methodics/MethodicsPage'));
const SchedulePage = lazy(() => import('./pages/schedule/SchedulePage'));
const ReportPage = lazy(() => import('./pages/report/ReportPage'));

// basename роутера = Vite base ('/teacher/' в финале, '/teacher-next/' в preview).
// Маршруты/ссылки — ОТНОСИТЕЛЬНЫЕ (без префикса), чтобы один код работал под обоими
// путями. import.meta.env.BASE_URL приходит с завершающим '/' — срезаем для basename.
const basename = import.meta.env.BASE_URL.replace(/\/$/, '');

const router = createBrowserRouter(createRoutesFromElements(<>
        <Route element={<AuthGate />}>
          <Route element={<TeacherShell />}>
            <Route path="/" element={<Navigate to="/calendar" replace />} />
            <Route path="/calendar" element={<CalendarPage />} />
            <Route path="/reports" element={<Lazy><ReportPage /></Lazy>} />
            <Route path="/schedule" element={<Lazy><SchedulePage /></Lazy>} />
            <Route path="/groups" element={<GroupsPage />} />
            <Route path="/groups/:group" element={<GroupDetailPage />} />
            <Route path="/lessons" element={<MyLessonsPage />} />
            <Route path="/payroll" element={<PayrollPage />} />
            <Route
              path="/knowledge"
              element={<Lazy><KnowledgeLibraryPage /></Lazy>}
            />
            <Route
              path="/knowledge/:id"
              element={<Lazy><KnowledgeDocumentPage /></Lazy>}
            />
            <Route path="/methodics/:slug?" element={<Lazy><MethodicsPage /></Lazy>} />
            <Route path="*" element={<Navigate to="/calendar" replace />} />
          </Route>
        </Route>
</>), { basename });

export function App() {
  return <RouterProvider router={router} />;
}

/** Заглушка на время загрузки чанка — тот же скелет, что и у прочих экранов. */
function Lazy({ children }: { children: ReactNode }) {
  return <Suspense fallback={<div className="cal-skel" />}>{children}</Suspense>;
}
