"""
Configuration and brand constants for the PBIP Documenter.

This module defines:
- Version information
- Typography settings (fonts, content width)
- Feature flags (BEAUTIFY, WIREFRAME_V2)
- Default brand color palette
- Layout thresholds for diagrams and tables
"""

import typing

from docx.shared import RGBColor

from pbip_documenter.version import __version__

# ═══════════════════════════════════════════════════════════════════════════
# Version and Build Info
# ═══════════════════════════════════════════════════════════════════════════
VERSION = __version__

# ═══════════════════════════════════════════════════════════════════════════
# Typography Constants
# ═══════════════════════════════════════════════════════════════════════════
FONT = "Arial"  # Primary document font
FONT_CODE = "Courier New"  # Monospace font for code blocks
CW = 10034  # Content width in DXA (A4, 0.70"/0.60" margins)

# ═══════════════════════════════════════════════════════════════════════════
# Feature Flags
# ═══════════════════════════════════════════════════════════════════════════
BEAUTIFY = True  # Enable enhanced visual styling
WIREFRAME_V2 = True  # Use v2 wireframe rendering engine

# ═══════════════════════════════════════════════════════════════════════════
# Layout Thresholds
# ═══════════════════════════════════════════════════════════════════════════
_COMPACT_ROWS_PER_PAGE = 35  # Max rows before forcing page break
_LINEAGE_MAX_ROWS = 10  # Boxes in one column of a lineage figure
_LINEAGE_MAX_PARTS = 3  # More figures than this of one kind become one table
_LINEAGE_MAX_LISTED = 30  # Names listed in one sentence below it
_SCHEMA_MAX_DIAGRAMS = 12  # Relationship figures per document; what is left out is counted below them
_SCHEMA_MATRIX_COLUMNS = 8  # Filtered tables in the overview matrix
_SCHEMA_MATRIX_ROWS = 30  # Filtering tables in the overview matrix


# ═══════════════════════════════════════════════════════════════════════════
# Default Brand Colour Palette
# ═══════════════════════════════════════════════════════════════════════════
class C:
    """
    Default brand colours for consistent document styling.

    Primary Palette:
        RUBINE:     Brand primary (pink/magenta)
        PACIFIC:    Secondary blue
        EVERGREEN:  Success/positive indicators
        SKY:        Info/callouts

    Accent Palette:
        MARIGOLD:   Warnings/attention
        TEAL:       Tertiary accent

    Neutral Palette:
        CHARCOAL:   Primary text
        DGRAY:      Secondary text
        LGRAY:      Light backgrounds
        SUBTLE:     Very light backgrounds
        ALT:        Alternate row highlighting
        BORDER:     Table borders
        BLIGHT:     Light borders/dividers
        LINE:       Hairlines in tables
        HEAD:       Table header fill
        MUTED:      Section numbers, tags and labels
        WHITE:      Pure white

    Semantic Colors:
        CARD_BG:    Observation card backgrounds
        CALLOUT:    Info callout backgrounds
        WARN_BG:    Warning callout backgrounds
        TAN:        Deprecated/unused
        GREEN:      Success indicators
    """

    # Primary brand colors
    RUBINE = "E20177"
    PACIFIC = "1B4298"
    EVERGREEN = "54B948"
    SKY = "009DDC"

    # Accent colors
    MARIGOLD = "FEDB00"
    TEAL = "3CDBC0"

    # Neutral palette
    CHARCOAL = "171717"
    DGRAY = "4A4A4A"
    LGRAY = "F5F5F5"
    SUBTLE = "F8F9FA"
    ALT = "EDF4FC"
    BORDER = "D0D0D0"
    BLIGHT = "EEEEEE"
    LINE = "D5DBE5"  # hairlines in tables
    HEAD = "EEF2F9"  # table header fill, with dark blue text
    MUTED = "6B7686"  # section numbers, tags and labels
    WHITE = "FFFFFF"

    # Semantic colors
    CARD_BG = "FAFAFA"
    CALLOUT = "F0F8FF"
    WARN_BG = "FFFDE7"
    TAN = "DDD9C3"
    GREEN = "00B294"

    @staticmethod
    def rgb(hex_color: str) -> typing.Any:
        """
        Convert hex color string to RGBColor object.

        Args:
            hex_color: 6-character hex string (e.g., "E20177")

        Returns:
            RGBColor object for python-docx
        """
        return RGBColor(int(hex_color[:2], 16), int(hex_color[2:4], 16), int(hex_color[4:], 16))
