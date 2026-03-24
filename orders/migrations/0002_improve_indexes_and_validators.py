"""
Migration: add composite index on (dealer, status) and MinValueValidator fields.
"""
from django.db import migrations, models
import django.core.validators


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0001_initial'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='order',
            index=models.Index(fields=['dealer', 'status'], name='orders_order_dealer_status_idx'),
        ),
        migrations.AddIndex(
            model_name='product',
            index=models.Index(fields=['name'], name='orders_product_name_idx'),
        ),
        migrations.AlterField(
            model_name='product',
            name='price',
            field=models.DecimalField(
                decimal_places=2, max_digits=10,
                validators=[django.core.validators.MinValueValidator(0)],
                help_text='Current selling price in INR'
            ),
        ),
        migrations.AlterField(
            model_name='orderitem',
            name='quantity',
            field=models.PositiveIntegerField(
                validators=[django.core.validators.MinValueValidator(1)],
                help_text='Must be at least 1'
            ),
        ),
        migrations.AlterField(
            model_name='orderitem',
            name='unit_price',
            field=models.DecimalField(
                decimal_places=2, max_digits=10,
                validators=[django.core.validators.MinValueValidator(0)],
                help_text='Price at time of order — frozen'
            ),
        ),
    ]
