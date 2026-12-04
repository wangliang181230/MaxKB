# coding=utf-8
"""
    @project: MaxKB
    @Author：AI Assistant
    @file： application_long_term_memory.py
    @date：2026/12/04
    @desc: 长期记忆接口文档
"""
from django.utils.translation import gettext_lazy as _
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter

from application.serializers.application_long_term_memory import (
    ApplicationLongTermMemoryQuerySerializer,
    ApplicationLongTermMemoryEditSerializer,
    ApplicationLongTermMemoryCreateSerializer,
)
from common.mixins.api_mixin import APIMixin


class ApplicationLongTermMemoryQueryAPI(APIMixin):
    @staticmethod
    def get_request():
        return ApplicationLongTermMemoryQuerySerializer

    @staticmethod
    def get_parameters():
        return [
            OpenApiParameter(
                name="workspace_id",
                description="工作空间id",
                type=OpenApiTypes.STR,
                location='path',
                required=True,
            ),
            OpenApiParameter(
                name="application_id",
                description="application ID",
                type=OpenApiTypes.STR,
                location='path',
                required=True,
            ),
            OpenApiParameter(
                name="chat_user_id",
                description=_("Chat User ID"),
                type=OpenApiTypes.STR,
                required=False,
            ),
            OpenApiParameter(
                name="username",
                description=_("username"),
                type=OpenApiTypes.STR,
                required=False,
            ),
            OpenApiParameter(
                name="start_time",
                description=_("Start time (last extract time)"),
                type=OpenApiTypes.DATE,
                required=False,
            ),
            OpenApiParameter(
                name="end_time",
                description=_("End time (last extract time)"),
                type=OpenApiTypes.DATE,
                required=False,
            ),
        ]

    @staticmethod
    def get_response():
        return None


class ApplicationLongTermMemoryQueryPageAPI(APIMixin):
    @staticmethod
    def get_request():
        return ApplicationLongTermMemoryQueryAPI.get_request()

    @staticmethod
    def get_parameters():
        return [
            *ApplicationLongTermMemoryQueryAPI.get_parameters(),
            OpenApiParameter(
                name="current_page",
                description=_("Current page"),
                type=OpenApiTypes.INT,
                location='path',
                required=True,
            ),
            OpenApiParameter(
                name="page_size",
                description=_("Page size"),
                type=OpenApiTypes.INT,
                location='path',
                required=True,
            ),
        ]

    @staticmethod
    def get_response():
        return None


class ApplicationLongTermMemoryOperateAPI(APIMixin):
    @staticmethod
    def get_request():
        return ApplicationLongTermMemoryEditSerializer

    @staticmethod
    def get_parameters():
        return [
            *ApplicationLongTermMemoryQueryAPI.get_parameters(),
            OpenApiParameter(
                name="memory_id",
                description=_("Long-term memory ID"),
                type=OpenApiTypes.STR,
                location='path',
                required=True,
            ),
        ]

    @staticmethod
    def get_response():
        return None


class ApplicationLongTermMemoryCreateAPI(APIMixin):
    @staticmethod
    def get_request():
        return ApplicationLongTermMemoryCreateSerializer

    @staticmethod
    def get_parameters():
        return [
            OpenApiParameter(
                name="workspace_id",
                description="工作空间id",
                type=OpenApiTypes.STR,
                location='path',
                required=True,
            ),
            OpenApiParameter(
                name="application_id",
                description="application ID",
                type=OpenApiTypes.STR,
                location='path',
                required=True,
            ),
        ]

    @staticmethod
    def get_response():
        return None


class ApplicationLongTermMemoryChatUserAPI(APIMixin):
    @staticmethod
    def get_request():
        return None

    @staticmethod
    def get_parameters():
        return [
            OpenApiParameter(
                name="workspace_id",
                description="工作空间id",
                type=OpenApiTypes.STR,
                location='path',
                required=True,
            ),
            OpenApiParameter(
                name="application_id",
                description="application ID",
                type=OpenApiTypes.STR,
                location='path',
                required=True,
            ),
        ]

    @staticmethod
    def get_response():
        return None
