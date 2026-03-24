"""
orders/models.py

Five core models for the Vikmo Sales Order & Inventory system:
  Product    — the product catalogue
  Inventory  — one stock record per product (OneToOne)
  Dealer     — buyer / customer entity
  Order      — sales order header with status lifecycle
  OrderItem  — individual line items inside an order
"""
import uuid
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Product(models.Model):
    """
    Represents a product in the catalogue.
    Creating a Product automatically creates a linked Inventory record
    (handled in ProductSerializer.create).
    """
    sku = models.CharField(
        max_length=100, unique=True, db_index=True,
        help_text="Stock Keeping Unit — unique product identifier"
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    price = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Current selling price in INR"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        indexes = [
            models.Index(fields=['sku']),
            models.Index(fields=['name']),
        ]

    def __str__(self):
        return f"{self.name} ({self.sku})"


class Inventory(models.Model):
    """
    Tracks available stock for a single Product.
    Stock is auto-deducted when an Order is confirmed and
    restored when a confirmed Order is deleted.
    """
    product = models.OneToOneField(
        Product,
        on_delete=models.CASCADE,
        related_name='inventory',
        help_text="Each product has exactly one inventory record"
    )
    quantity = models.PositiveIntegerField(
        default=0,
        help_text="Current available stock. Never goes below 0."
    )
    updated_by = models.CharField(
        max_length=255, blank=True,
        help_text="Username of last admin who manually adjusted stock"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'Inventories'

    def __str__(self):
        return f"{self.product.name} — {self.quantity} units"


class Dealer(models.Model):
    """
    Represents a dealer (buyer) who places orders.
    Dealers are protected from deletion if they have any orders.
    """
    dealer_code = models.CharField(
        max_length=50, unique=True, db_index=True,
        help_text="Unique business identifier assigned to each dealer"
    )
    name = models.CharField(max_length=255)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        indexes = [
            models.Index(fields=['dealer_code']),
        ]

    def __str__(self):
        return f"{self.name} ({self.dealer_code})"


class Order(models.Model):
    """
    Sales order header.

    Status lifecycle:
        Draft → Confirmed → Delivered

    Rules:
      - Draft:     can be edited; no stock impact
      - Confirmed: locked; stock deducted atomically
      - Delivered: final; cannot be modified or deleted
    """
    class Status(models.TextChoices):
        DRAFT     = 'Draft',     'Draft'
        CONFIRMED = 'Confirmed', 'Confirmed'
        DELIVERED = 'Delivered', 'Delivered'

    # Allowed forward transitions
    VALID_TRANSITIONS = {
        Status.DRAFT:     [Status.CONFIRMED],
        Status.CONFIRMED: [Status.DELIVERED],
        Status.DELIVERED: [],
    }

    order_number = models.CharField(
        max_length=50, unique=True, db_index=True, blank=True,
        help_text="Auto-generated on first save. Format: ORD-YYYYMMDD-XXXX"
    )
    dealer = models.ForeignKey(
        Dealer,
        on_delete=models.PROTECT,
        related_name='orders',
        help_text="Dealer who placed this order. PROTECT prevents accidental dealer deletion."
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    total_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text="Auto-calculated sum of all line_totals. Never set manually."
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['dealer', 'status']),
        ]

    def save(self, *args, **kwargs):
        if not self.order_number:
            self.order_number = self._generate_order_number()
        super().save(*args, **kwargs)

    def _generate_order_number(self):
        """Generate a unique order number: ORD-YYYYMMDD-XXXX"""
        date_str = timezone.now().strftime('%Y%m%d')
        short_uuid = uuid.uuid4().hex[:4].upper()
        return f"ORD-{date_str}-{short_uuid}"

    def recalculate_total(self):
        """Re-sum all line_totals and persist. Called on every item change."""
        self.total_amount = sum(item.line_total for item in self.items.all())
        self.save(update_fields=['total_amount', 'updated_at'])

    def can_transition_to(self, new_status):
        """Returns True if the given status is a valid next state."""
        return new_status in self.VALID_TRANSITIONS.get(self.status, [])

    def __str__(self):
        return f"{self.order_number} — {self.dealer.name} [{self.status}]"


class OrderItem(models.Model):
    """
    One line item inside an Order.

    unit_price is copied from Product.price at creation time and FROZEN.
    This preserves the price-at-time-of-order even if the product price
    changes later.

    line_total is auto-calculated in save() as quantity × unit_price.
    """
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='items',
        help_text="Parent order. CASCADE: items are deleted with the order."
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name='order_items',
        help_text="Product ordered. PROTECT: cannot delete product with order history."
    )
    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        help_text="Must be at least 1"
    )
    unit_price = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Price at time of order — frozen, not linked to current product price"
    )
    line_total = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text="Auto-calculated: quantity × unit_price"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('order', 'product')  # No duplicate products per order

    def save(self, *args, **kwargs):
        # Always recalculate before saving
        self.line_total = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.order.order_number} — {self.product.name} × {self.quantity}"
