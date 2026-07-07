"""
MCP 服务器核心

实现 MCPServer 类，符合 JSON-RPC 2.0 规范。
支持方法：
  - initialize           — 初始化服务器
  - tools/list           — 列出所有可用工具
  - tools/call           — 调用指定工具

统一异常处理，返回标准 JSON-RPC 2.0 错误码。
"""

import json
import traceback
from typing import Any, Dict

from utils.logger import logger
from mcp.tools import list_tools, call_tool

# ====================================================================
# JSON-RPC 2.0 标准错误码
# ====================================================================

class ErrorCode:
    PARSE_ERROR = -32700       # 解析错误
    INVALID_REQUEST = -32600   # 无效请求
    METHOD_NOT_FOUND = -32601  # 方法不存在
    INVALID_PARAMS = -32602    # 无效参数
    INTERNAL_ERROR = -32603    # 内部错误
    TOOL_NOT_FOUND = -32001    # 工具不存在（自定义）
    TOOL_EXEC_ERROR = -32002   # 工具执行失败（自定义）


# ====================================================================
# MCPServer 核心类
# ====================================================================

class MCPServer:
    """MCP 服务器

    支持 JSON-RPC 2.0 协议，管理工具的注册、列表和执行。
    """

    def __init__(self):
        self._initialized = False
        self.server_info = {
            "name": "douyin-crew-mcp",
            "version": "1.0.0",
        }

    def initialize(self) -> Dict[str, Any]:
        """初始化服务器连接

        返回服务器信息（供 _dispatch 包装为 JSON-RPC 响应）。
        """
        self._initialized = True
        logger.info("[MCPServer] 初始化完成")
        return {
            "serverInfo": self.server_info,
            "capabilities": {
                "tools": {},
            },
        }

    # ---- 请求分发 ----

    def handle_request(self, raw: str) -> str:
        """处理一条 JSON-RPC 2.0 请求（字符串 → 字符串）"""
        try:
            request = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return self._error(None, ErrorCode.PARSE_ERROR, "无效的 JSON")

        request_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params", {})

        if not isinstance(method, str) or not method:
            return self._error(request_id, ErrorCode.INVALID_REQUEST, "缺少 method 字段")

        try:
            result = self._dispatch(method, params)
            return json.dumps({"jsonrpc": "2.0", "result": result, "id": request_id}, ensure_ascii=False)
        except ValueError as e:
            return self._error(request_id, ErrorCode.INVALID_PARAMS, str(e))
        except Exception as e:
            logger.error(f"[MCPServer] 执行失败: {traceback.format_exc()}")
            return self._error(request_id, ErrorCode.INTERNAL_ERROR, str(e))

    def _dispatch(self, method: str, params: Dict[str, Any]) -> Any:
        """分发请求到具体处理方法"""
        if method == "initialize":
            return self.initialize()
        elif method == "tools/list":
            return {"tools": list_tools()}
        elif method == "tools/call":
            return self._call_tool(params)
        else:
            raise ValueError(f"不支持的方法: {method}")

    def _call_tool(self, params: Dict[str, Any]) -> Any:
        """调用工具（tools/call）"""
        name = params.get("name")
        arguments = params.get("arguments", {})

        if not name:
            raise ValueError("缺少工具名称 (name)")

        try:
            result = call_tool(name, arguments)
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except ValueError as e:
            # 工具不存在
            return self._error_body(ErrorCode.TOOL_NOT_FOUND, str(e))
        except Exception as e:
            logger.error(f"[MCPServer] 工具执行失败 {name}: {traceback.format_exc()}")
            return self._error_body(ErrorCode.TOOL_EXEC_ERROR, f"执行失败: {e}")

    # ---- 错误处理 ----

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> str:
        """生成 JSON-RPC 2.0 错误响应字符串"""
        body = {"jsonrpc": "2.0", "error": {"code": code, "message": message}, "id": request_id}
        return json.dumps(body, ensure_ascii=False)

    @staticmethod
    def _error_body(code: int, message: str) -> Dict[str, Any]:
        """生成错误响应体（用于 tools/call 内部）"""
        return {"isError": True, "content": [{"type": "text", "text": message}]}


# ---- 全局实例 ----
mcp_server = MCPServer()