import importlib.util
import json
from pathlib import Path


REPORT_PATH = Path(__file__).parents[1] / "docs/experiments/mvp0/summarize_results.py"
SPEC = importlib.util.spec_from_file_location("mvp0_summarize_results", REPORT_PATH)
report_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report_module)


def _write(tmp_path, name, **data):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_report_distinguishes_success_missing_calls_and_other_errors(tmp_path):
    verified = _write(
        tmp_path, "verified.json", source="scripted_fixture", model="fake-v1",
        status="VERIFIED", success=True, terminal_no_tool_call_failure=False,
        model_requests=3, duration_s=1.2,
    )
    missing_calls = _write(
        tmp_path, "no_calls.json", source="scripted_fixture", model="fake-v1",
        status="MODEL_ERROR", success=False, terminal_no_tool_call_failure=True,
        model_requests=2, duration_s=0.9,
    )
    other_error = _write(
        tmp_path, "endpoint_error.json", source="scripted_fixture", model="fake-v1",
        status="MODEL_ERROR", success=False, terminal_no_tool_call_failure=False,
        model_requests=0, duration_s=0.1, error="Model endpoint returned HTTP 500",
    )

    output = report_module.summarize([verified, missing_calls, other_error])

    assert "| scripted_fixture | `fake-v1` | yes | False | 3 | 1.2 |" in output
    assert "| scripted_fixture | `fake-v1` | no | True | 2 | 0.9 |" in output
    assert "| scripted_fixture | `fake-v1` | no | False | 0 | 0.1 |" in output


def test_report_preserves_historical_records_and_unknown_failure_status(tmp_path):
    historical = Path(__file__).parents[1] / "docs/experiments/mvp0/results/qwen3-4b-instruct.json"
    legacy = _write(
        tmp_path, "legacy.json", source="live_ollama_existing", model="old-tag",
        status="MODEL_ERROR", model_requests=0, duration_s=0.2,
    )

    output = report_module.summarize([historical, legacy])

    assert "| live_ollama_existing | `qwen3:4b-instruct` | yes | False | 3 | 9.125 |" in output
    assert "| live_ollama_existing | `old-tag` | no | unknown | 0 | 0.2 |" in output
