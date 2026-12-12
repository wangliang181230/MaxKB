# coding=utf-8
import base64
import json
import re
import time
from imghdr import what
from typing import List, Dict, Any
from functools import reduce

from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _
from langchain_core.messages import HumanMessage, SystemMessage

from application.flow.i_step_node import INode, NodeResult
from application.flow.step_node.intent_node.i_intent_node import IIntentNode
from application.flow.tools import Reasoning, get_message_io_tokens, expand_tool_calls_messages, \
    model_supports_tool_call, build_response_format, model_structured_output_mode, model_supports_feature
from common.utils.logger import maxkb_logger
from knowledge.models import File
from models_provider.models import Model
from models_provider.tools import get_model_instance_by_model_workspace_id, get_model_credential
from .prompt_template import DEFAULT_PROMPT_TEMPLATE

# 分类模板中已知的占位符，用于安全单遍替换（替代易报错的 str.format）
_PLACEHOLDER_PATTERN = re.compile(r'\{(classification_list|user_input|output_json)\}')

# 用户在系统提示词里删掉了 {output_json} 占位符（输出结构改由提示词自行描述）时，节点自动生成的
# schema 会与提示词要求相互冲突（strict 模式还会拒绝提示词里的额外字段），此时改用 json_object
# 只约束合法 JSON，把结构交给提示词决定。
_OUTPUT_JSON_PLACEHOLDER = '{output_json}'

# 历史保存的模板中的「用户输入」段落需从系统提示词中整段移除（用户输入现单独作为 HumanMessage 发送），
# 兼容中英繁三种标题，如：## User Input\n{user_input}\n\n
_USER_INPUT_SECTION_PATTERN = re.compile(
    r'##\s*(?:User Input|用户输入|用戶輸入)\s*\n\s*\{user_input\}\s*\n+'
)


def get_default_model_params_setting(model_id):
    model = QuerySet(Model).filter(id=model_id).first()
    credential = get_model_credential(model.provider, model.model_type, model.model_name)
    model_params_setting = credential.get_model_params_setting_form(
        model.model_name).get_default_form_data()
    return model_params_setting


def _write_context(node_variable: Dict, workflow_variable: Dict, node: INode, workflow, answer: str,
                   io_tokens: tuple = None):
    # 只从大模型返回的真实 usage 取输入/输出 token，不做内容分词估算；拿不到则为 0
    message_tokens, answer_tokens = io_tokens or (0, 0)

    node.context['message_tokens'] = message_tokens
    node.context['answer_tokens'] = answer_tokens
    node.context['answer'] = answer
    node.context['history_message'] = node_variable['history_message']
    node.context['user_input'] = node_variable['user_input']
    node.context['branch_id'] = node_variable.get('branch_id')
    node.context['reason'] = node_variable.get('reason')
    node.context['category'] = node_variable.get('category')
    node.context['run_time'] = time.time() - node.context['start_time']


def write_context(node_variable: Dict, workflow_variable: Dict, node: INode, workflow):
    response = node_variable.get('result')
    answer = Reasoning('', '')._normalize_content(response.content)
    # 单次 invoke 调用，直接读取响应对象的真实 usage
    _write_context(node_variable, workflow_variable, node, workflow, answer, get_message_io_tokens(response))


class BaseIntentNode(IIntentNode):

    def save_context(self, details, workflow_manage):
        self.context['exception_message'] = details.get('err_message')
        self.context['branch_id'] = details.get('branch_id')
        self.context['category'] = details.get('category')

    def execute(self, model_id, prompt_template, dialogue_number, history_chat_record, user_input, branch, output_reason,
                model_params_setting=None, model_id_type=None, model_id_reference=None, **kwargs) -> NodeResult:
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
            default_setting = self.workflow_manage.get_default_model_setting('LLM')
            model_id = default_setting.get('model_id')
            model_params_setting = default_setting.get('model_params_setting', model_params_setting)
        if not model_id:
            raise Exception(_('Model is not allowed to be empty'))

        # 设置默认模型参数
        if model_params_setting is None and model_id:
            model_params_setting = get_default_model_params_setting(model_id)

        # 获取模型实例
        workspace_id = self.workflow_manage.get_body().get('workspace_id')
        chat_model = get_model_instance_by_model_workspace_id(
            model_id, workspace_id, **(model_params_setting or {})
        )

        # 获取历史对话
        history_message = self.get_history_message(history_chat_record, dialogue_number)
        self.context['history_message'] = history_message

        # 保存问题到上下文
        self.context['user_input'] = user_input

        # 构建分类提示词（系统提示词，仅含分类指令，不含用户输入）
        # 用户是否自行指定了输出 JSON 格式，需在参数注入前按原始模板判断（渲染后的内容会误判）
        prompt_specify_json = self.prompt_specify_json_format(prompt_template)
        prompt_template = self.workflow_manage.generate_prompt(prompt_template) if prompt_template else None
        system_prompt = self.build_classification_prompt(prompt_template, branch, output_reason)
        self.context['system'] = system_prompt

        # 用户输入单独作为用户消息（开启视觉时附带图片/视频），与系统提示词拆分
        question = self.generate_prompt_question(user_input, chat_model)
        # 仅当模型支持工具调用时，才把历史里的工具卡片还原成 tool_calls+tool 提交给模型
        message_list = self.generate_message_list(
            system_prompt,
            question,
            expand_tool_calls_messages(history_message, model_supports_tool_call(model_id)),
        )
        self.context['message_list'] = message_list

        # 结构化输出：节点不提供 UI 配置，运行时按模型支持情况自动选择
        # （json_schema 优先，两者都支持时不用 json_object）
        structured_output_mode = model_structured_output_mode(model_id)
        # 系统提示词已自行指定输出 JSON 格式时不再套用自动生成的 schema，改用 json_object
        # 只约束合法 JSON；该模型不支持 json_object 时保持原有方式
        if (structured_output_mode == 'json_schema' and prompt_specify_json
                and model_supports_feature(model_id, 'json_object')):
            maxkb_logger.warning(
                f"意图识别节点结构化输出降级：系统提示词自行指定了输出 JSON 格式，不再套用自动生成的 schema，"
                f"改用 json_object, node_id={self.node.id}, model_id={model_id}"
            )
            structured_output_mode = 'json_object'
        response_format = self.build_intent_response_format(structured_output_mode, output_reason)
        call_kwargs = {'response_format': response_format} if response_format else {}

        # 调用模型进行分类
        try:
            try:
                r = chat_model.invoke(message_list, **call_kwargs)
            except Exception as invoke_err:
                # 结构化输出导致接口调用失败时（如模型实际不支持 response_format），降级重试
                if not call_kwargs:
                    raise
                maxkb_logger.warning(
                    f"意图识别节点结构化输出降级：携带 response_format={response_format.get('type')} 调用失败，"
                    f"去掉该参数重试, node_id={self.node.id}, model_id={model_id}, error: {str(invoke_err)}",
                    exc_info=True,
                )
                r = chat_model.invoke(message_list)
            classification_result = Reasoning('', '')._normalize_content(r.content).strip()
            # 解析分类结果获取分支信息
            matched_branch = self.parse_classification_result(classification_result, branch)

            #  返回结果
            self._token_count_model = chat_model
            return NodeResult({
                'result': r,
                'message_list': message_list,
                'history_message': history_message,
                'user_input': user_input,
                'branch_id': matched_branch['id'],
                'reason': self.parse_result_reason(classification_result) if output_reason is not False else '',
                'category': matched_branch.get('content', matched_branch['id'])
            }, {}, _write_context=write_context)

        except Exception as e:
            # 错误处理：返回"其他"分支
            other_branch = self.find_other_branch(branch)
            if other_branch:
                return NodeResult({
                    'branch_id': other_branch['id'],
                    'category': other_branch.get('content', other_branch['id']),
                    'error': str(e)
                }, {})
            else:
                raise Exception(f"error: {str(e)}")

    @staticmethod
    def get_history_message(history_chat_record, dialogue_number):
        """获取历史消息"""
        if dialogue_number <= 0:
            return []
        start_index = len(history_chat_record) - dialogue_number
        history_message = reduce(lambda x, y: [*x, *y], [
            [history_chat_record[index].get_human_message(), history_chat_record[index].get_ai_message()]
            for index in
            range(start_index if start_index > 0 else 0, len(history_chat_record))], [])
        for message in history_message:
            if isinstance(message.content, str):
                message.content = re.sub(r'<form_rander>.*?<\/form_rander>', '', message.content, flags=re.DOTALL)
        return history_message

    @staticmethod
    def prompt_specify_json_format(prompt_template: str) -> bool:
        """判断系统提示词中是否自行给出了输出 JSON 的具体格式（未使用 {output_json} 占位符）。"""
        if not prompt_template:
            return False
        return _OUTPUT_JSON_PLACEHOLDER in prompt_template

    @staticmethod
    def build_intent_response_format(mode, output_reason):
        """按意图分类的输出结构（classificationId + 可选 reason）构造 response_format"""
        if mode != 'json_schema':
            # json_object 方式只要求输出合法 JSON；mode 为 None 时不启用
            return build_response_format(mode)
        properties = {'classificationId': {'type': 'integer'}}
        required = ['classificationId']
        if output_reason is not False:
            properties['reason'] = {'type': 'string'}
            required.append('reason')
        return build_response_format('json_schema', {
            "name": "intent_classification",
            "schema": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False
            },
            "strict": True,
        })

    def build_classification_prompt(self, prompt_template: str, branch: List[Dict], output_reason: bool) -> str:
        """构建分类系统提示词（不含用户输入，用户输入单独作为 HumanMessage 发送）"""

        classification_list = []

        other_branch = self.find_other_branch(branch)
        # 添加其他分支
        if other_branch:
            classification_list.append({
                "classificationId": 0,
                "content": other_branch.get('content')
            })
        # 添加正常分支
        classification_id = 1
        for b in branch:
            if not b.get('isOther'):
                classification_list.append({
                    "classificationId": classification_id,
                    "content": b['content']
                })
                classification_id += 1

        # 构建输出JSON的结构
        reason_field = ',\n"reason": ""' if output_reason is not False else ''
        output_json = f'{{\n"classificationId": 0{reason_field}\n}}'

        # 单遍安全替换已知占位符，避免用户模板中的字面 { } 触发 str.format 异常
        # user_input 已不在系统提示词中渲染，遇到占位符则剔除，防止与单独的用户消息重复
        values = {
            'classification_list': json.dumps(classification_list, ensure_ascii=False),
            'output_json': output_json,
            'user_input': '',
        }
        template = prompt_template or DEFAULT_PROMPT_TEMPLATE
        # 先移除历史模板中的「用户输入」整段，再将剩余占位符安全替换
        template = _USER_INPUT_SECTION_PATTERN.sub('', template)
        return _PLACEHOLDER_PATTERN.sub(lambda m: values.get(m.group(1), m.group(0)), template)

    def generate_message_list(self, system: str, question: HumanMessage, history_message):
        """生成消息列表：系统提示词作为 SystemMessage，与历史消息、用户输入分开"""
        if system and len(system) > 0:
            return [SystemMessage(system), *history_message, question]
        return [*history_message, question]

    def generate_prompt_question(self, user_input, model):
        image = self.get_image()
        video = self.get_video()
        vision = self.is_vision()
        videos = []
        images = []
        if image and vision:
            images = self._process_images(image)
            self.generate_context_image(image)
        if video and vision:
            videos = self._process_videos(video, model)
            self.generate_context_video(video)
        if images or videos:
            return HumanMessage(content=[*videos, *images, {"type": "text", "text": user_input}])
        return HumanMessage(content=user_input)

    def is_vision(self):
        if "vision" in self.node_params_serializer.data:
            return self.node_params_serializer.data.get("vision")
        return False

    def get_image(self):
        if self.node_params_serializer.data.get("image_list"):
            image = self.workflow_manage.get_reference_field(
                self.node_params_serializer.data.get("image_list")[0],
                self.node_params_serializer.data.get("image_list")[1:],
            )
            return image
        return None

    def get_video(self):
        if self.node_params_serializer.data.get("video_list"):
            video = self.workflow_manage.get_reference_field(
                self.node_params_serializer.data.get("video_list")[0],
                self.node_params_serializer.data.get("video_list")[1:],
            )
            return video
        return None

    def generate_context_image(self, image):
        if isinstance(image, str) and image.startswith('http'):
            self.context['image_list'] = [{'url': image}]
        elif image is not None and len(image) > 0:
            self.context['image_list'] = image

    def generate_context_video(self, video):
        if isinstance(video, str) and video.startswith('http'):
            self.context['video_list'] = [{'url': video}]
        elif video is not None and len(video) > 0:
            self.context['video_list'] = video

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
                        url = f"data:image/{image_format};base64,{base64_image}"
                        images.append({"type": "image_url", "image_url": {"url": url}})
                elif "url" in img and img["url"].startswith("http"):
                    images.append({"type": "image_url", "image_url": {"url": img["url"]}})
        return images

    def parse_classification_result(self, result: str, branch: List[Dict]) -> Dict[str, Any]:
        """解析分类结果"""

        other_branch = self.find_other_branch(branch)
        normal_intents = [
            b
            for b in branch
            if not b.get('isOther')
        ]

        def get_branch_by_id(category_id: int):
            if category_id == 0:
                return other_branch
            elif 1 <= category_id <= len(normal_intents):
                return normal_intents[category_id - 1]
            return None

        try:
            classification_id = None

            # 如果长度小于16，先尝试解析为数字（增加自由度，在自定义提示词模板时，可提示大模型只输出意图分类的ID值）
            if len(result) < 16:
                classification_id = self.to_int(result)

            # 尝试解析为 JSON
            if classification_id is None:
                result_json = json.loads(result)
                classification_id = result_json.get('classificationId')

            # 如果是 0 ，返回其他分支
            matched_branch = get_branch_by_id(classification_id)
            if matched_branch:
                return matched_branch

        except Exception:
            # json 解析失败，re 提取
            numbers = re.findall(r'"classificationId":\s*(\d+)', result)
            if numbers:
                classification_id = int(numbers[0])

                matched_branch = get_branch_by_id(classification_id)
                if matched_branch:
                    return matched_branch

        # 如果都解析失败，返回“other”
        return other_branch or (normal_intents[0] if normal_intents else {'id': 'unknown', 'content': 'unknown'})

    def parse_result_reason(self, result: str):
        """解析分类的原因"""
        try:
            result_json = json.loads(result)
            return result_json.get('reason', '')
        except Exception:
            reason_patterns = [
                r'"reason":\s*"([^"]*)"',  # 标准格式
                r'"reason":\s*"([^"]*)',  # 缺少结束引号
                r'"reason":\s*([^,}\n]*)',  # 没有引号包围的内容
            ]
            for pattern in reason_patterns:
                match = re.search(pattern, result, re.DOTALL)
                if match:
                    reason = match.group(1).strip()
                    # 清理可能的尾部字符
                    reason = re.sub(r'["\s]*$', '', reason)
                    return reason

            return ''

    def to_int(self, str):
        try:
            return int(str)
        except ValueError:
            return None

    def find_other_branch(self, branch: List[Dict]) -> Dict[str, Any] | None:
        """查找其他分支"""
        for b in branch:
            if b.get('isOther'):
                return b
        return None

    def get_details(self, index: int, **kwargs):
        """获取节点执行详情"""
        return {
            'name': self.node.properties.get('stepName'),
            'index': index,
            'run_time': self.context.get('run_time'),
            'system': self.context.get('system'),
            'history_message': [
                {'content': message.content, 'role': message.type}
                for message in (self.context.get('history_message') or [])
            ],
            'user_input': self.context.get('user_input'),
            'image_list': self.context.get('image_list'),
            'video_list': self.context.get('video_list'),
            'answer': self.context.get('answer'),
            'branch_id': self.context.get('branch_id'),
            'category': self.context.get('category'),
            'type': self.node.type,
            'message_tokens': self.context.get('message_tokens'),
            'answer_tokens': self.context.get('answer_tokens'),
            'status': self.status,
            'err_message': self.err_message,
            'enableException': self.node.properties.get('enableException'),
        }
