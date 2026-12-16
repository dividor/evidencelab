## Heatmapper

Heatmapper is a visual analysis tool for identifying trends, gaps, and patterns across your document corpus. It generates a color-coded grid showing how documents are distributed across combinations of attributes you define.

![Heatmapper — Document Type × Year Published](../images/heatmapper-overview.png)

### What Can You Visualize?

Think of Heatmapper as a configurable cross-tabulation. You choose what goes on each axis, and the grid shows document counts at each intersection. For example:

- **Document type × Year** — see how the mix of evaluations, reports, and thematic studies has changed over time.
- **AI-generated tag × Organization** — compare thematic coverage across publishing agencies.
- **Search query × Year** — track how frequently specific topics appear in documents over time.

An administrator can choose which fields are in the Rows and Columns menus, their order, and the view the Heatmapper opens on, such as Region × Year for the last five years. You can change the rows, columns and filters at any time, and **Clear filters** shows every year. See [Heatmapper menus and opening view](../admin/pipeline-configuration.md#heatmapper-menus-and-opening-view).

### Heatmapper Modes

Heatmapper operates in two modes depending on whether you include search queries:

![Heatmapper — Search query mode](../images/heatmapper-query-mode.png)

| Mode | When to Use | How It Counts |
|------|-------------|---------------|
| **Search Query Mode** | You provide search queries to filter results | Searches document content and counts unique documents among the top search hits. Best for focused analysis of specific topics. |
| **Document Attribute Mode** | No search queries — just attribute filters | Counts all documents matching the selected attributes. Covers the full corpus and gives the broadest view. |

![Heatmapper grid with data](../images/heatmapper-grid-crop.png)

### Data Drilldown

Click any cell in the heatmap to drill down into the underlying data. You can:

- View individual **documents and paragraphs** that make up that cell's count.
- **Export to Excel** for further offline analysis and reporting.

### Tips

- **Wide Search** applies here too: with it on, each cell counts at most *Max results per document* paragraphs from any one document, so the **Paragraphs** metric reflects breadth rather than one long report. Document counts are not capped by the *Number of documents* setting. Cell searches take longer with Wide Search on.

- **Search sensitivity** is set automatically the first time a query runs, from the scores that query returned. It then stays put while you re-run the same query with different filters, so excluding a document type, country or year really empties the cells it was in. Move the slider to change it by hand; it is recomputed only when you change the query.
- Filters on multi-valued attributes (for example a document covering several countries) match every document that lists the value, so the heatmap counts agree with the filter panel.
- Every cell is one search request. If a large grid reports that cells failed to load because the search rate limit was reached, wait a minute and generate again; the grid already waits and retries when the server asks it to.
- Start with broad attribute combinations to get an overview, then add search queries to focus on specific topics.
- Use Heatmapper alongside [Search](search.md) — if you spot an interesting pattern in the heatmap, run a search to explore the underlying evidence.
- Export data for inclusion in presentations or reports.

### Heatmapper in Claude

Connect your Evidence Lab server to Claude on the web or desktop, then ask
for a count by two dimensions:

> Use the Evidence Lab Heatmapper on UNEG. Show UNDP and UNICEF as rows
> and publication years 2022, 2023, and 2024 as columns. Count documents.

You can choose new row and column dimensions, click a cell to see matching
documents, and use **Ask Claude about this cell** to discuss the result.
**Open in Evidence Lab** opens the web Heatmapper with the grid settings the
web page accepts, including filter values that contain commas. The web
version may show different results when its search settings differ.

A grid can show up to four rows and six columns. Without a query, a cell
counts indexed documents that match its filters. With a query, it shows
Documents or Paragraphs from the top search matches that pass one score cutoff
for the grid. The app calculates the cutoff after all cells return. These
query counts describe the retrieved matches. An asterisk indicates that a
cell reached its retrieval limit.

Use the web Heatmapper for Wide Search, an adjustable sensitivity slider,
Excel export, and report-title rows. See [Connecting to AI Platforms](../overview/mcp.md#connecting-claude)
to add the connector.
