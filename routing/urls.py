from django.urls import path

from routing import views

urlpatterns = [
    path("route/", views.RoutePlanView.as_view(), name="route-plan"),
    path("route/<str:result_id>/", views.RoutePlanDetailView.as_view(), name="route-detail"),
    path("route/<str:result_id>/map/", views.RoutePlanMapView.as_view(), name="route-map"),
]
