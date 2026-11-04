"""Compatibility command for complete public README and contract generation."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.build_public_docs import main

if __name__=='__main__':main()
