"""
Microrheology Data Reader and Parser

A simple IO module for reading and organizing AFM microrheology data.
Provides flexible column recognition and clean API for accessing data by groups.

Author: Analysis Toolkit
Date: 2026-01-27
"""

import pandas as pd
import numpy as np
import re
from typing import List, Optional, Tuple


# ============================================================================
# COLUMN GROUP DEFINITIONS
# ============================================================================

# Standard column patterns for microrheology data
# Format: (pattern, optional_unit_filter)
STANDARD_GROUPS = {
    'Metadata': [
        'Filename', 'Position Index', 'X Position', 'Y Position'
    ],
    'Baseline Subtraction': [
        'Baseline Offset'
    ],
    'Contact Point': [
        'Contact Point Offset'
    ],
    'Elasticity': [
        "Young's Modulus", 'Contact Point', 'Baseline', 'ResidualRMS'
    ],
    'Creep': [
        ('Baseline Value', '[N]'), ('Decay Time', '[s]'), ('Amplitude', '[N]'),
        ('Start Time', '[s]'), ('Residual RMS', '[N]')
    ],
    'Stress Relax': [
        ('Baseline Value', '[m]'), ('Decay Time', '[s]'), ('Amplitude', '[m]'),
        ('Start Time', '[s]'), ('Residual RMS', '[m]')
    ],
    'Adhesion': [
        'Adhesion', 'Minimum Value', 'Minimum Position'
    ]
}

# Frequency-dependent properties (will be auto-detected)
FREQUENCY_PROPERTIES = [
    'Oscillation Frequency',
    'Force Amplitude',
    'Force Phase',
    'Indentation Amplitude',
    'Indentation Phase',
    'Indentation Mean',
    'Phase Offset',
    'Phase Delta',
    'Youngs Modulus',
    "Storage Modulus E'",
    "Loss Modulus E''",
    "Shear Storage G'",
    "Shear Loss G''",
    'Loss Tan',
    'Drag Correction'
]


# ============================================================================
# FLEXIBLE COLUMN MATCHING
# ============================================================================

def normalize_column_name(col_name: str) -> str:
    """
    Normalize column name for flexible matching.

    Handles: case, whitespace, quotes, brackets
    """
    normalized = col_name.lower()
    normalized = re.sub(r'\s+', ' ', normalized).strip()
    normalized = normalized.replace('"', "'").replace('(', '[').replace(')', ']')
    return normalized


def find_column(df: pd.DataFrame, pattern: str, suffix: str = '', unit_filter: str = None) -> Optional[str]:
    """
    Find column in dataframe using flexible matching.

    Args:
        df: DataFrame to search
        pattern: Column name pattern (e.g., "Storage Modulus E'")
        suffix: Optional suffix (e.g., '.1', '.2')
        unit_filter: Optional unit to filter by (e.g., '[N]', '[m]')

    Returns:
        Actual column name if found, None otherwise
    """
    # Try exact match first
    if pattern + suffix in df.columns:
        if unit_filter is None or unit_filter.lower() in (pattern + suffix).lower():
            return pattern + suffix

    # Try normalized matching
    norm_pattern = normalize_column_name(pattern) + suffix.lower()
    for col in df.columns:
        # Check if column matches pattern
        matches_pattern = (normalize_column_name(col) == norm_pattern or
                          (normalize_column_name(pattern) in normalize_column_name(col) and
                           suffix.lower() in col.lower()))

        # If pattern matches, check unit filter if provided
        if matches_pattern:
            if unit_filter is None:
                return col
            elif unit_filter.lower() in col.lower():
                return col

    return None


def find_all_suffixed(df: pd.DataFrame, base_pattern: str, max_count: int = 20) -> List[str]:
    """
    Find all columns matching a base pattern with numeric suffixes.

    Args:
        df: DataFrame to search
        base_pattern: Base column name (e.g., "Youngs Modulus")
        max_count: Maximum number of variations to search

    Returns:
        List of actual column names in order
    """
    matches = []

    # Try base pattern without suffix
    base = find_column(df, base_pattern)
    if base:
        matches.append(base)

    # Try with .1, .2, .3, etc.
    for i in range(1, max_count):
        col = find_column(df, base_pattern, f'.{i}')
        if col:
            matches.append(col)
        else:
            break

    return matches





# ============================================================================
# MAIN DATA READER CLASS
# ============================================================================

class MicrorheologyData:
    """
    Reader and parser for microrheology data with flexible column recognition.

    Usage:
        data = MicrorheologyData('file.tsv')

        # Access data by group
        metadata = data.get_group('Metadata')
        storage = data.get_property('Storage Modulus E\'', freq_index=0)

        # Get frequencies
        frequencies = data.frequencies

        # Get all storage moduli across frequencies
        all_storage = data.get_property_all_frequencies('Storage Modulus E\'')
    """

    def __init__(self, filename: str, sep: str = '\t', verbose: bool = False):
        """
        Load and parse microrheology data.

        Args:
            filename: Path to data file
            sep: Column separator (default: tab)
            verbose: Print parsing details
        """
        self.filename = filename
        self.df = pd.read_csv(filename, sep=sep)
        self.verbose = verbose

        # Parse column structure
        self._parse_columns()

        if verbose:
            self._print_summary()

    def _parse_columns(self):
        """Parse and organize columns into groups."""
        self.groups = {}

        # Map standard groups
        for group_name, patterns in STANDARD_GROUPS.items():
            matched = []
            for pattern in patterns:
                # Handle both simple strings and (pattern, unit) tuples
                if isinstance(pattern, tuple):
                    pattern_str, unit_filter = pattern
                    col = find_column(self.df, pattern_str, unit_filter=unit_filter)
                else:
                    col = find_column(self.df, pattern)
                if col:
                    matched.append(col)
            self.groups[group_name] = matched

        # Auto-detect frequency groups
        freq_cols = find_all_suffixed(self.df, 'Oscillation Frequency')
        self.n_frequencies = len(freq_cols)

        # Extract frequency values
        self.frequencies = []
        for col in freq_cols:
            val = self.df[col].dropna().unique()
            if len(val) > 0:
                self.frequencies.append(float(val[0]))

        # Create groups for each frequency
        self.freq_groups = []
        for i in range(self.n_frequencies):
            suffix = '' if i == 0 else f'.{i}'
            group = {}
            for prop in FREQUENCY_PROPERTIES:
                col = find_column(self.df, prop, suffix)
                if col:
                    group[prop] = col
            self.freq_groups.append(group)

    def _print_summary(self):
        """Print parsing summary."""
        print(f"\n{'='*70}")
        print(f"MICRORHEOLOGY DATA LOADED")
        print(f"{'='*70}")
        print(f"File: {self.filename}")
        print(f"Shape: {self.df.shape[0]} rows × {self.df.shape[1]} columns")
        print(f"Frequencies detected: {self.n_frequencies}")
        if self.frequencies:
            print(f"Frequency values (Hz): {self.frequencies}")

        print(f"\nColumn Groups:")
        for group_name, cols in self.groups.items():
            if cols:
                print(f"  {group_name}: {len(cols)} columns")

        print(f"\nFrequency-dependent properties: {len(self.freq_groups[0]) if self.freq_groups else 0} per frequency")
        print(f"{'='*70}\n")

    # ========================================================================
    # DATA ACCESS API
    # ========================================================================

    def get_group(self, group_name: str) -> pd.DataFrame:
        """
        Get all data for a specific group.

        Args:
            group_name: Name of group (e.g., 'Metadata', 'Adhesion')

        Returns:
            DataFrame with columns from that group
        """
        if group_name not in self.groups:
            raise ValueError(f"Group '{group_name}' not found. Available: {list(self.groups.keys())}")

        cols = self.groups[group_name]
        return self.df[cols]

    def get_property(self, property_name: str, freq_index: int = 0) -> pd.Series:
        """
        Get a specific property at a specific frequency.

        Args:
            property_name: Property name (e.g., "Storage Modulus E'", "Loss Tan")
            freq_index: Frequency index (0 = first frequency)

        Returns:
            Series with property values
        """
        if freq_index >= self.n_frequencies:
            raise ValueError(f"Frequency index {freq_index} out of range (0-{self.n_frequencies-1})")

        if property_name not in self.freq_groups[freq_index]:
            raise ValueError(f"Property '{property_name}' not found at frequency {freq_index}")

        col_name = self.freq_groups[freq_index][property_name]
        return self.df[col_name]

    def get_property_all_frequencies(self, property_name: str) -> pd.DataFrame:
        """
        Get a property across all frequencies.

        Args:
            property_name: Property name

        Returns:
            DataFrame with one column per frequency
        """
        data = {}
        for i in range(self.n_frequencies):
            if property_name in self.freq_groups[i]:
                col_name = self.freq_groups[i][property_name]
                freq = self.frequencies[i] if i < len(self.frequencies) else f"Freq_{i}"
                data[f"{freq} Hz"] = self.df[col_name]

        return pd.DataFrame(data)

    def get_frequency_data(self, freq_index: int) -> pd.DataFrame:
        """
        Get all properties for a specific frequency.

        Args:
            freq_index: Frequency index (0 = first frequency)

        Returns:
            DataFrame with all properties at that frequency
        """
        if freq_index >= self.n_frequencies:
            raise ValueError(f"Frequency index {freq_index} out of range")

        cols = list(self.freq_groups[freq_index].values())
        return self.df[cols]

    def get_value(self, property_name: str, freq_index: int = 0, row_index: int = 0):
        """
        Get a single value.

        Args:
            property_name: Property name
            freq_index: Frequency index
            row_index: Row index (measurement number)

        Returns:
            Single value
        """
        series = self.get_property(property_name, freq_index)
        return series.iloc[row_index]

    # ========================================================================
    # CONVENIENCE PROPERTIES
    # ========================================================================

    @property
    def n_measurements(self) -> int:
        """Number of measurements in dataset."""
        return len(self.df)

    @property
    def positions(self) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        """Get (x, y) positions if available."""
        try:
            x = self.get_group('Metadata')['X Position'].values
            y = self.get_group('Metadata')['Y Position'].values
            return x, y
        except:
            return None

    @property
    def available_properties(self) -> List[str]:
        """List of available frequency-dependent properties."""
        if not self.freq_groups:
            return []
        return list(self.freq_groups[0].keys())

    @property
    def available_groups(self) -> List[str]:
        """List of available data groups."""
        return [name for name, cols in self.groups.items() if cols]

    # ========================================================================
    # SUMMARY METHODS
    # ========================================================================

    def summarize_property(self, property_name: str) -> pd.DataFrame:
        """
        Get statistical summary of a property across all frequencies.

        Args:
            property_name: Property to summarize

        Returns:
            DataFrame with statistics for each frequency
        """
        summary = []
        for i in range(self.n_frequencies):
            try:
                values = self.get_property(property_name, i).dropna()
                freq = self.frequencies[i] if i < len(self.frequencies) else f"Freq_{i}"

                stats = {
                    'Frequency (Hz)': freq,
                    'Mean': values.mean(),
                    'Std': values.std() if len(values) > 1 else np.nan,
                    'Median': values.median(),
                    'Min': values.min(),
                    'Max': values.max(),
                    'Count': len(values)
                }
                summary.append(stats)
            except:
                pass

        return pd.DataFrame(summary)

    def info(self):
        """Print detailed information about the dataset."""
        print(f"\n{'='*70}")
        print(f"DATASET INFORMATION")
        print(f"{'='*70}")
        print(f"File: {self.filename}")
        print(f"Measurements: {self.n_measurements}")
        print(f"Total columns: {len(self.df.columns)}")

        print(f"\nFrequencies ({self.n_frequencies}):")
        for i, freq in enumerate(self.frequencies):
            print(f"  {i}: {freq} Hz")

        print(f"\nAvailable Groups:")
        for group in self.available_groups:
            cols = self.groups[group]
            print(f"  {group}: {len(cols)} columns")

        print(f"\nFrequency-Dependent Properties ({len(self.available_properties)}):")
        for prop in self.available_properties:
            print(f"  - {prop}")

        if self.positions:
            x, y = self.positions
            print(f"\nSpatial Info:")
            print(f"  X range: {x.min():.2e} to {x.max():.2e}")
            print(f"  Y range: {y.min():.2e} to {y.max():.2e}")
            print(f"  Unique positions: {len(np.unique(list(zip(x, y))))}")

        print(f"{'='*70}\n")


# ============================================================================
# CONVENIENCE FUNCTIONS
# ============================================================================

def load(filename: str, sep: str = '\t', verbose: bool = True) -> MicrorheologyData:
    """
    Load microrheology data file.

    Args:
        filename: Path to data file
        sep: Column separator
        verbose: Print loading info

    Returns:
        MicrorheologyData object
    """
    return MicrorheologyData(filename, sep=sep, verbose=verbose)


def quick_summary(filename: str, sep: str = '\t'):
    """
    Quick summary of a data file without creating object.

    Args:
        filename: Path to data file
        sep: Column separator
    """
    data = MicrorheologyData(filename, sep=sep, verbose=False)
    data.info()
    return data


# ============================================================================
# EXAMPLE USAGE
# ============================================================================

if __name__ == "__main__":
    # Example usage
    print("Microrheology Data Reader")
    print("="*70)
    print("\nExample usage:")
    print("""
    # Load data
    from microrheology_utils import load

    data = load('your_file.tsv')

    # Access data
    storage = data.get_property("Storage Modulus E'", freq_index=0)
    loss_tan = data.get_property("Loss Tan", freq_index=1)

    # Get all frequencies for a property
    all_storage = data.get_property_all_frequencies("Storage Modulus E'")

    # Get metadata
    metadata = data.get_group('Metadata')

    # Get summary statistics
    summary = data.summarize_property("Loss Tan")

    # Print info
    data.info()

    # Access frequencies
    print(data.frequencies)
    print(data.n_frequencies)
    print(data.available_properties)
    """)
