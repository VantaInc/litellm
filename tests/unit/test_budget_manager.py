from pathlib import Path
from typing import Final

import pytest

from litellm.budget_manager import BudgetManager


def test_budget_manager_hosted_requires_explicit_api_base() -> None:
    with pytest.raises(ValueError, match="api_base is required when client_type='hosted'"):
        BudgetManager(project_name="test-project", client_type="hosted")


def test_budget_manager_local_has_no_litellm_default_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    manager: Final = BudgetManager(project_name="test-project", client_type="local")
    assert manager.api_base == ""
