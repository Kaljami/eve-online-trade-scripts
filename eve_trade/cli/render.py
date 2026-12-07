from pathlib import Path

import pandas as pd

OUTPUT_FILE = Path("exports") / "price_differences.html"
STYLESHEET = Path(__file__).with_name("output.css")


def render_to_html(summary) -> str:
    """Write the summary table to exports/ and return a file:// URL for the browser."""
    summary.index.name = None
    pd.options.display.float_format = '{:20,.2f}'.format
    formatters = {
        'Margin': '{:,.2%}'.format,
        'type_id': '<a href="https://esi.evetech.net/latest/ui/openwindow/marketdetails/?type_id={:05}">{0:05}</a>'.format, # Doesn't seem to do anything. TODO: make clickable link
    }

    OUTPUT_FILE.parent.mkdir(exist_ok=True)
    with OUTPUT_FILE.open('w', encoding='utf-8') as fp:
        fp.write(f'<style>\n{STYLESHEET.read_text(encoding="utf-8")}\n</style>\n')
        fp.write(summary.to_html(
            formatters=formatters,
            bold_rows=False,
            escape=False  # Disable HTML escaping to allow the anchor tags
        ))

    return OUTPUT_FILE.resolve().as_uri()
