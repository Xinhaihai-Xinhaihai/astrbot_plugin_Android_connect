import secrets

from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools

from .bridge.agent import AgentBackend
from .bridge.config_panel import ConfigPanel
from .bridge.desktop import Desktop
from .bridge.discovery import Discovery
from .bridge.panel import PluginPanel
from .bridge.remote_input import RemoteInput
from .bridge.service import BridgeService
from .bridge.video import DesktopVideo


class AndroidConnectPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.bridge = None
        self.discovery = None

    async def initialize(self):
        directory = StarTools.get_data_dir("astrbot_plugin_Android_connect")
        if not self.config.get("api_token"):
            self.config["api_token"] = secrets.token_urlsafe(32)
            self.config.save_config()
        if len(self.config["api_token"]) < 32:
            raise ValueError("手机连接密钥必须至少包含 32 个字符")
        (directory / "token.txt").write_text(self.config["api_token"], encoding="utf-8")
        backend = AgentBackend(self.context, self.config, Desktop())
        service = BridgeService(self.config, directory, backend, backend.manual_desktop)
        service.panel = PluginPanel(self.context)
        service.config_panel = ConfigPanel(self.context, directory, service.panel.lock)
        service.remote_input = RemoteInput(backend.desktop, service.is_control_enabled)
        service.video = DesktopVideo(service.remote_input)
        await service.start()
        self.bridge = service
        if self.config.get("enable_lan_discovery", True) and self.config.get(
            "listen_host", "127.0.0.1"
        ) in ("0.0.0.0", "::"):
            self.discovery = Discovery()
            try:
                await self.discovery.start(int(self.config.get("listen_port", 8765)))
            except Exception:
                self.logger.exception("局域网发现未启动；仍可手动填写地址连接")
        self.logger.info("Android Connect 已启动；连接密钥在插件配置或 %s", directory / "token.txt")
        # Item 1: 公网 IPv4 明文 HTTP 警告 - 只有确认安全风险后才允许生成配对码
        # 注意：这段必须放在局域网发现之后，未确认时只跳过配对，不影响发现服务
        if self.config.get("enable_pairing", False):
            if not self.config.get("pairing_warning_acked", False):
                self.logger.warning(
                    "⚠️ 公网 IPv4 明文 HTTP 安全警告：启用配对将暴露 Bearer 密钥、聊天内容、截图等全明文传输。"
                    "若在公网环境下使用，请确保已配置路由器端口转发并信任网络环境。"
                    "请在管理员私聊发送 ‘/android_pair 确认公网HTTP风险’ 后方可开启配对。"
                )
                # 未确认则重置配对开关，不自动生成配对码
                self.config["enable_pairing"] = False
                self.config.save_config()
                self.logger.info("Android Connect 已启动；配对功能因未确认安全警告而暂停。")
                return
            code = service.begin_pairing()
            self.logger.info("Android Connect 配对码：%s（2 分钟内一次有效）", code)
            self.config["enable_pairing"] = False
            self.config.save_config()

    async def terminate(self):
        if self.discovery:
            await self.discovery.close()
            self.discovery = None
        if self.bridge:
            await self.bridge.close()
            self.bridge = None

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("android_pair")
    async def pair_phone(self, event: AstrMessageEvent, args: str = ""):
        if not event.is_private_chat():
            yield event.plain_result("请在管理员私聊中使用此命令，配对码不发送到群聊。")
            return
        if not self.bridge:
            yield event.plain_result("手机连接服务尚未启动。")
            return
        # Item 1: 公网 IPv4 明文 HTTP 风险确认入口
        if args.strip() == "确认公网HTTP风险":
            self.config["pairing_warning_acked"] = True
            self.config.save_config()
            yield event.plain_result(
                "已确认公网 IPv4 明文 HTTP 风险。之后可再次发送 /android_pair 生成配对码。"
            )
            return
        if not self.config.get("pairing_warning_acked", False):
            yield event.plain_result(
                "公网 IPv4 明文 HTTP 会把密钥、聊天、截图明文传输。"
                "仅在确认路由器端口转发并信任网络后，发送 /android_pair 确认公网HTTP风险 再重试。"
            )
            return
        code = self.bridge.begin_pairing()
        yield event.plain_result(f"手机配对码：{code}。2 分钟内一次有效，请在 APK 中输入。")
