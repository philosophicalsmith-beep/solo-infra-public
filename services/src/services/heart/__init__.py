"""[V4.5 API-STABLE] Heart 协议层公开接口。

公开接口清单：
- ``HeartContract``: Heart 合同命名空间别名
- ``HeartFacade``: Heart 统一入口 facade
- ``gate``: 健康 gate 执行模块
- ``gate_contract``: Heart 合同模块
- ``heartbeat``: 健康检查模块
- ``notify``: operator 通知模块
- ``schedule_registry``: 声明式唤醒时刻表模块
"""

from services.heart import gate
from services.heart import gate_contract
from services.heart import heartbeat
from services.heart import notify
from services.heart import schedule_registry
from services.heart import gate_contract as HeartContract
from services.heart.facade import HeartFacade

__all__ = [
    "HeartContract",
    "HeartFacade",
    "gate",
    "gate_contract",
    "heartbeat",
    "notify",
    "schedule_registry",
]
