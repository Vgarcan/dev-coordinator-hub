"""Create the local message store. No demo records are inserted."""
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name='AgentMessage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('project', models.CharField(max_length=40)),
                ('thread', models.CharField(max_length=40)),
                ('actor', models.CharField(max_length=64)),
                ('message_id', models.UUIDField()),
                ('text', models.CharField(max_length=2000)),
                ('created', models.DateTimeField(auto_now_add=True)),
            ],
            options={'constraints': [models.UniqueConstraint(
                fields=('project', 'thread', 'actor', 'message_id'), name='unique_agent_message',
            )]},
        )
    ]
