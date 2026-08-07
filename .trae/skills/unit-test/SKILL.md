---
name: "unit-test"
description: "为项目编写 pytest 单元测试，覆盖正常、异常、边界用例，并生成 Allure 测试报告。Invoke when user says /unit-test or asks to write/run unit tests."
---

# Unit Test — 单元测试

用于为项目模块编写 **pytest 单元测试**，要求覆盖 **正常路径、异常路径、边界条件** 三类用例，并使用 **Allure** 生成可视化测试报告。

## 何时调用

- 用户说「编写单元测试」「运行单元测试」「/unit-test」等
- 用户要求为特定模块添加测试覆盖
- 需要在提交代码前验证模块的正确性
- 用户要求生成测试报告

## 测试编写规范

### 1. 测试文件结构

所有测试文件统一放在项目根目录的 `tests/unit/` 下，按模块组织：

```
tests/
  unit/
    ├── conftest.py          # 共享 fixtures
    ├── test_utils.py
    ├── test_tools/
    │   ├── test_tts.py
    │   └── test_image_gen.py
    ├── test_rag/
    │   ├── test_embedding.py
    │   └── test_retriever.py
    └── test_agents/
        ├── test_roles.py
        └── test_tasks.py
```

### 2. 用例覆盖要求

每个测试函数必须标注对应的用例类型标签：

```python
import pytest
import allure

@allure.epic("模块名称")
@allure.feature("子功能名称")
class TestSomething:

    @allure.story("正常路径")
    @pytest.mark.normal
    def test_normal_case(self):
        """正常输入应返回预期结果"""
        ...

    @allure.story("异常路径")
    @pytest.mark.exception
    def test_invalid_input_raises_error(self):
        """非法输入应抛出合理异常"""
        ...

    @allure.story("边界条件")
    @pytest.mark.boundary
    def test_empty_input(self):
        """空输入应返回空结果或默认值"""
        ...

    @allure.story("边界条件")
    @pytest.mark.boundary
    def test_max_length_input(self):
        """超长输入应截断或报错"""
        ...
```

### 3. 测试类型覆盖

| 用例类型 | 覆盖率要求 | 示例 |
|---------|-----------|------|
| **正常路径** | 100% | 合法输入返回正确结果 |
| **异常路径** | 100% | 非法参数、缺失依赖、网络超时抛出合理异常 |
| **边界条件** | 关键边界 | 空值、None、空列表、极大/极小值、特殊字符 |

### 4. Mock 策略

- 使用 `pytest-mock` 或 `unittest.mock` 隔离外部依赖（API 调用、数据库、文件系统）
- 对所有外部 HTTP 调用使用 `responses` 或 `httpx-mock`
- 对所有数据库操作使用内存数据库或 mock
- Mock 的配置集中在 `conftest.py` 的 fixtures 中

```python
# conftest.py 示例
import pytest
from unittest.mock import patch, MagicMock

@pytest.fixture
def mock_llm_response():
    """Mock LLM API 返回"""
    with patch("app.tools.llm_client.generate") as mock:
        mock.return_value = "生成结果"
        yield mock

@pytest.fixture
def mock_db_session():
    """Mock 数据库会话"""
    with patch("app.infrastructure.database.get_session") as mock:
        mock.return_value = MagicMock()
        yield mock
```

## 运行测试

### 基本运行

```bash
# 运行所有单元测试
pytest tests/unit/ -v

# 运行指定模块
pytest tests/unit/test_tools/ -v

# 按用例类型运行
pytest tests/unit/ -v -m normal
pytest tests/unit/ -v -m exception
pytest tests/unit/ -v -m boundary
```

### 生成 Allure 报告

```bash
# 运行测试并收集 Allure 结果
pytest tests/unit/ --alluredir=reports/allure-results

# 生成 Allure HTML 报告
allure generate reports/allure-results -o reports/allure-report --clean

# 打开 Allure 报告
allure open reports/allure-report
```

### 带覆盖率运行

```bash
# 运行测试并生成覆盖率报告
pytest tests/unit/ --cov=app --cov-report=html:reports/coverage --cov-report=term-missing

# 同时生成 Allure 报告
pytest tests/unit/ --alluredir=reports/allure-results --cov=app --cov-report=html:reports/coverage
```

## 验证标准

执行完成后检查以下内容：

1. ✅ 所有正常路径用例通过
2. ✅ 所有异常路径用例通过（正确抛出/处理异常）
3. ✅ 关键边界条件用例通过
4. ✅ Allure 报告生成成功（`reports/allure-report/index.html` 可访问）
5. ✅ 代码覆盖率 >= 80%（核心模块 >= 90%）

## 常用 Allure 装饰器

| 装饰器 | 用途 |
|--------|------|
| `@allure.epic("模块")` | 模块级分类 |
| `@allure.feature("功能")` | 功能级分类 |
| `@allure.story("场景")` | 场景描述 |
| `@allure.title("用例标题")` | 自定义用例标题 |
| `@allure.description("描述")` | 用例详细描述 |
| `@allure.severity(allure.severity_level.CRITICAL)` | 严重级别 |
| `@allure.link("url")` | 关联链接 |
| `@allure.issue("bug_id")` | 关联 Bug |

## 依赖安装

```bash
pip install pytest pytest-cov pytest-mock allure-pytest responses httpx-mock
# 如果需要 Allure CLI（生成报告）
# 通过 scoop 安装：scoop install allure
# 或从 https://github.com/allure-framework/allure2/releases 下载
```