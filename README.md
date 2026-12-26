# htopweb

A web front-end for system/process monitoring built on top of [Flask](https://flask.palletsprojects.com/). It reads live data from `/proc` (the same sources [htop](https://github.com/hishamhm/htop) uses) and serves it through a browser, styled with the BrodTec look.

![htopweb screenshot](./screenshot/htopweb.png)

## Features

- Per-CPU usage bars and aggregate system CPU%
- Memory and swap usage bars
- Tasks, load average, and uptime summary
- Live-updating process table (up to 200 processes)
- Column sorting and process search/filter

## Requirements

- Python 3
- [Flask](https://flask.palletsprojects.com/) (`flask>=3.0`)

Install dependencies:

```bash
pip install -r requirements.txt
```

## Running

```bash
./run.sh
```

Then open http://localhost:5000 in your browser.

Or run directly with Flask:

```bash
export FLASK_APP=app.py
python3 -m flask run --host=0.0.0.0 --port=5000
```

## Sorting the columns

Click any column header in the process table to sort by that column:

| Header | Sort key |
|--------|----------|
| PID | pid |
| USER | user |
| PR | pri |
| NI | ni |
| RES (MB) | res |
| CPU % | cpu |
| MEM % | mem |
| TIME+ | time |
| #TH | thr |
| COMMAND | cmd |

Clicking the same header again keeps the server-driven order; the default sort is by CPU usage. Sorting is applied server-side via the `?sort=<key>` query parameter, which is also used by the live refresh.

## Searching and finding processes

Use the **Search** box at the top of the page to find a running process by name or command. As you type, an autocomplete dropdown shows matching processes (PID, name, and user). Click a result to highlight and isolate that process in the table.

Below the search box is a **Filter (REGEX)** field. Enter a regular expression (for example `^(python|node)`) to show only processes whose name or command matches the pattern. An invalid regex shows an "Invalid REGEX" hint. Use the ✕ buttons next to each field to clear the search or filter.

Keyboard/mouse summary:

- Type in **Search** → pick a process from the dropdown to jump to it.
- Type a **REGEX** in **Filter** → table updates live to show matches.
- Click ✕ next to either field → clear it.

## Credits

Inspired by and based on the same data sources as [htop](https://github.com/hishamhm/htop) by Hisham Muhammad.

## License

This project is provided as-is. See the repository for any licensing terms.
