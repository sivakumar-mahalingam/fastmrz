"""Read the Machine Readable Zone (MRZ) of passports, ID cards and visas."""
from .fastmrz import FastMRZ, InputData, InputType, MRZDetails, MRZReading
from .generator import generate_mrz

__version__ = "3.1.1"
__all__ = ["FastMRZ", "InputData", "InputType", "MRZDetails", "MRZReading", "generate_mrz"]
