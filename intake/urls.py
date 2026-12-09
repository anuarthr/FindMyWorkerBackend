from django.urls import path

from .views import ProblemIntakeView

urlpatterns = [
    path('', ProblemIntakeView.as_view(), name='problem-intake'),
]
