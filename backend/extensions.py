# extensions.py
# -*- coding: utf-8 -*-
"""
Flask 扩展初始化模块
所有 Flask 扩展在此统一初始化，避免循环导入
"""

from flask_socketio import SocketIO

# 先创建共享实例，在应用初始化时绑定。
socketio = SocketIO(cors_allowed_origins="*", async_mode='eventlet')


def init_extensions(app):
    """
    初始化所有扩展
    在 create_app() 或 app.py 中调用
    """
    socketio.init_app(app)
    print("[EXTENSIONS] SocketIO 初始化完成")
