from django.urls import path

from . import handover, views

urlpatterns = [
    path('', views.hub_search, name='records_search'),
    path('patients/<int:pk>/', views.patient_record, name='patient_record'),
    path('patients/<int:pk>/timeline/', views.patient_timeline, name='patient_timeline'),
    path('patients/<int:pk>/flag-duplicate/', views.flag_duplicate, name='flag_duplicate'),
    path('documents/', views.document_list, name='document_list'),
    path('documents/upload/', views.document_upload, name='document_upload'),
    path('documents/<int:pk>/', views.document_detail, name='document_detail'),
    path('documents/<int:pk>/file/', views.document_file, name='document_file'),
    path('duplicates/', views.duplicates_review, name='duplicates_review'),
    path('audit/', views.record_audit, name='record_audit'),
    path('handover/', handover.handover_home, name='handover_home'),
    path('handover/<int:pk>/', handover.handover_detail, name='handover_detail'),
]
