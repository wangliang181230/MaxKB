# coding=utf-8
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from typing import Dict, Optional, Any, Iterator, cast, Union, Sequence, Callable, Mapping, AsyncIterator

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import BaseMessage, get_buffer_string, BaseMessageChunk, HumanMessageChunk, AIMessageChunk, \
    SystemMessageChunk, FunctionMessageChunk, ChatMessageChunk
from langchain_core.messages.ai import UsageMetadata
from langchain_core.messages.tool import tool_call_chunk, ToolMessageChunk
from langchain_core.outputs import ChatGenerationChunk, ChatGeneration
from langchain_core.runnables import RunnableConfig, ensure_config
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langchain_openai.chat_models.base import _create_usage_metadata
from requests.exceptions import ReadTimeout

from common.config.tokenizer_manage_config import TokenizerManage
from common.utils.logger import maxkb_logger
from maxkb.const import CONFIG


def custom_get_token_ids(text: str):
    tokenizer = TokenizerManage.get_tokenizer()
    return tokenizer.encode(text)


# 一次接口调用的入参和出参需要合并成一条日志，但请求体在调用栈内部才构造出来，模型实例又会被并发
# 复用，因此用 ContextVar 暂存（线程与 async 任务各自独立，不会串号）。
_llm_request_payload: ContextVar = ContextVar("llm_request_payload", default=None)


def _is_llm_io_log_enabled() -> bool:
    """是否需要打印大模型接口的原始报文。

    默认跟随 DEBUG：开发环境打开，生产环境关闭。需要单独控制时设置环境变量
    MAXKB_LOG_LLM_IO=False 或 MAXKB_LOG_LLM_IO=True。
    """
    value = CONFIG.get("LOG_LLM_IO")
    if value is None:
        value = CONFIG.get("DEBUG", False)
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _to_json(obj) -> str:
    """转 JSON 文本，不可序列化对象降级为字符串，保证不影响正常调用。"""
    try:
        return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False)
    except Exception:
        return str(obj)


def _to_api_message(message) -> dict:
    """把 LangChain 消息还原成接口里的 message 结构。"""
    role_map = {"system": "system", "human": "user", "ai": "assistant", "tool": "tool"}
    api_message = {
        "role": role_map.get(getattr(message, "type", ""), "assistant"),
        "content": getattr(message, "content", ""),
    }
    additional_kwargs = getattr(message, "additional_kwargs", None) or {}
    if additional_kwargs.get("reasoning_content"):
        api_message["reasoning_content"] = additional_kwargs["reasoning_content"]
    tool_calls = [
        {
            "id": tool_call.get("id"),
            "type": "function",
            "function": {
                "name": tool_call.get("name"),
                "arguments": _to_json(tool_call.get("args") or {}),
            },
        }
        for tool_call in (getattr(message, "tool_calls", None) or [])
    ]
    # 流式拼接出的工具参数不是合法 JSON 时 LangChain 会放到 invalid_tool_calls，保留原始片段
    tool_calls += [
        {
            "id": tool_call.get("id"),
            "type": "function",
            "function": {
                "name": tool_call.get("name"),
                "arguments": tool_call.get("args"),
            },
        }
        for tool_call in (getattr(message, "invalid_tool_calls", None) or [])
    ]
    if tool_calls:
        api_message["tool_calls"] = tool_calls
    return api_message


def _to_api_response(message, extra_metadata: Optional[Mapping[str, Any]] = None) -> dict:
    """由响应消息与调用元信息构造接口出参结构。"""
    metadata = {**(extra_metadata or {}), **(getattr(message, "response_metadata", None) or {})}
    # token_usage 是厂商原样返回的字段名（prompt_tokens/completion_tokens），usage_metadata 是
    # LangChain 归一化后的结果，优先保留厂商报文。
    usage = metadata.get("token_usage") or getattr(message, "usage_metadata", None)
    return {
        "id": metadata.get("id") or getattr(message, "id", None),
        "model": metadata.get("model_name") or metadata.get("model"),
        "choices": [
            {
                "index": 0,
                "message": _to_api_message(message),
                "finish_reason": metadata.get("finish_reason"),
            }
        ],
        "usage": usage,
    }


def _convert_delta_to_message_chunk(
        _dict: Mapping[str, Any], default_class: type[BaseMessageChunk]
) -> BaseMessageChunk:
    """Convert to a LangChain message chunk."""
    id_ = _dict.get("id")
    role = cast(str, _dict.get("role"))
    content = cast(str, _dict.get("content") or "")
    additional_kwargs: dict = {}
    if reasoning := _dict.get('reasoning_content') or _dict.get('reasoning'):
        additional_kwargs['reasoning_content'] = reasoning
    if _dict.get("function_call"):
        function_call = dict(_dict["function_call"])
        if "name" in function_call and function_call["name"] is None:
            function_call["name"] = ""
        additional_kwargs["function_call"] = function_call
    tool_call_chunks = []
    if raw_tool_calls := _dict.get("tool_calls"):
        try:
            tool_call_chunks = [
                tool_call_chunk(
                    name=rtc["function"].get("name"),
                    args=rtc["function"].get("arguments"),
                    id=rtc.get("id"),
                    index=rtc["index"],
                )
                for rtc in raw_tool_calls
            ]
        except KeyError:
            pass

    if role == "user" or default_class == HumanMessageChunk:
        return HumanMessageChunk(content=content, id=id_)
    if role == "assistant" or default_class == AIMessageChunk:
        return AIMessageChunk(
            content=content,
            additional_kwargs=additional_kwargs,
            id=id_,
            tool_call_chunks=tool_call_chunks,  # type: ignore[arg-type]
        )
    if role in ("system", "developer") or default_class == SystemMessageChunk:
        if role == "developer":
            additional_kwargs = {"__openai_role__": "developer"}
        else:
            additional_kwargs = {}
        return SystemMessageChunk(
            content=content, id=id_, additional_kwargs=additional_kwargs
        )
    if role == "function" or default_class == FunctionMessageChunk:
        return FunctionMessageChunk(content=content, name=_dict["name"], id=id_)
    if role == "tool" or default_class == ToolMessageChunk:
        return ToolMessageChunk(
            content=content, tool_call_id=_dict["tool_call_id"], id=id_
        )
    if role or default_class == ChatMessageChunk:
        return ChatMessageChunk(content=content, role=role, id=id_)
    return default_class(content=content, id=id_)  # type: ignore[call-arg]


class BaseChatOpenAI(ChatOpenAI):
    usage_metadata: dict = {}
    custom_get_token_ids = custom_get_token_ids

    def get_last_generation_info(self) -> Optional[Dict[str, Any]]:
        return self.usage_metadata

    def get_num_tokens_from_messages(
            self,
            messages: list[BaseMessage],
            tools: Optional[
                Sequence[Union[dict[str, Any], type, Callable, BaseTool]]
            ] = None,
            timeout: Optional[float] = 0.5,
    ) -> int:
        if self.usage_metadata is None or self.usage_metadata == {}:

            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(super().get_num_tokens_from_messages, messages, tools)
                try:
                    response = future.result(timeout=timeout)
                    maxkb_logger.info("请求成功（未超时）")
                    return response
                except Exception as e:
                    if isinstance(e, ReadTimeout):
                        raise  # 继续抛出
                    else:
                        tokenizer = TokenizerManage.get_tokenizer()
                        return sum([len(tokenizer.encode(get_buffer_string([m]))) for m in messages])

        return self.usage_metadata.get('input_tokens', self.usage_metadata.get('prompt_tokens', 0))

    def get_num_tokens(self, text: str) -> int:
        if self.usage_metadata is None or self.usage_metadata == {}:
            try:
                return super().get_num_tokens(text)
            except Exception as e:
                tokenizer = TokenizerManage.get_tokenizer()
                return len(tokenizer.encode(text))
        return self.get_last_generation_info().get('output_tokens',
                                                   self.get_last_generation_info().get('completion_tokens', 0))

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: Optional[list[str]] = None, **kwargs: Any
    ) -> dict:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        # 这里拿到的就是发给接口的完整 body：model、messages（含 system prompt）、tools 的 JSON schema
        # 以及 temperature 等全部推理参数。
        if _is_llm_io_log_enabled():
            _llm_request_payload.set(payload)
        return payload

    def _log_llm_io(self, message, extra_metadata: Optional[Mapping[str, Any]] = None) -> None:
        """一次接口调用的完整入参 JSON 与完整出参 JSON 合成一条日志输出。"""
        payload = _llm_request_payload.get()
        if payload is None:
            return
        _llm_request_payload.set(None)
        try:
            maxkb_logger.info(
                "\n"
                ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>\n"
                "LLM api io\n"
                "Request:  ==========================================\n"
                f"{_to_json(payload)}\n"
                "Response: ==========================================\n"
                f"{_to_json(_to_api_response(message, extra_metadata))}\n"
                "<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<\n"
                "\n\n\n"
            )
        except Exception:
            maxkb_logger.debug("Failed to log llm api io", exc_info=True)

    def _generate(self, *args: Any, **kwargs: Any):
        result = super()._generate(*args, **kwargs)
        if result.generations:
            generation = result.generations[0]
            self._log_llm_io(generation.message, {**(result.llm_output or {}), **(generation.generation_info or {})})
        return result

    async def _agenerate(self, *args: Any, **kwargs: Any):
        result = await super()._agenerate(*args, **kwargs)
        if result.generations:
            generation = result.generations[0]
            self._log_llm_io(generation.message, {**(result.llm_output or {}), **(generation.generation_info or {})})
        return result

    def _stream(self, *args: Any, **kwargs: Any) -> Iterator[ChatGenerationChunk]:
        log_io = _is_llm_io_log_enabled()
        accumulated = None
        generation_info = None
        for chunk in super()._stream(*args, **kwargs):
            if chunk.message.usage_metadata is not None:
                self.usage_metadata = chunk.message.usage_metadata
            if log_io:
                generation_info = chunk.generation_info or generation_info
                try:
                    accumulated = chunk.message if accumulated is None else accumulated + chunk.message
                except Exception:
                    accumulated = chunk.message
            yield chunk
        if accumulated is not None:
            self._log_llm_io(accumulated, generation_info)

    async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[ChatGenerationChunk]:
        log_io = _is_llm_io_log_enabled()
        accumulated = None
        generation_info = None
        async for chunk in super()._astream(*args, **kwargs):
            if chunk.message.usage_metadata is not None:
                self.usage_metadata = chunk.message.usage_metadata
            if log_io:
                generation_info = chunk.generation_info or generation_info
                try:
                    accumulated = chunk.message if accumulated is None else accumulated + chunk.message
                except Exception:
                    accumulated = chunk.message
            yield chunk
        if accumulated is not None:
            self._log_llm_io(accumulated, generation_info)

    def _convert_chunk_to_generation_chunk(
            self,
            chunk: dict,
            default_chunk_class: type,
            base_generation_info: dict | None,
    ) -> ChatGenerationChunk | None:
        if chunk.get("type") == "content.delta":  # From beta.chat.completions.stream
            return None
        token_usage = chunk.get("usage")
        choices = (
                chunk.get("choices", [])
                # From beta.chat.completions.stream
                or chunk.get("chunk", {}).get("choices", [])
        )

        usage_metadata: UsageMetadata | None = (
            _create_usage_metadata(token_usage, chunk.get("service_tier"))
            if token_usage
            else None
        )
        if len(choices) == 0:
            # logprobs is implicitly None
            generation_chunk = ChatGenerationChunk(
                message=default_chunk_class(content="", usage_metadata=usage_metadata),
                generation_info=base_generation_info,
            )
            if self.output_version == "v1":
                generation_chunk.message.content = []
                generation_chunk.message.response_metadata["output_version"] = "v1"

            return generation_chunk

        choice = choices[0]
        if choice["delta"] is None:
            return None

        message_chunk = _convert_delta_to_message_chunk(
            choice["delta"], default_chunk_class
        )
        generation_info = {**base_generation_info} if base_generation_info else {}

        if finish_reason := choice.get("finish_reason"):
            generation_info["finish_reason"] = finish_reason
            if model_name := chunk.get("model"):
                generation_info["model_name"] = model_name
            if system_fingerprint := chunk.get("system_fingerprint"):
                generation_info["system_fingerprint"] = system_fingerprint
            if service_tier := chunk.get("service_tier"):
                generation_info["service_tier"] = service_tier

        logprobs = choice.get("logprobs")
        if logprobs:
            generation_info["logprobs"] = logprobs

        if usage_metadata and isinstance(message_chunk, AIMessageChunk):
            message_chunk.usage_metadata = usage_metadata

        message_chunk.response_metadata["model_provider"] = "openai"
        return ChatGenerationChunk(
            message=message_chunk, generation_info=generation_info or None
        )

    def invoke(
            self,
            input: LanguageModelInput,
            config: Optional[RunnableConfig] = None,
            *,
            stop: Optional[list[str]] = None,
            **kwargs: Any,
    ) -> BaseMessage:
        config = ensure_config(config)
        chat_result = cast(
            "ChatGeneration",
            self.generate_prompt(
                [self._convert_input(input)],
                stop=stop,
                callbacks=config.get("callbacks"),
                tags=config.get("tags"),
                metadata=config.get("metadata"),
                run_name=config.get("run_name"),
                run_id=config.pop("run_id", None),
                **kwargs,
            ).generations[0][0],

        ).message

        self.usage_metadata = chat_result.response_metadata[
            'token_usage'] if 'token_usage' in chat_result.response_metadata else chat_result.usage_metadata
        return chat_result

    def upload_file_and_get_url(self, file_stream, file_name):
        """上传文件并获取文件URL"""
        base64_video = base64.b64encode(file_stream).decode("utf-8")
        video_format = get_video_format(file_name)
        return f'data:{video_format};base64,{base64_video}'


def get_video_format(file_name):
    extension = file_name.split('.')[-1].lower()
    format_map = {
        'mp4': 'video/mp4',
        'avi': 'video/avi',
        'mov': 'video/mov',
        'wmv': 'video/x-ms-wmv'
    }
    return format_map.get(extension, 'video/mp4')
