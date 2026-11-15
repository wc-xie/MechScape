from .base import BaseRheologicalModel, FitResult
from .sls import SLSModel, SLSStressRelaxModel
from .maxwell import MaxwellModel
from .kelvin_voigt import KelvinVoigtModel
from .power_law import PowerLawModel

MODEL_REGISTRY = {
    'sls':          SLSModel,
    'sls_relax':    SLSStressRelaxModel,
    'maxwell':      MaxwellModel,
    'kelvin_voigt': KelvinVoigtModel,
    'kv':           KelvinVoigtModel,  # alias
    'power_law':    PowerLawModel,
}

__all__ = [
    'BaseRheologicalModel', 'FitResult',
    'SLSModel', 'SLSStressRelaxModel',
    'MaxwellModel',
    'KelvinVoigtModel',
    'PowerLawModel',
    'MODEL_REGISTRY',
]
