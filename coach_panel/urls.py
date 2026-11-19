"""پنل مربی — /api/coach-panel/ — فقط نقش coach"""
from django.urls import path, include
from . import views as v

urlpatterns = [
    path("me/", v.CoachMeView.as_view(), name="cp-me"),
    path("my-gyms/", v.CoachMyGymsView.as_view(), name="cp-my-gyms"),

    path("gyms/<int:gym_id>/exercises/", v.ExerciseListCreateView.as_view(), name="cp-exercises"),
    path("gyms/<int:gym_id>/exercises/meta/", v.ExerciseMetaView.as_view(), name="cp-exercise-meta"),
    path("gyms/<int:gym_id>/exercises/<int:pk>/", v.ExerciseDetailView.as_view(), name="cp-exercise-detail"),
    path("gyms/<int:gym_id>/exercises/<int:pk>/favorite/", v.ExerciseFavoriteView.as_view(), name="cp-exercise-favorite"),
    path("gyms/<int:gym_id>/measurements/", v.MeasurementListCreateView.as_view(), name="cp-measurements"),
    path("gyms/<int:gym_id>/measurements/<int:pk>/", v.MeasurementDetailView.as_view(), name="cp-measurement-detail"),
    path("gyms/<int:gym_id>/templates/", v.TemplateListCreateView.as_view(), name="cp-templates"),
    path("gyms/<int:gym_id>/templates/<int:pk>/", v.TemplateDetailView.as_view(), name="cp-template-detail"),
    path("gyms/<int:gym_id>/templates/<int:pk>/apply/", v.TemplateApplyView.as_view(), name="cp-template-apply"),
    path("gyms/<int:gym_id>/training/<int:pk>/duplicate/", v.ProgramDuplicateView.as_view(), name="cp-training-duplicate"),
    path("gyms/<int:gym_id>/students/<int:pk>/report/", v.StudentReportView.as_view(), name="cp-student-report"),
    path("gyms/<int:gym_id>/workouts/", v.WorkoutListCreateView.as_view(), name="cp-workouts"),
    path("gyms/<int:gym_id>/workouts/<int:pk>/", v.WorkoutDetailView.as_view(), name="cp-workout-detail"),
    path("gyms/<int:gym_id>/prs/", v.PRListCreateView.as_view(), name="cp-prs"),
    path("gyms/<int:gym_id>/prs/<int:pk>/", v.PRDetailView.as_view(), name="cp-pr-detail"),
    path("gyms/<int:gym_id>/progress-photos/", v.ProgressPhotoListCreateView.as_view(), name="cp-progress-photos"),
    path("gyms/<int:gym_id>/progress-photos/<int:pk>/", v.ProgressPhotoDetailView.as_view(), name="cp-progress-photo-detail"),
    path("gyms/<int:gym_id>/progress/", v.ProgressChartView.as_view(), name="cp-progress-chart"),
    path("gyms/<int:gym_id>/leaderboard/", v.LeaderboardView.as_view(), name="cp-leaderboard"),
    path("gyms/<int:gym_id>/feed/", v.FeedListCreateView.as_view(), name="cp-feed"),
    path("gyms/<int:gym_id>/feed/<int:pk>/", v.FeedDetailView.as_view(), name="cp-feed-detail"),
    path("gyms/<int:gym_id>/feed/<int:post_id>/like/", v.FeedLikeToggleView.as_view(), name="cp-feed-like"),
    path("gyms/<int:gym_id>/feed/<int:post_id>/comments/", v.FeedCommentListCreateView.as_view(), name="cp-feed-comments"),
    path("gyms/<int:gym_id>/feed/<int:post_id>/comments/<int:pk>/", v.FeedCommentDetailView.as_view(), name="cp-feed-comment-detail"),
    path("gyms/<int:gym_id>/finance/summary/", v.FinanceSummaryView.as_view(), name="cp-finance-summary"),
    path("gyms/<int:gym_id>/finance/fees/", v.FeeListCreateView.as_view(), name="cp-fees"),
    path("gyms/<int:gym_id>/finance/fees/<int:pk>/", v.FeeDetailView.as_view(), name="cp-fee-detail"),
    path("gyms/<int:gym_id>/finance/payments/", v.PaymentListCreateView.as_view(), name="cp-payments"),
    path("gyms/<int:gym_id>/finance/payments/<int:pk>/", v.PaymentDetailView.as_view(), name="cp-payment-detail"),
    path("gyms/<int:gym_id>/appointments/", v.AppointmentListCreateView.as_view(), name="cp-appointments"),
    path("gyms/<int:gym_id>/appointments/<int:pk>/", v.AppointmentDetailView.as_view(), name="cp-appointment-detail"),
    path("gyms/<int:gym_id>/analytics/", v.AnalyticsView.as_view(), name="cp-analytics"),

    # شاگرد / برنامه / آمار از gym_panel.coach
    path("", include("gym_panel.coach_urls")),
]
