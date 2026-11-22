"""Public coach directory and member-side chat (consumed by the Fitopia member app)."""
from django.urls import path

from . import business_views as bv

urlpatterns = [
    path("coaches/", bv.PublicCoachListView.as_view(), name="public-coaches"),
    path("coaches/featured/", bv.FeaturedCoachesView.as_view(), name="public-coaches-featured"),
    path("coaches/<str:handle>/", bv.PublicCoachDetailView.as_view(), name="public-coach-detail"),
    path("my-coach-chats/", bv.StudentChatListView.as_view(), name="my-coach-chats"),
    path("my-coach-chats/<int:link_id>/messages/", bv.StudentChatMessagesView.as_view(), name="my-coach-chat-messages"),
]
