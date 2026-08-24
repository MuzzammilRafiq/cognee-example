# Cognee memory CLI

A minimal interactive CLI using Cognee's `remember`, `recall`, `improve`, and
`forget` APIs. It uses the LLM and embedded database configuration from `.env`.

Start it with:

```bash
uv run main.py
```

Plain text enters the recall/chat loop. Memory commands begin with `/`:

```text
/remember Alice prefers tea and works in Bangalore.
/add-file ./notes.txt
What does Alice prefer?
/improve
/forget
/quit
```

Use a different persistent dataset or chat session with:

```bash
uv run main.py --dataset personal_memory --session chat_2
```

`/remember` creates permanent graph memory. Questions use both the current
session and graph memory. `/add-file <path>` adds a local `.txt` file to the
same dataset. `/improve` consolidates the current session into the dataset,
while `/forget` deletes only the selected dataset after confirmation.

The CLI keeps all Cognee state under `.data/` in the current directory. Its
`data/`, `system/`, `cache/`, and `logs/` subdirectories isolate it from a
Cognee API server or another local process using the source checkout's databases.

## Verbose logging

Detailed CLI progress is enabled by default:

```bash
uv run main.py
```

Logging owned by this CLI is written to stderr and wrapped so it can be
distinguished from Cognee and other dependency output:

```text
<log> Starting recall (dataset='cli_memory', session='cli_chat', characters=18) </log>
```

To suppress these project-owned diagnostic messages, run:

```bash
uv run main.py --no-verbose
```

## Database and graph viewer

Exit the interactive CLI, then start the read-only local viewer:

```bash
uv run viewer.py
```

Then open <http://127.0.0.1:8080>. The **Graph** tab uses Cognee's own
dataset-aware visualization, while the **Database** tab provides paginated,
read-only access to the local SQLite metadata and cache databases.

The embedded Kuzu graph allows only one owning process. If the CLI or another
Cognee process is still running, the graph tab asks you to close it and retry;
the SQLite database tab continues to work.

Use another port when needed:

```bash
uv run viewer.py --port 8090
```
