# coding=utf-8

from typing import Type

from rest_framework import serializers

from application.flow.common import WorkflowMode
from application.flow.i_step_node import INode, NodeResult

from django.utils.translation import gettext_lazy as _


class ImageUnderstandNodeSerializer(serializers.Serializer):
    model_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, label=_("Model id"))
    model_id_type = serializers.CharField(required=False, default='custom', label=_("Model id type"))
    model_id_reference = serializers.ListField(required=False, child=serializers.CharField(), allow_empty=True,
                                               label=_("Reference Field"))
    system = serializers.CharField(required=False, allow_blank=True, allow_null=True,
                                   label=_("Role Setting"))
    prompt = serializers.CharField(required=True, label=_("Prompt word"))
    # 多轮对话数量
    dialogue_number = serializers.IntegerField(required=True, label=_("Number of multi-round conversations"))

    dialogue_type = serializers.CharField(required=True, label=_("Conversation storage type"))

    is_result = serializers.BooleanField(required=False,
                                         label=_('Whether to return content'))

    image_list = serializers.ListField(required=False, label=_("picture"))

    model_params_setting = serializers.JSONField(required=False, default=dict,
                                                 label=_("Model parameter settings"))
    model_setting = serializers.DictField(required=False,
                                          label='Model settings')

    # 结构化输出方式：none/json_object/json_schema，缺省不启用
    response_format_type = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='none',
                                                 label=_("Structured output type"))
    # json_schema 方式下的 schema 定义（JSON 对象）
    response_format_schema = serializers.JSONField(required=False, allow_null=True,
                                                   label=_("JSON Schema definition"))


class IImageUnderstandNode(INode):
    type = 'image-understand-node'
    support = [WorkflowMode.APPLICATION, WorkflowMode.APPLICATION_LOOP, WorkflowMode.KNOWLEDGE,
               WorkflowMode.KNOWLEDGE_LOOP, WorkflowMode.TOOL, WorkflowMode.TOOL_LOOP]

    def get_node_params_serializer_class(self) -> Type[serializers.Serializer]:
        return ImageUnderstandNodeSerializer

    def _run(self):
        res = self.workflow_manage.get_reference_field(self.node_params_serializer.data.get('image_list')[0],
                                                       self.node_params_serializer.data.get('image_list')[1:])
        if [WorkflowMode.KNOWLEDGE, WorkflowMode.KNOWLEDGE_LOOP, WorkflowMode.TOOL,
            WorkflowMode.TOOL_LOOP].__contains__(
            self.workflow_manage.flow.workflow_mode):
            return self.execute(image=res, **self.node_params_serializer.data, **self.flow_params_serializer.data,
                                **{'history_chat_record': [], 'stream': True, 'chat_record_id': None})
        else:
            return self.execute(image=res, **self.node_params_serializer.data, **self.flow_params_serializer.data)

    def execute(self, model_id, system, prompt, dialogue_number, dialogue_type, history_chat_record, stream,
                model_params_setting,
                chat_record_id,
                image,
                model_id_type=None, model_id_reference=None,
                model_setting=None,
                response_format_type='none',
                response_format_schema=None,
                **kwargs) -> NodeResult:
        pass
