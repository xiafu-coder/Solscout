"""SolScout — a grounded new-pool scout for Solana DEXes.

Built for the Long Tail hackathon (CoinGecko API x Superteam, 1-15 Dec 2026).
Scans a bounded window of newly created Solana DEX pools, deep-screens the
most liquid top-N against a transparent ruleset, and publishes a brief in
which every figure is traceable to the exact CoinGecko API call that produced
it. Watch mode re-observes pools across runs and reports observed lifecycle
changes with honest wording. v0.4.1: the Telegram delivery ends with a
compact phone tail (end marker, final counts, disclaimer) instead of a
truncated API-log chunk.
"""

__version__ = "0.4.1"
