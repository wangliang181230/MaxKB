# coding=utf-8
"""
    @project: MaxKB
    @Author：AI Assistant
    @file： application_long_term_memory.py
    @date：2026/12/04
    @desc: 长期记忆数据查询、修改、删除
"""
import datetime

from django.db.models import QuerySet, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from application.models import Application, ApplicationLongTermMemory, Chat
from common.db.search import page_search
from common.exception.app_exception import AppApiException


def parse_start_time(date_str):
    d = datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
    naive = datetime.datetime.combine(d, datetime.time.min)
    return timezone.make_aware(naive, timezone.get_default_timezone())


def parse_end_time(date_str):
    d = datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
    naive = datetime.datetime.combine(d, datetime.time.max)
    return timezone.make_aware(naive, timezone.get_default_timezone())


class ApplicationLongTermMemoryQuerySerializer(serializers.Serializer):
    workspace_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, label=_("Workspace ID"))
    application_id = serializers.UUIDField(required=True, label=_("Application ID"))
    chat_user_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("Chat User ID"))
    username = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("username"))
    start_time = serializers.DateField(
        required=False, allow_null=True, format='%Y-%m-%d', label=_("Start time")
    )
    end_time = serializers.DateField(
        required=False, allow_null=True, format='%Y-%m-%d', label=_("End time")
    )

    def is_valid(self, *, raise_exception=False):
        super().is_valid(raise_exception=True)
        workspace_id = self.data.get('workspace_id')
        query_set = QuerySet(Application).filter(id=self.data.get('application_id'))
        if workspace_id:
            query_set = query_set.filter(workspace_id=workspace_id)
        if not query_set.exists():
            raise AppApiException(500, _('Application id does not exist'))

    def get_query_set(self):
        query_set = QuerySet(ApplicationLongTermMemory).filter(application_id=self.data.get('application_id'))
        chat_user_id = self.data.get('chat_user_id')
        if chat_user_id is not None and chat_user_id != '':
            query_set = query_set.filter(chat_user_id__icontains=chat_user_id)
        # 针对用户姓名（用户名/昵称）检索：先从对话记录中匹配出对话用户id，再过滤长期记忆
        username = self.data.get('username')
        if username is not None and username != '':
            matched_chat_user_ids = list(
                QuerySet(Chat)
                .filter(application_id=self.data.get('application_id'))
                .filter(
                    Q(asker__username__icontains=username) | Q(asker__nick_name__icontains=username)
                )
                .values_list('chat_user_id', flat=True)
                .distinct()
            )
            query_set = query_set.filter(chat_user_id__in=matched_chat_user_ids)
        # 按时间区间筛选：update_time 与 last_extract_time 任一字段命中区间即返回
        start_time = self.data.get('start_time')
        end_time = self.data.get('end_time')
        start_val = parse_start_time(str(start_time)) if start_time is not None else None
        end_val = parse_end_time(str(end_time)) if end_time is not None else None
        if start_val is not None and end_val is not None:
            query_set = query_set.filter(
                Q(last_extract_time__range=(start_val, end_val)) | Q(update_time__range=(start_val, end_val))
            )
        elif start_val is not None:
            query_set = query_set.filter(
                Q(last_extract_time__gte=start_val) | Q(update_time__gte=start_val)
            )
        elif end_val is not None:
            query_set = query_set.filter(
                Q(last_extract_time__lte=end_val) | Q(update_time__lte=end_val)
            )
        return query_set.order_by('-update_time')

    def get_asker_map(self, chat_user_ids):
        """根据对话用户id查询最近一次对话的访问者信息（用户名/昵称）"""
        asker_map = {}
        if not chat_user_ids:
            return asker_map
        chats = (
            QuerySet(Chat)
            .filter(application_id=self.data.get('application_id'), chat_user_id__in=chat_user_ids)
            .order_by('chat_user_id', '-update_time')
            .only('chat_user_id', 'asker')
        )
        for chat in chats:
            if chat.chat_user_id not in asker_map:
                asker = chat.asker or {}
                asker_map[chat.chat_user_id] = {
                    'username': asker.get('username') or str(chat.chat_user_id),
                    'nick_name': asker.get('nick_name') or asker.get('username') or str(chat.chat_user_id),
                }
        return asker_map

    def list(self, with_valid=True):
        if with_valid:
            self.is_valid(raise_exception=True)
        return [self.to_dict(memory, {}) for memory in self.get_query_set()]

    @staticmethod
    def to_dict(memory, asker_map):
        return {
            'id': str(memory.id),
            'application_id': str(memory.application_id),
            'chat_user_id': memory.chat_user_id,
            'asker': asker_map.get(
                memory.chat_user_id,
                {'username': str(memory.chat_user_id), 'nick_name': str(memory.chat_user_id)},
            ),
            'memory': memory.memory,
            'last_extract_time': memory.last_extract_time,
            'create_time': memory.create_time,
            'update_time': memory.update_time,
        }

    def page(self, current_page: int, page_size: int, with_valid=True):
        if with_valid:
            self.is_valid(raise_exception=True)
        query_set = self.get_query_set()
        page_records = list(query_set[(current_page - 1) * page_size:current_page * page_size])
        asker_map = self.get_asker_map([record.chat_user_id for record in page_records])
        return page_search(
            current_page, page_size, query_set,
            post_records_handler=lambda memory: self.to_dict(memory, asker_map))


class ApplicationLongTermMemoryEditSerializer(serializers.Serializer):
    memory = serializers.CharField(required=True, allow_blank=True, label=_("Long-term memory content"))


class ApplicationLongTermMemoryCreateSerializer(serializers.Serializer):
    workspace_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, label=_("Workspace ID"))
    application_id = serializers.UUIDField(required=True, label=_("Application ID"))
    chat_user_id = serializers.CharField(required=True, label=_("Chat User ID"))
    memory = serializers.CharField(required=True, allow_blank=True, label=_("Long-term memory content"))

    def is_valid(self, *, raise_exception=False):
        super().is_valid(raise_exception=True)
        workspace_id = self.data.get('workspace_id')
        query_set = QuerySet(Application).filter(id=self.data.get('application_id'))
        if workspace_id:
            query_set = query_set.filter(workspace_id=workspace_id)
        if not query_set.exists():
            raise AppApiException(500, _('Application id does not exist'))

    def create(self, with_valid=True):
        if with_valid:
            self.is_valid(raise_exception=True)
        application_id = self.data.get('application_id')
        chat_user_id = self.data.get('chat_user_id').strip()
        if not chat_user_id:
            raise AppApiException(500, _('Chat User ID is required'))
        if QuerySet(ApplicationLongTermMemory).filter(
            application_id=application_id, chat_user_id=chat_user_id
        ).exists():
            raise AppApiException(500, _('Long-term memory of this chat user already exists'))
        memory = ApplicationLongTermMemory(
            application_id=application_id,
            chat_user_id=chat_user_id,
            memory=self.data.get('memory'),
        )
        memory.save()
        return self.to_dict(memory)

    @staticmethod
    def to_dict(memory):
        return {
            'id': str(memory.id),
            'application_id': str(memory.application_id),
            'chat_user_id': memory.chat_user_id,
            'memory': memory.memory,
            'last_extract_time': memory.last_extract_time,
            'create_time': memory.create_time,
            'update_time': memory.update_time,
        }


class ApplicationLongTermMemoryChatUserSerializer(serializers.Serializer):
    """当前智能体下的对话用户列表，附带是否已有长期记忆标识"""

    workspace_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, label=_("Workspace ID"))
    application_id = serializers.UUIDField(required=True, label=_("Application ID"))

    def is_valid(self, *, raise_exception=False):
        super().is_valid(raise_exception=True)
        workspace_id = self.data.get('workspace_id')
        query_set = QuerySet(Application).filter(id=self.data.get('application_id'))
        if workspace_id:
            query_set = query_set.filter(workspace_id=workspace_id)
        if not query_set.exists():
            raise AppApiException(500, _('Application id does not exist'))

    def list(self, with_valid=True):
        if with_valid:
            self.is_valid(raise_exception=True)
        application_id = self.data.get('application_id')
        existing_ids = set(
            QuerySet(ApplicationLongTermMemory)
            .filter(application_id=application_id)
            .values_list('chat_user_id', flat=True)
        )
        user_map = {}
        chats = (
            QuerySet(Chat)
            .filter(application_id=application_id)
            .exclude(chat_user_id__isnull=True)
            .order_by('chat_user_id', '-update_time')
            .only('chat_user_id', 'asker')
        )
        for chat in chats:
            if not chat.chat_user_id or chat.chat_user_id in user_map:
                continue
            asker = chat.asker or {}
            user_map[chat.chat_user_id] = {
                'chat_user_id': str(chat.chat_user_id),
                'username': asker.get('username') or str(chat.chat_user_id),
                'nick_name': asker.get('nick_name') or asker.get('username') or str(chat.chat_user_id),
                'has_memory': chat.chat_user_id in existing_ids,
            }
        return sorted(user_map.values(), key=lambda item: item['username'])


class ApplicationLongTermMemoryOperateSerializer(serializers.Serializer):
    workspace_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, label=_("Workspace ID"))
    application_id = serializers.UUIDField(required=True, label=_("Application ID"))
    memory_id = serializers.UUIDField(required=True, label=_("Long-term memory ID"))

    def get_instance(self):
        instance = QuerySet(ApplicationLongTermMemory).filter(id=self.data.get('memory_id'),
                                                              application_id=self.data.get('application_id')).first()
        if instance is None:
            raise AppApiException(500, _('Long-term memory does not exist'))
        return instance

    def is_valid(self, *, raise_exception=False):
        super().is_valid(raise_exception=True)
        workspace_id = self.data.get('workspace_id')
        query_set = QuerySet(Application).filter(id=self.data.get('application_id'))
        if workspace_id:
            query_set = query_set.filter(workspace_id=workspace_id)
        if not query_set.exists():
            raise AppApiException(500, _('Application id does not exist'))

    def edit(self, instance, with_valid=True):
        if with_valid:
            self.is_valid(raise_exception=True)
            ApplicationLongTermMemoryEditSerializer(data=instance).is_valid(raise_exception=True)
        memory = self.get_instance()
        memory.memory = instance.get('memory')
        memory.save()
        return True

    def delete(self, with_valid=True):
        if with_valid:
            self.is_valid(raise_exception=True)
        self.get_instance().delete()
        return True
