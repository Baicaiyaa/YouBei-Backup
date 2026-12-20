# -*- coding: utf-8 -*-
"""构建模式开关：
SHARE = False → 作者自用（预置 12 个真实任务：手机备份 5 项 + E→F 7 项镜像）
SHARE = False  → 分发给别人的干净分享版（首次安装只保留 2 个示例任务，不含任何个人路径）
由 tools/make_dist.py 临时置 True 打包分享版后自动恢复 False。
"""
SHARE = False
