# Customer discovery

Notes from interviews with commercial real estate (CRE) professionals about the data and AI tools they use. They were collected by
the owner and a teammate (Tucker Poole). The original notes are in [`Customer_Discovery.pdf`](Customer_Discovery.pdf), in this
folder. This page turns them into what the agent should and should not try to do.

> **Privacy:** the PDF names the people interviewed, their employers and their views of a paid data platform. The repository is
> private. Remove or anonymize the PDF before the repository is made public or the file is shared. This page uses roles, not names.

## Who was interviewed (6 so far)

| # | Role | Main pain point | In their words |
|---|---|---|---|
| 1 | CRE professional, new to AI | Likes AI that saves time on summaries and document review, but distrusts a "black box" and wants to keep human judgment | "anything we are trying to get to think for us is detrimental" |
| 2 | Retail brokerage, tenant representation | Data on the main paid platform is often outdated, wrong or incomplete. Example: a zoning code that had been invalid since a 2018 rezoning. Many brokers will not share off-market information with the platform | |
| 3 | Industrial brokerage (Hampton Roads) | Needs tenant demand, not just listings: which companies would need the space, who decides, what incentives would move them | |
| 4 | Investment sales, industrial brokerage and marketing | Gets a high volume of listing email. Strong visuals, such as photos turned into video, speed up deals | "a picture says 1,000 words" |
| 5 | Office brokerage (national firm) | Dislikes the standard paid platform but keeps using it. Wants credibility, fast marketing materials, and natural meetings with owners | "just the only thing available" |
| 6 | Development and retail tenant representation | Needs forward-looking intelligence: where growth will go in 5 to 10 years, from demographics and land use | |

The notes state a market only for interview 3 (Hampton Roads). Add a market to each interview as the notes grow.

## Six themes

1. **Existing CRE data is often outdated or incomplete.** The issue is trust, not just design (interviews 2 and 5).
2. **Professionals need current, verifiable information.** Zoning, availability, ownership and status must be accurate and timely.
3. **Tenant demand generation is a major need.** Brokers need to know who should occupy a space and how to reach them.
4. **Relationships still drive CRE.** Technology has to support better conversations, not replace them.
5. **Marketing speed and quality matter.** Brokers need to turn property facts into persuasive material quickly.
6. **Forward-looking market intelligence is valuable,** especially for retail and development.

The notes' own summary: the most important themes are trust, timeliness, usability and business development value.

## How the agent lines up

| Need from the interviews | What the agent does today | Gap |
|---|---|---|
| Current, correct zoning and property facts | `gis_query` reads the Town of Farmville's own parcel and zoning layers, refreshed every weekday, and cites source and date. The data is compiled by the Town and is not a legal survey. | Only the Town's layers: not the rest of Prince Edward County, and no other town |
| Trust, no black box | Cites a source and period for every figure, shows where sources disagree, flags small samples, and shows each lookup in the chat | Not tested with real users. No fact-check pass yet |
| Off-market information | Uses public sources only. Hand-collected listings can be added | Cannot replace a platform that holds private or off-market data |
| Tenant demand generation | Not covered | Needs company and relocation data and outreach. A different product |
| Marketing materials | Not covered | A different product |
| Forward-looking intelligence | Partly: Census demographics (needs a free key and is failing now), Zillow trends, development news such as the HIT Park data center, vacant parcels near utilities | No growth forecast, and no history of how each parcel changed over time |
| Summarizing documents | Reads the Town agendas and PDFs it is pointed at | Users cannot upload their own documents. That is a decision about user data |

## Ideas from the notes (not decided, not built)

- Put decades of maps (from 1975) into a corpus, analyze growth in 5-year steps between Hampton Roads and Richmond, then look ahead
  from 2026.
- A development map for land, office or industrial space that shows growth and redevelopment opportunities: price per square foot,
  land prices, neighborhoods, schools and roads. Layers named: schools, roads, wetlands, housing, retail, commercial, industrial.
- Which buildings need redesign, and when they were last serviced. An AI that reads building age and maintenance state, including
  whether certifications are up to date.

These go beyond the Farmville-only scope (open decision 7 in `CHANGELOG.md`) and need data the agent does not have, such as
historical maps and maintenance or certification records. The closest to what exists is the development map: the Town GIS layers
already give parcels, zoning, vacancy, utilities and districts. Logged as open decision 11.

## What is next

The notes say five more interviews are needed. Suggestions:
- Include several people in Farmville and Prince Edward County (local brokers, town or county planning and economic development
  staff, landowners or developers, lenders), since the agent starts with Farmville.
- Record each person's market, role, how they check zoning and availability today, and what they pay for now.

Questions to ask:
1. Walk me through the last time you checked zoning or availability for a property. Which sources, and how long did it take?
2. When was data you relied on last wrong, and what did it cost you?
3. What would make you trust a free tool's answer? What would make you stop using it?
4. Which would you actually use: questions in plain English, a daily briefing, a parcel map, or alerts when a town page changes?
5. What information do you need that no tool gives you today?
6. Who else on your team would use it, and what must stay private to you?
7. What would you pay for it, and what do you pay for tools now?

*Source: `Customer_Discovery.pdf` (Word document, Nov 19, 2026).*
