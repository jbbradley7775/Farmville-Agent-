# Hand-collected listings

CommercialCafe, CommercialSearch, LandSearch, Land.com, LoopNet, Crexi and CoStar block automated readers or need a
paid license, so the agent does not scrape them. Add what you find by hand instead:

1. Copy `_template.csv` to a new file such as `2026-12-listings.csv` (files that start with `_` are ignored).
2. Add one row per listing. Only `address` is required. Columns: `source, listed_date, address, property_type, acres, sqft, asking_price, zoning, url, notes`.
3. Commit it. Each daily run indexes the rows, logs new listings as events, and tracks the count and the median asking price per acre for each source.

You can also paste a listing's text or a screenshot into a Claude chat and ask for the CSV row.
Check the listing site's terms before copying listing details.
