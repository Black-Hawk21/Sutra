# Example data

Every company, price and story here is INVENTED, to show the daily job working without any real data or AI key:

```
python -m sutra daily --db try.duckdb --settings examples/intake.yaml --companies examples/companies.yaml --inbox examples/inbox --nse examples/nse --no-ai
```

- `inbox/json/news_api.json`: the shape a news API returns. Two outlets print one agency story, one of them shortened. The third item is only a summary.
- `inbox/scrapes/page.json`: a web page saved by a scraper, with its address.
- `inbox/typed/note.txt`: text typed by hand, with two heading lines.
- `nse/`: two days of prices in the exchange's format, and a day with both a split and a bonus.

`events/`, `claims/` and `graph/` hold sample texts for the AI. `python -m sutra try-events`, `try-claims` and `try-graph` read them.
