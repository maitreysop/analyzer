"""Server-rendered HTML dashboard for the stock-analysis service.

The dashboard follows the same factory pattern as the JSON API in
:mod:`analyzer.stocks.api`: :func:`create_dashboard_blueprint` receives
the :class:`~analyzer.stocks.service.StockAnalysisService` to expose and
returns a :class:`flask.Blueprint`.  All rendering is server-side —
charts are pre-rendered SVG strings from
:mod:`analyzer.stocks.charting`, so the page needs no JavaScript, no
CDN and no build step.

Routes:
    GET /stocks                  the dashboard page
    GET /stocks/chart/<sym>.svg  the candlestick chart for one symbol

The chart route exists separately (with a ``.svg`` extension) so the
browser can request the image on its own — useful for tests, curl and
embedding the chart elsewhere.
"""

from __future__ import annotations

from flask import Blueprint, Response, abort, render_template, request

from analyzer.stocks.charting import candlestick_chart, z_gauge
from analyzer.stocks.indicators import fit_channel
from analyzer.stocks.providers import ProviderError
from analyzer.stocks.service import StockAnalysisService


def create_dashboard_blueprint(service: StockAnalysisService) -> Blueprint:
    """Build the HTML dashboard blueprint bound to ``service``.

    Args:
        service: the analysis facade whose data the pages render.

    Returns:
        A :class:`flask.Blueprint` named ``stocks_dashboard`` with its
        own template folder (``templates/`` next to this module).
    """
    bp = Blueprint(
        "stocks_dashboard",
        __name__,
        template_folder="templates",
    )

    @bp.get("/stocks")
    def dashboard() -> str:
        """Render the dashboard page.

        Query args:
            symbol: which ticker to chart; defaults to the first symbol
                in the provider's universe.  Unknown symbols abort with
                404.

        Returns:
            The rendered HTML page.  Provider failures surface as a
            plain error message in the page body rather than a stack
            trace.
        """
        try:
            symbols = service.provider_symbols()
            stress = service.global_stress()
            scan = service.scan(stress=stress.score)
            breadth = service.market_breadth()

            requested = request.args.get("symbol")
            selected = requested if requested in symbols else (symbols[0] if symbols else None)

            chart_svg = ""
            gauge_svg = ""
            analysis = None
            if selected:
                analysis = service.analyze_symbol(selected, stress=stress.score)
                bars = service.history_for(selected)
                channel = fit_channel([b.close for b in bars])
                chart_svg = candlestick_chart(bars, channel)
                if analysis.z_score is not None:
                    gauge_svg = z_gauge(analysis.z_score)
        except ProviderError as exc:
            return render_template("stocks.html", error=str(exc))

        return render_template(
            "stocks.html",
            symbols=symbols,
            selected=selected,
            chart_svg=chart_svg,
            gauge_svg=gauge_svg,
            analysis=analysis,
            scan=scan,
            breadth=breadth,
            stress=stress,
        )

    @bp.get("/stocks/chart/<symbol>.svg")
    def chart(symbol: str) -> Response:
        """Serve the candlestick chart for one symbol as ``image/svg+xml``.

        Args:
            symbol: the ticker, taken from the URL (``NSE:TCS`` ->
                ``/stocks/chart/NSE%3ATCS.svg``).

        Returns:
            An SVG response.

        Raises:
            404: when the symbol is unknown (``ProviderError``).
        """
        try:
            bars = service.history_for(symbol)
            channel = fit_channel([b.close for b in bars])
        except ProviderError:
            abort(404, description=f"unknown symbol: {symbol}")
        return Response(candlestick_chart(bars, channel), mimetype="image/svg+xml")

    return bp
