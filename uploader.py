# -*- coding: utf-8 -*-
"""
百家号视频自动上传到草稿箱 - 核心上传模块
使用 Playwright 浏览器自动化实现
"""

import asyncio
import json
import os
import re
import time
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from playwright.async_api import Playwright, async_playwright, Page

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger('百家号上传器')


def load_config(config_path: str = None) -> dict:
    """加载配置文件"""
    if config_path is None:
        config_path = Path(__file__).parent / "config.json"
    with open(config_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def extract_title_and_tags(filename: str, max_title_len: int = 30):
    """
    从文件名提取标题和标签
    支持格式：
    - "标题.mp4" → 标题=标题, 标签=[]
    - "标题 #标签1 #标签2.mp4" → 标题=标题, 标签=[标签1, 标签2]
    """
    name = Path(filename).stem  # 去掉扩展名

    # 提取 #标签
    tags = re.findall(r'#(\S+)', name)
    # 去掉标签部分，剩下的就是标题
    title = re.sub(r'#\S+', '', name).strip()

    # 如果标题为空，用原始文件名
    if not title:
        title = Path(filename).stem

    # 截断标题
    if len(title) > max_title_len:
        title = title[:max_title_len]

    return title, tags


def get_video_files(folder: str) -> list:
    """获取文件夹下所有视频文件"""
    video_exts = {'.mp4', '.mov', '.avi', '.mkv', '.flv', '.wmv', '.webm'}
    folder_path = Path(folder)
    if not folder_path.exists():
        logger.error(f"视频文件夹不存在: {folder}")
        return []

    files = []
    for f in sorted(folder_path.iterdir()):
        if f.is_file() and f.suffix.lower() in video_exts:
            files.append(f)
    return files


async def check_cookie_valid(account_file: str) -> bool:
    """验证 cookie 是否有效"""
    if not os.path.exists(account_file):
        logger.info("cookie 文件不存在")
        return False

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            context = await browser.new_context(storage_state=account_file)
            page = await context.new_page()
            await page.goto("https://baijiahao.baidu.com/builder/rc/home", timeout=30000)
            await page.wait_for_timeout(5000)

            # 检查是否出现登录提示
            login_prompt = await page.get_by_text('注册/登录百家号').count()
            if login_prompt:
                logger.warning("cookie 已失效")
                return False
            else:
                logger.info("cookie 有效")
                return True
        except Exception as e:
            logger.error(f"验证 cookie 出错: {e}")
            return False
        finally:
            await browser.close()


async def generate_cookie(account_file: str):
    """生成 cookie（需要用户扫码登录）"""
    logger.info("即将打开浏览器，请扫码登录百家号...")
    logger.info("登录成功后，请在终端按 Enter 继续...")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto("https://baijiahao.baidu.com/builder/theme/bjh/login")

        # 等待用户手动登录
        input(">>> 请在浏览器中完成登录，然后回到终端按 Enter...")

        # 保存 cookie
        os.makedirs(os.path.dirname(account_file), exist_ok=True)
        await context.storage_state(path=account_file)
        logger.info(f"cookie 已保存到: {account_file}")

        await browser.close()


async def setup_auth(account_file: str) -> bool:
    """设置认证（检查或生成 cookie）"""
    if await check_cookie_valid(account_file):
        return True

    logger.info("需要重新登录...")
    await generate_cookie(account_file)
    return await check_cookie_valid(account_file)


async def upload_video_to_draft(
    playwright: Playwright,
    video_path: str,
    title: str,
    tags: list,
    account_file: str,
    headless: bool = False,
    upload_timeout: int = 300
) -> bool:
    """
    上传单个视频到百家号草稿箱

    参数:
        playwright: Playwright 实例
        video_path: 视频文件路径
        title: 视频标题
        tags: 标签列表
        account_file: cookie 文件路径
        headless: 是否无头模式
        upload_timeout: 上传超时时间（秒）

    返回:
        bool: 是否成功
    """
    logger.info(f"开始上传: {title}")
    logger.info(f"文件: {video_path}")
    if tags:
        logger.info(f"标签: {', '.join(tags)}")

    browser = await playwright.chromium.launch(
        headless=headless,
        args=['--lang=zh-CN']
    )

    try:
        # 加载 cookie
        context = await browser.new_context(
            storage_state=account_file,
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.4324.150 Safari/537.36'
        )
        await context.grant_permissions(['geolocation'])
        page = await context.new_page()

        # 1. 导航到视频编辑页面
        logger.info("打开百家号视频编辑页面...")
        await page.goto(
            "https://baijiahao.baidu.com/builder/rc/edit?type=videoV2",
            timeout=60000
        )
        await page.wait_for_timeout(5000)

        # 2. 关闭可能出现的弹窗（如"一键填写"提示）
        await _dismiss_popups(page)

        # 3. 上传视频文件
        logger.info("正在上传视频文件...")
        file_input = page.locator('input[type="file"][accept*=".mp4"]').first
        await file_input.set_input_files(video_path)

        # 4. 等待进入发布页面
        logger.info("等待进入视频发布页面...")
        await page.wait_for_timeout(5000)
        for selector in [
            'button:has-text("存草稿")',
            '[contenteditable="true"]',
        ]:
            try:
                await page.wait_for_selector(selector, timeout=15000)
                logger.info("发布页面已加载")
                break
            except:
                continue
        await page.wait_for_timeout(2000)

        # 5. 再次关闭弹窗（上传后可能弹出新提示）
        await _dismiss_popups(page)

        # 6. 填写标题
        logger.info(f"填写标题: {title}")
        title_filled = False
        title_editable = page.locator('[contenteditable="true"]')
        try:
            if await title_editable.count() > 0:
                await title_editable.first.click()
                await page.keyboard.press('Control+a')
                await page.keyboard.press('Delete')
                await page.wait_for_timeout(300)
                await page.keyboard.type(title[:30], delay=30)
                title_filled = True
                logger.info("标题填写成功")
        except Exception as e:
            logger.warning(f"标题填写失败: {e}")
        if not title_filled:
            logger.warning("未找到标题输入框，跳过标题填写")

        # 7. 等待视频上传/转码完成（严格等待）
        logger.info("等待视频上传完成...")
        start_time = time.time()
        upload_done = False
        while True:
            elapsed = int(time.time() - start_time)
            if elapsed > upload_timeout:
                logger.error(f"上传超时（{upload_timeout}秒）")
                return False

            # 检查上传失败
            if await page.locator('text=/上传失败/').count():
                logger.error("视频上传失败！")
                return False

            # 检查上传/转码中
            is_processing = await page.locator('text=/上传中|转码中|处理中|\\d+%/').count()

            if is_processing:
                if elapsed % 10 == 0:
                    logger.info(f"上传/转码中... 已等待 {elapsed}秒")
                await asyncio.sleep(3)
                continue

            # 没有处理中的标记，再等 5 秒确认
            await asyncio.sleep(5)
            is_still_processing = await page.locator('text=/上传中|转码中|处理中|\\d+%/').count()
            if not is_still_processing:
                logger.info(f"视频上传完成（{elapsed}秒）")
                upload_done = True
                break

        if not upload_done:
            return False

        # 8. 等待封面生成
        logger.info("等待封面生成...")
        try:
            for _ in range(30):
                if await page.locator("div.cheetah-spin-container img, img[class*='cover']").count():
                    logger.info("封面已生成")
                    break
                await asyncio.sleep(1)
        except Exception:
            pass

        # 9. 再次关闭弹窗
        await _dismiss_popups(page)

        # 10. 点击"存草稿"（用 JS click 避免被遮挡）
        logger.info("正在保存到草稿箱...")
        draft_saved = False

        draft_btn = page.locator("button:has-text('存草稿')")
        if await draft_btn.count() > 0:
            # 先滚动到按钮可见
            await draft_btn.first.scroll_into_view_if_needed()
            await page.wait_for_timeout(500)
            # 用 JS 点击，避免被弹窗/遮罩拦截
            await draft_btn.first.evaluate('el => el.click()')
            draft_saved = True
            logger.info("已点击存草稿按钮 (JS click)")

        if not draft_saved:
            # 回退：尝试其他文字
            for text in ['存为草稿', '保存草稿', '保存为草稿']:
                btn = page.locator(f"button:has-text('{text}')")
                if await btn.count() > 0:
                    await btn.first.evaluate('el => el.click()')
                    draft_saved = True
                    logger.info(f"已点击 [{text}] 按钮")
                    break

        if not draft_saved:
            logger.error("未能找到存草稿按钮！")
            screenshot_path = Path(__file__).parent / "debug_screenshot.png"
            await page.screenshot(path=str(screenshot_path), full_page=True)
            return False

        # 11. 等待保存结果
        await page.wait_for_timeout(5000)

        # 12. 检查是否有弹窗提示（如"提交成功"之类的）
        # 如果页面跳转到 clue 页面，说明是发布而非存草稿
        current_url = page.url
        if 'clue' in current_url:
            logger.warning("页面跳转到了内容管理页，说明触发了发布而非存草稿！")
            return False

        # 检查是否有错误提示
        error_el = page.locator('text=/请填写|不能为空|格式不对|审核失败/')
        if await error_el.count():
            error_text = await error_el.first.inner_text()
            logger.error(f"保存失败: {error_text}")
            return False

        # 检查是否有成功提示
        success_el = page.locator('text=/保存成功|已保存|草稿保存成功/')
        if await success_el.count():
            logger.info("检测到保存成功提示")

        logger.info(f"✅ 视频已保存到草稿箱: {title}")

        # 更新 cookie（保存失败不影响上传结果）
        try:
            await context.storage_state(path=account_file)
        except Exception as e:
            logger.warning(f"更新cookie失败（不影响上传）: {e}")
        return True

    except Exception as e:
        logger.error(f"上传过程出错: {e}")
        try:
            screenshot_path = Path(__file__).parent / "error_screenshot.png"
            await page.screenshot(path=str(screenshot_path), full_page=True)
            logger.info(f"已保存错误截图到: {screenshot_path}")
        except:
            pass
        return False

    finally:
        await browser.close()


async def _dismiss_popups(page):
    """关闭百家号页面上可能出现的各种弹窗"""
    popup_selectors = [
        'button:has-text("我知道了")',
        'button:has-text("知道了")',
        'button:has-text("关闭")',
        'div[class*="modal"] button:has-text("确定")',
        'div[class*="dialog"] button:has-text("确定")',
        'span[class*="close"]',
        'div[class*="notice"] button:has-text("×")',
        'button:has-text("×")',
    ]
    for sel in popup_selectors:
        try:
            btn = page.locator(sel)
            count = await btn.count()
            if count > 0:
                for i in range(count):
                    el = btn.nth(i)
                    if await el.is_visible():
                        await el.click()
                        logger.info(f"关闭弹窗: {sel}")
                        await page.wait_for_timeout(500)
        except Exception:
            pass
    await page.wait_for_timeout(500)


async def batch_upload(config: dict):
    """
    批量上传视频到百家号草稿箱

    参数:
        config: 配置字典
    """
    video_folder = config['video_folder']
    cookie_file = config['cookie_file']
    headless = config.get('headless', False)
    delay = config.get('upload_delay_seconds', 10)
    max_title_len = config.get('title_max_length', 30)

    # 1. 检查认证
    logger.info("=" * 50)
    logger.info("百家号视频自动上传工具")
    logger.info("=" * 50)

    if not await setup_auth(cookie_file):
        logger.error("认证失败，退出")
        return

    # 2. 获取视频文件列表
    video_files = get_video_files(video_folder)
    if not video_files:
        logger.warning(f"在 {video_folder} 中未找到视频文件")
        logger.info("请将 .mp4/.mov/.avi 等视频文件放入该文件夹后重试")
        return

    logger.info(f"找到 {len(video_files)} 个视频文件")
    for i, f in enumerate(video_files, 1):
        logger.info(f"  {i}. {f.name}")

    # 3. 逐个上传
    success_count = 0
    fail_count = 0

    async with async_playwright() as p:
        for i, video_file in enumerate(video_files, 1):
            logger.info(f"\n{'='*40}")
            logger.info(f"处理第 {i}/{len(video_files)} 个视频")
            logger.info(f"{'='*40}")

            title, tags = extract_title_and_tags(video_file.name, max_title_len)

            result = await upload_video_to_draft(
                playwright=p,
                video_path=str(video_file),
                title=title,
                tags=tags,
                account_file=cookie_file,
                headless=headless
            )

            if result:
                success_count += 1
                # 成功后移动到已上传文件夹
                uploaded_dir = Path(video_folder) / "_已上传"
                uploaded_dir.mkdir(exist_ok=True)
                try:
                    dest = uploaded_dir / video_file.name
                    video_file.rename(dest)
                    logger.info(f"已移动到: {dest}")
                except Exception as e:
                    logger.warning(f"移动文件失败: {e}")
            else:
                fail_count += 1

            # 上传间隔
            if i < len(video_files):
                logger.info(f"等待 {delay} 秒后继续...")
                await asyncio.sleep(delay)

    # 4. 汇总
    logger.info(f"\n{'='*50}")
    logger.info(f"上传完成！成功: {success_count}, 失败: {fail_count}, 共计: {len(video_files)}")
    logger.info(f"{'='*50}")


async def upload_single(config: dict, video_path: str):
    """上传单个视频"""
    cookie_file = config['cookie_file']
    headless = config.get('headless', False)
    max_title_len = config.get('title_max_length', 30)

    if not os.path.exists(video_path):
        logger.error(f"视频文件不存在: {video_path}")
        return False

    if not await setup_auth(cookie_file):
        logger.error("认证失败，退出")
        return False

    title, tags = extract_title_and_tags(Path(video_path).name, max_title_len)

    async with async_playwright() as p:
        return await upload_video_to_draft(
            playwright=p,
            video_path=video_path,
            title=title,
            tags=tags,
            account_file=cookie_file,
            headless=headless
        )
