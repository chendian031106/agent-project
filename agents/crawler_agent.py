"""
抖音爬虫工具节点

对外暴露的工具函数：
  - crawl_videos: 爬取博主视频列表
  - get_video_info: 获取视频元数据
  - download_video_audio: 下载音频（供 SpeechToText 使用）
  - delete_video: 删除本地视频
"""

from tools.douyin_crawler import (
    crawl_videos,
    get_video_info,
    download_video_audio,
    delete_video,
)

# 所有工具函数在 tools.douyin_crawler 中定义，
# 供 workflow 层直接调用。
# 保留此模块仅作为导入兼容层。

__all__ = [
    "crawl_videos",
    "get_video_info",
    "download_video_audio",
    "delete_video",
]

if __name__ == "__main__":
    print("CrawlerAgent (工具节点模式) 初始化完成，可用工具:")
    print("  - crawl_videos: 爬取博主视频列表")
    print("  - get_video_info: 获取视频元数据")
    print("  - download_video_audio: 下载音频文件")
    print("  - delete_video: 删除本地文件")