"""
URL маршруты для раздела dashboard.

Монтируются в config/urls.py как:
  path('api/admin/dashboard', include('apps.dashboard.urls'))

APPEND_SLASH=False — пути без trailing slash (зеркало Express).
Литеральные пути (/revenue, /unfilled-lessons) не конфликтуют с корнем ''.
"""
from django.urls import path

from apps.dashboard.fill_views import LessonReportCountsView, UnfilledLessonsView
from apps.dashboard.missed_views import MissedMeetingDetailView, MissedLessonDecisionView, MissedLessonDetailView, MissedLessonQueueView
from apps.dashboard.views import DashboardRevenueView, DashboardView

urlpatterns = [
    path('', DashboardView.as_view(), name='dashboard'),
    path('/revenue', DashboardRevenueView.as_view(), name='dashboard-revenue'),
    path('/unfilled-lessons', UnfilledLessonsView.as_view(), name='dashboard-unfilled-lessons'),
    path('/missed-lessons', MissedLessonQueueView.as_view(), name='dashboard-missed-lessons'),
    path('/lesson-report-counts', LessonReportCountsView.as_view(), name='dashboard-lesson-report-counts'),
    path('/missed-meetings/<int:meeting_id>', MissedMeetingDetailView.as_view(), name='dashboard-missed-meeting'),
    path('/missed-lessons/<int:pk>', MissedLessonDetailView.as_view(), name='dashboard-missed-lesson'),
    path('/missed-lessons/<int:pk>/resolve', MissedLessonDecisionView.as_view(), name='dashboard-resolve-missed-lesson'),
]
