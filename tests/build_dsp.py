"""Compatibility entry point for the original diagnostic build command."""
from pathlib import Path
import subprocess
import sys

if __name__=='__main__':
    subprocess.run([sys.executable, Path(__file__).resolve().parents[1]/'build.py', 'dsp'],check=True)
