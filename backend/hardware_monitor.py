import logging
import time

import requests

from config import OHM_PORT

logger = logging.getLogger(__name__)


class HardwareMonitor:
    """OpenHardwareMonitor 数据获取类"""

    def __init__(self, ohm_url="http://localhost:8085", cache_duration=5):
        self.ohm_url = ohm_url.rstrip('/')
        self.cache_duration = cache_duration
        self._cache = None
        self._cache_time = 0

    def get_hardware_data(self):
        current_time = time.time()

        if self._cache and (current_time - self._cache_time) < self.cache_duration:
            return self._cache

        try:
            response = requests.get(f"{self.ohm_url}/data.json", timeout=2)
            response.raise_for_status()
            data = response.json()

            result = self._parse_ohm_data(data)

            self._cache = result
            self._cache_time = current_time

            return result
        except Exception as e:
            logger.error(f"获取硬件数据失败: {e}")
            return self._cache

    def _parse_ohm_data(self, data):
        """按前端使用的类别汇总硬件传感器读数。"""
        readings = {
            'temperatures': [],
            'fans': [],
            'voltages': [],
            'powers': [],
            'clocks': [],
            'disks_temp': [],
            'memory_load': None,
        }

        def visit(node, is_disk=False):
            name = node.get('Text', '')
            if any(label in name for label in ('HDD', 'SSD', 'NVMe', 'SATA')):
                is_disk = True

            # 先读子节点，同一分支的汇总负载可以覆盖更细的读数。
            for child in node.get('Children', ()):
                visit(child, is_disk)

            if 'Text' not in node or 'Value' not in node:
                return

            raw = node['Value']
            if '°C' in raw:
                category = 'disks_temp' if is_disk else 'temperatures'
                unit = ' °C'
            elif 'RPM' in raw:
                category, unit = 'fans', ' RPM'
            elif ' W' in raw:
                category, unit = 'powers', ' W'
            elif 'MHz' in raw:
                category, unit = 'clocks', ' MHz'
            elif '%' in raw:
                category, unit = 'memory_load', ' %'
            elif 'V' in raw:
                category, unit = 'voltages', ' V'
            else:
                return

            try:
                value = float(raw.replace(unit, ''))
            except ValueError:
                return

            if category == 'memory_load':
                if 'Memory' in name or 'RAM' in name or 'Load' in name:
                    readings['memory_load'] = value
            else:
                readings[category].append({'name': name, 'value': value})

        visit(data)
        return readings


hardware_monitor = HardwareMonitor(f'http://localhost:{OHM_PORT}')
