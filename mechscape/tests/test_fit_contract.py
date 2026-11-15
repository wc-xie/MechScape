import pytest
from pydantic import ValidationError

from mechscape.server.contracts import FitRequest


def test_fit_calibration_must_be_positive_when_supplied():
    with pytest.raises(ValidationError):
        FitRequest(site_id="001", spring_constant=0)
    with pytest.raises(ValidationError):
        FitRequest(site_id="001", deflection_sensitivity=-1)

    request = FitRequest(
        site_id="001", spring_constant=0.063, deflection_sensitivity=18.4e-9
    )
    assert request.spring_constant == 0.063
