"""Palettes and ttk styling.

Three themes. The two Framework ones use the brand orange as the action
colour. The third uses Matt Bird brand tokens: teal as the identity colour,
clay reserved for one thing at a time.
"""

from __future__ import annotations

import platform
from dataclasses import dataclass
from tkinter import ttk

from .hidpi import px


@dataclass(frozen=True)
class Palette:
    label: str
    bg: str          # window and sidebar background
    surface: str     # card and panel background
    surface_alt: str # zebra striping, table headers
    text: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_text: str
    border: str
    ok: str
    warn: str
    danger: str
    sidebar_bg: str
    sidebar_text: str
    sidebar_active: str
    font: str
    mono: str


_FONT = "Segoe UI" if platform.system() == "Windows" else "DejaVu Sans"
_MONO = "Cascadia Mono" if platform.system() == "Windows" else "DejaVu Sans Mono"

THEMES: dict[str, Palette] = {
    "framework-light": Palette(
        label="Framework Light",
        bg="#F2F2F2",
        surface="#FFFFFF",
        surface_alt="#F7F7F7",
        text="#1A1A1A",
        text_muted="#6B6B6B",
        accent="#FF7900",
        accent_hover="#E06C00",
        accent_text="#FFFFFF",
        border="#DCDCDC",
        ok="#1B7F4B",
        warn="#B26A00",
        danger="#B3261E",
        sidebar_bg="#1F1F1F",
        sidebar_text="#D6D6D6",
        sidebar_active="#2E2E2E",
        font=_FONT,
        mono=_MONO,
    ),
    "framework-dark": Palette(
        label="Framework Dark",
        bg="#161616",
        surface="#1F1F1F",
        surface_alt="#262626",
        text="#EDEDED",
        text_muted="#9A9A9A",
        accent="#FF7900",
        accent_hover="#FF9433",
        accent_text="#1A1A1A",
        border="#333333",
        ok="#4CC38A",
        warn="#E2A03F",
        danger="#F2555A",
        sidebar_bg="#0F0F0F",
        sidebar_text="#C9C9C9",
        sidebar_active="#242424",
        font=_FONT,
        mono=_MONO,
    ),
    "bird": Palette(
        label="Bird",
        bg="#FBFAF7",
        surface="#FFFFFF",
        surface_alt="#E8F1F1",
        text="#1C1C1E",
        text_muted="#5B5F66",
        accent="#156C72",
        accent_hover="#0E5A60",
        accent_text="#FFFFFF",
        border="#E4E2DD",
        ok="#156C72",
        warn="#BD6B3C",
        danger="#9E3B23",
        sidebar_bg="#11302F",
        sidebar_text="#D3DEDD",
        sidebar_active="#1B4544",
        font=_FONT,
        mono=_MONO,
    ),
}

DEFAULT_THEME = "framework-light"


def get(name: str) -> Palette:
    return THEMES.get(name, THEMES[DEFAULT_THEME])


def apply(style: ttk.Style, p: Palette) -> None:
    """Configure every ttk style the app uses.

    clam is the only built-in theme that honours background colour on all
    widgets, which is why it is the base for both light and dark.
    """
    style.theme_use("clam")

    body = (p.font, 10)
    body_bold = (p.font, 10, "bold")
    heading = (p.font, 15, "bold")
    small = (p.font, 9)

    style.configure(".", background=p.surface, foreground=p.text, font=body, borderwidth=0)

    style.configure("TFrame", background=p.surface)
    style.configure("Window.TFrame", background=p.bg)
    style.configure("Card.TFrame", background=p.surface, relief="flat")
    style.configure("Header.TFrame", background=p.surface)

    style.configure("TLabel", background=p.surface, foreground=p.text, font=body)
    style.configure("Window.TLabel", background=p.bg, foreground=p.text, font=body)
    style.configure("Heading.TLabel", background=p.surface, foreground=p.text, font=heading)
    style.configure("WindowHeading.TLabel", background=p.bg, foreground=p.text, font=heading)
    style.configure("CardTitle.TLabel", background=p.surface, foreground=p.text, font=(p.font, 11, "bold"))
    style.configure("Muted.TLabel", background=p.surface, foreground=p.text_muted, font=small)
    style.configure("WindowMuted.TLabel", background=p.bg, foreground=p.text_muted, font=small)
    style.configure("Key.TLabel", background=p.surface, foreground=p.text_muted, font=body)
    style.configure("Value.TLabel", background=p.surface, foreground=p.text, font=body_bold)
    style.configure("Mono.TLabel", background=p.surface, foreground=p.text, font=(p.mono, 9))
    style.configure("Big.TLabel", background=p.surface, foreground=p.text, font=(p.font, 26, "bold"))
    style.configure("Ok.TLabel", background=p.surface, foreground=p.ok, font=body_bold)
    style.configure("Warn.TLabel", background=p.surface, foreground=p.warn, font=body_bold)
    style.configure("Danger.TLabel", background=p.surface, foreground=p.danger, font=body_bold)
    style.configure("Accent.TLabel", background=p.surface, foreground=p.accent, font=body_bold)

    style.configure(
        "TButton",
        background=p.surface_alt,
        foreground=p.text,
        font=body,
        padding=(px(12), px(7)),
        borderwidth=1,
        relief="flat",
        bordercolor=p.border,
        focuscolor=p.accent,
    )
    style.map(
        "TButton",
        background=[("pressed", p.border), ("active", p.border), ("disabled", p.surface)],
        foreground=[("disabled", p.text_muted)],
    )

    style.configure(
        "Accent.TButton",
        background=p.accent,
        foreground=p.accent_text,
        font=body_bold,
        padding=(px(14), px(7)),
        borderwidth=0,
    )
    style.map(
        "Accent.TButton",
        background=[("pressed", p.accent_hover), ("active", p.accent_hover), ("disabled", p.border)],
        foreground=[("disabled", p.text_muted)],
    )

    style.configure(
        "Danger.TButton",
        background=p.surface_alt,
        foreground=p.danger,
        font=body_bold,
        padding=(px(12), px(7)),
        bordercolor=p.danger,
        borderwidth=1,
    )

    style.configure(
        "TEntry",
        fieldbackground=p.surface,
        foreground=p.text,
        bordercolor=p.border,
        lightcolor=p.border,
        darkcolor=p.border,
        insertcolor=p.text,
        padding=px(6),
    )
    style.configure(
        "TCombobox",
        fieldbackground=p.surface,
        background=p.surface_alt,
        foreground=p.text,
        arrowcolor=p.text,
        bordercolor=p.border,
        padding=px(5),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", p.surface)],
        foreground=[("readonly", p.text)],
    )

    style.configure("TCheckbutton", background=p.surface, foreground=p.text, font=body)
    style.map("TCheckbutton", background=[("active", p.surface)])

    style.configure(
        "TScale",
        background=p.surface,
        troughcolor=p.surface_alt,
        bordercolor=p.border,
        lightcolor=p.accent,
        darkcolor=p.accent,
    )

    style.configure(
        "Treeview",
        background=p.surface,
        fieldbackground=p.surface,
        foreground=p.text,
        rowheight=px(26),
        font=body,
        borderwidth=0,
    )
    style.configure(
        "Treeview.Heading",
        background=p.surface_alt,
        foreground=p.text_muted,
        font=(p.font, 9, "bold"),
        relief="flat",
        padding=px(6),
    )
    style.map(
        "Treeview",
        background=[("selected", p.accent)],
        foreground=[("selected", p.accent_text)],
    )
    style.map("Treeview.Heading", background=[("active", p.border)])

    style.configure(
        "TProgressbar",
        background=p.accent,
        troughcolor=p.surface_alt,
        bordercolor=p.surface_alt,
        lightcolor=p.accent,
        darkcolor=p.accent,
        thickness=px(8),
    )
    style.configure("Warn.Horizontal.TProgressbar", background=p.warn, troughcolor=p.surface_alt, thickness=px(8))
    style.configure("Danger.Horizontal.TProgressbar", background=p.danger, troughcolor=p.surface_alt, thickness=px(8))
    style.configure("Accent.Horizontal.TProgressbar", background=p.accent, troughcolor=p.surface_alt, thickness=px(8))

    style.configure("TSeparator", background=p.border)
    style.configure("TNotebook", background=p.bg, borderwidth=0)
    style.configure("TNotebook.Tab", background=p.bg, foreground=p.text_muted, padding=(px(14), px(7)))
    style.map(
        "TNotebook.Tab",
        background=[("selected", p.surface)],
        foreground=[("selected", p.text)],
    )
    style.configure("TLabelframe", background=p.surface, bordercolor=p.border, foreground=p.text_muted)
    style.configure("TLabelframe.Label", background=p.surface, foreground=p.text_muted, font=(p.font, 9, "bold"))
