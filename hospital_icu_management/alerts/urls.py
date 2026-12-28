from django.urls import path

from monitoring.views import alert_response

from . import views

urlpatterns = [
    path('', views.alerts_list, name='alerts_list'),
    path('response/', alert_response, name='alert_response'),
]
