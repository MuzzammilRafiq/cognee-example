Suppose the graph already contains:

```text
(Malik:Person) ──likes──▶ (Tea:Beverage)
```

Now you enter either:

```text
/recall What does Malik like?
```

or simply:

```text
What does Malik like?
```

Both follow the same recall path in this CLI.

## Overall query pipeline

```text
User question
    ↓
CLI recall()
    ↓
cognee.recall()
    ├── search session memory
    └── search permanent graph
           ↓
       route query type
           ↓
       embed the question
           ↓
       retrieve chunks + entities + facts
           ↓
       construct textual context
           ↓
       LLM answers from that context
           ↓
       store question/answer in session
           ↓
       CLI prints answer
```

## 1. CLI processes the question

For an explicit command:

```text
/recall What does Malik like?
```

the CLI extracts:

```text
command  = "/recall"
argument = "What does Malik like?"
```

For input without a slash, the CLI treats the complete input as a recall question.

Both eventually call:

```python
await recall(
    question="What does Malik like?",
    dataset="cli_memory",
    session="cli_chat",
    has_dataset=True,
)
```

The helper then calls:

```python
results = await cognee.recall(
    "What does Malik like?",
    datasets=["cli_memory"],
    session_id="cli_chat",
)
```

See [main.py](/Users/malikmuzzammilrafiq/Code/cognee-example/main.py:92).

Three important parameters are present:

```text
query_text = "What does Malik like?"
datasets   = ["cli_memory"]
session_id = "cli_chat"
```

Because both a dataset and a session are supplied, Cognee searches both:

```text
session memory + permanent graph
```

## 2. Recall determines the search scopes

The scope selection happens in [recall.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/api/v1/recall/recall.py:337).

With:

```python
session_id="cli_chat"
datasets=["cli_memory"]
scope=None
```

the automatically resolved sources are:

```python
sources = ["session", "graph"]
```

This is different from calling recall with only a session ID:

| Arguments | Behaviour |
|---|---|
| `session_id` only | Search session first; a session hit can skip graph search |
| `session_id` and `datasets` | Search both session and graph |
| `datasets` only | Search graph only |
| neither | Search all graph datasets the user may read |

Your CLI always passes the current dataset when it exists, so both session and graph lanes normally execute.

## 3. Session-memory search

Cognee searches the session cache first.

This is not vector search. `_search_session()` performs simple token-overlap matching against earlier session QA entries.

It tokenizes:

```text
What does Malik like?
```

into words roughly equivalent to:

```text
{"what", "does", "malik", "like"}
```

It then compares these words against each prior session entry’s combined:

```text
previous question + retrieved context + previous answer
```

Each matching entry receives a score based on the number of overlapping tokens. Results are sorted by that score.

See [_search_session()](/Users/malikmuzzammilrafiq/Code/cognee/cognee/api/v1/recall/recall.py:159).

### First query after `/remember`

Your `/remember Malik likes tea` command wrote directly to permanent memory. It did not write a conversation entry to `cli_chat`.

Therefore, on the first recall:

```text
session results: probably empty
graph results: searched normally
```

### Later queries

After Cognee answers the first question, the QA interaction is stored in the session. A subsequent question such as:

```text
What drink does Malik prefer?
```

may find the earlier session entry because words such as `Malik`, `drink`, or `tea` overlap.

However, because the CLI also passes a dataset, Cognee still searches the permanent graph. It does not stop after the session hit.

## 4. Dataset name is resolved to an authorized dataset ID

For the graph lane, Cognee:

1. resolves the default user;
2. finds the dataset named `cli_memory`;
3. verifies the user has read permission;
4. obtains its UUID;
5. limits the search to that dataset.

Conceptually:

```text
"cli_memory"
    ↓
Dataset(
    id=<dataset UUID>,
    owner=<default user>,
    permissions=["read", ...]
)
```

This prevents nodes from unrelated or inaccessible datasets from becoming query context.

## 5. Cognee chooses a search strategy

The CLI does not pass `query_type`, so `recall()` uses the automatic rule-based query router.

See [query_router.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/api/v1/recall/query_router.py:172).

For:

```text
What does Malik like?
```

none of the special rules match.

It is not:

- a summary request;
- an exact/verbatim request;
- a temporal question;
- a coding-rules question;
- a raw Cypher query;
- an explicit relationship-path request;
- a “why” reasoning question.

Therefore, the router selects:

```text
HYBRID_COMPLETION
```

This selection does not require an LLM. It is deterministic regex/rule scoring.

Other questions can select different retrievers:

| Question | Likely strategy |
|---|---|
| `What does Malik like?` | `HYBRID_COMPLETION` |
| `Summarize everything about Malik` | `GRAPH_SUMMARY_COMPLETION` |
| `Why might Malik order tea?` | `GRAPH_COMPLETION_COT` |
| `How is Malik related to tea?` | `GRAPH_COMPLETION_CONTEXT_EXTENSION` |
| `"Malik likes tea"` | `CHUNKS_LEXICAL` |
| `When did Malik start liking tea?` | `TEMPORAL` |

For the simple question, the normal route is hybrid retrieval.

## 6. Hybrid retrieval embeds the question

The hybrid retriever is implemented in [hybrid_retriever.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/modules/retrieval/hybrid_retriever.py:41).

First, it sends the question to the configured embedding model:

```python
query_vector = embed("What does Malik like?")
```

The result is a numeric semantic vector:

```text
[0.012, -0.083, 0.147, ...]
```

This vector is compared against vectors created during `/remember`.

Those stored vectors may include:

```text
DocumentChunk_text:
    "Malik likes tea"

TextSummary_text:
    "Malik likes tea."

Entity_name:
    "Malik"
    "Tea"

EntityType_name:
    "Person"
    "Beverage"

EdgeType relationship/edge text:
    "Malik likes tea."
```

The query does not have to contain the exact stored sentence. Semantic proximity allows:

```text
What does Malik drink?
Malik's preferred beverage?
What does Malik like?
```

to retrieve related content.

## 7. Hybrid retrieval runs several lanes

After embedding the question, Cognee runs two main branches concurrently:

```text
Query embedding
    ├── chunk/passages lane
    └── entity + fact lane
```

### 7.1 Chunk lane

The chunk lane searches vector collections such as:

```text
DocumentChunk_text
TextSummary_text
```

The stored chunk:

```text
Malik likes tea
```

should score highly against:

```text
What does Malik like?
```

A simplified result might be:

```json
{
  "id": "<chunk UUID>",
  "text": "Malik likes tea",
  "score": 0.91
}
```

The actual score depends on the embedding model and vector backend.

The retriever can also account for:

- importance weight;
- personalization weights;
- truth-alignment weights when enabled;
- node-set filters;
- requested top-k limits.

This CLI uses the recall default:

```text
top_k = 15
```

### 7.2 Entity lane

In parallel, Cognee searches the entity-name vector index.

The most obvious match is:

```text
Entity: Malik
```

It may also retrieve:

```text
Entity: Tea
```

although `Tea` is less directly similar to the query text.

After finding `Malik`, Cognee looks in the graph database for edges connected to that entity.

The graph contains approximately:

```text
Malik ──likes──▶ Tea
Malik ──is_a──▶ Person
DocumentChunk ──contains──▶ Malik
```

The semantic `likes` edge is especially relevant to the query.

### 7.3 Fact/edge lane

Cognee also searches indexed edge representations.

The stored edge text may be:

```text
Malik likes tea.
```

This is compared directly with the query embedding.

A plausible matching fact is:

```json
{
  "source": "Malik",
  "relationship": "likes",
  "target": "Tea",
  "edge_text": "Malik likes tea."
}
```

This lane is valuable because it can retrieve the actual assertion rather than only the names `Malik` and `Tea`.

## 8. Graph expansion

Entity vector search is used to find entry points into the graph. The graph database is then used to expand those entry points into useful relationships.

Conceptually:

```text
vector search finds "Malik"
              ↓
graph lookup loads Malik's edges
              ↓
Malik ──likes──▶ Tea
Malik ──is_a──▶ Person
```

Cognee does not ordinarily generate a Cypher query for this simple question. The retriever uses vector similarity to find candidate entities and facts, then programmatic graph operations to load their neighborhoods.

This distinction is important:

```text
Vector database answers:
“Which stored objects are semantically relevant?”

Graph database answers:
“How are those objects connected?”
```

## 9. Retrieved objects are converted to LLM context

Hybrid retrieval merges its results into a sectioned context.

The formatter is [context.py](/Users/malikmuzzammilrafiq/Code/cognee/cognee/modules/retrieval/hybrid/context.py:7).

For this example, the internal context would look approximately like:

```text
## Relevant passages
Malik likes tea

## Relevant entities
Malik
- Malik likes Tea.
- Malik is a Person.

Tea
- Tea is liked by Malik.
- Tea is a Beverage.

## Relevant facts
Malik likes tea.
```

The exact formatting and which auxiliary edges appear can vary, but the crucial evidence is:

```text
Malik likes tea.
```

The context contains retrieved evidence, not the entire knowledge graph. This keeps the final prompt smaller and reduces unrelated information.

## 10. The answer-generation prompt is assembled

Cognee then constructs an LLM request with:

### System prompt

```text
Answer the question using the provided context.
Be as brief as possible.
```

See [answer_simple_question.txt](/Users/malikmuzzammilrafiq/Code/cognee/cognee/infrastructure/llm/prompts/answer_simple_question.txt:1).

### User prompt

Approximately:

```text
The question is: `What does Malik like?`
Answer using this sectioned context. Keep the answer brief and do not use
information outside the context.

Context:
`
## Relevant passages
Malik likes tea

## Relevant entities
Malik
- Malik likes Tea.

## Relevant facts
Malik likes tea.
`
```

See [hybrid_context_for_question.txt](/Users/malikmuzzammilrafiq/Code/cognee/cognee/infrastructure/llm/prompts/hybrid_context_for_question.txt:1).

The final answer is therefore generated by an LLM, but it is grounded in the retrieved graph and chunk context.

A likely response is:

```text
Malik likes tea.
```

## 11. Session-aware completion

Because the CLI passed:

```python
session_id="cli_chat"
```

and caching is enabled, completion goes through the session manager:

```python
generate_completion_with_session(
    session_id="cli_chat",
    query="What does Malik like?",
    context=<retrieved context>,
    used_graph_element_ids=<IDs>,
)
```

This does several things:

- includes relevant previous conversation turns;
- generates the grounded answer;
- stores the new question, context, and answer in the session;
- records which graph nodes and edges supported the answer.

The recorded graph-element IDs may include:

```text
node_ids:
- Malik entity ID
- Tea entity ID
- relevant DocumentChunk ID

edge_ids:
- Malik-likes-Tea edge ID
```

That association can later support feedback, usage tracking, or improvement operations.

After the first query, session memory approximately contains:

```text
Session: cli_chat
└── QA entry
    ├── question: "What does Malik like?"
    ├── context: "Malik likes tea..."
    ├── answer: "Malik likes tea."
    └── used_graph_element_ids:
        ├── nodes: [Malik, Tea, chunk]
        └── edges: [likes]
```

## 12. Results are normalized and tagged

The graph completion is wrapped as a recall response tagged with:

```json
{
  "_source": "graph",
  "text": "Malik likes tea."
}
```

If session search also found an earlier answer, Cognee may return another response tagged:

```json
{
  "_source": "session",
  "question": "What does Malik like?",
  "answer": "Malik likes tea."
}
```

The two lanes are merged:

```text
[
    session result(s),
    graph result(s)
]
```

Recall also logs the query and chosen search type in search history.

## 13. The CLI renders the answer

Back in [main.py](/Users/malikmuzzammilrafiq/Code/cognee-example/main.py:51), `print_recall()` examines each result and tries these fields:

```text
text
answer
content
```

It removes duplicate rendered strings, then prints:

```text
assistant> Malik likes tea.
```

If both session and graph return the exact same answer, the CLI normally prints it only once because it deduplicates identical strings.

If no result contains usable text, it prints:

```text
assistant> I could not find an answer in memory. Use /remember to add context.
```

## Concrete end-to-end example

Given this stored memory:

```text
/remember Malik likes tea
```

and this query:

```text
What does Malik like?
```

the approximate execution is:

```text
1. CLI receives "What does Malik like?"
2. Calls cognee.recall(
       datasets=["cli_memory"],
       session_id="cli_chat"
   )

3. Session lane:
   - tokenize question
   - search earlier QA entries
   - first time: no match

4. Graph lane:
   - resolve cli_memory dataset UUID
   - verify read permission
   - route to HYBRID_COMPLETION
   - embed "What does Malik like?"

5. Chunk search finds:
   "Malik likes tea"

6. Entity search finds:
   Malik

7. Graph expansion finds:
   Malik ──likes──▶ Tea

8. Edge search finds:
   "Malik likes tea."

9. Build LLM context:
   passage + entity neighborhood + fact

10. Ask LLM:
    answer only from supplied context

11. LLM returns:
    "Malik likes tea."

12. Store QA turn in session cli_chat

13. Return graph-tagged result

14. CLI prints:
    assistant> Malik likes tea.
```

In short, the sentence is queried through three complementary mechanisms:

```text
Chunk vectors  → recover the original supporting text
Entity vectors → locate Malik as the graph entry point
Graph edges    → recover the explicit Malik ─likes→ Tea fact
```

The retrieved evidence is then converted to text and given to an LLM to produce the short conversational answer.