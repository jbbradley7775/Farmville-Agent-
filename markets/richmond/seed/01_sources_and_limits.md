# Richmond agent - what the sources are, and what they cannot tell you (written 2026-12-11)
Tag: market_notes

This note is part of the Richmond agent's starter knowledge. It describes the sources only; it contains no market figures. Figures come from the daily data refresh.

## Where each kind of information comes from
- News and deals: Richmond BizSense (richmondbizsense.com), read through its public news feed. It covers local commercial real estate, development and business news.
- Local government: City of Richmond Planning Commission, planning news, economic development and press-release pages (rva.gov); Henrico County planning and news pages (henrico.us); Chesterfield County news (chesterfield.gov).
- Home values: Zillow Home Value Index for the Richmond metro and for Richmond city, Henrico, Chesterfield and Hanover.
- Listing market: Realtor.com research data (median listing price, active listings, days on market, price reductions) for the metro and the same four jurisdictions. These are asking prices on active listings, not closed sales.
- Rates and prices: FRED 30-year and 15-year mortgage rates and the FHFA house price index for the Richmond metro (quarterly, lags by a quarter or more).
- Listings found by hand: markets/richmond/imports/listings/*.csv.

## What is not covered, and why
- Richmond Times-Dispatch (richmond.com): the site answers automated requests with HTTP 429 (blocked), so the agent does not read it. Stories can be added by pasting them into a chat or by typing listing rows into the CSV folder.
- CoStar, LoopNet, Crexi: no subscription, and they block automated readers. Redfin, Realtor.com web pages and the Greater Richmond Partnership site also block automated readers.
- Parcel and zoning maps for Richmond: not built yet. Questions about acreage, ownership or zoning of a specific parcel cannot be answered from the data.
- Closed-sale prices and rents: not in the free feeds used here. Realtor.com figures are asking prices.
