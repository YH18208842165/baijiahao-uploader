---
name: baijiahao-uploader
description: 抖音视频一键去水印并自动发布到百家号草稿箱。支持抖音链接输入、批量处理、本地视频上传。
user_invocable: true
---

# 抖音 → 百家号草稿箱 自动流水线

一键完成：抖音链接 → 去水印下载 → 自动上传到百家号草稿箱。

## 核心用法

### 抖音链接模式（推荐）
```bash
python D:/tools/baijiahao-uploader/main.py "https://v.douyin.com/xxxxx/"
```

### 批量处理多个链接
```bash
python D:/tools/baijiahao-uploader/main.py "链接1" "链接2" "链接3"
```

### 从文件读取链接
```bash
python D:/tools/baijiahao-uploader/main.py --from-file D:/links.txt
```
文件格式：每行一个链接，`#` 开头的行为注释。

### 上传本地视频
```bash
python D:/tools/baijiahao-uploader/main.py --file D:/video.mp4
```

### 批量上传 videos 文件夹
```bash
python D:/tools/baijiahao-uploader/main.py
```

### 登录与检查
```bash
python D:/tools/baijiahao-uploader/main.py --login   # 扫码登录百家号
python D:/tools/baijiahao-uploader/main.py --check   # 检查登录状态
```

## 工作流程

1. 用户提供抖音分享链接
2. 工具自动解析短链接、提取视频ID、获取无水印下载地址
3. 下载无水印视频到本地
4. 自动打开百家号、上传视频、填写标题
5. 自动点击"存草稿"保存到草稿箱
6. 成功后视频移入 `_已上传` 文件夹

## 文件名规则

视频文件名自动解析为标题和标签：
- `美食教程.mp4` → 标题="美食教程"
- `美食教程 #烹饪 #家常菜.mp4` → 标题="美食教程"，标签=["烹饪", "家常菜"]

## 首次使用

运行 `--login` 扫码登录百家号，cookie 自动保存，后续无需重复登录。

## 配置文件

`D:\tools\baijiahao-uploader\config.json` 可调整：
- `headless`: 无头模式（默认 false）
- `upload_delay_seconds`: 上传间隔秒数（默认 10）
- `title_max_length`: 标题最大长度（默认 30）
