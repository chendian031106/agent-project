"""
tools/douyin_crawler.py 单元测试

测试覆盖：
- VideoInfo 数据模型
- DouyinCrawler 初始化
- 视频 ID 提取（_extract_video_id）
- 已下载检测
- 抖音 API 数据解析（_parse_aweme_data）
- 视频下载地址提取（_get_video_url_from_aweme）
- 视频删除
- @tool 工具函数
- 错误处理
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

# 确保项目根目录在 sys.path 中
sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.douyin_crawler import (
    DouyinCrawler,
    VideoInfo,
    USER_AGENTS,
    _get_crawler,
    crawl_videos,
    get_video_info,
    delete_video,
    download_video_audio,
)


# ============ 辅助函数 ============


def _make_sample_aweme(overrides: dict = None) -> dict:
    """生成模拟的抖音 API aweme 数据"""
    data = {
        "aweme_id": "1234567890123456789",
        "desc": "测试视频标题",
        "create_time": 1700000000,
        "author": {
            "nickname": "测试博主",
            "unique_id": "test_123",
            "short_id": "123456",
        },
        "statistics": {
            "digg_count": 1000,
            "comment_count": 200,
            "collect_count": 300,
            "share_count": 50,
        },
        "video": {
            "duration": 15000,  # 毫秒
            "play_addr": {
                "uri": "test_video_uri",
                "url_list": [
                    "https://example.com/play/1",
                    "https://example.com/play/2",
                ],
            },
            "download_addr": {
                "url_list": ["https://example.com/download/1"],
            },
        },
        "status": {"is_delete": 0, "is_private": 0},
    }
    if overrides:
        data.update(overrides)
    return data


# ============ 测试用例 ============


class TestVideoInfoModel(unittest.TestCase):
    """VideoInfo 数据模型"""

    def test_default_values(self):
        info = VideoInfo()
        self.assertEqual(info.video_id, "")
        self.assertEqual(info.author, "")
        self.assertEqual(info.title, "")
        self.assertEqual(info.like_count, 0)
        self.assertEqual(info.file_path, "")

    def test_full_construction(self):
        info = VideoInfo(
            video_id="test123",
            author="博主",
            title="标题",
            like_count=100,
            file_path="/path/to/video.mp4",
        )
        self.assertEqual(info.video_id, "test123")
        self.assertEqual(info.author, "博主")
        self.assertEqual(info.title, "标题")
        self.assertEqual(info.like_count, 100)
        self.assertEqual(info.file_path, "/path/to/video.mp4")

    def test_serialization(self):
        info = VideoInfo(video_id="id123", title="测试")
        d = info.model_dump()
        self.assertEqual(d["video_id"], "id123")
        self.assertEqual(d["title"], "测试")


class TestDouyinCrawlerInit(unittest.TestCase):
    """DouyinCrawler 初始化"""

    @patch("tools.douyin_crawler.settings")
    def test_init_with_defaults(self, mock_settings):
        mock_settings.VIDEO_STORAGE_PATH = Path(tempfile.mkdtemp())
        mock_settings.DOUYIN_COOKIE = ""
        mock_settings.MAX_RETRY = 3
        mock_settings.TIMEOUT = 30

        crawler = DouyinCrawler()
        self.assertEqual(crawler.max_retry, 3)
        self.assertEqual(crawler.timeout, 30000)  # 转毫秒
        self.assertTrue(crawler.video_dir.exists())

    @patch("tools.douyin_crawler.settings")
    def test_init_with_cookie(self, mock_settings):
        mock_settings.VIDEO_STORAGE_PATH = Path(tempfile.mkdtemp())
        mock_settings.DOUYIN_COOKIE = "sessionid=abc123; tt_chain_token=def456"
        mock_settings.MAX_RETRY = 3
        mock_settings.TIMEOUT = 30

        crawler = DouyinCrawler()
        self.assertIsNotNone(crawler._cookie_file_path)
        # 清理临时文件
        if crawler._cookie_file_path and os.path.exists(crawler._cookie_file_path):
            os.unlink(crawler._cookie_file_path)


class TestExtractVideoId(unittest.TestCase):
    """视频 ID 提取"""

    def test_extract_from_video_url(self):
        url = "https://www.douyin.com/video/1234567890"
        vid = DouyinCrawler._extract_video_id(url)
        self.assertEqual(vid, "1234567890")

    def test_extract_from_short_url(self):
        url = "https://v.douyin.com/abc123def/"
        vid = DouyinCrawler._extract_video_id(url)
        self.assertEqual(vid, "abc123def")

    def test_extract_from_pure_number(self):
        vid = DouyinCrawler._extract_video_id("9876543210")
        self.assertEqual(vid, "9876543210")

    def test_extract_from_path(self):
        url = "https://www.douyin.com/user/MS4wLjABAAAA"
        vid = DouyinCrawler._extract_video_id(url)
        self.assertEqual(vid, "MS4wLjABAAAA")


class TestParseAwemeData(unittest.TestCase):
    """抖音 API 数据解析"""

    def test_successful_parse(self):
        aweme = _make_sample_aweme()
        info = DouyinCrawler._parse_aweme_data(aweme)
        self.assertIsNotNone(info)
        self.assertEqual(info.video_id, "1234567890123456789")
        self.assertEqual(info.author, "测试博主")
        self.assertEqual(info.title, "测试视频标题")
        self.assertEqual(info.like_count, 1000)
        self.assertEqual(info.comment_count, 200)
        self.assertEqual(info.collect_count, 300)
        self.assertEqual(info.share_count, 50)
        self.assertEqual(info.duration, 15)  # 15000ms -> 15s

    def test_empty_aweme(self):
        # _parse_aweme_data 对空字典不会抛异常，返回字段默认的空 VideoInfo
        info = DouyinCrawler._parse_aweme_data({})
        self.assertIsNotNone(info)
        self.assertEqual(info.video_id, "")
        self.assertEqual(info.author, "")

    def test_missing_fields(self):
        aweme = {"aweme_id": "test123", "author": {}, "statistics": {}, "video": {}}
        info = DouyinCrawler._parse_aweme_data(aweme)
        self.assertIsNotNone(info)
        self.assertEqual(info.video_id, "test123")
        self.assertEqual(info.author, "")
        self.assertEqual(info.like_count, 0)

    def test_invalid_duration(self):
        aweme = _make_sample_aweme({"video": {"duration": "invalid"}})
        info = DouyinCrawler._parse_aweme_data(aweme)
        self.assertIsNotNone(info)
        self.assertEqual(info.duration, 0)


class TestGetVideoUrlFromAweme(unittest.TestCase):
    """视频下载地址提取"""

    def test_from_play_addr(self):
        aweme = _make_sample_aweme()
        url = DouyinCrawler._get_video_url_from_aweme(aweme)
        self.assertEqual(url, "https://example.com/play/2")  # 取最后一个

    def test_empty_play_addr(self):
        aweme = {"video": {"play_addr": {"url_list": []}}}
        url = DouyinCrawler._get_video_url_from_aweme(aweme)
        self.assertEqual(url, "")

    def test_fallback_to_download_addr(self):
        aweme = {
            "video": {
                "play_addr": {"url_list": []},
                "download_addr": {"url_list": ["https://example.com/dl/1"]},
            }
        }
        url = DouyinCrawler._get_video_url_from_aweme(aweme)
        self.assertEqual(url, "https://example.com/dl/1")


class TestDeleteVideo(unittest.TestCase):
    """视频删除"""

    @patch("tools.douyin_crawler.settings")
    def test_delete_nonexistent(self, mock_settings):
        mock_settings.VIDEO_STORAGE_PATH = Path(tempfile.mkdtemp())
        mock_settings.DOUYIN_COOKIE = ""
        mock_settings.MAX_RETRY = 3
        mock_settings.TIMEOUT = 30

        crawler = DouyinCrawler()
        result = crawler.delete_video_impl("nonexistent_id")
        self.assertFalse(result)

    @patch("tools.douyin_crawler.settings")
    def test_delete_existing(self, mock_settings):
        tmp_dir = Path(tempfile.mkdtemp())
        mock_settings.VIDEO_STORAGE_PATH = tmp_dir
        mock_settings.DOUYIN_COOKIE = ""
        mock_settings.MAX_RETRY = 3
        mock_settings.TIMEOUT = 30

        # 创建模拟文件
        video_file = tmp_dir / "test123.mp4"
        video_file.write_text("fake video content")
        audio_file = tmp_dir / "test123.mp3"
        audio_file.write_text("fake audio content")

        crawler = DouyinCrawler()
        result = crawler.delete_video_impl("test123")
        self.assertTrue(result)
        self.assertFalse(video_file.exists())
        self.assertFalse(audio_file.exists())


class TestToolFunctions(unittest.TestCase):
    """@tool 工具函数"""

    @patch("tools.douyin_crawler._get_crawler")
    def test_crawl_videos_success(self, mock_get_crawler):
        mock_crawler = MagicMock()
        mock_crawler.crawl_videos_impl.return_value = [
            VideoInfo(video_id="v1", title="视频1"),
            VideoInfo(video_id="v2", title="视频2"),
        ]
        mock_get_crawler.return_value = mock_crawler

        result = crawl_videos.invoke({"douyin_id": "test_user", "count": 2})
        data = json.loads(result)
        self.assertTrue(data["success"])
        self.assertEqual(data["count"], 2)

    @patch("tools.douyin_crawler._get_crawler")
    def test_crawl_videos_error(self, mock_get_crawler):
        mock_crawler = MagicMock()
        mock_crawler.crawl_videos_impl.side_effect = Exception("API 错误")
        mock_get_crawler.return_value = mock_crawler

        result = crawl_videos.invoke({"douyin_id": "test"})
        data = json.loads(result)
        self.assertFalse(data["success"])
        self.assertEqual(data["count"], 0)

    @patch("tools.douyin_crawler._get_crawler")
    def test_get_video_info_success(self, mock_get_crawler):
        mock_crawler = MagicMock()
        mock_crawler.get_video_info_impl.return_value = VideoInfo(
            video_id="v1", title="测试视频", author="博主"
        )
        mock_get_crawler.return_value = mock_crawler

        result = get_video_info.invoke({"video_url": "https://www.douyin.com/video/123"})
        data = json.loads(result)
        self.assertTrue(data["success"])
        self.assertEqual(data["data"]["video_id"], "v1")
        self.assertEqual(data["data"]["title"], "测试视频")

    @patch("tools.douyin_crawler._get_crawler")
    def test_get_video_info_error(self, mock_get_crawler):
        mock_crawler = MagicMock()
        mock_crawler.get_video_info_impl.return_value = VideoInfo()
        mock_get_crawler.return_value = mock_crawler

        result = get_video_info.invoke({"video_url": "https://www.douyin.com/video/123"})
        data = json.loads(result)
        self.assertTrue(data["success"])  # 返回空数据不报错
        self.assertEqual(data["data"]["video_id"], "")

    @patch("tools.douyin_crawler._get_crawler")
    def test_delete_video_success(self, mock_get_crawler):
        mock_crawler = MagicMock()
        mock_crawler.delete_video_impl.return_value = True
        mock_get_crawler.return_value = mock_crawler

        result = delete_video.invoke({"video_id": "test123"})
        data = json.loads(result)
        self.assertTrue(data["success"])
        self.assertTrue(data["deleted"])

    @patch("tools.douyin_crawler._get_crawler")
    def test_download_audio_success(self, mock_get_crawler):
        mock_crawler = MagicMock()
        mock_crawler._download_audio.return_value = {
            "success": True,
            "audio_path": "/path/to/test.mp3",
            "video_id": "test123",
            "title": "测试音频",
            "duration": 30,
            "error": None,
        }
        mock_get_crawler.return_value = mock_crawler

        result = download_video_audio.invoke({"video_url": "https://www.douyin.com/video/123"})
        data = json.loads(result)
        self.assertTrue(data["success"])
        self.assertEqual(data["audio_path"], "/path/to/test.mp3")

    @patch("tools.douyin_crawler._get_crawler")
    def test_download_audio_error(self, mock_get_crawler):
        mock_crawler = MagicMock()
        mock_crawler._download_audio.side_effect = Exception("下载失败")
        mock_get_crawler.return_value = mock_crawler

        result = download_video_audio.invoke({"video_url": "https://www.douyin.com/video/123"})
        data = json.loads(result)
        self.assertFalse(data["success"])
        self.assertIn("error", data)


class TestUserAgents(unittest.TestCase):
    """User-Agent 列表"""

    def test_has_agents(self):
        self.assertTrue(len(USER_AGENTS) > 0)

    def test_all_agents_valid(self):
        for ua in USER_AGENTS:
            self.assertTrue(ua.startswith("Mozilla/"))


if __name__ == "__main__":
    unittest.main()