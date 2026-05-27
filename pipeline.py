# -*- coding: utf-8 -*-
"""
抖音 → 百家号草稿箱 完整流水线
用法:
    python pipeline.py "抖音链接"
    python pipeline.py link1 link2 link3     # 批量
    python pipeline.py --file links.txt      # 从文件读取链接（每行一个）
"""

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from douyin import DouyinDownloader
from uploader import load_config, setup_auth, upload_video_to_draft, extract_title_and_tags
from playwright.async_api import async_playwright

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(name)s] %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger('流水线')


async def process_one_link(
    link: str,
    downloader: DouyinDownloader,
    config: dict,
) -> bool:
    """
    处理单个抖音链接：下载 → 上传到百家号草稿箱
    返回是否成功
    """
    # ── 1. 去水印下载 ──────────────────────────────────
    logger.info(f"{'='*50}")
    logger.info(f"开始处理: {link}")

    result = downloader.download_from_link(link)
    if not result:
        logger.error(f"❌ 下载失败: {link}")
        return False

    video_path = result['filepath']
    video_title = result['title']
    logger.info(f"✅ 下载成功: {video_path}")

    # ── 2. 上传到百家号草稿箱 ──────────────────────────
    cookie_file = config['cookie_file']
    headless = config.get('headless', False)
    max_title_len = config.get('title_max_length', 30)

    # 用视频标题作为百家号标题，文件名里提取标签
    title = video_title[:max_title_len] if video_title else Path(video_path).stem[:max_title_len]
    _, tags = extract_title_and_tags(Path(video_path).name, max_title_len)

    try:
        async with async_playwright() as p:
            ok = await upload_video_to_draft(
                playwright=p,
                video_path=video_path,
                title=title,
                tags=tags,
                account_file=cookie_file,
                headless=headless,
            )
    except Exception as e:
        logger.error(f"❌ 上传异常: {e}")
        ok = False

    if ok:
        logger.info(f"✅ 已保存到百家号草稿箱: {title}")
        # 移动到已上传文件夹
        uploaded_dir = Path(video_path).parent / "_已上传"
        uploaded_dir.mkdir(exist_ok=True)
        try:
            dest = uploaded_dir / Path(video_path).name
            Path(video_path).rename(dest)
            logger.info(f"已移动到: {dest}")
        except Exception as e:
            logger.warning(f"移动文件失败: {e}")
    else:
        logger.error(f"❌ 上传到草稿箱失败: {title}")

    return ok


async def run_pipeline(links: list[str], config: dict):
    """批量处理多个链接"""
    logger.info("=" * 60)
    logger.info("抖音 → 百家号草稿箱 自动流水线")
    logger.info("=" * 60)
    logger.info(f"共 {len(links)} 个链接待处理")

    # 检查百家号登录状态
    cookie_file = config['cookie_file']
    if not await setup_auth(cookie_file):
        logger.error("百家号认证失败，退出")
        return

    # 创建下载器（视频保存到 videos 文件夹）
    save_dir = config.get('video_folder', str(Path(__file__).parent / "videos"))
    downloader = DouyinDownloader(save_dir=save_dir)

    # 逐个处理
    success = 0
    fail = 0
    delay = config.get('upload_delay_seconds', 10)

    for i, link in enumerate(links, 1):
        link = link.strip()
        if not link or link.startswith('#'):
            continue

        logger.info(f"\n[{i}/{len(links)}]")

        ok = await process_one_link(link, downloader, config)
        if ok:
            success += 1
        else:
            fail += 1

        # 间隔
        if i < len(links):
            logger.info(f"等待 {delay} 秒...")
            await asyncio.sleep(delay)

    # 汇总
    logger.info(f"\n{'='*60}")
    logger.info(f"全部完成！成功: {success}  失败: {fail}  共计: {success + fail}")
    logger.info(f"{'='*60}")


def main():
    parser = argparse.ArgumentParser(
        description='抖音 → 百家号草稿箱 自动流水线',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python pipeline.py "https://v.douyin.com/xxxxx/"
  python pipeline.py "链接1" "链接2" "链接3"
  python pipeline.py --file links.txt
  python pipeline.py --login
  python pipeline.py --check
        """
    )
    parser.add_argument('links', nargs='*', help='抖音分享链接（支持多个）')
    parser.add_argument('--file', '-f', help='从文件读取链接（每行一个）')
    parser.add_argument('--login', action='store_true', help='百家号扫码登录')
    parser.add_argument('--check', action='store_true', help='检查百家号登录状态')
    parser.add_argument('--config', '-c', help='指定配置文件路径')
    parser.add_argument('--headless', action='store_true', help='无头模式（不显示浏览器）')

    args = parser.parse_args()
    config = load_config(args.config)
    if args.headless:
        config['headless'] = True

    cookie_file = config['cookie_file']

    # 检查登录
    if args.check:
        from uploader import check_cookie_valid
        valid = asyncio.run(check_cookie_valid(cookie_file))
        print("✅ 登录有效" if valid else "❌ 登录无效，请运行: python pipeline.py --login")
        return

    # 登录
    if args.login:
        from uploader import generate_cookie
        asyncio.run(generate_cookie(cookie_file))
        return

    # 收集链接
    links = list(args.links) if args.links else []

    if args.file:
        link_file = Path(args.file)
        if not link_file.exists():
            print(f"❌ 文件不存在: {args.file}")
            sys.exit(1)
        with open(link_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    links.append(line)

    if not links:
        parser.print_help()
        print("\n❌ 请提供至少一个抖音链接")
        sys.exit(1)

    # 运行流水线
    asyncio.run(run_pipeline(links, config))


if __name__ == '__main__':
    main()
