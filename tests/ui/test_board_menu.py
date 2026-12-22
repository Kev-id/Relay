"""节点卡片右键菜单。"""

from PySide6.QtWidgets import QApplication

from relay.core.blueprint import presets
from relay.core.state import Job, Run
from relay.ui.board.view import Board, NodeCard


def test_node_card_menu_actions(app):
    flow = presets("codex", "claude")[0]
    node = flow.nodes[0]
    card = NodeCard(node, 1)
    menu = card._build_menu()
    labels = [action.text() for action in menu.actions()]
    assert labels == ["View details", "Copy node instructions", "Copy model"]
    menu.actions()[1].trigger()
    assert QApplication.clipboard().text() == node.instruction
    menu.actions()[2].trigger()
    assert QApplication.clipboard().text()  # 模型名或提供方
    seen = []
    card.detail_requested.connect(seen.append)
    menu.actions()[0].trigger()
    assert seen == [node.id]
    card.deleteLater()


def test_board_forwards_detail_request(app, tmp_path):
    board = Board()
    flow = presets("codex", "claude")[0]
    run = Run(job=Job(template="pipeline", question="问题", flow=flow, project=str(tmp_path)))
    board.set_run(run)
    seen = []
    board.node_detail_requested.connect(seen.append)
    card = board.cards[flow.nodes[0].id]
    card.detail_requested.emit(flow.nodes[0].id)
    assert seen == [flow.nodes[0].id]
