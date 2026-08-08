"""
agents/base.py + 各业务智能体 单元测试

测试覆盖：
- Pydantic 数据模型（AgentInput, AgentOutput, MemoryEntry, LLMConfig）
- LLM 工厂函数 _create_llm
- BaseAgent 抽象类约束
- 具体智能体（_TestAgent）行为测试
- ContentProcessorAgent 合并后统一测试
- 记忆管理（短期/长期）
- 输入输出格式
- 异常处理
"""

import json
import sys
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent))

# ============ 数据模型测试 ============


class TestAgentInput(unittest.TestCase):
    """AgentInput 模型测试"""

    def test_default_values(self):
        """测试默认值"""
        inp = AgentInput(task="测试任务")
        self.assertEqual(inp.task, "测试任务")
        self.assertIsNone(inp.context)
        self.assertIsNone(inp.session_id)
        self.assertEqual(inp.max_tokens, 2048)
        self.assertEqual(inp.temperature, 0.7)

    def test_full_construction(self):
        """测试完整构造"""
        inp = AgentInput(
            task="分析视频",
            context={"video_id": "123"},
            session_id="session_abc",
            max_tokens=4096,
            temperature=0.3,
        )
        self.assertEqual(inp.task, "分析视频")
        self.assertEqual(inp.context["video_id"], "123")
        self.assertEqual(inp.session_id, "session_abc")
        self.assertEqual(inp.max_tokens, 4096)
        self.assertEqual(inp.temperature, 0.3)


class TestAgentOutput(unittest.TestCase):
    """AgentOutput 模型测试"""

    def test_default_values(self):
        """测试默认值"""
        out = AgentOutput()
        self.assertTrue(out.success)
        self.assertIsNone(out.output)
        self.assertIsNone(out.error)
        self.assertEqual(out.latency_ms, 0)

    def test_success_output(self):
        """测试成功输出"""
        out = AgentOutput(
            success=True,
            output="分析完成",
            session_id="s1",
            token_usage={"total_tokens": 150},
            latency_ms=1200,
        )
        self.assertEqual(out.output, "分析完成")
        self.assertEqual(out.latency_ms, 1200)
        self.assertEqual(out.token_usage["total_tokens"], 150)

    def test_error_output(self):
        """测试错误输出"""
        out = AgentOutput(success=False, error="API调用失败")
        self.assertFalse(out.success)
        self.assertEqual(out.error, "API调用失败")

    def test_streaming_output(self):
        """测试流式输出"""
        out = AgentOutput(streaming_output=["分片1", "分片2", "分片3"])
        self.assertEqual(len(out.streaming_output), 3)
        self.assertEqual(out.streaming_output[1], "分片2")

    def test_model_dump(self):
        """测试序列化"""
        out = AgentOutput(success=True, output="结果")
        dumped = out.model_dump()
        self.assertIsInstance(dumped, dict)
        self.assertEqual(dumped["success"], True)
        self.assertEqual(dumped["output"], "结果")


class TestMemoryEntry(unittest.TestCase):
    """MemoryEntry 模型测试"""

    def test_creation(self):
        """测试创建"""
        entry = MemoryEntry(role="user", content="你好")
        self.assertEqual(entry.role, "user")
        self.assertEqual(entry.content, "你好")
        self.assertIsNotNone(entry.timestamp)

    def test_model_dump(self):
        """测试序列化"""
        entry = MemoryEntry(role="assistant", content="你好！有什么可以帮助你的？")
        dumped = entry.model_dump()
        self.assertEqual(dumped["role"], "assistant")
        self.assertIn("timestamp", dumped)


class TestLLMConfig(unittest.TestCase):
    """LLMConfig 模型测试"""

    def test_deepseek_default(self):
        """测试 DeepSeek 默认配置"""
        config = LLMConfig()
        self.assertEqual(config.provider, "deepseek")
        self.assertEqual(config.model, "deepseek-chat")
        self.assertEqual(config.api_base, "https://api.deepseek.com/v1")

    def test_qwen_config(self):
        """测试 Qwen 配置"""
        config = LLMConfig(
            provider="qwen",
            model="qwen3.6-plus-128k",
            api_key="test_key",
            api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        )
        self.assertEqual(config.provider, "qwen")
        self.assertEqual(config.model, "qwen3.6-plus-128k")

    def test_temperature_clamping(self):
        """测试 temperature 范围约束（Pydantic v2 自动校验）"""
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            LLMConfig(temperature=-1.0)


# ============ 创建智能体辅助函数测试 ============


class TestCreateAgentInput(unittest.TestCase):
    """create_agent_input 辅助函数测试"""

    def test_minimal(self):
        """测试最小参数"""
        inp = create_agent_input(task="测试")
        self.assertEqual(inp.task, "测试")
        self.assertEqual(inp.max_tokens, 2048)

    def test_full(self):
        """测试完整参数"""
        inp = create_agent_input(
            task="测试",
            context={"key": "val"},
            session_id="sid",
            max_tokens=1024,
            temperature=0.5,
        )
        self.assertEqual(inp.context["key"], "val")
        self.assertEqual(inp.session_id, "sid")
        self.assertEqual(inp.max_tokens, 1024)
        self.assertEqual(inp.temperature, 0.5)


# 在测试前导入（需要先完成类定义）
from agents.base import (
    AgentInput,
    AgentOutput,
    BaseAgent,
    LLMConfig,
    MemoryEntry,
    _create_llm,
    create_agent_input,
)


# ============ 测试用最小具体智能体 ============
# 注：原 CrawlerAgent 已重构为 tools.douyin_crawler 下的 @tool 函数节点，
# 此处用一个最小具体子类覆盖 BaseAgent 的抽象约束，避免依赖已移除的类。
class _TestAgent(BaseAgent):
    """测试用最小具体智能体"""

    @property
    def agent_name(self) -> str:
        return "test_agent"

    @property
    def system_prompt(self) -> str:
        return "你是一位测试智能体"

    def execute(self, task: str, **kwargs: Any) -> AgentOutput:
        return AgentOutput(success=True, output="测试完成", latency_ms=10)


class TestLLMFactory(unittest.TestCase):
    """LLM 工厂函数测试"""

    @patch("agents.base.settings")
    def test_create_llm_deepseek(self, mock_settings):
        """测试创建 DeepSeek LLM"""
        mock_settings.DEEPSEEK_API_KEY = "sk-test"
        mock_settings.DEEPSEEK_API_BASE = "https://api.deepseek.com/v1"
        mock_settings.DASHSCOPE_API_KEY = ""

        config = LLMConfig(
            provider="deepseek",
            model="deepseek-chat",
            api_key="sk-test",
            api_base="https://api.deepseek.com/v1",
        )
        llm = _create_llm(config)
        self.assertEqual(llm.model_name, "deepseek-chat")

    @patch("agents.base.settings")
    def test_create_llm_qwen(self, mock_settings):
        """测试创建 Qwen LLM"""
        mock_settings.DEEPSEEK_API_KEY = ""
        mock_settings.DASHSCOPE_API_KEY = "sk-qwen-test"

        config = LLMConfig(
            provider="qwen",
            model="qwen3.6-plus-128k",
            api_key="sk-qwen-test",
            api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        )
        llm = _create_llm(config)
        self.assertEqual(llm.model_name, "qwen3.6-plus-128k")


# ============ BaseAgent 抽象约束测试 ============


class TestBaseAgentAbstraction(unittest.TestCase):
    """BaseAgent 抽象约束测试"""

    def test_cannot_instantiate_directly(self):
        """测试不能直接实例化 BaseAgent"""
        with self.assertRaises(TypeError):
            BaseAgent()  # type: ignore

    def test_concrete_agent_works(self):
        """测试继承 BaseAgent 后的实例化"""
        with patch("agents.base.RedisClient", side_effect=Exception("No Redis")):
            with patch("agents.base._create_llm") as mock_llm:
                mock_llm.return_value = MagicMock()
                agent = _TestAgent()
                self.assertEqual(agent.agent_name, "test_agent")
                self.assertTrue(agent.system_prompt.startswith("你是一位"))
                self.assertEqual(len(agent.tools), 0)


# ============ 具体智能体测试 ============


class TestConcreteAgent(unittest.TestCase):
    """_TestAgent 行为测试（替代已移除的 CrawlerAgent 测试）"""

    @classmethod
    def setUpClass(cls):
        with patch("agents.base.RedisClient", side_effect=Exception("No Redis")):
            with patch("agents.base._create_llm") as mock_llm:
                mock_llm.return_value = MagicMock()
                cls.agent = _TestAgent()

    def test_agent_name(self):
        """测试智能体名称"""
        self.assertEqual(self.agent.agent_name, "test_agent")

    def test_system_prompt(self):
        """测试系统提示词"""
        self.assertTrue(self.agent.system_prompt.startswith("你是一位"))

    def test_no_tools_by_default(self):
        """默认无绑定工具"""
        self.assertEqual(len(self.agent.tools), 0)

    def test_execute_returns_agent_output(self):
        """测试 execute 返回 AgentOutput"""
        result = self.agent.execute("测试任务")
        self.assertIsInstance(result, AgentOutput)
        self.assertTrue(result.success)
        self.assertEqual(result.output, "测试完成")

    def test_clear_memory(self):
        """测试清除记忆"""
        self.agent.clear_memory("test_session")
        # 不应抛出异常
        self.assertIsNotNone(self.agent)


# ============ ContentProcessorAgent 测试 ============


class TestContentProcessorAgent(unittest.TestCase):
    """ContentProcessorAgent（合并提取与分析）测试"""

    @classmethod
    def setUpClass(cls):
        with patch("agents.base.RedisClient", side_effect=Exception("No Redis")):
            with patch("agents.base._create_llm") as mock_llm:
                mock_llm.return_value = MagicMock()
                with patch("tools.speech_to_text.speech_to_text") as mock_stt:
                    mock_stt.run.return_value = "语音转文字结果"
                    mock_stt.name = "speech_to_text"
                    with patch("tools.analyzer.summarize_content") as mock_summary:
                        mock_summary.invoke.return_value = '{"summary": "测试摘要"}'
                        mock_summary.name = "summarize_content"
                        with patch("tools.analyzer.extract_keywords") as mock_kw:
                            mock_kw.invoke.return_value = '{"keywords": ["AI", "测试"]}'
                            mock_kw.name = "extract_keywords"
                            with patch("tools.analyzer.extract_entities") as mock_ent:
                                mock_ent.invoke.return_value = '{"entities": [{"name": "测试", "type": "ORG"}]}'
                                mock_ent.name = "extract_entities"
                                with patch("tools.analyzer.analyze_sentiment") as mock_sent:
                                    mock_sent.invoke.return_value = '{"sentiment": 0.8, "label": "正面"}'
                                    mock_sent.name = "analyze_sentiment"
                                    with patch("tools.analyzer.categorize_content") as mock_cat:
                                        mock_cat.invoke.return_value = '{"categories": ["科技", "AI"]}'
                                        mock_cat.name = "categorize_content"
                                        with patch("tools.analyzer.deep_analyze") as mock_deep:
                                            mock_deep.name = "deep_analyze"
                                            from agents.content_processor import ContentProcessorAgent
                                            cls.agent = ContentProcessorAgent()

    def test_agent_name(self):
        """测试智能体名称"""
        self.assertEqual(self.agent.agent_name, "content_processor")

    def test_has_tools(self):
        """测试智能体包含所有工具（提取+分析）"""
        tool_names = [t.name for t in self.agent.tools]
        self.assertIn("speech_to_text", tool_names)
        self.assertIn("summarize_content", tool_names)
        self.assertIn("extract_keywords", tool_names)
        self.assertIn("extract_entities", tool_names)
        self.assertIn("analyze_sentiment", tool_names)
        self.assertIn("categorize_content", tool_names)
        self.assertIn("deep_analyze", tool_names)

    def test_analyze_content(self):
        """测试 analyze_content 返回完整分析结果"""
        result = self.agent.analyze_content("测试内容")
        self.assertIsInstance(result, dict)
        self.assertIn("summary", result)
        self.assertIn("keywords", result)
        self.assertIn("entities", result)
        self.assertIn("sentiment", result)
        self.assertIn("sentiment_label", result)
        self.assertIn("categories", result)
        self.assertEqual(result["summary"], "测试摘要")
        self.assertEqual(result["keywords"], ["AI", "测试"])
        self.assertEqual(result["sentiment"], 0.8)
        self.assertEqual(result["sentiment_label"], "正面")

    def test_analyze_content_empty(self):
        """测试空内容分析"""
        result = self.agent.analyze_content("")
        self.assertIn("error", result)
        self.assertEqual(result["error"], "无文本内容")

    def test_extract_audio(self):
        """测试语音转文字"""
        result = self.agent.extract_audio("/path/to/audio.mp3")
        self.assertEqual(result, "语音转文字结果")

    def test_extract_audio_error_returns_empty(self):
        """测试 extract_audio 错误时返回空字符串"""
        # 让 mock 对空路径返回空字符串
        self.agent.tools[0].run.return_value = ""
        result = self.agent.extract_audio("/bad/path.mp3")
        self.assertEqual(result, "")

    def test_summarize(self):
        """测试向后兼容：summarize"""
        result = self.agent.summarize("需要总结的文本", max_length=100)
        self.assertEqual(result, "测试摘要")

    def test_execute_returns_agent_output(self):
        """测试 execute 返回 AgentOutput"""
        with patch.object(self.agent, "run") as mock_run:
            mock_run.return_value = AgentOutput(success=True, output="处理结果")
            result = self.agent.execute("分析这段文本")
            self.assertTrue(result.success)
            self.assertEqual(result.output, "处理结果")


# ============ Memory 管理测试 ============


class TestMemoryManagement(unittest.TestCase):
    """BaseAgent 记忆管理测试"""

    @classmethod
    def setUpClass(cls):
        with patch("agents.base.RedisClient") as mock_redis_cls:
            cls.mock_redis_instance = MagicMock()
            mock_redis_cls.return_value = cls.mock_redis_instance
            with patch("agents.base._create_llm") as mock_llm:
                mock_llm.return_value = MagicMock()

                # 创建一个具体的子类用于测试
                cls.agent = _TestAgent()

    def test_memory_isolation(self):
        """测试不同 session 的记忆隔离"""
        import json
        # 模拟不同 session 的长期记忆
        self.mock_redis_instance.get.return_value = None

        mem1 = self.agent._get_memory("session_a")
        mem2 = self.agent._get_memory("session_b")
        self.assertIsNot(mem1, mem2)

    def test_clear_memory(self):
        """测试清除记忆"""
        self.agent._get_memory("test_session")
        self.agent.clear_memory("test_session")
        self.assertNotIn("test_session", self.agent._short_term_memory)

    def test_append_to_memory(self):
        """测试追加记忆"""
        self.mock_redis_instance.get.return_value = None
        self.agent._append_to_memory("append_session", "用户问题", "助手回答")
        mem = self.agent._get_memory("append_session")
        self.assertIsNotNone(mem)

    def test_load_long_term_empty(self):
        """测试加载空长期记忆"""
        self.mock_redis_instance.get.return_value = None
        entries = self.agent._load_long_term("no_memory")
        self.assertEqual(len(entries), 0)

    def test_load_long_term_with_data(self):
        """测试加载有数据的长期记忆"""
        import json
        test_data = json.dumps([
            {"role": "user", "content": "你好", "timestamp": "2024-01-01T00:00:00"},
            {"role": "assistant", "content": "你好！", "timestamp": "2024-01-01T00:00:01"},
        ])
        self.mock_redis_instance.get.return_value = test_data
        entries = self.agent._load_long_term("existing_session")
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].role, "user")
        self.assertEqual(entries[1].content, "你好！")


# ============ 异常处理测试 ============


class TestErrorHandling(unittest.TestCase):
    """错误处理测试"""

    def test_agent_output_error_not_blank(self):
        """测试错误输出时 error 不为空"""
        out = AgentOutput(success=False, error="发生错误")
        self.assertIsNotNone(out.error)

    def test_agent_output_success_no_error(self):
        """测试成功输出时 error 可为 None"""
        out = AgentOutput(success=True, output="成功")
        self.assertIsNone(out.error)

    def test_empty_task_input(self):
        """测试空任务输入"""
        inp = AgentInput(task="")
        self.assertEqual(inp.task, "")
        self.assertIsNotNone(inp)


if __name__ == "__main__":
    unittest.main(verbosity=2)