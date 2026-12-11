# coding=utf-8
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('models_provider', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='model',
            name='config',
            field=models.JSONField(blank=True, default=dict, verbose_name='模型功能配置'),
        ),
    ]
