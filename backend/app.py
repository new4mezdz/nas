"""NAS 节点端入口。

业务接口都在 routes/ 下，这里负责创建应用、注册蓝图，以及启动硬件监控和 LibreOffice。
"""
import glob
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s [%(name)s] %(message)s',
    datefmt='%H:%M:%S',
)
logger = logging.getLogger(__name__)


def is_admin():
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False


def run_as_admin(script_path):
    """通过 UAC 以管理员身份重新启动本脚本。"""
    try:
        import ctypes
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, script_path, None, 1
        )
        return result > 32
    except Exception as e:
        logger.error('请求管理员权限失败: %s', e)
        return False


# 没有管理员权限时先申请提权并重启，放在导入业务模块之前，避免重复初始化。
if __name__ == '__main__' and os.name == 'nt' and not is_admin():
    logger.info('程序需要管理员权限，正在请求，请在 UAC 对话框中点击"是"')
    if run_as_admin(' '.join(sys.argv)):
        logger.info('程序即将以管理员权限重启...')
        sys.exit(0)
    logger.warning('未能获取管理员权限，部分功能可能受限，建议右键程序选择"以管理员身份运行"')

import requests
from flask import Flask, request, jsonify, send_from_directory, g, make_response
from flask_socketio import SocketIO

from common import get_db
from auth import init_auth
from permission_decorator import permission_required
from ec_engine.rs_systematic import encode as rs_encode
import Storage_pool
from encryption import EncryptionManager
from config import (
    BACKEND_DIR, EC_CFG_PATH, EC_IDX_PATH, ENCRYPTION_CFG_PATH,
    FLASK_HOST, FLASK_PORT, OHM_PORT, FlaskConfig,
    runtime_config, SOFFICE_PATH
)
from services import load_json, save_json, decode_from_dict
from sockets import init_collaboration_events
from tasks import (
    register_to_master, fetch_nas_center_config,
    update_nas_center_url_periodically, start_cleanup_thread
)
from tasks.node_reporter import load_node_config, save_node_config

app = Flask(__name__, static_folder="../static", static_url_path="/static")
app.config.from_object(FlaskConfig)

init_auth(app)

socketio = SocketIO(app, cors_allowed_origins="*", async_mode='eventlet')
init_collaboration_events(socketio)

encryption_manager = EncryptionManager(config_path=ENCRYPTION_CFG_PATH)


@app.teardown_appcontext
def close_db(error):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_share_table():
    db = get_db()
    db.execute('''
        CREATE TABLE IF NOT EXISTS share_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_path TEXT NOT NULL,
            token TEXT UNIQUE NOT NULL,
            password TEXT,
            expire_at DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    db.commit()


def init_collab_share_table():
    db = get_db()
    db.execute('''
        CREATE TABLE IF NOT EXISTS collab_shares (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            share_id TEXT UNIQUE NOT NULL,
            file_path TEXT NOT NULL,
            guest_prefix TEXT DEFAULT '访客',
            expire_at DATETIME,
            created_by TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    db.commit()


def init_user_data_tables():
    db = get_db()
    db.execute('''
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            path TEXT NOT NULL,
            name TEXT NOT NULL,
            is_dir BOOLEAN,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, path)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS recent_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            path TEXT NOT NULL,
            name TEXT NOT NULL,
            is_dir BOOLEAN,
            accessed_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    db.commit()


with app.app_context():
    init_share_table()
    init_user_data_tables()
    init_collab_share_table()

from routes import (
    user_bp,
    system_bp, init_system_routes,
    setup_bp, init_setup_routes,
    auth_bp,
    admin_bp,
    share_bp, init_share_routes,
    encryption_bp, init_encryption_routes,
    pool_bp, init_pool_routes,
    ec_bp, init_ec_routes,
    file_bp, init_file_routes,
)

# 旧版文件管理接口
from filemanager import file_bp as filemanager_bp, init_filemanager


def init_all_routes():
    """把各路由模块要用的对象注入进去。"""
    init_system_routes(
        load_json=load_json,
        ec_cfg_path=EC_CFG_PATH,
        load_node_config=load_node_config,
        encryption_manager=encryption_manager
    )

    init_setup_routes(
        save_node_config=save_node_config,
        load_node_config=load_node_config
    )

    init_share_routes(
        ec_cfg_path=EC_CFG_PATH,
        ec_idx_path=EC_IDX_PATH,
        load_json=load_json,
        save_json=save_json,
        decode_from_dict=decode_from_dict,
        encryption_manager=encryption_manager,
        storage_pool=Storage_pool,
        rs_encode=rs_encode
    )

    init_encryption_routes(
        encryption_manager=encryption_manager,
        load_json=load_json,
        save_json=save_json
    )

    init_pool_routes(
        storage_pool=Storage_pool,
        encryption_manager=encryption_manager
    )

    init_ec_routes(
        ec_cfg_path=EC_CFG_PATH,
        ec_idx_path=EC_IDX_PATH,
        load_json=load_json,
        save_json=save_json,
        decode_from_dict=decode_from_dict,
        rs_encode=rs_encode
    )

    init_file_routes(
        ec_cfg_path=EC_CFG_PATH,
        ec_idx_path=EC_IDX_PATH,
        load_json=load_json,
        save_json=save_json,
        decode_from_dict=decode_from_dict,
        rs_encode=rs_encode,
        encryption_manager=encryption_manager,
        storage_pool=Storage_pool
    )

    init_filemanager(encryption_manager=encryption_manager)


def register_blueprints():
    app.register_blueprint(user_bp)
    app.register_blueprint(system_bp)
    app.register_blueprint(setup_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(share_bp)
    app.register_blueprint(encryption_bp)
    app.register_blueprint(pool_bp)
    app.register_blueprint(ec_bp)
    app.register_blueprint(file_bp)
    app.register_blueprint(filemanager_bp)


@app.before_request
def strip_proxy_prefix():
    """经管理端代理的请求带有 /proxy/node/<节点ID> 前缀，这里去掉。"""
    match = re.match(r'^/proxy/node/[^/]+(/.*)', request.path)
    if match:
        request.environ['PATH_INFO'] = match.group(1)


@app.route('/images/help/<path:filename>')
def serve_help_images(filename):
    help_images_dir = os.path.join(app.static_folder, 'images', 'help')
    return send_from_directory(help_images_dir, filename)


@app.route('/static/pwa/manifest.json')
def pwa_manifest():
    manifest_data = {
        "name": "NAS控制面板",
        "short_name": "NAS",
        "description": "个人网络存储系统管理界面",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#f7fafc",
        "theme_color": "#2c3e50",
        "lang": "zh-CN",
        "scope": "/",
        "icons": [
            {"src": "/static/pwa/icons/icon-192.png", "sizes": "192x192", "type": "image/png",
             "purpose": "any maskable"},
            {"src": "/static/pwa/icons/icon-512.png", "sizes": "512x512", "type": "image/png",
             "purpose": "any maskable"}
        ]
    }
    response = jsonify(manifest_data)
    response.headers['Content-Type'] = 'application/manifest+json'
    response.headers['Cache-Control'] = 'public, max-age=86400'
    return response


@app.route('/static/pwa/sw.js')
def pwa_service_worker():
    response = send_from_directory('../client/pwa', 'sw.js', mimetype='application/javascript')
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return response


@app.route('/favicon.ico')
def favicon():
    return send_from_directory('../static/pwa/icons', 'icon-192.png', mimetype='image/png')


@app.route('/api/office/convert-pdf', methods=['GET'])
@permission_required('readonly')
def api_convert_to_pdf():
    """用 LibreOffice 把 Office 文件转成 PDF 供预览。"""
    file_path = request.args.get('path', '')
    if not file_path:
        return jsonify({"error": "缺少 path 参数"}), 400

    if file_path.startswith('pool://'):
        try:
            path_part = file_path[7:]
            parts = path_part.split('/', 1)
            volume = parts[0]
            subpath = parts[1] if len(parts) > 1 else ''
            virtual_path = f"{volume}/{subpath}" if subpath else volume
            actual_path = Storage_pool.get_file_path(virtual_path)
        except Exception as e:
            return jsonify({"error": str(e)}), 404
    else:
        actual_path = file_path

    if not os.path.exists(actual_path):
        return jsonify({"error": "文件不存在"}), 404

    temp_dir = tempfile.mkdtemp()
    try:
        cmd = [SOFFICE_PATH, '--headless', '--convert-to', 'pdf', '--outdir', temp_dir, actual_path]
        result = subprocess.run(cmd, capture_output=True, timeout=120)

        if result.returncode != 0:
            return jsonify({"error": "转换失败", "detail": result.stderr.decode('utf-8', errors='ignore')}), 500

        pdf_files = glob.glob(os.path.join(temp_dir, '*.pdf'))
        if not pdf_files:
            return jsonify({"error": "未生成 PDF 文件"}), 500

        with open(pdf_files[0], 'rb') as f:
            pdf_data = f.read()

        shutil.rmtree(temp_dir, ignore_errors=True)

        response = make_response(pdf_data)
        response.headers['Content-Type'] = 'application/pdf'
        return response

    except subprocess.TimeoutExpired:
        return jsonify({"error": "转换超时"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500


PROJECT_ROOT = Path(__file__).parent
OHM_PATH = str(PROJECT_ROOT / 'LibreHardwareMonitor-net472' / 'LibreHardwareMonitor.exe')
LO_LAUNCHER_PATH = os.path.join(BACKEND_DIR, 'tool', 'LibreOfficePortable', 'LibreOfficePortable.exe')
DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000


def start_librehardwaremonitor():
    """启动 LibreHardwareMonitor。已经在运行时返回 "already_running"。"""
    logger.info('正在启动 LibreHardwareMonitor...')

    try:
        response = requests.get(f'http://localhost:{OHM_PORT}/data.json', timeout=2)
        if response.status_code == 200:
            logger.info('LibreHardwareMonitor 已在运行')
            return "already_running"
    except:
        pass

    if not os.path.exists(OHM_PATH):
        logger.warning('未找到 LibreHardwareMonitor.exe: %s', OHM_PATH)
        return None

    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/F', '/IM', 'LibreHardwareMonitor.exe'],
                           check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except:
        pass

    try:
        ohm_proc = subprocess.Popen(
            [OHM_PATH], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd=os.path.dirname(OHM_PATH), creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW
        )

        # 网页服务起来要几秒，最多等 15 秒
        for _ in range(15):
            time.sleep(1)
            try:
                response = requests.get(f'http://localhost:{OHM_PORT}/data.json', timeout=2)
                if response.status_code == 200:
                    logger.info('LibreHardwareMonitor 已就绪')
                    return ohm_proc
            except:
                continue

        return ohm_proc

    except Exception as e:
        logger.error('LibreHardwareMonitor 启动失败: %s', e)
        return None


def start_libreoffice_service():
    logger.info('正在启动 LibreOffice Portable...')

    # 先结束上次遗留的进程
    try:
        if os.name == 'nt':
            for image in ('LibreOfficePortable.exe', 'soffice.exe', 'soffice.bin'):
                subprocess.run(['taskkill', '/F', '/IM', image],
                               check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.5)
    except:
        pass

    if not os.path.exists(LO_LAUNCHER_PATH):
        logger.warning('未找到 LibreOffice Portable: %s', LO_LAUNCHER_PATH)
        return None

    try:
        lo_proc = subprocess.Popen(
            [LO_LAUNCHER_PATH],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
        logger.info('LibreOffice Portable 已启动')
        return lo_proc
    except Exception as e:
        logger.warning('LibreOffice 启动失败: %s', e)
        return None


def verify_master_connection(config):
    """向管理端校验共享密钥。True/False 表示通过/不通过，None 表示无法判断。"""
    try:
        resp = requests.post(
            f"{config['master_url']}/api/nodes/verify-secret",
            json={"node_id": config.get('node_id'), "secret": config.get('shared_secret')},
            timeout=5
        )
        if resp.status_code == 200:
            return True
        elif resp.status_code in [401, 403]:
            return False
        return None
    except:
        return None


if __name__ == '__main__':
    logger.info('正在启动文件管理系统...')
    start_cleanup_thread()

    node_config = load_node_config()
    need_setup = False

    if not node_config:
        logger.info('未找到 node_config.json，进入首次配置模式')
        need_setup = True
    else:
        logger.info('正在验证管理端连接密钥...')
        if verify_master_connection(node_config) is False:
            logger.warning('密钥验证失败，进入配置模式')
            need_setup = True

    if need_setup:
        app.config['SETUP_MODE'] = True
        init_setup_routes(save_node_config, load_node_config)
        register_blueprints()

        try:
            logger.info('请访问 http://localhost:%s 完成配置', FLASK_PORT)
            socketio.run(app, host=FLASK_HOST, port=FLASK_PORT, debug=False)
        except KeyboardInterrupt:
            logger.info('程序正在退出...')
        except Exception as e:
            logger.error('启动失败: %s', e)

    else:
        runtime_config.load_from_node_config(node_config)
        logger.info('管理端地址: %s', runtime_config.nas_center_api_url)
        logger.info('节点ID: %s', runtime_config.this_node_id)

        init_all_routes()
        register_blueprints()

        ohm_proc = None
        lo_proc = None
        try:
            ohm_proc = start_librehardwaremonitor()
            lo_proc = start_libreoffice_service()

            # 管理端可能比节点晚启动，注册和获取公网地址都在后台线程里重试
            threading.Thread(target=register_to_master, daemon=True).start()
            threading.Thread(target=fetch_nas_center_config, daemon=True).start()
            threading.Thread(target=update_nas_center_url_periodically, daemon=True).start()

            logger.info('本地访问: http://localhost:%s', FLASK_PORT)
            logger.info('局域网访问: http://<本机IP>:%s', FLASK_PORT)
            if ohm_proc:
                logger.info('硬件监控: http://localhost:%s', OHM_PORT)
            if lo_proc:
                logger.info('文档预览: LibreOffice 已就绪')

            socketio.run(app, host=FLASK_HOST, port=FLASK_PORT, debug=False)

        except KeyboardInterrupt:
            logger.info('程序正在退出...')
        except Exception as e:
            logger.error('启动失败: %s', e)
        finally:
            logger.info('正在清理...')
            if ohm_proc and ohm_proc != "already_running":
                try:
                    ohm_proc.terminate()
                    ohm_proc.wait(timeout=5)
                    logger.info('LibreHardwareMonitor 已关闭')
                except:
                    pass

            if lo_proc and lo_proc != "already_running":
                try:
                    lo_proc.terminate()
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/F', '/IM', 'soffice.bin'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    logger.info('LibreOffice 已关闭')
                except:
                    pass

            logger.info('清理完成')
