import logging
from functools import wraps
from flask import session, jsonify, request, g
import requests

from config import runtime_config

logger = logging.getLogger(__name__)

# 定义权限级别
PERM_READONLY = 1
PERM_READWRITE = 2
PERM_FULLCONTROL = 3

PERMISSION_MAP = {
    'readonly': PERM_READONLY,
    'readwrite': PERM_READWRITE,
    'fullcontrol': PERM_FULLCONTROL
}


def check_permission_level(user_permission, required_permission):
    """
    检查用户权限是否满足要求
    user_permission: 'readonly', 'readwrite', 'fullcontrol'
    required_permission: 'readonly', 'readwrite', 'fullcontrol'
    """
    user_level = PERMISSION_MAP.get(user_permission, 0)
    required_level = PERMISSION_MAP.get(required_permission, 0)
    return user_level >= required_level


def verify_user_permission_from_center(username):
    """
    向管理端查询用户权限
    返回: {'file_permission': 'readonly', 'role': 'user'} 或 None
    """
    try:
        response = requests.post(
            f"{runtime_config.nas_center_api_url}/api/internal/get-user-permission",
            json={'username': username},
            headers={'X-NAS-Secret': runtime_config.nas_shared_secret},
            timeout=3
        )

        if response.status_code == 200:
            data = response.json()
            return {
                'file_permission': data.get('file_permission', 'readonly'),
                'role': data.get('role', 'user')
            }
        return None
    except Exception as e:
        logger.error(f"向管理端查询权限失败: {e}")
        return None


def permission_required(required_permission):
    """
    权限检查装饰器
    """

    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            secret = request.headers.get('X-NAS-Secret')
            if secret == runtime_config.nas_shared_secret:
                # 管理端已验证过用户登录和权限，直接放行
                return f(*args, **kwargs)

            if 'user' in g and hasattr(g, 'user'):
                user_permission = session.get('file_permission', 'readonly')

                if check_permission_level(user_permission, required_permission):
                    return f(*args, **kwargs)
                else:
                    return jsonify({'error': '权限不足'}), 403

            # 没有本地会话时，向管理端查询该用户的权限。
            username = request.headers.get('X-NAS-Username')
            if username:
                perm_data = verify_user_permission_from_center(username)
                if perm_data and check_permission_level(perm_data['file_permission'], required_permission):
                    return f(*args, **kwargs)
                else:
                    return jsonify({'error': '权限不足或验证失败'}), 403

            return jsonify({'error': '未登录或未授权'}), 401

        return decorated_function

    return decorator
