"""Unit tests for the statistical indicators (all pure functions)."""

from __future__ import annotations

import pytest

from analyzer.stocks.indicators import fit_channel, mean, mean_of_last, z_score


class TestFitChannel:
    """fit_channel: ordinary least squares over trailing closes."""

    def test_perfect_line_has_zero_residuals_floored(self) -> None:
        closes = [float(i) for i in range(1, 201)]  # slope exactly 1.0
        channel = fit_channel(closes)
        assert channel is not None
        assert channel.slope == pytest.approx(1.0)
        assert channel.intercept == pytest.approx(1.0)
        # std of residuals is 0 -> floored to 2% of the sample mean (100.5)
        assert channel.std == pytest.approx(100.5 * 0.002)

    def test_mid_band_projects_today_and_yesterday(self) -> None:
        closes = [float(i) for i in range(200)]  # y = x, 200 bars
        channel = fit_channel(closes)
        assert channel is not None
        assert channel.mid_band(200) == pytest.approx(200.0)
        assert channel.mid_band(199) == pytest.approx(199.0)

    def test_fewer_than_two_closes_returns_none(self) -> None:
        assert fit_channel([]) is None
        assert fit_channel([42.0]) is None

    def test_window_limits_the_fit(self) -> None:
        closes = [float(i) for i in range(300)]  # slope 1 everywhere
        channel = fit_channel(closes, window=200)
        assert channel is not None
        assert channel.slope == pytest.approx(1.0)
        assert channel.intercept == pytest.approx(100.0)  # fit over 100..299

    def test_noisy_series_produces_positive_std(self) -> None:
        closes = [100.0 + i + (5.0 if i % 2 else -5.0) for i in range(200)]
        channel = fit_channel(closes)
        assert channel is not None
        assert channel.std > 1.0


class TestZScore:
    """z_score: distance from the midline in residual sigmas."""

    def test_positive_negative_and_zero(self) -> None:
        assert z_score(110.0, 100.0, 10.0) == pytest.approx(1.0)
        assert z_score(90.0, 100.0, 10.0) == pytest.approx(-1.0)
        assert z_score(100.0, 100.0, 10.0) == pytest.approx(0.0)

    def test_non_positive_std_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            z_score(100.0, 100.0, 0.0)


class TestMeanHelpers:
    """mean / mean_of_last averaging helpers."""

    def test_mean_handles_empty_input(self) -> None:
        assert mean([]) == 0.0

    def test_mean_of_last_samples_trailing_window(self) -> None:
        assert mean_of_last([1.0, 2.0, 3.0, 4.0], 2) == pytest.approx(3.5)

    def test_mean_of_last_handles_bad_window(self) -> None:
        assert mean_of_last([1.0, 2.0], 0) == 0.0
