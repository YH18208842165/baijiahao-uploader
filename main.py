# -*- coding: utf-8 -*-
"""
百家号视频自动上传工具 - 统一命令行入口
用法:
    python main.py                              批量上传 videos/ 文件夹中的所有视频
    python main.py --file D:/my_video.mp4       上传单个视频
    python main.py "抖音链接"                    下载+上传（流水线模式）
    python main.py "链接1" "链接2"               批量流水线
    python main.py --from-file links.txt        从文件读取链接批量处理
    python main.py --login                      重新登录百家号
    python main.py --check                      检查登录状态
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from uploader import load_config, batch_upload, upload_single, setup_auth, check_cookie_valid, generate_cookie


async def run_video_folder(config):
    """批量上传 videos 文件夹中的视频"""
    await batch_upload(config)


async def run_single_file(config, file_path):
    """上传单个视频文件"""
    result = await upload_single(config, file_path)
    sys.exit(0 if result else 1)


async def run_pipeline_mode(config, links):
    """流水线模式：抖音链接 → 下载 → 上传到草稿箱"""
    from pipeline import run_pipeline
    await run_pipeline(links, config)


def main():
    parser = argparse.ArgumentParser(
        description='百家号视频自动上传工具（支持抖音链接一键流水线）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py                              批量上传 videos/ 文件夹中的视频
  python main.py --file D:/my_video.mp4       上传单个本地视频
  python main.py "https://v.douyin.com/xxx/"  抖音链接一键去水印+上传草稿箱
  python main.py "链接1" "链接2" "链接3"       批量处理多个抖音链接
  python main.py --from-file links.txt        从文件读取链接（每行一个）
  python main.py --login                      扫码登录百家号
  python main.py --check                      检查登录状态
        """
    )
    parser.add_argument('links', nargs='*', help='抖音分享链接（支持多个）')
    parser.add_argument('--file', '-f', help='上传单个本地视频文件')
    parser.add_argument('--folder', help='指定视频文件夹路径')
    parser.add_argument('--from-file', help='从文件读取抖音链接（每行一个）')
    parser.add_argument('--login', action='store_true', help='百家号扫码登录')
    parser.add_argument('--check', action='store_true', help='检查登录状态')
    parser.add_argument('--config', '-c', help='指定配置文件路径')
    parser.add_argument('--headless', action='store_true', help='无头模式')

    args = parser.parse_args()

    config = load_config(args.config)
    if args.headless:
        config['headless'] = True
    if args.folder:
        config['video_folder'] = args.folder

    cookie_file = config['cookie_file']

    # ── 登录 ──
    if args.login:
        asyncio.run(generate_cookie(cookie_file))
        return

    # ── 检查 ──
    if args.check:
        valid = asyncio.run(check_cookie_valid(cookie_file))
        print("✅ 登录有效" if valid else "❌ 登录无效，请运行: python main.py --login")
        return

    # ── 收集抖音链接 ──
    links = list(args.links) if args.links else []

    if args.from_file:
        link_file = Path(args.from_file)
        if not link_file.exists():
            print(f"❌ 文件不存在: {args.from_file}")
            sys.exit(1)
        with open(link_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    links.append(line)

    # ── 抖音链接模式 ──
    if links:
        asyncio.run(run_pipeline_mode(config, links))
        return

    # ── 单个文件模式 ──
    if args.file:
        asyncio.run(run_single_file(config, args.file))
        return

    # ── 默认：批量上传 videos 文件夹 ──
    asyncio.run(run_video_folder(config))


if __name__ == '__main__':
    main()
