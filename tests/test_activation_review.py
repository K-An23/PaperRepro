import numpy as np
import pytest

from studies.activation_patching.report import Review, finite, headsets


def test_direction_and_position():
    effects = np.zeros(144)
    effects[10], effects[119] = -1, 1
    assert headsets(effects) == [{"-0.10", "9.11"}]
    grid = np.zeros((32, 41))
    grid[5, 15], grid[30, -1], grid[3, 8] = 1, 1, 1
    assert headsets(grid.flatten(), 15) == [{"0.5"}, {"3.6"}]


def test_reject_invalid_evidence(tmp_path):
    with pytest.raises(ValueError):
        finite([np.nan], (1,))
    with pytest.raises(ValueError):
        finite([0], (2,))
    with pytest.raises(ValueError):
        Review(tmp_path, {"items": [{"title": "wrong paper"}]})
