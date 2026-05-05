"""[V4.5 API-STABLE] Spine 协议层公开接口。

公开接口清单：
- ``ApprovalProtocol``: 通用审批协议命名空间别名
- ``SpineContract``: control-plane 合同命名空间别名
- ``approval_protocol``: 通用审批协议模块
- ``control_plane_contract``: control-plane 合同模块
- ``governance_gate``: 通用 gate 协议模块
- ``quota_registry``: 通用 quota 注册模块
- ``schema_lifecycle``: Spine S4 schema 生命周期模块
"""

from services.spine import approval_protocol
from services.spine import control_plane_contract
from services.spine import governance_gate
from services.spine import quota_registry
from services.spine import schema_lifecycle
from services.spine import control_plane_contract as SpineContract
from services.spine import approval_protocol as ApprovalProtocol

__all__ = [
    "ApprovalProtocol",
    "SpineContract",
    "approval_protocol",
    "control_plane_contract",
    "governance_gate",
    "quota_registry",
    "schema_lifecycle",
]
