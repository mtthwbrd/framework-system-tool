"""Navigation pages, in sidebar order."""

from .advanced import AdvancedPage, SettingsPage
from .base import Page
from .console import ConsolePage
from .controls import ControlsPage
from .firmware import FirmwarePage, PortsPage
from .history import HistoryPage
from .host import CpuMemoryPage, GraphicsPage, NetworkPage, StoragePage, SystemPage
from .overview import OverviewPage
from .power import PowerPage
from .profiles import ProfilesPage
from .report import ReportPage
from .thermal import ThermalPage

# Order here is the order shown in the sidebar. None inserts a separator.
PAGE_ORDER = [
    OverviewPage,
    HistoryPage,
    ProfilesPage,
    None,
    SystemPage,
    CpuMemoryPage,
    StoragePage,
    NetworkPage,
    GraphicsPage,
    None,
    PowerPage,
    ThermalPage,
    FirmwarePage,
    PortsPage,
    ControlsPage,
    ConsolePage,
    None,
    ReportPage,
    AdvancedPage,
    SettingsPage,
]

__all__ = [
    "PAGE_ORDER",
    "AdvancedPage",
    "ConsolePage",
    "ControlsPage",
    "CpuMemoryPage",
    "FirmwarePage",
    "GraphicsPage",
    "HistoryPage",
    "NetworkPage",
    "OverviewPage",
    "Page",
    "PortsPage",
    "PowerPage",
    "ProfilesPage",
    "ReportPage",
    "SettingsPage",
    "StoragePage",
    "SystemPage",
    "ThermalPage",
]
