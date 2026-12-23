from django.urls import path

from .views import ConversationsView, ConversationView, MessagesView

urlpatterns = [
    path('conversations/', ConversationsView.as_view(), name='agent-conversations'),
    path('conversations/<uuid:conversation_id>/', ConversationView.as_view(), name='agent-conversation'),
    path('conversations/<uuid:conversation_id>/messages/', MessagesView.as_view(), name='agent-messages'),
]
