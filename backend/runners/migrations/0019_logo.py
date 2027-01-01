from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('runners', '0018_go_back')]
    operations = [migrations.CreateModel('Logo', [
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('image', models.BinaryField()),
        ('mark', models.CharField(max_length=12)),
        ('account', models.OneToOneField(on_delete=models.deletion.CASCADE, related_name='logo', to='runners.account')),
    ])]
