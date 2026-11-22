"""Public coach directory and member-side chat (consumed by the Fitopia member app)."""
from django.urls import path

from . import business_views as bv
from . import coaching_views as cv

urlpatterns = [
    path("coaches/", bv.PublicCoachListView.as_view(), name="public-coaches"),
    path("coaches/featured/", bv.FeaturedCoachesView.as_view(), name="public-coaches-featured"),
    path("coaches/<str:handle>/", bv.PublicCoachDetailView.as_view(), name="public-coach-detail"),
    path("my-coach-chats/", bv.StudentChatListView.as_view(), name="my-coach-chats"),
    path("my-coach-chats/<int:link_id>/messages/", bv.StudentChatMessagesView.as_view(), name="my-coach-chat-messages"),
    path("my-coaching/requests/", cv.MyRequestsView.as_view(), name="my-coaching-requests"),
    path("my-coaching/requests/<int:pk>/cancel/", cv.MyRequestCancelView.as_view(), name="my-coaching-request-cancel"),
    path("my-coaching/coaches/", cv.MyCoachesView.as_view(), name="my-coaching-coaches"),
    path("my-coaching/receipts/", cv.MyReceiptsView.as_view(), name="my-coaching-receipts"),
    path("my-coaching/exercises/<int:pk>/", cv.MyExerciseView.as_view(), name="my-coaching-exercise"),
]
