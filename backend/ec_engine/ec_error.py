class ECError(Exception):
    """纠删码基础错误类"""


class InsufficientShardsError(ECError):
    """可用分片不足错误"""


class InvalidParameterError(ECError):
    """参数无效错误"""


class DecodeFailedError(ECError):
    """解码失败错误"""
