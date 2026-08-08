"""
抖音多智能体内容聚合系统 — 会话式智能交互界面

架构:
  - 左栏: 会话列表（新建/切换/删除）
  - 右区: 智能体对话窗口（可滚动查看上下文）
  - 底栏: 输入框 + 发送
  - 后端: Qwen 3.7-Max (DashScope) 驱动意图识别与内容生成

使用方式:
  streamlit run ui/main.py
"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import requests
import streamlit as st

# ── 页面配置 ──────────────────────────────────────────────
st.set_page_config(
    page_title="Douyin Crew — 智能助手",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── 常量 ──────────────────────────────────────────────────
from utils.config import settings

API_BASE = f"http://localhost:{settings.API_PORT}/api"
CONVERSATIONS_FILE = Path("./data/conversations.json")
DASHSCOPE_API_KEY = settings.DASHSCOPE_API_KEY
DASHSCOPE_BASE = settings.QWEN_BASE_URL
QWEN_MODEL = "qwen3.5-flash"  # Qwen 3.5-flash 模型，用于快速响应和生成内容

# 确保 data 目录存在
Path("./data").mkdir(parents=True, exist_ok=True)

# ── 会话管理 ──────────────────────────────────────────────


def load_conversations() -> List[Dict[str, Any]]:
    if CONVERSATIONS_FILE.exists():
        try:
            data = json.loads(CONVERSATIONS_FILE.read_text("utf-8"))
            # 确保每条会话都有 id
            for c in data:
                if "id" not in c:
                    c["id"] = str(datetime.now().timestamp())
            return data
        except Exception:
            pass
    return []


def save_conversations(convs: List[Dict[str, Any]]) -> None:
    CONVERSATIONS_FILE.write_text(
        json.dumps(convs, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def get_current_conversation() -> Dict[str, Any]:
    convs = st.session_state.conversations
    cid = st.session_state.current_cid
    for c in convs:
        if c["id"] == cid:
            return c
    # fallback: 创建默认会话
    new_c = {"id": cid, "title": "新会话", "messages": []}
    convs.append(new_c)
    save_conversations(convs)
    return new_c


def update_conversation_title(cid: str, first_msg: str) -> None:
    """根据第一条用户消息自动生成会话标题（取前 20 字）"""
    for c in st.session_state.conversations:
        if c["id"] == cid:
            title = first_msg.strip()[:20]
            if len(first_msg) > 20:
                title += "…"
            c["title"] = title
            save_conversations(st.session_state.conversations)
            break


# ── Qwen 3.7-Max 调用 ─────────────────────────────────


def call_qwen(
    messages: List[Dict[str, str]],
    system_prompt: str = "",
    temperature: float = 0.3,
    max_tokens: int = 1024,
) -> str:
    """调用 Qwen 3.7-Max（通过 DashScope OpenAI 兼容接口）

    约束: system_prompt 控制输出简洁性，max_tokens 限制长度。
    """
    from openai import OpenAI

    client = OpenAI(
        api_key=DASHSCOPE_API_KEY or "not_set",
        base_url=DASHSCOPE_BASE,
    )
    msgs = []
    if system_prompt:
        msgs.append({"role": "system", "content": system_prompt})
    msgs.extend(messages)

    try:
        resp = client.chat.completions.create(
            model=QWEN_MODEL,
            messages=msgs,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return resp.choices[0].message.content or ""
    except Exception as e:
        return f"【LLM 调用失败】{type(e).__name__}: {e}"


# ── 意图识别与动作路由 ──────────────────────────────


# 系统提示词 — 强制输出简洁
COMPACT_SYSTEM = """你是一个专业的抖音视频分析助手。
回答要求：
1. 只输出核心信息，不要废话、不要客套、不要总结
2. 用简洁的中文，关键词优先
3. 列表形式呈现，不要大段文字
4. 不知道就说"无法获取"，不要编造
5. 输出控制在 200 字以内
"""


def parse_crawl_type(user_input: str) -> str:
    """解析爬取类型: video / audio / both"""
    # 优先检测"音频"关键词（含"的音频"、"爬取音频"、"下载音频"等）
    has_audio = bool(re.search(r"(的音频|音频$|音频\s|爬取音频|下载音频|只.*音频|仅.*音频)", user_input))
    has_video = bool(re.search(r"(的视频|视频$|视频\s|爬取视频|下载视频|只.*视频|仅.*视频)", user_input))
    if has_audio and not has_video:
        return "audio"
    if has_video and not has_audio:
        return "video"
    return "both"


def needs_analysis(user_input: str) -> bool:
    """判断用户是否要求分析视频内容"""
    return bool(re.search(r"(主要表达|讲了什么|说什么|内容|主题|分析|总结|摘要)", user_input))


def execute_crawl(url: str, crawl_type: str = "both") -> tuple:
    """执行爬取并通过工作流进行分析，返回 (回复文本, video_id)"""
    type_label = {"video": "视频", "audio": "音频", "both": "视频和音频"}
    notice = f"🔍 正在爬取{type_label.get(crawl_type, '')}: {url}"

    # 1. 调用爬虫 API 下载视频/音频
    try:
        resp = requests.post(
            f"{API_BASE}/crawler/start",
            json={"urls": [url], "crawl_type": crawl_type, "auto_monitor": False},
            timeout=120,
        )
        data = resp.json()
        if data.get("success"):
            results = data.get("data", {}).get("results", [])
            parts = [notice, ""]
            vid = ""
            for r in results:
                if r.get("status") == "success":
                    vid = r.get("video_id", "")
                    title = r.get("title", "")
                    parts.append(f"✅ 爬取成功 | ID: {vid}")
                    if title:
                        parts.append(f"📹 标题: {title}")
                else:
                    parts.append(f"❌ 失败: {r.get('error', '未知')}")
            
            # 2. 触发完整工作流（语音转文字 → 分析 → PDF → 知识入库）
            if vid:
                parts.append(f"⏳ 工作流处理中…")
                try:
                    r2 = requests.post(
                        f"{API_BASE}/workflow/run",
                        json={"url": url, "keyword": ""},
                        timeout=600,  # 工作流可能耗时较长
                    )
                    wf_data = r2.json()
                    if wf_data.get("success"):
                        # 使用工作流返回的正确 video_id 替换短码
                        wf_vid = wf_data.get("video_id", "")
                        if wf_vid:
                            vid = wf_vid
                        steps = wf_data.get("steps", {})
                        step_labels = []
                        if steps.get("download"): step_labels.append("下载")
                        if steps.get("extract"): step_labels.append("语音转文字")
                        if steps.get("analyze"): step_labels.append("内容分析")
                        if steps.get("generate_report"): step_labels.append("PDF报告")
                        if steps.get("process_pdf"): step_labels.append("PDF预处理")
                        if steps.get("ingest"): step_labels.append("知识入库")
                        parts.append(f"✅ 工作流完成: {' → '.join(step_labels)}")
                    else:
                        errors = wf_data.get("errors", {})
                        err_msg = "; ".join(f"{k}={v}" for k, v in errors.items()) if errors else "工作流执行异常"
                        parts.append(f"⚠️ 工作流部分失败: {err_msg}")
                except Exception as e:
                    parts.append(f"⚠️ 工作流调用异常: {type(e).__name__}")
            
            return "\n".join(parts), vid
        else:
            return f"{notice}\n\n❌ 爬取请求失败: {data.get('message', '')}", ""
    except Exception as e:
        return f"{notice}\n\n❌ 请求异常: {type(e).__name__}: {e}", ""


def execute_query(question: str, video_id: str = "") -> str:
    """查询知识库获取答案"""
    # 先尝试知识库检索
    try:
        payload = {"question": question, "top_k": 3, "similarity_threshold": 0.6}
        if video_id:
            payload["video_id"] = video_id
        resp = requests.post(
            f"{API_BASE}/knowledge/query",
            json=payload,
            timeout=30,
        )
        data = resp.json()
        answer = data.get("answer", "")
        confidence = data.get("confidence", 0)

        if answer and confidence > 0.5:
            # 高置信度 → 直接使用知识库结果
            brief = call_qwen(
                [
                    {"role": "user", "content": f"请用一句话极简回答（20字内）：{question}"},
                    {"role": "assistant", "content": answer[:500]},
                ],
                COMPACT_SYSTEM,
                max_tokens=200,
            )
            lines = [brief, ""]
            for src in data.get("sources", [])[:2]:
                lines.append(f"📎 来源: {src.get('video_id', '?')} (相似度 {src.get('similarity', 0):.2f})")
            return "\n".join(lines)
        elif answer and confidence > 0.3:
            # 中等置信度 → 使用知识库结果但标注置信度偏低
            lines = [f"📋 相关分析（置信度 {confidence:.2f}，偏低仅供参考）：", ""]
            # 直接用 LLM 基于检索结果做精简回答
            brief = call_qwen(
                [
                    {"role": "user", "content": f"基于以下信息回答：{question}"},
                    {"role": "assistant", "content": answer[:500]},
                ],
                COMPACT_SYSTEM,
                max_tokens=200,
            )
            lines.append(brief)
            return "\n".join(lines)
        else:
            # 知识库无结果或置信度过低，降级：用 Qwen 直接回答
            return call_qwen(
                [{"role": "user", "content": f"回答以下问题，不知道就说不知道，不要编造：{question}"}],
                COMPACT_SYSTEM,
                max_tokens=300,
            )
    except Exception as e:
        return f"【查询异常】{type(e).__name__}: {e}"


def get_analysis_summary(video_id: str, video_url: str = "") -> str:
    """查询知识库获取视频分析结果（工作流完成后知识库已更新）"""
    if video_id:
        return execute_query(f"视频 {video_url or video_id} 主要表达什么", video_id=video_id)
    return execute_query(f"视频 主要表达什么")


def execute_chat(user_input: str) -> str:
    """通用对话"""
    return call_qwen(
        [{"role": "user", "content": user_input}],
        COMPACT_SYSTEM,
        temperature=0.5,
        max_tokens=512,
    )


def route_agent(messages: List[Dict], user_input: str) -> str:
    """路由决策：先规则后 LLM，确保 context 分支可靠

    规则（按优先级）：
      1. 用户消息包含 v.douyin.com 链接 → crawl
      2. video_context 缓存有 video_id → context
      3. 最近助手回复包含爬取结果（"爬取成功" / "工作流完成"）→ context
      4. 以上都不满足 → LLM 兜底判断 crawl / rag
    """
    # 规则1: 用户消息包含新链接 → crawl
    if re.search(r"v\.douyin\.com|douyin\.com", user_input):
        return "crawl"

    # 规则2: video_context 缓存不为空 → context
    ctx = st.session_state.get("video_context", {})
    if ctx.get("video_id"):
        return "context"

    # 规则3: 对话历史中任何助手回复包含爬取结果 → context
    # 即使 video_context 丢失（如页面刷新），也能根据对话历史识别
    # 遍历所有历史消息，不限于最近一条（避免上次被 RAG 回答覆盖）
    for msg in reversed(messages):
        if msg["role"] == "assistant":
            content = msg.get("content", "")
            if "爬取成功" in content or "工作流完成" in content:
                return "context"

    # 规则4: 都没有 → LLM 兜底判断 crawl / rag
    history_lines = []
    for msg in messages[-8:]:
        role = "用户" if msg["role"] == "user" else "助手"
        content = msg["content"].strip()[:300]
        history_lines.append(f"{role}: {content}")
    history_str = "\n".join(history_lines) if history_lines else "（无历史对话）"

    system_prompt = f"""你是一个会话路由决策助手。根据当前用户消息和对话历史，判断应该进入哪个分支。

可选分支（只输出一个词，不要多余文字）：
1. crawl - 用户消息中包含新的抖音视频链接（v.douyin.com / douyin.com），需要启动爬虫下载
2. rag - 用户没有提供新链接，需要从知识库检索

对话历史（最近8条）：
{history_str}

当前用户消息：{user_input}

请只输出一个词：crawl / rag"""

    try:
        decision = call_qwen(
            [{"role": "user", "content": system_prompt}],
            max_tokens=20,
            temperature=0.1,
        )
        decision = decision.strip().lower()
        if decision not in ("crawl", "rag"):
            return "rag"
        return decision
    except Exception:
        return "rag"


# ── Streamlit UI ─────────────────────────────────────


def init_session_state():
    if "conversations" not in st.session_state:
        st.session_state.conversations = load_conversations()
        if not st.session_state.conversations:
            st.session_state.conversations = [
                {"id": "default", "title": "新会话", "messages": []}
            ]
            save_conversations(st.session_state.conversations)
    if "current_cid" not in st.session_state:
        st.session_state.current_cid = st.session_state.conversations[0]["id"]
    # 缓存上次爬取的视频上下文，供后续追问直接使用（不向量检索）
    if "video_context" not in st.session_state:
        # 尝试从当前会话的持久化数据恢复
        _conv = get_current_conversation()
        st.session_state.video_context = _conv.get("video_context", {})


def render_sidebar():
    """左侧会话导航栏"""
    with st.sidebar:
        st.markdown("## 🤖 Douyin Crew")
        st.markdown("---")

        # 新建会话
        if st.button("＋ 新建会话", use_container_width=True, type="primary"):
            cid = str(datetime.now().timestamp())
            st.session_state.conversations.insert(0, {
                "id": cid, "title": "新会话", "messages": []
            })
            st.session_state.current_cid = cid
            save_conversations(st.session_state.conversations)
            st.rerun()

        st.markdown("---")
        st.markdown("#### 会话列表")

        # 会话列表
        convs = st.session_state.conversations
        to_delete = None
        for c in convs:
            col1, col2 = st.columns([5, 1])
            with col1:
                is_active = c["id"] == st.session_state.current_cid
                btn_type = "primary" if is_active else "secondary"
                if st.button(c["title"], key=f"c_{c['id']}", use_container_width=True, type=btn_type):
                    st.session_state.current_cid = c["id"]
                    st.rerun()
            with col2:
                if len(convs) > 1:
                    if st.button("✕", key=f"del_{c['id']}"):
                        to_delete = c["id"]

        # 删除会话（延迟执行避免迭代冲突）
        if to_delete:
            st.session_state.conversations = [
                c for c in st.session_state.conversations if c["id"] != to_delete
            ]
            if st.session_state.current_cid == to_delete:
                st.session_state.current_cid = st.session_state.conversations[0]["id"]
            save_conversations(st.session_state.conversations)
            st.rerun()

        st.markdown("---")
        st.caption(f"模型: {QWEN_MODEL}")
        st.caption(f"会话数: {len(convs)}")

        # ── 个人文档知识库 ──────────────────────────────
        st.markdown("---")
        with st.expander("📄 个人文档知识库", expanded=False):
            st.caption("上传文档自动分块入库，入库后可在对话中查询")

            uploaded_file = st.file_uploader(
                "选择文件",
                type=["pdf", "docx", "doc", "xlsx", "xls", "pptx", "ppt"],
                label_visibility="collapsed",
                key="doc_uploader",
            )

            if uploaded_file is not None:
                with st.spinner(f"正在处理: {uploaded_file.name}（解析 → 分块 → 向量化 → 入库）"):
                    try:
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        resp = requests.post(
                            f"{API_BASE}/v1/documents/upload",
                            files=files,
                            timeout=300,
                        )
                        data = resp.json()
                        if data.get("success"):
                            doc = data.get("document", {})
                            st.success(
                                f"✅ {uploaded_file.name}\n"
                                f"入库 {data.get('inserted', 0)} 条分块 | "
                                f"字符 {doc.get('char_count', 0):,}"
                            )
                        else:
                            st.error(f"❌ {data.get('message', '处理失败')}")
                    except Exception as e:
                        st.error(f"❌ 上传异常: {type(e).__name__}: {e}")

            # 文档列表
            try:
                resp = requests.get(f"{API_BASE}/v1/documents/list", timeout=10)
                data = resp.json()
                if data.get("success"):
                    docs = data.get("documents", [])
                    if docs:
                        st.markdown(f"**已入库文档 ({len(docs)})**")
                        for d in docs[:10]:
                            status_icon = "✅" if d["status"] == "completed" else "❌" if d["status"] == "failed" else "⏳"
                            size_str = f"{d['file_size'] / 1024:.0f}KB" if d['file_size'] < 1024 * 1024 else f"{d['file_size'] / 1024 / 1024:.1f}MB"
                            st.caption(f"{status_icon} {d['filename']} ({size_str})")
            except Exception:
                pass


def render_chat():
    """右侧对话主区域"""
    # 检测会话切换：切换到新会话时恢复其 video_context
    if "_prev_cid" not in st.session_state:
        st.session_state._prev_cid = st.session_state.current_cid
    elif st.session_state._prev_cid != st.session_state.current_cid:
        st.session_state._prev_cid = st.session_state.current_cid
        _conv = get_current_conversation()
        st.session_state.video_context = _conv.get("video_context", {})

    conv = get_current_conversation()
    messages = conv["messages"]

    st.markdown(
        """
        <style>
        .stChatFloatingInputContainer {
            bottom: 0;
            padding: 1rem 2rem;
            background: white;
            border-top: 1px solid #eee;
        }
        .chat-container {
            max-width: 900px;
            margin: 0 auto;
            padding-bottom: 80px;
        }
        .msg-user {
            background: #e8f4fd;
            padding: 10px 16px;
            border-radius: 12px;
            margin: 8px 0;
            max-width: 75%;
            margin-left: auto;
        }
        .msg-assistant {
            background: #f0f0f0;
            padding: 10px 16px;
            border-radius: 12px;
            margin: 8px 0;
            max-width: 85%;
        }
        .msg-label {
            font-size: 12px;
            color: #888;
            margin-bottom: 4px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # 标题
    st.markdown(f"## 💬 {conv['title']}")
    st.markdown("---")

    # 对话历史（可滚动）
    chat_container = st.container()
    msg_to_delete = None
    with chat_container:
        if not messages:
            st.info("👋 输入指令开始使用。\n\n例如：\n- `爬取 https://www.douyin.com/video/xxx`\n- `这个视频讲了什么？`\n- `帮我分析之前爬取的视频`")

        for idx, msg in enumerate(messages):
            role = msg["role"]
            content = msg["content"]
            if role == "user":
                col1, col2 = st.columns([10, 1])
                with col1:
                    st.markdown(f"**🧑 你**\n{content}")
                with col2:
                    st.markdown("")
                    if st.button("✕", key=f"del_msg_{idx}", help="删除此问答"):
                        msg_to_delete = idx
            else:
                st.markdown(f"**🤖 助手**\n{content}")
            st.markdown("---")

    # 延迟删除问答对（避免迭代冲突）
    if msg_to_delete is not None:
        # 删除用户消息及其后的助手回复（如存在）
        if msg_to_delete + 1 < len(messages) and messages[msg_to_delete + 1]["role"] == "assistant":
            del messages[msg_to_delete:msg_to_delete + 2]
        else:
            del messages[msg_to_delete]
        save_conversations(st.session_state.conversations)
        st.rerun()

    # 底部输入
    prompt = st.chat_input("输入指令，例如「爬取抖音视频...」或「这个视频讲了什么？」")
    if prompt:
        # 1. 添加用户消息
        messages.append({"role": "user", "content": prompt, "time": datetime.now().isoformat()})
        if len(messages) == 1:
            update_conversation_title(conv["id"], prompt)

        # 2. 显示用户消息
        with chat_container:
            st.markdown(f"**🧑 你**\n{prompt}")
            st.markdown("---")

        # 3. 处理消息 — 路由 Agent 决策分支
        with st.spinner("🤖 思考中…"):
            intent = route_agent(messages, prompt)

            if intent == "crawl":
                # 提取URL：排除中文/空白/反引号等非URL字符
                urls = re.findall(r"https?://[a-zA-Z0-9./_?=&%-]+", prompt)
                raw_url = urls[0] if urls else ""
                # URL有效性校验：必须是以http开头的有效链接
                if not raw_url.startswith("http"):
                    reply = "未检测到有效的抖音链接，请提供正确的视频链接。"
                    vid = ""
                else:
                    url = raw_url
                    # 先尝试解析URL：检查是否已处理过，避免重复爬取
                    resolved_vid = ""
                    try:
                        r_resolve = requests.get(f"{API_BASE}/videos/resolve", params={"url": url}, timeout=10)
                        if r_resolve.ok:
                            resolved_data = r_resolve.json()
                            resolved_vid = resolved_data.get("video_id", "")
                    except Exception:
                        pass  # 解析失败不影响主流程

                    if resolved_vid:
                        # 已有处理记录，跳过爬取，直接获取分析结果
                        vid = resolved_vid
                        reply = f"✅ 该链接已处理过，正在获取分析结果 | ID: {vid}"
                    else:
                        # 未处理过，正常爬取+工作流
                        crawl_type = parse_crawl_type(prompt)
                        reply, vid = execute_crawl(url, crawl_type)

                # 爬取成功后缓存视频上下文，供后续 context 分支直接使用
                if vid:
                    ctx = {"video_id": vid, "url": url}
                    try:
                        # 获取分析摘要
                        r_summary = requests.get(f"{API_BASE}/analysis/summary/{vid}", timeout=10)
                        if r_summary.ok:
                            sd = r_summary.json()
                            ctx["summary"] = sd.get("summary", "")
                            ctx["keywords"] = sd.get("keywords", [])
                        # 获取视频信息
                        r_video = requests.get(f"{API_BASE}/videos/{vid}", timeout=10)
                        if r_video.ok:
                            vd = r_video.json()
                            ctx["title"] = vd.get("title", "")
                            ctx["author"] = vd.get("author", "")
                    except Exception:
                        # 部分 API 失败不影响基本缓存（video_id + url 一定被缓存）
                        pass
                    st.session_state.video_context = ctx
                    # 持久化到会话数据中，重启后不丢失
                    conv = get_current_conversation()
                    conv["video_context"] = ctx
                    save_conversations(st.session_state.conversations)

                    # 判断是否需要分析：当前消息包含分析需求，或上一条用户消息是视频相关问题
                    should_analyze = needs_analysis(prompt)
                    if not should_analyze:
                        # 检查上一条用户消息是否为视频相关问题
                        for msg in reversed(messages[:-1]):
                            if msg["role"] == "user":
                                prev_content = msg.get("content", "")
                                if needs_analysis(prev_content):
                                    should_analyze = True
                                break

                    if should_analyze:
                        analysis_reply = get_analysis_summary(vid, url)
                        if "无法获取" not in analysis_reply and "不知道" not in analysis_reply:
                            reply += f"\n\n---\n**📋 内容分析**\n{analysis_reply}"

            elif intent == "context":
                # 直接使用缓存视频上下文回答，不向量检索
                # 优先从 st.session_state 获取，若为空则从会话数据恢复
                ctx = st.session_state.get("video_context", {})
                if not ctx.get("video_id"):
                    _conv = get_current_conversation()
                    ctx = _conv.get("video_context", {})
                    st.session_state.video_context = ctx
                title = ctx.get("title", "未知标题")
                summary = ctx.get("summary", "")
                keywords = ctx.get("keywords", [])
                kw_str = "、".join(keywords[:5]) if keywords else "无"
                video_url = ctx.get("url", "未知链接")

                context_prompt = f"""基于以下视频信息回答用户问题。

视频链接：{video_url}
视频标题：{title}
视频摘要：{summary}
关键词：{kw_str}

用户问题：{prompt}

请用简洁的语言回答。"""
                reply = call_qwen(
                    [{"role": "user", "content": context_prompt}],
                    COMPACT_SYSTEM,
                    max_tokens=512,
                )

            elif intent == "rag":
                # 无缓存视频数据，走知识库检索（带 video_id 精确匹配）
                ctx = st.session_state.get("video_context", {})
                if not ctx.get("video_id"):
                    _conv = get_current_conversation()
                    ctx = _conv.get("video_context", {})
                video_id = ctx.get("video_id", "")
                reply = execute_query(prompt, video_id=video_id)

            else:
                reply = execute_chat(prompt)

        # 4. 添加助手回复
        messages.append({"role": "assistant", "content": reply, "time": datetime.now().isoformat()})
        save_conversations(st.session_state.conversations)

        # 5. 显示回复并强制刷新
        with chat_container:
            st.markdown(f"**🤖 助手**\n{reply}")
            st.markdown("---")
        st.rerun()


# ── 入口 ──────────────────────────────────────────────


def main():
    init_session_state()
    render_sidebar()
    render_chat()


if __name__ == "__main__":
    main()