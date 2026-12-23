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
    The document's colours: one calm family of navy, teal and blue. Rose is kept for what needs the owner.

    Primary Palette:
        PACIFIC:    Navy: headings, filled boxes, charts
        RUBINE:     Rose: text the owner still has to fill in, risks
        EVERGREEN:  Success/positive indicators
        SKY:        Info/callouts, sources, tables

    Accent Palette:
        MARIGOLD:   Warnings/attention (too light for text)
        TEAL:       Dimensions, slicers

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
    RUBINE = "B83A5B"
    PACIFIC = "1F3B5C"
    EVERGREEN = "3B7F5C"
    SKY = "2B6F9F"

    # Accent colors
    MARIGOLD = "DDA13C"
    TEAL = "187A73"

    # Neutral palette
    CHARCOAL = "171717"
    DGRAY = "4A4A4A"
    LGRAY = "F5F5F5"
    SUBTLE = "F8F9FA"
    ALT = "F0F4F8"
    BORDER = "D0D0D0"
    BLIGHT = "EEEEEE"
    LINE = "DAE0E7"  # hairlines in tables
    HEAD = "EEF2F6"  # table header fill, with navy text
    MUTED = "6B7686"  # section numbers, tags and labels
    WHITE = "FFFFFF"

    # Semantic colors
    CARD_BG = "FAFAFA"
    CALLOUT = "EFF5F9"
    WARN_BG = "FCF4E4"
    TAN = "DDD9C3"
    GREEN = "00B294"

    @staticmethod
    def rgb(hex_color: str) -> typing.Any:
        """
        Convert hex color string to RGBColor object.

        Args:
            hex_color: 6-character hex string (e.g., "1F3B5C")

        Returns:
            RGBColor object for python-docx
        """
        return RGBColor(int(hex_color[:2], 16), int(hex_color[2:4], 16), int(hex_color[4:], 16))
