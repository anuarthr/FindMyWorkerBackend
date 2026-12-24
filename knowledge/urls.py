from django.urls import path

from .views import KnowledgeAnswerView, KnowledgeView

urlpatterns = [
    path('', KnowledgeView.as_view(), name='knowledge'),
    path('answer/', KnowledgeAnswerView.as_view(), name='knowledge-answer'),
]
