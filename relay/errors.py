"""Typed application failures. Plain CLI diagnostics are opaque and stay verbatim."""

from enum import Enum


class Fault(Enum):
    """Names identify failures. Values preserve existing headless and stored messages."""

    QUOTA = "{} 可用额度已耗尽，请等待额度恢复或换模型重试"
    UNKNOWN_AGENT = (
        "找不到 Agent「{}」，请在模型列表重新选择 CLI。旧 API 模型可通过 OpenCode 接入"
    )
    MISSING_CLI = "找不到 {}"
    BIND_PROJECT = "执行前请先绑定项目"
    INVALID_PROJECT = "项目目录不可用，请重新选择工作区"
    TIMEOUT = "{} 响应超时，已停止此步"
    BAD_RESPONSE = "{} 的输出格式异常，请检查 CLI 版本"
    EMPTY_RESPONSE = "模型没有返回有效文本"
    LONG_RESPONSE = "单次返回超过 12 万字符，请缩小任务范围"
    GEMINI_FAILED = "Gemini CLI 返回错误，请检查登录和权限"
    UNSUPPORTED_CLI = "不支持的 CLI Agent"
    EXIT_CODE = "{} 退出码 {}，请检查登录、权限和 CLI 版本"
    TOO_MANY_FILES = "最多选择 32 个附件"
    BIND_WORKSPACE = "请先绑定工作区"
    MISSING_FILE = "附件不存在 · {}"
    WORKSPACE_CHANGED = "工作区已改变，请撤回并检查附件后再发送"
    WORKSPACE_UNAVAILABLE = "工作区文件夹不存在或不可访问"
    NODE_LIMIT = "节点不能超过 {} 个，请精简流程"
    NO_SOURCE = "没有可复用的会话"
    SESSION_MISSING = "找不到这个会话，可能已被删除"
    NOT_EDITABLE = "自由协作或已删除的会话不能作为普通工作流编辑"
    PLAN_LOCKED = "这个会话已经开始运行，计划不能直接改；可以跟总控说"
    NODES_STARTED = "已经有节点开始运行，计划不能再直接改"
    ALREADY_STARTED = "这个会话已经开始运行"
    INVALID_WORKFLOW = "自由协作或已删除的会话不能启动方案工作流"
    NO_PLAN = "先生成或选择一个计划，再开始运行"
    NO_WORKSPACE = "先绑定工作区，再开始运行"
    NO_PLANNER = "这个会话没有配置总控，不能生成计划"
    STALE_REPLY = "会话已被修改或删除，未用较早的回复覆盖它"
    NO_LEAD = "这个会话没有配置总控，不能对话"
    RUNNING = "任务正在运行"
    RUN_LIMIT = "已有 3 个运行中的任务，请等待其中一个结束"
    PROJECT_BUSY = "这个项目已有运行中的任务，请等待它结束或先停止"
    REPLY_PENDING = "上一条总控回复尚未结束"
    RUN_MISSING = "找不到这次运行，可能已被删除"
    LEGACY_CHAT = "旧版任务不支持对话，请新建任务"
    NO_CHAT = "这次运行没有配置总控，不能对话；请在新建任务时选择总控模型"
    WAKE_LIMIT = "总控唤醒已达 {} 次上限，请新建任务继续"
    TEXT_LENGTH = "请输入 1 到 8000 个字符"
    CANNOT_SEND = "当前状态不能发送消息"
    CANNOT_RETRY = "只能为失败或已停止的工作流更换模型"


class RelayError(Exception):
    """Only pass safe diagnostics here. Never include credentials or raw requests."""

    def __init__(self, problem: Fault | str, *values: object):
        self.fault = problem if isinstance(problem, Fault) else None
        self.values = values
        super().__init__(problem.value.format(*values) if self.fault else problem)
