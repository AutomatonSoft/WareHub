import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("database", "0054_kid_active_place_constraint")]

    operations = [
        migrations.CreateModel(
            name="TemuEanAllocation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source_ean", models.CharField(max_length=13)),
                ("temu_ean", models.CharField(max_length=13, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("kid", models.OneToOneField(on_delete=models.PROTECT, to="database.kid")),
                ("pool", models.OneToOneField(on_delete=models.PROTECT, to="database.eanpool")),
            ],
        ),
    ]
