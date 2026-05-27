# -*- coding: utf-8 -*-
"""
抖音无水印视频下载模块
支持：抖音分享短链接、抖音视频页长链接
核心思路：Playwright 渲染页面 → 提取 video 标签 src → playwm 转 play 去水印 → 下载
"""

import asyncio
import json
import os
import re
import time
import logging
from pathlib import Path
from urllib.parse import urlparse, unquote

import requests

logger = logging.getLogger('抖音下载器')


class DouyinDownloader:
    """抖音无水印视频下载器"""

    def __init__(self, save_dir: str = None):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) '
                'AppleWebKit/605.1.15 (KHTML, like Gecko) '
                'Version/16.6 Mobile/15E148 Safari/604.1'
            ),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9',
        })
        self.save_dir = save_dir or str(Path(__file__).parent / "videos")
        os.makedirs(self.save_dir, exist_ok=True)

    # ------------------------------------------------------------------
    # 第一步：解析分享短链接 → 重定向后的真实 URL
    # ------------------------------------------------------------------
    def resolve_share_url(self, share_url: str) -> str:
        if 'www.douyin.com/video/' in share_url or 'www.iesdouyin.com/share/video/' in share_url:
            return share_url
        try:
            resp = self.session.get(share_url, allow_redirects=False, timeout=15)
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get('Location', '')
                logger.info(f"重定向到: {location[:80]}...")
                return location
            return share_url
        except Exception as e:
            logger.error(f"解析短链接失败: {e}")
            return share_url

    # ------------------------------------------------------------------
    # 第二步：从 URL 提取视频 ID
    # ------------------------------------------------------------------
    def extract_video_id(self, url: str) -> str | None:
        patterns = [
            r'/video/(\d{15,21})',
            r'/share/video/(\d{15,21})',
            r'modal_id=(\d{15,21})',
            r'itemId=(\d{15,21})',
            r'aweme_id=(\d{15,21})',
        ]
        for pat in patterns:
            m = re.search(pat, url)
            if m:
                return m.group(1)

        # 从页面提取
        try:
            resp = self.session.get(url, timeout=15, allow_redirects=True)
            for pat in patterns:
                m = re.search(pat, resp.text)
                if m:
                    return m.group(1)
        except Exception as e:
            logger.error(f"请求页面失败: {e}")
        return None

    # ------------------------------------------------------------------
    # 第三步：用 Playwright 渲染页面，提取视频 URL（最可靠的方法）
    # ------------------------------------------------------------------
    def get_video_url_playwright(self, video_id: str) -> dict | None:
        """
        用 Playwright 渲染抖音分享页，从 <video> 标签提取视频 URL
        再将 playwm 转为 play 实现去水印
        """
        return asyncio.get_event_loop().run_until_complete(
            self._async_get_video_url(video_id)
        ) if asyncio.get_event_loop().is_running() is False else None

    def get_video_url(self, video_id: str) -> dict | None:
        """获取视频信息，优先用 Playwright，回退到 requests"""
        # 方法 1：Playwright 渲染（最可靠）
        try:
            info = self._run_async(self._async_get_video_url(video_id))
            if info:
                return info
        except Exception as e:
            logger.warning(f"Playwright 方法失败: {e}")

        # 方法 2：requests 直接请求
        info = self._try_share_page_requests(video_id)
        if info:
            return info

        logger.error(f"无法获取视频信息 (ID: {video_id})")
        return None

    def _run_async(self, coro):
        """在任意上下文中运行异步协程"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            # 已在异步循环中，用嵌套方式运行
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(asyncio.run, coro)
                return future.result(timeout=120)
        else:
            return asyncio.run(coro)

    async def _async_get_video_url(self, video_id: str) -> dict | None:
        """Playwright 异步获取视频 URL"""
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=(
                    'Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) '
                    'AppleWebKit/605.1.15 (KHTML, like Gecko) '
                    'Version/16.6 Mobile/15E148 Safari/604.1'
                ),
                viewport={'width': 375, 'height': 812}
            )
            page = await context.new_page()

            # 收集视频网络请求
            video_urls = []

            async def on_response(response):
                url = response.url
                ct = response.headers.get('content-type', '')
                if 'video' in ct or '.mp4' in url:
                    video_urls.append(url)

            page.on('response', on_response)

            share_url = f'https://www.iesdouyin.com/share/video/{video_id}/'
            try:
                await page.goto(share_url, timeout=30000, wait_until='networkidle')
                await page.wait_for_timeout(3000)
            except Exception:
                pass

            # 收集所有网络请求中的视频 URL（用于找最高画质）
            video_src = ''

            # 方法 A：从 <video> 标签提取
            video_src = await page.evaluate('''() => {
                const v = document.querySelector('video');
                if (v) return v.src || v.querySelector('source')?.src || '';
                return '';
            }''')

            # 方法 B：从页面正则提取
            if not video_src:
                content = await page.content()
                m = re.search(r'(https?://[^"\\s]*playwm[^"\\s]*)', content)
                if m:
                    video_src = m.group(1)

            # 方法 C：从网络请求中提取
            if not video_src and video_urls:
                video_src = video_urls[0]

            # 从 Playwright 渲染后的页面提取真实标题
            title = '抖音视频'
            try:
                # 方法1：从页面标题
                rendered_title = await page.title()
                if rendered_title and '抖音' not in rendered_title and 'Douyin' not in rendered_title:
                    title = rendered_title.strip()
                else:
                    # 方法2：从 meta 标签 og:title / description
                    og_title = await page.evaluate('''() => {
                        const m = document.querySelector('meta[property="og:title"]');
                        if (m) return m.content;
                        const d = document.querySelector('meta[name="description"]');
                        if (d) return d.content;
                        return '';
                    }''')
                    if og_title and '抖音' not in og_title:
                        title = og_title.strip()
                    else:
                        # 方法3：从页面 JSON 数据中提取
                        desc = await page.evaluate(r'''() => {
                            const scripts = document.querySelectorAll('script');
                            for (const s of scripts) {
                                const t = s.textContent;
                                if (t && t.includes('desc')) {
                                    try {
                                        const m = t.match(/"desc"\s*:\s*"([^"]+)"/);
                                        if (m) return m[1];
                                    } catch(e) {}
                                }
                            }
                            return '';
                        }''')
                        if desc:
                            title = desc.strip()
            except Exception:
                pass

            await browser.close()

        if not video_src:
            return None

        # 去水印：playwm → play
        nowm_url = video_src.replace('playwm', 'play')

        # 提升画质：把 ratio=720p 改为 ratio=1080p（请求最高画质）
        if 'ratio=720p' in nowm_url:
            nowm_url = nowm_url.replace('ratio=720p', 'ratio=1080p')
        elif 'ratio=' not in nowm_url:
            # 如果没有 ratio 参数，加上 1080p
            separator = '&' if '?' in nowm_url else '?'
            nowm_url += f'{separator}ratio=1080p'

        logger.info(f"获取到视频地址 (已去水印, 1080p)")

        return {
            'title': title,
            'video_url': nowm_url,
            'cover_url': '',
        }

    def _try_share_page_requests(self, video_id: str) -> dict | None:
        """requests 回退方案"""
        url = f"https://www.iesdouyin.com/share/video/{video_id}/"
        try:
            resp = self.session.get(url, timeout=15)
            # 查找 playwm URL
            m = re.search(r'(https?://[^"\\s]*playwm[^"\\s]*)', resp.text)
            if m:
                return {
                    'title': '抖音视频',
                    'video_url': m.group(1).replace('playwm', 'play'),
                    'cover_url': '',
                }
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # 第四步：下载视频
    # ------------------------------------------------------------------
    def download(self, video_url: str, filename: str = None) -> str | None:
        if not video_url:
            return None
        if not filename:
            filename = f"douyin_{int(time.time())}.mp4"
        if not filename.endswith('.mp4'):
            filename += '.mp4'
        filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
        filepath = os.path.join(self.save_dir, filename)

        headers = {
            'User-Agent': self.session.headers['User-Agent'],
            'Referer': 'https://www.douyin.com/',
        }
        try:
            with self.session.get(video_url, headers=headers, stream=True, timeout=120) as r:
                r.raise_for_status()
                downloaded = 0
                with open(filepath, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)
                logger.info(f"下载完成: {filepath} ({downloaded/1024/1024:.1f} MB)")
            return filepath
        except Exception as e:
            logger.error(f"下载失败: {e}")
            if os.path.exists(filepath):
                os.remove(filepath)
            return None

    # ------------------------------------------------------------------
    # 一键入口
    # ------------------------------------------------------------------
    def download_from_link(self, share_link: str) -> dict | None:
        """
        一键从抖音分享链接下载无水印视频
        返回 {'filepath': str, 'title': str, 'video_id': str} 或 None
        """
        logger.info(f"开始处理: {share_link}")

        real_url = self.resolve_share_url(share_link)
        video_id = self.extract_video_id(real_url)
        if not video_id:
            logger.error("无法提取视频 ID")
            return None
        logger.info(f"视频 ID: {video_id}")

        info = self.get_video_url(video_id)
        if not info:
            logger.error("无法获取视频下载地址")
            return None
        logger.info(f"标题: {info['title'][:40]}")

        title = re.sub(r'[<>:"/\\|?*\n\r]', '_', info['title'])[:60]
        # 移除非 ASCII 字符避免 Git Bash 编码问题
        safe_title = re.sub(r'[^\x20-\x7E]', '', title)
        if not safe_title:
            safe_title = f"video_{video_id}"
        filename = f"{safe_title}_{video_id}"
        filepath = self.download(info['video_url'], filename)

        if filepath:
            return {'filepath': filepath, 'title': info['title'], 'video_id': video_id}
        return None

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------
    def _find_key(self, obj, key: str):
        if isinstance(obj, dict):
            if key in obj:
                return obj[key]
            for v in obj.values():
                r = self._find_key(v, key)
                if r is not None:
                    return r
        elif isinstance(obj, list):
            for item in obj:
                r = self._find_key(item, key)
                if r is not None:
                    return r
        return None


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(name)s] %(message)s')
    dl = DouyinDownloader()
    link = input("请输入抖音分享链接: ").strip()
    if link:
        result = dl.download_from_link(link)
        if result:
            print(f"\n✅ 下载成功: {result['filepath']}")
        else:
            print("\n❌ 下载失败")
