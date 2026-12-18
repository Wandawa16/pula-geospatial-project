"""Run the whole pipeline:  python run_pipeline.py

Options
  --skip-geo    Parts A and B only (no boundary files needed)
  --no-fetch    don't try to download missing input files
"""
import argparse
import sys

from src import pipeline

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Pula crop-yield pipeline")
    p.add_argument("--skip-geo", action="store_true")
    p.add_argument("--no-fetch", action="store_true")
    a = p.parse_args()
    sys.exit(pipeline.run(with_geo=not a.skip_geo, fetch=not a.no_fetch))
