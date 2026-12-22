from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # Supabase
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_secret_key: str = ""
    supabase_jwt_secret: str = ""  # JWT signing secret (Supabase dashboard → Settings → API → JWT Secret)
    database_url: str = ""

    # SEC EDGAR
    sec_edgar_user_agent: str = "Investron research@investron.app"

    # App
    app_name: str = "Investron"
    debug: bool = False
    cors_origins: str = "http://localhost:5173"

    # Cache TTLs (seconds)
    cache_ttl_financials: int = 86400  # 24 hours
    cache_ttl_filings: int = 86400  # 24 hours
    cache_ttl_prices: int = 900  # 15 minutes
    cache_ttl_company_info: int = 604800  # 7 days

    # AI / OpenAI
    openai_api_key: str = ""          # Empty = AI features disabled (returns 503)
    openai_model: str = "gpt-4.1"
    ai_max_tokens: int = 4096         # Sent to OpenAI as max_completion_tokens (cap on the visible answer)
    buffett_ai_model: str = "gpt-4.1"  # Model for Buffett Rule 2 durability analysis (env: BUFFETT_AI_MODEL)
    # Model for Buffett Option B AI valuation (env: BUFFETT_VALUATION_MODEL).
    # Was o4-mini until OpenAI shut it down on 2026-10-23; gpt-6.1-terra is the
    # like-for-like replacement (similar price tier, reasoning model).
    buffett_valuation_model: str = "gpt-6.1-terra"
    # Reasoning models spend hidden "thinking" tokens that count against
    # max_completion_tokens, so the valuation needs a much larger budget than
    # ai_max_tokens or the answer comes back truncated / empty. (env: BUFFETT_VALUATION_MAX_TOKENS)
    buffett_valuation_max_tokens: int = 16000

    # Serper API -- used for news headline search in Buffett AI valuation prompt.
    # Empty = news search skipped gracefully (valuation still works without it).
    serper_api_key: str = ""

    # RAG / Filing indexing
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    chunk_max_tokens: int = 512
    chunk_overlap_tokens: int = 50
    rag_max_context_tokens: int = 8000      # Max filing context tokens injected per tool call
    rag_max_tool_iterations: int = 3        # Max tool-call rounds per chat turn
    topic_extraction_model: str = "gpt-4o-mini"
    filing_index_max_10k: int = 3            # Most recent N annual filings to index
    filing_index_max_10q: int = 5            # Most recent N quarterly filings to index
    filing_index_max_8k: int = 10            # Most recent N current reports (small docs, material events)

    # Paper Trading (Alpaca Markets)
    alpaca_api_key: str = ""              # Empty = trading features disabled
    alpaca_secret_key: str = ""
    alpaca_base_url: str = "https://paper-api.alpaca.markets"  # Paper trading default
    alpaca_data_url: str = "https://data.alpaca.markets"
    trading_enabled: bool = False         # Master kill switch (like scanner_enabled)
    trading_check_interval: int = 60      # Seconds between strategy check cycles
    trading_auto_index_top_n: int = 10   # Top screener tickers to auto-index daily for RAG
    trading_rag_max_tokens: int = 2000   # Max filing context tokens per trade signal prompt
    trading_rag_enabled: bool = True     # Kill switch for RAG without disabling trading
    trading_signal_cache_ttl: int = 14400  # Seconds to cache AI signals per ticker (4 hours)

    # Layer 1: Execution Safety — prevents bad fills and false-trigger sells
    price_confirm_divergence_pct: float = 5.0  # Max % divergence between Alpaca & yfinance before blocking
    spread_max_pct: float = 2.0               # Block trades when bid/ask spread > this % (illiquid/bad data)
    price_staleness_max_seconds: int = 300    # Reject prices with last trade > this many seconds old (market hours)
    buy_limit_offset_pct: float = 0.5         # Buy limit price = current price * (1 + this%) — small buffer above
    stop_loss_limit_offset_pct: float = 2.0   # Stop-limit sell: limit offset below stop trigger (e.g. stop -10%, limit -12%)

    # Value Screener background scanner settings
    # All configurable via env vars (e.g. SCANNER_ENABLED=false for local dev)
    scanner_enabled: bool = True          # Set False to disable background scanning
    scanner_batch_size: int = 10          # Tickers fetched per batch
    scanner_batch_delay: float = 3.0      # Seconds between batches (rate limiter handles throttling)
    scanner_interval_seconds: int = 86400  # Seconds between full scans (24 hours)
    scanner_preferred_hour_local: int = 17  # 5 PM in scanner_timezone
    scanner_timezone: str = "America/New_York"  # Handles EST ↔ EDT automatically
    scanner_ticker_timeout: int = 10      # Per-ticker yfinance fetch timeout (responses >10s are hangs)
    scanner_retry_failed: bool = True     # Enable second pass for timeout/error tickers

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
