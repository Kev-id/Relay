"""运行偏好设置对话框。"""

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ... import config
from ...core.state import MAX_WAKES, SUPERVISION_LABELS
from ...providers import Backend, unavailable
from .. import theme


class SettingsDialog(QDialog):
    """运行偏好。只影响之后新建的任务，不改变已保存的运行。"""

    def __init__(self, state: dict, backends: dict[str, Backend], parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(500, 420)
        title = QLabel("运行偏好")
        title.setObjectName("Title")
        self.reduce_motion = QCheckBox("减少动效，停止首页自动轮播")
        self.reduce_motion.setChecked(bool(state.get("reduce_motion")))
        self.checkpoint = QCheckBox("每次运行前创建 Git 检查点")
        self.checkpoint.setChecked(bool(state.get("checkpoint")))
        hint = QLabel(
            "仅在项目是已有提交的 Git 仓库时生效，只覆盖已跟踪文件，"
            "不会提交、移动 HEAD 或改动暂存区。\n"
            "检查点不包含未跟踪的新文件。敏感或超限文件可能无法撤销。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")
        self.controller = QComboBox()
        self.controller.setToolTip("总控负责生成流程、监督节点和响应你的插话")
        for key, backend in backends.items():
            if key != "offline" and not unavailable(backend):
                self.controller.addItem(f"{backend.label} · {key}", key)
        index = self.controller.findData(str(state.get("controller", "")))
        if index < 0 and state.get("controller"):
            self.controller.addItem(f"{state['controller']} · 当前不可用", state["controller"])
            index = self.controller.count() - 1
        if index >= 0:
            self.controller.setCurrentIndex(index)
        controller_row = QHBoxLayout()
        controller_row.setSpacing(8)
        controller_row.addWidget(QLabel("默认总控"))
        controller_row.addWidget(self.controller, 1)
        self.supervision = QComboBox()
        for key, label in SUPERVISION_LABELS.items():
            self.supervision.addItem(label, key)
        self.supervision.setCurrentIndex(
            max(0, self.supervision.findData(state.get("supervision", "milestone")))
        )
        self.limit = QSpinBox()
        self.limit.setRange(1, MAX_WAKES)
        self.limit.setSuffix(" 次")
        limit = state.get("wake_limit")
        self.limit.setValue(limit if isinstance(limit, int) else MAX_WAKES)
        controls = QFormLayout()
        controls.addRow("唤醒总控", self.supervision)
        controls.addRow("每次任务最多唤醒", self.limit)
        appearance = QLabel("外观")
        appearance.setObjectName("SectionTitle")
        self.font_scale = QComboBox()
        self.font_scale.setToolTip("全局放大或缩小界面与正文字号")
        for label, value in (("紧凑", 0.9), ("标准", 1.0), ("舒适", 1.1)):
            self.font_scale.addItem(label, value)
        self.line_height = QComboBox()
        self.line_height.setToolTip("模型回复正文的行间距")
        for label, value in (("紧凑", 125), ("标准", 145), ("宽松", 165)):
            self.line_height.addItem(label, value)
        prefs = config.load_prefs()
        scale = float(prefs.get("font_scale", 1.0))
        index = self.font_scale.findData(scale)
        self.font_scale.setCurrentIndex(index if index >= 0 else 1)
        index = self.line_height.findData(int(prefs.get("line_height", 145)))
        self.line_height.setCurrentIndex(index if index >= 0 else 1)
        appearance_form = QFormLayout()
        appearance_form.addRow("界面字号", self.font_scale)
        appearance_form.addRow("正文行距", self.line_height)
        explanation = QLabel(
            "新会话生效。「关键时刻」会先执行就绪步骤，等到需要处理、全部结束或你发消息时再汇报。上限只统计运行中的总控调用，节点调用另计。"
        )
        explanation.setObjectName("Muted")
        explanation.setWordWrap(True)
        data = QLabel(f"数据目录：{config.data_dir()}")
        data.setWordWrap(True)
        data.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        cancel = QPushButton("取消")
        theme.set_icon(cancel, "x", theme.MUTED, 15)
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("Primary")
        theme.set_icon(save, "save", "#ffffff", 15)
        save.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(save)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 14)
        box.setSpacing(10)
        box.addWidget(title)
        box.addLayout(controller_row)
        box.addLayout(controls)
        box.addWidget(explanation)
        box.addSpacing(6)
        box.addWidget(appearance)
        box.addLayout(appearance_form)
        box.addSpacing(8)
        box.addWidget(self.reduce_motion)
        box.addWidget(self.checkpoint)
        box.addWidget(hint)
        box.addStretch(1)
        box.addWidget(data)
        box.addLayout(foot)

    def values(self) -> dict:
        return {
            "reduce_motion": self.reduce_motion.isChecked(),
            "checkpoint": self.checkpoint.isChecked(),
            "controller": self.controller.currentData() or "",
            "supervision": self.supervision.currentData(),
            "wake_limit": self.limit.value(),
        }

    def prefs(self) -> dict:
        return {
            "font_scale": self.font_scale.currentData(),
            "line_height": self.line_height.currentData(),
        }
