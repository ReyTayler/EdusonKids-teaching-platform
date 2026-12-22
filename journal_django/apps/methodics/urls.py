from django.urls import path

from . import views

urlpatterns = [
    path('/courses', views.CoursesView.as_view()),
    path('/courses/reorder', views.CourseReorderView.as_view()),
    path('/courses/<slug:slug>', views.CourseDetailView.as_view()),
    path('/lessons', views.LessonsView.as_view()),
    path('/lessons/reorder', views.LessonReorderView.as_view()),
    path('/lessons/<int:pk>', views.LessonWriteView.as_view()),
    path('/files', views.FileUploadView.as_view()),
]
