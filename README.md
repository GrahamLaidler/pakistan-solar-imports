# Pakistan solar imports: reconciling China's and Pakistan's trade records

Work in progress (stages 1 and 2 of 3 done: data pipeline, validation, reconciliation and capacity estimates).

Pakistan's rooftop solar boom has largely happened outside official energy statistics, so analysts estimate it from trade data: solar panels exported from China. This project builds an open, reproducible dataset of that trade from [UN Comtrade](https://comtradeplus.un.org/), comparing what China reports exporting with what Pakistan reports importing, and documenting where the records disagree or can't be trusted.

## What the pipeline does

1. **Downloads** annual and monthly records, 2017 to the latest available, for:
   - China's exports to Pakistan and Pakistan's imports from China (the same trade, seen from both sides)
   - each country's trade with the world, for context and consistency checks
   - HS code 854140 (before 2022: PV cells, modules and LEDs combined) and its HS 2022 replacements 854141 (LEDs), 854142 (PV cells), 854143 (PV modules) and 854149 (other).
2. **Tidies** the records into one table (`data/processed/solar_trade_long.csv`), keeping only overall totals. Comtrade also returns breakdowns by customs procedure and transport mode, which would otherwise be double-counted.
3. **Validates** the data and writes a report (`data/processed/validation_report.md`).

## Validation checks

| Check | What it catches | Severity if found |
|---|---|---|
| Unique keys | Duplicate records | error |
| Values | Negative or missing values | error |
| Bilateral within world | Trade with one partner exceeding trade with the world | error |
| HS versions | Old combined code used after 2022 (series break) | warning |
| Monthly completeness | Missing months in the main solar series | warning |
| Monthly vs annual | Monthly totals not summing to the annual figure (more than 2% apart) | warning |
| Derived weights | "Weights" that are just value times a fixed rate, so useless as a volume measure | warning |
| Unit value outliers | Months where value per panel is implausible, indicating a quantity error | warning |

Each check has a test that feeds it deliberately broken data and confirms it fails (`tests/test_validate.py`).

## Findings so far

- **Classification break.** Pakistan reported January to June 2022 under the old combined code, so 2022 module figures cover only half the year.
- **The two sides disagree on value.** Pakistan recorded 26% less than China in 2023, then 11% more in 2024 and 20% more in 2025. Shipping and insurance (imports are valued including freight, exports excluding it) explain only part of the gap.
- **Pakistan's weights are not measurements.** Every monthly weight equals value multiplied by one of a few fixed rates (for example 0.3447 kg per USD throughout 2024). Only China's weights can be used to estimate physical volume.
- **Pakistan's item counts have spikes**, such as September 2025 at $1.34 per panel against a median of about $59.

## Estimating capacity (GW)

Customs records give value and weight, not generating capacity. The method ([estimate.py](src/solar_trade/estimate.py)):

1. **Calibrate watts per kilogram each year** on China's exports to the whole world. Divide China's total module exports in GW (InfoLink Consulting, from Chinese customs data; see [data/reference](data/reference/china_module_exports_gw.csv)) by Comtrade's export weight for the same year. This gives 17.6–20.4 W/kg for 2022–2025, in line with datasheets for current panels.
2. **Convert China's export weight to Pakistan** into GW. The uncertainty range is ±10% around the central estimate, allowing for panels sent to Pakistan being heavier or lighter per watt than China's average.
3. **Cross-check with value**: China's export value to Pakistan divided by its average export price per watt. The two methods agree within 2–8% each year.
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

These are shipments, not installations: panels may be stockpiled, re-exported or installed months later.

## Reconciling the two sides

Imports are valued including freight and insurance, so Pakistan's figure would normally be 0–10% above China's. The pipeline compares the two each year ([reconciliation_annual.csv](data/processed/reconciliation_annual.csv)):

- **2019–2023: Pakistan recorded less than China**, up to 26% less in 2023 ($1.02bn against $1.38bn).
- **2024–2025: Pakistan recorded more than China**, 11% more in 2024 and 20% more in 2025. That is $162m in 2025 beyond what freight could explain.
- In price terms, Pakistan's records imply $0.098 per watt in 2025, against China's $0.082.
- Monthly records match best with a one-month lag (correlation 0.91 against 0.69 for no lag), consistent with shipping time.

The data alone can't say why the records differ. Possible explanations include timing, goods recorded under other codes, and the over-invoicing of solar imports that Pakistani authorities have investigated.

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

## Next stage

3. Publish the dataset and charts on a website, with a scheduled monthly update.

## Data sources and licence

- Trade data: **Source: UN Comtrade.** UN Comtrade data are copyright of the United Nations. This repository republishes a small extract (under 1,000 records) and derived estimates, within the small-data provision of the [UN Comtrade re-dissemination policy](https://uncomtrade.org/docs/re-dissemination-of-data/). Use of the data is subject to the [UN Comtrade licence agreement](https://comtrade.un.org/en/license-agreement). To rebuild or extend the data, use your own free API key.
- China's total module exports in GW: InfoLink Consulting, as reported by pv magazine and TaiyangNews (sources listed in [data/reference](data/reference/china_module_exports_gw.csv)).
- Code: MIT (to be added).
