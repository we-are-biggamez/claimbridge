# Deliveries now belong to an Order (one bill, one rider trip) instead of a single Sale.

import django.db.models.deletion
from django.db import migrations, models


def point_deliveries_to_orders(apps, schema_editor):
    Delivery = apps.get_model("deliveries", "Delivery")
    Sale = apps.get_model("sales", "Sale")
    for delivery in Delivery.objects.all():
        delivery.order_id = Sale.objects.get(pk=delivery.sale_id).order_id
        delivery.save(update_fields=["order"])


class Migration(migrations.Migration):

    dependencies = [
        ("deliveries", "0001_initial"),
        ("sales", "0002_prices_and_orders"),
    ]

    operations = [
        migrations.AddField(
            model_name="delivery",
            name="order",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name="deliveries", to="sales.order"),
        ),
        migrations.RunPython(point_deliveries_to_orders, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="delivery", name="one_open_delivery_per_sale"),
        migrations.RemoveField(model_name="delivery", name="sale"),
        migrations.AlterField(
            model_name="delivery",
            name="order",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                    related_name="deliveries", to="sales.order"),
        ),
        migrations.AddConstraint(
            model_name="delivery",
            constraint=models.UniqueConstraint(condition=models.Q(("status__in", ["pending", "assigned"])),
                                               fields=("order",), name="one_open_delivery_per_order"),
        ),
    ]
