from django.urls import path, include
from rest_framework_nested import routers
from rest_framework.routers import DefaultRouter

from .views import (
    ProductViewSet, DealerViewSet, OrderViewSet,
    OrderItemViewSet, InventoryViewSet,
)

router = DefaultRouter()
router.register(r'products', ProductViewSet, basename='product')
router.register(r'dealers', DealerViewSet, basename='dealer')
router.register(r'orders', OrderViewSet, basename='order')
router.register(r'inventory', InventoryViewSet, basename='inventory')

# Nested: /api/orders/{order_pk}/items/
orders_router = routers.NestedDefaultRouter(router, r'orders', lookup='order')
orders_router.register(r'items', OrderItemViewSet, basename='order-items')

urlpatterns = [
    path('', include(router.urls)),
    path('', include(orders_router.urls)),
]
