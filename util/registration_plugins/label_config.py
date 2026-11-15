"""
Label Configuration for Niche Labeling Plugin

Provides color palettes and preset labels for different omics types.
"""

from typing import List, Dict, Set


class LabelPresets:
    """Configuration for label presets and color management"""

    # Colorblind-friendly palette (Wong 2011)
    # https://www.nature.com/articles/nmeth.1618
    COLOR_PALETTE = [
        "#E69F00",  # Orange
        "#56B4E9",  # Sky Blue
        "#009E73",  # Bluish Green
        "#F0E442",  # Yellow
        "#0072B2",  # Blue
        "#D55E00",  # Vermillion
        "#CC79A7",  # Reddish Purple
        "#999999",  # Gray
    ]

    # Default gray for unknown labels
    UNKNOWN_COLOR = "#888888"

    # Preset labels by omics type
    MECHANOMICS_PRESETS = [
        "IZ",
        "RZ",
        "BZ",
        "NZ",
        "Implant",
        "Background",
        "Unknown",
    ]

    METABOLOMICS_PRESETS = [
        "High",
        "Medium",
        "Low",
        "Background",
        "Control",
        "Unknown",
    ]

    SPATIAL_TRANSCRIPTOMICS_PRESETS = [
        "Tissue_A",
        "Tissue_B",
        "Tissue_C",
        "Boundary",
        "Background",
        "Unknown",
    ]

    GENERIC_PRESETS = [
        "Region_A",
        "Region_B",
        "Region_C",
        "Region_D",
        "Control",
        "Unknown",
    ]

    @staticmethod
    def get_presets(omics_type: str) -> List[str]:
        """
        Get preset labels for a specific omics type.

        Args:
            omics_type: Type of omics data (e.g., 'Mechanomics', 'SpatialMetabolomics')

        Returns:
            List of preset label strings
        """
        omics_lower = omics_type.lower()

        if 'mechanomics' in omics_lower or 'afm' in omics_lower:
            return LabelPresets.MECHANOMICS_PRESETS.copy()
        elif 'metabolomics' in omics_lower or 'maldi' in omics_lower:
            return LabelPresets.METABOLOMICS_PRESETS.copy()
        elif 'transcriptomics' in omics_lower or 'spatial' in omics_lower:
            return LabelPresets.SPATIAL_TRANSCRIPTOMICS_PRESETS.copy()
        else:
            return LabelPresets.GENERIC_PRESETS.copy()

    @staticmethod
    def get_all_presets(omics_types: List[str]) -> List[str]:
        """
        Get combined preset labels from multiple omics types.

        Args:
            omics_types: List of omics type strings

        Returns:
            Combined list of unique preset labels
        """
        all_presets = set()
        for omics_type in omics_types:
            all_presets.update(LabelPresets.get_presets(omics_type))

        # Sort but keep "Unknown" at the end
        presets_list = sorted(all_presets - {"Unknown"})
        if "Unknown" in all_presets:
            presets_list.append("Unknown")

        return presets_list

    @staticmethod
    def get_next_color(used_colors: Set[str]) -> str:
        """
        Get the next available color from the palette.

        Args:
            used_colors: Set of already-used color hex codes

        Returns:
            Hex color code string
        """
        # Try to find an unused color
        for color in LabelPresets.COLOR_PALETTE:
            if color not in used_colors:
                return color

        # If all colors used, cycle through with slight variations
        # Just reuse the palette colors in order
        idx = len(used_colors) % len(LabelPresets.COLOR_PALETTE)
        return LabelPresets.COLOR_PALETTE[idx]

    @staticmethod
    def get_color_for_label(label: str, existing_colors: Dict[str, str]) -> str:
        """
        Get color for a specific label.

        Args:
            label: Label string
            existing_colors: Dict mapping labels to colors

        Returns:
            Hex color code string
        """
        # Check if label already has a color
        if label in existing_colors:
            return existing_colors[label]

        # Special case for "unknown"
        if label.lower() == "unknown":
            return LabelPresets.UNKNOWN_COLOR

        # Get next available color
        used_colors = set(existing_colors.values())
        return LabelPresets.get_next_color(used_colors)
