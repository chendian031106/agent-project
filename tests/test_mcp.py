"""
MCP 服务器测试

测试 MCPServer 的 tools/list 和 tools/call 接口，
验证返回格式完全符合 JSON-RPC 2.0 标准。
"""

import json
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from mcp.server import MCPServer, ErrorCode


def _make_request(server: MCPServer, method: str, params: dict = None, rid: int = 1) -> dict:
    """发送 JSON-RPC 2.0 请求并解析响应"""
    body = {"jsonrpc": "2.0", "method": method, "id": rid}
    if params:
        body["params"] = params
    raw = json.dumps(body, ensure_ascii=False)
    resp = server.handle_request(raw)
    return json.loads(resp)


# ====================================================================
# 测试用例
# ====================================================================

def test_initialize():
    print("=" * 60)
    print("test_initialize — 测试 initialize 方法")
    print("=" * 60)

    server = MCPServer()
    resp = _make_request(server, "initialize")

    assert resp.get("jsonrpc") == "2.0", f"缺少 jsonrpc 字段: {resp}"
    assert "result" in resp, f"缺少 result 字段: {resp}"
    assert "serverInfo" in resp["result"], f"缺少 serverInfo: {resp}"
    assert resp["result"]["serverInfo"]["name"] == "douyin-crew-mcp"
    assert "capabilities" in resp["result"]
    assert "tools" in resp["result"]["capabilities"]

    print(f"  [OK] initialize 成功: {resp['result']['serverInfo']}")
    print()


def test_tools_list():
    print("=" * 60)
    print("test_tools_list — 测试 tools/list 接口")
    print("=" * 60)

    server = MCPServer()
    resp = _make_request(server, "tools/list")

    # JSON-RPC 2.0 基础验证
    assert resp.get("jsonrpc") == "2.0", f"缺少 jsonrpc 字段"
    assert "result" in resp, f"缺少 result 字段"
    assert "tools" in resp["result"], f"缺少 tools 列表"
    assert resp.get("id") == 1, f"id 不匹配"

    tools = resp["result"]["tools"]
    print(f"  共注册 {len(tools)} 个工具:\n")

    for t in tools:
        # 每个工具的字段验证
        assert "name" in t, f"工具缺少 name: {t}"
        assert "description" in t, f"工具 {t['name']} 缺少 description"
        assert "inputSchema" in t, f"工具 {t['name']} 缺少 inputSchema"
        schema = t["inputSchema"]
        assert schema.get("type") == "object", f"工具 {t['name']} inputSchema.type 不是 object"
        assert "properties" in schema, f"工具 {t['name']} inputSchema 缺少 properties"

        print(f"  [Tool] {t['name']}")
        print(f"     描述: {t['description']}")
        req = schema.get("required", [])
        print(f"     必填参数: {req}")
        print()

    # 验证至少有注册的工具
    assert len(tools) > 0, "至少应注册一个工具"

    print(f"  [OK] tools/list 成功，共 {len(tools)} 个工具")
    print()


def test_tools_call_speech_to_text_invalid():
    """测试 tools/call — 传不合法的路径（应返回错误而非崩溃）"""
    print("=" * 60)
    print("test_tools_call — 测试 tools/call 接口（非法路径）")
    print("=" * 60)

    server = MCPServer()
    resp = _make_request(server, "tools/call", {
        "name": "speech_to_text",
        "arguments": {"audio_path": "/nonexistent/file.mp3"},
    })

    # JSON-RPC 2.0 验证
    assert resp.get("jsonrpc") == "2.0"

    # 结果中应包含 content
    assert "result" in resp, f"缺少 result: {resp}"
    result = resp["result"]
    assert "content" in result, f"缺少 content: {result}"
    assert len(result["content"]) > 0
    assert result["content"][0]["type"] == "text"

    print(f"  [OK] speech_to_text 非法路径调用成功（未崩溃）")
    print(f"     响应: {result['content'][0]['text'][:80]}...")
    print()


def test_tools_call_unknown_tool():
    """测试 tools/call — 调用不存在的工具"""
    print("=" * 60)
    print("test_tools_call — 测试 tools/call（未知工具）")
    print("=" * 60)

    server = MCPServer()
    resp = _make_request(server, "tools/call", {
        "name": "nonexistent_tool",
        "arguments": {},
    })

    # 应返回错误
    assert resp.get("jsonrpc") == "2.0"
    assert "result" in resp, f"未知工具应返回 result (isError=true): {resp}"
    assert resp["result"].get("isError") == True, f"应标记 isError"

    print(f"  [OK] 未知工具返回标准错误")
    print(f"     响应: {resp['result']}")
    print()


def test_invalid_method():
    """测试不存在的 method"""
    print("=" * 60)
    print("test_invalid_method — 测试不存在的 method")
    print("=" * 60)

    server = MCPServer()
    resp = _make_request(server, "unknown_method")

    assert resp.get("jsonrpc") == "2.0"
    assert "error" in resp, f"应返回 error: {resp}"
    assert resp["error"]["code"] == ErrorCode.INVALID_PARAMS

    print(f"  [OK] 未知 method 返回 {resp['error']}")
    print()


def test_invalid_json():
    """测试非法 JSON"""
    print("=" * 60)
    print("test_invalid_json — 测试非法 JSON")
    print("=" * 60)

    server = MCPServer()
    resp = server.handle_request("这不是JSON")
    parsed = json.loads(resp)

    assert parsed.get("jsonrpc") == "2.0"
    assert "error" in parsed
    assert parsed["error"]["code"] == ErrorCode.PARSE_ERROR

    print(f"  [OK] 非法 JSON 返回 {parsed['error']}")
    print()


def test_tools_list_rag_search():
    """验证 rag_search 工具的 inputSchema"""
    print("=" * 60)
    print("test_tools_list — 验证 rag_search 的 inputSchema")
    print("=" * 60)

    server = MCPServer()
    resp = _make_request(server, "tools/list")
    tools = resp["result"]["tools"]

    rag = next((t for t in tools if t["name"] == "rag_search"), None)
    assert rag is not None, "rag_search 未注册"

    schema = rag["inputSchema"]
    assert "query" in schema["properties"], "缺少 query 参数"
    assert "query" in schema.get("required", []), "query 不是必填"

    print(f"  [OK] rag_search schema 验证通过")
    print(f"     properties: {list(schema['properties'].keys())}")
    print(f"     required: {schema.get('required')}")
    print()


# ====================================================================
# 主入口
# ====================================================================

if __name__ == "__main__":
    tests = [
        test_initialize,
        test_tools_list,
        test_tools_call_speech_to_text_invalid,
        test_tools_call_unknown_tool,
        test_invalid_method,
        test_invalid_json,
        test_tools_list_rag_search,
    ]

    passed = 0
    failed = 0

    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {test.__name__} 失败: {e}")
            import traceback
            traceback.print_exc()
            failed += 1
        print()

    print("=" * 60)
    print(f"  测试完成: {passed} 通过, {failed} 失败")
    print("=" * 60)

    sys.exit(0 if failed == 0 else 1)