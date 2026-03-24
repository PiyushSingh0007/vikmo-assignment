"""
Seed script - creates sample products, dealers, and a complete order flow.
Run: python seed_data.py
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'vikmo_project.settings')
django.setup()

from decimal import Decimal
from orders.models import Product, Inventory, Dealer, Order, OrderItem
from django.db import transaction


def seed():
    print("🌱 Seeding database...")

    # Products
    products_data = [
        {'sku': 'BP-001', 'name': 'Brake Pad - Front', 'price': Decimal('850.00'), 'stock': 200},
        {'sku': 'BP-002', 'name': 'Brake Pad - Rear', 'price': Decimal('650.00'), 'stock': 150},
        {'sku': 'OF-001', 'name': 'Oil Filter', 'price': Decimal('220.00'), 'stock': 500},
        {'sku': 'AF-001', 'name': 'Air Filter', 'price': Decimal('350.00'), 'stock': 300},
        {'sku': 'SP-001', 'name': 'Spark Plug Set', 'price': Decimal('1200.00'), 'stock': 80},
        {'sku': 'CS-001', 'name': 'Clutch Set', 'price': Decimal('4500.00'), 'stock': 40},
        {'sku': 'WB-001', 'name': 'Wheel Bearing', 'price': Decimal('780.00'), 'stock': 120},
    ]

    products = {}
    for pd in products_data:
        stock = pd.pop('stock')
        p, created = Product.objects.get_or_create(sku=pd['sku'], defaults=pd)
        if created:
            Inventory.objects.create(product=p, quantity=stock)
            print(f"  ✅ Product: {p.name}")
        else:
            print(f"  ⏭  Product already exists: {p.name}")
        products[p.sku] = p

    # Dealers
    dealers_data = [
        {'dealer_code': 'DLR-001', 'name': 'ABC Motors', 'email': 'abc@motors.in', 'phone': '9876543210', 'address': 'Shop 12, Auto Market, Delhi'},
        {'dealer_code': 'DLR-002', 'name': 'Sharma Auto Parts', 'email': 'sharma@auto.in', 'phone': '9123456789', 'address': 'GT Road, Ludhiana'},
        {'dealer_code': 'DLR-003', 'name': 'Gupta Traders', 'email': 'gupta@traders.in', 'phone': '9988776655', 'address': 'Ring Road, Mumbai'},
    ]

    dealers = {}
    for dd in dealers_data:
        d, created = Dealer.objects.get_or_create(dealer_code=dd['dealer_code'], defaults=dd)
        if created:
            print(f"  ✅ Dealer: {d.name}")
        else:
            print(f"  ⏭  Dealer already exists: {d.name}")
        dealers[d.dealer_code] = d

    # Sample order: Draft
    with transaction.atomic():
        order1 = Order.objects.create(dealer=dealers['DLR-001'], notes='Sample draft order')
        OrderItem.objects.create(
            order=order1, product=products['BP-001'],
            quantity=5, unit_price=products['BP-001'].price
        )
        OrderItem.objects.create(
            order=order1, product=products['OF-001'],
            quantity=10, unit_price=products['OF-001'].price
        )
        order1.recalculate_total()
        print(f"  ✅ Draft Order: {order1.order_number} (₹{order1.total_amount})")

    # Sample order: Confirmed
    with transaction.atomic():
        order2 = Order.objects.create(dealer=dealers['DLR-002'])
        OrderItem.objects.create(
            order=order2, product=products['SP-001'],
            quantity=3, unit_price=products['SP-001'].price
        )
        order2.recalculate_total()
        inv = products['SP-001'].inventory
        inv.quantity -= 3
        inv.save()
        order2.status = Order.Status.CONFIRMED
        order2.save()
        print(f"  ✅ Confirmed Order: {order2.order_number} (₹{order2.total_amount})")

    # Sample order: Delivered
    with transaction.atomic():
        order3 = Order.objects.create(dealer=dealers['DLR-003'])
        OrderItem.objects.create(
            order=order3, product=products['AF-001'],
            quantity=8, unit_price=products['AF-001'].price
        )
        order3.recalculate_total()
        inv = products['AF-001'].inventory
        inv.quantity -= 8
        inv.save()
        order3.status = Order.Status.DELIVERED
        order3.save()
        print(f"  ✅ Delivered Order: {order3.order_number} (₹{order3.total_amount})")

    print("\n🎉 Seed complete! Summary:")
    print(f"   Products: {Product.objects.count()}")
    print(f"   Dealers:  {Dealer.objects.count()}")
    print(f"   Orders:   {Order.objects.count()}")


if __name__ == '__main__':
    seed()
