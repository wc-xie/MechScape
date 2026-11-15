"""
Example: Integration with AFM Data Processing Scripts

This example demonstrates how other scripts can use the mechscape._backends.bioafm_image_merger
module to overlay AFM mechanical data on tissue images.
"""

import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
from PIL import Image
import json

from mechscape._backends.bioafm_image_merger import (
    TissueImageMerger,
    ImageDownsampler,
    load_metadata
)


class AFMImageIntegrator:
    """
    Helper class to integrate AFM data with tissue images.
    
    This class can be imported and used in other AFM processing scripts
    to automatically map AFM measurements onto tissue images.
    """
    
    def __init__(self, downsample_image_path: str, metadata_path: str):
        """
        Initialize the integrator.
        
        Args:
            downsample_image_path: Path to downsampled tissue image (e.g., 10x)
            metadata_path: Path to JSON metadata file
        """
        self.image = np.array(Image.open(downsample_image_path))
        self.metadata = load_metadata(metadata_path)
        
        # Extract key parameters for quick access
        self.mm_per_pixel = self.metadata['mm_per_pixel']
        self.bounds = self.metadata['canvas_bounds_mm']
        self.image_size = self.metadata['image_size_pixels']
        
        print(f"Loaded tissue image: {self.image.shape}")
        print(f"Resolution: {self.mm_per_pixel:.4f} mm/pixel")
        print(f"Physical bounds: X=[{self.bounds['min_x']:.2f}, {self.bounds['max_x']:.2f}] mm, "
              f"Y=[{self.bounds['min_y']:.2f}, {self.bounds['max_y']:.2f}] mm")
    
    def physical_to_pixel(self, x_mm: float, y_mm: float) -> tuple:
        """
        Convert physical coordinates (mm) to pixel coordinates.
        
        Args:
            x_mm: X coordinate in millimeters
            y_mm: Y coordinate in millimeters
            
        Returns:
            Tuple of (pixel_x, pixel_y)
        """
        pixel_x = int((x_mm - self.bounds['min_x']) / self.mm_per_pixel)
        pixel_y = int((y_mm - self.bounds['min_y']) / self.mm_per_pixel)
        return pixel_x, pixel_y
    
    def pixel_to_physical(self, pixel_x: int, pixel_y: int) -> tuple:
        """
        Convert pixel coordinates to physical coordinates (mm).
        
        Args:
            pixel_x: X coordinate in pixels
            pixel_y: Y coordinate in pixels
            
        Returns:
            Tuple of (x_mm, y_mm)
        """
        x_mm = self.bounds['min_x'] + pixel_x * self.mm_per_pixel
        y_mm = self.bounds['min_y'] + pixel_y * self.mm_per_pixel
        return x_mm, y_mm
    
    def is_within_bounds(self, x_mm: float, y_mm: float) -> bool:
        """
        Check if physical coordinates are within image bounds.
        
        Args:
            x_mm: X coordinate in millimeters
            y_mm: Y coordinate in millimeters
            
        Returns:
            True if within bounds, False otherwise
        """
        return (self.bounds['min_x'] <= x_mm <= self.bounds['max_x'] and
                self.bounds['min_y'] <= y_mm <= self.bounds['max_y'])
    
    def overlay_measurements(self, 
                           positions_mm: np.ndarray,
                           values: np.ndarray,
                           title: str = "AFM Measurements",
                           value_label: str = "Value",
                           cmap: str = 'viridis',
                           figsize: tuple = (15, 12),
                           marker_size: int = 100,
                           show_colorbar: bool = True,
                           save_path: str = None) -> plt.Figure:
        """
        Create an overlay visualization of AFM measurements on tissue image.
        
        Args:
            positions_mm: Nx2 array of (x, y) positions in millimeters
            values: N-length array of measurement values
            title: Plot title
            value_label: Label for the colorbar
            cmap: Matplotlib colormap name
            figsize: Figure size
            marker_size: Size of measurement markers
            show_colorbar: Whether to show colorbar
            save_path: Optional path to save figure
            
        Returns:
            Matplotlib figure object
        """
        # Convert positions to pixels
        pixel_positions = np.array([
            self.physical_to_pixel(pos[0], pos[1]) 
            for pos in positions_mm
        ])
        
        # Create figure
        fig, ax = plt.subplots(figsize=figsize)
        ax.imshow(self.image)
        
        # Plot measurements
        scatter = ax.scatter(
            pixel_positions[:, 0],
            pixel_positions[:, 1],
            c=values,
            s=marker_size,
            cmap=cmap,
            edgecolors='white',
            linewidths=2,
            alpha=0.8,
            zorder=10
        )
        
        if show_colorbar:
            cbar = plt.colorbar(scatter, ax=ax, label=value_label, fraction=0.046, pad=0.04)
        
        ax.set_title(title)
        ax.axis('off')
        plt.tight_layout()
        
        if save_path:
            plt.savefig(save_path, dpi=300, bbox_inches='tight')
            print(f"Figure saved to: {save_path}")
        
        return fig
    
    def create_heatmap_overlay(self,
                              positions_mm: np.ndarray,
                              values: np.ndarray,
                              grid_resolution: int = 200,
                              alpha: float = 0.6,
                              cmap: str = 'jet',
                              interpolation: str = 'cubic',
                              title: str = "AFM Heatmap",
                              value_label: str = "Value",
                              save_path: str = None) -> plt.Figure:
        """
        Create an interpolated heatmap overlay on tissue image.
        
        Args:
            positions_mm: Nx2 array of (x, y) positions in millimeters
            values: N-length array of measurement values
            grid_resolution: Resolution of interpolation grid
            alpha: Transparency of heatmap overlay
            cmap: Matplotlib colormap name
            interpolation: Interpolation method ('cubic', 'linear', 'nearest')
            title: Plot title
            value_label: Label for the colorbar
            save_path: Optional path to save figure
            
        Returns:
            Matplotlib figure object
        """
        from scipy.interpolate import griddata
        
        # Convert to pixel coordinates
        pixel_positions = np.array([
            self.physical_to_pixel(pos[0], pos[1]) 
            for pos in positions_mm
        ])
        
        # Create grid for interpolation
        grid_x = np.linspace(0, self.image.shape[1], grid_resolution)
        grid_y = np.linspace(0, self.image.shape[0], grid_resolution)
        grid_x, grid_y = np.meshgrid(grid_x, grid_y)
        
        # Interpolate values onto grid
        grid_values = griddata(
            pixel_positions,
            values,
            (grid_x, grid_y),
            method=interpolation,
            fill_value=np.nan
        )
        
        # Create figure
        fig, ax = plt.subplots(figsize=(15, 12))
        ax.imshow(self.image)
        
        # Overlay heatmap
        heatmap = ax.imshow(
            grid_values,
            cmap=cmap,
            alpha=alpha,
            extent=[0, self.image.shape[1], self.image.shape[0], 0],
            interpolation='bilinear'
        )
        
        # Add measurement points
        ax.scatter(
            pixel_positions[:, 0],
            pixel_positions[:, 1],
            c='white',
            s=20,
            marker='o',
            edgecolors='black',
            linewidths=1,
            alpha=0.8,
            zorder=10
        )
        
        cbar = plt.colorbar(heatmap, ax=ax, label=value_label, fraction=0.046, pad=0.04)
        ax.set_title(title)
        ax.axis('off')
        plt.tight_layout()
        
        if save_path:
            plt.savefig(save_path, dpi=300, bbox_inches='tight')
            print(f"Figure saved to: {save_path}")
        
        return fig


def example_simulated_afm_data():
    """
    Example with simulated AFM data.
    
    This demonstrates how to use the module in a typical AFM analysis workflow.
    """
    # Use specific sample directory
    base_path = Path(r"c:\OneDrive\Research\Spatial Mechanical Mapping")
    sample_dir = base_path / "d-kj-d3-3"
    
    print(f"Using sample directory: {sample_dir}")
    
    # Search for existing downsampled images in this directory first
    print("Searching for existing downsampled images...")
    existing_images = list(sample_dir.glob("*_downsample_10x.jpg"))
    
    if existing_images:
        # Use existing downsampled image
        image_path = existing_images[0]
        metadata_path = image_path.with_suffix('.json')
        print(f"Using existing downsampled image: {image_path.name}")
    else:
        # Find a tiling folder and process it
        print("No existing downsampled images found. Searching for tiling folders...")
        
        tiling_folders = list(sample_dir.glob("tiling-*"))
        
        if not tiling_folders:
            print(f"\nERROR: No tiling folders found in {sample_dir}")
            print("Please ensure you have a folder with optical calibration data.")
            return None
        
        tiling_folder = tiling_folders[0]
        print(f"\nFound tiling folder: {tiling_folder.name}")
        print("Processing tiling data (this may take a few minutes)...")
        
        from mechscape._backends.bioafm_image_merger import process_tiling_folder
        
        try:
            merger = process_tiling_folder(
                str(tiling_folder),
                visualize=False,
                generate_downsample=True,
                downsample_factor=10
            )
        except Exception as e:
            print(f"\nERROR during processing: {e}")
            import traceback
            traceback.print_exc()
            return None
        
        # Find the newly created files
        created_images = list(sample_dir.glob("*_merged_downsample_10x.jpg"))
        
        if not created_images:
            print("\nERROR: Failed to create downsampled image.")
            print(f"Expected files in: {sample_dir}")
            # List what files are actually there
            all_files = list(sample_dir.glob("*_merged*"))
            if all_files:
                print(f"Found these merged files instead:")
                for f in all_files[:5]:
                    print(f"  {f.name}")
            return None
        
        # Use the most recently created file
        image_path = max(created_images, key=lambda p: p.stat().st_mtime)
        metadata_path = image_path.with_suffix('.json')
        
        print(f"\nCreated files:")
        print(f"  Image: {image_path.name}")
        print(f"  Metadata: {metadata_path.name}")
    
    # Verify files exist before creating integrator
    if not image_path.exists():
        print(f"\nERROR: Image file not found: {image_path}")
        return None
    
    if not metadata_path.exists():
        print(f"\nERROR: Metadata file not found: {metadata_path}")
        return None
    
    print(f"\nCreating integrator...")
    # Create integrator
    integrator = AFMImageIntegrator(str(image_path), str(metadata_path))
    
    # Simulate some AFM measurements
    # In real usage, you would load these from your AFM data files
    np.random.seed(42)
    n_measurements = 50
    
    # Generate positions within the image bounds
    x_range = [integrator.bounds['min_x'], integrator.bounds['max_x']]
    y_range = [integrator.bounds['min_y'], integrator.bounds['max_y']]
    
    positions_mm = np.column_stack([
        np.random.uniform(x_range[0], x_range[1], n_measurements),
        np.random.uniform(y_range[0], y_range[1], n_measurements)
    ])
    
    # Simulate Young's modulus measurements (kPa)
    # Create spatially correlated data for more realistic visualization
    youngs_modulus = (
        5.0 +  # baseline
        3.0 * np.sin(positions_mm[:, 0] * 2) +  # spatial variation
        2.0 * np.cos(positions_mm[:, 1] * 3) +  # more variation
        np.random.normal(0, 0.5, n_measurements)  # noise
    )
    youngs_modulus = np.clip(youngs_modulus, 1, 10)  # Realistic range
    
    # Example 1: Scatter overlay
    print("\nCreating scatter overlay...")
    fig1 = integrator.overlay_measurements(
        positions_mm,
        youngs_modulus,
        title="AFM Young's Modulus Measurements on Tissue",
        value_label="Young's Modulus (kPa)",
        cmap='plasma',
        marker_size=150
    )
    plt.show()
    
    # Example 2: Heatmap overlay
    print("\nCreating heatmap overlay...")
    fig2 = integrator.create_heatmap_overlay(
        positions_mm,
        youngs_modulus,
        grid_resolution=200,
        alpha=0.5,
        cmap='RdYlBu_r',
        title="AFM Young's Modulus Heatmap",
        value_label="Young's Modulus (kPa)"
    )
    plt.show()
    
    return integrator


def example_with_real_afm_data_format():
    """
    Example showing how to adapt this for real AFM data.
    
    This is a template that you would modify to load your actual AFM data.
    """
    
    # This is a template - modify for your actual data format
    def load_afm_data(afm_data_folder):
        """
        Load AFM data from your specific format.
        
        Returns:
            positions_mm: Nx2 array of (x, y) positions in mm
            youngs_modulus: N-length array of Young's modulus values
            other_properties: dict with other mechanical properties
        """
        # TODO: Implement your AFM data loading here
        # Example structure:
        
        # Option 1: If you have CSV/TSV files
        # import pandas as pd
        # df = pd.read_csv(afm_data_folder / "measurements.csv")
        # positions_mm = df[['x_mm', 'y_mm']].values
        # youngs_modulus = df['youngs_modulus'].values
        
        # Option 2: If you have JPK force curve data
        # Use your existing force_curve_extractor.py
        
        # Option 3: If you have processed data
        # import pickle
        # with open(afm_data_folder / "processed_data.pkl", 'rb') as f:
        #     data = pickle.load(f)
        # positions_mm = data['positions']
        # youngs_modulus = data['youngs_modulus']
        
        # For demonstration, return None
        return None, None, None
    
    print("This is a template function.")
    print("Modify the load_afm_data() function to load your actual AFM data.")
    print("Then integrate it with the tissue image using AFMImageIntegrator.")


def main():
    """Run the example"""
    print("="*60)
    print("AFM-Image Integration Example")
    print("="*60)
    
    integrator = example_simulated_afm_data()
    
    if integrator is None:
        print("\n" + "="*60)
        print("ERROR: Failed to create integrator")
        print("="*60)
        print("Please check the error messages above.")
        return
    
    print("\n" + "="*60)
    print("Integration Statistics")
    print("="*60)
    print(f"Image size: {integrator.image.shape}")
    print(f"Physical coverage: "
          f"{integrator.bounds['max_x'] - integrator.bounds['min_x']:.2f} x "
          f"{integrator.bounds['max_y'] - integrator.bounds['min_y']:.2f} mm")
    print(f"Resolution: {integrator.mm_per_pixel:.4f} mm/pixel")


if __name__ == "__main__":
    main()
