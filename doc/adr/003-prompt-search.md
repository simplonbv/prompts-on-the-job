# ADR-003: Prompt search

**Status:** draft

One of the main features of the Prompts on the Job platform is to make it easy
to find suitable prompts. Searching is done through either the Kik-OS platform,
or via the MCP server. This architecture design record documents how prompts are
searched.

## Requirements

- *Must* search in Dutch text.
- *Must* sort search results by relevance.
- *Must* allow for aliases, synonyms, etc.
- *Must* be able to search for local terms, acronyms, etc.
- *Should* support search-while-typing so a UI can show immediate suggestions.
- *Should* not need an external service (e.g. a remote embedding service).

## Assumptions

- The library will contain at most a few thousand prompts.
- PostgreSQL is the only database we need to support.

## Decision

We will combine two search strategies:

- an embedding vector, using the
  [`clips/e5-small-trm-nl`](https://huggingface.co/clips/e5-small-trm-nl) model
- a substring search for each word in the query

The embedding finds prompts with a similar meaning, even if they use different
words. The substring search is added to improve searches for exact strings
(names, acronyms, local terminology) and to improve searches using partial
words. An embedding will not know that *verga* will become *vergadering*, but a
substring search will still find it.

A prompt is found if it contains all words from the query, in any order, or if
its embedding is close enough to that of the query.

The substring search ignores common Dutch words such as *de*, *het*, *een* and
*is*, and punctuation around words: a search for *Wat is de Woo?* only looks for
*Woo*. We use the list of Dutch stop words from PostgreSQL, with a few extra
pronouns and question words. The embedding is always created from the full
query. A query with only common words therefore only finds prompts with a
similar meaning.

Kik-OS has two places to search for prompts: the gallery, which is the page with
all prompts, and the prompt picker, which is used to select a prompt in a chat
with Kiki. Both use the same search logic, so they sort results the same way.

A search only looks at the prompts a user has access to: the shared prompts, and
the prompts of their own municipality. Prompts from other municipalities are
never included.

### Order of the results

Every prompt that is found is placed in the first group that applies:

1. prompts with all words in the title
2. prompts with all words anywhere in the title, summary, description or body
3. prompts which only have a similar meaning

The groups are not mixed: the result is all of group 1, followed by all of group
2, and then all of group 3. There is no combined score, and no maximum number of
prompts per group. An exact match is therefore never hidden below a prompt that
only has a similar meaning.

Within a group prompts are sorted by the cosine distance between their embedding
and that of the query, closest first. Prompts without an embedding come last in
their group. For example, a search for *verslag* could give this result:

| Position | Prompt | Group | Distance |
| -- | -- | -- | -- |
| 1 | Verslag maken van een overleg | 1 | 0.30 |
| 2 | Vergaderverslag controleren | 1 | 0.36 |
| 3 | Actiepunten verzamelen (*verslag* is in the body) | 2 | 0.41 |
| 4 | Notulen uitwerken | 3 | 0.33 |

*Notulen uitwerken* is closer in meaning than the two prompts above it, but is
shown last because it does not contain the word *verslag*.

Prompts from a municipality and the shared prompts are stored in separate
database schemas. The results are always a single list, sorted by these rules:
where a prompt is stored does not influence its position.

Prompts with an equal distance are sorted by date, newest first. If the
embedding service is not available group 3 is empty, and the other groups are
sorted by date. If a user selects another order in the gallery, for example by
title, the groups are not used.

### Embedding model

`clips/e5-small-trm-nl` is trained for Dutch, small enough to run without a GPU
(41M parameters, 82 MB) and has an MIT license. These are the retrieval scores
from the [MTEB-NL benchmark](https://arxiv.org/html/2509.12340v1) for the models
we considered. Higher is better.

| Model | Parameters | Retrieval score |
| -- | -- | -- |
| `paraphrase-multilingual-MiniLM-L12-v2` | 118M | 37.7 |
| `multilingual-e5-small` | 118M | 53.1 |
| **`clips/e5-small-trm-nl`** | 41M | 56.0 |
| `clips/e5-large-trm-nl` | 355M | 58.2 |
| `bge-m3` | 568M | 60.0 |

The larger models score slightly better, but need far more resources.

We may want to switch to another model later. Embeddings from different models
can not be compared, so every embedding is stored together with the name of its
model. A search only uses embeddings from the current model. After a switch,
prompts with an old embedding can only be found with the substring search until
`update_embeddings --only-missing` has replaced it.

The model is not a setting: the text prefixes and the maximum distance depend on
the model, and must be changed at the same time.

### Embedding service

The model runs in a separate service, using [Text Embeddings
Inference](https://github.com/huggingface/text-embeddings-inference) (TEI). We
host this service ourselves, so prompts and queries are not sent to an external
party. Both Kik-OS and the MCP server can use it.

The embeddings for prompts are created by Kik-OS when a prompt is saved, and
stored in PostgreSQL using [pgvector](https://github.com/pgvector/pgvector).
When searching only the query needs a new embedding. This is the flow for a
search via the MCP server:

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant A as Agent<br>(Copilot / GovChat-NL)
    participant MCP
    participant E AS Embedding service
    participant SQL@{ "type" : "database" } AS Database

    U ->> A: I want to compare our polcies with<br>the coalition agreement
    A ->>+ MCP: Search prompts
    MCP ->> E: Create embedding
    E ->> MCP: "[0.019, -0.491, 0.317, ...]"
    MCP ->> SQL: Search prompts
    SQL ->> MCP: List of prompts
    MCP ->>- A: List of prompts
    A ->> U: List of prompts
```

## Consequences

- There is an extra service to deploy and monitor. If it is not available
  searches only use the substring search.
- Prompts saved while the embedding service is not available have no embedding.
  The `update_embeddings --only-missing` command must be run regularly to add
  them.
- PostgreSQL must have the pgvector extension.
- The maximum distance between a query and a prompt depends on the model. The
  current value is based on a test with twenty prompts, and must be checked
  again with the real prompt library.
- The model only reads the first 512 tokens of a prompt, which is roughly 350 to
  400 Dutch words. Text after that can only be found with the substring search.
- There is no index for the embeddings: every search compares all prompts. This
  is fast enough for a few thousand prompts and never misses a result. An index
  can be added if the library becomes much larger.

## Rejected alternatives

### Only use embeddings

Embeddings are unreliable for names, acronyms and partial words. A larger model
does not solve this: [research on Dutch
retrieval](https://arxiv.org/pdf/2608.02112) shows that adding keyword search
also improves the results for a much larger model. Search would also stop
working if the embedding service is not available.

### Reciprocal Rank Fusion

Reciprocal Rank Fusion (RRF) is a common method to combine the results of
multiple searches. It requires that each search sorts its results by relevance,
which a substring search does not do.

### PostgreSQL full-text search

Full-text search supports Dutch word forms, but does not split compound words: a
search for *verslag* will not find *vergaderverslag*. It can be added later if
the order of the text matches is not good enough.

### Trigram search

The PostgreSQL `pg_trgm` extension can find words with typos, but does not work
well for short terms such as *Wmo* and *Woo*. It can be added later if typos
turn out to be a common problem.

### Run the model inside Kik-OS

This does not need an extra service, but every Kik-OS process has to load the
model. The [fastembed](https://github.com/qdrant/fastembed) library does not
include the chosen model, and other options require adding PyTorch or converting
the model ourselves. The MCP server would also need its own implementation.
