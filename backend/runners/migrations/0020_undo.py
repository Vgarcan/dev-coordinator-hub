import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('runners', '0019_logo')]
    operations = [
        migrations.AddField('project', 'changeable', models.BooleanField(default=False)),
        migrations.CreateModel('Undo', [
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('kind', models.CharField(choices=[('one', 'Undo one change'), ('point', 'Return to a point')], max_length=5)),
            ('commit', models.CharField(max_length=64)),
            ('subject', models.CharField(blank=True, max_length=200)),
            ('user', models.CharField(max_length=150)),
            ('state', models.CharField(choices=[
                ('asked', 'Waiting for the server'), ('looking', 'Looking at what would change'), ('seen', 'Waiting for you'),
                ('agreed', 'Waiting for the server'), ('doing', 'Going back'), ('done', 'Done'), ('failed', 'Not done')], default='asked', max_length=7)),
            ('seen', models.JSONField(blank=True, null=True)),
            ('problem', models.CharField(blank=True, max_length=300)),
            ('made', models.CharField(blank=True, max_length=64)),
            ('saved', models.CharField(blank=True, max_length=200)),
            ('created', models.DateTimeField(auto_now_add=True)),
            ('moved', models.DateTimeField()),
            ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='undos', to='runners.project')),
        ], options={'ordering': ['-created', '-pk']}),
    ]
