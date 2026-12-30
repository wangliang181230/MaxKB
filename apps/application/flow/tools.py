# coding=utf-8
"""
@project: maxkb
@Author：虎
@file： utils.py
@date：2024/6/6 15:15
@desc:
"""

import asyncio
import concurrent.futures
import io
import json
import os
import queue
import re
import shutil
import threading
import time
import zipfile
from copy import deepcopy
from functools import reduce
from typing import Iterator

# ---------------------------------------------------------------------------
# Fix: qwen's OpenAI-compatible streaming sends id='' (empty string) for
# intermediate tool_call_chunks while only the first chunk carries the real
# id ('call_xxx...'). langchain-core's merge_lists treats '' != 'call_xxx' as
# an ID conflict and _appends_ instead of merging → the accumulated AIMessage
# ends up with two separate tool_calls (one with empty args, one with empty
# id) instead of one correct entry. This causes the Qwen API to reject the
# next request with "function.arguments must be in JSON format".
#
# Patch: normalise id='' → None for items that have an 'index' key
# (i.e. tool_call_chunk dicts). merge_lists treats None as "no id" and will
# merge with any existing entry, keeping the real id from the first chunk.
# ---------------------------------------------------------------------------
import langchain_core.messages.ai as _lc_ai_module
import uuid_utils.compat as uuid
from asgiref.sync import sync_to_async
from common.constants.cache_version import Cache_Version
from common.result import result
from common.utils.common import get_env_int, normalize_uuid
from common.utils.logger import maxkb_logger
from django.core.cache import cache
from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from langchain.agents.middleware.types import AgentMiddleware
from django.db.models import OuterRef, QuerySet, Subquery
from django.http import StreamingHttpResponse
from django.utils.translation import gettext_lazy as _
from knowledge.models import File
from knowledge.models.knowledge_action import State
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, BaseMessageChunk, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_core.utils._merge import merge_lists as _original_merge_lists
from langgraph.checkpoint.memory import MemorySaver
from maxkb.const import CONFIG
from tools.models import Tool, ToolRecord, ToolScope, ToolType, ToolWorkflowVersion

from application.flow.backend.sandbox_mcp import SandboxMCPBackend
from application.flow.backend.sandbox_shell import SandboxShellBackend
from application.flow.common import Workflow, WorkflowMode
from application.flow.i_step_node import ToolWorkflowPostHandler, WorkFlowPostHandler
from application.serializers.common import ToolExecute


def _merge_lists_normalize_empty_tool_chunk_ids(left, *others):
    """Wrapper around merge_lists that normalises empty-string IDs to None in
    tool_call_chunk items (those with an 'index' key) so that qwen streaming
    chunks with id='' are merged correctly by index."""

    def _norm(lst):
        if lst is None:
            return lst
        result0 = []
        for item in lst:
            if isinstance(item, dict) and "index" in item and item.get("id") == "":
                item = {**item, "id": None}
            result0.append(item)
        return result0

    return _original_merge_lists(
        _norm(left),
        *[_norm(o) for o in others],
    )


# Replace the module-level reference used by add_ai_message_chunks in ai.py
_lc_ai_module.merge_lists = _merge_lists_normalize_empty_tool_chunk_ids


class Reasoning:
    def __init__(self, reasoning_content_start, reasoning_content_end):
        self.content = ""
        self.reasoning_content = ""
        self.all_content = ""
        self.reasoning_content_start_tag = reasoning_content_start
        self.reasoning_content_end_tag = reasoning_content_end
        self.reasoning_content_start_tag_len = (
            len(reasoning_content_start) if reasoning_content_start is not None else 0
        )
        self.reasoning_content_end_tag_len = len(reasoning_content_end) if reasoning_content_end is not None else 0
        self.reasoning_content_end_tag_prefix = (
            reasoning_content_end[0] if self.reasoning_content_end_tag_len > 0 else ""
        )
        self.reasoning_content_is_start = False
        self.reasoning_content_is_end = False
        self.reasoning_content_chunk = ""

    def get_end_reasoning_content(self):
        if not self.reasoning_content_is_start and not self.reasoning_content_is_end:
            r = {"content": self.all_content, "reasoning_content": ""}
            self.reasoning_content_chunk = ""
            return r
        if self.reasoning_content_is_start and not self.reasoning_content_is_end:
            r = {"content": "", "reasoning_content": self.reasoning_content_chunk}
            self.reasoning_content_chunk = ""
            return r
        return {"content": "", "reasoning_content": ""}

    def _normalize_content(self, content):
        """将不同类型的内容统一转换为字符串"""
        if isinstance(content, str):
            return content
        elif isinstance(content, list):
            # 处理包含多种内容类型的列表
            normalized_parts = []
            for item in content:
                if isinstance(item, dict):
                    if item.get("type") == "text":
                        normalized_parts.append(item.get("text", ""))
            return "".join(normalized_parts)
        else:
            return str(content)

    def get_reasoning_content(self, chunk):
        # 如果没有开始思考过程标签那么就全是结果
        if self.reasoning_content_start_tag is None or len(self.reasoning_content_start_tag) == 0:
            self.content += chunk.content
            return {"content": chunk.content, "reasoning_content": ""}
        # 如果没有结束思考过程标签那么就全部是思考过程
        if self.reasoning_content_end_tag is None or len(self.reasoning_content_end_tag) == 0:
            return {"content": "", "reasoning_content": chunk.content}
        chunk.content = self._normalize_content(chunk.content)
        self.all_content += chunk.content
        if not self.reasoning_content_is_start and len(self.all_content) >= self.reasoning_content_start_tag_len:
            if self.all_content.startswith(self.reasoning_content_start_tag):
                self.reasoning_content_is_start = True
                self.reasoning_content_chunk = self.all_content[self.reasoning_content_start_tag_len :]
            else:
                if not self.reasoning_content_is_end:
                    self.reasoning_content_is_end = True
                    self.content += self.all_content
                    return {
                        "content": self.all_content,
                        "reasoning_content": chunk.additional_kwargs.get("reasoning_content", "")
                        if chunk.additional_kwargs
                        else "",
                    }
        else:
            if self.reasoning_content_is_start:
                self.reasoning_content_chunk += chunk.content
        reasoning_content_end_tag_prefix_index = self.reasoning_content_chunk.find(
            self.reasoning_content_end_tag_prefix
        )
        if self.reasoning_content_is_end:
            self.content += chunk.content
            return {
                "content": chunk.content,
                "reasoning_content": chunk.additional_kwargs.get("reasoning_content", "")
                if chunk.additional_kwargs
                else "",
            }
        # 是否包含结束
        if reasoning_content_end_tag_prefix_index > -1:
            if (
                len(self.reasoning_content_chunk) - reasoning_content_end_tag_prefix_index
                >= self.reasoning_content_end_tag_len
            ):
                reasoning_content_end_tag_index = self.reasoning_content_chunk.find(self.reasoning_content_end_tag)
                if reasoning_content_end_tag_index > -1:
                    reasoning_content_chunk = self.reasoning_content_chunk[0:reasoning_content_end_tag_index]
                    content_chunk = self.reasoning_content_chunk[
                        reasoning_content_end_tag_index + self.reasoning_content_end_tag_len :
                    ]
                    self.reasoning_content += reasoning_content_chunk
                    self.content += content_chunk
                    self.reasoning_content_chunk = ""
                    self.reasoning_content_is_end = True
                    return {"content": content_chunk, "reasoning_content": reasoning_content_chunk}
                else:
                    reasoning_content_chunk = self.reasoning_content_chunk[
                        0 : reasoning_content_end_tag_prefix_index + 1
                    ]
                    self.reasoning_content_chunk = self.reasoning_content_chunk.replace(reasoning_content_chunk, "")
                    self.reasoning_content += reasoning_content_chunk
                    return {"content": "", "reasoning_content": reasoning_content_chunk}
            else:
                return {"content": "", "reasoning_content": ""}

        else:
            if self.reasoning_content_is_end:
                self.content += chunk.content
                return {
                    "content": chunk.content,
                    "reasoning_content": chunk.additional_kwargs.get("reasoning_content", "")
                    if chunk.additional_kwargs
                    else "",
                }
            else:
                # aaa
                result0 = {"content": "", "reasoning_content": self.reasoning_content_chunk}
                self.reasoning_content += self.reasoning_content_chunk
                self.reasoning_content_chunk = ""
                return result0


def event_content(chat_id, chat_record_id, response, workflow, write_context, post_handler: WorkFlowPostHandler):
    """
    用于处理流式输出
    @param chat_id:         会话id
    @param chat_record_id:  对话记录id
    @param response:        响应数据
    @param workflow:        工作流管理器
    @param write_context    写入节点上下文
    @param post_handler:    后置处理器
    """
    answer = ""
    try:
        for chunk in response:
            answer += chunk.content
            yield (
                "data: "
                + json.dumps(
                    {
                        "chat_id": str(chat_id),
                        "id": str(chat_record_id),
                        "operate": True,
                        "content": chunk.content,
                        "is_end": False,
                    },
                    ensure_ascii=False,
                )
                + "\n\n"
            )
        write_context(answer, 200)
        post_handler.handler(chat_id, chat_record_id, answer, workflow)
        yield (
            "data: "
            + json.dumps(
                {"chat_id": str(chat_id), "id": str(chat_record_id), "operate": True, "content": "", "is_end": True},
                ensure_ascii=False,
            )
            + "\n\n"
        )
    except Exception as e:
        answer = str(e)
        write_context(answer, 500)
        post_handler.handler(chat_id, chat_record_id, answer, workflow)
        yield (
            "data: "
            + json.dumps(
                {
                    "chat_id": str(chat_id),
                    "id": str(chat_record_id),
                    "operate": True,
                    "content": answer,
                    "is_end": True,
                },
                ensure_ascii=False,
            )
            + "\n\n"
        )


def to_stream_response(
    chat_id, chat_record_id, response: Iterator[BaseMessageChunk], workflow, write_context, post_handler
):
    """
    将结果转换为服务流输出
    @param chat_id:        会话id
    @param chat_record_id: 对话记录id
    @param response:       响应数据
    @param workflow:       工作流管理器
    @param write_context   写入节点上下文
    @param post_handler:   后置处理器
    @return: 响应
    """
    r = StreamingHttpResponse(
        streaming_content=event_content(chat_id, chat_record_id, response, workflow, write_context, post_handler),
        content_type="text/event-stream;charset=utf-8",
        charset="utf-8",
    )

    r["Cache-Control"] = "no-cache"
    return r


def to_response(
    chat_id, chat_record_id, response: BaseMessage, workflow, write_context, post_handler: WorkFlowPostHandler
):
    """
    将结果转换为服务输出

    @param chat_id:        会话id
    @param chat_record_id: 对话记录id
    @param response:       响应数据
    @param workflow:       工作流管理器
    @param write_context   写入节点上下文
    @param post_handler:   后置处理器
    @return: 响应
    """
    answer = response.content
    write_context(answer)
    post_handler.handler(chat_id, chat_record_id, answer, workflow)
    return result.success(
        {"chat_id": str(chat_id), "id": str(chat_record_id), "operate": True, "content": answer, "is_end": True}
    )


def to_response_simple(chat_id, chat_record_id, response: BaseMessage, workflow, post_handler: WorkFlowPostHandler):
    answer = response.content
    post_handler.handler(chat_id, chat_record_id, answer, workflow)
    return result.success(
        {"chat_id": str(chat_id), "id": str(chat_record_id), "operate": True, "content": answer, "is_end": True}
    )


def to_stream_response_simple(stream_event):
    r = StreamingHttpResponse(
        streaming_content=stream_event, content_type="text/event-stream;charset=utf-8", charset="utf-8"
    )

    r["Cache-Control"] = "no-cache"
    return r


def generate_tool_message_complete(
    icon, name, input_content, output_content, run_time, tool_id=None, tool_record_id=None, args_tokens=None,
    tool_call_id=None, tool_calls_round=None,
):
    """生成包含输入和输出的工具消息模版"""
    # 确保输入内容是字符串，如果不是则尝试转换为 JSON 字符串
    if not isinstance(input_content, str):
        input_content = json.dumps(input_content, ensure_ascii=False)
    # 格式化输出
    if not isinstance(output_content, str):
        output_content = json.dumps(output_content, ensure_ascii=False)
    content = {
        "icon": icon,
        "title": name,
        "type": "simple-tool-calls",
        "run_time": round(run_time, 3),
        "content": {"input": input_content, "output": output_content},
    }
    if tool_id:
        content["tool_id"] = tool_id
    if tool_record_id:
        content["tool_record_id"] = tool_record_id
    if tool_call_id:
        # 大模型分配的工具调用 id：下次对话把历史卡片还原成 assistant.tool_calls + tool 消息时需要它把
        # 两者对应起来（历史遗留数据没有此字段时，还原阶段再随机生成）
        content["tool_call_id"] = tool_call_id
    if tool_calls_round is not None:
        # 生成轮次号：同一次模型回复产生的卡片同号。还原历史时据此切轮，把不同轮次的顺序
        # 调用拆成多条 assistant(tool_calls)+tool，避免被当成同轮并行调用合并进同一条 ai
        content["tool_calls_round"] = tool_calls_round
    if args_tokens and (args_tokens.get("in") or args_tokens.get("out")):
        # 本批工具调用参数消耗的输入/输出 token，仅写入每批第一个工具，展示在标题右边
        content["args_tokens"] = args_tokens
    return f"<tool_calls_render>{json.dumps(content, ensure_ascii=False)}</tool_calls_render>"


# 历史答案里的工具卡片：直接以 <tool_calls_render> 文本形式塞进 content 提交给大模型时，部分模型会
# 模仿这个格式去“写”工具调用而不是生成真正的 function call。这里把它还原成标准 OpenAI 多消息序列
# （assistant.tool_calls + role=tool），模型对这种格式有训练，不会误模仿。
_TOOL_CALLS_RENDER_RE = re.compile(r"<tool_calls_render>(.*?)</tool_calls_render>", re.DOTALL)


def _random_tool_call_id():
    """历史遗留数据没有存 tool_call_id 时随机生成一个，格式 call_r_{16位十六进制}。"""
    return "call_r_" + os.urandom(8).hex()


def _parse_tool_calls_render_card(raw):
    """把单个卡片 JSON 解析为 (tool_call_id, name, arguments, output, tool_calls_round)。

    只要数据不是预期格式（非法 JSON、非 dict、无合法工具名、arguments 不是合法 JSON
    等）就返回 None，由调用方降级为普通文本放回 content，避免拼出非法 tool_calls 导致提交报错。
    tool_calls_round 为生成轮次号，老数据没有该字段时返回 None。
    """
    try:
        card = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(card, dict):
        return None
    inner = card.get("content") if isinstance(card.get("content"), dict) else {}
    name = card.get("title") or card.get("tool_name")
    # 工具名必须是非空字符串，否则不是合法的 function 定义
    if not isinstance(name, str) or not name.strip():
        return None
    arguments = inner.get("input")
    if isinstance(arguments, str):
        # function.arguments 必须是合法 JSON 字符串，否则无法还原成 tool_calls
        try:
            json.loads(arguments)
        except (TypeError, ValueError):
            return None
    elif arguments is None:
        arguments = "{}"
    else:
        arguments = json.dumps(arguments, ensure_ascii=False)
    output = inner.get("output")
    if not isinstance(output, str):
        output = json.dumps(output if output is not None else "", ensure_ascii=False)
    tool_call_id = card.get("tool_call_id")
    if not isinstance(tool_call_id, str) or not tool_call_id:
        tool_call_id = _random_tool_call_id()
    round_val = card.get("tool_calls_round")
    if not isinstance(round_val, int) or isinstance(round_val, bool):
        round_val = None
    return tool_call_id, name, arguments, output, round_val


def expand_tool_calls_history(answer_text):
    """将带 <tool_calls_render> 工具卡片的历史答案展开为 assistant(tool_calls)+tool 消息序列。

    文本按卡片切分：某张卡片“之前”的文本作为发起该次调用的 assistant.content，卡片本身展开成
    assistant.tool_calls + 对应的 ToolMessage，最后剩余的文本作为无工具调用的收尾 assistant。例：
    "我来查询商品..."[card1]"我再查询店铺..."[card2]"为你找到..." ->
        assistant(content="我来查询商品...", tool_calls=[call1]) / tool(result1) /
        assistant(content="我再查询店铺...", tool_calls=[call2]) / tool(result2) /
        assistant(content="为你找到...")
    连续多张卡片之间若无正文：同轮（tool_calls_round 相同或老数据无轮次号）则合并到同一条
    assistant 的 tool_calls 里，不同轮则拆成独立的 assistant(tool_calls)+tool 对。
    单个卡片数据不是预期格式时不做转换，保留 <tool_calls_render> 原文当普通文本放进 content。

    :param answer_text: 历史答案原文（含卡片）
    :return: langchain 消息列表；无卡片时返回单条 AIMessage（原样文本）
    """
    if not isinstance(answer_text, str) or "<tool_calls_render>" not in answer_text:
        return [AIMessage(content=answer_text)]

    # 把原文切成 [("text", s) / ("card", parsed)] 的 token 序列
    tokens = []
    pos = 0
    for match in _TOOL_CALLS_RENDER_RE.finditer(answer_text):
        if match.start() > pos:
            tokens.append(("text", answer_text[pos:match.start()]))
        parsed = _parse_tool_calls_render_card(match.group(1))
        if parsed is not None:
            tokens.append(("card", parsed))
        else:
            # 非预期格式：不做转换，保留原始卡片文本，后续作为普通文本放进 content 提交
            tokens.append(("text", match.group(0)))
        pos = match.end()
    if pos < len(answer_text):
        tokens.append(("text", answer_text[pos:]))

    messages = []
    text_buf = ""
    tool_calls_buf = []
    tool_results_buf = []
    tool_round_buf = None

    def flush_turn():
        nonlocal text_buf, tool_calls_buf, tool_results_buf, tool_round_buf
        if not tool_calls_buf:
            return
        messages.append(
            AIMessage(
                content=text_buf,
                tool_calls=[
                    {"name": tc["function"]["name"], "args": tc["function"]["args"], "id": tc["id"]}
                    for tc in tool_calls_buf
                ],
                # additional_kwargs 供 OpenAI 兼容协议（BaseChatOpenAI）直接序列化，tool_calls 供
                # 统一消息格式的其他 provider 使用，两者保持同一批 id
                additional_kwargs={"tool_calls": [
                    {"id": tc["id"], "type": "function", "function": {"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]}}
                    for tc in tool_calls_buf
                ]},
            )
        )
        for call_id, output in tool_results_buf:
            messages.append(ToolMessage(content=output, tool_call_id=call_id))
        text_buf = ""
        tool_calls_buf = []
        tool_results_buf = []
        tool_round_buf = None

    for kind, value in tokens:
        if kind == "card":
            call_id, name, arguments, output, card_round = value
            # 不同轮次的卡片必须切轮：每次模型回复的调用单独成条 assistant，工具结果逐轮对应；
            # 任一侧无轮次号（老数据）时维持原有的连续卡片合并行为
            if (
                tool_calls_buf
                and card_round is not None
                and tool_round_buf is not None
                and card_round != tool_round_buf
            ):
                flush_turn()
            try:
                args_dict = json.loads(arguments)
                if not isinstance(args_dict, dict):
                    args_dict = {}
            except (TypeError, ValueError):
                args_dict = {}
            tool_calls_buf.append(
                {"id": call_id, "function": {"name": name, "arguments": arguments, "args": args_dict}}
            )
            tool_results_buf.append((call_id, output))
            if tool_round_buf is None:
                tool_round_buf = card_round
        else:
            # 卡片之间出现的正文：若当前已有待发的工具调用，先结束上一轮，再以此正文开启下一轮
            if tool_calls_buf:
                flush_turn()
            text_buf += value
    flush_turn()
    if text_buf.strip():
        messages.append(AIMessage(content=text_buf))
    if not messages:
        messages.append(AIMessage(content=""))
    return messages


MODEL_CONFIG_CACHE_TIMEOUT = 60 * 60 * 12


def get_model_config(model_id):
    """读取模型的 config 字段，按 model_id 缓存 12 小时；编辑/删除模型时会主动失效。

    工作流执行期间会高频判断模型的各类能力（tool_call/json_schema/json_object），
    每次都查库开销明显。模型不存在或 config 不是对象时缓存空 dict，避免无效 id 反复查库。
    只读不写，调用方不要修改返回的对象。
    """
    key = Cache_Version.MODEL_CONFIG.get_key(model_id=model_id)
    version = Cache_Version.MODEL_CONFIG.get_version()
    config = cache.get(key, version=version)
    if isinstance(config, dict):
        return config
    from models_provider.models import Model

    model = QuerySet(Model).filter(id=model_id).first()
    config = model.config if model is not None and isinstance(model.config, dict) else {}
    cache.set(key, config, version=version, timeout=MODEL_CONFIG_CACHE_TIMEOUT)
    return config


def model_supports_feature(model_id, feature, default_value=True):
    """读取模型 config.supports.<feature>，判断该模型是否支持某项功能。

    仅 LLM/IMAGE/MULTI 模型在界面上可维护该标记（存于 model.config，形如
    {"supports": {"tool_call": true, "json_schema": true, "json_object": true}}）。
    由于现阶段绝大多数大模型都支持这些能力，缺省一律按支持处理：model.config 为空、
    config 里没有 supports、或 supports 里没有该键时都返回 True；仅当显式配置为 false
    时才返回 False。
    """
    if not model_id:
        return default_value
    config = get_model_config(str(model_id))
    # supports 可能缺失或类型非法，逐层容错后按“默认支持”处理
    supports = config.get("supports")
    if not isinstance(supports, dict):
        return default_value
    value = supports.get(feature, default_value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true")
    return bool(value)


def model_supports_tool_call(model_id):
    """判断模型是否支持工具调用（config.supports.tool_call，缺省按支持处理）。

    不支持时历史里的 <tool_calls_render> 卡片按原样 content 提交，不还原为
    tool_calls+tool。
    """
    return model_supports_feature(model_id, "tool_call")


def model_structured_output_mode(model_id):
    """返回模型可用的结构化输出方式：'json_schema' / 'json_object' / None。

    与 tool_call 同语义：json_schema/json_object 缺省均按支持处理，仅显式配置
    false 才视为不支持；两种方式都支持时优先返回 json_schema。供无 UI 配置项的
    节点（如意图识别）在运行时自动选择结构化方式。
    """
    if model_supports_feature(model_id, "json_schema"):
        return "json_schema"
    if model_supports_feature(model_id, "json_object"):
        return "json_object"
    return None


def build_response_format(response_format_type, json_schema=None):
    """按结构化输出方式构造提交给大模型的 response_format 参数。

    :param response_format_type: 'json_schema' / 'json_object'，其他值（含 none/空）不启用
    :param json_schema: json_schema 方式下用户编写的 schema 定义（JSON 字符串或对象），形如
                        {"name": ..., "schema": {...}, "strict": true}；若顶层已带
                        type=json_schema/json_object 则视为完整 response_format，直接透传
    :return: response_format dict；不启用或内容非法时返回 None（调用方跳过该参数）
    """
    if response_format_type == "json_object":
        return {"type": "json_object"}
    if response_format_type != "json_schema" or not json_schema:
        return None
    schema = json_schema
    if isinstance(schema, str):
        try:
            schema = json.loads(schema)
        except (TypeError, ValueError) as e:
            maxkb_logger.warning(f"response_format_type=json_schema 但 schema 不是合法 JSON，已降级为不启用: {e}")
            return None
    if not isinstance(schema, dict):
        maxkb_logger.warning("response_format_type=json_schema 但 schema 不是 JSON 对象，已降级为不启用")
        return None
    # 完整 response_format 结构（顶层直接写 type）原样透传，避免再包一层变成模型不认的双层结构
    if schema.get("type") in ("json_object", "json_schema"):
        return schema
    # 直接写 JSON Schema 时（顶层没有 name、description、strict、schema 时）
    if not isinstance(schema.get("schema"), dict):
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "Output data",
                "strict": True,
                "schema": schema,
            },
        }
    return {
        "type": "json_schema",
        "json_schema": schema,
    }


def expand_tool_calls_messages(messages, supports_tool_call=True):
    """把历史消息列表里含 <tool_calls_render> 卡片的 AIMessage 还原成标准消息序列。

    仅当模型支持工具调用(supports_tool_call)时才展开；否则原样返回，卡片仍以文本内联在
    content 中提交（保持旧行为）。供 AI 对话以外的 LLM/IMAGE/MULTI 节点（意图识别、图片/
    视频理解、问题优化等）复用，避免把工具卡片原文直接喂给模型。

    :param messages: 已构建好的历史消息列表
    :param supports_tool_call: 目标模型是否支持工具调用
    :return: 展开后的消息列表（不支持或无卡片时与入参等价）
    """
    if not supports_tool_call:
        return list(messages)
    expanded = []
    for message in messages:
        content = getattr(message, "content", None)
        if isinstance(message, AIMessage) and isinstance(content, str) and "<tool_calls_render>" in content:
            expanded.extend(expand_tool_calls_history(content))
        else:
            expanded.append(message)
    return expanded


def _parse_tool_result(content, artifact=None):
    """Return (tool_id, tool_record_id, record data, display data) without changing the message.

    ids 优先取自 ToolMessage.artifact：artifact 只留在消息对象上，不会随 content 一起提交给大模型。
    content 里的同名字段仍会取出（并从 record/display 中丢弃），用于兼容旧结果与历史数据。
    """
    tool_id, tool_record_id, record_data, display_data = _parse_tool_content(content)
    if isinstance(artifact, dict):
        # artifact 是本次调用的权威来源，优先于工具结果里可能重名的字段
        tool_id = artifact.get("tool_id") or tool_id
        tool_record_id = artifact.get("tool_record_id") or tool_record_id
    return tool_id, tool_record_id, record_data, display_data


def _parse_tool_content(content):
    """Return (tool_id, tool_record_id, record data, display data) without changing the message."""
    if isinstance(content, list):
        parts = [_parse_tool_content(part) for part in content]
        if len(parts) == 1:
            return parts[0]
        tool_id = next((part[0] for part in parts if part[0]), None)
        tool_record_id = next((part[1] for part in parts if part[1]), None)
        return tool_id, tool_record_id, [part[2] for part in parts], [part[3] for part in parts]

    if isinstance(content, str):
        try:
            content = json.loads(content)
        except (TypeError, ValueError):
            return None, None, content, content
    else:
        content = deepcopy(content)

    if not isinstance(content, dict):
        return None, None, content, content

    tool_id = content.pop("tool_id", None)
    tool_record_id = content.pop("tool_record_id", None)
    text = content.get("text")
    if isinstance(text, str) and content.get("type") in (None, "text"):
        try:
            output = json.loads(text)
        except (TypeError, ValueError):
            output = text
        if isinstance(output, dict):
            tool_id = output.pop("tool_id", None) or tool_id
            tool_record_id = output.pop("tool_record_id", None) or tool_record_id
        return tool_id, tool_record_id, content, output
    return tool_id, tool_record_id, content, content


_TOOL_MESSAGE_ID_FIELDS = ("tool_id", "tool_record_id")


def strip_tool_message_ids(content):
    """返回剔除执行详情 id 后的副本，用于提交给大模型。

    tool_id/tool_record_id 只用于前端按本次调用查询工具执行详情，但自定义工具经沙箱 MCP
    返回时会被包成 {"result": ..., "tool_id": ...} 一并写进 ToolMessage.content，LangGraph
    用同一条消息再次请求模型时就会把它发给模型（既浪费 token 又可能被伪造）。这里只处理发给
    模型的副本，原始 content 不动，落库与展示仍保留 id。
    """
    if isinstance(content, list):
        return [strip_tool_message_ids(part) for part in content]
    if isinstance(content, dict):
        cleaned = {k: v for k, v in content.items() if k not in _TOOL_MESSAGE_ID_FIELDS}
        # text 内容块的正文本身可能是嵌套 JSON，继续剔除其中同名字段
        if cleaned.get("type") == "text" and isinstance(cleaned.get("text"), str):
            cleaned["text"] = strip_tool_message_ids(cleaned["text"])
        return cleaned
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except (TypeError, ValueError):
            return content
        if not isinstance(parsed, (dict, list)):
            return content
        cleaned = strip_tool_message_ids(parsed)
        # 未命中时保持原字符串，不重新序列化改变格式
        return content if cleaned == parsed else json.dumps(cleaned, ensure_ascii=False)
    return content


def _unwrap_single_result(content):
    """工具结果是只含一个 result 键的对象时，直接取 result 的值。"""
    parsed = content
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except (TypeError, ValueError):
            return content
    if isinstance(parsed, dict) and len(parsed) == 1 and "result" in parsed:
        inner = parsed["result"]
        if isinstance(inner, str):
            return inner
        return json.dumps(inner, ensure_ascii=False)
    return content


def simplify_tool_message_content(content):
    """精简工具执行结果：在拿到 ToolMessage 时即调用，同时用于落库卡片与发给大模型。

    1) content 是只含一个 text 块的数组时，直接用该 text 字符串作为 content；
    2) 执行结果为对象且有且仅有一个 result 属性时，直接取 result 的值作为执行结果。
    两者可叠加：先拆单 text 数组得到正文，再拆其中的 {"result": ...} 包装。
    """
    if isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict):
        block = content[0]
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            content = block["text"]
    return _unwrap_single_result(content)


def _tool_result_for_display(content, media=False):
    """Keep media metadata in text cards; retain binary payloads only in the original/record."""
    if isinstance(content, list):
        return [_tool_result_for_display(part, media) for part in content]
    if isinstance(content, dict):
        media = media or content.get("type") in (
            "image", "image_url", "audio", "input_audio", "video", "file", "resource", "base64"
        )
        return {
            key: (
                "[base64 omitted]"
                if media and key in {"data", "base64", "blob"} and isinstance(value, str)
                else _tool_result_for_display(value, media)
            )
            for key, value in content.items()
        }
    if isinstance(content, str) and content.startswith("data:") and ";base64," in content:
        return content.split(";base64,", 1)[0] + ";base64,[omitted]"
    return content


# 全局单例事件循环
_global_loop = None
_loop_thread = None
_loop_lock = threading.Lock()


def get_global_loop():
    """获取全局共享的事件循环"""
    global _global_loop, _loop_thread

    with _loop_lock:
        if _global_loop is None:
            _global_loop = asyncio.new_event_loop()
            # 设置较大的默认线程池，避免同步I/O阻塞事件循环
            _default_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=get_env_int('ASYNC_LOOP_MAX_WORKERS', 20, 50),
                thread_name_prefix="AsyncLoopWorker"
            )
            _global_loop.set_default_executor(_default_executor)

            def run_forever():
                asyncio.set_event_loop(_global_loop)
                _global_loop.run_forever()

            _loop_thread = threading.Thread(target=run_forever, daemon=True, name="GlobalAsyncLoop")
            _loop_thread.start()

    return _global_loop


def _extract_tool_id(raw_id):
    """从 raw_id 中提取最后一个符合 call_... 模式的 id，若无匹配则返回原值或 None"""
    if not raw_id:
        return None
    if not isinstance(raw_id, str):
        raw_id = str(raw_id)

    s = raw_id
    prefix = "call_"
    positions = [m.start() for m in re.finditer(re.escape(prefix), s)]
    if not positions:
        return raw_id

    # 取最后一个前缀位置，截到下一个前缀或结尾
    start = positions[-1]
    end = len(s)
    for pos in positions:
        if pos > start:
            end = pos
            break

    tool_id = s[start:end]
    return tool_id or raw_id


async def _initialize_skills(mcp_servers, temp_dir) -> SandboxMCPBackend:
    skills_dir = os.path.join(temp_dir, "skills")
    mcp_config = dict(mcp_servers)  # Preserve server-generated InternalMCPConfig objects.
    if "skills" in mcp_config:
        skill_file_items = mcp_config.pop("skills")
        # 批量查询技能文件，避免循环内逐个查询（N+1）
        skill_file_ids = [file_id for file_id in
                          {normalize_uuid(skill_file.get("file_id")) for skill_file in skill_file_items} if file_id]
        skill_file_map = {}
        if skill_file_ids:
            skill_file_map = await sync_to_async(
                lambda: {str(f.id): f for f in QuerySet(File).filter(id__in=skill_file_ids)}
            )()
        for skill_file in skill_file_items:
            file = skill_file_map.get(normalize_uuid(skill_file.get("file_id")))
            if not file:
                continue
            # get_bytes 可能也涉及 IO，也用 sync_to_async 包装
            file_bytes = await sync_to_async(file.get_bytes)()
            params = skill_file.get("params", {})
            with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zip_ref:
                members = [m for m in zip_ref.namelist() if not m.startswith("__MACOSX/") and "__MACOSX" not in m]
                for member in members:
                    if ".." in member or member.startswith("/"):
                        raise ValueError(f"非法路径: {member}")
                zip_ref.extractall(skills_dir, members=members)

                # 获取技能解压后的顶级目录名
                top_level_dirs = set()
                for member in members:
                    parts = member.split("/")
                    if parts[0]:
                        top_level_dirs.add(parts[0])

                # 将 params 写入每个顶级目录下的 .env 文件
                if params:
                    env_lines = []
                    for key, value in params.items():
                        # 对含空格或特殊字符的值加引号
                        env_lines.append(f"{key}={value}")
                    env_content = "\n".join(env_lines) + "\n"
                    for top_dir in top_level_dirs:
                        env_path = os.path.join(skills_dir, top_dir, ".env")
                        with open(env_path, "w", encoding="utf-8") as f:
                            f.write(env_content)

        # 使用异步子进程替代 os.system 避免阻塞事件循环
        try:
            proc = await asyncio.create_subprocess_exec(
                'chmod', '-R', 'g+rx', temp_dir,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
        except Exception as e:
            maxkb_logger.warning(f"chmod '{temp_dir}' failed: {e}")

    return SandboxMCPBackend(mcp_config)


# general-purpose 子智能体与待办清单只能按 harness profile 的 provider key 关闭，记录已注册的
# provider，避免每次对话都重复注册（重复注册会走一遍 merge 并打日志）。
_gp_subagent_disabled_providers = set()

# deepagents 的 create_deep_agent(tools=...) 是叠加语义：内置的待办/文件系统/命令行工具永远会被
# 注入，MaxKB 无法通过 tools 参数去掉它们。AI 对话节点只调用 MaxKB 自己挂载的工具，这些内置工具
# 既不会执行本地命令也用不上，却要在每一轮对话里把 schema 和用法说明一并发给模型。
# 其中 read_file / execute 是技能（skills）加载 SKILL.md 及其脚本所需，仅在配置了技能时保留。
_deep_agent_excluded_tools = frozenset({
    "write_todos", "ls", "glob", "grep", "write_file", "edit_file", "execute", "read_file",
})
_skill_required_tools = frozenset({"read_file", "execute"})

# deepagents 拼装 system prompt 时会固定追加两类与 AI 对话无关的说明：BASE_AGENT_PROMPT（子智能体那套
# 工作方式）与 FilesystemMiddleware 的文件系统/命令行用法。create_deep_agent 没有关闭它们的入口
# （FilesystemMiddleware 支持 system_prompt 覆盖，但主智能体的实例由 deepagents 内部构造，不可替换），
# 因此只能在模型调用前按段落特征裁掉。第二列是该段落随哪个内置工具注入，工具被保留时说明也要保留。
_deep_agent_prompt_signatures = (
    ("You are a deep agent", None),
    ("## Following Conventions", "read_file"),
    ("## Filesystem Tools", "read_file"),
    ("## Large Tool Results", "read_file"),
    ("## Execute Tool", "execute"),
)


def _strip_deep_agent_prompt(text: str, signatures: tuple[str, ...]) -> str:
    """从 system prompt 里裁掉 deepagents 追加的说明段落。

    节点自己的提示词可能被拼在同一文本开头，所以按最早出现的特征位置截断，而不是整段丢弃。

    :param text: 待裁剪的文本
    :param signatures: 本次对话需要裁掉的段落特征
    :return: 裁剪后的文本
    """
    cut = len(text)
    for signature in signatures:
        index = text.find(signature)
        if index != -1:
            cut = min(cut, index)
    return text[:cut].rstrip()


def _tool_name(tool) -> str | None:
    """取工具名，兼容 BaseTool 实例与 dict 两种形式。

    :param tool: 待取名的工具
    :return: 工具名，取不到时返回 None
    """
    if isinstance(tool, dict):
        name = (tool.get("function") or {}).get("name") or tool.get("name")
        return name if isinstance(name, str) else None
    name = getattr(tool, "name", None)
    return name if isinstance(name, str) else None


class _BuiltinToolFilterMiddleware(AgentMiddleware):
    """在模型调用前剔除 deepagents 注入的内置工具及其使用说明。

    profile 的 excluded_tools 是全局注册且按并集合并的，无法随“本次对话是否配置了技能”变化，
    因此用一个用户态 middleware 按请求过滤 request.tools（与 deepagents 内部实现一致，放在工具
    注入类 middleware 之后执行）。

    工具被剔除后，FilesystemMiddleware 仍会把对应的用法说明发给模型（它的拼装发生在本 middleware
    之前，看不到过滤后的工具列表），所以这里同步裁掉提示词段落。
    """

    def __init__(self, excluded: frozenset[str]) -> None:
        super().__init__()
        self._excluded = excluded
        self._signatures = tuple(
            heading for heading, owner in _deep_agent_prompt_signatures if owner is None or owner in excluded
        )

    def _filter(self, request):
        if not self._excluded:
            return request
        request = request.override(tools=[tool for tool in request.tools if _tool_name(tool) not in self._excluded])
        return self._trim_system_prompt(request)

    def _trim_system_prompt(self, request):
        """逐内容块裁掉 deepagents 的说明，保留节点提示词与其他类型的内容块。

        :param request: 已过滤工具后的模型请求
        :return: 同步裁减 system prompt 后的模型请求
        """
        system = request.system_message
        if system is None or not self._signatures:
            return request
        trimmed, changed = [], False
        for block in system.content_blocks:
            if block.get("type") != "text":
                trimmed.append(block)
                continue
            text = _strip_deep_agent_prompt(block.get("text", "") or "", self._signatures)
            if text != block.get("text", ""):
                changed = True
            if text:
                # 保留 cache_control 等前置 middleware 已打的标记，只替换文本
                trimmed.append({**block, "text": text})
        if not changed:
            return request
        # 只剩一段纯文本时还原成字符串，不必给模型一个单元素内容块列表
        content = trimmed[0]["text"] if len(trimmed) == 1 and trimmed[0].get("type") == "text" else trimmed
        return request.override(system_message=system.model_copy(update={"content": content}))

    def wrap_model_call(self, request, handler):
        """同步过滤后交给下层。

        :param request: 模型请求
        :param handler: 下层 handler
        :return: 模型响应
        """
        return handler(self._filter(request))

    async def awrap_model_call(self, request, handler):
        """异步过滤后交给下层。

        :param request: 模型请求
        :param handler: 下层 handler
        :return: 模型响应
        """
        return await handler(self._filter(request))


class _ToolMessageIdScrubMiddleware(AgentMiddleware):
    """提交给大模型前剔除工具返回里的执行详情 id（tool_id/tool_record_id）。

    与内置工具过滤分开：自定义工具经沙箱 MCP 会把 tool_id 写进 ToolMessage.content，
    LangGraph 用同一条消息再次请求模型时就会带上它。这里只改发给模型的消息副本，
    原始 ToolMessage 仍完整落库、供前端查询执行详情。
    """

    def _scrub(self, request):
        changed = False
        messages = []
        for message in request.messages:
            if isinstance(message, ToolMessage):
                content = strip_tool_message_ids(message.content)
                if content != message.content:
                    messages.append(message.model_copy(update={"content": content}))
                    changed = True
                    continue
            messages.append(message)
        return request.override(messages=messages) if changed else request

    def wrap_model_call(self, request, handler):
        """同步剪裁后交给下层。

        :param request: 模型请求
        :param handler: 下层 handler
        :return: 模型响应
        """
        return handler(self._scrub(request))

    async def awrap_model_call(self, request, handler):
        """异步剪裁后交给下层。

        :param request: 模型请求
        :param handler: 下层 handler
        :return: 模型响应
        """
        return await handler(self._scrub(request))


def _response_has_tool_calls(response):
    """判断一次模型调用返回是否产生了工具调用（用于确认强制 tool_choice 是否真命中工具）。

    兼容 handler 返回 ModelResponse（取 .result）或直接返回 AIMessage 两种形式。

    :param response: 模型调用返回对象
    :return: bool
    """
    result = getattr(response, "result", None)
    if result is None:
        result = [response]
    return any(getattr(message, "tool_calls", None) for message in result or [])


class _ForceToolChoiceFirstTurnMiddleware(AgentMiddleware):
    """首轮对话首次大模型调用强制命中一个工具，其余调用完全按自然顺序正常执行。

    本次节点执行的首次模型调用：把 tool_choice 置为 ``self._tool_choice``（required/any），强制
    模型先调一个工具。若强制请求报错（部分网关不支持），降级为不传 tool_choice 重试一次，不因新
    开关把原本可用的对话打挂。工具结果返回后的后续调用不再传 tool_choice，消息顺序也完全交由
    LangGraph 的自然顺序（不做任何重排），避免反复强制调用工具而无法正常作答。

    中间件实例随每次节点执行新建，状态天然从首次开始；且仅在“首轮”由节点层创建。
    ``stat`` 为节点层传入的可变字典，用于回写本次是否真的强制命中工具，供执行详情展示。
    """

    def __init__(self, tool_choice="required", stat=None) -> None:
        super().__init__()
        self._tool_choice = tool_choice
        self._forced = False
        self._stat = stat if isinstance(stat, dict) else None

    def wrap_model_call(self, request, handler):
        """同步：首次强制 tool_choice（失败降级重试），之后完全按自然顺序交给下层。

        :param request: 模型请求
        :param handler: 下层 handler
        :return: 模型响应
        """
        if self._forced:
            return handler(request)
        self._forced = True
        if not request.tools or not self._tool_choice:
            return handler(request)
        if self._stat is not None:
            self._stat["tool_choice"] = self._tool_choice
            self._stat["applied"] = True
        try:
            response = handler(request.override(tool_choice=self._tool_choice))
        except Exception as e:
            if self._stat is not None:
                self._stat["failed"] = True
            maxkb_logger.warning(
                "Force tool_choice=%r failed, retrying without it: %s", self._tool_choice, e, exc_info=True
            )
            return handler(request)
        if self._stat is not None and _response_has_tool_calls(response):
            self._stat["forced_tool_call"] = True
        return response

    async def awrap_model_call(self, request, handler):
        """异步：首次强制 tool_choice（失败降级重试），之后完全按自然顺序交给下层。

        :param request: 模型请求
        :param handler: 下层 handler
        :return: 模型响应
        """
        if self._forced:
            return await handler(request)
        self._forced = True
        if not request.tools or not self._tool_choice:
            return await handler(request)
        if self._stat is not None:
            self._stat["tool_choice"] = self._tool_choice
            self._stat["applied"] = True
        try:
            response = await handler(request.override(tool_choice=self._tool_choice))
        except Exception as e:
            if self._stat is not None:
                self._stat["failed"] = True
            maxkb_logger.warning(
                "Force tool_choice=%r failed, retrying without it: %s", self._tool_choice, e, exc_info=True
            )
            return await handler(request)
        if self._stat is not None and _response_has_tool_calls(response):
            self._stat["forced_tool_call"] = True
        return response


def _resolve_force_tool_choice(chat_model):
    """按聊天模型协议解析强制工具调用应使用的 tool_choice 取值。

    - OpenAI 兼容（含 qwen/deepseek 等走 ChatOpenAI 的厂商）：``required``。
    - Anthropic / Google(Gemini) / AWS Bedrock：``any``。这些协议只接受 any/auto 等取值（会把
      其他字符串当成工具名），故用 any 强制。
    - 其余/未知：按 OpenAI 兼容处理返回 ``required``，若模型实际不支持会在中间件里降级重试。

    :param chat_model: 本次对话使用的聊天模型实例
    :return: tool_choice 取值字符串
    """
    try:
        provider = ((chat_model._get_ls_params() or {}).get("ls_provider") or "").lower()
    except Exception:
        provider = ""
    module = (type(chat_model).__module__ or "").lower()
    if any(k in provider or k in module for k in ("anthropic", "bedrock", "amazon")):
        return "any"
    if any(k in provider or k in module for k in ("google", "genai", "gemini")):
        return "any"
    return "required"


def _apply_deep_agent_profile(chat_model) -> None:
    """关闭 deepagents 自动追加的 general-purpose 子智能体与待办清单，避免浪费输入 token。

    MaxKB 不通过 task 工具调度子智能体，也不需要在对话里维护 todo 列表，但 create_deep_agent 默认
    总会追加一个 general-purpose 子智能体和 write_todos 工具，连带把对应的 schema 与提示词一起发给
    模型。这两项只能通过 harness profile 关闭，而 profile 按 provider 维度查找，因此这里沿用
    deepagents 解析预置模型实例的方式取出 provider 后注册一次。取不到 provider 时跳过裁剪，
    保持 deepagents 默认行为。

    :param chat_model: 本次对话使用的聊天模型实例
    """
    try:
        # 与 deepagents.profiles.harness 的 provider 推导保持一致
        provider = (chat_model._get_ls_params() or {}).get("ls_provider")
    except Exception:
        return
    if not provider or provider in _gp_subagent_disabled_providers:
        return
    try:
        register_harness_profile(
            provider,
            HarnessProfile(
                general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
                # 非必需 middleware，剔除后可连带去掉 write_todos 的提示词段落
                excluded_middleware={"TodoListMiddleware"},
            ),
        )
        _gp_subagent_disabled_providers.add(provider)
    except Exception:
        maxkb_logger.warning("Failed to register harness profile for provider %s", provider, exc_info=True)


def _extract_usage_tokens(usage):
    """从模型返回的 usage 中提取本轮调用的输入/输出 token 消耗。

    只采用模型真实返回的 usage，不做分词器估算；拿不到或全为 0 时返回 None，
    该批工具不展示也不累计 token 消耗。

    :param usage: 本轮模型调用的 usage_metadata（可能为 None）
    :return: {"in": 输入 token, "out": 输出 token}，无真实 usage 时为 None
    """
    if not usage:
        return None
    try:
        input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
    except (TypeError, ValueError):
        return None
    if input_tokens <= 0 and output_tokens <= 0:
        return None
    return {"in": max(input_tokens, 0), "out": max(output_tokens, 0)}


def get_message_io_tokens(message):
    """从模型返回的消息对象读取真实 usage 的输入/输出 token。

    token 消耗一律以大模型返回的 usage 为准，绝不做基于文本内容的分词估算。
    依次尝试 ``message.usage_metadata``（LangChain 归一化）与
    ``message.response_metadata`` 里的 ``token_usage``/``usage``（厂商原始报文），
    都拿不到时返回 ``(0, 0)``——宁可少计也不虚构。

    :param message: AIMessage / AIMessageChunk 等模型返回对象（可能为 None）
    :return: (输入 token, 输出 token)
    """
    if message is None:
        return 0, 0
    usage = getattr(message, "usage_metadata", None)
    if not usage:
        response_metadata = getattr(message, "response_metadata", None) or {}
        usage = response_metadata.get("token_usage") or response_metadata.get("usage")
    tokens = _extract_usage_tokens(usage)
    if not tokens:
        return 0, 0
    return tokens.get("in", 0), tokens.get("out", 0)


def reduce_message_io_tokens(*messages):
    """把多条模型返回消息的真实 usage 相加，得到累计的输入/输出 token。

    用于多轮工具调用等一次节点内发生多次模型调用的场景，逐次读取真实 usage
    再累加，避免只统计最后一次调用而丢失前面几轮（如生成工具参数）的消耗。

    :param messages: 各次模型调用返回的消息对象
    :return: (累计输入 token, 累计输出 token)
    """
    total_in = 0
    total_out = 0
    for message in messages:
        io_in, io_out = get_message_io_tokens(message)
        total_in += io_in
        total_out += io_out
    return total_in, total_out


def _real_mcp_error(exc: BaseException) -> BaseException:
    """摊平 anyio TaskGroup 的 ExceptionGroup，取最内层的真实异常。

    MCP 建连失败常被包成 “unhandled errors in a TaskGroup (1 sub-exception)”，
    不把子异常取出来就看不到真正的失败原因（拒绝连接/404/超时/对端关闭）。
    """
    depth = 0
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions and depth < 10:
        exc = exc.exceptions[0]
        depth += 1
    return exc


async def _yield_mcp_response(
    chat_model,
    system_prompt,
    message_list,
    mcp_servers,
    mcp_output_enable=True,
    tool_init_params=None,
    source_id=None,
    source_type=None,
    temp_dir=None,
    chat_id=None,
    extra_tools=None,
    force_tool_choice_first=False,
    force_tool_stat=None,
):
    if tool_init_params is None:
        tool_init_params = {}
    tools = None
    try:
        checkpointer = MemorySaver()
        # 只有真正配置了技能工具才挂载 skills：/skills 为空目录时，deepagents 仍会注入
        # 一整段技能用法说明（实测约 460 tokens），对没有技能的对话纯属浪费。
        # _initialize_skills 会在自己的副本里弹出该 key，因此需在调用前判断。
        skills = ["/skills"] if (mcp_servers or {}).get("skills") else None
        _apply_deep_agent_profile(chat_model)
        mcp_backend = await _initialize_skills(mcp_servers, temp_dir)
        # 逐服务加载工具：某个 MCP 服务连不上/中途断开时，报错能直接定位到具体服务名，
        # 也便于区分“建连/列工具失败”和“工具调用中途断连”两类问题
        tools = []
        for server_name in mcp_backend.connections:
            try:
                tools.extend(await mcp_backend.get_tools(server_name=server_name))
            except Exception as e:
                cfg = mcp_backend.connections.get(server_name) or {}
                url = cfg.get("url") if isinstance(cfg, dict) else None
                real_error = _real_mcp_error(e)
                detail = (
                    f"{type(real_error).__name__}: {real_error}"
                    if real_error is e
                    else f"{type(e).__name__} -> {type(real_error).__name__}: {real_error}"
                )
                raise RuntimeError(
                    f"MCP server [{server_name}] failed to connect/list tools: {detail}"
                    + (f" (url: {url})" if url else "")
                ) from None
        for tool in tools:
            tool.handle_tool_error = True
        if extra_tools:
            for tool in extra_tools:
                tools.append(tool)
        # 未配置技能时连 read_file / execute 一起剔除；挂载的工具名优先，避免同名时被误删
        excluded_tools = (
            _deep_agent_excluded_tools if skills is None else (_deep_agent_excluded_tools - _skill_required_tools)
        ) - {name for name in (getattr(tool, "name", None) for tool in tools) if name}
        # 内置工具过滤、消息剪裁在前，首轮强制工具调用中间件放在最后，确保其看到的是过滤后的最终工具列表
        middlewares = [_BuiltinToolFilterMiddleware(excluded=excluded_tools), _ToolMessageIdScrubMiddleware()]
        if force_tool_choice_first:
            force_tool_choice = _resolve_force_tool_choice(chat_model)
            middlewares.append(
                _ForceToolChoiceFirstTurnMiddleware(tool_choice=force_tool_choice, stat=force_tool_stat)
            )

        agent = create_deep_agent(
            model=chat_model,
            backend=SandboxShellBackend(root_dir=temp_dir, virtual_mode=True),
            skills=skills,
            tools=tools,
            middleware=middlewares,
            system_prompt=system_prompt,
            interrupt_on={"write_file": False, "read_file": False, "edit_file": False},
            checkpointer=checkpointer,
        )
        recursion_limit = int(CONFIG.get("LANGCHAIN_GRAPH_RECURSION_LIMIT", "100"))
        response = agent.astream(
            {"messages": message_list},
            config={"recursion_limit": recursion_limit, "configurable": {"thread_id": chat_id}},
            stream_mode="messages",
        )

        tool_calls_info = {}  # tool_id -> {'name': ..., 'input': ..., 'start_time': ...}
        # key(index/id) -> {'id': ..., 'name': ..., 'arguments': ...}
        _tool_fragments = {}
        # 当前轮模型调用的真实 token 消耗：按轮累加各 usage 块。部分协议/网关会把一次调用的
        # usage 拆在多个 chunk 里分次下发（如先 input 后 output、或分两段），只有累加才等于
        # 本轮真实用量；节点总量的合计也是同样累加语义，两者保持一致。
        current_round_usage = {"in": 0, "out": 0}
        # 本轮已完成工具调用解析，待首个 ToolMessage 到达时从累加值取输入/输出消耗
        pending_batch_marker = False
        # 工具调用生成轮次号：每批（同一次模型回复）递增，写入卡片供历史还原时切轮
        tool_calls_round = 0

        def _merge_arguments(entry, part_args):
            # A header-only tool delta may omit arguments or send null. It adds
            # no JSON fragment; serializing None would prepend "null" to the args.
            if part_args is None:
                return
            if not isinstance(part_args, str):
                try:
                    part_args = json.dumps(part_args, ensure_ascii=False)
                except Exception:
                    part_args = str(part_args) if part_args else ""
            if not part_args:
                return

            # Some providers first emit placeholder args like "{}" and then
            # stream the real JSON fragments via later chunks. Prefer fragments.
            if entry["arguments"] in ("{}", "[]") and part_args.startswith("{"):
                entry["arguments"] = part_args
                return

            if entry["arguments"]:
                try:
                    existing_obj = json.loads(entry["arguments"])
                    new_obj = json.loads(part_args)
                    if isinstance(existing_obj, dict) and isinstance(new_obj, dict):
                        merged = {**existing_obj, **new_obj}
                        entry["arguments"] = json.dumps(merged, ensure_ascii=False)
                    else:
                        entry["arguments"] += part_args
                except (json.JSONDecodeError, ValueError):
                    entry["arguments"] += part_args
            else:
                entry["arguments"] = part_args

        def _get_fragment_key(idx, raw_id):
            if idx is not None:
                return f"idx:{idx}"
            if raw_id and str(raw_id).strip():
                return f"id:{_extract_tool_id(str(raw_id).strip())}"
            return None

        def _upsert_fragment(key, raw_id, func_name, part_args):
            if key is None:
                return
            entry = _tool_fragments.setdefault(key, {"id": "", "name": "", "arguments": ""})

            if raw_id and str(raw_id).strip():
                new_id = str(raw_id).strip()
                if entry.get("completed") and entry.get("id") and entry["id"] != new_id:
                    maxkb_logger.debug(f"Resetting completed fragment {key}: old ID {entry['id']} -> new ID {new_id}")
                    entry.clear()
                    entry.update({"id": "", "name": "", "arguments": ""})
                entry["id"] = new_id

            if func_name:
                entry["name"] = func_name

            _merge_arguments(entry, part_args)

        async for chunk in response:
            # DeepAgents' internal summary call streams from the same model node.
            # Filter its source metadata before collecting tool fragments or yielding
            # content/reasoning; matching answer text or node names is not reliable.
            if chunk[1].get("lc_source") == "summarization":
                continue
            if isinstance(chunk[0], AIMessageChunk):
                # 本轮 token 消耗按块累加（usage 可能被拆在多个 chunk，覆盖最后一个会少计）
                chunk_usage = getattr(chunk[0], "usage_metadata", None)
                if not chunk_usage:
                    chunk_metadata = getattr(chunk[0], "response_metadata", None) or {}
                    chunk_usage = chunk_metadata.get("token_usage") or chunk_metadata.get("usage")
                if chunk_usage:
                    usage_tokens = _extract_usage_tokens(chunk_usage)
                    if usage_tokens:
                        current_round_usage["in"] += usage_tokens["in"]
                        current_round_usage["out"] += usage_tokens["out"]
                # ----------------------------------------------------------------
                # 1. 从 tool_call_chunks 中聚合工具调用片段
                #    (qwen/OpenAI streaming 通过 tool_call_chunks 传递，
                #     additional_kwargs['tool_calls'] 在流式时通常为空)
                # ----------------------------------------------------------------
                for tc_chunk in chunk[0].tool_call_chunks or []:
                    raw_id = tc_chunk.get("id")
                    key = _get_fragment_key(tc_chunk.get("index"), raw_id)
                    _upsert_fragment(key, raw_id, tc_chunk.get("name"), tc_chunk.get("args", ""))

                # ----------------------------------------------------------------
                # 1.1 兼容部分模型将工具调用放在 chunk.tool_calls，且 tool_call_chunks
                #     的 index 为空（例如 ollama/qwen）
                # ----------------------------------------------------------------
                has_tool_call_chunks = bool(chunk[0].tool_call_chunks)
                for tool_call in chunk[0].tool_calls or []:
                    raw_id = tool_call.get("id")
                    part_args = tool_call.get("args", "")
                    # qwen-plus often emits {} here as a placeholder while
                    # the real args are split in tool_call_chunks/invalid_tool_calls.
                    if has_tool_call_chunks and (part_args == "" or part_args == {} or part_args == []):
                        part_args = ""
                    key = _get_fragment_key(tool_call.get("index"), raw_id)
                    _upsert_fragment(key, raw_id, tool_call.get("name"), part_args)

                # ----------------------------------------------------------------
                # 1.2 兼容 invalid_tool_calls 分片（部分模型会把中间 JSON 片段放这里）
                # ----------------------------------------------------------------
                for invalid_tool_call in chunk[0].invalid_tool_calls or []:
                    raw_id = invalid_tool_call.get("id")
                    key = _get_fragment_key(invalid_tool_call.get("index"), raw_id)
                    _upsert_fragment(key, raw_id, invalid_tool_call.get("name"), invalid_tool_call.get("args", ""))

                # ----------------------------------------------------------------
                # 2. 兼容 additional_kwargs['tool_calls'] 方式（旧格式/非流式情况）
                # ----------------------------------------------------------------
                legacy_tool_calls = chunk[0].additional_kwargs.get("tool_calls", [])
                for tool_call in legacy_tool_calls:
                    raw_id = tool_call.get("id")
                    func = tool_call.get("function", {})
                    if isinstance(func, dict):
                        func_name = func.get("name")
                        part_args = func.get("arguments", "")
                    else:
                        func_name = tool_call.get("name")
                        part_args = tool_call.get("arguments", "")
                    key = _get_fragment_key(tool_call.get("index"), raw_id)
                    _upsert_fragment(key, raw_id, func_name, part_args)

                # ----------------------------------------------------------------
                # 3. 检测工具调用结束，更新 tool_calls_info
                # ----------------------------------------------------------------
                is_finish_chunk = (
                    chunk[0].response_metadata.get("finish_reason") == "tool_calls" or chunk[0].chunk_position == "last"
                )

                if is_finish_chunk:
                    # 在 finish chunk 时，将所有未完成的 fragment 标记完成并更新 tool_calls_info
                    maxkb_logger.debug(f"Processing finish chunk. Tool fragments: {_tool_fragments}")
                    batch_entries = []
                    for idx, entry in _tool_fragments.items():
                        if entry.get("completed"):
                            maxkb_logger.debug(f"Skipping fragment {idx}: already completed")
                            continue
                        if not entry.get("id"):
                            maxkb_logger.debug(f"Skipping fragment {idx}: missing id. Fragment: {entry}")
                            continue
                        if not entry.get("arguments"):
                            # LangChain treats an empty argument stream as {}. An
                            # empty ID alias must not overwrite the indexed result.
                            if entry["id"] in tool_calls_info:
                                entry["completed"] = True
                                continue
                            entry["arguments"] = "{}"

                        if not entry.get("completed") and entry.get("id") and entry.get("arguments"):
                            try:
                                parsed_args = json.loads(entry["arguments"])
                                filtered_args = (
                                    {k: v for k, v in parsed_args.items() if k not in tool_init_params}
                                    if tool_init_params
                                    else parsed_args
                                )
                                normalized_id = _extract_tool_id(entry["id"])
                                info = {
                                    "name": entry["name"],
                                    "input": json.dumps(filtered_args, ensure_ascii=False),
                                    "start_time": time.time(),
                                    # 乐观记为下一轮：本批确有调用时循环后计数器才递增，同批卡片同号
                                    "round": tool_calls_round + 1,
                                }
                                tool_calls_info[entry["id"]] = info
                                if normalized_id and normalized_id != entry["id"]:
                                    tool_calls_info[normalized_id] = info
                                entry["completed"] = True
                                batch_entries.append(entry)
                                maxkb_logger.debug(f"Added tool call {entry['id']} to tool_calls_info")
                            except (json.JSONDecodeError, ValueError) as e:
                                # JSON parsing failed, but still add to tool_calls_info with raw arguments
                                # to prevent "Tool ID not found" errors when ToolMessage arrives
                                maxkb_logger.warning(
                                    f"Failed to parse tool arguments at finish for tool {entry.get('id', 'unknown')}: "
                                    f"{entry['arguments']}, error: {e}. Using raw arguments."
                                )
                                normalized_id = _extract_tool_id(entry["id"])
                                info = {
                                    "name": entry["name"],
                                    # Use raw arguments
                                    "input": entry["arguments"],
                                    "start_time": time.time(),
                                    "round": tool_calls_round + 1,
                                }
                                tool_calls_info[entry["id"]] = info
                                if normalized_id and normalized_id != entry["id"]:
                                    tool_calls_info[normalized_id] = info
                                entry["completed"] = True
                                batch_entries.append(entry)

                    # 本轮确实完成了新的工具调用，标记待结算；真实 usage 可能在 finish 块
                    # 之后的末尾块才到达，故延迟到本批第一个 ToolMessage 出现时再提取
                    if batch_entries:
                        tool_calls_round += 1
                        pending_batch_marker = True

                # ----------------------------------------------------------------
                # 4. 修复 tool_call_chunks 中的空 id（回填已知 id）
                # ----------------------------------------------------------------
                if chunk[0].tool_call_chunks:
                    for tc_chunk in chunk[0].tool_call_chunks:
                        key = _get_fragment_key(tc_chunk.get("index"), tc_chunk.get("id"))
                        if key is not None:
                            frag = _tool_fragments.get(key)
                            if frag and frag.get("id") and not tc_chunk.get("id"):
                                tc_chunk["id"] = frag["id"]

                # ----------------------------------------------------------------
                # 5. 修复 additional_kwargs['tool_calls']（兼容旧格式）
                #    仅在 finish chunk 时写入完整参数，避免污染中间 chunk 的
                #    additional_kwargs（中间 chunk 会被 ainvoke 累积，如果写入
                #    不完整 JSON 会导致下一轮 API 调用出现 arguments 非 JSON 格式错误）
                # ----------------------------------------------------------------
                if legacy_tool_calls and is_finish_chunk:
                    fixed_tool_calls = []
                    for tool_call in legacy_tool_calls:
                        key = _get_fragment_key(tool_call.get("index"), tool_call.get("id"))
                        frag = _tool_fragments.get(key) if key is not None else None
                        tc = dict(tool_call)
                        if frag and frag.get("id") and not tc.get("id"):
                            tc["id"] = frag["id"]
                        if frag and isinstance(tc.get("function"), dict):
                            tc["function"] = dict(tc["function"])
                            if frag.get("completed"):
                                tc["function"]["arguments"] = frag["arguments"]
                        fixed_tool_calls.append(tc)
                    chunk[0].additional_kwargs["tool_calls"] = fixed_tool_calls

                yield chunk[0]

            if mcp_output_enable and isinstance(chunk[0], ToolMessage):
                tool_id = chunk[0].tool_call_id
                normalized_tool_id = _extract_tool_id(tool_id)
                tool_info = tool_calls_info.get(tool_id) or tool_calls_info.get(normalized_tool_id)
                display_message = chunk[0]

                if tool_info:
                    tool_lib_id, tool_record_id, record_result, _tool_result = _parse_tool_result(
                        chunk[0].content, getattr(chunk[0], "artifact", None)
                    )
                    # 拿到工具结果即精简，不再交给中间件后置处理：剔除执行详情 id、把只含单个
                    # text 块的数组拆成字符串、把有且仅有一个 result 键的对象拆成 result 值。就地
                    # 写回 ToolMessage.content，使 LangGraph 后续模型调用与卡片落库都用精简后的内容。
                    simplified_result = simplify_tool_message_content(strip_tool_message_ids(chunk[0].content))
                    if simplified_result != chunk[0].content:
                        chunk[0].content = simplified_result
                    run_time = time.time() - tool_info.get('start_time', time.time())
                    if tool_lib_id:
                        try:
                            await save_tool_record(tool_lib_id, tool_info, record_result, source_id, source_type, run_time)
                        except Exception:
                            maxkb_logger.warning("Failed to save tool record for %s", tool_lib_id, exc_info=True)
                    # 每批工具只在第一个工具上结算：工具必然在该轮模型流（含 usage 块）
                    # 结束后才执行，此时本轮累加值已是本轮真实用量；无 usage 则不展示也不累计
                    batch_args_tokens = None
                    if pending_batch_marker:
                        if current_round_usage["in"] or current_round_usage["out"]:
                            batch_args_tokens = dict(current_round_usage)
                        pending_batch_marker = False
                        current_round_usage = {"in": 0, "out": 0}
                    content = generate_tool_message_complete(
                        tool_info.get("icon", ""),
                        tool_info["name"],
                        tool_info["input"],
                        _tool_result_for_display(simplified_result),
                        run_time,
                        tool_lib_id,
                        tool_record_id,
                        batch_args_tokens,
                        tool_call_id=tool_id,
                        tool_calls_round=tool_info.get("round"),
                    )
                    # LangGraph streams the same ToolMessage used by subsequent model calls.
                    display_message = chunk[0].model_copy(deep=True, update={"content": content})
                    if batch_args_tokens and (batch_args_tokens.get("in") or batch_args_tokens.get("out")):
                        # 随消息透传，供节点分别累计本轮生成工具参数的输入/输出 token 消耗
                        display_message.additional_kwargs["tool_args_tokens"] = batch_args_tokens
                else:
                    maxkb_logger.warning(
                        f"Tool ID {tool_id} not found in tool_calls_info. "
                        f"Normalized Tool ID: {normalized_tool_id}. "
                        f"Available IDs: {list(tool_calls_info.keys())}. "
                        f"Tool fragments at this point: {_tool_fragments}"
                    )

                yield display_message

    except ExceptionGroup as eg:

        def get_real_error(exc):
            if isinstance(exc, ExceptionGroup):
                return get_real_error(exc.exceptions[0])
            return exc

        real_error = get_real_error(eg)
        error_msg = f"{type(real_error).__name__}: {str(real_error)}"

        maxkb_logger.error(f"""mcp error: {error_msg}
chat_model: {chat_model}
system_prompt: {system_prompt}
message_list: {message_list}
mcp_servers: {mcp_servers}
tools: {tools}
tool_init_params: {tool_init_params},
chat_id: {chat_id}""")

        raise RuntimeError(error_msg) from None

    except Exception as e:
        error_msg = f"{type(e).__name__}: {str(e)}"

        maxkb_logger.error(f"""mcp failed: {error_msg}
chat_model: {chat_model}
system_prompt: {system_prompt}
message_list: {message_list}
mcp_servers: {mcp_servers}
tools: {tools}
tool_init_params: {tool_init_params}
chat_id: {chat_id}
error: {e}""", exc_info=True)

        raise RuntimeError(error_msg) from None


async def save_tool_record(tool_id, tool_info, tool_result, source_id, source_type, run_time):
    from django.db import close_old_connections
    await sync_to_async(close_old_connections)()
    tool = await sync_to_async(lambda: QuerySet(Tool).filter(id=tool_id).first())()
    if tool is None:
        maxkb_logger.warning(f"save_tool_record: tool {tool_id} not found, skipping record")
        return
    tool_info["icon"] = tool.icon
    if tool.tool_type == ToolType.WORKFLOW:
        # 工作流工具在内部工作流执行完成时，已由 ToolWorkflowPostHandler 落库一条含 details 的完整执行记录
        # （内部工作流是同步执行的，一定先于 ToolMessage 处理完成）；此处再保存会产生一条 meta.input 为 JSON
        # 字符串且无执行详情的重复降级记录（#7053），直接跳过。函数库等其他类型工具仍需要这条记录。
        return
    tool_record = ToolRecord(
        id=uuid.uuid7(),
        workspace_id=tool.workspace_id,
        tool_id=tool_id,
        source_type=source_type,
        source_id=source_id,
        meta={"input": tool_info["input"], "output": tool_result},
        state=State.SUCCESS,
        run_time=run_time,
    )
    await sync_to_async(tool_record.save)()


def mcp_response_generator(
    chat_model,
    system_prompt,
    message_list,
    mcp_servers,
    mcp_output_enable=True,
    tool_init_params=None,
    source_id=None,
    source_type=None,
    chat_id=None,
    extra_tools=None,
    force_tool_choice_first=False,
    force_tool_stat=None,
):
    """使用全局事件循环，不创建新实例"""
    if tool_init_params is None:
        tool_init_params = {}
    result_queue = queue.Queue(maxsize=100)
    loop = get_global_loop()  # 使用共享循环
    # 创建临时文件夹
    if chat_id:
        temp_dir = os.path.join("/tmp", chat_id)
    else:
        temp_dir = os.path.join("/tmp", str(uuid.uuid7()))
    skills_dir = os.path.join(temp_dir, "skills")
    os.makedirs(skills_dir, exist_ok=True)

    # print(f"Initializing skills in temporary directory: {skills_dir}")

    mcp_timeout = int(CONFIG.get("MCP_TOOL_CALL_TIMEOUT_SECONDS", "300"))
    cancelled = False

    async def _run():
        try:
            async_gen = _yield_mcp_response(
                chat_model,
                system_prompt,
                message_list,
                mcp_servers,
                mcp_output_enable,
                tool_init_params,
                source_id,
                source_type,
                temp_dir,
                chat_id,
                extra_tools,
                force_tool_choice_first,
                force_tool_stat,
            )
            async for chunk in async_gen:
                if cancelled:
                    break
                try:
                    result_queue.put(("data", chunk), timeout=60)
                except queue.Full as e:
                    maxkb_logger.error(f"Consumer stopped reading, abort the async task: {e}", exc_info=True)
                    result_queue.put(("error", e), timeout=60)
                    break
        except Exception as e:
            maxkb_logger.error(f"Exception: {e}", exc_info=True)
            if not cancelled:
                result_queue.put(("error", e), timeout=60)
        finally:
            if not cancelled:
                result_queue.put(("done", None), timeout=60)

    try:
        # 使用全局事件循环，在全局循环中调度任务
        future = asyncio.run_coroutine_threadsafe(_run(), loop)

        while True:
            try:
                msg_type, data = result_queue.get(timeout=mcp_timeout)
            except queue.Empty:
                future.cancel()
                maxkb_logger.error(f"mcp_response_generator: queue timeout ({mcp_timeout}s), forcing cleanup")
                raise RuntimeError(
                    _("MCP tool call timed out after {seconds} seconds.").format(seconds=mcp_timeout)
                )
            if msg_type == "done":
                break
            if msg_type == "error":
                raise data
            if not _loop_thread or not _loop_thread.is_alive():
                future.cancel()
                raise RuntimeError(
                    _("MCP async event loop thread is not alive. Please retry.")
                )
            yield data
    except GeneratorExit:
        maxkb_logger.debug("mcp_response_generator: consumer disconnected, cleaning up")
        raise
    finally:
        # 确保无论生成器是否被完全消费，都清理资源
        cancelled = True
        shutil.rmtree(temp_dir, ignore_errors=True)


async def anext_async(agen):
    return await agen.__anext__()


def _get_node_model_id(node, model_field, mode_field):
    """节点为 default/reference 模式时不返回节点内 model_id(运行时才解析,避免脏映射)。"""
    node_data = (node.get("properties") or {}).get("node_data") or {}
    if node_data.get(mode_field) in ("default", "reference"):
        return None
    return node_data.get(model_field)


# base-node 三类模型:mode 判定与 validate_workflow_default_models/get_base_node_model 保持一致
# (stt/长期记忆用 'default'/'reference',tts 用大写 'DEFAULT'/'BROWSER')
_base_node_model_specs = (
    ("stt_model_id_type", ("default", "reference"), "stt_model_enable", "stt_model_id"),
    ("tts_type", ("DEFAULT", "BROWSER"), "tts_model_enable", "tts_model_id"),
    ("long_term_model_id_type", ("default", "reference"), "long_term_enable", "long_term_model_id"),
)


def _get_base_node_model_ids(node):
    """返回 base-node node_data 中实际自定义的 STT/TTS/长期记忆 model_id(default/BROWSER 时运行时解析,不映射)。"""
    node_data = (node.get("properties") or {}).get("node_data") or {}
    model_ids = []
    for mode_field, skip_modes, enable_field, model_field in _base_node_model_specs:
        if node_data.get(enable_field) and node_data.get(mode_field) not in skip_modes:
            if node_data.get(model_field):
                model_ids.append(node_data.get(model_field))
    return model_ids


target_source_node_mapping = {
    "TOOL": {
        "tool-lib-node": lambda n: [n.get("properties").get("node_data").get("tool_lib_id")],
        "ai-chat-node": lambda n: [
            *(n.get("properties").get("node_data").get("mcp_tool_ids") or []),
            *(n.get("properties").get("node_data").get("tool_ids") or []),
            *(n.get("properties").get("node_data").get("skill_tool_ids") or []),
        ],
        "mcp-node": lambda n: [n.get("properties").get("node_data").get("mcp_tool_id")],
        "tool-workflow-lib-node": lambda n: [n.get("properties").get("node_data").get("tool_lib_id")],
    },
    "MODEL": {
        "ai-chat-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "question-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "speech-to-text-node": lambda n: [v for v in [_get_node_model_id(n, 'stt_model_id', 'stt_model_id_type')] if v],
        "text-to-speech-node": lambda n: [v for v in [_get_node_model_id(n, 'tts_model_id', 'tts_model_id_type')] if v],
        "image-to-video-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "image-generate-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "intent-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "image-understand-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "parameter-extraction-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "video-understand-node": lambda n: [v for v in [_get_node_model_id(n, 'model_id', 'model_id_type')] if v],
        "reranker-node": lambda n: [v for v in [_get_node_model_id(n, 'reranker_model_id', 'reranker_model_id_type')] if v],
        "base-node": _get_base_node_model_ids,
    },
    "KNOWLEDGE": {
        "search-knowledge-node": lambda n: n.get("properties").get("node_data").get("knowledge_id_list"),
        "search-document-node": lambda n: n.get("properties").get("node_data").get("knowledge_id_list"),
    },
    "APPLICATION": {
        "application-node": lambda n: [n.get("properties").get("node_data").get("application_id")],
        "ai-chat-node": lambda n: [*(n.get("properties").get("node_data").get("application_ids") or [])],
    },
}


def get_node_handle_callback(source_type, source_id):
    def node_handle_callback(node):
        from system_manage.models.resource_mapping import ResourceMapping

        response = []
        for key, value in target_source_node_mapping.items():
            if node.get("type") in value:
                call = value.get(node.get("type"))
                target_source_id_list = call(node)
                for target_source_id in target_source_id_list:
                    if target_source_id:
                        response.append(
                            ResourceMapping(
                                source_type=source_type,
                                target_type=key,
                                source_id=source_id,
                                target_id=target_source_id,
                            )
                        )
        return response

    return node_handle_callback


def get_workflow_resource(workflow, node_handle):
    response = []
    if "nodes" in workflow:
        for node in workflow.get("nodes"):
            rs = node_handle(node)
            if rs:
                for r in rs:
                    response.append(r)
            if node.get("type") == "loop-node":
                r = get_workflow_resource(node.get("properties", {}).get("node_data", {}).get("loop_body"), node_handle)
                for rn in r:
                    response.append(rn)
        return list({(str(item.target_type) + str(item.target_id)): item for item in response}.values())
    return []


application_instance_field_call_dict = {
    "TOOL": [
        lambda instance: instance.mcp_tool_ids or [],
        lambda instance: instance.skill_tool_ids or [],
        lambda instance: instance.tool_ids or [],
    ],
    "APPLICATION": [
        lambda instance: instance.application_ids or [],
    ],
    "MODEL": [
        lambda instance: [instance.model_id] if instance.model_id else [],
        lambda instance: [instance.long_term_model_id] if instance.long_term_model_id else [],
        lambda instance: [instance.tts_model_id] if instance.tts_model_id else [],
        lambda instance: [instance.stt_model_id] if instance.stt_model_id else [],
        lambda instance: [v.get('model_id') for v in (instance.default_model_setting or {}).values() if (v or {}).get('model_id')],
    ],
}
knowledge_instance_field_call_dict = {
    "MODEL": [lambda instance: [instance.embedding_model_id] if instance.embedding_model_id else []],
}


def get_instance_resource(instance, source_type, source_id, instance_field_call_dict):
    response = []
    from system_manage.models.resource_mapping import ResourceMapping

    for target_type, call_list in instance_field_call_dict.items():
        target_id_list = reduce(lambda x, y: [*x, *y], [call(instance) for call in call_list], [])
        if target_id_list:
            for target_id in target_id_list:
                response.append(
                    ResourceMapping(
                        source_type=source_type, target_type=target_type, source_id=source_id, target_id=target_id
                    )
                )
    return response


def append_default_model_mapping(instance_mapping, default_model_setting, source_type, source_id):
    """把 default_model_setting 各类别 model_id 追加为 MODEL 资源映射(方案A),返回追加后的列表。"""
    from system_manage.models.resource_mapping import ResourceMapping, ResourceType

    for value in (default_model_setting or {}).values():
        model_id = (value or {}).get('model_id')
        if model_id:
            instance_mapping.append(
                ResourceMapping(
                    source_type=source_type, target_type=ResourceType.MODEL,
                    source_id=str(source_id), target_id=model_id,
                )
            )
    return instance_mapping


def save_workflow_mapping(workflow, source_type, source_id, other_resource_mapping=None):
    if not other_resource_mapping:
        other_resource_mapping = []
    from django.db.models import QuerySet
    from system_manage.models.resource_mapping import ResourceMapping

    QuerySet(ResourceMapping).filter(source_type=source_type, source_id=source_id).delete()
    resource_mapping_list = get_workflow_resource(workflow, get_node_handle_callback(source_type, source_id))
    resource_mapping_list += other_resource_mapping
    if resource_mapping_list:
        QuerySet(ResourceMapping).bulk_create(
            {(str(item.target_type) + str(item.target_id)): item for item in resource_mapping_list}.values()
        )


def get_tool_id_list(workflow, with_deep=False):
    from tools.models import ToolType, ToolWorkflow

    _result = []
    for node in workflow.get("nodes", []):
        if node.get("type") == "tool-lib-node":
            tool_id = node.get("properties", {}).get("node_data", {}).get("tool_lib_id")
            if tool_id:
                _result.append(tool_id)
        elif node.get("type") == "loop-node":
            r = get_tool_id_list(node.get("properties", {}).get("node_data", {}).get("loop_body", {}))
            for item in r:
                _result.append(item)
        elif node.get("type") == "tool-workflow-lib-node":
            tool_id = node.get("properties", {}).get("node_data", {}).get("tool_lib_id")
            if tool_id:
                _result.append(tool_id)
        elif node.get("type") == "ai-chat-node":
            node_data = node.get("properties", {}).get("node_data", {})
            mcp_tool_ids = node_data.get("mcp_tool_ids") or []
            skill_tool_ids = node_data.get("skill_tool_ids") or []
            tool_ids = node_data.get("tool_ids") or []
            for _id in mcp_tool_ids + tool_ids + skill_tool_ids:
                _result.append(_id)
        elif node.get("type") == "mcp-node":
            mcp_tool_id = node.get("properties", {}).get("node_data", {}).get("mcp_tool_id")
            if mcp_tool_id:
                _result.append(mcp_tool_id)
    if with_deep:
        workflow_list = QuerySet(Tool).filter(id__in=_result, tool_type=ToolType.WORKFLOW)
        tool_work_flow_list = QuerySet(ToolWorkflow).filter(tool_id__in=[wl.id for wl in workflow_list])
        for tool_work_flow in tool_work_flow_list:
            child_tool_id_list = get_child_tool_id_list(tool_work_flow.work_flow, [])
            for c in child_tool_id_list:
                _result.append(c)
    return _result


def get_child_tool_id_list(work_flow, response):
    from tools.models import ToolType, ToolWorkflow

    tool_id_list = get_tool_id_list(work_flow, False)
    tool_id_list = [tool_id for tool_id in tool_id_list if len([r for r in response if r == tool_id]) == 0]
    tool_list = []
    if len(tool_id_list) > 0:
        tool_list = QuerySet(Tool).filter(id__in=tool_id_list).exclude(scope=ToolScope.SHARED)
        work_flow_tools = [tool for tool in tool_list if tool.tool_type == ToolType.WORKFLOW]
        if len(work_flow_tools) > 0:
            work_flow_tool_dict = {
                tw.tool_id: tw for tw in QuerySet(ToolWorkflow).filter(tool_id__in=[t.id for t in work_flow_tools])
            }
            for tool in tool_list:
                response.append(str(tool.id))
                if tool.tool_type == ToolType.WORKFLOW:
                    get_child_tool_id_list(work_flow_tool_dict.get(tool.id).work_flow, response)
        else:
            for tool in tool_list:
                response.append(str(tool.id))
    return response


def get_type(_type: str):
    if _type == "float":
        return float
    if _type == "string":
        return str
    if _type == "int":
        return int
    if _type == "dict":
        return dict
    if _type == "array":
        return list
    if _type == "boolean":
        return bool
    return object


# 参数维护界面只有基础类型，数组元素类型未知，不如直接产出干净的 JSON Schema：
# 经 pydantic 动态建模会给可选参数额外注入 default=null、给裸 list 注入 items={} 等冗余属性，
# 这些既浪费 token 又可能误导大模型（StructuredTool 支持 dict 形式的 args_schema）
_json_schema_type_map = {
    "float": "number",
    "string": "string",
    "int": "integer",
    "dict": "object",
    "array": "array",
    "boolean": "boolean",
}


def get_field_description(field):
    """取工具维护的参数描述：优先 desc，其次 TooltipLabel(label.attrs.tooltip)；实际数据很多工具把参数说明填在「名称」(label) 里，desc 为空时用 label 文本兜底。"""
    desc = field.get("desc")
    if desc:
        return desc
    label = field.get("label")
    if isinstance(label, dict):
        tooltip = (label.get("attrs") or {}).get("tooltip")
        if tooltip:
            return tooltip
        label = label.get("label")
    if isinstance(label, str) and label.strip():
        return label
    return None


def get_workflow_args(tool, qv):
    for node in qv.work_flow.get("nodes"):
        if node.get("type") == "tool-base-node":
            input_field_list = node.get("properties").get("user_input_field_list") or []
            properties = {}
            required = []
            for field in input_field_list:
                field_name = field.get("field")
                if not field_name:
                    continue
                schema = {}
                json_type = _json_schema_type_map.get(field.get("type"))
                if json_type:
                    schema["type"] = json_type
                description = get_field_description(field)
                if description:
                    schema["description"] = description
                properties[field_name] = schema
                if field.get("is_required") or field.get("required"):
                    required.append(field_name)
            args_schema = {"type": "object", "properties": properties}
            if required:
                args_schema["required"] = required
            return args_schema

    return {"type": "object", "properties": {}}


def get_workflow_func(source_type, source_id, tool, qv, workspace_id, user_id=None):
    tool_id = tool.id

    def inner(**kwargs):
        from application.flow.tool_workflow_manage import ToolWorkflowManage

        # 执行记录id按每次调用生成：闭包每次节点执行只生成一个的话，同一次对话内多次调用同一个工作流工具
        # 会共用同一条 tool_record，后一次覆盖前一次，前端点开的执行详情不是本次调用的内容
        tool_record_id = str(uuid.uuid7())
        took_execute = ToolExecute(tool_id, tool_record_id, workspace_id, source_type, source_id, False)
        work_flow_manage = ToolWorkflowManage(
            Workflow.new_instance(qv.work_flow, WorkflowMode.TOOL),
            {
                "chat_record_id": tool_record_id,
                "tool_id": tool_id,
                "stream": True,
                "workspace_id": workspace_id,
                "user_id": user_id,
                **kwargs,
                "default_model_setting": qv.default_model_setting,
            },
            ToolWorkflowPostHandler(took_execute, tool_id),
            is_the_task_interrupted=lambda: False,
            child_node=None,
            start_node_id=None,
            start_node_data=None,
            chat_record=None,
        )
        res = work_flow_manage.run()
        for r in res:
            pass
        result0 = dict(work_flow_manage.out_context)
        # tool_id/tool_record_id 只用于前端按本次调用查询执行详情，写进 content 会随 ToolMessage
        # 一起提交给大模型（模型既浪费 token 又可能伪造），因此放到 artifact 里旁路传递
        return result0, {"tool_id": str(tool_id), "tool_record_id": tool_record_id}

    return inner


def get_tools(source_type, source_id, tool_workflow_ids, workspace_id, user_id=None):
    tools = QuerySet(Tool).filter(
        id__in=tool_workflow_ids, is_active=True, tool_type=ToolType.WORKFLOW, workspace_id=workspace_id
    )
    latest_subquery = ToolWorkflowVersion.objects.filter(tool_id=OuterRef("tool_id")).order_by("-create_time")

    qs = ToolWorkflowVersion.objects.filter(
        tool_id__in=[t.id for t in tools], id=Subquery(latest_subquery.values("id")[:1])
    )
    qd = {q.tool_id: q for q in qs}
    results = []
    for tool in tools:
        qv = qd.get(tool.id)
        func = get_workflow_func(source_type, source_id, tool, qv, workspace_id, user_id=user_id)
        args = get_workflow_args(tool, qv)
        tool = StructuredTool.from_function(
            func=func,
            name=tool.name,
            description=tool.desc,
            args_schema=args,
            response_format="content_and_artifact",
        )
        results.append(tool)

    return results
