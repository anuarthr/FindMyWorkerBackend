from django.urls import path

from .views import AgreementsView

# Under api/orders/, next to the other endpoints of an order.
urlpatterns = [
    path('<int:pk>/agreements/', AgreementsView.as_view(), name='order-agreements'),
]
