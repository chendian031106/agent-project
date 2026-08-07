"""
抖音视频爬取工具 - 基于 Playwright 浏览器自动化

核心策略：
  1. 使用 Playwright 启动真实 Chromium 浏览器，绕过 JS 反爬检测
  2. 注入反检测脚本，禁用 webdriver 标志
  3. 随机 UA/视口/延迟，模拟真实用户行为
  4. 拦截页面 API 响应获取视频数据
  5. 支持 Cookie 登录（提高成功率）

所有对外暴露的方法均使用 @tool 注解，供智能体调用。
"""

import json
import os
import random
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from langchain.tools import tool
from pydantic import BaseModel, Field

from utils.config import settings
from utils.logger import logger

# ============ Pydantic 数据模型 ============


class VideoInfo(BaseModel):
    """抖音视频完整元数据"""

    video_id: str = Field(default="", description="抖音视频唯一ID")
    author: str = Field(default="", description="博主昵称")
    author_id: str = Field(default="", description="博主抖音号")
    title: str = Field(default="", description="视频标题")
    description: str = Field(default="", description="视频简介")
    publish_time: str = Field(default="", description="发布时间（ISO 8601格式）")
    like_count: int = Field(default=0, description="点赞数")
    comment_count: int = Field(default=0, description="评论数")
    collect_count: int = Field(default=0, description="收藏数")
    share_count: int = Field(default=0, description="分享数")
    duration: int = Field(default=0, description="视频时长（秒）")
    file_path: str = Field(default="", description="本地保存的视频文件绝对路径")


class CrawlResult(BaseModel):
    """爬取操作的统一返回结果"""

    success: bool
    data: Any = None
    error: Optional[str] = None
    count: int = 0


# ============ 常量 ============

USER_AGENTS: List[str] = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
]

# 抖音视频详情 API 路径模式
DOUYIN_DETAIL_API_PATTERN = re.compile(r"/aweme/v1/web/aweme/detail/")
DOUYIN_POST_API_PATTERN = re.compile(r"/aweme/v1/web/aweme/post/")


# ============ DouyinCrawler 主类 ============


class DouyinCrawler:
    """抖音视频爬取工具 - 基于 Playwright

    使用 Playwright 浏览器自动化绕过反爬机制。
    所有配置从 utils.config.Settings 读取，不硬编码任何路径或参数。
    """

    def __init__(self) -> None:
        self.video_dir = Path(settings.VIDEO_STORAGE_PATH)
        self.video_dir.mkdir(parents=True, exist_ok=True)

        self.cookie_string: str = settings.DOUYIN_COOKIE or ""
        self.max_retry: int = max(1, settings.MAX_RETRY)
        self.timeout: int = max(20, settings.TIMEOUT) * 1000  # 转毫秒

        self._cookie_file_path: Optional[str] = None
        if self.cookie_string:
            self._cookie_file_path = self._write_cookie_file()

        # 检查 playwright 是否可用
        self._playwright_available = False
        try:
            import playwright  # noqa
            self._playwright_available = True
        except ImportError:
            logger.warning("playwright 未安装，请运行: pip install playwright && playwright install chromium")

        logger.info(
            f"DouyinCrawler 初始化完成 | "
            f"存储路径: {self.video_dir} | "
            f"Cookie: {'已配置' if self.cookie_string else '未配置'} | "
            f"Playwright: {'可用' if self._playwright_available else '不可用'} | "
            f"最大重试: {self.max_retry}"
        )

    # ---------- 内部工具方法 ----------

    def _write_cookie_file(self) -> str:
        """将 cookie 字符串写入临时文件"""
        try:
            cookie_file = tempfile.NamedTemporaryFile(
                mode="w", suffix=".txt", delete=False, encoding="utf-8"
            )
            cookie_file.write("# Netscape HTTP Cookie File\n")
            for item in self.cookie_string.split(";"):
                item = item.strip()
                if item and "=" in item:
                    cookie_file.write(item + "\n")
            cookie_file.close()
            logger.debug(f"Cookie 文件已创建: {cookie_file.name}")
            return cookie_file.name
        except Exception as e:
            logger.warning(f"Cookie 文件创建失败: {e}")
            return ""

    @staticmethod
    def _get_random_ua() -> str:
        return random.choice(USER_AGENTS)

    @staticmethod
    def _random_delay(min_seconds: float = 1.0, max_seconds: float = 3.0) -> None:
        delay = random.uniform(min_seconds, max_seconds)
        time.sleep(delay)

    def _is_video_downloaded(self, video_id: str, ext: str = ".mp4") -> bool:
        return (self.video_dir / f"{video_id}{ext}").exists()

    @staticmethod
    def _sanitize_filename(name: str) -> str:
        """将标题转为安全的文件名，去除#标签等冗余内容"""
        if not name:
            return ""
        # 去除 #标签（如 #智能体 #Agent #面试题）
        safe = re.sub(r"#\S+", "", name)
        # 替换 Windows 文件名非法字符
        safe = re.sub(r'[\\/*?:"<>|]', "_", safe)
        # 压缩连续空格和 _
        safe = re.sub(r"\s+", " ", safe)
        safe = re.sub(r"[_]{2,}", "_", safe)
        # 去掉首尾空白和点号
        safe = safe.strip(". _")
        # 限制长度
        safe = safe[:60]
        return safe if safe else ""

    @staticmethod
    def _get_title_filename(title: str, video_id: str, ext: str = ".mp4") -> str:
        """根据标题生成文件名，标题为空时回退到 video_id"""
        safe = DouyinCrawler._sanitize_filename(title)
        return f"{safe}{ext}" if safe else f"{video_id}{ext}"

    @staticmethod
    def _extract_video_id(url: str) -> str:
        """从 URL 中提取视频 ID

        支持格式:
        - https://www.douyin.com/video/1234567890
        - https://v.douyin.com/xxxxxxx/
        - 纯数字 ID
        """
        # 优先匹配 /video/{数字id}
        m = re.search(r"/video/(\d+)", url)
        if m:
            return m.group(1)

        # 匹配短链 v.douyin.com/xxxx
        m = re.search(r"v\.douyin\.com/([A-Za-z0-9_-]+)", url)
        if m:
            return m.group(1)

        # 如果是纯数字，直接返回
        if url.strip().isdigit():
            return url.strip()

        # 尝试提取最后一段路径
        parts = url.rstrip("/").split("/")
        return parts[-1]

    @staticmethod
    def _parse_aweme_data(aweme: dict) -> Optional[VideoInfo]:
        """从抖音 API 返回的 aweme 数据中解析 VideoInfo"""
        try:
            author = aweme.get("author", {}) or {}
            statistics = aweme.get("statistics", {}) or {}
            video = aweme.get("video", {}) or {}
            status = aweme.get("status", {}) or {}

            video_id = str(aweme.get("aweme_id", "") or "")
            if not video_id:
                video_id = str(aweme.get("id", ""))

            # 时长（毫秒转秒）
            duration = 0
            raw_duration = video.get("duration", 0)
            try:
                duration = int(raw_duration) // 1000 if raw_duration else 0
            except (ValueError, TypeError):
                duration = 0

            # 发布时间
            create_time = ""
            raw_ts = aweme.get("create_time", 0)
            if raw_ts:
                import datetime
                try:
                    create_time = datetime.datetime.fromtimestamp(
                        int(raw_ts), tz=datetime.timezone.utc
                    ).isoformat()
                except (ValueError, OSError):
                    create_time = ""

            return VideoInfo(
                video_id=video_id,
                author=str(author.get("nickname", "") or ""),
                author_id=str(author.get("unique_id", "") or author.get("short_id", "") or ""),
                title=str(aweme.get("desc", "") or "").strip(),
                description=str(aweme.get("desc", "") or "").strip(),
                publish_time=create_time,
                like_count=int(statistics.get("digg_count", 0) or 0),
                comment_count=int(statistics.get("comment_count", 0) or 0),
                collect_count=int(statistics.get("collect_count", 0) or 0),
                share_count=int(statistics.get("share_count", 0) or 0),
                duration=duration,
                file_path="",
            )
        except Exception as e:
            logger.warning(f"[解析] aweme 数据解析失败: {e}")
            return None

    @staticmethod
    def _get_video_url_from_aweme(aweme: dict) -> str:
        """从 aweme 数据中提取视频下载地址"""
        try:
            video = aweme.get("video", {}) or {}
            play_addr = video.get("play_addr", {}) or {}

            # 优先取最高清晰度
            url_list = play_addr.get("url_list", [])
            if url_list:
                # 最后一个通常是直链
                return url_list[-1]

            # 备选：play_addr 的 uri
            uri = play_addr.get("uri", "")
            if uri:
                return f"https://www.douyin.com/aweme/v1/web/aweme/detail/?aweme_id={aweme.get('aweme_id', '')}"

            # 备选：download_addr
            download_addr = video.get("download_addr", {}) or {}
            dl_urls = download_addr.get("url_list", [])
            if dl_urls:
                return dl_urls[-1]

        except Exception as e:
            logger.warning(f"[提取] 视频地址解析失败: {e}")

        return ""

    # ---------- Playwright 浏览器管理 ----------

    def _load_cookies_to_context(self, context) -> None:
        """将 cookie 字符串加载到浏览器上下文"""
        if not self.cookie_string:
            return
        try:
            cookies = []
            for item in self.cookie_string.split(";"):
                item = item.strip()
                if not item or "=" not in item:
                    continue
                name, value = item.split("=", 1)
                cookies.append({
                    "name": name.strip(),
                    "value": value.strip(),
                    "domain": ".douyin.com",
                    "path": "/",
                })
            if cookies:
                context.add_cookies(cookies)
                logger.debug(f"已加载 {len(cookies)} 个 Cookie 到浏览器上下文")
        except Exception as e:
            logger.warning(f"Cookie 加载失败: {e}")

    def _launch_playwright(self):
        """启动 Playwright 浏览器（带反检测配置）

        Returns:
            (playwright, browser, context) 三元组，调用方负责关闭
        """
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()

        browser = pw.chromium.launch(
            channel="msedge",
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-web-security",
                "--disable-features=IsolateOrigins,site-per-process",
            ],
        )

        context = browser.new_context(
            viewport={"width": random.randint(1200, 1920), "height": random.randint(768, 1080)},
            user_agent=self._get_random_ua(),
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            device_scale_factor=1,
            # 禁用权限提示
            permissions=[],
        )

        # 加载 Cookie 到浏览器上下文
        self._load_cookies_to_context(context)

        # 注入反检测脚本
        context.add_init_script("""
            // 隐藏 webdriver 特征
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            // 模拟 plugins
            Object.defineProperty(navigator, 'plugins', {
                get: () => [1, 2, 3, 4, 5],
            });
            // 模拟 languages
            Object.defineProperty(navigator, 'languages', {
                get: () => ['zh-CN', 'zh'],
            });
            // 模拟 chrome 对象
            window.chrome = { runtime: {} };
            // 覆盖权限查询
            const originalQuery = window.navigator.permissions.query;
            window.navigator.permissions.query = (parameters) => (
                parameters.name === 'notifications' ?
                    Promise.resolve({ state: Notification.permission }) :
                    originalQuery(parameters)
            );
        """)

        return pw, browser, context

    # ---------- 核心：通过 Playwright 拦截 API 获取视频数据 ----------

    def _fetch_video_data(self, video_url: str) -> Tuple[Optional[dict], Optional[str]]:
        """通过 Playwright 打开页面，拦截 API 获取视频数据

        Returns:
            (aweme_data_dict, direct_video_url) 至少一个不为 None
        """
        if not self._playwright_available:
            logger.error("[Playwright] 不可用，无法爬取")
            return None, None

        captured = {"aweme": None, "video_url": None}

        def _on_response(response):
            """拦截响应"""
            url = response.url

            # 拦截视频详情 API
            if DOUYIN_DETAIL_API_PATTERN.search(url):
                try:
                    data = response.json()
                    aweme = data.get("aweme_detail") or data.get("data", {}).get("aweme_detail")
                    if aweme:
                        captured["aweme"] = aweme
                        logger.debug(f"[Playwright] 捕获到视频详情 API: {url[:80]}")
                except Exception:
                    pass

            # 拦截视频文件请求
            if ".mp4" in url and ("video" in url.lower() or "aweme" in url.lower()):
                captured["video_url"] = url
                logger.debug(f"[Playwright] 捕获到视频流 URL")

        for attempt in range(1, self.max_retry + 1):
            pw = browser = context = None
            try:
                pw, browser, context = self._launch_playwright()
                page = context.new_page()

                # 挂载响应拦截器
                page.on("response", _on_response)

                # 导航到视频页面
                logger.info(f"[Playwright] 导航到视频页 (第 {attempt}/{self.max_retry} 次): {video_url[:80]}")
                page.goto(video_url, timeout=self.timeout, wait_until="domcontentloaded")

                # 等待页面渲染和 API 响应
                page.wait_for_timeout(random.randint(5000, 8000))

                # 尝试从页面元素中提取视频 URL
                if not captured["video_url"]:
                    try:
                        src = page.evaluate("""() => {
                            const v = document.querySelector('video');
                            if (!v) return '';
                            return v.src || v.getAttribute('src') || '';
                        }""")
                        if src and src.startswith("http"):
                            captured["video_url"] = src
                            logger.info(f"[Playwright] 从 video 标签提取到 URL")
                    except Exception:
                        pass

                # 如果仍然没有数据，滚动页面触发懒加载
                if not captured["aweme"] and not captured["video_url"]:
                    try:
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                        page.wait_for_timeout(3000)
                    except Exception:
                        pass

                # 检查是否获取到数据
                if captured["aweme"] or captured["video_url"]:
                    has_aweme = "是" if captured["aweme"] else "否"
                    has_video_url = "是" if captured["video_url"] else "否"
                    logger.info(
                        f"[Playwright] 数据获取成功 | "
                        f"aweme={has_aweme} | "
                        f"video_url={has_video_url}"
                    )
                    return captured["aweme"], captured["video_url"]

                # 未获取到数据，重试
                logger.warning(f"[Playwright] 第 {attempt} 次未获取到数据，准备重试")
                self._random_delay(2.0, 4.0)

            except Exception as e:
                logger.warning(f"[Playwright] 第 {attempt} 次异常: {type(e).__name__}: {e}")
                self._random_delay(3.0, 6.0)
            finally:
                if context:
                    try:
                        context.close()
                    except Exception:
                        pass
                if browser:
                    try:
                        browser.close()
                    except Exception:
                        pass
                if pw:
                    try:
                        pw.stop()
                    except Exception:
                        pass

        logger.error(f"[Playwright] 已重试 {self.max_retry} 次，均未获取到数据")
        return None, None

    # ---------- 视频下载 ----------

    def _download_file(self, url: str, save_path: str, timeout: int = 60) -> bool:
        """下载文件到本地

        Args:
            url: 下载地址
            save_path: 保存路径
            timeout: 超时秒数

        Returns:
            是否成功
        """
        try:
            headers = {
                "User-Agent": self._get_random_ua(),
                "Referer": "https://www.douyin.com/",
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Range": "bytes=0-",
            }

            logger.info(f"[下载] 开始下载: {Path(save_path).name} ({timeout}s 超时)")

            resp = requests.get(
                url,
                headers=headers,
                timeout=timeout,
                stream=True,
                allow_redirects=True,
            )
            resp.raise_for_status()

            total = int(resp.headers.get("content-length", 0))
            downloaded = 0

            with open(save_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)

            if total > 0 and downloaded < total:
                logger.warning(f"[下载] 文件不完整: {downloaded}/{total} bytes")
                return False

            logger.info(f"[下载] 完成: {save_path} ({downloaded} bytes)")
            return True

        except requests.exceptions.RequestException as e:
            logger.error(f"[下载] 网络错误: {type(e).__name__}: {e}")
            # 清理不完整的文件
            if os.path.exists(save_path):
                os.remove(save_path)
            return False

    # ---------- 音频提取（ffmpeg） ----------

    @staticmethod
    def _extract_audio(video_path: str, audio_path: str) -> bool:
        """使用 ffmpeg 从视频中提取音频

        Args:
            video_path: 视频文件路径
            audio_path: 输出音频文件路径

        Returns:
            是否成功
        """
        try:
            cmd = [
                "ffmpeg", "-y",
                "-i", video_path,
                "-vn",
                "-acodec", "libmp3lame",
                "-ab", "192k",
                "-ar", "44100",
                "-ac", "2",
                audio_path,
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                logger.info(f"[音频] 提取完成: {audio_path}")
                return True
            else:
                logger.error(f"[音频] ffmpeg 失败: {result.stderr[:200]}")
                return False
        except FileNotFoundError:
            logger.error("[音频] ffmpeg 未安装，无法提取音频")
            return False
        except subprocess.TimeoutExpired:
            logger.error("[音频] ffmpeg 超时")
            return False
        except Exception as e:
            logger.error(f"[音频] 提取异常: {type(e).__name__}: {e}")
            return False

    # ========== 对外暴露的方法（内部实现） ==========

    def get_video_info_impl(self, video_url: str) -> VideoInfo:
        """获取单个视频元信息

        通过 Playwright 打开页面，从 API 响应中提取完整元数据。

        Args:
            video_url: 抖音视频链接

        Returns:
            VideoInfo 对象，失败时字段均为默认值
        """
        logger.info(f"[元信息] 获取: {video_url[:80]}")

        try:
            aweme_data, _ = self._fetch_video_data(video_url)

            if aweme_data:
                info = self._parse_aweme_data(aweme_data)
                if info:
                    # 检查是否有本地文件
                    video_filename = self._get_title_filename(info.title, info.video_id, ".mp4")
                    if (self.video_dir / video_filename).exists():
                        info.file_path = str(self.video_dir / video_filename)
                    logger.info(f"[元信息] 成功: {info.video_id} | {info.title[:40]}")
                    return info

            logger.warning(f"[元信息] 获取失败，返回空数据")
            return VideoInfo()

        except Exception as e:
            logger.error(f"[元信息] 异常: {type(e).__name__}: {e}")
            return VideoInfo()

    def _download_single_video(self, video_url: str) -> Dict[str, Any]:
        """下载单个视频

        通过 Playwright 获取视频直链，然后下载到本地。
        包含完整的重试、反爬处理逻辑。

        Returns:
            {"success": bool, "video_info": VideoInfo|None, "error": str|None}
        """
        result: Dict[str, Any] = {"success": False, "video_info": None, "error": None}

        for attempt in range(1, self.max_retry + 1):
            try:
                logger.info(f"[下载] 获取视频数据 (第 {attempt}/{self.max_retry} 次): {video_url[:80]}")

                aweme_data, direct_url = self._fetch_video_data(video_url)

                if not aweme_data and not direct_url:
                    result["error"] = f"无法获取视频数据 (第 {attempt} 次)"
                    self._random_delay(3.0, 6.0)
                    continue

                # 解析元数据
                video_info = None
                video_id = ""
                if aweme_data:
                    video_info = self._parse_aweme_data(aweme_data)
                    if video_info:
                        video_id = video_info.video_id

                if not video_id:
                    video_id = self._extract_video_id(video_url)

                if not video_id:
                    result["error"] = "无法提取视频 ID"
                    return result

                # 获取标题并生成文件名
                title = video_info.title if video_info else ""
                video_filename = self._get_title_filename(title, video_id, ".mp4")
                video_path = self.video_dir / video_filename

                # 检查是否已下载
                if video_path.exists():
                    final_path = str(video_path)
                    logger.info(f"[下载] 视频已存在，跳过: {video_filename}")
                    if video_info:
                        video_info.file_path = final_path
                    else:
                        video_info = VideoInfo(video_id=video_id, file_path=final_path)
                    result["success"] = True
                    result["video_info"] = video_info
                    return result

                # 获取视频下载直链
                video_dl_url = ""
                if aweme_data:
                    video_dl_url = self._get_video_url_from_aweme(aweme_data)
                if not video_dl_url and direct_url:
                    video_dl_url = direct_url

                if not video_dl_url:
                    result["error"] = f"无法获取视频下载地址 (第 {attempt} 次)"
                    self._random_delay(3.0, 6.0)
                    continue

                # 下载视频
                final_path = str(video_path)
                logger.info(f"[下载] 开始下载视频: {video_filename}")

                download_ok = self._download_file(video_dl_url, final_path)

                if download_ok:
                    if video_info:
                        video_info.file_path = final_path
                    else:
                        video_info = VideoInfo(video_id=video_id, file_path=final_path)

                    result["success"] = True
                    result["video_info"] = video_info
                    logger.info(f"[下载] 视频下载完成: {video_filename}")
                    return result
                else:
                    result["error"] = f"下载失败 (第 {attempt} 次)"
                    self._random_delay(3.0, 6.0)

            except Exception as e:
                logger.error(f"[下载] 未预期错误 (第 {attempt} 次): {type(e).__name__}: {e}")
                self._random_delay(3.0, 6.0)

        result["error"] = f"下载失败，已重试 {self.max_retry} 次"
        logger.error(f"[下载] 最终失败: {video_url[:80]}")
        return result

    def _download_audio(self, video_url: str) -> Dict[str, Any]:
        """下载视频并提取音频（MP3）

        使用 Playwright 获取视频 + ffmpeg 提取音频，供 STT 使用。

        Args:
            video_url: 抖音视频链接

        Returns:
            {"success": bool, "audio_path": str, "video_id": str,
             "title": str, "duration": int, "error": str|None}
        """
        # 第一步：下载视频
        video_result = self._download_single_video(video_url)
        if not video_result["success"]:
            return {
                "success": False,
                "audio_path": "",
                "video_id": "",
                "title": "",
                "duration": 0,
                "error": video_result.get("error", "视频下载失败"),
            }

        video_info = video_result["video_info"]
        video_path = video_info.file_path if video_info else ""
        video_id = video_info.video_id if video_info else ""
        title = video_info.title if video_info else ""
        duration = video_info.duration if video_info else 0

        if not video_path or not os.path.exists(video_path):
            return {
                "success": False,
                "audio_path": "",
                "video_id": video_id,
                "title": title,
                "duration": duration,
                "error": "视频文件不存在",
            }

        # 第二步：提取音频，使用标题命名
        audio_filename = self._get_title_filename(title, video_id, ".mp3")
        audio_path = str(self.video_dir / audio_filename)

        # 检查是否已存在
        if os.path.exists(audio_path):
            logger.info(f"[音频] 音频已存在: {audio_path}")
            return {
                "success": True,
                "audio_path": audio_path,
                "video_id": video_id,
                "title": title,
                "duration": duration,
                "error": None,
            }

        ok = self._extract_audio(video_path, audio_path)
        if ok:
            return {
                "success": True,
                "audio_path": audio_path,
                "video_id": video_id,
                "title": title,
                "duration": duration,
                "error": None,
            }
        else:
            return {
                "success": False,
                "audio_path": "",
                "video_id": video_id,
                "title": title,
                "duration": duration,
                "error": "音频提取失败（请确认 ffmpeg 已安装）",
            }

    def crawl_videos_impl(self, douyin_id: str, count: int = 5) -> List[VideoInfo]:
        """爬取指定博主的最新视频列表

        通过 Playwright 访问博主主页，拦截视频列表 API 获取数据。

        Args:
            douyin_id: 抖音号或主页链接
            count: 爬取视频数量（1-20）

        Returns:
            视频元数据列表
        """
        logger.info(f"[爬取] 开始 | douyin_id={douyin_id}, count={count}")
        count = max(1, min(count, 20))

        if not self._playwright_available:
            logger.error("[爬取] Playwright 不可用")
            return []

        try:
            clean_id = self._extract_video_id(douyin_id)
            user_url = f"https://www.douyin.com/user/{clean_id}"

            videos: List[VideoInfo] = []
            captured_aweme_list: List[dict] = []

            def _on_response(response):
                url = response.url
                # 拦截博主视频列表 API
                if DOUYIN_POST_API_PATTERN.search(url):
                    try:
                        data = response.json()
                        aweme_list = data.get("aweme_list", [])
                        if aweme_list:
                            captured_aweme_list.extend(aweme_list)
                            logger.debug(f"[爬取] 捕获到视频列表 API: {len(aweme_list)} 条")
                    except Exception:
                        pass

            for attempt in range(1, self.max_retry + 1):
                pw = browser = context = None
                try:
                    pw, browser, context = self._launch_playwright()
                    page = context.new_page()
                    page.on("response", _on_response)

                    logger.info(f"[爬取] 导航到博主主页 (第 {attempt} 次): {user_url[:80]}")
                    page.goto(user_url, timeout=self.timeout, wait_until="domcontentloaded")
                    page.wait_for_timeout(random.randint(5000, 8000))

                    # 滚动页面触发更多视频加载
                    for _ in range(min(3, count // 5 + 1)):
                        try:
                            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                            page.wait_for_timeout(2000)
                        except Exception:
                            break

                    if captured_aweme_list:
                        break

                    logger.warning(f"[爬取] 第 {attempt} 次未获取到列表")
                    self._random_delay(3.0, 5.0)

                except Exception as e:
                    logger.warning(f"[爬取] 第 {attempt} 次异常: {e}")
                    self._random_delay(3.0, 5.0)
                finally:
                    if context:
                        try:
                            context.close()
                        except Exception:
                            pass
                    if browser:
                        try:
                            browser.close()
                        except Exception:
                            pass
                    if pw:
                        try:
                            pw.stop()
                        except Exception:
                            pass

            # 解析视频数据
            for aweme in captured_aweme_list[:count]:
                info = self._parse_aweme_data(aweme)
                if info:
                    # 检查本地是否已下载
                    if info.video_id and self._is_video_downloaded(info.video_id):
                        info.file_path = str(self.video_dir / f"{info.video_id}.mp4")
                    videos.append(info)

            logger.info(
                f"[爬取] 完成 | 获取到 {len(videos)} 个视频 | "
                f"douyin_id={douyin_id}"
            )
            return videos

        except Exception as e:
            logger.error(f"[爬取] 异常: {type(e).__name__}: {e}")
            return []

    def delete_video_impl(self, video_id: str) -> bool:
        """删除本地视频文件

        Args:
            video_id: 视频ID

        Returns:
            是否成功删除
        """
        logger.info(f"[删除] 视频: {video_id}")

        try:
            video_path = self.video_dir / f"{video_id}.mp4"
            audio_path = self.video_dir / f"{video_id}.mp3"

            deleted = False

            if video_path.exists():
                video_path.unlink()
                logger.info(f"[删除] 已删除: {video_path}")
                deleted = True

            if audio_path.exists():
                audio_path.unlink()
                logger.info(f"[删除] 已删除: {audio_path}")
                deleted = True

            if not deleted:
                logger.warning(f"[删除] 文件不存在: {video_id}")

            return deleted

        except Exception as e:
            logger.error(f"[删除] 失败: {type(e).__name__}: {e}")
            return False


# ============ LangChain @tool 工具函数 ============

_crawler_singleton: Optional[DouyinCrawler] = None


def _get_crawler() -> DouyinCrawler:
    """获取 DouyinCrawler 单例"""
    global _crawler_singleton
    if _crawler_singleton is None:
        _crawler_singleton = DouyinCrawler()
    return _crawler_singleton


@tool
def crawl_videos(douyin_id: str, count: int = 5) -> str:
    """爬取指定抖音博主的最新视频列表。

    支持纯抖音号或完整主页链接。
    自动跳过已下载的视频，支持断点续爬。

    Args:
        douyin_id: 抖音号或主页链接
        count: 爬取数量，默认5，最多20

    Returns:
        JSON字符串，格式: {"success": bool, "data": [...], "count": int, "error": str|null}
    """
    try:
        crawler = _get_crawler()
        results = crawler.crawl_videos_impl(douyin_id, count)
        data = [r.model_dump() for r in results]
        return json.dumps(
            {"success": True, "data": data, "count": len(data), "error": None},
            ensure_ascii=False,
            indent=2,
        )
    except Exception as e:
        logger.error(f"[tool:crawl_videos] 执行失败: {type(e).__name__}: {e}")
        return json.dumps(
            {"success": False, "data": [], "count": 0, "error": str(e)},
            ensure_ascii=False,
        )


@tool
def get_video_info(video_url: str) -> str:
    """获取单个抖音视频的元数据信息，不会下载视频文件。

    包含：标题、博主、发布时间、点赞/评论/收藏数、时长等。

    Args:
        video_url: 抖音视频完整链接

    Returns:
        JSON字符串，格式: {"success": bool, "data": {...}, "error": str|null}
    """
    try:
        crawler = _get_crawler()
        result = crawler.get_video_info_impl(video_url)
        return json.dumps(
            {"success": True, "data": result.model_dump(), "error": None},
            ensure_ascii=False,
            indent=2,
        )
    except Exception as e:
        logger.error(f"[tool:get_video_info] 执行失败: {type(e).__name__}: {e}")
        return json.dumps(
            {"success": False, "data": {}, "error": str(e)},
            ensure_ascii=False,
        )


@tool
def delete_video(video_id: str) -> str:
    """删除本地已下载的视频和音频文件。

    Args:
        video_id: 要删除的视频唯一ID

    Returns:
        JSON字符串，格式: {"success": bool, "deleted": bool, "video_id": str, "error": str|null}
    """
    try:
        crawler = _get_crawler()
        result = crawler.delete_video_impl(video_id)
        return json.dumps(
            {"success": result, "deleted": result, "video_id": video_id, "error": None},
            ensure_ascii=False,
        )
    except Exception as e:
        logger.error(f"[tool:delete_video] 执行失败: {type(e).__name__}: {e}")
        return json.dumps(
            {"success": False, "deleted": False, "video_id": video_id, "error": str(e)},
            ensure_ascii=False,
        )


# ============ 下载工具（视频下载已注释，音频下载可用） ============


# @tool
# def download_single_video(video_url: str) -> str:
#     """下载单个抖音视频文件到本地。
#
#     OCR 工具尚未就绪，此功能暂不开放。
#     下载完成后返回本地文件路径和视频元数据。
#
#     Args:
#         video_url: 抖音视频完整链接
#
#     Returns:
#         JSON字符串
#     """
#     try:
#         crawler = _get_crawler()
#         result = crawler._download_single_video(video_url)
#         if result.get("success"):
#             info = result.get("video_info")
#             if info:
#                 return json.dumps({
#                     "success": True,
#                     "file_path": info.file_path,
#                     "video_id": info.video_id,
#                     "title": info.title,
#                     "duration": info.duration,
#                     "error": None,
#                 }, ensure_ascii=False)
#         return json.dumps({
#             "success": False, "file_path": "", "video_id": "",
#             "title": "", "duration": 0, "error": result.get("error", "下载失败"),
#         }, ensure_ascii=False)
#     except Exception as e:
#         logger.error(f"[tool:download_single_video] 执行失败: {type(e).__name__}: {e}")
#         return json.dumps({
#             "success": False, "file_path": "", "video_id": "",
#             "title": "", "duration": 0, "error": str(e),
#         }, ensure_ascii=False)


@tool
def download_video_audio(video_url: str) -> str:
    """下载抖音视频的音频文件（MP3 格式）到本地。

    下载的视频音频文件可用于语音转文字（SpeechToText）处理。
    音频文件保存在 data/videos/ 目录下，文件名为 {video_id}.mp3。

    Args:
        video_url: 抖音视频完整链接

    Returns:
        JSON字符串，格式: {"success": bool, "audio_path": str, "video_id": str,
                          "title": str, "error": str|null}
    """
    try:
        crawler = _get_crawler()
        result = crawler._download_audio(video_url)
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        logger.error(f"[tool:download_audio] 执行失败: {type(e).__name__}: {e}")
        return json.dumps({
            "success": False,
            "audio_path": "",
            "video_id": "",
            "title": "",
            "error": str(e),
        }, ensure_ascii=False)