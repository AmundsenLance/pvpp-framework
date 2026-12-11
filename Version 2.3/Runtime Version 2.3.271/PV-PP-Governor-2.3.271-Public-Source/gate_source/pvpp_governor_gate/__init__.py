"""Governor 2.3.259 deny-only foundation. No runtime or provider imports."""
from .config import load_config
from .gate import Gate

__all__ = ['Gate', 'load_config']
