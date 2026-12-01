# Pakistan solar imports: a new estimate from China's customs records

**Website: <https://grahamlaidler.github.io/pakistan-solar-imports/>**

Pakistan's rooftop solar boom has largely happened outside official energy statistics, so analysts estimate it from trade data: solar panels exported from China. This project builds an open, reproducible dataset of that trade from [UN Comtrade](https://comtradeplus.un.org/), comparing what China reports exporting with what Pakistan reports importing, and documenting where the records disagree or can't be trusted.

## What the pipeline does

1. **Downloads** annual and monthly records, 2017 to the latest available, for:
   - China's exports to Pakistan and Pakistan's imports from China (the same trade, seen from both sides)
   - each country's trade with the world, for context and consistency checks
   - HS code 854140 (before 2022: PV cells, modules and LEDs combined) and its HS 2022 replacements 854141 (LEDs), 854142 (PV cells), 854143 (PV modules) and 854149 (other)
   - for a re-export check (annual, from 2022): Pakistan's exports and re-exports of solar panels to all countries.
2. **Tidies** the records into one table (`data/processed/solar_trade_long.csv`), keeping only overall totals. Comtrade also returns breakdowns by customs procedure and transport mode, which would otherwise be double-counted.
3. **Validates** the data and writes a report (`data/processed/validation_report.md`).

## Validation checks

| Check | What it catches | Severity if found |
|---|---|---|
| Record limit | More original UN Comtrade records republished than the re-dissemination policy allows free services (100,000); warns from 90,000 | error |
| Unique keys | Duplicate records | error |
| Values | Negative or missing values | error |
| Bilateral within world | Trade with one partner exceeding trade with the world | error |
| HS versions | Old combined code used after 2022 (series break) | warning |
| Monthly completeness | Missing months in the main solar series | warning |
| Monthly vs annual | Monthly totals not summing to the annual figure (more than 2% apart) | warning |
| Derived weights | "Weights" that are just value times a fixed rate, so useless as a volume measure | warning |
| Unit value outliers | Months where value per panel is implausible, indicating a quantity error | warning |
| Recent months low | Latest months far below the year before, suggesting incomplete or unrevised reporting | warning |

Each check has a test that feeds it deliberately broken data and confirms it fails (`tests/test_validate.py`).

## Findings so far

- **Classification break.** Pakistan reported January to June 2022 under the old combined code. The pipeline sums both codes for annual totals, and compares the two sides only where they use the same code.
- **The two sides disagree on value.** Compared like for like (one-month shipping lag, same code), Pakistan recorded 6–21% less than China each year from 2019 to 2023, and about 11% more in 2024 and 2025, at the top of what shipping and insurance explain (imports are valued including freight, exports excluding it).
- **Shipments fell sharply in late 2025.** Pakistan's imports for November 2025 to January 2026 are far below earlier months, and China's own monthly customs figures (via Ember) show the same fall, so it looks like a real slowdown rather than a gap in reporting.
- **Pakistan's weights are not measurements.** Every monthly weight equals value multiplied by one of a few fixed rates (for example 0.3447 kg per USD throughout 2024). Only China's weights can be used to estimate physical volume.
- **Pakistan's item counts have spikes**, such as September 2025 at $1.34 per panel against a median of about $59.

## Estimating capacity (GW)

Customs records give value and weight, not generating capacity. The method ([estimate.py](src/solar_trade/estimate.py)):

1. **Calibrate watts per kilogram each year** on China's exports to the whole world. Divide China's total module exports in GW (InfoLink Consulting, from Chinese customs data; see [data/reference](data/reference/china_module_exports_gw.csv)) by Comtrade's export weight for the same year. This gives 17.6–20.4 W/kg for 2022–2025, in line with datasheets for current panels.
2. **Convert China's export weight to Pakistan** into GW. The range is ±10% around the central estimate, about how much the calibration varies between years. It is illustrative and understates the full uncertainty.
3. **Cross-check with value**: China's export value to Pakistan divided by its average export price per watt. This is not independent (InfoLink's total cancels out), so it only checks that Pakistan's panels have the world's value per kilogram. They do, within 2–8%; the value-based figure is lower every year.
4. **Compare with published estimates** (see [data/reference](data/reference/published_estimates.csv)). Each published figure must fall inside our range, otherwise the run reports a warning.

Estimates start in 2022, when panels got their own product code and China's weights are reported directly. Pakistan's weights are never used, because they are calculated from value.

| Year | Estimated GW shipped from China to Pakistan (range) | Published figures |
|---|---|---|
| 2022 | 3.2 (2.9–3.6) | |
| 2023 | 7.8 (7.0–8.5) | |
| 2024 | 17.3 (15.5–19.0) | 16.6 (Renewables First), 17 (Ember) |
| 2025 | 19.7 (17.7–21.7) | |
| FY2023 (Jul–Jun) | 4.6 (4.1–5.0) | 4.9 (Renewables First) |
| FY2024 (Jul–Jun) | 16.0 (14.4–17.6) | 16 (Renewables First) |

These are shipments, not installations: panels may be stockpiled, re-exported or installed months later. The published figures above are also based on Chinese customs data, so agreement with them checks consistency rather than providing independent evidence.

### Shipments compared with installed capacity

The pipeline also compares cumulative shipments with installed-capacity estimates that don't use trade data ([comparison_installed.csv](data/processed/comparison_installed.csv)):

- **Shipments:** about 44 GW (39–48 GW) shipped from January 2022 to June 2025.
- **Installed:** TransitionZero's satellite-based estimate (27.5 GW) and PRIED's survey (33 GW), published October 2025 and compared at June 2025. These cover everything installed, including panels from before 2022.
- **Gap:** about 11–16 GW on central figures, but anywhere from about 6 to 26 GW allowing for the ranges on both sides.
- **Before 2022:** Ember's data show about 7 GW more shipped in 2017–2021, so the gap with everything installed is larger still.
- **Compared with Ember:** for January 2022 to June 2025 this estimate is about 9% higher than Ember's price-based figure (44 against 40 GW). Panels sent to Pakistan are worth slightly less per kilogram than China's exports overall: either Pakistan pays less per watt (price-based figures too low) or its panels are heavier per watt (this estimate too high).

Recorded re-exports are negligible: Pakistan's exports of solar panels to all countries were at most about $1m a year in 2022–2025, under 0.1% of imports ([reexports_annual.csv](data/processed/reexports_annual.csv)). The pipeline warns if recorded re-exports exceed 2% of imports.

UN Comtrade has only China's annual total for 2025, so it is split across months in proportion to Pakistan's monthly imports one month later. When UN Comtrade publishes China's monthly records, the pipeline uses them instead, splitting only what the annual total leaves for any months still missing; the validation report records which years are split. Pakistan's figures fall sharply in late 2025, which could look like incomplete reporting, so the pipeline checks the split against China's own monthly customs figures as published by [Ember](https://ember-energy.org/data/china-solar-exports-data) (built by `uv run python -m solar_trade.ember`). They show the same fall, and the total to June 2025 differs by under 1%; the pipeline warns if the difference exceeds 5%. Published estimates of generation (for example 51 TWh in 2024–25) are not used, because they are calculated from capacity estimates with an assumed capacity factor.

## Checking the two sides against each other

Imports are valued including freight and insurance, so Pakistan's figure would normally be 0–10% above China's. The pipeline compares the two each year ([reconciliation_annual.csv](data/processed/reconciliation_annual.csv)), matching China's exports in each month with Pakistan's imports a month later, under the same product code:

- **2019–2023: Pakistan recorded less than China**, by 6–21% (21% less in 2022, comparing June–December only, and 17% less in 2023).
- **2024–2025: Pakistan recorded about 11% more than China**, at the top of the freight range: $15–16m a year beyond it. Compared by calendar year without the lag, 2025 looks like 20% more, so the result depends heavily on timing.
- Monthly records match best with a one-month lag. On month-to-month changes the correlation is 0.86 at one month and close to zero at 0, 2 and 3 months.

Differences like these are common in trade statistics. Possible reasons include timing, goods recorded under other codes, differences in valuation, and revisions to recent months. The capacity estimates use only China's records, so they are not affected.

## Running it

Requires Python 3.13 and [uv](https://docs.astral.sh/uv/), plus a free UN Comtrade API key in a `.env` file:

```
COMTRADE_API_KEY=your-key
```

```
uv sync
uv run python -m solar_trade.run            # uses cached downloads in data/raw/
uv run python -m solar_trade.run --refresh  # re-downloads everything
uv run python -m pytest
```

## Website and monthly updates

The website is a [Quarto](https://quarto.org/) site (`*.qmd` files) with [Observable Plot](https://observablehq.com/plot/) charts that read the CSV files in `data/processed/`. To preview it locally: `quarto render`, then `uv run python scripts/serve.py` and open <http://127.0.0.1:8765>. The preview server tells the browser not to cache files, so a reload always shows the latest render.

A GitHub Actions workflow ([update-and-publish.yml](.github/workflows/update-and-publish.yml)):

- **On every push:** runs the tests, renders the site from the committed data and publishes it to GitHub Pages.
- **On the 3rd of each month (or on demand):** also re-downloads everything from UN Comtrade, commits any changed data, and publishes. If any validation check reports an error, the run stops and nothing is published. This needs the repository secret `COMTRADE_API_KEY`.

## Data sources and licence

- Trade data: **Source: UN Comtrade.** UN Comtrade data are copyright of the United Nations, and their use is subject to the [UN Comtrade licence agreement](https://comtrade.un.org/en/license-agreement). `data/processed/solar_trade_long.csv` republishes a small extract of original records, with columns renamed and labels added; the site's Data page gives the current number. The [UN Comtrade re-dissemination policy](https://uncomtrade.org/docs/re-dissemination-of-data/) allows free services to offer up to 100,000 original records. The other processed files hold estimates and comparisons calculated from these records; where they repeat an original value, such as a recorded export value, that value remains UN Comtrade data. To rebuild or extend the data, use your own free API key.
- China's monthly panel exports to Pakistan from Chinese customs: [Ember, China solar exports data](https://ember-energy.org/data/china-solar-exports-data), licensed under [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/). `data/reference/ember_pakistan_panels_monthly.csv` is filtered to panel exports to Pakistan, with columns renamed and capacity converted from MW to GW.
- China's total module exports in GW: InfoLink Consulting, as reported by pv magazine and TaiyangNews (sources listed in [data/reference](data/reference/china_module_exports_gw.csv)).
- Published shipment and installed-capacity estimates used for comparison: listed with their sources and links in [data/reference](data/reference/).
- Code: [MIT licence](LICENSE). Estimates and text: CC-BY-4.0, except UN Comtrade's original records, which remain under UN Comtrade's terms.
