from django.urls import path

from . import views

urlpatterns = [
    path('my-genera/', views.my_genera, name='my_genera'),
    path('unchecked/', views.unchecked_names, name='unchecked_names'),
    path(
        'unchecked/<str:genus_name>/', views.unchecked_genus,
        name='unchecked_genus',
    ),
]
