"""The Puente logo, shared by the dashboard and the public pages so they all look the same (v1.6)."""

_LINK_PATH = ("M3.9 12c0-1.71 1.39-3.1 3.1-3.1h4V7H7c-2.76 0-5 2.24-5 5s2.24 5 5 5h4v-1.9H7c-1.71 0-3.1-1.39-3.1-3.1z"
              "M8 13h8v-2H8v2zm9-6h-4v1.9h4c1.71 0 3.1 1.39 3.1 3.1s-1.39 3.1-3.1 3.1h-4V17h4c2.76 0 5-2.24 5-5s-2.24-5-5-5z")


def logo_svg(fill: str = "#FFFFFF", size: int = 24) -> str:
    """Material "link" icon used as the Puente mark (white on the teal tile by default)."""
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="{fill}" aria-hidden="true">'
            f'<path d="{_LINK_PATH}"/></svg>')
