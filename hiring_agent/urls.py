from django.urls import path

from .views import AvailabilityView, ConversationsView, ConversationView, MessagesView

urlpatterns = [
    path('', AvailabilityView.as_view(), name='agent'),
    path('conversations/', ConversationsView.as_view(), name='agent-conversations'),
    path('conversations/<uuid:conversation_id>/', ConversationView.as_view(), name='agent-conversation'),
    path('conversations/<uuid:conversation_id>/messages/', MessagesView.as_view(), name='agent-messages'),
]
