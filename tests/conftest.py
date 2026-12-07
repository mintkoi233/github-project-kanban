import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

# 讓測試找得到 kanban 套件與 tests.fake_gh：把專案最上層的資料夾放進 sys.path。
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def block_real_gh(monkeypatch):
    """測試絕不呼叫真的 gh：誰想用 subprocess.run 執行 gh 就直接紅。

    要測 GhCli 的測試自己換掉 subprocess.run（見 test_gh.py 的 run_with）；其他指令照常執行。
    """
    real_run = subprocess.run

    def run(args, *rest, **kwargs):
        command = args[0] if isinstance(args, (list, tuple)) and args else args
        if command == "gh":
            raise AssertionError("測試不可以呼叫真的 gh：請用 FakeGh，或自己換掉 subprocess.run")
        return real_run(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch):
    """測試絕不連網：誰呼叫 urllib.request.urlopen 就直接紅。

    要測 HTTP 的測試自己用 monkeypatch 換掉 urllib.request.urlopen；
    被測的程式也要用 urllib.request.urlopen(...) 這個寫法呼叫，換掉才換得到。
    """

    def blocked(*args, **kwargs):
        raise AssertionError("測試不可以連網：請用假的物件換掉它")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)
