"""Accounts become rows, and agents, switches and the change register appear."""
import django.db.models.deletion
from django.db import migrations, models

EFFORTS = [('low', 'Bajo'), ('medium', 'Medio'), ('high', 'Alto'), ('xhigh', 'Muy alto'), ('max', 'Máximo')]


class Migration(migrations.Migration):
    dependencies = [('runners', '0002_shared_cache')]

    operations = [
        migrations.RenameField('runner', 'accounts', 'old_accounts'),
        migrations.AddField('runner', 'paused', models.BooleanField(default=False)),
        migrations.AddField('runner', 'language', models.CharField(blank=True, max_length=40, default=''),
                            preserve_default=False),
        migrations.AddField('runner', 'timeout_minutes', models.PositiveSmallIntegerField(blank=True, null=True)),
        migrations.AddField('runner', 'max_minutes', models.PositiveSmallIntegerField(default=15)),
        migrations.AddField('runner', 'providers', models.JSONField(blank=True, default=list)),
        migrations.AddField('runner', 'checks', models.JSONField(blank=True, default=list)),
        migrations.AddField('runner', 'sync_wanted', models.BooleanField(default=False)),
        migrations.AddField('project', 'enabled', models.BooleanField(default=False)),
        migrations.AddField('job', 'kind', models.CharField(
            choices=[('card', 'Ficha'), ('ask', 'Encargo')], default='card', max_length=10)),
        *(migrations.AddField('job', name, field, preserve_default=False) for name, field in (
            ('agent', models.CharField(blank=True, max_length=40, default='')),
            ('model', models.CharField(blank=True, max_length=80, default='')),
            ('effort', models.CharField(blank=True, choices=EFFORTS, max_length=10, default='')),
            ('instructions', models.TextField(blank=True, default='')),
            ('prompt', models.TextField(blank=True, default='')),
            ('detail', models.CharField(blank=True, max_length=300, default='')),
        )),
        migrations.AlterField('job', 'error', models.CharField(blank=True, max_length=12, choices=[
            ('login', 'La cuenta necesita iniciar sesión en el servidor.'),
            ('limit', 'La cuenta ha llegado a su límite de uso.'),
            ('timeout', 'Se agotó el tiempo máximo.'),
            ('interrupted', 'El runner se detuvo a mitad del trabajo.'),
            ('not_allowed', 'El runner no tiene autorizado ese proyecto o esa cuenta.'),
            ('snapshot', 'No se pudo preparar la copia del proyecto.'),
            ('sandbox', 'No se pudo abrir la jaula del agente.'),
            ('output', 'La respuesta del agente no tenía el formato esperado.'),
            ('model', 'El proveedor no acepta ese modelo.'),
            ('agent', 'El agente terminó con un error.')])),
        migrations.CreateModel('Account', [
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=40)),
            ('provider', models.CharField(choices=[('claude', 'Claude'), ('codex', 'ChatGPT (Codex)')], max_length=20)),
            ('model', models.CharField(blank=True, max_length=80)),
            ('in_file', models.BooleanField(default=False)),
            ('ready', models.BooleanField(default=False)),
            ('sign_in', models.CharField(blank=True, max_length=10, choices=[
                ('', 'Sin pedir'), ('requested', 'Pedido'), ('started', 'Empezado'),
                ('waiting', 'Esperando el código'), ('failed', 'No se completó')])),
            ('sign_in_at', models.DateTimeField(blank=True, null=True)),
            ('runner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='accounts',
                                         to='runners.runner')),
        ], options={'ordering': ['name'], 'constraints': [
            models.UniqueConstraint(fields=('runner', 'name'), name='unique_runner_account')]}),
        migrations.CreateModel('Agent', [
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=40, unique=True)),
            ('model', models.CharField(blank=True, max_length=80)),
            ('effort', models.CharField(blank=True, choices=EFFORTS, max_length=10)),
            ('instructions', models.TextField(blank=True, max_length=4000)),
            ('created', models.DateTimeField(auto_now_add=True)),
            ('account', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='agents',
                                          to='runners.account')),
        ], options={'ordering': ['name']}),
        migrations.CreateModel('Change', [
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('user', models.CharField(max_length=150)),
            ('text', models.CharField(max_length=300)),
            ('created', models.DateTimeField(auto_now_add=True)),
        ], options={'ordering': ['-created', '-pk']}),
    ]
