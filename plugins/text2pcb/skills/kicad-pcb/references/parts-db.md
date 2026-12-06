# Parts DB (device characteristics memory)

Read when choosing parts or needing a datasheet. Part characteristics are forgotten when the conversation ends, so accumulate them in card files. Location: `kicad-parts/` at the root of the project where the text2pcb plugin is installed (`INDEX.md`, `parts/<part number>.md`, `datasheets/`).
- **Before using a part**: `parts.py find <part number or function>` → if a card exists, treat the card as the reference and do not reread the datasheet.
- **If no card**: `parts.py card <part number> [--sym LIB:SYM]` fills in library, JLC and datasheet. Find the pin table, absolute maximum ratings and layout recommendation page numbers with `parts.py pages <pdf>`, read only those pages (with a PDF reading tool if available, otherwise `parts.py text <pdf> <page>`) and fill the empty sections. Write down page numbers. Do not make cards for generic parts like resistors and capacitors.
- **What you learn during work** (pitfalls, measured values, substitute parts) goes straight into that card's "실사용 메모" (field notes) with date and project.
- `parts.py ds` handles the datasheet search order: KiCad library URL → DigiKey product page → PDF from JLCPCB results. On failure, download the printed URL with the web fetch tool or `curl -L -o`, or web search (manufacturer domain first, aggregator sites last).
- `ds`, `price`, `jlc` use the Orca built-in browser (outside Orca, `jlc` falls back to the unofficial API and `ds` to library URLs only).
- DigiKey goes to the product page only for an exact order part number. If the part number is uncertain, confirm the order part number with `jlc`/`price` first.
