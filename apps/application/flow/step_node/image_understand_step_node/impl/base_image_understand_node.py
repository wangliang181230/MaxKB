# coding=utf-8
import base64
import time
from functools import reduce
from imghdr import what
from typing import List, Dict

from django.db import connection
from django.db.models import QuerySet
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, AIMessage
from django.utils.translation import gettext_lazy as _
from application.flow.i_step_node import NodeResult, INode
from application.flow.step_node.image_understand_step_node.i_image_understand_node import IImageUnderstandNode
from application.flow.tools import Reasoning, get_message_io_tokens, expand_tool_calls_messages, model_supports_tool_call, build_response_format
from common.utils.common import normalize_uuid
from knowledge.models import File
from models_provider.tools import get_model_instance_by_model_workspace_id


def _write_context(node_variable: Dict, workflow_variable: Dict, node: INode, workflow, answer: str,
                   reasoning_content: str, io_tokens: tuple = None):
    # 只从大模型返回的真实 usage 取输入/输出 token，不做内容分词估算；拿不到则为 0
    message_tokens, answer_tokens = io_tokens or (0, 0)
    node.context['message_tokens'] = message_tokens
    node.context['answer_tokens'] = answer_tokens
    node.context['answer'] = answer
    node.context['history_message'] = node_variable['history_message']
    node.context['question'] = node_variable['question']
    node.context['run_time'] = time.time() - node.context['start_time']
    node.context['reasoning_content'] = reasoning_content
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
    response = node_variable.get('result')
    answer = ''
    reasoning_content = ''
    model_setting = node.context.get('model_setting',
                                     {'reasoning_content_enable': False, 'reasoning_content_end': '</think>',
                                      'reasoning_content_start': '<think>'})
    reasoning = Reasoning(model_setting.get('reasoning_content_start', '<think>'),
                          model_setting.get('reasoning_content_end', '</think>'))
    response_reasoning_content = False
    # 节点总量：累加流中每一个块的真实 usage。部分协议/网关会把一次调用的 usage 拆在多个块里
    # 分次下发（如先 input 后 output），只取最后一个非空块会漏计，逐个累加才等于真实用量。
    total_in = 0
    total_out = 0
    # 结构化输出时，展示层的回答包一层 markdown json 代码块，前端按代码块渲染；
    # 节点上下文与聊天记录里的 answer 仍是原始 JSON，下游引用、二次解析不受影响
    is_json_markdown = node.context.get('response_format_type') in ('json_object', 'json_schema')
    # 首个回答分片到达时才补开围栏，避免思考阶段先渲染出一个空代码块
    markdown_opened = False

    for chunk in response:
        if workflow.is_the_task_interrupted():
            break

        chunk_in, chunk_out = get_message_io_tokens(chunk)
        total_in += chunk_in
        total_out += chunk_out

        # 处理 reasoning content
        reasoning_chunk = reasoning.get_reasoning_content(chunk)
        content_chunk = reasoning_chunk.get('content')
        if 'reasoning_content' in chunk.additional_kwargs:
            response_reasoning_content = True
            reasoning_content_chunk = chunk.additional_kwargs.get('reasoning_content', '')
        else:
            reasoning_content_chunk = reasoning_chunk.get('reasoning_content')

        answer += content_chunk
        if reasoning_content_chunk is None:
            reasoning_content_chunk = ''
        reasoning_content += reasoning_content_chunk

        # 围栏必须拼在真正输出的第一段正文之前：判定要用即将 yield 的文本本身，不能只看
        # content_chunk——模型不输出思考标签时，首片正文的 content_chunk 还是空的（思考
        # 标签未定型），那样第一段正文会先输出，```json 被插进 JSON 中间。
        # 已经确认进入思考阶段的分片（content_chunk 为空）仍然跳过，围栏等正文开始再补开。
        # 处理 chunk.content 为 list 的情况
        if isinstance(chunk.content, list):
            texts = [chunk_item.get("text", "") for chunk_item in chunk.content]
        else:
            texts = [chunk.content or ""]
        reasoning_started = reasoning.reasoning_content_is_start
        for text in texts:
            if is_json_markdown and not markdown_opened and text and (content_chunk or not reasoning_started):
                markdown_opened = True
                yield {'content': '```json\n', 'reasoning_content': ''}
            yield {'content': text,
                   'reasoning_content': reasoning_content_chunk if model_setting.get('reasoning_content_enable',
                                                                                     False) else ''}

    reasoning_chunk = reasoning.get_end_reasoning_content()
    answer += reasoning_chunk.get('content')
    reasoning_content_chunk = ""
    if not response_reasoning_content:
        reasoning_content_chunk = reasoning_chunk.get(
            'reasoning_content')
    yield {'content': reasoning_chunk.get('content'),
           'reasoning_content': reasoning_content_chunk if model_setting.get('reasoning_content_enable',
                                                                             False) else ''}
    if markdown_opened:
        yield {'content': '\n```', 'reasoning_content': ''}
    _write_context(node_variable, workflow_variable, node, workflow, answer, reasoning_content, (total_in, total_out))


def write_context(node_variable: Dict, workflow_variable: Dict, node: INode, workflow):
    """
    写入上下文数据
    @param node_variable:      节点数据
    @param workflow_variable:  全局数据
    @param node:               节点实例对象
    @param workflow:           工作流管理器
    """
    response = node_variable.get('result')
    model_setting = node.context.get('model_setting',
                                     {'reasoning_content_enable': False, 'reasoning_content_end': '</think>',
                                      'reasoning_content_start': '<think>'})
    reasoning = Reasoning(model_setting.get('reasoning_content_start'), model_setting.get('reasoning_content_end'))
    reasoning_result = reasoning.get_reasoning_content(response)
    reasoning_result_end = reasoning.get_end_reasoning_content()
    content = reasoning_result.get('content') + reasoning_result_end.get('content')
    meta = {**response.response_metadata, **response.additional_kwargs}
    if 'reasoning_content' in meta:
        reasoning_content = (meta.get('reasoning_content', '') or '')
    else:
        reasoning_content = (reasoning_result.get('reasoning_content') or '') + (
                reasoning_result_end.get('reasoning_content') or '')
    # 非流式单次调用，直接读取响应对象的真实 usage
    _write_context(node_variable, workflow_variable, node, workflow, content, reasoning_content,
                   get_message_io_tokens(response))


def get_file_map(file_id_list):
    """批量查询文件，避免循环内逐个查询（N+1）；映射键为规范化后的 uuid 字符串"""
    file_id_list = [file_id for file_id in {normalize_uuid(file_id) for file_id in (file_id_list or [])} if file_id]
    if not file_id_list:
        return {}
    return {str(f.id): f for f in QuerySet(File).filter(id__in=file_id_list)}


def file_id_list_to_base64(file_id_list):
    """批量将文件转为 base64，保持与入参 file_id_list 一致的顺序"""
    file_map = get_file_map(file_id_list)
    result = []
    for file_id in file_id_list:
        file = file_map.get(normalize_uuid(file_id))
        if file is None:
            raise Exception(_('The file does not exist') + f": {file_id}")
        file_bytes = file.get_bytes()
        result.append([base64.b64encode(file_bytes).decode("utf-8"), what(None, file_bytes)])
    return result


class BaseImageUnderstandNode(IImageUnderstandNode):
    def save_context(self, details, workflow_manage):
        self.context['answer'] = details.get('answer')
        self.context['question'] = details.get('question')
        self.context['response_format_type'] = details.get('response_format_type', 'none')
        self.context['response_format'] = details.get('response_format')
        self.context['exception_message'] = details.get('err_message')
        if self.node_params.get('is_result', False):
            self.answer_text = details.get('answer')

    def execute(self, model_id, system, prompt, dialogue_number, dialogue_type, history_chat_record, stream,
                model_params_setting,
                chat_record_id,
                image,
                model_id_type=None, model_id_reference=None,
                model_setting=None,
                response_format_type='none',
                response_format_schema=None,
                **kwargs) -> NodeResult:
        if model_setting is None:
            model_setting = {'reasoning_content_enable': False, 'reasoning_content_end': '</think>',
                             'reasoning_content_start': '<think>'}
        self.context['model_setting'] = model_setting
        # 处理引用类型
        if model_id_type == 'reference' and model_id_reference:
            reference_data = self.workflow_manage.get_reference_field(
                model_id_reference[0],
                model_id_reference[1:],
            )
            if reference_data and isinstance(reference_data, dict):
                model_id = reference_data.get('model_id', model_id)
                model_params_setting = reference_data.get('model_params_setting')
        elif model_id_type == 'default':
            default_setting = self.workflow_manage.get_default_model_setting('IMAGE')
            model_id = default_setting.get('model_id')
            model_params_setting = default_setting.get('model_params_setting', model_params_setting)

        if model_id is None or model_id == '':
            raise Exception(_('Model is not allowed to be empty'))
        # 处理不正确的参数
        workspace_id = self.workflow_manage.get_body().get('workspace_id')
        image_model = get_model_instance_by_model_workspace_id(model_id, workspace_id,
                                                               **(model_params_setting or {}))
        # 执行详情中的历史消息不需要图片内容
        history_message = self.get_history_message_for_details(history_chat_record, dialogue_number)
        self.context['history_message'] = history_message
        question = self.generate_prompt_question(prompt)
        self.context['question'] = question.content
        system = self.workflow_manage.generate_prompt(system)
        self.context['system'] = system
        # 生成消息列表, 真实的history_message（仅当模型支持工具调用时才还原历史里的工具卡片）
        message_list = self.generate_message_list(image_model,
                                                  system,
                                                  prompt,
                                                  expand_tool_calls_messages(
                                                      self.get_history_message(history_chat_record, dialogue_number),
                                                      model_supports_tool_call(model_id)
                                                  ),
                                                  image)
        self.context['message_list'] = message_list
        self.generate_context_image(image)
        self.context['dialogue_type'] = dialogue_type
        # 结构化输出：按节点配置生成 response_format，schema 缺失或非法时自动降级为不传
        response_format = build_response_format(response_format_type, response_format_schema)
        if response_format:
            # 记录本次实际生效的结构化输出方式，供展示层与执行详情使用
            self.context['response_format_type'] = response_format.get('type')
            # 保存最终提交给大模型的 response_format 原值，供执行详情展示
            self.context['response_format'] = response_format
            call_kwargs = {'response_format': response_format}
        else:
            call_kwargs = {}
        # 归还链接到连接池
        self._token_count_model = image_model
        connection.close()
        if stream:
            r = image_model.stream(message_list, **call_kwargs)
            return NodeResult({'result': r, 'message_list': message_list,
                               'history_message': history_message, 'question': question.content}, {},
                              _write_context=write_context_stream)
        else:
            r = image_model.invoke(message_list, **call_kwargs)
            return NodeResult({'result': r, 'message_list': message_list,
                               'history_message': history_message, 'question': question.content}, {},
                              _write_context=write_context)

    def generate_context_image(self, image):
        if isinstance(image, str) and image.startswith('http'):
            self.context['image_list'] = [{'url': image}]
        elif image is not None and len(image) > 0:
            self.context['image_list'] = image

    def get_history_message_for_details(self, history_chat_record, dialogue_number):
        """获取历史消息"""
        if dialogue_number <= 0:
            return []
        start_index = len(history_chat_record) - dialogue_number
        history_message = reduce(lambda x, y: [*x, *y], [
            [self.generate_history_human_message_for_details(history_chat_record[index]),
             self.generate_history_ai_message(history_chat_record[index])]
            for index in
            range(start_index if start_index > 0 else 0, len(history_chat_record))], [])
        return history_message

    def generate_history_ai_message(self, chat_record):
        for val in chat_record.details.values():
            if self.node.id == val['node_id'] and 'image_list' in val:
                if val['dialogue_type'] == 'WORKFLOW':
                    return chat_record.get_ai_message()
                return AIMessage(content=val['answer'])
        return chat_record.get_ai_message()

    def generate_history_human_message_for_details(self, chat_record):
        for data in chat_record.details.values():
            if self.node.id == data['node_id'] and 'image_list' in data:
                image_list = data['image_list'] or []
                if not image_list or data['dialogue_type'] == 'WORKFLOW':
                    return HumanMessage(content=chat_record.problem_text)

                file_id_list = []
                url_list = []
                for image in image_list:
                    if 'file_id' in image:
                        file_id_list.append(image.get('file_id'))
                    elif 'url' in image:
                        url_list.append(image.get('url'))
                return HumanMessage(content=[
                    {'type': 'text', 'text': data['question']},
                    *[{'type': 'image_url', 'image_url': {'url': f'./oss/file/{file_id}'}} for file_id in file_id_list],
                    *[{'type': 'image_url', 'image_url': {'url': url}} for url in url_list]
                ])
        return HumanMessage(content=chat_record.problem_text)

    def get_history_message(self, history_chat_record, dialogue_number):
        """获取历史消息"""
        if dialogue_number <= 0:
            return []
        start_index = len(history_chat_record) - dialogue_number
        history_message = reduce(lambda x, y: [*x, *y], [
            [self.generate_history_human_message(history_chat_record[index]),
             self.generate_history_ai_message(history_chat_record[index])]
            for index in
            range(start_index if start_index > 0 else 0, len(history_chat_record))], [])
        return history_message

    def generate_history_human_message(self, chat_record):

        for data in chat_record.details.values():
            if self.node.id == data['node_id'] and 'image_list' in data:
                image_list = data['image_list'] or []
                if not image_list or data['dialogue_type'] == 'WORKFLOW':
                    return HumanMessage(content=chat_record.problem_text)
                file_id_list = []
                url_list = []
                for image in image_list:
                    if 'file_id' in image:
                        file_id_list.append(image.get('file_id'))
                    elif 'url' in image:
                        url_list.append(image.get('url'))
                image_base64_list = file_id_list_to_base64(file_id_list)

                return HumanMessage(
                    content=[
                        {'type': 'text', 'text': data['question']},
                        *[{'type': 'image_url',
                           'image_url': {'url': f'data:image/{base64_image[1]};base64,{base64_image[0]}'}} for
                          base64_image in image_base64_list],
                        *[{'type': 'image_url', 'image_url': {'url': url}} for url in url_list]
                    ])
        return HumanMessage(content=chat_record.problem_text)

    def generate_prompt_question(self, prompt):
        return HumanMessage(self.workflow_manage.generate_prompt(prompt))

    def _process_images(self, image):
        """
        处理图像数据，转换为模型可识别的格式
        """
        images = []
        if isinstance(image, str) and image.startswith('http'):
            images.append({'type': 'image_url', 'image_url': {'url': image}})
        elif image is not None and len(image) > 0:
            file_map = get_file_map([img['file_id'] for img in image if 'file_id' in img])
            for img in image:
                if 'file_id' in img:
                    file_id = img['file_id']
                    file = file_map.get(normalize_uuid(file_id))
                    if file is None:
                        raise Exception(_('The file does not exist') + f": {file_id}")
                    image_bytes = file.get_bytes()
                    base64_image = base64.b64encode(image_bytes).decode("utf-8")
                    image_format = what(None, image_bytes)
                    images.append(
                        {'type': 'image_url', 'image_url': {'url': f'data:image/{image_format};base64,{base64_image}'}})
                elif 'url' in img and img['url'].startswith('http'):
                    images.append(
                        {'type': 'image_url', 'image_url': {'url': img["url"]}})
        return images

    def generate_message_list(self, image_model, system: str, prompt: str, history_message, image):
        prompt_text = self.workflow_manage.generate_prompt(prompt)
        images = self._process_images(image)

        if images:
            messages = [HumanMessage(content=[{'type': 'text', 'text': prompt_text}, *images])]
        else:
            messages = [HumanMessage(prompt_text)]

        if system is not None and len(system) > 0:
            return [
                SystemMessage(system),
                *history_message,
                *messages
            ]
        else:
            return [
                *history_message,
                *messages
            ]

    @staticmethod
    def reset_message_list(message_list: List[BaseMessage], answer_text):
        result = [{'role': 'user' if isinstance(message, HumanMessage) else 'ai', 'content': message.content} for
                  message
                  in
                  message_list]
        result.append({'role': 'ai', 'content': answer_text})
        return result

    def get_details(self, index: int, **kwargs):
        return {
            'name': self.node.properties.get('stepName'),
            "index": index,
            'run_time': self.context.get('run_time'),
            'system': self.context.get('system'),
            'history_message': [{'content': message.content, 'role': message.type} for message in
                                (self.context.get('history_message') if self.context.get(
                                    'history_message') is not None else [])],
            'question': self.context.get('question'),
            'answer': self.context.get('answer'),
            'response_format_type': self.context.get('response_format_type'),
            'response_format': self.context.get('response_format'),
            'reasoning_content': self.context.get('reasoning_content'),
            'type': self.node.type,
            'message_tokens': self.context.get('message_tokens'),
            'answer_tokens': self.context.get('answer_tokens'),
            'status': self.status,
            'err_message': self.err_message,
            'image_list': self.context.get('image_list'),
            'dialogue_type': self.context.get('dialogue_type'),
            'enableException': self.node.properties.get('enableException'),
        }
