"""三视图同款「星芒猫娘」紫蓝粉金配色体系（支持星空深色 & 柔雾浅色两套同源主题）。"""
from __future__ import annotations

PALETTES = {
    "dark": {
        "bg_window": "#17152B",
        "bg_panel": "#211E3C",
        "bg_card": "#28244A",
        "bg_input": "#1B1833",
        "border": "#3F386E",
        "border_focus": "#A989FF",
        "text_primary": "#F5F2FF",
        "text_secondary": "#B9B0D9",
        "accent_primary": "#7C73F0",     # 发顶星云紫蓝
        "accent_secondary": "#DD86F7",   # 发尾梦境粉紫
        "accent_gold": "#F0B94E",        # 右眼琥珀金 / 星芒金
        "accent_berry": "#DC54A5",       # 左眼莓果粉
        "success": "#63D4A8",
        "warning": "#F0B94E",
        "danger": "#F06E8E",
        "bubble_user": "#3A316B",
        "bubble_pet": "#2B2552",
        "capsule_bg": "rgba(27, 24, 51, 232)",
    },
    "light": {
        "bg_window": "#F7F4FF",
        "bg_panel": "#FFFFFF",
        "bg_card": "#F3EEFF",
        "bg_input": "#FFFFFF",
        "border": "#DDD2F5",
        "border_focus": "#7C73F0",
        "text_primary": "#262244",
        "text_secondary": "#6B638E",
        "accent_primary": "#6F68E8",     # 发顶星云紫蓝
        "accent_secondary": "#D075EC",   # 发尾梦境粉紫
        "accent_gold": "#D89828",        # 琥珀金
        "accent_berry": "#C84B9B",       # 莓果粉
        "success": "#2A9D74",
        "warning": "#D89828",
        "danger": "#C94A6E",
        "bubble_user": "#EAE2FF",
        "bubble_pet": "#FFFFFF",
        "capsule_bg": "rgba(250, 248, 255, 240)",
    },
}


def get_palette(mode: str = "dark") -> dict[str, str]:
    return PALETTES.get(mode, PALETTES["dark"])


def console_qss(mode: str = "dark") -> str:
    p = get_palette(mode)
    return f"""
    QMainWindow, QDialog, QWidget {{
        background-color: {p['bg_window']};
        color: {p['text_primary']};
        font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
        font-size: 13px;
    }}
    QFrame#Sidebar {{
        background-color: {p['bg_panel']};
        border-right: 1px solid {p['border']};
    }}
    QFrame#Card {{
        background-color: {p['bg_card']};
        border: 1px solid {p['border']};
        border-radius: 12px;
    }}
    QPushButton {{
        background-color: {p['bg_card']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 8px;
        padding: 7px 14px;
    }}
    QPushButton:hover {{
        border-color: {p['accent_secondary']};
        background-color: {p['bg_panel']};
    }}
    QPushButton[role="primary"] {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {p['accent_primary']}, stop:1 {p['accent_secondary']});
        color: #FFFFFF;
        border: none;
        font-weight: 600;
    }}
    QPushButton[role="primary"]:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {p['accent_secondary']}, stop:1 {p['accent_berry']});
    }}
    QPushButton[role="danger"] {{
        color: {p['danger']};
        border-color: {p['danger']};
    }}
    QPushButton[nav="true"] {{
        text-align: left;
        padding: 10px 14px;
        border: none;
        border-radius: 10px;
        background: transparent;
        color: {p['text_secondary']};
        font-weight: 500;
    }}
    QPushButton[nav="true"]:hover {{
        background-color: {p['bg_card']};
        color: {p['text_primary']};
    }}
    QPushButton[nav="true"][active="true"] {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {p['accent_primary']}, stop:1 {p['accent_secondary']});
        color: #FFFFFF;
        font-weight: 600;
    }}
    QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
        background-color: {p['bg_input']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 8px;
        padding: 6px 10px;
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border-color: {p['border_focus']};
    }}
    QListWidget, QTableWidget {{
        background-color: {p['bg_panel']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        outline: none;
    }}
    QListWidget::item {{
        padding: 8px 10px;
        border-radius: 6px;
    }}
    QListWidget::item:selected {{
        background-color: {p['accent_primary']};
        color: #FFFFFF;
    }}
    QSlider::groove:horizontal {{
        height: 6px;
        border-radius: 3px;
        background: {p['border']};
    }}
    QSlider::handle:horizontal {{
        width: 16px;
        height: 16px;
        margin: -5px 0;
        border-radius: 8px;
        background: {p['accent_gold']};
    }}
    QSlider::sub-page:horizontal {{
        border-radius: 3px;
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {p['accent_primary']}, stop:1 {p['accent_secondary']});
    }}
    QLabel#Title {{
        font-size: 18px;
        font-weight: 700;
        color: {p['text_primary']};
    }}
    QLabel#SubTitle {{
        font-size: 12px;
        color: {p['text_secondary']};
    }}
    QLabel#GoldBadge {{
        color: {p['accent_gold']};
        font-weight: 700;
    }}
    QScrollBar:vertical {{
        width: 8px;
        background: transparent;
    }}
    QScrollBar::handle:vertical {{
        background: {p['border']};
        border-radius: 4px;
        min-height: 24px;
    }}
    """
