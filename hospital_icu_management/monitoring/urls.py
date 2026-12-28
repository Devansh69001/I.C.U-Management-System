from django.urls import path

from . import dashboards, views

urlpatterns = [
    path('', views.dashboard, name='icu_dashboard'),
    path('patients/<int:pk>/', views.patient_monitor, name='patient_monitor'),
    path('api/dashboard/', views.dashboard_api, name='monitoring_dashboard_api'),
    path('api/patients/<int:pk>/', views.patient_api, name='monitoring_patient_api'),
    path('api/patients/<int:pk>/observations/', views.observation_create, name='monitoring_observation_create'),
    path('api/alerts/feed/', views.alerts_feed, name='monitoring_alerts_feed'),
    path('alerts/<int:pk>/acknowledge/', views.alert_acknowledge, name='alert_acknowledge'),
    path('alerts/<int:pk>/resolve/', views.alert_resolve, name='alert_resolve'),
    path('patients/<int:pk>/discharge/', dashboards.discharge_patient, name='patient_discharge'),
    path('audit/', dashboards.audit_log, name='audit_log'),
    path('accounts/<int:staff_pk>/approve/', dashboards.approve_account, name='approve_account'),
]
