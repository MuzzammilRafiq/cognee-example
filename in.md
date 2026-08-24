When you enter:

```text
/remember Malik likes tea
```

the CLI stores `Malik likes tea` as permanent graph memory in the currently selected dataset. The `/remember` prefix itself is not stored.

The important detail in this example is that the CLI calls:

```python
await cognee.remember(
    "Malik likes tea",
    dataset_name=dataset,
    self_improvement=False,
)
```

See [main.py](/Users/malikmuzzammilrafiq/Code/cognee-example/main.py:163).

So this is the synchronous permanent-memory path:

```text
CLI parsing
    ↓
remember()
    ↓
add()
    ↓
cognify()
    ↓
LLM graph extraction + summarization
    ↓
graph/vector persistence
```

## 1. CLI command parsing

The CLI reads the complete line and splits it at the first space:

```python
command, _, argument = raw.partition(" ")
```

This produces:

```text
command  = "/remember"
argument = "Malik likes tea"
```

The command is lowercased, while the argument is only stripped of surrounding whitespace.

Therefore, Cognee receives:

```python
data = "Malik likes tea"
```

It does not receive:

```text
/remember Malik likes tea
```

The target dataset is whatever is currently stored in the CLI’s `dataset` variable.

## 2. `cognee.remember()` chooses permanent-memory mode

Because the CLI does not pass a `session_id`, `remember()` selects permanent memory.

The two primary modes are:

```text
session_id absent  → add + cognify → permanent graph
session_id present → session cache → optionally bridge to graph later
```

Your command uses the first route.

The implementation is in [remember.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/api/v1/remember/remember.py:642).

Before processing, it:

- checks whether Cognee is connected to a remote server;
- runs database migrations if needed;
- initializes the relational, graph, and vector infrastructure;
- resolves the default user;
- finds or creates the selected dataset;
- verifies write authorization;
- creates an operation record for observability.

The result initially has a status similar to:

```text
running
```

Because `run_in_background` is not supplied, the CLI waits for the entire operation to finish.

## 3. The `add()` phase: raw-data ingestion

`remember()` first executes approximately:

```python
await add(
    data="Malik likes tea",
    dataset_name=current_dataset,
    dataset_id=resolved_dataset_id,
)
```

The relevant call is in [remember.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/api/v1/remember/remember.py:1286), and the ingestion implementation starts in [add.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/api/v1/add/add.py:24).

### 3.1 The string is treated as inline text

Cognee distinguishes inline strings from paths and URLs. `Malik likes tea` is neither a path nor a URL, so it becomes a small text source.

Internally Cognee materializes the text as stored source data and computes metadata such as:

- content hash;
- source name;
- extension/type, normally text;
- raw storage location;
- dataset ID;
- owner/user ID;
- MIME type;
- importance weight, defaulting to `0.5`.

### 3.2 A relational `Data` record is created

The raw item is registered in Cognee’s relational metadata store.

Conceptually, it resembles:

```text
Data
├── id: generated/resolved UUID
├── name: generated text-source name
├── extension: txt
├── mime_type: text/plain
├── raw_data_location: location of stored text
├── content_hash: hash("Malik likes tea")
├── dataset_id: current dataset
├── owner_id: current user
└── importance_weight: 0.5
```

This relational `Data` record is the ingestion/source record. It is different from the semantic `Malik` and `Tea` nodes that will be produced later.

### 3.3 Content-level deduplication

The ingestion layer calculates a content hash and checks for an existing data item in the same dataset and ownership scope.

Consequently, remembering the exact same text again generally does not create an entirely independent raw source every time. Incremental pipeline state also helps avoid repeatedly cognifying unchanged data.

At this point, Cognee has stored the source, but the semantic knowledge graph has not yet been extracted.

## 4. The `cognify()` phase

After `add()`, `remember()` calls:

```python
await cognify(
    datasets=[resolved_dataset_id],
    chunker=TextChunker,
    run_in_background=False,
)
```

The standard cognify pipeline is defined in [cognify.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/api/v1/cognify/cognify.py:350).

Its default task sequence is:

```text
1. classify_documents
2. extract_chunks_from_documents
3. extract_graph_and_summarize
4. add_data_points
5. optional provenance tracking
6. optional contradiction detection
```

For this CLI command, self-improvement is disabled, but that does not disable ordinary graph extraction or chunk summarization.

## 5. Document classification

The relational `Data` item is converted into a graph-oriented document model.

Because it is ordinary text, it is classified as a `TextDocument`. The classifier is in [classify_documents.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/tasks/documents/classify_documents.py:112).

Conceptually:

```text
TextDocument
├── id: same source data ID
├── name: generated source name
├── raw_data_location: stored text location
├── mime_type: text/plain
├── external_metadata: ...
└── importance_weight: 0.5
```

This document can later appear as a node in the persisted graph because chunks point back to it.

## 6. Text chunking

The document is passed to `TextChunker`.

For a three-word sentence, only one chunk should be necessary:

```text
DocumentChunk
├── text: "Malik likes tea"
├── chunk_index: 0
├── chunk_size: approximately 3 tokens
├── cut_type: chunking-specific value
├── is_part_of: TextDocument
├── contains: populated after extraction
└── importance_weight: 0.5
```

The `DocumentChunk` model is defined in [DocumentChunk.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/modules/chunking/models/DocumentChunk.py:10).

For larger input, Cognee would create several chunks, and graph extraction would run separately for each chunk.

## 7. Two LLM operations run in parallel

`extract_graph_and_summarize()` starts two operations concurrently:

```text
"Malik likes tea"
       ├── graph extraction
       └── text summarization
```

See [extract_graph_and_summarize.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/tasks/graph/extract_graph_and_summarize.py:12).

### 7.1 Knowledge-graph extraction

Cognee asks the configured LLM for structured output matching:

```python
KnowledgeGraph(
    nodes=[...],
    edges=[...],
)
```

The schema is defined in [data_models.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/shared/data_models.py:21).

The extraction prompt tells the model to:

- identify entities and concepts;
- use elementary types such as `Person`;
- use human-readable node IDs and names;
- use snake_case relationship names;
- avoid introducing outside knowledge;
- include a concrete edge description when the text supports one.

The prompt is [generate_graph_prompt.txt](/Users/malikmuzzammilrafiq/Code/cognee/cognee/infrastructure/llm/prompts/generate_graph_prompt.txt:1).

For your sentence, a plausible structured LLM response is:

```json
{
  "nodes": [
    {
      "id": "Malik",
      "name": "Malik",
      "type": "Person",
      "description": "A person who likes tea."
    },
    {
      "id": "Tea",
      "name": "Tea",
      "type": "Beverage",
      "description": "A beverage liked by Malik."
    }
  ],
  "edges": [
    {
      "source_node_id": "Malik",
      "target_node_id": "Tea",
      "relationship_name": "likes",
      "description": "Malik likes tea."
    }
  ]
}
```

This is representative, not guaranteed byte-for-byte output. Graph extraction is LLM-driven, so the configured provider, model, prompt, and model version can affect:

- whether `tea` becomes a separate entity;
- whether its type is `Beverage`, `Drink`, or another elementary type;
- the exact descriptions;
- whether the relationship is named `likes`, `prefers`, or something similar.

With the default prompt, `Malik → likes → Tea` is the natural expected result.

### 7.2 Chunk summarization

At the same time, another structured LLM call summarizes the chunk.

For this sentence, the summary will likely be nearly identical:

```text
Malik likes tea.
```

Cognee creates a `TextSummary` node with a deterministic ID derived from the chunk ID:

```python
summary_id = uuid5(chunk.id, "TextSummary")
```

The summary points back to the source chunk through `made_from`.

See [summarize_text.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/tasks/summarization/summarize_text.py:18).

## 8. Extracted nodes are converted into Cognee data points

The raw LLM node objects are not written directly. Cognee converts them into typed internal graph objects.

For every extracted node, Cognee creates or reuses:

- an `EntityType`;
- an `Entity`;
- a `contains` link from the source chunk to the entity.

The conversion is implemented in [expand_with_nodes_and_edges.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/modules/graph/utils/expand_with_nodes_and_edges.py:18).

For the probable extraction, the semantic portion becomes:

```text
EntityType: Person
EntityType: Beverage
Entity: Malik
Entity: Tea
```

with relationships:

```text
Malik ──is_a──▶ Person
Tea   ──is_a──▶ Beverage

DocumentChunk ──contains──▶ Malik
DocumentChunk ──contains──▶ Tea

Malik ──likes──▶ Tea
```

### Deterministic entity IDs

Entity IDs are not normally random. They are generated deterministically from the normalized entity name:

```python
Entity.id_for("Malik")
Entity.id_for("Tea")
EntityType.id_for("Person")
EntityType.id_for("Beverage")
```

This lets later ingestions reuse the same named entity instead of always making a new `Malik`.

There is an important nuance: entity identity is primarily name-based. If later documents mention a different person also named Malik, disambiguation may require more context or a custom graph model/ontology.

### Relationship normalization

The extracted relationship name is normalized before storage:

```text
"likes" → "likes"
"Likes Tea" → normalized snake_case-like edge name
```

The semantic edge identity is:

```text
(source entity ID, target entity ID, relationship name)
```

Before attaching it, Cognee checks whether that exact edge already exists. If it does, the pipeline avoids attaching another identical edge.

## 9. Likely complete persisted subgraph

The final graph is more than only two entities. It includes the provenance/navigation structure needed for retrieval:

```text
TextDocument
     ▲
     │ is_part_of
     │
DocumentChunk: "Malik likes tea"
     ▲                    │
     │ made_from          ├── contains ──▶ Malik ── is_a ──▶ Person
     │                    │                    │
TextSummary               └── contains ──▶ Tea │
"Malik likes tea."                             │
                                               └── likes ──▶ Tea
                                                            │
                                                            └── is_a ──▶ Beverage
```

In edge-list form, approximately:

| Source | Relationship | Target |
|---|---|---|
| DocumentChunk | `is_part_of` | TextDocument |
| TextSummary | `made_from` | DocumentChunk |
| DocumentChunk | `contains` | Malik |
| DocumentChunk | `contains` | Tea |
| Malik | `is_a` | Person |
| Tea | `is_a` | Beverage |
| Malik | `likes` | Tea |

The exact field-derived edge names for document/summary navigation are determined by Cognee’s data-point graph serializer, while `contains`, `is_a`, and the extracted `likes` relationship are explicit in the relevant models and extraction integration.

## 10. Graph and vector persistence

`add_data_points()` recursively traverses the `TextSummary`, chunk, document, entities, types, and their relations. It produces deduplicated graph nodes and edges.

See [add_data_points.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/tasks/storage/add_data_points.py:34).

It then writes information into two logical stores.

### Graph store

The graph backend receives:

- document node;
- chunk node;
- summary node;
- `Malik` entity;
- `Tea` entity;
- entity-type nodes;
- structural edges;
- extracted semantic edge.

Depending on configuration, this may use Ladybug, Neo4j, or a unified Postgres-backed setup.

### Vector store

Indexable fields are embedded, including:

- `Document.name`;
- `DocumentChunk.text`;
- `TextSummary.text`;
- `Entity.name`;
- `EntityType.name`;
- graph edge text, such as `Malik likes tea.`.

This means later retrieval is not limited to exact string matching. Queries such as these can retrieve the memory semantically:

```text
What drink does Malik like?
What are Malik's preferences?
Tell me about Malik and tea.
```

The vector search locates relevant chunks/entities/edge text, while the graph provides the explicit relationship.

## 11. Why `self_improvement=False` matters

The example CLI deliberately passes:

```python
self_improvement=False
```

Therefore, after `add()` and `cognify()`, it does not call the separate `improve()` pipeline.

This means the command still performs:

- ingestion;
- chunking;
- graph extraction;
- summarization;
- graph persistence;
- normal vector indexing.

But it skips subsequent self-improvement work that can enrich or reorganize memory, build additional indexes, and synchronize graph facts into requested sessions.

So the exact command pipeline is:

```text
/remember Malik likes tea
        │
        ▼
strip command prefix
        │
        ▼
cognee.remember("Malik likes tea", self_improvement=False)
        │
        ├── resolve user and dataset
        ├── run migrations/setup
        │
        ├── add()
        │     ├── materialize inline text
        │     ├── compute content hash
        │     ├── deduplicate source
        │     └── create relational Data record
        │
        └── cognify()
              ├── classify as TextDocument
              ├── create one DocumentChunk
              ├── LLM extract KnowledgeGraph
              ├── LLM create TextSummary
              ├── construct Entity and EntityType objects
              ├── attach structural and semantic edges
              ├── deduplicate nodes and edges
              ├── write graph nodes/edges
              └── write vector embeddings
```

The core semantic fact is likely:

```text
(Malik:Person) ──likes──▶ (Tea:Beverage)
```

but Cognee retains the surrounding document, chunk, summary, and type structure so the fact remains searchable, explainable, and connected to its source.