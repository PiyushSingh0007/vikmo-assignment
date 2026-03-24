"""
orders/views.py

Five ViewSets covering all API endpoints.
ALL business logic lives here — not in serializers or models.

  ProductViewSet    — CRUD + search
  DealerViewSet     — CRUD + search
  OrderViewSet      — CRUD + confirm/deliver/summary actions
  OrderItemViewSet  — Nested CRUD under orders
  InventoryViewSet  — Admin stock management
"""
from django.db import transaction
from django.db.models import Q, Sum, Count
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import Product, Inventory, Dealer, Order, OrderItem
from .serializers import (
    ProductSerializer, ProductDetailSerializer,
    DealerSerializer, DealerDetailSerializer,
    OrderSerializer, OrderListSerializer, OrderCreateSerializer, OrderUpdateSerializer,
    OrderItemSerializer, OrderItemCreateSerializer,
    InventoryUpdateSerializer,
)


class ProductViewSet(viewsets.ModelViewSet):
    """
    CRUD for products.
    GET  /api/products/         — list with stock_quantity
    POST /api/products/         — create; auto-initialises Inventory(qty=0)
    GET  /api/products/{id}/    — detail with nested inventory
    PUT  /api/products/{id}/    — update
    DELETE /api/products/{id}/  — delete (blocked if in confirmed/delivered orders)

    Query params: ?search=<str>   (matches name OR sku, case-insensitive)
                  ?is_active=true/false
    """
    queryset = Product.objects.select_related('inventory').all()

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return ProductDetailSerializer
        return ProductSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get('search')
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(sku__icontains=search))
        active = self.request.query_params.get('is_active')
        if active is not None:
            qs = qs.filter(is_active=active.lower() == 'true')
        return qs

    def destroy(self, request, *args, **kwargs):
        """Block deletion if product exists in any confirmed or delivered order."""
        product = self.get_object()
        locked = product.order_items.filter(
            order__status__in=[Order.Status.CONFIRMED, Order.Status.DELIVERED]
        ).exists()
        if locked:
            return Response(
                {"error": "Cannot delete product with confirmed or delivered orders."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class DealerViewSet(viewsets.ModelViewSet):
    """
    CRUD for dealers.
    DELETE is disabled — dealers with orders are protected by on_delete=PROTECT.

    Query params: ?search=<str>  (matches name OR dealer_code)
    """
    queryset = Dealer.objects.all()
    http_method_names = ['get', 'post', 'put', 'patch', 'head', 'options']

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return DealerDetailSerializer
        return DealerSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get('search')
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(dealer_code__icontains=search))
        return qs


class OrderViewSet(viewsets.ModelViewSet):
    """
    Core order management.
    Standard CRUD plus custom actions: confirm, deliver, summary.

    Query params: ?status=Draft|Confirmed|Delivered
                  ?dealer_id=<int>
    """
    queryset = Order.objects.select_related('dealer').prefetch_related('items__product').all()

    def get_serializer_class(self):
        if self.action == 'list':
            return OrderListSerializer
        if self.action == 'create':
            return OrderCreateSerializer
        if self.action in ['update', 'partial_update']:
            return OrderUpdateSerializer
        return OrderSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        dealer_id = self.request.query_params.get('dealer_id')
        if dealer_id:
            qs = qs.filter(dealer_id=dealer_id)
        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

    def create(self, request, *args, **kwargs):
        """Create a draft order and return HTTP 201 with full order detail."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = serializer.save()
        # Return full detail (not the create serializer's limited view)
        return Response(
            OrderSerializer(order, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        """Only Draft orders can be updated."""
        order = self.get_object()
        if order.status != Order.Status.DRAFT:
            return Response(
                {"error": f"Cannot edit a {order.status} order."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        """
        Delete an order.
        - Draft:     deleted immediately.
        - Confirmed: stock is atomically restored, then order is deleted.
        - Delivered: rejected (cannot delete completed orders).
        """
        order = self.get_object()

        if order.status == Order.Status.DELIVERED:
            return Response(
                {"error": "Cannot delete a delivered order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.status == Order.Status.CONFIRMED:
            # Restore stock atomically before deleting
            with transaction.atomic():
                for item in order.items.select_related('product__inventory'):
                    inventory = item.product.inventory
                    inventory.quantity += item.quantity
                    inventory.save(update_fields=['quantity', 'updated_at'])
                order.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        # Draft — simple delete
        order.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def confirm(self, request, pk=None):
        """
        Confirm a Draft order.

        Steps:
          1. Validate status transition (Draft → Confirmed only).
          2. Ensure order has at least one item.
          3. Validate stock for ALL items — collect all failures before rejecting.
          4. If any item fails: return 400 with full error list (no stock deducted).
          5. On success: atomically deduct stock + update status in one transaction.
        """
        order = self.get_object()

        # Step 1: status check
        if not order.can_transition_to(Order.Status.CONFIRMED):
            return Response(
                {"error": f"Cannot transition order from '{order.status}' to 'Confirmed'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Step 2: must have items
        items = order.items.select_related('product__inventory').all()
        if not items.exists():
            return Response(
                {"error": "Cannot confirm an order with no items."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Step 3: validate stock for every item
        errors = []
        for item in items:
            try:
                inv = item.product.inventory
            except Inventory.DoesNotExist:
                errors.append({
                    "product": item.product.name,
                    "sku": item.product.sku,
                    "error": "No inventory record found for this product.",
                })
                continue

            if inv.quantity < item.quantity:
                errors.append({
                    "product": item.product.name,
                    "sku": item.product.sku,
                    "available": inv.quantity,
                    "requested": item.quantity,
                    "message": (
                        f"Insufficient stock for {item.product.name}. "
                        f"Available: {inv.quantity}, Requested: {item.quantity}"
                    ),
                })

        # Step 4: reject entire order if ANY item failed
        if errors:
            return Response(
                {"error": "Stock validation failed.", "details": errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Step 5: atomic deduction + status change
        with transaction.atomic():
            # select_for_update locks the rows to prevent race conditions
            locked_items = order.items.select_related('product__inventory').select_for_update()
            for item in locked_items:
                inventory = item.product.inventory
                inventory.quantity -= item.quantity
                inventory.save(update_fields=['quantity', 'updated_at'])
            order.status = Order.Status.CONFIRMED
            order.save(update_fields=['status', 'updated_at'])

        return Response(
            OrderSerializer(order, context=self.get_serializer_context()).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['post'])
    def deliver(self, request, pk=None):
        """
        Mark a Confirmed order as Delivered.
        No stock change — stock was already deducted at confirmation.
        """
        order = self.get_object()
        if not order.can_transition_to(Order.Status.DELIVERED):
            return Response(
                {"error": f"Cannot transition order from '{order.status}' to 'Delivered'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        order.status = Order.Status.DELIVERED
        order.save(update_fields=['status', 'updated_at'])
        return Response(
            OrderSerializer(order, context=self.get_serializer_context()).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['get'], url_path='summary')
    def summary(self, request):
        """
        Aggregated business report (bonus endpoint).
        Returns: total orders, breakdown by status, confirmed revenue,
                 top 5 products by quantity sold, top 5 dealers by spend.
        """
        total_orders = Order.objects.count()

        by_status = {
            s: Order.objects.filter(status=s).count()
            for s in [Order.Status.DRAFT, Order.Status.CONFIRMED, Order.Status.DELIVERED]
        }

        revenue = (
            Order.objects
            .filter(status__in=[Order.Status.CONFIRMED, Order.Status.DELIVERED])
            .aggregate(total=Sum('total_amount'))['total'] or 0
        )

        top_products = list(
            OrderItem.objects
            .filter(order__status__in=[Order.Status.CONFIRMED, Order.Status.DELIVERED])
            .values('product__name', 'product__sku')
            .annotate(total_qty=Sum('quantity'), total_revenue=Sum('line_total'))
            .order_by('-total_qty')[:5]
        )

        top_dealers = list(
            Order.objects
            .filter(status__in=[Order.Status.CONFIRMED, Order.Status.DELIVERED])
            .values('dealer__name', 'dealer__dealer_code')
            .annotate(order_count=Count('id'), total_spent=Sum('total_amount'))
            .order_by('-total_spent')[:5]
        )

        return Response({
            "total_orders": total_orders,
            "orders_by_status": by_status,
            "confirmed_revenue": float(revenue),
            "top_products_by_quantity": top_products,
            "top_dealers_by_spend": top_dealers,
        })


class OrderItemViewSet(viewsets.ModelViewSet):
    """
    Nested CRUD for order line items.
    URL pattern: /api/orders/{order_pk}/items/{id}/

    All write operations are blocked on non-Draft orders.
    Order total_amount is recalculated after every create/update/delete.
    Adding the same product twice performs an upsert (updates quantity).
    """
    serializer_class = OrderItemSerializer
    http_method_names = ['get', 'post', 'put', 'patch', 'delete', 'head', 'options']

    def get_queryset(self):
        return (
            OrderItem.objects
            .filter(order_id=self.kwargs['order_pk'])
            .select_related('product')
        )

    def _get_order_or_404(self):
        try:
            return Order.objects.get(pk=self.kwargs['order_pk'])
        except Order.DoesNotExist:
            return None

    def _require_draft(self, order):
        """Returns an error Response if order is not Draft, else None."""
        if order is None:
            return Response(
                {"error": "Order not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if order.status != Order.Status.DRAFT:
            return Response(
                {"error": f"Cannot modify items of a {order.status} order."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None

    def create(self, request, *args, **kwargs):
        """
        Add a product to the order.
        If the product is already in the order, the quantity is updated (upsert).
        unit_price is always snapshotted from the current product price.
        """
        order = self._get_order_or_404()
        err = self._require_draft(order)
        if err:
            return err

        serializer = OrderItemCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        product = serializer.validated_data['product']

        # Upsert: same product in same order → update quantity
        existing = OrderItem.objects.filter(order=order, product=product).first()
        if existing:
            existing.quantity = serializer.validated_data['quantity']
            existing.unit_price = product.price
            existing.save()
            order.recalculate_total()
            return Response(OrderItemSerializer(existing).data, status=status.HTTP_200_OK)

        item = OrderItem.objects.create(
            order=order,
            product=product,
            quantity=serializer.validated_data['quantity'],
            unit_price=product.price,
        )
        order.recalculate_total()
        return Response(OrderItemSerializer(item).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        order = self._get_order_or_404()
        err = self._require_draft(order)
        if err:
            return err
        response = super().update(request, *args, **kwargs)
        order.recalculate_total()
        return response

    def destroy(self, request, *args, **kwargs):
        order = self._get_order_or_404()
        err = self._require_draft(order)
        if err:
            return err
        response = super().destroy(request, *args, **kwargs)
        order.recalculate_total()
        return response


class InventoryViewSet(viewsets.GenericViewSet):
    """
    Admin-only inventory management.
    Stock is automatically managed via order confirmations.
    This viewset is for manual corrections only.

    GET  /api/inventory/              — list all stock levels
    PUT  /api/inventory/{product_id}/ — adjust stock for a product
    """

    def list(self, request):
        """List all inventory records with product info."""
        qs = Inventory.objects.select_related('product').all()
        search = request.query_params.get('search')
        if search:
            qs = qs.filter(
                Q(product__name__icontains=search) | Q(product__sku__icontains=search)
            )
        data = [
            {
                "id": inv.id,
                "product_id": inv.product.id,
                "product_name": inv.product.name,
                "product_sku": inv.product.sku,
                "quantity": inv.quantity,
                "updated_by": inv.updated_by,
                "updated_at": inv.updated_at,
            }
            for inv in qs
        ]
        return Response(data)

    def update(self, request, pk=None):
        """
        Manual stock adjustment.
        pk is the product_id (not inventory id).
        """
        try:
            inventory = Inventory.objects.select_related('product').get(product_id=pk)
        except Inventory.DoesNotExist:
            return Response(
                {"error": "Inventory record not found for this product."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = InventoryUpdateSerializer(inventory, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response({
            "product_id": inventory.product.id,
            "product_name": inventory.product.name,
            "product_sku": inventory.product.sku,
            "quantity": inventory.quantity,
            "updated_by": inventory.updated_by,
            "updated_at": inventory.updated_at,
        })
