# coding=utf-8
"""
    @project: MaxKB
    @Author：虎虎
    @file： chat.py
    @date：2025/6/9 11:23
    @desc:
"""
import json
import os
from gettext import gettext
from typing import List, Dict

import uuid_utils.compat as uuid
from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils.translation import gettext_lazy as _
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from rest_framework import serializers

from application.chat_pipeline.pipeline_manage import PipelineManage
from application.chat_pipeline.step.chat_step.i_chat_step import PostResponseHandler
from application.chat_pipeline.step.chat_step.impl.base_chat_step import BaseChatStep
from application.chat_pipeline.step.generate_human_message_step.impl.base_generate_human_message_step import \
    BaseGenerateHumanMessageStep
from application.chat_pipeline.step.reset_problem_step.impl.base_reset_problem_step import BaseResetProblemStep
from application.chat_pipeline.step.search_dataset_step.impl.base_search_dataset_step import BaseSearchDatasetStep
from application.flow.common import Answer, Workflow
from application.flow.i_step_node import WorkFlowPostHandler
from application.flow.tools import to_stream_response_simple
from application.flow.workflow_manage import WorkflowManage
from application.models import Application, ApplicationTypeChoices, \
    ChatUserType, ApplicationChatUserStats, ApplicationAccessToken, ChatRecord, Chat, ApplicationVersion
from application.serializers.application import ApplicationOperateSerializer
from application.serializers.common import ChatInfo
from common.auth.authentication import get_is_permissions
from common.constants.permission_constants import CompareConstants, PermissionConstants, RoleConstants, ViewPermission
from common.database_model_manage.database_model_manage import DatabaseModelManage
from common.exception.app_exception import AppApiException, AppChatNumOutOfBoundsFailed, AppUnauthorizedFailed, ChatException
from common.handle.base_to_response import BaseToResponse
from common.handle.impl.response.openai_to_response import OpenaiToResponse
from common.handle.impl.response.system_to_response import SystemToResponse
from common.utils.common import flat_map, get_file_content, is_valid_uuid, uuid_to_long
from common.utils.file_reference import validate_chat_file_references
from common.utils.logger import maxkb_logger
from knowledge.models import Document, Paragraph
from maxkb.conf import PROJECT_DIR
from models_provider.models import Model, Status
from models_provider.tools import get_model_by_id, get_model_instance_by_model_workspace_id
from system_manage.models import UserGroupRelation, UserGroup
from system_manage.models.chat_user import ChatUser
from system_manage.models.resource_mapping import ResourceMapping


def _unique_chat_user_name(base: str, exclude_id=None) -> str:
    """
    生成不与他人冲突的用户名/昵称（ChatUser.username、nick_name 均有唯一约束）
    限制重试次数，冲突时用随机后缀兜底，避免无界查询循环
    """

    def name_exists(name):
        q = Q(nick_name=name) | Q(username=name)
        if exclude_id is not None:
            q = q & ~Q(id=exclude_id)
        return QuerySet(ChatUser).filter(q).exists()

    if not name_exists(base):
        return base
    for counter in range(1, 101):
        name = f"{base}_{counter}"
        if not name_exists(name):
            return name
    return f"{base}_{uuid.uuid7().hex[:8]}"


def _ensure_chat_user_group(user_id, group_id):
    """
    关联对话用户与用户组；组不存在时自动创建（业务系统通过角色代码关联）
    """
    try:
        if not QuerySet(UserGroup).filter(id=group_id).exists():
            group_name = group_id
            # UserGroup.name 有唯一约束：已存在同名异 ID 的组时追加随机后缀，避免创建失败
            if QuerySet(UserGroup).filter(name=group_name).exists():
                group_name = f"{group_id}_{uuid.uuid7().hex[:8]}"
            try:
                with transaction.atomic():
                    UserGroup(id=group_id, name=group_name).save()
                maxkb_logger.info(f"用户组不存在，自动创建用户组：group_id={group_id}")
            except IntegrityError:
                # 并发首次 open：另一请求已创建同一组（主键/名称唯一约束冲突），直接复用，
                # 不能因此中断后续的组关联创建
                maxkb_logger.info(f"用户组已被并发创建，直接复用：group_id={group_id}")
        # 已存在关联时不重复创建（接口幂等，避免重复关系数据）
        UserGroupRelation.objects.get_or_create(user_id=user_id, group_id=group_id)
        maxkb_logger.info(f"保存用户组关联数据成功：user_id={user_id}, group_id={group_id}")
    except Exception as e:
        maxkb_logger.error(f"保存用户组关联数据失败：user_id={user_id}, group_id={group_id}, error：{e}", exc_info=True)


def ensure_chat_user_exists(chat_user_id, username, email=None, phone="", group_id=None):
    """
    确保对话用户存在，如果不存在则创建
    :param chat_user_id: 用户ID（UUID格式）
    :param username: 用户名
    :param email: 电子邮箱
    :param phone: 手机号码
    :return: 用户信息字典
    """
    # chat_user_id 必须是合法 UUID，否则 ChatUser.id（UUIDField）查询会直接抛异常导致 500
    if not is_valid_uuid(chat_user_id):
        maxkb_logger.warning(f"对话用户ID不是合法的 UUID，跳过用户关联处理：chat_user_id={chat_user_id}")
        return None
    # 查询用户是否存在
    existing_user = QuerySet(ChatUser).filter(id=chat_user_id).first()
    if existing_user:
        try:
            need_update = False
            if email and existing_user.email != email:
                existing_user.email = email
                need_update = True
            if phone and existing_user.phone != phone:
                existing_user.phone = phone
                need_update = True
            if existing_user.uid is None:
                existing_user.uid = uuid_to_long(existing_user.id)
                need_update = True

            # username 需要变化时重新生成不冲突的名称后再更新（相等判断，不能再用 startswith）
            if username and existing_user.username != username:
                new_username = _unique_chat_user_name(username, exclude_id=chat_user_id)
                # 唯一性转换后与当前存储值一致（如存储值为带后缀的 "张三_1"）时跳过，
                # 否则每次 open 都会重复 exists() 查询并执行无效 UPDATE
                if new_username != existing_user.username:
                    # 判断昵称是否需要一起修改（如果昵称为空或等于用户名时，需要）
                    if not existing_user.nick_name or existing_user.nick_name == existing_user.username:
                        existing_user.nick_name = new_username
                    existing_user.username = new_username
                    need_update = True

            # 统一保存，避免多次 save() 产生多条 UPDATE 语句
            if need_update:
                existing_user.save()
        except Exception as e:
            maxkb_logger.error(f"保存对话用户数据失败：chat_user_id={chat_user_id}, username={username}, email={email}, phone={phone}, error: {e}", exc_info=True)
        # 已存在用户同样需要同步用户组（业务系统传入 group_id 时）
        if group_id:
            _ensure_chat_user_group(existing_user.id, group_id)
        return existing_user

    # 用户不存在，创建新用户

    # 使用传入的username或默认值
    user_username = _unique_chat_user_name(username or f"user_{chat_user_id}")

    # 创建用户对象，并保存
    new_user = ChatUser(
        id=chat_user_id,
        uid=uuid_to_long(chat_user_id),
        email=email,
        phone=phone or "",
        nick_name=user_username,
        username=user_username,
        password="",
        source="BUSINESS",  # 业务系统传过来的
        is_active=True
    )
    try:
        with transaction.atomic():
            new_user.save()
    except IntegrityError:
        # 并发首次 open 时主键/唯一约束冲突：另一请求已创建同一用户，直接复用
        existing_user = QuerySet(ChatUser).filter(id=chat_user_id).first()
        if existing_user is not None:
            maxkb_logger.info(f"对话用户已被并发创建，直接复用：id={existing_user.id}")
            # 与新建路径保持同样的组关联（含默认组），避免并发落败方丢失用户组数据
            _ensure_chat_user_group(existing_user.id, group_id or "common_user")
            return existing_user
        raise
    maxkb_logger.info(f"保存对话用户数据成功：id={new_user.id}, name={new_user.username}, source={new_user.source}")

    # 创建用户组关联数据：表 UserGroupRelation
    _ensure_chat_user_group(new_user.id, group_id or "common_user")
    return new_user


class ChatMessagesSerializers(serializers.Serializer):
    role = serializers.CharField(required=True, label=_("Role"))
    content = serializers.CharField(required=True, label=_("Content"))


class GeneratePromptSerializers(serializers.Serializer):
    prompt = serializers.CharField(required=True, label=_("Prompt template"))
    messages = serializers.ListSerializer(child=ChatMessagesSerializers(), required=True, label=_("Chat context"))

    def is_valid(self, *, raise_exception=False):
        super().is_valid(raise_exception=True)
        messages = self.data.get("messages")  # 第一次使用 self.data，后面直接用缓存 self._data

        if len(messages) > 30:
            raise AppApiException(400, _("Too many messages"))

        for index in range(len(messages)):
            role = messages[index].get('role')
            if role == 'ai' and index % 2 != 1:
                raise AppApiException(400, _("Authentication failed. Please verify that the parameters are correct."))
            if role == 'user' and index % 2 != 0:
                raise AppApiException(400, _("Authentication failed. Please verify that the parameters are correct."))
            if role not in ['user', 'ai']:
                raise AppApiException(400, _("Authentication failed. Please verify that the parameters are correct."))


class ChatMessageSerializers(serializers.Serializer):
    message = serializers.CharField(required=True, label=_("User Questions"))
    stream = serializers.BooleanField(required=False, default=False,
                                      label=_("Is the answer in streaming mode"))
    re_chat = serializers.BooleanField(required=False, default=False, label=_("Do you want to reply again"))
    chat_record_id = serializers.UUIDField(required=False, allow_null=True,
                                           label=_("Conversation record id"))

    node_id = serializers.CharField(required=False, allow_null=True, allow_blank=True,
                                    label=_("Node id"))

    runtime_node_id = serializers.CharField(required=False, allow_null=True, allow_blank=True,
                                            label=_("Runtime node id"))

    node_data = serializers.DictField(required=False, allow_null=True,
                                      label=_("Node parameters"))

    form_data = serializers.DictField(required=False, label=_("Global variables"))
    image_list = serializers.ListField(required=False, label=_("picture"))
    document_list = serializers.ListField(required=False, label=_("document"))
    audio_list = serializers.ListField(required=False, label=_("Audio"))
    other_list = serializers.ListField(required=False, label=_("Other"))
    child_node = serializers.DictField(required=False, allow_null=True,
                                       label=_("Child Nodes"))


def get_post_handler(chat_info: ChatInfo):
    class PostHandler(PostResponseHandler):

        def handler(self,
                    chat_id,
                    chat_record_id,
                    paragraph_list: List[Paragraph],
                    problem_text: str,
                    answer_text,
                    manage: PipelineManage,
                    step: BaseChatStep,
                    padding_problem_text: str = None,
                    **kwargs):
            answer_list = [[Answer(answer_text, 'ai-chat-node', 'ai-chat-node', 'ai-chat-node', {}, 'ai-chat-node',
                                   kwargs.get('reasoning_content', '')).to_dict()]]
            chat_record = ChatRecord(id=chat_record_id,
                                     chat_id=chat_id,
                                     problem_text=problem_text,
                                     answer_text=answer_text,
                                     details=manage.get_details(),
                                     message_tokens=manage.context['message_tokens'],
                                     answer_tokens=manage.context['answer_tokens'],
                                     answer_text_list=answer_list,
                                     run_time=manage.context['run_time'],
                                     index=len(chat_info.chat_record_list) + 1,
                                     ip_address=chat_info.ip_address,
                                     source=chat_info.source
                                     )
            chat_info.append_chat_record(chat_record)
            # 重新设置缓存
            chat_info.set_cache()

    return PostHandler()


class DebugChatSerializers(serializers.Serializer):
    chat_id = serializers.UUIDField(required=True, label=_("Conversation ID"))

    def chat(self, instance: dict, base_to_response: BaseToResponse = SystemToResponse(), *, request,
             scope="WORKSPACE"):
        self.is_valid(raise_exception=True)
        chat_id = self.data.get('chat_id')  # 第一次使用 self.data，后面直接用缓存 self._data
        chat_info: ChatInfo = ChatInfo.get_cache(chat_id)
        if (chat_info is None or not chat_info.debug
                or chat_info.chat_user_type != ChatUserType.PLATFORM_USER.value
                or str(chat_info.chat_user_id) != str(request.user.id)):
            raise ChatException(500, _("Conversation does not exist"))
        application = QuerySet(Application).filter(id=chat_info.application_id).first()
        if application is None:
            raise ChatException(500, _("Application does not exist"))
        is_permission = get_is_permissions(
            request=request, workspace_id=application.workspace_id, application_id=str(application.id)
        )
        if scope == "SYSTEM":
            authorized = is_permission(PermissionConstants.RESOURCE_APPLICATION_EDIT, RoleConstants.ADMIN)
        else:
            authorized = is_permission(
                PermissionConstants.APPLICATION_READ.get_workspace_application_permission(),
                PermissionConstants.APPLICATION_READ.get_workspace_permission_workspace_manage_role(),
                ViewPermission([RoleConstants.USER.get_workspace_role()],
                               [PermissionConstants.APPLICATION.get_workspace_application_permission()],
                               CompareConstants.AND),
                RoleConstants.WORKSPACE_MANAGE.get_workspace_role(),
            )
        if not authorized:
            raise AppUnauthorizedFailed(403, _("No permission to access"))
        chat_info.application = application
        return ChatSerializers(data={
            'chat_id': chat_id, "chat_user_id": str(request.user.id),
            "chat_user_type": ChatUserType.PLATFORM_USER.value,
            "application_id": chat_info.application.id, "debug": True
        }).chat(instance, base_to_response)


SYSTEM_ROLE = get_file_content(os.path.join(PROJECT_DIR, "apps", "chat", 'template', 'generate_prompt_system'))


class PromptGenerateSerializer(serializers.Serializer):
    workspace_id = serializers.CharField(required=False, label=_('Workspace ID'))
    model_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("Model"))
    application_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("Application"))

    def is_valid(self, *, raise_exception=False):
        super().is_valid(raise_exception=True)
        workspace_id = self.data.get('workspace_id')  # 第一次使用 self.data，后面直接用缓存 self._data
        query_set = QuerySet(Application).filter(id=self._data.get('application_id'))
        if workspace_id:
            query_set = query_set.filter(workspace_id=workspace_id)
        application = query_set.first()
        if application is None:
            raise AppApiException(500, _('Application id does not exist'))
        return application

    def generate_prompt(self, instance: dict):
        application = self.is_valid(raise_exception=True)  # 第一次使用 self.data，后面直接用缓存 self._data
        GeneratePromptSerializers(data=instance).is_valid(raise_exception=True)
        workspace_id = self._data.get('workspace_id')
        model_id = self._data.get('model_id')
        prompt = instance.get('prompt')
        messages = instance.get('messages')

        message = messages[-1]['content']
        q = prompt.replace("{userInput}", message)

        messages[-1]['content'] = q
        SUPPORTED_MODEL_TYPES = ["LLM", "IMAGE", "MULTI"]
        model = get_model_by_id(model_id, workspace_id)
        if model.model_type not in SUPPORTED_MODEL_TYPES:
            raise Exception(_("Model does not exist or is not an LLM model"))

        def process():
            model = get_model_instance_by_model_workspace_id(model_id=model_id, workspace_id=workspace_id,
                                                             **application.model_params_setting)
            try:
                for r in model.stream([SystemMessage(content=SYSTEM_ROLE),
                                       *[HumanMessage(content=m.get('content')) if m.get(
                                           'role') == 'user' else AIMessage(
                                           content=m.get('content')) for m in messages]]):
                    yield 'data: ' + json.dumps({'content': r.content}) + '\n\n'
            except Exception as e:
                yield 'data: ' + json.dumps({'error': str(e)}) + '\n\n'

        return to_stream_response_simple(process())


class OpenAIMessage(serializers.Serializer):
    content = serializers.CharField(required=True, label=_('content'))
    role = serializers.CharField(required=True, label=_('Role'))


class OpenAIInstanceSerializer(serializers.Serializer):
    messages = serializers.ListField(child=OpenAIMessage())
    chat_id = serializers.UUIDField(required=False, label=_("Conversation ID"))
    re_chat = serializers.BooleanField(required=False, label=_("Regenerate"))
    stream = serializers.BooleanField(required=False, label=_("Streaming Output"))


class OpenAIChatSerializer(serializers.Serializer):
    application_id = serializers.UUIDField(required=True, label=_("Application ID"))
    chat_user_id = serializers.CharField(required=True, label=_("Client id"))
    chat_user_type = serializers.CharField(required=True, label=_("Client Type"))
    ip_address = serializers.CharField(required=False, label=_("IP Address"))
    source = serializers.JSONField(required=False, label=_("Source"))

    @staticmethod
    def get_message(instance):
        return instance.get('messages')[-1].get('content')

    @staticmethod
    def generate_chat(chat_id, application_id, message, chat_user_id, chat_user_type, ip_address, source):
        if chat_id is None:
            chat_id = str(uuid.uuid1())
            chat_info = ChatInfo(chat_id, chat_user_id, chat_user_type, ip_address, source, [], [],
                                 application_id)
            chat_info.set_cache()
        else:
            chat_info = ChatInfo.get_cache(chat_id)
            if chat_info is None:
                open_chat = ChatSerializers(data={
                    'chat_id': chat_id,
                    'chat_user_id': chat_user_id,
                    'chat_user_type': chat_user_type,
                    'application_id': application_id,
                    'ip_address': ip_address,
                    'source': source,
                })
                open_chat.is_valid(raise_exception=True)
                chat_info = open_chat.re_open_chat(chat_id)
                chat_info.set_cache()
        return chat_id

    def chat(self, instance: Dict, with_valid=True):
        if with_valid:
            super().is_valid(raise_exception=True)
            OpenAIInstanceSerializer(data=instance).is_valid(raise_exception=True)
        chat_id = instance.get('chat_id')
        message = self.get_message(instance)
        re_chat = instance.get('re_chat', False)
        stream = instance.get('stream', False)
        application_id = self.data.get('application_id')  # 第一次使用 self.data，后面直接用缓存 self._data
        chat_user_id = self._data.get('chat_user_id')
        chat_user_type = self._data.get('chat_user_type')
        ip_address = self._data.get('ip_address')
        source = self._data.get('source')
        chat_id = self.generate_chat(chat_id, application_id, message, chat_user_id, chat_user_type, ip_address, source)
        return ChatSerializers(
            data={
                'chat_id': chat_id,
                'chat_user_id': chat_user_id,
                'chat_user_type': chat_user_type,
                'application_id': application_id,
                'ip_address': ip_address,
                'source': source,
            }
        ).chat({'message': message,
                're_chat': re_chat,
                'stream': stream,
                'form_data': instance.get('form_data', {}),
                'image_list': instance.get('image_list', []),
                'document_list': instance.get('document_list', []),
                'audio_list': instance.get('audio_list', []),
                'other_list': instance.get('other_list', [])},
               base_to_response=OpenaiToResponse())


class ChatSerializers(serializers.Serializer):
    chat_id = serializers.UUIDField(required=True, label=_("Conversation ID"))
    chat_user_id = serializers.CharField(required=True, label=_("Client id"))
    chat_user_type = serializers.CharField(required=True, label=_("Client Type"))
    application_id = serializers.UUIDField(required=True, allow_null=True,
                                           label=_("Application ID"))
    debug = serializers.BooleanField(required=False, label=_("Debug"))
    ip_address = serializers.CharField(required=False, label=_("IP Address"), allow_null=True, allow_blank=True)
    source = serializers.JSONField(required=False, label=_("Source"))

    def is_valid_application_workflow(self, *, raise_exception=False):
        self.is_valid_intraday_access_num()

    def is_valid_chat_id(self, chat_info: ChatInfo):
        if self._data.get('application_id') is not None and self._data.get('application_id') != str(
                chat_info.application_id):
            raise ChatException(500, _("Conversation does not exist"))
        if self._data.get('chat_user_id') is not None and self._data.get('chat_user_id') != str(
                chat_info.chat_user_id):
            raise ChatException(500, _("Conversation does not exist"))

    def is_valid_intraday_access_num(self):
        if not self._data.get('debug') and [ChatUserType.ANONYMOUS_USER.value,
                                           ChatUserType.CHAT_USER.value].__contains__(
            self._data.get('chat_user_type')):
            access_client = QuerySet(ApplicationChatUserStats).filter(chat_user_id=self._data.get('chat_user_id'),
                                                                      application_id=self._data.get(
                                                                          'application_id')).first()
            if access_client is None:
                access_client = ApplicationChatUserStats(chat_user_id=self._data.get('chat_user_id'),
                                                         chat_user_type=self._data.get('chat_user_type'),
                                                         application_id=self._data.get('application_id'),
                                                         access_num=0,
                                                         intraday_access_num=0)
                access_client.save()

            application_access_token = QuerySet(ApplicationAccessToken).filter(
                application_id=self._data.get('application_id')).first()
            if application_access_token.access_num <= access_client.intraday_access_num:
                raise AppChatNumOutOfBoundsFailed(1002, _("The number of visits exceeds today's visits"))

    def is_valid_application_simple(self, *, chat_info: ChatInfo, raise_exception=False):
        self.is_valid_intraday_access_num()
        model_id = chat_info.application.model_id
        if model_id is None:
            return chat_info
        model = QuerySet(Model).filter(id=model_id).first()
        if model is None:
            return chat_info
        if model.status == Status.ERROR:
            raise ChatException(500, _("The current model is not available"))
        if model.status == Status.DOWNLOAD:
            raise ChatException(500, _("The model is downloading, please try again later"))
        return chat_info

    def chat_simple(self, chat_info: ChatInfo, instance, base_to_response):
        message = instance.get('message')
        re_chat = instance.get('re_chat', False)
        stream = instance.get('stream', False)
        chat_user_id = self._data.get("chat_user_id")
        chat_user_type = self._data.get('chat_user_type')
        ip_address = self._data.get('ip_address')
        source = self._data.get('source')
        form_data = instance.get("form_data")
        chat_record_id = instance.get('chat_record_id')
        pipeline_manage_builder = PipelineManage.builder()
        # 如果开启了问题优化,则添加上问题优化步骤
        if chat_info.application.problem_optimization:
            pipeline_manage_builder.append_step(BaseResetProblemStep)
        # 构建流水线管理器
        pipeline_message = (pipeline_manage_builder.append_step(BaseSearchDatasetStep)
                            .append_step(BaseGenerateHumanMessageStep)
                            .append_step(BaseChatStep)
                            .add_base_to_response(base_to_response)
                            .add_debug(self._data.get('debug', False))
                            .build())
        exclude_paragraph_id_list = []
        # 相同问题是否需要排除已经查询到的段落
        if re_chat:
            paragraph_id_list = flat_map(
                [[paragraph.get('id') for paragraph in chat_record.details['search_step']['paragraph_list']] for
                 chat_record in chat_info.chat_record_list if
                 chat_record.problem_text == message and 'search_step' in chat_record.details and 'paragraph_list' in
                 chat_record.details['search_step']])
            exclude_paragraph_id_list = list(set(paragraph_id_list))
        # 构建运行参数
        params = chat_info.to_pipeline_manage_params(message, get_post_handler(chat_info), exclude_paragraph_id_list,
                                                     chat_user_id, chat_user_type, ip_address, source, stream,
                                                     form_data)
        if chat_record_id:
            params['chat_record_id'] = chat_record_id
        chat_info.set_chat(message)
        # 运行流水线作业
        pipeline_message.run(params)
        return pipeline_message.context['chat_result']

    @staticmethod
    def get_chat_record(chat_info, chat_record_id):
        if chat_info is not None:
            chat_record_list = [chat_record for chat_record in chat_info.chat_record_list if
                                str(chat_record.id) == str(chat_record_id)]
            if chat_record_list is not None and len(chat_record_list):
                return chat_record_list[-1]
            chat_record = QuerySet(ChatRecord).filter(id=chat_record_id, chat_id=chat_info.chat_id).first()
            if chat_record is None:
                if not is_valid_uuid(chat_record_id):
                    raise ChatException(500, _("Conversation record does not exist"))
        chat_record = QuerySet(ChatRecord).filter(id=chat_record_id).first()
        return chat_record

    def chat_work_flow(self, chat_info: ChatInfo, instance: dict, base_to_response):
        message = instance.get('message')
        re_chat = instance.get('re_chat', False)
        stream = instance.get('stream', False)
        chat_user_id = self._data.get("chat_user_id")
        chat_user_type = self._data.get('chat_user_type')
        ip_address = self._data.get('ip_address')
        source = self._data.get('source')
        form_data = instance.get('form_data')
        image_list = instance.get('image_list')
        video_list = instance.get('video_list')
        document_list = instance.get('document_list')
        audio_list = instance.get('audio_list')
        other_list = instance.get('other_list')
        workspace_id = chat_info.application.workspace_id
        chat_record_id = instance.get('chat_record_id')
        # sub_diag_id 通过 form_data 传递进来，用于区分同一会话下的子对话
        sub_diag_id = (form_data or {}).get('sub_diag_id')
        sub_scene = (form_data or {}).get('sub_scene')
        # sub_diag_id 为 UUID 类型字段，非法值置空，避免入库/查询报错
        if sub_diag_id and not is_valid_uuid(str(sub_diag_id)):
            sub_diag_id = None
        debug = self._data.get('debug', False)
        chat_record = None
        history_chat_record = chat_info.chat_record_list
        if chat_record_id is not None:
            chat_record = self.get_chat_record(chat_info, chat_record_id)
            if chat_record:
                history_chat_record = [r for r in chat_info.chat_record_list if str(r.id) != chat_record_id]
        work_flow = chat_info.application.work_flow
        work_flow_manage = WorkflowManage(Workflow.new_instance(work_flow),
                                          {
                                              'history_chat_record': history_chat_record, 'question': message,
                                              'chat_id': chat_info.chat_id, 'chat_record_id': str(uuid.uuid7()) if chat_record_id is None else str(chat_record_id),
                                              'sub_diag_id': sub_diag_id,
                                              'sub_scene': sub_scene,
                                              'stream': stream,
                                              're_chat': re_chat,
                                              'chat_user_id': chat_user_id,
                                              'chat_user_type': chat_user_type,
                                              'ip_address': ip_address,
                                              'source': source,
                                              'workspace_id': workspace_id,
                                              'debug': debug,
                                              'chat_user': {
                                                  "userid": str(uuid_to_long(chat_user_id)) if is_valid_uuid(chat_user_id) else str(chat_user_id),
                                                  "username": chat_info.get_chat_user().get("username"),
                                                  "email": chat_info.get_chat_user().get("email"),
                                                  "phone": chat_info.get_chat_user().get("phone"),
                                                  "source": chat_info.get_chat_user().get("source"),
                                              } if chat_user_type == ChatUserType.CHAT_USER.value else chat_info.get_chat_user(),
                                              'chat_user_group': chat_info.get_chat_user_group(),
                                              'application_id': str(chat_info.application_id),
                                          },
                                          WorkFlowPostHandler(chat_info),
                                          base_to_response, form_data, image_list, document_list, audio_list,
                                          video_list,
                                          other_list,
                                          instance.get('runtime_node_id'),
                                          instance.get('node_data'), chat_record, instance.get('child_node')
                                      )
        chat_info.set_chat(message)
        r = work_flow_manage.run()
        return r

    def is_valid_chat_user(self):
        chat_user_id = self._data.get('chat_user_id')
        application_id = self._data.get('application_id')
        chat_user_type = self._data.get('chat_user_type')
        is_auth_chat_user = DatabaseModelManage.get_model("is_auth_chat_user")
        application_access_token = QuerySet(ApplicationAccessToken).filter(application_id=application_id).first()
        if application_access_token and application_access_token.authentication and application_access_token.authentication_value.get(
                'type') == 'login':
            if chat_user_type == ChatUserType.ANONYMOUS_USER.value:
                raise ChatException(500, _("The chat user is not authorized."))
            if chat_user_type == ChatUserType.CHAT_USER.value and is_auth_chat_user:
                is_auth = is_auth_chat_user(chat_user_id, application_id)
                if not is_auth:
                    raise ChatException(500, _("The chat user is not authorized."))

    def chat(self, instance: dict, base_to_response: BaseToResponse = SystemToResponse(),
             check_chat_record: bool = True, check_file_access: bool = True):
        super().is_valid(raise_exception=True)
        ChatMessageSerializers(data=instance).is_valid(raise_exception=True)
        chat_info = self.get_chat_info()  # 第一次使用 self.data，后面直接用缓存 self._data

        # 如果会话用户类型为 CHAT_USER，且当前请求用户类型为 APPLICATION_API_KEY，则使用会话
        if (chat_info.chat_user_type == ChatUserType.CHAT_USER.value
                and self._data.get("chat_user_type") == ChatUserType.APPLICATION_API_KEY.value):
            source = self._data.get("source") or {}
            source["api_key_id"] = self._data.get("chat_user_id")
            self._data["source"] = source
            self._data["chat_user_id"] = chat_info.chat_user_id
            self._data["chat_user_type"] = chat_info.chat_user_type

        chat_info.get_application()
        chat_info.get_chat_user(asker=(instance.get('form_data') or {}).get('asker'))
        if check_chat_record and instance.get('chat_record_id'):
            if self.data.get('debug'):
                # 调试记录只保存在当前会话缓存中，不会写入数据库。
                chat_record_exists = any(
                    str(record.id) == str(instance.get('chat_record_id')) and
                    str(record.chat_id) == str(self.data.get('chat_id'))
                    for record in chat_info.chat_record_list
                )
            else:
                chat_record_exists = QuerySet(ChatRecord).filter(id=instance.get('chat_record_id'),
                                                                 chat_id=self.data.get('chat_id')).exists()
            if not chat_record_exists:
                raise ChatException(500, _("Conversation does not exist"))
        self.is_valid_chat_id(chat_info)
        if not self._data.get('debug'):
            self.is_valid_chat_user()
        if check_file_access:
            validate_chat_file_references(instance, self.data.get('chat_user_id'), chat_info.application_id,
                                          chat_info.chat_id)
        if chat_info.application.type == ApplicationTypeChoices.SIMPLE:
            self.is_valid_application_simple(raise_exception=True, chat_info=chat_info)
            return self.chat_simple(chat_info, instance, base_to_response)
        else:
            self.is_valid_application_workflow(raise_exception=True)
            return self.chat_work_flow(chat_info, instance, base_to_response)

    def get_chat_info(self):
        self.is_valid(raise_exception=True)
        chat_id = self.data.get('chat_id')  # 第一次使用 self.data，后面直接用缓存 self._data
        chat_info: ChatInfo = ChatInfo.get_cache(chat_id)
        if chat_info is None:
            chat_info: ChatInfo = self.re_open_chat(chat_id)
            chat_info.set_cache()
        return chat_info

    def re_open_chat(self, chat_id: str):
        chat = QuerySet(Chat).filter(id=chat_id).first()
        if chat is None:
            raise ChatException(500, _("Conversation does not exist"))
        application = QuerySet(Application).filter(id=chat.application_id).first()
        if application is None:
            raise ChatException(500, _("Application does not exist"))
        application_version = QuerySet(ApplicationVersion).filter(application_id=application.id).order_by(
            '-create_time')[0:1].first()
        if application_version is None:
            raise ChatException(500, _("The application has not been published. Please use it after publishing."))
        if application.type == ApplicationTypeChoices.SIMPLE:
            return self.re_open_chat_simple(chat_id, application, chat)
        else:
            return self.re_open_chat_work_flow(chat_id, application, chat)

    def re_open_chat_simple(self, chat_id, application: Application, chat: Chat):
        if self._data.get('debug'):
            # 数据集id列表
            knowledge_id_list = [str(row.target_id) for row in
                                 QuerySet(ResourceMapping).filter(source_id=str(application.id),
                                                                  source_type='APPLICATION',
                                                                  target_type='KNOWLEDGE')]
        else:
            application_version = QuerySet(ApplicationVersion).filter(application_id=application.id).order_by(
                '-create_time')[0:1].first()
            knowledge_id_list = application_version.knowledge_ids

        # 需要排除的文档
        exclude_document_id_list = [str(document.id) for document in
                                    QuerySet(Document).filter(
                                        knowledge_id__in=knowledge_id_list,
                                        is_active=False)]
        chat_info = ChatInfo(chat_id, chat.chat_user_id, str(chat.chat_user_type),
                             self._data.get('ip_address'),
                             self._data.get('source'), knowledge_id_list,
                             exclude_document_id_list, application.id)
        chat_record_list = list(QuerySet(ChatRecord).filter(chat_id=chat_id).order_by('-create_time')[0:5])
        chat_record_list.sort(key=lambda r: r.create_time)
        for chat_record in chat_record_list:
            chat_info.chat_record_list.append(chat_record)
        return chat_info

    def re_open_chat_work_flow(self, chat_id, application: Application, chat: Chat):
        chat_info = ChatInfo(chat_id, chat.chat_user_id, str(chat.chat_user_type),
                             self._data.get('ip_address'),
                             self._data.get('source'), [], [],
                             application.id)
        chat_record_list = list(QuerySet(ChatRecord).filter(chat_id=chat_id).order_by('-create_time')[0:5])
        chat_record_list.sort(key=lambda r: r.create_time)
        for chat_record in chat_record_list:
            chat_info.chat_record_list.append(chat_record)
        return chat_info


class OpenChatSerializers(serializers.Serializer):
    workspace_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, label=_("Workspace ID"))
    application_id = serializers.UUIDField(required=True)
    chat_user_id = serializers.CharField(required=True, label=_("Client id"))
    chat_user_type = serializers.CharField(required=True, label=_("Client Type"))
    username = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("Username"))
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True, label=_("Email"))
    phone = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("Phone"))
    group_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("Group Id"))
    debug = serializers.BooleanField(required=True, label=_("Debug"))
    ip_address = serializers.CharField(required=False, label=_("IP Address"))
    source = serializers.JSONField(required=False, label=_("Source"))

    def is_valid(self, *, raise_exception=False):
        super().is_valid(raise_exception=True)
        workspace_id = self.data.get('workspace_id')  # 第一次使用 self.data，后面直接用缓存 self._data
        application_id = self._data.get('application_id')
        query_set = QuerySet(Application).filter(id=application_id)
        if workspace_id:
            query_set = query_set.filter(workspace_id=workspace_id)
        if not query_set.exists():
            raise AppApiException(500, gettext('Application does not exist'))

    def open(self):
        self.is_valid(raise_exception=True)  # 第一次使用 self.data，后面直接用缓存 self._data
        application_id = self._data.get('application_id')
        application = QuerySet(Application).get(id=application_id)
        debug = self._data.get("debug")
        if not debug:
            application_version = QuerySet(ApplicationVersion).filter(application_id=application_id).order_by(
                '-create_time')[0:1].first()
            if application_version is None:
                raise AppApiException(500,
                                      _("The application has not been published. Please use it after publishing."))

        # 确保对话用户存在
        chat_user_id = self._data.get("chat_user_id")
        chat_user_type = self._data.get("chat_user_type")
        if chat_user_type == ChatUserType.CHAT_USER.value:
            username = self._data.get("username")
            email = self._data.get("email")
            phone = self._data.get("phone")
            group_id = self._data.get("group_id")
            ensure_chat_user_exists(chat_user_id, username, email, phone, group_id)

        if application.type == ApplicationTypeChoices.SIMPLE:
            return self.open_simple(application, chat_user_id, chat_user_type)
        else:
            return self.open_work_flow(application, chat_user_id, chat_user_type)

    def open_work_flow(self, application, chat_user_id=None, chat_user_type=None):
        self.is_valid(raise_exception=True)
        application_id = self._data.get('application_id')
        chat_user_id = chat_user_id or self._data.get("chat_user_id")
        chat_user_type = chat_user_type or self._data.get("chat_user_type", ChatUserType.CHAT_USER.value)
        ip_address = self._data.get("ip_address")
        source = self._data.get("source")
        debug = self._data.get("debug")
        chat_id = str(uuid.uuid7())
        ChatInfo(chat_id, chat_user_id, chat_user_type, ip_address, source, [],
                 [],
                 application_id, debug).set_cache()
        return chat_id

    def open_simple(self, application, chat_user_id=None, chat_user_type=None):
        application_id = self._data.get('application_id')
        chat_user_id = chat_user_id or self._data.get("chat_user_id")
        chat_user_type = chat_user_type or self._data.get("chat_user_type", ChatUserType.CHAT_USER.value)
        ip_address = self._data.get("ip_address")
        source = self._data.get("source")
        debug = self._data.get("debug")
        if debug:
            knowledge_id_list = [str(row.target_id) for row in
                                 QuerySet(ResourceMapping).filter(source_id=str(application_id),
                                                                  source_type='APPLICATION',
                                                                  target_type='KNOWLEDGE')]
        else:
            application_version = QuerySet(ApplicationVersion).filter(application_id=application_id).order_by(
                '-create_time')[0:1].first()
            knowledge_id_list = application_version.knowledge_ids

        chat_id = str(uuid.uuid7())
        ChatInfo(chat_id, chat_user_id, chat_user_type, ip_address, source, knowledge_id_list,
                 [str(document.id) for document in
                  QuerySet(Document).filter(
                      knowledge_id__in=knowledge_id_list,
                      is_active=False)],
                 application_id,
                 debug=debug).set_cache()
        return chat_id


class TextToSpeechSerializers(serializers.Serializer):
    application_id = serializers.UUIDField(required=True, label=_("Application ID"))

    def text_to_speech(self, instance):
        self.is_valid(raise_exception=True)
        application_id = self.data.get('application_id')  # 第一次使用 self.data，后面直接用缓存 self._data
        application = QuerySet(Application).filter(id=application_id).first()
        if application is None:
            raise AppApiException(500, _('Application id does not exist'))
        return ApplicationOperateSerializer(
            data={'application_id': application_id,
                  'user_id': application.user_id}).text_to_speech(instance, False)


class SpeechToTextSerializers(serializers.Serializer):
    application_id = serializers.UUIDField(required=True, label=_("Application ID"))

    def speech_to_text(self, instance):
        self.is_valid(raise_exception=True)
        application_id = self.data.get('application_id')  # 第一次使用 self.data，后面直接用缓存 self._data
        application = QuerySet(Application).filter(id=application_id).first()
        if application is None:
            raise AppApiException(500, _('Application id does not exist'))
        return ApplicationOperateSerializer(
            data={'application_id': application_id,
                  'user_id': application.user_id}).speech_to_text(instance, False)
