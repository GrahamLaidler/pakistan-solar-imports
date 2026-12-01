# Pakistan solar imports: a new estimate from China's customs records

**Website: <https://grahamlaidler.github.io/pakistan-solar-imports/>**

Pakistan's rooftop solar boom has largely happened outside official energy statistics, so analysts estimate it from trade data: solar panels exported from China. This project builds an open, reproducible dataset of that trade from [UN Comtrade](https://comtradeplus.un.org/), comparing what China reports exporting with what Pakistan reports importing, and documenting where the records disagree or can't be trusted.

The website explains the [method](https://grahamlaidler.github.io/pakistan-solar-imports/method.html) and the [checks on the data](https://grahamlaidler.github.io/pakistan-solar-imports/data-quality.html), and shows the latest estimates. This README covers the code.

## What the pipeline does

1. **Downloads** annual and monthly records, 2017 to the latest available, for:
   - China's exports to Pakistan and Pakistan's imports from China (the same trade, seen from both sides)
   - each country's trade with the world, for context and consistency checks
   - HS code 854140 (before 2022: PV cells, modules and LEDs combined) and its HS 2022 replacements 854141 (LEDs), 854142 (PV cells), 854143 (PV modules) and 854149 (other)
   - for a re-export check (annual, from 2022): Pakistan's exports and re-exports of solar panels to all countries.
2. **Tidies** the records into one table (`data/processed/solar_trade_long.csv`), keeping only overall totals. Comtrade also returns breakdowns by customs procedure and transport mode, which would otherwise be double-counted.
3. **Validates** the data and writes a report (`data/processed/validation_report.md`).
4. **Estimates** the GW of panels shipped from China to Pakistan: China's export weight multiplied by watts per kilogram, calibrated each year against China's total panel exports ([estimate.py](src/solar_trade/estimate.py)). It then compares the two countries' records and compares the estimates with published figures, writing the results to `data/processed/`.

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

The estimate stage adds its own checks in [estimate.py](src/solar_trade/estimate.py), for example that the calibrated watts per kilogram are plausible (error) and that published estimates fall within the range (warning). The website's [Data quality](https://grahamlaidler.github.io/pakistan-solar-imports/data-quality.html) page lists the results of every check.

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
