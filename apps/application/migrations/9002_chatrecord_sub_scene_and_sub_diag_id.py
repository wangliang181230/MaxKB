# coding=utf-8

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('application', '9001_application_long_term__last_extract_time'),
    ]

    operations = [
        migrations.AddField(
            model_name='chatrecord',
            name='sub_scene',
            field=models.CharField(blank=True, default=None, max_length=128, null=True, verbose_name='子场景'),
        ),
        migrations.AddField(
            model_name='chatrecord',
            name='sub_diag_id',
            field=models.UUIDField(blank=True, db_index=True, default=None, max_length=128, null=True,
                                   verbose_name='子对话id'),
        ),
    ]
