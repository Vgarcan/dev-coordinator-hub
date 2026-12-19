import uuid
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('dashboard', '0001_agentmessage')]
    operations = [migrations.CreateModel(
        name='Evidence', fields=[
            ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ('project', models.SlugField()), ('story', models.SlugField()),
            ('actor', models.CharField(max_length=160)), ('caption', models.CharField(max_length=240)),
            ('image', models.BinaryField()), ('created', models.DateTimeField(auto_now_add=True)),
            ('reply', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                        to='dashboard.agentmessage')),
        ], options={'indexes': [models.Index(fields=['project', 'story', 'created'], name='story_evidence_date')]},
    )]
