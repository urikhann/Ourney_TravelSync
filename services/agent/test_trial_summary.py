import pytest
from summarize_trials import summarize


def test_dry_runs_are_not_comparison_evidence():
    with pytest.raises(ValueError): summarize(dict(mode="dry_run",records=[{}]))


def test_failures_remain_in_denominator_and_empty_checks_do_not_pass():
    rows=[dict(model="m",language="en",status="answered",elapsed_seconds=1,checks={}),
          dict(model="m",language="ko",status="answered",elapsed_seconds=3,checks={"language":True}),
          dict(model="m",language="en",status="failed",error="rate limit")]
    result=summarize(dict(mode="live",records=rows,settings=dict(models=["m"]),fixture_sha256="fixture"))["summary"]["m"]
    assert result["answer_rate_all_planned"]==2/3
    assert result["pass_rate_all_planned"]==1/3
    assert result["successful_turn_median_seconds"]==2
    assert result["errors"]=={"rate limit":1}


def test_local_scope_replies_are_not_provider_attempts_or_answers():
    result = summarize(dict(mode="live", records=[
        dict(model="m", language="en", status="local", elapsed_seconds=0.001,
             metrics={"model_requests": 0, "usage": {}}),
    ], settings={"models": ["m"]}, fixture_sha256="fixture"))["summary"]["m"]
    assert result["local"] == 1 and result["answered"] == 0
    assert result["attempts"] == 0 and result["model_requests"] == 0
    assert result["returned_tokens"] == 0
    assert result["attempted_turn_median_seconds"] is None
