"""
tests/test_orders.py

Comprehensive test suite for Vikmo Sales Order & Inventory Management System.

Test classes:
  ProductModelTest          — model integrity (SKU uniqueness, str, inventory)
  OrderModelTest            — order number generation, status transitions
  OrderItemModelTest        — line_total and total_amount auto-calculation
  ProductAPITest            — API-level product CRUD and search
  DealerAPITest             — API-level dealer CRUD
  OrderFlowTest             — full happy-path lifecycle (the assignment scenarios)
  StockValidationTest       — insufficient stock scenarios
  InvalidStatusTransitionTest — all illegal state transitions
  StockRestorationTest      — deleting confirmed order restores stock
  InventoryAPITest          — admin stock management
  OrderSummaryTest          — bonus summary endpoint

Run with:  python manage.py test tests -v 2
"""
from decimal import Decimal
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status

from orders.models import Product, Inventory, Dealer, Order, OrderItem


# ── Helpers ──────────────────────────────────────────────────────────────

def make_product(sku='SKU-001', name='Brake Pad', price='500.00', stock=100):
    product = Product.objects.create(sku=sku, name=name, price=Decimal(price))
    Inventory.objects.create(product=product, quantity=stock)
    return product


def make_dealer(code='DLR-001', name='ABC Motors', email='abc@motors.com'):
    return Dealer.objects.create(dealer_code=code, name=name, email=email)


# ── Model Tests ───────────────────────────────────────────────────────────

class ProductModelTest(TestCase):

    def test_product_str(self):
        p = make_product()
        self.assertIn('Brake Pad', str(p))
        self.assertIn('SKU-001', str(p))

    def test_inventory_created_with_product(self):
        p = make_product()
        self.assertTrue(hasattr(p, 'inventory'))
        self.assertEqual(p.inventory.quantity, 100)

    def test_sku_uniqueness(self):
        make_product(sku='SKU-DUP')
        with self.assertRaises(Exception):
            Product.objects.create(sku='SKU-DUP', name='Duplicate', price=100)


class OrderModelTest(TestCase):

    def setUp(self):
        self.dealer = make_dealer()

    def test_order_number_auto_generated(self):
        order = Order.objects.create(dealer=self.dealer)
        self.assertTrue(order.order_number.startswith('ORD-'))

    def test_order_number_unique(self):
        o1 = Order.objects.create(dealer=self.dealer)
        o2 = Order.objects.create(dealer=self.dealer)
        self.assertNotEqual(o1.order_number, o2.order_number)

    def test_order_number_format(self):
        order = Order.objects.create(dealer=self.dealer)
        parts = order.order_number.split('-')
        # ORD-YYYYMMDD-XXXX  → 3 parts
        self.assertEqual(parts[0], 'ORD')
        self.assertEqual(len(parts[1]), 8)   # YYYYMMDD
        self.assertEqual(len(parts[2]), 4)   # XXXX

    def test_draft_can_transition_to_confirmed_only(self):
        order = Order.objects.create(dealer=self.dealer)
        self.assertTrue(order.can_transition_to(Order.Status.CONFIRMED))
        self.assertFalse(order.can_transition_to(Order.Status.DELIVERED))
        self.assertFalse(order.can_transition_to(Order.Status.DRAFT))

    def test_confirmed_can_transition_to_delivered_only(self):
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.CONFIRMED)
        self.assertTrue(order.can_transition_to(Order.Status.DELIVERED))
        self.assertFalse(order.can_transition_to(Order.Status.DRAFT))
        self.assertFalse(order.can_transition_to(Order.Status.CONFIRMED))

    def test_delivered_has_no_valid_transitions(self):
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.DELIVERED)
        self.assertFalse(order.can_transition_to(Order.Status.DRAFT))
        self.assertFalse(order.can_transition_to(Order.Status.CONFIRMED))
        self.assertFalse(order.can_transition_to(Order.Status.DELIVERED))


class OrderItemModelTest(TestCase):

    def test_line_total_auto_calculated(self):
        dealer = make_dealer()
        product = make_product()
        order = Order.objects.create(dealer=dealer)
        item = OrderItem.objects.create(
            order=order, product=product,
            quantity=5, unit_price=Decimal('500.00')
        )
        self.assertEqual(item.line_total, Decimal('2500.00'))

    def test_order_total_recalculated(self):
        dealer = make_dealer()
        product = make_product()
        order = Order.objects.create(dealer=dealer)
        OrderItem.objects.create(
            order=order, product=product,
            quantity=3, unit_price=Decimal('500.00')
        )
        order.recalculate_total()
        order.refresh_from_db()
        self.assertEqual(order.total_amount, Decimal('1500.00'))


# ── API Tests ─────────────────────────────────────────────────────────────

class ProductAPITest(TestCase):

    def setUp(self):
        self.client = APIClient()

    def test_create_product_returns_201(self):
        resp = self.client.post('/api/products/', {
            'sku': 'BP-001', 'name': 'Brake Pad', 'price': '500.00'
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data['sku'], 'BP-001')

    def test_create_product_auto_creates_inventory_zero(self):
        resp = self.client.post('/api/products/', {
            'sku': 'BP-002', 'name': 'Filter', 'price': '200.00'
        }, format='json')
        product = Product.objects.get(pk=resp.data['id'])
        self.assertEqual(product.inventory.quantity, 0)

    def test_list_products_includes_stock_quantity(self):
        make_product()
        resp = self.client.get('/api/products/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('stock_quantity', resp.data['results'][0])

    def test_duplicate_sku_rejected(self):
        make_product(sku='SKU-X')
        resp = self.client.post('/api/products/', {
            'sku': 'SKU-X', 'name': 'Another', 'price': '100.00'
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_search_by_sku(self):
        make_product(sku='UNIQUE-SKU')
        make_product(sku='OTHER-001', name='Other', price='100')
        resp = self.client.get('/api/products/?search=UNIQUE')
        self.assertEqual(len(resp.data['results']), 1)

    def test_search_by_name(self):
        make_product(sku='X1', name='Clutch Set')
        make_product(sku='X2', name='Oil Filter')
        resp = self.client.get('/api/products/?search=clutch')
        self.assertEqual(len(resp.data['results']), 1)
        self.assertEqual(resp.data['results'][0]['name'], 'Clutch Set')

    def test_product_detail_includes_inventory(self):
        p = make_product()
        resp = self.client.get(f'/api/products/{p.id}/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('inventory', resp.data)
        self.assertEqual(resp.data['inventory']['quantity'], 100)


class DealerAPITest(TestCase):

    def setUp(self):
        self.client = APIClient()

    def test_create_dealer_returns_201(self):
        resp = self.client.post('/api/dealers/', {
            'dealer_code': 'D001', 'name': 'ABC Motors',
            'email': 'abc@motors.com', 'phone': '9876543210'
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)

    def test_dealer_code_unique(self):
        make_dealer(code='D-DUP')
        resp = self.client.post('/api/dealers/', {
            'dealer_code': 'D-DUP', 'name': 'Another', 'email': 'x@y.com'
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_dealer_detail_has_recent_orders(self):
        dealer = make_dealer()
        resp = self.client.get(f'/api/dealers/{dealer.id}/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('recent_orders', resp.data)


# ── Assignment Scenario Tests ──────────────────────────────────────────────

class OrderFlowTest(TestCase):
    """
    Covers the exact scenarios from the assignment PDF:

    Scenario 9.1 — Successful Order Flow:
      1. Create product 'Brake Pad' ₹500
      2. Add inventory: 100 units
      3. Create dealer 'ABC Motors'
      4. Create draft order with 10 Brake Pads
      5. Confirm → stock reduces to 90
      6. Deliver → order complete
    """

    def setUp(self):
        self.client = APIClient()
        self.dealer = make_dealer()
        self.product = make_product(name='Brake Pad', price='500.00', stock=100)

    def _create_order(self, qty=10):
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [{'product': self.product.id, 'quantity': qty}]
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        return resp.data['id']

    # ── Scenario 9.1 ──────────────────────────────────────────────────────

    def test_scenario_91_create_draft_order(self):
        """Step 4: create draft order with 10 Brake Pads."""
        order_id = self._create_order(qty=10)
        order = Order.objects.get(pk=order_id)
        self.assertEqual(order.status, Order.Status.DRAFT)

    def test_scenario_91_create_returns_201(self):
        """Order creation must return HTTP 201 Created."""
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [{'product': self.product.id, 'quantity': 5}]
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)

    def test_scenario_91_confirm_deducts_stock_to_90(self):
        """Step 5: confirm → stock should reduce to 90."""
        order_id = self._create_order(qty=10)
        resp = self.client.post(f'/api/orders/{order_id}/confirm/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.product.inventory.refresh_from_db()
        self.assertEqual(self.product.inventory.quantity, 90)

    def test_scenario_91_confirm_status_is_confirmed(self):
        order_id = self._create_order()
        self.client.post(f'/api/orders/{order_id}/confirm/')
        order = Order.objects.get(pk=order_id)
        self.assertEqual(order.status, Order.Status.CONFIRMED)

    def test_scenario_91_deliver_completes_order(self):
        """Step 6: mark as delivered."""
        order_id = self._create_order()
        self.client.post(f'/api/orders/{order_id}/confirm/')
        resp = self.client.post(f'/api/orders/{order_id}/deliver/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        order = Order.objects.get(pk=order_id)
        self.assertEqual(order.status, Order.Status.DELIVERED)

    def test_total_amount_calculated_correctly(self):
        """10 × ₹500 = ₹5000."""
        order_id = self._create_order(qty=10)
        order = Order.objects.get(pk=order_id)
        self.assertEqual(order.total_amount, Decimal('5000.00'))


class StockValidationTest(TestCase):
    """
    Scenario 9.2 — Insufficient Stock:
      Product has 5 units. Order requests 10.
      Confirm must fail with exact error message.
    """

    def setUp(self):
        self.client = APIClient()
        self.dealer = make_dealer()
        self.product = make_product(price='500.00', stock=5)

    def test_scenario_92_insufficient_stock_rejects_confirm(self):
        """Confirm with qty > stock → HTTP 400."""
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [{'product': self.product.id, 'quantity': 10}]
        }, format='json')
        confirm_resp = self.client.post(f'/api/orders/{resp.data["id"]}/confirm/')
        self.assertEqual(confirm_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_scenario_92_error_message_exact_format(self):
        """Error: 'Insufficient stock for [Product]. Available: 5, Requested: 10'"""
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [{'product': self.product.id, 'quantity': 10}]
        }, format='json')
        confirm_resp = self.client.post(f'/api/orders/{resp.data["id"]}/confirm/')
        detail = confirm_resp.data['details'][0]
        self.assertIn('Insufficient stock', detail['message'])
        self.assertEqual(detail['available'], 5)
        self.assertEqual(detail['requested'], 10)

    def test_scenario_92_stock_unchanged_on_failed_confirm(self):
        """Stock must NOT be deducted if confirmation fails."""
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [{'product': self.product.id, 'quantity': 10}]
        }, format='json')
        self.client.post(f'/api/orders/{resp.data["id"]}/confirm/')
        self.product.inventory.refresh_from_db()
        self.assertEqual(self.product.inventory.quantity, 5)

    def test_multiple_items_all_failures_reported(self):
        """If two items fail stock check, both are reported in the error."""
        p2 = make_product(sku='SKU-002', name='Air Filter', price='200.00', stock=2)
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [
                {'product': self.product.id, 'quantity': 10},
                {'product': p2.id, 'quantity': 5},
            ]
        }, format='json')
        confirm_resp = self.client.post(f'/api/orders/{resp.data["id"]}/confirm/')
        self.assertEqual(len(confirm_resp.data['details']), 2)


class InvalidStatusTransitionTest(TestCase):
    """
    Scenario 9.3 — Invalid Status Transitions:
      - Deliver → Draft must fail
      - Edit confirmed order must fail
      - Error messages must be clear
    """

    def setUp(self):
        self.client = APIClient()
        self.dealer = make_dealer()
        self.product = make_product()

    def test_scenario_93_cannot_deliver_draft_directly(self):
        """Draft cannot skip Confirmed → must go Draft→Confirmed first."""
        resp = self.client.post('/api/orders/', {'dealer': self.dealer.id}, format='json')
        deliver_resp = self.client.post(f'/api/orders/{resp.data["id"]}/deliver/')
        self.assertEqual(deliver_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('Cannot transition', deliver_resp.data['error'])

    def test_scenario_93_cannot_confirm_delivered_order(self):
        """Delivered → Confirmed must be rejected."""
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.DELIVERED)
        resp = self.client.post(f'/api/orders/{order.id}/confirm/')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_scenario_93_cannot_edit_confirmed_order(self):
        """Editing a Confirmed order must return HTTP 400."""
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.CONFIRMED)
        resp = self.client.put(f'/api/orders/{order.id}/', {'notes': 'changed'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('Cannot edit', resp.data['error'])

    def test_scenario_93_cannot_edit_delivered_order(self):
        """Editing a Delivered order must return HTTP 400."""
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.DELIVERED)
        resp = self.client.put(f'/api/orders/{order.id}/', {'notes': 'changed'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cannot_add_items_to_confirmed_order(self):
        """Adding items to a Confirmed order must be rejected."""
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.CONFIRMED)
        resp = self.client.post(
            f'/api/orders/{order.id}/items/',
            {'product': self.product.id, 'quantity': 1},
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_error_message_is_clear_and_helpful(self):
        """Error messages must name the current status."""
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.CONFIRMED)
        resp = self.client.put(f'/api/orders/{order.id}/', {'notes': 'x'}, format='json')
        self.assertIn('Confirmed', resp.data['error'])


class StockRestorationTest(TestCase):
    """Bonus: deleting a confirmed order restores stock atomically."""

    def setUp(self):
        self.client = APIClient()
        self.dealer = make_dealer()
        self.product = make_product(stock=50)

    def test_delete_confirmed_order_restores_stock(self):
        # Create and confirm order for 20 units
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [{'product': self.product.id, 'quantity': 20}]
        }, format='json')
        order_id = resp.data['id']
        self.client.post(f'/api/orders/{order_id}/confirm/')
        self.product.inventory.refresh_from_db()
        self.assertEqual(self.product.inventory.quantity, 30)  # 50-20

        # Delete the confirmed order
        self.client.delete(f'/api/orders/{order_id}/')
        self.product.inventory.refresh_from_db()
        self.assertEqual(self.product.inventory.quantity, 50)  # Restored

    def test_cannot_delete_delivered_order(self):
        order = Order.objects.create(dealer=self.dealer, status=Order.Status.DELIVERED)
        resp = self.client.delete(f'/api/orders/{order.id}/')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)


class InventoryAPITest(TestCase):

    def setUp(self):
        self.client = APIClient()
        self.product = make_product(stock=100)

    def test_list_inventory(self):
        resp = self.client.get('/api/inventory/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data), 1)

    def test_manual_stock_adjustment(self):
        resp = self.client.put(
            f'/api/inventory/{self.product.id}/',
            {'quantity': 200, 'updated_by': 'admin'},
            format='json',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['quantity'], 200)

    def test_negative_stock_rejected(self):
        resp = self.client.put(
            f'/api/inventory/{self.product.id}/',
            {'quantity': -1, 'updated_by': 'admin'},
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_inventory_search(self):
        make_product(sku='AF-001', name='Air Filter', price='200')
        resp = self.client.get('/api/inventory/?search=air')
        self.assertEqual(len(resp.data), 1)
        self.assertEqual(resp.data[0]['product_name'], 'Air Filter')


class OrderSummaryTest(TestCase):

    def setUp(self):
        self.client = APIClient()
        self.dealer = make_dealer()
        self.product = make_product(price='500.00', stock=200)

    def test_summary_endpoint_status_200(self):
        resp = self.client.get('/api/orders/summary/')
        self.assertEqual(resp.status_code, 200)

    def test_summary_has_all_required_keys(self):
        resp = self.client.get('/api/orders/summary/')
        for key in ['total_orders', 'orders_by_status', 'confirmed_revenue',
                    'top_products_by_quantity', 'top_dealers_by_spend']:
            self.assertIn(key, resp.data)

    def test_summary_revenue_counts_confirmed_orders(self):
        # Create and confirm an order
        resp = self.client.post('/api/orders/', {
            'dealer': self.dealer.id,
            'items': [{'product': self.product.id, 'quantity': 2}]
        }, format='json')
        self.client.post(f'/api/orders/{resp.data["id"]}/confirm/')

        summary = self.client.get('/api/orders/summary/')
        self.assertEqual(summary.data['confirmed_revenue'], 1000.0)  # 2 × 500
