# Fixtures: synthetic World Bank Indicators API pages

`indicator-page-{1,2,3}-synthetic.json` are hand-written and synthetic: one paged answer of the World
Bank Indicators API (v2, `format=json`) in the shape one real paged fetch showed on 2026-11-30 (a JSON
array of the paging metadata and the records; the page after the last holds `[]`), with invented
economies (Economy Alpha `A1`/`AAA`, Economy Bravo `B2`/`BBB`, and Region Zulu `Z9`, an aggregate with
no ISO code) and round numbers. The indicator code and its label are spellings, not data. Nothing is
copied from a real response. No third-party data is committed to this repo.

Four records a page, six in all, so page 1 is full, page 2 holds the last two and page 3 is the stop
page. They hold a value written with an exponent (`2.5E+12`), one with no value (`null`), an integer
written without a decimal point, and an observation status (`E`).
