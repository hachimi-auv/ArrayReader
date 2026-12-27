"ZH: Array Reader 主机应用程序核心包。\n\n纯Python传输/协议/会话/记录/固件服务，加上\nPySide6 用户界面。  应用程序从不执行真正的硬件写入。\n\nEN: Array Reader host application core package.\n\nPure-Python transport / protocol / session / recording / firmware services, plus\nPySide6 user interface.  The application never performs real hardware writes."
from .version import APP_NAME, APP_VERSION, APP_BUILD, PROTOCOL_VERSION, ORGANIZATION

__all__ = ["APP_NAME", "APP_VERSION", "APP_BUILD", "PROTOCOL_VERSION", "ORGANIZATION"]
