# Vikmo — Sales Order & Inventory Management System

A Django REST Framework backend for managing auto parts inventory, dealer relationships, and sales orders with full stock lifecycle management.

---

## Features

- **Product Management** — CRUD with auto-created inventory, SKU search
- **Inventory Control** — Manual admin adjustments, real-time stock tracking
- **Dealer Management** — CRUD with order history
- **Order Lifecycle** — Draft → Confirmed → Delivered with atomic stock deduction
- **Stock Validation** — Pre-confirmation check with clear per-product error messages
- **Auto Calculations** — `line_total`, `total_amount`, auto-generated `order_number`
- **Bonus: Stock Restoration** — Deleting a confirmed order restores stock
- **Bonus: Order Summary Report** — Aggregated revenue and top product/dealer stats
- **Unit Tests** — 25+ tests covering all business scenarios
- **Docker** — One-command startup with `docker-compose`

---

## Tech Stack

| Component   | Choice                     |
|-------------|----------------------------|
| Language    | Python 3.11                |
| Framework   | Django 4.2 + DRF 3.14      |
| Database    | SQLite (zero-config)       |
| Nested URLs | drf-nested-routers         |
| Container   | Docker + docker-compose    |

---

## Setup Instructions

### Option A — Local (Recommended for Development)

```bash
# 1. Clone the repo
git clone https://github.com/YOUR_USERNAME/vikmo-assignment.git
cd vikmo-assignment

# 2. Create virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run migrations
python manage.py migrate

# 5. (Optional) Load sample data
python seed_data.py

# 6. Start server
python manage.py runserver
```

Server runs at: **http://localhost:8000**  
Browsable API: **http://localhost:8000/api/**

---

### Option B — Docker

```bash
docker-compose up --build
```

Server starts at **http://localhost:8000** — migrations run automatically.

---

## Running Tests

```bash
python manage.py test tests -v 2
```

Tests cover:
- Model integrity (SKU uniqueness, auto order number, line_total calculation)
- Full order flow (Draft → Confirm → Deliver)
- Insufficient stock rejection with correct error messages
- Invalid status transitions (all directions)
- Stock not deducted on failed confirmation (atomic transaction)
- Confirmed order deletion restores stock (bonus)
- Inventory API validation (negative stock rejected)
- Order summary endpoint response shape

---

## API Documentation

**Base URL:** `http://localhost:8000/api/`

### Products

| Method | Endpoint              | Description                       |
|--------|-----------------------|-----------------------------------|
| GET    | `/products/`          | List all products with stock info |
| POST   | `/products/`          | Create product + auto-init inventory |
| GET    | `/products/{id}/`     | Product detail with inventory     |
| PUT    | `/products/{id}/`     | Update product                    |
| DELETE | `/products/{id}/`     | Delete (blocked if in live orders)|

**Create Product**
```bash
curl -X POST http://localhost:8000/api/products/ \
  -H "Content-Type: application/json" \
  -d '{"sku": "BP-001", "name": "Brake Pad", "price": "850.00"}'
```

**Search by SKU or name**
```bash
curl "http://localhost:8000/api/products/?search=BP"
```

---

### Dealers

| Method | Endpoint           | Description                        |
|--------|--------------------|------------------------------------|
| GET    | `/dealers/`        | List all dealers                   |
| POST   | `/dealers/`        | Create dealer                      |
| GET    | `/dealers/{id}/`   | Dealer detail + recent 5 orders    |
| PUT    | `/dealers/{id}/`   | Update dealer                      |

**Create Dealer**
```bash
curl -X POST http://localhost:8000/api/dealers/ \
  -H "Content-Type: application/json" \
  -d '{"dealer_code": "DLR-001", "name": "ABC Motors", "email": "abc@motors.in", "phone": "9876543210"}'
```

---

### Orders

| Method | Endpoint                     | Description                           |
|--------|------------------------------|---------------------------------------|
| GET    | `/orders/`                   | List orders (filter: status, dealer)  |
| POST   | `/orders/`                   | Create draft order (with items)       |
| GET    | `/orders/{id}/`              | Order detail with all line items      |
| PUT    | `/orders/{id}/`              | Update notes (Draft only)             |
| DELETE | `/orders/{id}/`              | Delete order (restores stock if Confirmed) |
| POST   | `/orders/{id}/confirm/`      | Confirm — validates + deducts stock   |
| POST   | `/orders/{id}/deliver/`      | Mark as delivered                     |
| GET    | `/orders/summary/`           | Aggregated report (bonus)             |

**Create Order with items**
```bash
curl -X POST http://localhost:8000/api/orders/ \
  -H "Content-Type: application/json" \
  -d '{
    "dealer": 1,
    "notes": "Urgent",
    "items": [
      {"product": 1, "quantity": 10}
    ]
  }'
```

**Confirm Order**
```bash
curl -X POST http://localhost:8000/api/orders/1/confirm/
```

**Response on insufficient stock:**
```json
{
  "error": "Stock validation failed.",
  "details": [
    {
      "product": "Brake Pad",
      "sku": "BP-001",
      "available": 5,
      "requested": 10,
      "message": "Insufficient stock for Brake Pad. Available: 5, Requested: 10"
    }
  ]
}
```

**Filter orders**
```bash
curl "http://localhost:8000/api/orders/?status=Draft&dealer_id=1"
```

---

### Order Items (Nested)

| Method | Endpoint                          | Description               |
|--------|-----------------------------------|---------------------------|
| GET    | `/orders/{id}/items/`             | List items in order       |
| POST   | `/orders/{id}/items/`             | Add item (Draft only)     |
| PUT    | `/orders/{id}/items/{item_id}/`   | Update quantity (Draft)   |
| DELETE | `/orders/{id}/items/{item_id}/`   | Remove item (Draft)       |

---

### Inventory (Admin)

| Method | Endpoint                    | Description               |
|--------|-----------------------------|---------------------------|
| GET    | `/inventory/`               | List all stock levels     |
| PUT    | `/inventory/{product_id}/`  | Manual stock adjustment   |

**Adjust stock**
```bash
curl -X PUT http://localhost:8000/api/inventory/1/ \
  -H "Content-Type: application/json" \
  -d '{"quantity": 500, "updated_by": "admin"}'
```

---

## Database Schema

```
Product ──────────── Inventory   (OneToOne)
   │
   └─── OrderItem ──── Order ─── Dealer
              (quantity, unit_price, line_total)
```

### Design Decisions

| Decision | Rationale |
|---|---|
| `unit_price` stored on OrderItem | Preserves price at time of order even if product price changes later |
| `on_delete=PROTECT` on Order→Dealer, OrderItem→Product | Prevents accidental deletion of records with financial history |
| `on_delete=CASCADE` on Order→OrderItem | Deleting an order removes its line items automatically |
| Atomic transaction on confirmation | Prevents race conditions when multiple orders confirm simultaneously |
| `unique_together (order, product)` on OrderItem | Prevents duplicate line items; adding same product updates quantity |
| Status choices as TextChoices | Readable in DB, self-documenting, validated at model level |
| `db_index=True` on SKU, order_number, status | Speeds up frequent search/filter queries |

---

## Business Rules Summary

| Rule | Implementation |
|---|---|
| Stock deducted only on Draft→Confirmed | `confirm()` action with atomic transaction |
| Invalid transitions rejected | `can_transition_to()` method checks allowed transitions |
| Confirmed/Delivered orders are immutable | `update()` override checks status before allowing changes |
| All-or-nothing stock validation | Collects all failures, rejects entire order if any item fails |
| Price locked at order time | `unit_price` copied from product at item creation |
| Auto order number | `ORD-YYYYMMDD-XXXX` generated in `save()` |
| Deleting confirmed order restores stock | `destroy()` override walks items and adds back to inventory |

---

## Assumptions

1. No authentication implemented (out of scope for this assignment) — all endpoints are publicly accessible
2. Inventory record is auto-created with `quantity=0` when a product is created
3. `unit_price` on OrderItem is locked to the product's current price at time of item creation
4. `dealer_code` and `sku` are admin-assigned unique identifiers (not auto-generated)
5. Manual inventory adjustments via the admin endpoint do not retroactively recalculate existing orders
6. Partial update (`PATCH`) is supported alongside `PUT` on all update endpoints

---

## Postman Collection

Import `vikmo_postman_collection.json` into Postman.

The collection includes:
- Auto-saving of `product_id`, `dealer_id`, `order_id` from create responses into collection variables
- All CRUD endpoints
- Confirm / Deliver actions
- Order summary report
- Pre-built failure scenarios (insufficient stock, invalid transitions, edit locked orders)
