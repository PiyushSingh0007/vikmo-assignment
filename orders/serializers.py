"""
orders/serializers.py

Serializers for all 5 models.
Different serializers are used for different contexts (list vs detail vs create vs update)
to avoid over-fetching and keep responses lean.
"""
from rest_framework import serializers
from .models import Product, Inventory, Dealer, Order, OrderItem


# ── Inventory ────────────────────────────────────────────────────────────

class InventorySerializer(serializers.ModelSerializer):
    """Read-only inventory snapshot — used inside ProductDetailSerializer."""
    class Meta:
        model = Inventory
        fields = ['id', 'quantity', 'updated_by', 'updated_at']
        read_only_fields = ['updated_at']


class InventoryUpdateSerializer(serializers.ModelSerializer):
    """Admin stock adjustment — validates quantity >= 0."""
    class Meta:
        model = Inventory
        fields = ['quantity', 'updated_by']

    def validate_quantity(self, value):
        if value < 0:
            raise serializers.ValidationError("Stock quantity cannot be negative.")
        return value


# ── Product ──────────────────────────────────────────────────────────────

class ProductSerializer(serializers.ModelSerializer):
    """
    Standard product representation.
    stock_quantity is derived from the related Inventory record.
    Creating a product automatically creates Inventory(quantity=0).
    """
    stock_quantity = serializers.SerializerMethodField(
        help_text="Current available stock from Inventory record"
    )

    class Meta:
        model = Product
        fields = [
            'id', 'sku', 'name', 'description', 'price',
            'is_active', 'stock_quantity', 'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_stock_quantity(self, obj):
        try:
            return obj.inventory.quantity
        except Inventory.DoesNotExist:
            return 0

    def create(self, validated_data):
        """Create product and auto-initialise its Inventory record."""
        product = super().create(validated_data)
        Inventory.objects.create(product=product, quantity=0)
        return product


class ProductDetailSerializer(ProductSerializer):
    """Extended product view — includes full nested inventory object."""
    inventory = InventorySerializer(read_only=True)

    class Meta(ProductSerializer.Meta):
        fields = ProductSerializer.Meta.fields + ['inventory']


# ── Dealer ───────────────────────────────────────────────────────────────

class OrderListSerializer(serializers.ModelSerializer):
    """Compact order representation for list views and dealer's recent_orders."""
    dealer_name = serializers.CharField(source='dealer.name', read_only=True)
    item_count = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            'id', 'order_number', 'dealer', 'dealer_name',
            'status', 'total_amount', 'item_count', 'created_at', 'updated_at',
        ]

    def get_item_count(self, obj):
        return obj.items.count()


class DealerSerializer(serializers.ModelSerializer):
    """Standard dealer representation with total order count."""
    total_orders = serializers.SerializerMethodField()

    class Meta:
        model = Dealer
        fields = [
            'id', 'dealer_code', 'name', 'email', 'phone',
            'address', 'is_active', 'total_orders', 'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_total_orders(self, obj):
        return obj.orders.count()


class DealerDetailSerializer(DealerSerializer):
    """Extended dealer view — includes last 5 orders."""
    recent_orders = serializers.SerializerMethodField()

    class Meta(DealerSerializer.Meta):
        fields = DealerSerializer.Meta.fields + ['recent_orders']

    def get_recent_orders(self, obj):
        orders = obj.orders.order_by('-created_at')[:5]
        return OrderListSerializer(orders, many=True).data


# ── Order ────────────────────────────────────────────────────────────────

class OrderItemSerializer(serializers.ModelSerializer):
    """Full order item representation including product name and SKU."""
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_sku  = serializers.CharField(source='product.sku',  read_only=True)

    class Meta:
        model = OrderItem
        fields = [
            'id', 'product', 'product_name', 'product_sku',
            'quantity', 'unit_price', 'line_total', 'created_at',
        ]
        read_only_fields = ['line_total', 'created_at']


class OrderItemCreateSerializer(serializers.ModelSerializer):
    """Minimal input for adding an item to an order. unit_price is set by the view."""
    class Meta:
        model = OrderItem
        fields = ['product', 'quantity']

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError("Quantity must be at least 1.")
        return value


class OrderSerializer(serializers.ModelSerializer):
    """
    Full order detail — includes all nested line items.
    Used for retrieve, confirm response, deliver response.
    """
    items       = OrderItemSerializer(many=True, read_only=True)
    dealer_name = serializers.CharField(source='dealer.name', read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'order_number', 'dealer', 'dealer_name',
            'status', 'total_amount', 'notes', 'items',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'order_number', 'status', 'total_amount', 'created_at', 'updated_at',
        ]


class OrderCreateSerializer(serializers.ModelSerializer):
    """
    Input for creating a new Draft order.
    Accepts an optional 'items' array to pre-populate line items.
    unit_price is automatically snapshotted from the current product price.
    """
    items = OrderItemCreateSerializer(many=True, write_only=True, required=False)

    class Meta:
        model = Order
        fields = ['dealer', 'notes', 'items']

    def create(self, validated_data):
        items_data = validated_data.pop('items', [])
        order = Order.objects.create(**validated_data)
        for item_data in items_data:
            product = item_data['product']
            OrderItem.objects.create(
                order=order,
                product=product,
                quantity=item_data['quantity'],
                unit_price=product.price,  # price locked at creation time
            )
        order.recalculate_total()
        return order


class OrderUpdateSerializer(serializers.ModelSerializer):
    """Only the notes field may be updated on a Draft order."""
    class Meta:
        model = Order
        fields = ['notes']
