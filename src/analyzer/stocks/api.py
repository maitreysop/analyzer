"""Flask blueprint exposing the stock-analysis service as a JSON API.

The blueprint is created by a factory (:func:`create_stocks_blueprint`)
that receives the :class:`~analyzer.stocks.service.StockAnalysisService`
to expose — the web layer never constructs analysis collaborators
itself, keeping request handling and domain wiring separate.

Endpoints (all JSON):
    GET  /api/stocks/symbols   list the provider's universe
    GET  /api/stocks/scan      analyse every symbol (``?stress=`` optional)
    POST /api/stocks/analyze   analyse one symbol: ``{"symbol": "...", "stress": 0.0}``
    GET  /api/stocks/breadth   advances/declines across the universe
    GET  /api/stocks/stress    provider's global macro-stress reading
    POST /api/stocks/stress    blend component z-scores into a stress score
    GET  /api/stocks/history/… raw OHLCV candles for one symbol (charting)

Errors follow the app convention: ``{"error": "<message>"}`` with a
400/500 status.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from analyzer.stocks.providers import ProviderError
from analyzer.stocks.service import StockAnalysisService


def create_stocks_blueprint(service: StockAnalysisService) -> Blueprint:
    """Build the stocks blueprint bound to ``service``.

    Args:
        service: the analysis facade whose methods the endpoints call.

    Returns:
        A :class:`flask.Blueprint` named ``stocks``.
    """

    bp = Blueprint("stocks", __name__)

    @bp.get("/api/stocks/symbols")
    def api_symbols() -> tuple[dict[str, object], int]:
        """List the symbols the configured provider can serve.

        Returns:
            ``{"symbols": [...]}`` with HTTP 200.
        """
        return {"symbols": service.provider_symbols()}, 200

    @bp.get("/api/stocks/scan")
    def api_scan() -> tuple[dict[str, object], int]:
        """Analyse every symbol in the provider's universe.

        Query args:
            stress: optional float macro-stress score (default 0.0)
                passed through to momentum strategies.

        Returns:
            ``{"analyses": [...]}`` on success, or ``{"error": ...}``
            with 500 when the provider fails outright.
        """
        try:
            stress = request.args.get("stress", type=float) or 0.0
            analyses = service.scan(stress=stress)
        except ProviderError as exc:
            return jsonify(error=str(exc)), 500
        return {"analyses": [a.as_dict() for a in analyses]}, 200

    @bp.post("/api/stocks/analyze")
    def api_analyze() -> tuple[dict[str, object], int]:
        """Analyse a single symbol.

        Body:
            JSON object with a required string ``symbol`` and an
            optional number ``stress``.

        Returns:
            ``{"analysis": {...}}`` with 200, or ``{"error": ...}`` with
            400 (bad payload) / 404 (unknown symbol) / 500 (provider
            failure).
        """
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or "symbol" not in payload:
            return jsonify(error="Request body must be JSON with a 'symbol' field"), 400

        symbol = str(payload["symbol"]).strip()
        if not symbol:
            return jsonify(error="'symbol' must be a non-empty string"), 400

        stress = payload.get("stress", 0.0)
        if not isinstance(stress, (int, float)):
            return jsonify(error="'stress' must be a number"), 400

        try:
            analysis = service.analyze_symbol(symbol, stress=float(stress))
        except ProviderError as exc:
            return jsonify(error=str(exc)), 404
        return {"analysis": analysis.as_dict()}, 200

    @bp.get("/api/stocks/breadth")
    def api_breadth() -> tuple[dict[str, object], int]:
        """Return the advances/declines breadth of the universe.

        Returns:
            ``{"breadth": {...}}`` on success, or ``{"error": ...}``
            with 500 when the provider fails.
        """
        try:
            breadth = service.market_breadth()
        except ProviderError as exc:
            return jsonify(error=str(exc)), 500
        return {"breadth": breadth.as_dict()}, 200

    @bp.get("/api/stocks/stress")
    def api_stress_global() -> tuple[dict[str, object], int]:
        """Return the provider's current global macro-stress reading.

        Uses the service's configured stress source (the provider's
        component z-scores when available, zeros otherwise).

        Returns:
            ``{"stress": {...}}`` with 200, or ``{"error": ...}`` with
            500 when the stress source fails.
        """
        try:
            metrics = service.global_stress()
        except ProviderError as exc:
            return jsonify(error=str(exc)), 500
        return {"stress": metrics.as_dict()}, 200

    @bp.get("/api/stocks/history/<path:symbol>")
    def api_history(symbol: str) -> tuple[dict[str, object], int]:
        """Return raw OHLCV candles for one symbol (for charting).

        Args (URL):
            symbol: the ticker, e.g. ``TCS``.

        Query args:
            days: optional number of trailing candles (default: the
                service's channel window).

        Returns:
            ``{"symbol": ..., "candles": [{"date", "open", "high",
            "low", "close", "volume"}, ...]}`` oldest-first, or
            ``{"error": ...}`` with 404 (unknown symbol) / 500.
        """
        try:
            bars = service.history_for(
                symbol, days=request.args.get("days", type=int) or None
            )
        except ProviderError as exc:
            return jsonify(error=str(exc)), 404
        return {
            "symbol": symbol,
            "candles": [
                {
                    "date": b.day.isoformat(),
                    "open": b.open,
                    "high": b.high,
                    "low": b.low,
                    "close": b.close,
                    "volume": b.volume,
                }
                for b in bars
            ],
        }, 200

    @bp.post("/api/stocks/stress")
    def api_stress() -> tuple[dict[str, object], int]:
        """Blend macro component z-scores into a stress score.

        Body:
            JSON object mapping component names (``vix``, ``brent``,
            ``gold``, ``usdinr``, ``us10y``) to z-scores, e.g.
            ``{"vix": 1.2, "brent": -0.4}``.

        Returns:
            ``{"stress": {...}}`` with 200, or ``{"error": ...}`` with
            400 when the payload is not a JSON object of numbers.
        """
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not payload:
            return jsonify(error="Request body must be a JSON object of z-scores"), 400
        if not all(isinstance(v, (int, float)) for v in payload.values()):
            return jsonify(error="All component values must be numbers"), 400

        metrics = service.global_stress({k: float(v) for k, v in payload.items()})
        return {"stress": metrics.as_dict()}, 200

    return bp
