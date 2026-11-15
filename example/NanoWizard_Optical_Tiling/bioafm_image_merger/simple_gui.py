"""
Simple GUI for BioAFM Image Merger

A minimal interface for merging tiling images from BioAFM data.
"""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
import threading
from typing import Optional

from .merger import TissueImageMerger


class SimpleBioAFMGUI:
    """Minimal GUI for the BioAFM Image Merger."""
    
    def __init__(self, root):
        """Initialize the GUI."""
        self.root = root
        self.root.title("BioAFM Image Merger - Simple")
        self.root.geometry("500x400")
        
        self.merger: Optional[TissueImageMerger] = None
        self.merged_image = None
        
        self.setup_ui()
    
    def setup_ui(self):
        """Setup the user interface."""
        # Main container
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Configure grid weights
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        
        # Title
        title_label = ttk.Label(main_frame, text="BioAFM Image Merger", 
                               font=("Arial", 14, "bold"))
        title_label.grid(row=0, column=0, columnspan=2, pady=(0, 20))
        
        # Folder selection
        ttk.Label(main_frame, text="Tiling Folder:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.folder_var = tk.StringVar(value="No folder selected")
        folder_entry = ttk.Entry(main_frame, textvariable=self.folder_var, state="readonly")
        folder_entry.grid(row=1, column=1, sticky=(tk.W, tk.E), padx=(10, 0), pady=5)
        
        browse_btn = ttk.Button(main_frame, text="Browse", command=self.select_folder)
        browse_btn.grid(row=1, column=2, padx=(10, 0), pady=5)
        
        # Resolution setting
        ttk.Label(main_frame, text="Resolution (µm/pixel):").grid(row=2, column=0, sticky=tk.W, pady=5)
        self.resolution_var = tk.DoubleVar(value=1.0)
        resolution_spin = ttk.Spinbox(main_frame, from_=0.1, to=10.0, 
                                      textvariable=self.resolution_var, width=10)
        resolution_spin.grid(row=2, column=1, sticky=tk.W, padx=(10, 0), pady=5)
        
        # Options
        options_frame = ttk.LabelFrame(main_frame, text="Options", padding="10")
        options_frame.grid(row=3, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=20)
        
        self.rotation_var = tk.BooleanVar(value=True)
        rotation_check = ttk.Checkbutton(options_frame, text="Apply Rotation Correction",
                                        variable=self.rotation_var)
        rotation_check.grid(row=0, column=0, sticky=tk.W)
        
        self.gpu_var = tk.BooleanVar(value=True)
        gpu_check = ttk.Checkbutton(options_frame, text="Use GPU Acceleration",
                                   variable=self.gpu_var)
        gpu_check.grid(row=1, column=0, sticky=tk.W)
        
        # Action buttons
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=4, column=0, columnspan=3, pady=20)
        
        merge_btn = ttk.Button(button_frame, text="Merge Images", 
                              command=self.merge_images, width=15)
        merge_btn.pack(side=tk.LEFT, padx=5)
        
        save_btn = ttk.Button(button_frame, text="Save Result", 
                             command=self.save_image, width=15)
        save_btn.pack(side=tk.LEFT, padx=5)
        
        # Status
        self.status_var = tk.StringVar(value="Ready - Select a folder to begin")
        status_label = ttk.Label(main_frame, textvariable=self.status_var, 
                                foreground="blue")
        status_label.grid(row=5, column=0, columnspan=3, pady=10)
        
        # Progress bar
        self.progress = ttk.Progressbar(main_frame, mode='indeterminate')
        self.progress.grid(row=6, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=5)
    
    def select_folder(self):
        """Select a tiling folder."""
        folder = filedialog.askdirectory(title="Select Tiling Folder")
        if folder:
            self.folder_var.set(folder)
            self.status_var.set(f"Selected: {Path(folder).name}")
    
    def merge_images(self):
        """Start image merging process."""
        folder = self.folder_var.get()
        if folder == "No folder selected" or not Path(folder).exists():
            messagebox.showerror("Error", "Please select a valid tiling folder")
            return
        
        # Start progress animation
        self.progress.start(10)
        self.status_var.set("Merging images...")
        
        # Disable merge button
        for widget in self.root.winfo_children():
            if isinstance(widget, ttk.Frame):
                for child in widget.winfo_children():
                    if isinstance(child, ttk.Button) and child.cget('text') == 'Merge Images':
                        child.config(state='disabled')
        
        # Run merge in separate thread
        thread = threading.Thread(target=self._merge_thread)
        thread.start()
    
    def _merge_thread(self):
        """Merge images in separate thread."""
        try:
            folder = self.folder_var.get()
            
            # Create merger
            self.merger = TissueImageMerger(folder, use_gpu=self.gpu_var.get())
            
            # Update status
            self.root.after(0, lambda: self.status_var.set("Loading calibration files..."))
            
            self.merger.load_all_calibrations()
            
            if not self.merger.calibrations:
                self._finish_merge("Error: No calibration files found", False)
                return
            
            # Update status
            self.root.after(0, lambda: self.status_var.set(f"Found {len(self.merger.calibrations)} images, merging..."))
            
            # Merge images
            self.merged_image = self.merger.merge_images(
                output_resolution=self.resolution_var.get(),
                overlap_handling='average',
                apply_rotation=self.rotation_var.get()
            )
            
            if self.merged_image is not None:
                h, w = self.merged_image.shape[:2]
                self._finish_merge(f"Success! Merged image: {w}x{h} pixels", True)
            else:
                self._finish_merge("Error: Merge failed", False)
                
        except Exception as e:
            self._finish_merge(f"Error: {str(e)}", False)
    
    def _finish_merge(self, message: str, success: bool):
        """Finish merge operation on main thread."""
        def update_ui():
            self.progress.stop()
            self.status_var.set(message)
            
            # Re-enable merge button
            for widget in self.root.winfo_children():
                if isinstance(widget, ttk.Frame):
                    for child in widget.winfo_children():
                        if isinstance(child, ttk.Button) and child.cget('text') == 'Merge Images':
                            child.config(state='normal')
            
            if not success:
                messagebox.showerror("Merge Error", message)
            else:
                messagebox.showinfo("Success", message)
        
        self.root.after(0, update_ui)
    
    def save_image(self):
        """Save the merged image."""
        if self.merged_image is None:
            messagebox.showwarning("Warning", "No merged image to save. Please merge first.")
            return
        
        file_path = filedialog.asksaveasfilename(
            defaultextension=".tif",
            filetypes=[
                ("TIFF files", "*.tif"),
                ("PNG files", "*.png"), 
                ("JPEG files", "*.jpg"),
                ("All files", "*.*")
            ]
        )
        
        if file_path:
            try:
                # Import PIL here to avoid startup issues
                from PIL import Image
                import numpy as np
                
                # Convert to proper format for saving
                if self.merged_image.dtype != np.uint8:
                    save_image = np.clip(self.merged_image, 0, 255).astype(np.uint8)
                else:
                    save_image = self.merged_image
                
                Image.fromarray(save_image).save(file_path)
                self.status_var.set(f"Saved: {Path(file_path).name}")
                messagebox.showinfo("Success", f"Image saved successfully!")
                
            except Exception as e:
                messagebox.showerror("Save Error", f"Failed to save image:\n{str(e)}")


def run_simple_gui():
    """Run the simple GUI application."""
    root = tk.Tk()
    app = SimpleBioAFMGUI(root)
    root.mainloop()


if __name__ == "__main__":
    run_simple_gui()