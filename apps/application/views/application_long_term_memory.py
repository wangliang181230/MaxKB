# coding=utf-8
"""
    @project: MaxKB
    @Author：AI Assistant
    @file： application_long_term_memory.py
    @date：2026/12/04
    @desc: 长期记忆数据管理接口
"""
from drf_spectacular.utils import extend_schema
from django.utils.translation import gettext_lazy as _
from rest_framework.request import Request
from rest_framework.views import APIView

from application.api.application_long_term_memory import (
    ApplicationLongTermMemoryQueryAPI,
    ApplicationLongTermMemoryQueryPageAPI,
    ApplicationLongTermMemoryOperateAPI,
    ApplicationLongTermMemoryCreateAPI,
    ApplicationLongTermMemoryChatUserAPI,
)
from application.serializers.application_long_term_memory import (
    ApplicationLongTermMemoryQuerySerializer,
    ApplicationLongTermMemoryOperateSerializer,
    ApplicationLongTermMemoryCreateSerializer,
    ApplicationLongTermMemoryChatUserSerializer,
)
from common.auth import TokenAuth
from common.auth.authentication import has_permissions
from common.constants.permission_constants import PermissionConstants, RoleConstants, ViewPermission, CompareConstants
from common.result import result
from common.utils.common import query_params_to_single_dict


class ApplicationLongTermMemory(APIView):
    authentication_classes = [TokenAuth]

    @extend_schema(
        methods=['GET'],
        description=_("Get the long-term memory list"),
        summary=_("Get the long-term memory list"),
        operation_id=_("Get the long-term memory list"),  # type: ignore
        request=ApplicationLongTermMemoryQueryAPI.get_request(),
        parameters=ApplicationLongTermMemoryQueryAPI.get_parameters(),
        responses=ApplicationLongTermMemoryQueryAPI.get_response(),
        tags=[_("Application/Long-term Memory")]  # type: ignore
    )
    @has_permissions(PermissionConstants.APPLICATION_CHAT_LOG_READ.get_workspace_application_permission(),
                     PermissionConstants.APPLICATION_CHAT_LOG_READ.get_workspace_permission_workspace_manage_role(),
                     ViewPermission([RoleConstants.USER.get_workspace_role()],
                                    [PermissionConstants.APPLICATION.get_workspace_application_permission()],
                                    CompareConstants.AND),
                     RoleConstants.WORKSPACE_MANAGE.get_workspace_role())
    def get(self, request: Request, workspace_id: str, application_id: str):
        return result.success(ApplicationLongTermMemoryQuerySerializer(
            data={**query_params_to_single_dict(request.query_params), 'workspace_id': workspace_id,
                  'application_id': application_id}).list())

    @extend_schema(
        methods=['POST'],
        description=_("Create the long-term memory"),
        summary=_("Create the long-term memory"),
        operation_id=_("Create the long-term memory"),  # type: ignore
        request=ApplicationLongTermMemoryCreateAPI.get_request(),
        parameters=ApplicationLongTermMemoryCreateAPI.get_parameters(),
        responses=ApplicationLongTermMemoryCreateAPI.get_response(),
        tags=[_("Application/Long-term Memory")]  # type: ignore
    )
    @has_permissions(PermissionConstants.APPLICATION_CHAT_LOG_ANNOTATION.get_workspace_application_permission(),
                     PermissionConstants.APPLICATION_CHAT_LOG_ANNOTATION.get_workspace_permission_workspace_manage_role(),
                     ViewPermission([RoleConstants.USER.get_workspace_role()],
                                    [PermissionConstants.APPLICATION.get_workspace_application_permission()],
                                    CompareConstants.AND),
                     RoleConstants.WORKSPACE_MANAGE.get_workspace_role())
    def post(self, request: Request, workspace_id: str, application_id: str):
        return result.success(ApplicationLongTermMemoryCreateSerializer(
            data={**request.data, 'workspace_id': workspace_id, 'application_id': application_id}).create())

    class ChatUser(APIView):
        authentication_classes = [TokenAuth]

        @extend_schema(
            methods=['GET'],
            description=_("Get the chat user list of the application"),
            summary=_("Get the chat user list of the application"),
            operation_id=_("Get the chat user list of the application"),  # type: ignore
            parameters=ApplicationLongTermMemoryChatUserAPI.get_parameters(),
            responses=ApplicationLongTermMemoryChatUserAPI.get_response(),
            tags=[_("Application/Long-term Memory")]  # type: ignore
        )
        @has_permissions(PermissionConstants.APPLICATION_CHAT_LOG_READ.get_workspace_application_permission(),
                         PermissionConstants.APPLICATION_CHAT_LOG_READ.get_workspace_permission_workspace_manage_role(),
                         ViewPermission([RoleConstants.USER.get_workspace_role()],
                                        [PermissionConstants.APPLICATION.get_workspace_application_permission()],
                                        CompareConstants.AND),
                         RoleConstants.WORKSPACE_MANAGE.get_workspace_role())
        def get(self, request: Request, workspace_id: str, application_id: str):
            return result.success(ApplicationLongTermMemoryChatUserSerializer(
                data={**query_params_to_single_dict(request.query_params), 'workspace_id': workspace_id,
                      'application_id': application_id}).list())

    class Page(APIView):
        authentication_classes = [TokenAuth]

        @extend_schema(
            methods=['GET'],
            description=_("Get the long-term memory list by page"),
            summary=_("Get the long-term memory list by page"),
            operation_id=_("Get the long-term memory list by page"),  # type: ignore
            request=ApplicationLongTermMemoryQueryPageAPI.get_request(),
            parameters=ApplicationLongTermMemoryQueryPageAPI.get_parameters(),
            responses=ApplicationLongTermMemoryQueryPageAPI.get_response(),
            tags=[_("Application/Long-term Memory")]  # type: ignore
        )
        @has_permissions(PermissionConstants.APPLICATION_CHAT_LOG_READ.get_workspace_application_permission(),
                         PermissionConstants.APPLICATION_CHAT_LOG_READ.get_workspace_permission_workspace_manage_role(),
                         ViewPermission([RoleConstants.USER.get_workspace_role()],
                                        [PermissionConstants.APPLICATION.get_workspace_application_permission()],
                                        CompareConstants.AND),
                         RoleConstants.WORKSPACE_MANAGE.get_workspace_role())
        def get(self, request: Request, workspace_id: str, application_id: str, current_page: int, page_size: int):
            return result.success(ApplicationLongTermMemoryQuerySerializer(
                data={**query_params_to_single_dict(request.query_params), 'workspace_id': workspace_id,
                      'application_id': application_id}).page(current_page=current_page, page_size=page_size))

    class Operate(APIView):
        authentication_classes = [TokenAuth]

        @extend_schema(
            methods=['PUT'],
            description=_("Edit the long-term memory"),
            summary=_("Edit the long-term memory"),
            operation_id=_("Edit the long-term memory"),  # type: ignore
            request=ApplicationLongTermMemoryOperateAPI.get_request(),
            parameters=ApplicationLongTermMemoryOperateAPI.get_parameters(),
            responses=ApplicationLongTermMemoryOperateAPI.get_response(),
            tags=[_("Application/Long-term Memory")]  # type: ignore
        )
        @has_permissions(PermissionConstants.APPLICATION_CHAT_LOG_ANNOTATION.get_workspace_application_permission(),
                         PermissionConstants.APPLICATION_CHAT_LOG_ANNOTATION.get_workspace_permission_workspace_manage_role(),
                         ViewPermission([RoleConstants.USER.get_workspace_role()],
                                        [PermissionConstants.APPLICATION.get_workspace_application_permission()],
                                        CompareConstants.AND),
                         RoleConstants.WORKSPACE_MANAGE.get_workspace_role())
        def put(self, request: Request, workspace_id: str, application_id: str, memory_id: str):
            return result.success(ApplicationLongTermMemoryOperateSerializer(
                data={**request.data, 'workspace_id': workspace_id, 'application_id': application_id,
                      'memory_id': memory_id}).edit({**request.data}))

        @extend_schema(
            methods=['DELETE'],
            description=_("Delete the long-term memory"),
            summary=_("Delete the long-term memory"),
            operation_id=_("Delete the long-term memory"),  # type: ignore
            parameters=ApplicationLongTermMemoryOperateAPI.get_parameters(),
            responses=ApplicationLongTermMemoryOperateAPI.get_response(),
            tags=[_("Application/Long-term Memory")]  # type: ignore
        )
        @has_permissions(PermissionConstants.APPLICATION_CHAT_LOG_ANNOTATION.get_workspace_application_permission(),
                         PermissionConstants.APPLICATION_CHAT_LOG_ANNOTATION.get_workspace_permission_workspace_manage_role(),
                         ViewPermission([RoleConstants.USER.get_workspace_role()],
                                        [PermissionConstants.APPLICATION.get_workspace_application_permission()],
                                        CompareConstants.AND),
                         RoleConstants.WORKSPACE_MANAGE.get_workspace_role())
        def delete(self, request: Request, workspace_id: str, application_id: str, memory_id: str):
            return result.success(ApplicationLongTermMemoryOperateSerializer(
                data={'workspace_id': workspace_id, 'application_id': application_id,
                      'memory_id': memory_id}).delete())
