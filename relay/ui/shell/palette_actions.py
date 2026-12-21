"""命令面板的动作注册，把快捷键之外的能力收敛到一处。"""

from .palette import Command, CommandPalette


class PaletteActions:
    def open_palette(self):
        CommandPalette(self.palette_commands(), self).exec()

    def palette_commands(self) -> list[Command]:
        return [
            Command("新建会话", self.new_session, "新建 会话 聊天 new session", "plus"),
            Command("自由协作", lambda: self.switch_mode(True), "项目 team", "message-circle"),
            Command("方案工作流", lambda: self.switch_mode(False), "流程 workflow", "workflow"),
            Command(
                "任务指派",
                self.delegate,
                "团队 派工 cli assign",
                "git-branch",
                enabled=lambda: self.free_mode,
            ),
            Command(
                "CLI 状态板",
                lambda: self.show_board(True),
                "团队 运行 cli",
                "layout-dashboard",
                enabled=lambda: bool(self.run and self.run.team),
            ),
            Command("打开会话…", self.focus_search, "会话 搜索 切换 session search", "search"),
            Command("聚焦输入框", self._focus_input, "输入 提问 打字 input", "message-square"),
            Command(
                "查找当前对话",
                self.find_messages,
                "查找 搜索 对话 find search",
                "search",
            ),
            Command(
                "回到最新消息", self.thread.jump_latest, "最新 底部 latest", "chevron-down"
            ),
            Command(
                "灵感收集箱", self.open_inspiration, "收藏 灵感 书签 bookmarks", "sparkles"
            ),
            Command(
                "工作流看板",
                lambda: self.show_board(True),
                "看板 工作流 节点 board",
                "workflow",
                enabled=lambda: bool(self.run and self.run.job.flow),
            ),
            Command(
                "对话视图", lambda: self.show_board(False), "对话 聊天 chat", "message-circle"
            ),
            Command(
                "结果对照与报告",
                self.compare_results,
                "结果 对照 报告 对比 compare",
                "copy",
                enabled=self.results_action.isEnabled,
            ),
            Command(
                "下一项待处理",
                self.next_attention,
                "待处理 下一项 关注 attention",
                "skip-forward",
                enabled=self.next_action.isEnabled,
            ),
            Command("本机 Agent", self.open_models, "模型 服务 配置 models", "cpu"),
            Command("设置", self.open_settings, "偏好 设置 settings", "settings"),
            Command("使用说明", self.show_help, "帮助 说明 使用 help", "help"),
            Command("退出 Relay", self.close, "退出 关闭 quit exit", "x"),
        ]
