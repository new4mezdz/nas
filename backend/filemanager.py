import os
import shutil
from datetime import datetime
from flask import Blueprint, request, jsonify, session
from common import get_actual_file_path, is_path_allowed, _is_ec_volume
from permission_decorator import permission_required

file_bp = Blueprint('filemanager', __name__, url_prefix='/api')

_ctx = {'encryption_manager': None}


def init_filemanager(encryption_manager):
    _ctx['encryption_manager'] = encryption_manager


@file_bp.route('/mkdir', methods=['POST'])
@permission_required('readwrite')
def make_dir():
    data = request.json
    parent = data.get('parent', '/')
    new_dir = data.get('name')

    if not new_dir:
        return jsonify({"error": "目录名不能为空"}), 400
    if not parent:
        return jsonify({'error': '父路径不能为空'}), 400

    if _is_ec_volume(parent):
        return jsonify({'success': True, 'message': '虚拟目录将在上传文件后自动体现'})

    try:
        parent_abs = get_actual_file_path(parent)

        if not parent_abs or _is_ec_volume(parent_abs):
            return jsonify({"error": "路径无效或 EC 卷处理错误"}), 400
        if not os.path.isdir(parent_abs):
            return jsonify({"error": "目标父目录不存在"}), 404

        abs_path = os.path.join(parent_abs, new_dir)

        if not is_path_allowed(abs_path):
            return jsonify({"error": "不允许访问该路径"}), 403

        if os.path.exists(abs_path):
            return jsonify({"error": "目录已存在"}), 400

        os.makedirs(abs_path, exist_ok=False)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@file_bp.route('/edit', methods=['GET', 'POST'])
@permission_required('readonly')
def edit_file():
    req_path = request.args.get('path') or request.get_json().get('path')
    if not req_path:
        return jsonify({"error": "未指定文件路径"}), 400

    if _is_ec_volume(req_path):
        return jsonify({"error": "EC卷文件编辑功能暂不支持"}), 501

    actual_path = get_actual_file_path(req_path)

    if not actual_path or not os.path.exists(actual_path) or not os.path.isfile(actual_path):
        return jsonify({'error': '文件不存在或不是文件'}), 404
    if not is_path_allowed(actual_path):
        return jsonify({"error": "路径不在允许的目录中"}), 403

    # 在线编辑按明文读写，用在加密盘上会读出乱码、保存时把密文覆盖成明文
    encryption_manager = _ctx['encryption_manager']
    if encryption_manager and encryption_manager.is_path_encrypted(actual_path):
        return jsonify({"error": "加密磁盘上的文件暂不支持在线编辑"}), 501

    if request.method == 'GET':
        try:
            encodings = ['utf-8', 'utf-16', 'gbk', 'latin-1']
            content = None
            for encoding in encodings:
                try:
                    with open(actual_path, 'r', encoding=encoding) as f:
                        content = f.read()
                    break
                except UnicodeDecodeError:
                    continue
            if content is None:
                return jsonify({"error": "无法读取文件，编码格式不支持"}), 400
            return jsonify({"success": True, "content": content})
        except Exception as e:
            return jsonify({"error": f"读取失败: {str(e)}"}), 500

    elif request.method == 'POST':

        # 读取只需 readonly，保存还需要写权限。
        user_perm = session.get('file_permission', 'readonly')
        user_role = session.get('role')

        if user_role != 'admin' and user_perm not in ['readwrite', 'fullcontrol']:
            return jsonify({
                "error": "权限不足",
                "message": f"保存文件需要 'readwrite' 或 'fullcontrol' 权限，您当前为 '{user_perm}'"
            }), 403

        data = request.get_json()
        new_content = data.get('content', '')

        try:
            # 备份原文件
            backup_name = os.path.basename(actual_path) + '.bak_' + datetime.now().strftime('%Y%m%d_%H%M%S')
            backup_path = os.path.join(os.path.dirname(actual_path), backup_name)
            shutil.copy2(actual_path, backup_path)

            # 保存新内容
            with open(actual_path, 'w', encoding='utf-8') as f:
                f.write(new_content)

            return jsonify({"success": True, "message": "保存成功，已备份原文件为 " + backup_name})
        except Exception as e:
            return jsonify({"error": f"保存失败: {str(e)}"}), 500
