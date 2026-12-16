"""Tests de fumée de l'application Streamlit sur les données de démonstration."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")
PAGES = ["views/overview.py", "views/valuation.py", "views/news_sentiment.py", "views/ml.py", "views/cash.py", "views/home.py", "views/stock.py", "views/screener.py", "views/watchlist.py", "views/news.py",
         "views/earnings.py", "views/pipeline.py"]


@pytest.fixture()
def demo_env(demo_store, monkeypatch):
    monkeypatch.setenv("BOURSE_DATA_DIR", str(demo_store.root))
    import streamlit as st

    st.cache_resource.clear()
    st.cache_data.clear()
    return demo_store


@pytest.mark.parametrize("page", PAGES)
def test_pages_render_without_error(demo_env, page):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    if page != PAGES[0]:
        at.switch_page(page)
        at.run()
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.parametrize("symbol", ["KO", "AAPL"])
def test_stock_page(demo_env, symbol):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.query_params["symbol"] = symbol
    at.switch_page("views/stock.py")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert symbol in at.title[0].value
    assert len(at.tabs) == 9


@pytest.fixture()
def sparse_env(settings, store, monkeypatch):
    """Plan restreint : pas d'états financiers, ni news, et certains tickers refusés."""
    from datetime import date

    from bourse.fmp.client import PlanRestrictedError
    from bourse.fmp.fake import FakeFMPClient
    from bourse.pipeline import run_pipeline

    blocked = {"income-statement", "balance-sheet-statement", "cash-flow-statement", "ratios", "key-metrics",
               "dividends", "financial-scores", "news/stock", "insider-trading/search"}

    class Sparse(FakeFMPClient):
        def get(self, path, params=None):
            sym = (params or {}).get("symbol")
            if path in blocked or (path in ("quote", "historical-price-eod/full") and sym == "KO"):
                self.calls += 1
                raise PlanRestrictedError("Restricted")
            return super().get(path, params)

    run_pipeline(settings, store, client=Sparse(today=date(2026, 11, 19)), force=True)
    monkeypatch.setenv("BOURSE_DATA_DIR", str(store.root))
    import streamlit as st

    st.cache_resource.clear()
    st.cache_data.clear()
    return store


@pytest.mark.parametrize("symbol", ["KO", "MSFT"])
def test_stock_page_with_sparse_data(sparse_env, symbol):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.query_params["symbol"] = symbol
    at.switch_page("views/stock.py")
    at.run()
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.parametrize("symbol", ["MSFT", "KO"])
def test_overview_page(demo_env, symbol):
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["symbol"] = symbol
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.title[0].value.startswith(symbol)
    assert len(at.dataframe) == 1  # tableau des concurrents
    text = " ".join(m.value for m in at.markdown)
    assert "Croissance du CA (5 ans)" in text and "Marge de FCF" in text


def test_overview_page_with_sparse_data(sparse_env):
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["symbol"] = "KO"
    at.run()
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.parametrize("page", ["views/valuation.py", "views/news_sentiment.py", "views/cash.py"])
def test_new_pages_with_sparse_data(sparse_env, page):
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["symbol"] = "KO"
    at.run()
    at.switch_page(page)
    at.run()
    assert not at.exception, [e.value for e in at.exception]


def test_stale_data_banner(demo_env):
    """Dernier run d'ingestion trop ancien (hors démo) : bandeau d'alerte sur toutes les pages."""
    import pandas as pd

    runs = demo_env.read("ops", "pipeline_runs")
    runs["ended_at"] = pd.Timestamp("2026-11-28 23:40")
    demo_env.write("ops", "pipeline_runs", runs)
    demo_env.write_json("ops", "data_mode", {"demo": False})
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Données en retard" in w.value for w in at.warning)


def test_staleness_rules(demo_env, monkeypatch):
    import sys

    import pandas as pd

    sys.path.insert(0, str(Path(APP).parent))
    from lib import data

    monkeypatch.setattr(data, "data_location", lambda: (demo_env.root, False))
    monkeypatch.setattr(data, "last_ingest", lambda: pd.Timestamp("2026-12-11 23:40"))  # vendredi soir
    assert data.staleness(pd.Timestamp("2026-12-15 10:00", tz="UTC")) is None   # 2 jours ouvrés
    assert data.staleness(pd.Timestamp("2026-12-17 10:00", tz="UTC"))[1] == 4  # 4 jours ouvrés
    monkeypatch.setattr(data, "data_location", lambda: (demo_env.root, True))
    assert data.staleness(pd.Timestamp("2027-01-17 10:00", tz="UTC")) is None   # démo : jamais
