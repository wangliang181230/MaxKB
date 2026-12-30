# coding=utf-8
"""
@project: maxkb
@Author：虎
@file： base_question_node.py
@date：2024/6/4 14:30
@desc:
"""

import base64
import json
import re
import time
from functools import reduce
from imghdr import what
from typing import Dict, List

from common.exception.app_exception import AppApiException
from common.utils.rsa_util import rsa_long_decrypt
from common.utils.shared_resource_auth import filter_authorized_ids, get_runtime_user_id
from common.utils.tool_code import ToolExecutor
from django.db import connection
from django.db.models import QuerySet
from django.utils.translation import gettext as _
from knowledge.models import File
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from models_provider.models import Model
from models_provider.tools import get_model_credential, get_model_instance_by_model_workspace_id, get_provider
from tools.models import Tool, ToolType

from application.flow.common import WorkflowMode
from application.flow.i_step_node import INode, NodeResult
from application.flow.step_node.ai_chat_step_node.i_chat_node import IChatNode
from application.flow.tools import Reasoning, get_tools, mcp_response_generator, get_message_io_tokens, expand_tool_calls_messages, model_supports_tool_call, build_response_format
from application.models import Application, ApplicationAccessToken, ApplicationApiKey


def _write_context(
    node_variable: Dict,
    workflow_variable: Dict,
    node: INode,
    workflow,
    answer: str,
    reasoning_content: str,
    io_tokens: tuple = None,
    tool_args_tokens: Dict = None,
):
    # io_tokens 已是本节点所有大模型调用（含多轮工具参数生成）真实 usage 的累加值，直接写入，不再叠加。
    message_tokens, answer_tokens = io_tokens or (0, 0)
    node.context["message_tokens"] = message_tokens
    node.context["answer_tokens"] = answer_tokens
    tool_args_tokens = tool_args_tokens or {"in": 0, "out": 0}
    # tool_args_tokens 仅用于前端执行详情展示；节点总量已通过累加各轮 AIMessage usage 包含这些调用，不再叠加。
    if (tool_args_tokens.get("in", 0) or 0) or (tool_args_tokens.get("out", 0) or 0):
        node.context["tool_args_tokens"] = tool_args_tokens
    node.context["answer"] = answer
    node.context["question"] = node_variable["question"]
    node.context["run_time"] = time.time() - node.context["start_time"]
    node.context["reasoning_content"] = reasoning_content
    if workflow.is_result(node, NodeResult(node_variable, workflow_variable)):
        node.answer_text = answer


def write_context_stream(node_variable: Dict, workflow_variable: Dict, node: INode, workflow):
    """
    写入上下文数据 (流式)
    @param node_variable:      节点数据
    @param workflow_variable:  全局数据
    @param node:               节点
    @param workflow:           工作流管理器
    """
    response = node_variable.get("result")
    answer_chunks = []
    reasoning_content_chunks = []
    model_setting = node.context.get(
        "model_setting",
        {"reasoning_content_enable": False, "reasoning_content_end": "</think>", "reasoning_content_start": "<think>"},
    )
    reasoning = Reasoning(
        model_setting.get("reasoning_content_start", "<think>"), model_setting.get("reasoning_content_end", "</think>")
    )
    response_reasoning_content = False
    # 仅用于前端展示的每批工具参数 token（从 ToolMessage 透传累计，不参与节点总量计算）
    tool_args_tokens = {"in": 0, "out": 0}
    # 节点总量：累加流中每一个 AIMessage 的真实 usage。多轮工具调用时，每次模型调用（含生成工具
    # 参数那一轮）都会在响应流末尾带一个 usage 尾块，逐个累加即为全部调用之和；不依赖
    # ToolMessage 透传，因此 mcp_output_enable 开关、tool_id 匹配失败等都不会造成丢失。
    total_in = 0
    total_out = 0
    # 结构化输出时，展示层的回答包一层 markdown json 代码块，前端按代码块渲染；
    # 节点上下文与聊天记录里的 answer 仍是原始 JSON，下游引用、二次解析不受影响
    is_json_markdown = node.context.get("response_format_type") in ("json_object", "json_schema")
    # 首个回答分片到达时才补开围栏，避免思考阶段先渲染出一个空代码块
    markdown_opened = False

    for chunk in response:
        if workflow.is_the_task_interrupted():
            break
        if isinstance(chunk, AIMessage):
            chunk_in, chunk_out = get_message_io_tokens(chunk)
            total_in += chunk_in
            total_out += chunk_out
        elif isinstance(chunk, ToolMessage) and chunk.additional_kwargs.get("tool_args_tokens"):
            # 仅累计到 tool_args_tokens 供前端展示，节点总量已在上面按 AIMessage 累加
            batch_tokens = chunk.additional_kwargs["tool_args_tokens"]
            tool_args_tokens["in"] += batch_tokens.get("in", 0) or 0
            tool_args_tokens["out"] += batch_tokens.get("out", 0) or 0
        reasoning_chunk = reasoning.get_reasoning_content(chunk)
        content_chunk = reasoning_chunk.get("content")
        if "reasoning_content" in chunk.additional_kwargs:
            response_reasoning_content = True
            reasoning_content_chunk = chunk.additional_kwargs.get("reasoning_content", "")
        else:
            reasoning_content_chunk = reasoning_chunk.get("reasoning_content")
        if is_json_markdown and not markdown_opened and content_chunk:
            markdown_opened = True
            yield {"content": "```json\n", "reasoning_content": ""}
        answer_chunks.append(content_chunk)
        if reasoning_content_chunk is None:
            reasoning_content_chunk = ""
        reasoning_content_chunks.append(reasoning_content_chunk)
        yield {
            "content": content_chunk,
            "reasoning_content": reasoning_content_chunk
            if model_setting.get("reasoning_content_enable", False)
            else "",
        }

    reasoning_chunk = reasoning.get_end_reasoning_content()
    end_content = reasoning_chunk.get("content")
    answer_chunks.append(end_content)
    reasoning_content_chunk = ""
    if not response_reasoning_content:
        reasoning_content_chunk = reasoning_chunk.get("reasoning_content")
    # 整段正文集中在收尾块（累计长度不足思考开始标签，循环内 content_chunk 一直为空）时，
    # 循环里没机会开围栏，这里补开，否则只有闭合围栏会渲染错乱
    if is_json_markdown and not markdown_opened and end_content:
        markdown_opened = True
        yield {"content": "```json\n", "reasoning_content": ""}
    yield {
        "content": end_content,
        "reasoning_content": reasoning_content_chunk if model_setting.get("reasoning_content_enable", False) else "",
    }
    if markdown_opened:
        yield {"content": "\n```", "reasoning_content": ""}
    answer = "".join(answer_chunks)
    reasoning_content = "".join(reasoning_content_chunks)
    _write_context(
        node_variable, workflow_variable, node, workflow, answer, reasoning_content, (total_in, total_out), tool_args_tokens
    )


def write_context(node_variable: Dict, workflow_variable: Dict, node: INode, workflow):
    """
    写入上下文数据
    @param node_variable:      节点数据
    @param workflow_variable:  全局数据
    @param node:               节点实例对象
    @param workflow:           工作流管理器
    """
    response = node_variable.get("result")
    model_setting = node.context.get(
        "model_setting",
        {"reasoning_content_enable": False, "reasoning_content_end": "</think>", "reasoning_content_start": "<think>"},
    )
    reasoning = Reasoning(model_setting.get("reasoning_content_start"), model_setting.get("reasoning_content_end"))
    reasoning_result = reasoning.get_reasoning_content(response)
    reasoning_result_end = reasoning.get_end_reasoning_content()
    content = reasoning_result.get("content") + reasoning_result_end.get("content")
    meta = {**response.response_metadata, **response.additional_kwargs}
    if "reasoning_content" in meta:
        reasoning_content = meta.get("reasoning_content", "") or ""
    else:
        reasoning_content = (reasoning_result.get("reasoning_content") or "") + (
            reasoning_result_end.get("reasoning_content") or ""
        )
    # 非流式单次调用，直接读取响应对象的真实 usage
    _write_context(
        node_variable, workflow_variable, node, workflow, content, reasoning_content, get_message_io_tokens(response)
    )


CHAT_FILE_LIST_FIELDS = ("image_list", "document_list", "audio_list", "video_list", "other_list")


def get_default_model_params_setting(model_id):
    model = QuerySet(Model).filter(id=model_id).first()
    if model is None:
        raise Exception(f"{_('Model does not exist')}，model_id = {model_id}")
    credential = get_model_credential(model.provider, model.model_type, model.model_name)
    model_params_setting = credential.get_model_params_setting_form(model.model_name).get_default_form_data()
    return model_params_setting


def get_node_message(chat_record, runtime_node_id):
    node_details = chat_record.get_node_details_runtime_node_id(runtime_node_id)
    if node_details is None:
        return []
    return [HumanMessage(node_details.get("question")), AIMessage(node_details.get("answer"))]


def get_workflow_message(chat_record):
    return [chat_record.get_human_message(), chat_record.get_ai_message()]


def get_message(chat_record, dialogue_type, runtime_node_id):
    return (
        get_node_message(chat_record, runtime_node_id) if dialogue_type == "NODE" else get_workflow_message(chat_record)
    )


def build_history_message_item(message):
    """构造执行详情历史记录展示项。

    除 content/role 外，附带工具调用信息：历史里发起 function_calling 的那一轮 ai 消息 content
    通常为空，工具名与参数存放在 tool_calls 里，前端据此把参数展示出来，避免出现空白的 ai 记录。
    """
    item = {"content": message.content, "role": message.type}
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        item["tool_calls"] = [
            {"name": tc.get("name"), "arguments": tc.get("args")}
            for tc in tool_calls
            if isinstance(tc, dict)
        ]
    return item


class BaseChatNode(IChatNode):
    def save_context(self, details, workflow_manage):
        self.context["answer"] = details.get("answer")
        self.context["question"] = details.get("question")
        self.context["reasoning_content"] = details.get("reasoning_content")
        self.context["response_format_type"] = details.get("response_format_type", "none")
        self.context["response_format"] = details.get("response_format")
        self.context["exception_message"] = details.get("err_message")
        if self.node_params.get("is_result", False):
            self.answer_text = details.get("answer")

    def execute(
        self,
        model_id,
        system,
        prompt,
        dialogue_number,
        history_chat_record,
        stream,
        chat_id,
        chat_record_id,
        model_params_setting=None,
        model_id_type=None,
        model_id_reference=None,
        dialogue_type=None,
        model_setting=None,
        mcp_servers=None,
        mcp_tool_id=None,
        mcp_tool_ids=None,
        mcp_source=None,
        tool_ids=None,
        application_ids=None,
        skill_tool_ids=None,
        mcp_output_enable=True,
        response_format_type='none',
        response_format_schema=None,
        force_tool_call_first=False,
        **kwargs,
    ) -> NodeResult:
        if dialogue_type is None:
            dialogue_type = "WORKFLOW"

        if model_id_type == "reference" and model_id_reference:
            reference_data = self.workflow_manage.get_reference_field(
                model_id_reference[0],
                model_id_reference[1:],
            )

            if reference_data and isinstance(reference_data, dict):
                model_id = reference_data.get("model_id", model_id)
                model_params_setting = reference_data.get("model_params_setting")
        elif model_id_type == "default":
            default_setting = self.workflow_manage.get_default_model_setting("LLM")
            model_id = default_setting.get("model_id")
            model_params_setting = default_setting.get("model_params_setting", model_params_setting)
        if model_id is None or model_id == "":
            raise Exception(_("Model is not allowed to be empty"))

        if model_params_setting is None and model_id:
            model_params_setting = get_default_model_params_setting(model_id)

        if model_setting is None:
            model_setting = {
                "reasoning_content_enable": False,
                "reasoning_content_end": "</think>",
                "reasoning_content_start": "<think>",
            }
        self.context["model_setting"] = model_setting
        # 本次调用实际生效的结构化输出方式，绑定工具的 MCP 路径不套用（保持 none）
        self.context["response_format_type"] = "none"
        self.context["response_format"] = None
        workspace_id = self.workflow_manage.get_body().get("workspace_id")
        chat_model = get_model_instance_by_model_workspace_id(model_id, workspace_id, **(model_params_setting or {}))
        self._token_count_model = chat_model
        # 记录本次使用的大模型供应商与模型代码，供执行详情展示（供应商取注册名，取不到时降级为原始 provider）
        model_row = QuerySet(Model).filter(id=model_id).first()
        if model_row is not None:
            self.context["model_code"] = model_row.model_name
            try:
                self.context["model_provider"] = get_provider(model_row.provider).get_model_provide_info().name
            except Exception:
                self.context["model_provider"] = model_row.provider
        # 模型是否支持工具调用：不支持则历史卡片按原样提交，且完全不绑定/不执行任何工具
        supports_tool_call = model_supports_tool_call(model_id)
        history_message = self.get_history_message(
            history_chat_record, dialogue_number, dialogue_type, self.runtime_node_id,
            supports_tool_call,
        )
        self.context["history_message"] = [
            build_history_message_item(message)
            for message in (history_message if history_message is not None else [])
        ]
        question = self.generate_prompt_question(prompt, chat_model)
        self.context["question"] = question.content
        system = self.workflow_manage.generate_prompt(system)
        self.context["system"] = system
        message_list = self.generate_message_list(question, history_message)
        self.context["message_list"] = message_list
        body = self.workflow_manage.get_body()
        runtime_user_id = get_runtime_user_id(
            user_id=body.get("user_id"),
            chat_user_id=body.get("chat_user_id"),
            chat_user_type=body.get("chat_user_type"),
        )

        # 过滤tool_id
        all_tool_ids = list(
            set(
                (mcp_tool_ids or [])
                + (tool_ids or [])
                + (skill_tool_ids or [])
                + ([mcp_tool_id] if mcp_tool_id else [])
            )
        )
        authorized_set = set(filter_authorized_ids("tool", all_tool_ids, workspace_id, user_id=runtime_user_id))

        mcp_tool_ids = [i for i in (mcp_tool_ids or []) if i in authorized_set]
        tool_ids = [i for i in (tool_ids or []) if i in authorized_set]
        skill_tool_ids = [i for i in (skill_tool_ids or []) if i in authorized_set]
        mcp_tool_id = mcp_tool_id if (mcp_tool_id and mcp_tool_id in authorized_set) else None
        # 处理 MCP 请求：模型不支持工具调用时，即便节点已配置工具，也跳过绑定与执行，直接走普通对话
        # 首轮对话（实际没有提交任何历史上下文）且节点开启“首轮强制调用工具”时，首次大模型调用强制传 tool_choice
        force_tool_choice_first = bool(force_tool_call_first) and not history_message
        # 中间件在流式消费过程中就地回写本次是否真的强制命中工具，供 get_details 读取
        self._force_tool_stat = {}
        mcp_result = (
            self._handle_mcp_request(
                mcp_source,
                mcp_servers,
                mcp_tool_id,
                mcp_tool_ids,
                tool_ids,
                application_ids,
                skill_tool_ids,
                mcp_output_enable,
                chat_model,
                SystemMessage(system),
                message_list,
                history_message,
                question,
                chat_id,
                workspace_id,
                runtime_user_id,
                force_tool_choice_first,
                self._force_tool_stat,
            )
            if supports_tool_call
            else None
        )
        if mcp_result:
            return mcp_result
        message_list = [SystemMessage(system)] + message_list
        # 结构化输出：按节点配置生成 response_format，仅在直接对话路径提交（绑定工具的 MCP
        # 工具调用循环与强制结构化输出互斥，工具路径不传）；schema 非法时自动降级不传
        response_format = build_response_format(response_format_type, response_format_schema)
        if response_format:
            # 记录本次实际生效的结构化输出方式，供展示层与执行详情使用
            self.context["response_format_type"] = response_format.get("type") if response_format else "none"
            # 保存最终提交给大模型的 response_format 原值，供执行详情展示
            self.context["response_format"] = response_format
            call_kwargs = {"response_format": response_format}
        else:
            call_kwargs = {}
        # 归还链接到连接池
        connection.close()
        if stream:
            r = chat_model.stream(message_list, **call_kwargs)
            return NodeResult(
                {"result": r, "message_list": message_list, "question": question.content},
                {},
                _write_context=write_context_stream,
            )
        else:
            r = chat_model.invoke(message_list, **call_kwargs)
            return NodeResult(
                {
                    "result": r,
                    "message_list": message_list,
                    "history_message": [
                        build_history_message_item(message)
                        for message in (history_message if history_message is not None else [])
                    ],
                    "question": question.content,
                },
                {},
                _write_context=write_context,
            )

    def _handle_mcp_request(
        self,
        mcp_source,
        mcp_servers,
        mcp_tool_id,
        mcp_tool_ids,
        tool_ids,
        application_ids,
        skill_tool_ids,
        mcp_output_enable,
        chat_model,
        system_prompt,
        message_list,
        history_message,
        question,
        chat_id,
        workspace_id,
        runtime_user_id=None,
        force_tool_choice_first=False,
        force_tool_stat=None,
    ):

        mcp_servers_config = {}

        # 迁移过来mcp_source是None
        if mcp_source is None:
            mcp_source = "custom"
        # 兼容老数据
        if not mcp_tool_ids:
            mcp_tool_ids = []
        if mcp_tool_id:
            mcp_tool_ids = list(set(mcp_tool_ids + [mcp_tool_id]))
        if mcp_source == "custom" and mcp_servers:
            mcp_servers_config = json.loads(mcp_servers)
            mcp_servers_config = self.handle_variables(mcp_servers_config)
        elif mcp_tool_ids:
            mcp_tools = QuerySet(Tool).filter(id__in=mcp_tool_ids).values()
            for mcp_tool in mcp_tools:
                if mcp_tool and mcp_tool["is_active"]:
                    mcp_servers_config = {**mcp_servers_config, **json.loads(mcp_tool["code"])}
                    mcp_servers_config = self.handle_variables(mcp_servers_config)
        # 校验代码是否包括禁止的关键字
        ToolExecutor().validate_mcp_transport(json.dumps(mcp_servers_config))

        tool_init_params = {}
        tools = get_tools(
            self.workflow_manage.get_source_type(),
            self.workflow_manage.get_source_id(),
            tool_ids,
            workspace_id,
            runtime_user_id,
        )
        if tool_ids and len(tool_ids) > 0:  # 如果有工具ID，则将其转换为MCP
            self.context["tool_ids"] = tool_ids
            custom_tools_map = {
                str(t.id): t for t in QuerySet(Tool).filter(id__in=tool_ids, tool_type=ToolType.CUSTOM, is_active=True)
            }
            for tool_id in tool_ids:
                tool = custom_tools_map.get(str(tool_id))
                if tool is None:
                    continue
                executor = ToolExecutor()
                init_params_default_value = {i["field"]: i.get("default_value") for i in tool.init_field_list}
                if tool.init_params is not None:
                    tool_init_params = init_params_default_value | json.loads(rsa_long_decrypt(tool.init_params))
                else:
                    tool_init_params = init_params_default_value

                tool_config = executor.get_tool_mcp_config(tool, tool_init_params)

                mcp_servers_config[str(tool.id)] = tool_config

        if application_ids and len(application_ids) > 0:
            self.context["application_ids"] = application_ids
            apps_map = {str(a.id): a for a in QuerySet(Application).filter(id__in=application_ids, is_publish=True)}
            app_keys_map = {
                str(ak.application_id): ak
                for ak in QuerySet(ApplicationApiKey).filter(application_id__in=application_ids, is_active=True)
            }
            app_access_tokens_map = {
                str(at.application_id): at
                for at in QuerySet(ApplicationAccessToken).filter(application_id__in=application_ids)
            }
            for application_id in application_ids:
                app = apps_map.get(str(application_id))
                if app is None:
                    continue
                app_key = app_keys_map.get(str(application_id))
                if app_key is not None:
                    api_key = app_key.secret_key
                    application_access_token = app_access_tokens_map.get(str(app_key.application_id))
                    if application_access_token is not None and application_access_token.authentication:
                        raise AppApiException(
                            500,
                            _("Agent 【{name}】 access token authentication is not supported for agent tool").format(
                                name=app.name
                            ),
                        )
                else:
                    raise AppApiException(
                        500, _("Agent Key is required for agent tool 【{name}】").format(name=app.name)
                    )
                executor = ToolExecutor()
                app_config = executor.get_app_mcp_config(api_key, self.get_chat_files(), self.get_form_data())
                mcp_servers_config[app.name] = app_config

        if skill_tool_ids and len(skill_tool_ids) > 0:
            self.context["skill_tool_ids"] = skill_tool_ids
            skill_file_items = []
            skill_tools_map = {str(t.id): t for t in QuerySet(Tool).filter(id__in=skill_tool_ids, is_active=True)}
            for tool_id in skill_tool_ids:
                tool = skill_tools_map.get(str(tool_id))
                if tool is None:
                    continue
                init_params_default_value = {i["field"]: i.get("default_value") for i in tool.init_field_list}
                if tool.init_params is not None:
                    params = init_params_default_value | json.loads(rsa_long_decrypt(tool.init_params))
                else:
                    params = init_params_default_value

                skill_file_items.append({"tool_id": str(tool.id), "file_id": tool.code, "params": params})
            mcp_servers_config["skills"] = skill_file_items

        if len(mcp_servers_config) > 0 or len(tools) > 0:
            # 安全获取 application
            application_id = None
            tool_id = None
            knowledge_id = None
            if [WorkflowMode.KNOWLEDGE, WorkflowMode.KNOWLEDGE_LOOP].__contains__(
                self.workflow_manage.flow.workflow_mode
            ):
                knowledge_id = self.workflow_params.get("knowledge_id")
            elif [WorkflowMode.APPLICATION, WorkflowMode.APPLICATION_LOOP].__contains__(
                self.workflow_manage.flow.workflow_mode
            ):
                application_id = self.workflow_manage.work_flow_post_handler.chat_info.application.id
            elif [WorkflowMode.TOOL, WorkflowMode.TOOL_LOOP].__contains__(self.workflow_manage.flow.workflow_mode):
                tool_id = self.workflow_params.get("tool_id")

            source_id = application_id or knowledge_id or tool_id
            source_type = "APPLICATION" if application_id else "KNOWLEDGE" if knowledge_id else "TOOL"
            # 归还链接到连接池
            connection.close()
            r = mcp_response_generator(
                chat_model,
                system_prompt,
                message_list,
                mcp_servers_config,
                mcp_output_enable,
                tool_init_params,
                source_id,
                source_type,
                chat_id,
                tools,
                force_tool_choice_first,
                force_tool_stat,
            )
            return NodeResult(
                {
                    "result": r,
                    "message_list": message_list,
                    "history_message": [
                        build_history_message_item(message)
                        for message in (history_message if history_message is not None else [])
                    ],
                    "question": question.content,
                },
                {},
                _write_context=write_context_stream,
            )

        return None

    def get_chat_files(self):
        """
        获取本次对话上传的文件, 用于透传给被当作工具调用的应用/MCP
        """
        chat_files = {}
        for field in CHAT_FILE_LIST_FIELDS:
            file_list = getattr(self.workflow_manage, field, None) or []
            items = [
                {key: item.get(key) for key in ("name", "url", "file_id") if item.get(key) is not None}
                for item in file_list
                if isinstance(item, dict)
            ]
            if items:
                chat_files[field] = items
        return chat_files

    def get_form_data(self):
        """
        获取当前会话的用户输入参数，用于透传给作为工具调用的子智能体。

        循环工作流会创建独立的 WorkflowManage，并将自身的 form_data 初始化为
        空字典，因此需要继续从父工作流中查找原始用户输入。
        """
        workflow_manage = self.workflow_manage
        visited = set()
        while workflow_manage is not None and id(workflow_manage) not in visited:
            visited.add(id(workflow_manage))
            form_data = getattr(workflow_manage, "form_data", None)
            if isinstance(form_data, dict) and form_data:
                return form_data.copy()
            workflow_manage = getattr(workflow_manage, "parentWorkflowManage", None)
        return {}

    def handle_variables(self, tool_params):
        # 处理参数中的变量
        for k, v in tool_params.items():
            if type(v) == str:
                tool_params[k] = self.workflow_manage.generate_field_value(v)
            elif type(v) == dict:
                self.handle_variables(v)
            elif (type(v) == list) and len(v) > 0 and (type(v[0]) == str):
                tool_params[k] = self.get_reference_content(v)
        return tool_params

    def get_reference_content(self, fields: List[str]):
        return str(self.workflow_manage.get_reference_field(fields[0], fields[1:])) if fields else ""

    @staticmethod
    def get_history_message(history_chat_record, dialogue_number, dialogue_type, runtime_node_id, supports_tool_call=True):
        """获取历史消息"""
        if dialogue_number <= 0:
            return []
        start_index = len(history_chat_record) - dialogue_number
        history_message = reduce(
            lambda x, y: [*x, *y],
            [
                get_message(history_chat_record[index], dialogue_type, runtime_node_id)
                for index in range(start_index if start_index > 0 else 0, len(history_chat_record))
            ],
            [],
        )
        for message in history_message:
            if isinstance(message.content, str):
                message.content = re.sub(r"<form_rander>.*?<\/form_rander>", "", message.content, flags=re.DOTALL)
        # 仅当模型支持工具调用时，把历史里的工具卡片还原成 assistant(tool_calls)+tool；否则按原样 content 提交
        return expand_tool_calls_messages(history_message, supports_tool_call)

    def generate_prompt_question(self, prompt, model):
        image = self.get_image()
        video = self.get_video()
        vision = self.is_vision()
        videos = []
        images = []
        if image and vision:
            images = self._process_images(image)
        if video and vision:
            videos = self._process_videos(video, model)
        prompt = self.workflow_manage.generate_prompt(prompt)
        if images or videos:
            return HumanMessage(content=[*videos, *images, {"type": "text", "text": prompt}])
        return HumanMessage(content=prompt)

    def is_vision(self):
        if "vision" in self.node_params_serializer.data:
            return self.node_params_serializer.data.get("vision")
        return False

    def get_image(self):
        if "image_list" in self.node_params_serializer.data:
            image = self.workflow_manage.get_reference_field(
                self.node_params_serializer.data.get("image_list")[0],
                self.node_params_serializer.data.get("image_list")[1:],
            )
            return image
        return None

    def get_video(self):
        if "video_list" in self.node_params_serializer.data:
            video = self.workflow_manage.get_reference_field(
                self.node_params_serializer.data.get("video_list")[0],
                self.node_params_serializer.data.get("video_list")[1:],
            )
            return video
        return None

    def _process_videos(self, image, video_model):
        videos = []
        if isinstance(image, str) and image.startswith("http"):
            videos.append({"type": "video_url", "video_url": {"url": image}})
        elif image is not None and len(image) > 0:
            # 先批量获取数据
            file_ids = [img["file_id"] for img in image if "file_id" in img]
            if file_ids:
                files_map = {str(f.id): f for f in QuerySet(File).filter(id__in=file_ids)}
            else:
                files_map = {}
            # 再循环从map中取数据进行处理
            for img in image:
                if "file_id" in img:
                    file_id = img["file_id"]
                    file = files_map.get(str(file_id))
                    if file:
                        url = video_model.upload_file_and_get_url(file.get_bytes(), file.file_name)
                        videos.append({"type": "video_url", "video_url": {"url": url}})
                elif "url" in img and img["url"].startswith("http"):
                    videos.append({"type": "video_url", "video_url": {"url": img["url"]}})
        return videos

    def _process_images(self, image):
        """
        处理图像数据，转换为模型可识别的格式
        """
        images = []
        if isinstance(image, str) and image.startswith("http"):
            images.append({"type": "image_url", "image_url": {"url": image}})
        elif image is not None and len(image) > 0:
            # 先批量获取数据
            file_ids = [img["file_id"] for img in image if "file_id" in img]
            if file_ids:
                files_map = {str(f.id): f for f in QuerySet(File).filter(id__in=file_ids)}
            else:
                files_map = {}
            # 再循环从map中取数据进行处理
            for img in image:
                if "file_id" in img:
                    file_id = img["file_id"]
                    file = files_map.get(str(file_id))
                    if file:
                        image_bytes = file.get_bytes()
                        base64_image = base64.b64encode(image_bytes).decode("utf-8")
                        image_format = what(None, image_bytes)
                        images.append(
                            {"type": "image_url", "image_url": {"url": f"data:image/{image_format};base64,{base64_image}"}}
                        )
                elif "url" in img and img["url"].startswith("http"):
                    images.append({"type": "image_url", "image_url": {"url": img["url"]}})
        return images

    def generate_message_list(self, question, history_message):
        return [*history_message, question]

    @staticmethod
    def reset_message_list(message_list: List[BaseMessage], answer_text):
        result = [
            {"role": "user" if isinstance(message, HumanMessage) else "ai", "content": message.content}
            for message in message_list
        ]
        result.append({"role": "ai", "content": answer_text})
        return result

    def get_details(self, index: int, **kwargs):
        force_tool_stat = getattr(self, "_force_tool_stat", None) or {}
        return {
            "name": self.node.properties.get("stepName"),
            "index": index,
            "run_time": self.context.get("run_time"),
            "system": self.context.get("system"),
            "history_message": self.context.get("history_message"),
            "question": self.context.get("question"),
            "answer": self.context.get("answer"),
            "response_format_type": self.context.get("response_format_type"),
            "response_format": self.context.get("response_format"),
            "reasoning_content": self.context.get("reasoning_content"),
            # 本次大模型供应商、模型代码，以及首轮强制工具调用的实际情况（供执行详情展示）
            "model_provider": self.context.get("model_provider"),
            "model_code": self.context.get("model_code"),
            "force_tool_applied": bool(force_tool_stat.get("applied")),
            "force_tool_choice": force_tool_stat.get("tool_choice"),
            "force_tool_call": bool(force_tool_stat.get("forced_tool_call")),
            "force_tool_failed": bool(force_tool_stat.get("failed")),
            "enableException": self.node.properties.get("enableException"),
            "type": self.node.type,
            "message_tokens": self.context.get("message_tokens"),
            "answer_tokens": self.context.get("answer_tokens"),
            "status": self.status,
            "err_message": self.err_message,
        }
