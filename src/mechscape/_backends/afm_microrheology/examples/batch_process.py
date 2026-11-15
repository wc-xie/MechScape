"""
Batch processing example for AFM microrheology analysis.

Processes all .jpk-force-map files in an input directory and writes
one TSV per file into a shared output directory.

Usage (from project root)::

    python tools/mechscape._backends.afm_microrheology/examples/batch_process.py \\
        --input  omics_data/mechanomics/Standard_Samples/mi-1-L2 \\
        --output omics_data/mechanomics/Standard_Samples/mi-1-L2-processed \\
        --tip-radius 6e-6

Or import and call directly::

    from mechscape._backends.afm_microrheology.examples.batch_process import run_batch
    run_batch(input_dir, output_dir, tip_radius=6e-6)
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow running as a script from any working directory
_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from mechscape._backends.afm_microrheology import ForceMapPipeline, PipelineConfig


def run_batch(
    input_dir: str | Path,
    output_dir: str | Path,
    tip_radius: float = 6e-6,
    tip_geometry: str = 'sphere',
    baseline_method: str = 'constant',
    cp_method: str = 'gof',
    poisson_ratio: float = 0.5,
    spring_constant: float | None = None,
    deflection_sensitivity: float | None = None,
    skip_existing: bool = True,
) -> dict:
    """
    Process all .jpk-force-map files in input_dir and write TSV results.

    Parameters
    ----------
    input_dir : str or Path
        Directory containing .jpk-force-map files.
    output_dir : str or Path
        Base output directory; each file gets its own sub-directory
        named  <stem>_processed/<stem>.tsv
    tip_radius : float
        Tip radius in metres (for sphere/flat) or half-angle in radians
        (for cone). Default 6e-6 m (12 µm diameter sphere).
    tip_geometry : str
        'sphere', 'cone', or 'flat'.
    baseline_method : str
        'constant', 'linear', or 'polynomial'.
    cp_method : str
        'threshold', 'rov', 'gof', or 'cnn'.
    poisson_ratio : float
        Sample Poisson ratio (default 0.5 for incompressible).
    spring_constant : float, optional
        Override spring constant [N/m]. None → read from file metadata.
    deflection_sensitivity : float, optional
        Override deflection sensitivity [m/V]. None → read from file metadata.
    skip_existing : bool
        If True, skip files whose TSV output already exists.

    Returns
    -------
    dict
        Summary with keys 'processed', 'skipped', 'failed', 'elapsed_s'.
    """
    input_dir  = Path(input_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(input_dir.glob('*.jpk-force-map'))
    if not files:
        print(f'[!] No .jpk-force-map files found in {input_dir}')
        return {'processed': 0, 'skipped': 0, 'failed': 0, 'elapsed_s': 0.0}

    config = PipelineConfig(
        spring_constant=spring_constant,
        deflection_sensitivity=deflection_sensitivity,
        tip_geometry=tip_geometry,
        tip_param=tip_radius,
        poisson_ratio=poisson_ratio,
        baseline_method=baseline_method,
        cp_method=cp_method,
        save_tsv=True,
    )
    pipeline = ForceMapPipeline(config)

    n_processed = 0
    n_skipped   = 0
    n_failed    = 0
    t0 = time.time()

    for i, fpath in enumerate(files, 1):
        stem       = fpath.stem
        sub_dir    = output_dir / (stem + '_processed')
        tsv_path   = sub_dir / (stem + '.tsv')

        if skip_existing and tsv_path.exists():
            print(f'[{i:3d}/{len(files)}] SKIP  {fpath.name}  (output exists)')
            n_skipped += 1
            continue

        print(f'[{i:3d}/{len(files)}] Processing {fpath.name} ...')
        t1 = time.time()
        try:
            results = pipeline.run(str(fpath), output_dir=str(output_dir))
            elapsed = time.time() - t1
            print(f'          -> {len(results)} curve(s)  in {elapsed:.1f}s')
            n_processed += 1
        except Exception as exc:
            print(f'          [!] FAILED: {exc}')
            n_failed += 1

    total_elapsed = time.time() - t0
    print()
    print('=' * 60)
    print(f'Batch complete: {n_processed} processed, '
          f'{n_skipped} skipped, {n_failed} failed')
    print(f'Total time: {total_elapsed:.1f}s')
    print('=' * 60)

    return {
        'processed': n_processed,
        'skipped':   n_skipped,
        'failed':    n_failed,
        'elapsed_s': total_elapsed,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Batch-process JPK force-map files with AFM microrheology pipeline.'
    )
    parser.add_argument('--input',  '-i', required=True,
                        help='Input directory containing .jpk-force-map files')
    parser.add_argument('--output', '-o', required=True,
                        help='Output directory for processed TSV files')
    parser.add_argument('--tip-radius', type=float, default=6e-6,
                        help='Tip radius [m] (default: 6e-6 = 12 µm diameter sphere)')
    parser.add_argument('--tip-geometry', default='sphere',
                        choices=['sphere', 'cone', 'flat'])
    parser.add_argument('--baseline', default='constant',
                        choices=['constant', 'linear', 'polynomial'],
                        dest='baseline_method')
    parser.add_argument('--cp-method', default='gof',
                        choices=['threshold', 'rov', 'gof', 'cnn'])
    parser.add_argument('--poisson', type=float, default=0.5,
                        dest='poisson_ratio')
    parser.add_argument('--spring-constant', type=float, default=None,
                        help='Override spring constant [N/m]')
    parser.add_argument('--deflection-sensitivity', type=float, default=None,
                        help='Override deflection sensitivity [m/V]')
    parser.add_argument('--no-skip', action='store_false', dest='skip_existing',
                        help='Re-process files even if TSV output already exists')
    return parser.parse_args()


if __name__ == '__main__':
    args = _parse_args()
    run_batch(
        input_dir=args.input,
        output_dir=args.output,
        tip_radius=args.tip_radius,
        tip_geometry=args.tip_geometry,
        baseline_method=args.baseline_method,
        cp_method=args.cp_method,
        poisson_ratio=args.poisson_ratio,
        spring_constant=args.spring_constant,
        deflection_sensitivity=args.deflection_sensitivity,
        skip_existing=args.skip_existing,
    )
