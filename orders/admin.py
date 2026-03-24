"""
orders/admin.py — Register all models with the Django admin panel.
Access at: http://localhost:8000/admin/
"""
from django.contrib import admin
from .models import Product, Inventory, Dealer, Order, OrderItem


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display  = ('sku', 'name', 'price', 'is_active', 'stock_quantity', 'updated_at')
    search_fields = ('sku', 'name')
    list_filter   = ('is_active',)
    ordering      = ('name',)

    def stock_quantity(self, obj):
        try:
            return obj.inventory.quantity
        except Inventory.DoesNotExist:
            return 0
    stock_quantity.short_description = 'Stock'


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display  = ('product', 'quantity', 'updated_by', 'updated_at')
    search_fields = ('product__name', 'product__sku')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Dealer)
class DealerAdmin(admin.ModelAdmin):
    list_display  = ('dealer_code', 'name', 'email', 'phone', 'is_active', 'created_at')
    search_fields = ('dealer_code', 'name', 'email')
    list_filter   = ('is_active',)


class OrderItemInline(admin.TabularInline):
    model  = OrderItem
    extra  = 0
    fields = ('product', 'quantity', 'unit_price', 'line_total')
    readonly_fields = ('line_total',)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display   = ('order_number', 'dealer', 'status', 'total_amount', 'created_at')
    list_filter    = ('status',)
    search_fields  = ('order_number', 'dealer__name')
    readonly_fields = ('order_number', 'total_amount', 'created_at', 'updated_at')
    inlines        = [OrderItemInline]


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display  = ('order', 'product', 'quantity', 'unit_price', 'line_total')
    search_fields = ('order__order_number', 'product__name')
    readonly_fields = ('line_total',)
