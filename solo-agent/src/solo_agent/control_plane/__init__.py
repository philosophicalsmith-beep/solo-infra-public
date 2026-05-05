"""交互式控制平面的最小入口导出。"""

from solo_agent.control_plane.server import CONTROL_PLANE_SERVER_NAME, create_control_plane_server

__all__ = ["CONTROL_PLANE_SERVER_NAME", "create_control_plane_server"]