"""节点端配置。

所有可调整的配置都从这里读：先取下面的默认值，再用同目录 config.ini 里的同名项覆盖，
config.ini 的写法见 config.example.ini。

管理端地址、共享密钥和节点 ID 以首次配置向导生成的 node_config.json 为准，
启动时由 runtime_config.load_from_node_config() 载入。
"""
import configparser
import logging
import os
from datetime import timedelta

logger = logging.getLogger(__name__)

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
INI_PATH = os.path.join(BACKEND_DIR, 'config.ini')

EC_CFG_PATH = os.path.join(BACKEND_DIR, 'ec_config.json')
EC_IDX_PATH = os.path.join(BACKEND_DIR, 'ec_index.json')
ENCRYPTION_CFG_PATH = os.path.join(BACKEND_DIR, 'encryption_config.json')
NODE_CONFIG_PATH = os.path.join(BACKEND_DIR, 'node_config.json')

_ini = configparser.ConfigParser(interpolation=None)
_ini.read(INI_PATH, encoding='utf-8')


def _get(section, key, default):
    """取 config.ini 中的一项，没写就用默认值，类型跟默认值一致。"""
    if not _ini.has_option(section, key):
        return default
    if isinstance(default, bool):
        return _ini.getboolean(section, key)
    if isinstance(default, int):
        return _ini.getint(section, key)
    return _ini.get(section, key).strip()


FLASK_HOST = _get('server', 'host', '0.0.0.0')
FLASK_PORT = _get('server', 'port', 5000)
OHM_PORT = _get('hardware', 'ohm_port', 8085)  # LibreHardwareMonitor 的网页端口

SECRET_KEY = _get('security', 'secret_key', 'super-secret-key')
# 管理端签发跳转令牌用的密钥，两边必须一致
ACCESS_TOKEN_SECRET = _get('security', 'access_token_secret', 'your-access-token-secret-key')
# 节点与管理端互相调用时放在 X-NAS-Secret 头里，两边必须一致
NAS_SHARED_SECRET = _get('security', 'shared_secret', 'your-shared-secret-key')
NAS_CENTER_API_URL = _get('center', 'api_url', 'http://127.0.0.1:8080')


class FlaskConfig:
    SECRET_KEY = SECRET_KEY
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = False
    SESSION_COOKIE_PATH = '/'
    SESSION_COOKIE_NAME = 'client_session'  # 和管理端的 nas_session 分开
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)


def get_soffice_path():
    """优先用 tool/ 下的便携版 LibreOffice，找不到再用系统安装的。"""
    exe = 'soffice.exe' if os.name == 'nt' else 'soffice'
    portable_path = os.path.join(
        BACKEND_DIR, 'tool', 'LibreOfficePortable', 'App', 'libreoffice', 'program', exe
    )
    if os.path.exists(portable_path):
        logger.info('使用便携版 LibreOffice: %s', portable_path)
        return portable_path

    logger.info('使用系统 LibreOffice')
    return 'soffice'


SOFFICE_PATH = get_soffice_path()


class RuntimeConfig:
    """启动后才确定、运行中可能变化的配置。

    用到时直接读 runtime_config 的属性，不要在模块导入时拷贝成常量，
    否则拿到的是载入 node_config.json 之前的默认值。
    """

    def __init__(self):
        self.nas_center_api_url = NAS_CENTER_API_URL
        self.nas_shared_secret = NAS_SHARED_SECRET
        self.nas_center_public_url = None  # 由后台任务从管理端获取
        self.this_node_id = None

    def load_from_node_config(self, node_config):
        if not node_config:
            return
        self.nas_center_api_url = node_config.get('master_url', self.nas_center_api_url)
        self.nas_shared_secret = node_config.get('shared_secret', self.nas_shared_secret)
        self.this_node_id = node_config.get('node_id', self.this_node_id)
        logger.info('已加载节点配置: node_id=%s', self.this_node_id)


runtime_config = RuntimeConfig()
