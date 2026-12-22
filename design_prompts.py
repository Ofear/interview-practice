"""System design prompts for the practice design round."""

import re

PROMPTS = [
    {
        "id": "url-shortener",
        "title": "URL Shortener",
        "for_ai_roles": False,
        "brief": (
            "Design a service that turns long links into short ones, like a link shortener for marketing emails. "
            "Anyone who opens a short link is sent to the long one. "
            "Users also want simple click counts."
        ),
        "facts": [
            "100 million new short links per month.",
            "Reads are about 100 times more than writes: about 4,000 redirects per second on average, 20,000 at peak.",
            "A redirect should take under 50 ms at p99, not counting the network.",
            "Short codes are at most 7 characters, letters and digits.",
            "Links never expire unless the user deletes them.",
            "Users can choose a custom alias if it is free.",
            "Click counts can be up to a minute late.",
            "Out of scope: user accounts UI, link previews, spam detection.",
        ],
        "functional": [
            "Create a short link from a long URL, with an optional custom alias.",
            "Redirect a short link to its long URL.",
            "Show the click count for a link.",
            "Delete a link.",
        ],
        "non_functional": [
            "Redirects are fast: under 50 ms p99.",
            "Very high availability for redirects (99.99%).",
            "Short codes are unique and hard to guess in order.",
            "Scales to billions of stored links.",
        ],
        "estimates": [
            "Writes: 100 M / month / 2.6 M seconds = about 40 per second.",
            "Reads: 40 x 100 = 4,000 redirects per second; peak about 5x = 20,000.",
            "Storage: 100 M x 12 months x 5 years x 500 bytes = about 3 TB.",
            "Code space: 62^7 = about 3.5 trillion codes, far more than 6 billion links.",
        ],
        "topics": [
            {"name": "API design", "words": ["api", "endpoint", "post /", "get /", "rest"], "why": "The create and redirect calls shape the rest of the design."},
            {"name": "Short code generation", "words": ["base62", "base 62", "hash", "counter", "md5", "random code", "unique id", "snowflake"], "why": "The core problem is making short, unique codes without collisions."},
            {"name": "Redirect status", "words": ["301", "302", "redirect"], "why": "301 is cached by browsers and hides clicks; 302 keeps counting possible."},
            {"name": "Database choice", "words": ["database", "nosql", "key-value", "key value", "dynamodb", "cassandra", "postgres", "sql"], "why": "A simple key to URL lookup fits a key-value store well."},
            {"name": "Cache", "words": ["cache", "redis", "memcached", "cdn"], "why": "Reads are 100x writes, so a cache takes most of the load."},
            {"name": "Collisions and custom aliases", "words": ["collision", "alias", "conflict", "already taken", "unique constraint"], "why": "Two links must never share a code."},
            {"name": "Click analytics", "words": ["analytics", "click count", "kafka", "queue", "stream", "async"], "why": "Counting clicks must not slow down the redirect."},
            {"name": "Scaling reads", "words": ["replica", "read replica", "load balancer", "horizontal", "stateless"], "why": "Redirect servers must scale out to handle peaks."},
            {"name": "Sharding", "words": ["shard", "partition", "consistent hashing"], "why": "Billions of rows need to be split across machines."},
            {"name": "Security and abuse", "words": ["rate limit", "abuse", "guess", "predictable", "malware", "spam"], "why": "Codes in order can be guessed, and shorteners attract abuse."},
        ],
        "deep_dives": [
            "How exactly do you make a short code that is unique, and what happens when two servers create a link at the same time?",
            "Walk me through a redirect when the cache is cold. What is the slowest step?",
            "How do you count clicks without slowing down redirects?",
        ],
        "trade_offs": [
            "Hash of the URL or a global counter: what do you gain and lose with each?",
            "301 or 302 redirect: which one would you pick and why?",
        ],
        "example_links": [
            "client -> load balancer : GET /abc123",
            "load balancer -> redirect service",
            "redirect service -> cache : code lookup",
            "redirect service -> links db : on cache miss",
            "redirect service -> click queue : click event",
            "click queue -> analytics worker",
            "client -> create service : POST /links",
            "create service -> links db : insert code",
        ],
    },
    {
        "id": "rate-limiter",
        "title": "API Rate Limiter",
        "for_ai_roles": False,
        "brief": (
            "Design a rate limiter that sits in front of a public API. "
            "Each customer has a limit, like 1,000 requests per minute, and extra requests must be rejected. "
            "The API runs on many servers in two regions."
        ),
        "facts": [
            "About 50,000 customers with API keys.",
            "Total traffic is 200,000 requests per second at peak.",
            "The limiter may add at most 5 ms at p99.",
            "Limits are per API key and can differ by plan: free 60 per minute, paid up to 10,000 per minute.",
            "Short bursts of up to 2x the limit for a few seconds are fine.",
            "Two regions; a small over-limit across regions (about 5%) is acceptable.",
            "Rejected calls get HTTP 429 with a retry-after header.",
            "Out of scope: billing and DDoS protection at the network layer.",
        ],
        "functional": [
            "Allow or reject each request based on the customer's limit.",
            "Support different limits per plan and per endpoint.",
            "Tell the client when it can retry.",
            "Let admins change a limit without a deploy.",
        ],
        "non_functional": [
            "Adds less than 5 ms at p99.",
            "Keeps working if the limiter store is slow or down (fail open or closed by choice).",
            "Accurate enough: under 5% over the limit.",
            "Scales to 200,000 requests per second.",
        ],
        "estimates": [
            "200,000 requests per second means 200,000 counter checks per second.",
            "State: 50,000 keys x a few counters x 50 bytes = a few MB, fits in memory.",
            "One Redis node handles about 100,000 simple operations per second, so 3-4 shards with headroom.",
        ],
        "topics": [
            {"name": "Algorithm", "words": ["token bucket", "leaky bucket", "fixed window", "sliding window", "sliding log"], "why": "The algorithm decides burst handling and accuracy."},
            {"name": "Where it runs", "words": ["gateway", "middleware", "sidecar", "api gateway", "reverse proxy"], "why": "Placement decides latency and what every service gets for free."},
            {"name": "Shared counter store", "words": ["redis", "memcached", "central store", "shared state", "counter"], "why": "Many servers need one view of each customer's usage."},
            {"name": "Atomic updates", "words": ["atomic", "lua", "incr", "race condition", "compare and set"], "why": "Two servers updating one counter at once can let extra calls through."},
            {"name": "Local cache and batching", "words": ["local cache", "in memory", "in-memory", "batch", "sync"], "why": "A local count with periodic sync cuts latency and store load."},
            {"name": "Failure mode", "words": ["fail open", "fail closed", "fallback", "timeout", "circuit breaker"], "why": "The API must not go down because the limiter store is down."},
            {"name": "Multi-region", "words": ["region", "multi-region", "replication", "global limit"], "why": "Global limits across regions are hard to keep exact."},
            {"name": "Client response", "words": ["429", "retry-after", "retry after", "header", "backoff"], "why": "Clients need a clear signal to slow down."},
            {"name": "Config of limits", "words": ["config", "rules", "plan", "per endpoint", "dynamic"], "why": "Limits change by plan and must update without a deploy."},
            {"name": "Sharding by key", "words": ["shard", "partition", "consistent hashing", "hash the key"], "why": "Counters for one key should live on one node."},
        ],
        "deep_dives": [
            "Show me the token bucket update step by step. How do you keep it correct with two servers at once?",
            "Redis is down for 30 seconds. What happens to the API?",
            "How do you enforce one global limit across two regions?",
        ],
        "trade_offs": [
            "Fixed window or sliding window: what goes wrong at the window edge?",
            "Exact counting on every call or local counts with sync: where is the bottleneck?",
        ],
        "example_links": [
            "client -> api gateway : request with API key",
            "api gateway -> rate limiter",
            "rate limiter -> redis : check and add tokens",
            "rate limiter -> config service : limits per plan",
            "api gateway -> backend service : if allowed",
            "api gateway -> client : 429 if limited",
        ],
    },
    {
        "id": "chat-messaging",
        "title": "Chat Messaging",
        "for_ai_roles": False,
        "brief": (
            "Design a chat app for teams: one-to-one chats and group channels. "
            "Messages should show up for online users right away, and offline users see them when they come back."
        ),
        "facts": [
            "50 million daily active users.",
            "Each user sends about 40 messages per day.",
            "Groups have up to 1,000 members.",
            "Delivery to online users should take under 500 ms.",
            "Keep message history forever; users scroll back and search.",
            "Show sent, delivered and read status for one-to-one chats only.",
            "Users are mostly in one region; plan for a second region later.",
            "Out of scope: voice and video calls, end-to-end encryption.",
        ],
        "functional": [
            "Send and receive messages in one-to-one chats and groups.",
            "Keep history and load older messages on scroll.",
            "Show online status and read receipts.",
            "Push notifications to offline users.",
        ],
        "non_functional": [
            "Messages arrive in order within a chat.",
            "No message is lost once the server confirms it.",
            "Under 500 ms delivery for online users.",
            "Highly available; the app keeps working if one server dies.",
        ],
        "estimates": [
            "50 M x 40 = 2 billion messages per day = about 23,000 per second, peak about 70,000.",
            "Storage: 2 B x 200 bytes = 400 GB per day, about 150 TB per year.",
            "Open connections: about 10 M users online at once; at 50,000 per server that is 200 connection servers.",
        ],
        "topics": [
            {"name": "Real-time connection", "words": ["websocket", "web socket", "long polling", "persistent connection", "sse", "server-sent events"], "why": "Pushing messages fast needs an open connection to each client."},
            {"name": "Connection routing", "words": ["presence", "session", "which server", "connection registry", "gateway"], "why": "The system must know which server holds each user's connection."},
            {"name": "Message store", "words": ["cassandra", "hbase", "database", "partition key", "nosql", "storage"], "why": "A huge, write-heavy history needs a store partitioned by chat."},
            {"name": "Ordering", "words": ["order", "sequence", "timestamp", "message id", "snowflake"], "why": "Messages must appear in the same order for everyone."},
            {"name": "Fan-out to groups", "words": ["fan-out", "fan out", "pub/sub", "pubsub", "group members", "broadcast"], "why": "A message to 1,000 members must reach each of them."},
            {"name": "Message queue", "words": ["queue", "kafka", "message broker", "rabbitmq"], "why": "A queue absorbs spikes and decouples sending from delivery."},
            {"name": "Offline delivery", "words": ["offline", "push notification", "apns", "fcm", "inbox", "sync"], "why": "Users who are not connected still need their messages."},
            {"name": "Delivery guarantees", "words": ["ack", "acknowledg", "retry", "at least once", "idempotent", "dedup"], "why": "Retries without dedup create duplicate messages."},
            {"name": "Read receipts", "words": ["read receipt", "delivered", "seen", "last read"], "why": "Status updates are frequent and must stay cheap."},
            {"name": "Cache of recent messages", "words": ["cache", "redis", "recent messages"], "why": "Most reads are the latest page of a chat."},
            {"name": "Search", "words": ["search", "elasticsearch", "index"], "why": "History search needs its own index."},
        ],
        "deep_dives": [
            "User A sends a message to user B, who is online on another server. Walk me through every hop.",
            "How do you keep messages in order when two people in a group send at the same moment?",
            "A user's phone was offline for two days. How does it catch up?",
        ],
        "trade_offs": [
            "Fan-out on write to each member's inbox, or fan-out on read from the channel: which fits groups of 1,000?",
            "WebSockets or long polling: what do you trade?",
        ],
        "example_links": [
            "client -> chat gateway : websocket",
            "chat gateway -> message service : send",
            "message service -> message store : append",
            "message service -> queue : new message event",
            "queue -> delivery service",
            "delivery service -> chat gateway : push to online users",
            "delivery service -> push service : offline users",
        ],
    },
    {
        "id": "news-feed",
        "title": "News Feed",
        "for_ai_roles": False,
        "brief": (
            "Design the home feed of a social app. "
            "Users follow other users and see their posts, newest first, when they open the app."
        ),
        "facts": [
            "300 million daily active users.",
            "Each user opens the feed about 10 times a day.",
            "About 20 million new posts per day.",
            "A user follows 200 accounts on average; some stars have 50 million followers.",
            "The first page of the feed should load in under 300 ms.",
            "Feed order is newest first; ranking is out of scope for now.",
            "A new post may take up to 1 minute to appear in followers' feeds.",
            "Out of scope: comments, ads, media upload.",
        ],
        "functional": [
            "Create a post.",
            "Follow and unfollow users.",
            "Read the home feed with paging.",
        ],
        "non_functional": [
            "Feed loads in under 300 ms.",
            "Highly available; a slightly stale feed is fine.",
            "Handles users with millions of followers.",
            "Scales to 300 M daily users.",
        ],
        "estimates": [
            "Feed reads: 300 M x 10 / 86,400 = about 35,000 per second, peak about 100,000.",
            "Post writes: 20 M / 86,400 = about 230 per second.",
            "Fan-out on write: 230 posts x 200 followers = about 46,000 feed inserts per second.",
            "Feed cache: 300 M users x 500 post ids x 8 bytes = about 1.2 TB.",
        ],
        "topics": [
            {"name": "Fan-out on write", "words": ["fan-out on write", "fan out on write", "push model", "precompute", "pre-compute"], "why": "Building feeds when a post is created makes reads fast."},
            {"name": "Fan-out on read", "words": ["fan-out on read", "fan out on read", "pull model", "on read", "merge at read"], "why": "Building feeds at read time avoids huge writes for stars."},
            {"name": "Celebrity problem", "words": ["celebrity", "hybrid", "star", "hot user", "many followers"], "why": "A post from an account with 50 M followers cannot be pushed to every feed."},
            {"name": "Feed cache", "words": ["cache", "redis", "memcached", "timeline cache"], "why": "Reads must come from memory to meet 300 ms."},
            {"name": "Post store", "words": ["database", "post store", "cassandra", "postgres", "sql", "nosql"], "why": "Posts need durable storage apart from the feed lists."},
            {"name": "Social graph", "words": ["follow", "graph", "followers table", "social graph"], "why": "Fan-out needs a fast list of followers."},
            {"name": "Async workers", "words": ["queue", "kafka", "worker", "async", "background job"], "why": "Fan-out must not block the user who posts."},
            {"name": "Pagination", "words": ["pagination", "paging", "cursor", "offset", "infinite scroll"], "why": "Cursor paging keeps pages stable while new posts arrive."},
            {"name": "Sharding", "words": ["shard", "partition", "consistent hashing"], "why": "Feeds and posts are too big for one machine."},
            {"name": "Media via CDN", "words": ["cdn", "object storage", "s3", "blob"], "why": "Images and videos should not pass through the feed servers."},
        ],
        "deep_dives": [
            "A star with 50 million followers posts. What happens, step by step?",
            "How does paging work when new posts arrive while the user scrolls?",
            "The feed cache for a user is empty after a restart. How do you rebuild it?",
        ],
        "trade_offs": [
            "Push, pull or hybrid: which would you pick and where is the cost?",
            "How much of each feed would you keep in the cache, and what does that cost in memory?",
        ],
        "example_links": [
            "client -> post service : POST /posts",
            "post service -> post db",
            "post service -> fanout queue : new post",
            "fanout queue -> fanout worker",
            "fanout worker -> feed cache : add post id to followers",
            "client -> feed service : GET /feed",
            "feed service -> feed cache",
            "feed service -> post db : load post details",
        ],
    },
    {
        "id": "file-storage",
        "title": "File Upload and Storage",
        "for_ai_roles": False,
        "brief": (
            "Design a service where users upload, store and share files, like a simple cloud drive. "
            "Files can be large, and users want uploads to resume after a network drop."
        ),
        "facts": [
            "20 million daily active users.",
            "Each active user uploads 2 files per day on average; average size 5 MB.",
            "Files can be up to 10 GB.",
            "Downloads are about 3 times more than uploads.",
            "Uploads must resume after a dropped connection.",
            "Files are kept until the user deletes them; deleted files stay in trash 30 days.",
            "Users share files by link with view-only access.",
            "Out of scope: real-time co-editing and desktop sync clients.",
        ],
        "functional": [
            "Upload a file, with resume for large files.",
            "Download a file.",
            "Share a file by link.",
            "List and delete files.",
        ],
        "non_functional": [
            "No file is ever lost (very high durability).",
            "Large uploads survive network drops.",
            "Downloads are fast worldwide.",
            "Access control is always checked.",
        ],
        "estimates": [
            "Uploads: 20 M x 2 = 40 M files per day = about 460 per second.",
            "New data: 40 M x 5 MB = 200 TB per day, about 73 PB per year.",
            "Download bandwidth: 3 x 200 TB / 86,400 = about 7 GB per second.",
        ],
        "topics": [
            {"name": "Object storage", "words": ["object storage", "s3", "blob", "gcs", "bucket"], "why": "File bytes belong in cheap, durable object storage, not in a database."},
            {"name": "Metadata database", "words": ["metadata", "database", "postgres", "sql", "file table"], "why": "Names, owners and sharing rules need a queryable store."},
            {"name": "Chunked upload", "words": ["chunk", "multipart", "resumable", "resume", "part"], "why": "Large files must upload in parts so a drop does not restart everything."},
            {"name": "Direct upload with signed URLs", "words": ["presigned", "pre-signed", "signed url", "direct upload"], "why": "Clients upload straight to storage so app servers do not carry the bytes."},
            {"name": "CDN for downloads", "words": ["cdn", "edge", "cache"], "why": "Popular files download faster and cheaper from the edge."},
            {"name": "Integrity checks", "words": ["checksum", "hash", "md5", "sha", "integrity"], "why": "Each chunk must arrive without corruption."},
            {"name": "Deduplication", "words": ["dedup", "deduplication", "content hash", "same file"], "why": "Storing the same bytes once saves a lot of space."},
            {"name": "Access control and sharing", "words": ["permission", "access control", "acl", "share link", "token", "auth"], "why": "Only the right people may read a file."},
            {"name": "Durability and replication", "words": ["replication", "replica", "durability", "erasure coding", "backup"], "why": "Losing a user's file is the worst failure."},
            {"name": "Background processing", "words": ["queue", "worker", "virus scan", "thumbnail", "async"], "why": "Scans and previews must run without blocking the upload."},
        ],
        "deep_dives": [
            "Walk me through uploading a 5 GB file on a bad connection.",
            "How do you make sure only allowed users can download a shared file, even through the CDN?",
            "How would you delete a file that is stored once but owned by two users after dedup?",
        ],
        "trade_offs": [
            "Upload through your servers or straight to storage with signed URLs: what do you gain and lose?",
            "Is deduplication worth its cost in complexity and privacy?",
        ],
        "example_links": [
            "client -> upload service : start upload",
            "upload service -> metadata db : create file record",
            "upload service -> client : signed URLs per chunk",
            "client -> object storage : PUT chunks",
            "object storage -> scan worker : upload done event",
            "client -> cdn : GET file",
            "cdn -> object storage : on cache miss",
        ],
    },
    {
        "id": "notification-service",
        "title": "Notification Service",
        "for_ai_roles": False,
        "brief": (
            "Design a service that other teams call to send notifications: push, email and SMS. "
            "It must respect user preferences and never spam a user with duplicates."
        ),
        "facts": [
            "About 100 million notifications per day; peaks of 10x during big campaigns.",
            "Mix: 70% push, 25% email, 5% SMS.",
            "Urgent notifications (like login codes) should go out in under 5 seconds.",
            "Marketing notifications can wait minutes and respect quiet hours.",
            "Users set preferences per channel and per type, and can opt out.",
            "Third-party providers (for email, SMS, push) can fail or slow down.",
            "Each notification should be sent at most once to the user.",
            "Out of scope: building the email or SMS provider itself.",
        ],
        "functional": [
            "Accept send requests from other services, with templates.",
            "Pick channels based on user preferences.",
            "Send through providers, with retries.",
            "Track delivery status.",
        ],
        "non_functional": [
            "Urgent messages in under 5 seconds.",
            "No duplicate sends.",
            "Handles 10x peaks without losing messages.",
            "One slow provider does not block others.",
        ],
        "estimates": [
            "100 M / 86,400 = about 1,200 per second on average, 12,000 at peak.",
            "SMS: 5% = 5 M per day; at about 1 cent each that is about $50,000 per day, so dedup matters.",
            "Status records: 100 M x 300 bytes = 30 GB per day.",
        ],
        "topics": [
            {"name": "Message queue", "words": ["queue", "kafka", "sqs", "rabbitmq", "broker"], "why": "A queue absorbs campaign peaks and decouples callers from sending."},
            {"name": "Priority queues", "words": ["priority", "urgent", "separate queue", "high priority"], "why": "Login codes must not wait behind a marketing blast."},
            {"name": "Per-channel workers", "words": ["worker", "consumer", "per channel", "email worker", "sms worker"], "why": "Each channel scales and fails on its own."},
            {"name": "User preferences", "words": ["preference", "opt out", "opt-out", "unsubscribe", "quiet hours"], "why": "Sending against a user's choice breaks trust and sometimes the law."},
            {"name": "Idempotency and dedup", "words": ["idempotent", "idempotency", "dedup", "duplicate", "exactly once"], "why": "Retries must not send the same message twice."},
            {"name": "Retries and backoff", "words": ["retry", "backoff", "dead letter", "dlq"], "why": "Providers fail; messages should be retried safely."},
            {"name": "Provider failover", "words": ["provider", "fallback", "failover", "circuit breaker", "twilio", "sendgrid"], "why": "One provider outage should not stop all sends."},
            {"name": "Templates", "words": ["template", "localization", "i18n"], "why": "Callers send data, and the service renders the right text."},
            {"name": "Rate limiting per user", "words": ["rate limit", "throttle", "frequency cap"], "why": "Users should not get 20 messages in a minute."},
            {"name": "Delivery tracking", "words": ["status", "tracking", "delivered", "webhook", "analytics"], "why": "Teams need to know what was sent and opened."},
        ],
        "deep_dives": [
            "The SMS provider times out, but maybe it sent the message. How do you avoid sending it twice?",
            "A campaign sends 50 million emails while users also log in with SMS codes. How do codes stay fast?",
            "Where and when do you check user preferences and quiet hours?",
        ],
        "trade_offs": [
            "At-least-once with dedup or at-most-once: which is right for login codes and for marketing?",
            "One shared queue or one per channel and priority: what does each cost?",
        ],
        "example_links": [
            "caller service -> notification api : POST /notify",
            "notification api -> preference service : check user settings",
            "notification api -> priority queue : urgent",
            "notification api -> bulk queue : marketing",
            "priority queue -> channel workers",
            "bulk queue -> channel workers",
            "channel workers -> provider : send",
            "channel workers -> status db : record result",
        ],
    },
    {
        "id": "rag-assistant",
        "title": "RAG Assistant over Company Documents",
        "for_ai_roles": True,
        "brief": (
            "Design an assistant that answers employee questions using the company's internal documents: wikis, PDFs and tickets. "
            "Answers must cite their sources, and people must only see content they are allowed to read."
        ),
        "facts": [
            "20,000 employees; about 5,000 questions per hour at peak.",
            "2 million documents, about 50 GB of text; 10,000 documents change per day.",
            "Answer should start streaming in under 2 seconds and finish in under 10.",
            "Every answer must cite the documents it used.",
            "Document permissions come from the source systems and change often.",
            "A changed document should be searchable within 15 minutes.",
            "Budget: under $0.02 per question on average.",
            "Out of scope: training our own LLM and voice input.",
        ],
        "functional": [
            "Ingest and index documents from several sources.",
            "Answer a question with citations.",
            "Respect each user's document permissions.",
            "Collect thumbs up or down feedback.",
        ],
        "non_functional": [
            "No answer leaks a document the user cannot read.",
            "First token in under 2 seconds.",
            "Fresh index within 15 minutes of a change.",
            "Cost under $0.02 per question.",
        ],
        "estimates": [
            "Chunks: 50 GB / 2 KB per chunk = about 25 M chunks.",
            "Vectors: 25 M x 1,024 dimensions x 4 bytes = about 100 GB, so it needs a vector DB or compression.",
            "Peak: 5,000 questions per hour = about 1.4 per second; each uses about 4,000 prompt tokens.",
            "Cost: 4,000 tokens at about $3 per million = $0.012 per question, inside the budget.",
        ],
        "topics": [
            {"name": "Ingestion pipeline", "words": ["ingest", "ingestion", "connector", "crawler", "pipeline", "etl"], "why": "Documents from many sources must be pulled in and kept fresh."},
            {"name": "Chunking", "words": ["chunk", "chunking", "split", "overlap"], "why": "Chunk size decides what the retriever can find and quote."},
            {"name": "Embeddings", "words": ["embedding", "embed", "vector"], "why": "Semantic search needs every chunk turned into a vector."},
            {"name": "Vector database", "words": ["vector db", "vector database", "vector store", "pgvector", "pinecone", "faiss", "ann", "hnsw"], "why": "25 M vectors need an approximate nearest neighbor index."},
            {"name": "Hybrid search and reranking", "words": ["hybrid", "bm25", "keyword search", "rerank", "reranker", "cross-encoder"], "why": "Keywords catch names and codes that embeddings miss; reranking fixes the order."},
            {"name": "Permissions", "words": ["permission", "acl", "access control", "filter by user", "row level", "authorization"], "why": "The assistant must never show text a user cannot open in the source."},
            {"name": "Prompt and citations", "words": ["prompt", "citation", "cite", "source", "grounding", "context window"], "why": "Answers must be built from the retrieved text and point back to it."},
            {"name": "Hallucination guard", "words": ["hallucination", "i don't know", "refuse", "guardrail", "faithfulness"], "why": "When retrieval finds nothing, the model must say so instead of inventing."},
            {"name": "Evaluation", "words": ["eval", "evaluation", "golden set", "test set", "llm judge", "recall@k", "feedback"], "why": "You cannot improve retrieval or prompts without measuring them."},
            {"name": "Freshness and updates", "words": ["incremental", "re-index", "reindex", "webhook", "change feed", "freshness"], "why": "Changed or deleted documents must update the index quickly."},
            {"name": "Cost and latency", "words": ["cache", "streaming", "token", "cost", "smaller model", "latency"], "why": "Token use drives both cost and the time to answer."},
        ],
        "deep_dives": [
            "How do you make sure a user never gets an answer built from a document they cannot read, even right after their access is removed?",
            "Answers are often wrong for questions about product codes. How do you find out why and fix it?",
            "Walk me through what happens from a document edit in the wiki to it showing up in answers.",
        ],
        "trade_offs": [
            "Filter permissions before retrieval or after: what breaks with each?",
            "Bigger chunks with more context or smaller chunks with better precision: how would you decide?",
        ],
        "example_links": [
            "source systems -> ingestion worker : changed docs",
            "ingestion worker -> embedding service : chunks",
            "embedding service -> vector db : vectors with ACL tags",
            "user -> assistant api : question",
            "assistant api -> retriever : query and user groups",
            "retriever -> vector db : filtered search",
            "assistant api -> llm : prompt with chunks",
            "assistant api -> user : answer with citations",
        ],
    },
    {
        "id": "llm-gateway",
        "title": "LLM Serving Gateway",
        "for_ai_roles": True,
        "brief": (
            "Design a gateway that all teams in a company use to call LLMs. "
            "It routes to many models from several providers and self-hosted GPUs, enforces quotas per team, and tracks cost."
        ),
        "facts": [
            "200 internal teams; about 1,000 requests per second at peak.",
            "Models: 3 external providers and 2 self-hosted open models on 40 GPUs.",
            "Average request: 2,000 input tokens and 300 output tokens; most responses are streamed.",
            "Each team has a monthly token budget and a requests-per-minute limit.",
            "The gateway may add at most 50 ms before the first token.",
            "If a provider fails, traffic should move to a backup model when the team allows it.",
            "Prompts can hold customer data; logs must hide personal data.",
            "Out of scope: training or fine-tuning models.",
        ],
        "functional": [
            "One API for many models, with streaming.",
            "Quotas and rate limits per team.",
            "Fallback to another model when one fails.",
            "Usage and cost reports per team.",
        ],
        "non_functional": [
            "Adds under 50 ms before the first token.",
            "Highly available; one provider outage is not a company outage.",
            "Accurate cost tracking.",
            "Personal data is not stored in logs.",
        ],
        "estimates": [
            "Tokens: 1,000 req/s x 2,300 tokens = 2.3 M tokens per second at peak.",
            "Open streams: 1,000 req/s x about 8 s per stream = about 8,000 streams open at once.",
            "Usage events: 1,000 per second x 200 bytes = about 17 GB per day.",
        ],
        "topics": [
            {"name": "Unified API", "words": ["unified api", "one api", "openai compatible", "adapter", "abstraction"], "why": "Teams should switch models without rewriting code."},
            {"name": "Routing", "words": ["routing", "router", "model selection", "route"], "why": "Each request must go to the right model, provider and region."},
            {"name": "Quotas and rate limits", "words": ["quota", "rate limit", "budget", "token bucket", "tokens per minute"], "why": "One team must not use up shared capacity or budget."},
            {"name": "Streaming", "words": ["stream", "streaming", "sse", "server-sent events", "websocket"], "why": "Long answers must flow to the user token by token."},
            {"name": "Fallback and retries", "words": ["fallback", "failover", "retry", "circuit breaker", "backup model"], "why": "Providers fail often; traffic must move without a code change."},
            {"name": "GPU serving and batching", "words": ["gpu", "batching", "continuous batching", "vllm", "kv cache", "autoscal"], "why": "Self-hosted models are cheap only if GPUs stay busy."},
            {"name": "Usage metering and cost", "words": ["metering", "usage", "cost", "billing", "token count"], "why": "Teams are charged by tokens, so counts must be exact."},
            {"name": "Caching", "words": ["cache", "prompt cache", "semantic cache", "redis"], "why": "Repeated prompts can skip the model and save cost."},
            {"name": "Security and privacy", "words": ["pii", "redact", "personal data", "api key", "auth", "secret"], "why": "Prompts carry sensitive data and provider keys must stay hidden."},
            {"name": "Observability", "words": ["observability", "metrics", "logging", "tracing", "latency", "dashboard"], "why": "Teams need latency, errors and cost per model to make choices."},
            {"name": "Async queue for batch jobs", "words": ["queue", "batch api", "async", "priority"], "why": "Offline jobs should not compete with live traffic."},
        ],
        "deep_dives": [
            "A team's budget runs out in the middle of a streamed answer. What happens?",
            "Provider A starts timing out for 20% of calls. Walk me through how traffic moves.",
            "How do you keep the 40 GPUs busy without making live users wait?",
        ],
        "trade_offs": [
            "Count tokens before the call (estimate) or after (exact): where does each fail?",
            "Self-hosted open models or external providers: what decides for a given team?",
        ],
        "example_links": [
            "team service -> llm gateway : POST /chat with team key",
            "llm gateway -> quota service : check budget",
            "llm gateway -> router : pick model",
            "router -> provider a : stream",
            "router -> gpu cluster : stream",
            "llm gateway -> usage queue : tokens used",
            "usage queue -> billing worker",
        ],
    },
    {
        "id": "llm-eval-pipeline",
        "title": "Evaluation Pipeline for LLM Features",
        "for_ai_roles": True,
        "brief": (
            "Design a system that tests LLM features before and after release, like a support reply writer and a summarizer. "
            "Every prompt or model change should get a score, and a bad change should be blocked."
        ),
        "facts": [
            "15 LLM features owned by 8 teams.",
            "Each feature has a test set of 500 to 2,000 cases.",
            "About 40 prompt or model changes per day across teams.",
            "A full eval run should finish in under 30 minutes.",
            "Scores come from exact checks, LLM-as-judge and some human review.",
            "Production sends 1% of real traffic, with personal data removed, for online checks.",
            "Eval budget is $5,000 per month.",
            "Out of scope: training the models themselves.",
        ],
        "functional": [
            "Store versioned test sets per feature.",
            "Run evals on each change and compare to the baseline.",
            "Block a release when scores drop.",
            "Monitor live quality from sampled traffic.",
        ],
        "non_functional": [
            "Results can be repeated for the same inputs and versions.",
            "Under 30 minutes per run.",
            "Stays inside the cost budget.",
            "Clear reports that people trust.",
        ],
        "estimates": [
            "Runs: 40 changes x 1,000 cases = 40,000 model calls per day, plus 40,000 judge calls.",
            "Tokens: 80,000 calls x 2,000 tokens = 160 M tokens per day.",
            "Cost: at about $1 per million tokens with a small judge, about $160 per day, so the judge model and sample size matter for the $5,000 budget.",
            "Speed: 1,000 cases in 30 minutes needs about 1 call per second per run, so run cases in parallel.",
        ],
        "topics": [
            {"name": "Test set management", "words": ["test set", "dataset", "golden set", "golden", "versioned", "test cases"], "why": "Scores only mean something against a fixed, versioned set."},
            {"name": "Metrics", "words": ["metric", "accuracy", "exact match", "bleu", "rouge", "score", "rubric"], "why": "Each feature needs a metric that matches what users care about."},
            {"name": "LLM as judge", "words": ["llm judge", "llm-as-judge", "llm as judge", "judge model", "grader"], "why": "Open-ended answers need a model to grade them at scale."},
            {"name": "Judge calibration", "words": ["calibrat", "human label", "agreement", "bias", "human review"], "why": "A judge must agree with humans or its scores are noise."},
            {"name": "CI gate", "words": ["ci", "gate", "block", "threshold", "regression", "pull request"], "why": "A bad prompt change should not reach users."},
            {"name": "Baseline comparison", "words": ["baseline", "compare", "a/b", "diff", "pairwise", "statistical"], "why": "Changes are judged against the current version, with noise in mind."},
            {"name": "Run orchestration", "words": ["orchestrat", "queue", "worker", "parallel", "job"], "why": "Thousands of calls must run in parallel inside 30 minutes."},
            {"name": "Reproducibility", "words": ["reproducib", "seed", "temperature", "version", "pin"], "why": "The same inputs and versions should give the same score."},
            {"name": "Online monitoring", "words": ["online", "production", "sampling", "drift", "monitor", "live traffic"], "why": "Offline sets miss what real users do."},
            {"name": "Results store and dashboard", "words": ["dashboard", "report", "results store", "database", "history"], "why": "Teams need to see scores over time and dig into failed cases."},
            {"name": "Cost control", "words": ["cost", "budget", "cache", "sample", "cheaper model"], "why": "Judge calls on every change get expensive fast."},
        ],
        "deep_dives": [
            "How do you know the LLM judge is right? What would you do if it disagrees with humans 30% of the time?",
            "A score drops from 82% to 80%. Is that a real drop or noise? How do you decide to block?",
            "How do new failure cases from production get into the test set?",
        ],
        "trade_offs": [
            "Bigger test sets give stable scores but cost more and run slower. How would you size them?",
            "A strong judge model or a cheap one with more human review: where would you spend the budget?",
        ],
        "example_links": [
            "developer -> ci : prompt change",
            "ci -> eval service : start run",
            "eval service -> test set store : load cases",
            "eval service -> run queue : one job per case",
            "run queue -> eval workers",
            "eval workers -> llm gateway : feature call and judge call",
            "eval workers -> results db : scores",
            "eval service -> ci : pass or block",
        ],
    },
    {
        "id": "pdf-to-crm-agent",
        "title": "PDF to CRM Extraction Agent",
        "for_ai_roles": True,
        "brief": (
            "Design an agent that reads business PDFs such as sales orders and invoices sent by email, pulls out the key fields, and creates records in the company's CRM. "
            "Wrong data in the CRM is costly, so people must review unsure cases."
        ),
        "facts": [
            "About 30,000 PDFs per day from 3,000 customers, mostly during work hours.",
            "Documents are 1 to 20 pages; about 30% are scanned images, not text.",
            "Fields per sales order: customer, order number, dates, currency, totals and 5 to 200 line items.",
            "A record should reach the CRM within 10 minutes of the email.",
            "Goal: 98% field accuracy on auto-approved records.",
            "Reviewers can handle about 3,000 documents per day.",
            "The CRM API allows 100 writes per second.",
            "Out of scope: building the CRM and handwriting recognition.",
        ],
        "functional": [
            "Receive PDFs from email and upload.",
            "Extract fields and line items into a fixed schema.",
            "Validate and match to existing customers and products.",
            "Send unsure cases to human review, then write to the CRM.",
        ],
        "non_functional": [
            "98% field accuracy on auto-approved records.",
            "Within 10 minutes from email to CRM.",
            "No document lost or written twice.",
            "Full audit trail of what the agent did.",
        ],
        "estimates": [
            "30,000 PDFs in a 10-hour day = about 1 per second; peak about 3 per second.",
            "Pages: 30,000 x 5 pages = 150,000 pages per day; 30% scanned = 45,000 pages of OCR.",
            "Review: 3,000 per day is 10%, so the confidence bar must auto-approve about 90%.",
            "CRM: about 1 record plus 20 line items per second, well under 100 writes per second.",
        ],
        "topics": [
            {"name": "Ingestion and queue", "words": ["queue", "ingest", "email", "inbox", "kafka", "sqs", "event"], "why": "Bursts of emails must not overload extraction."},
            {"name": "OCR and parsing", "words": ["ocr", "scan", "layout", "text extraction", "pdf parser", "vision model"], "why": "Scanned pages need OCR before any field can be read."},
            {"name": "LLM extraction with schema", "words": ["schema", "json", "structured output", "function calling", "extraction prompt", "llm"], "why": "A fixed output schema makes results checkable."},
            {"name": "Validation rules", "words": ["validation", "validate", "sum check", "totals match", "business rules", "check"], "why": "Line items should add up to the total; dates and currency must be valid."},
            {"name": "Confidence and human review", "words": ["confidence", "human in the loop", "human-in-the-loop", "review queue", "reviewer", "threshold"], "why": "Only unsure cases should go to people."},
            {"name": "Entity matching", "words": ["matching", "entity resolution", "lookup", "fuzzy match", "dedup", "existing customer"], "why": "The order must link to the right customer and products already in the CRM."},
            {"name": "Agent tools", "words": ["agent", "tool", "tool call", "crm api", "search customer"], "why": "The agent needs safe tools to look up and write CRM data."},
            {"name": "Idempotent writes", "words": ["idempotent", "idempotency", "duplicate", "exactly once", "retry"], "why": "A retry must not create the same order twice."},
            {"name": "Rate limit to CRM", "words": ["rate limit", "throttle", "backoff", "batch"], "why": "The CRM accepts only 100 writes per second."},
            {"name": "Evaluation and feedback", "words": ["eval", "evaluation", "accuracy", "ground truth", "feedback", "corrections"], "why": "Reviewer fixes are free labels to measure and improve accuracy."},
            {"name": "Audit and security", "words": ["audit", "log", "pii", "permission", "encryption", "trace"], "why": "Business data needs a record of every change and who made it."},
        ],
        "deep_dives": [
            "How do you decide which documents skip review? What makes a field 'sure'?",
            "A 200-line order is too long for one model call. How do you extract it without losing lines?",
            "The CRM write fails halfway through the line items. What happens next?",
        ],
        "trade_offs": [
            "One general LLM for all layouts or templates per big customer: what is the cost of each?",
            "A free-acting agent with tools or a fixed pipeline with LLM steps: which is safer here?",
        ],
        "example_links": [
            "email inbox -> ingest service : new PDF",
            "ingest service -> document queue",
            "document queue -> extraction worker",
            "extraction worker -> ocr service : scanned pages",
            "extraction worker -> llm : fields as JSON",
            "extraction worker -> validator : totals and lookups",
            "validator -> review queue : low confidence",
            "validator -> crm writer : approved",
        ],
    },
]

AI_ROLE_WORDS = re.compile(
    r"\b(ai|ml|llm|llms|genai|gen ai|machine learning|applied ai|data scientist|forward deployed|fde)\b",
    re.IGNORECASE,
)


def prompt_by_id(prompt_id):
    return next((p for p in PROMPTS if p["id"] == prompt_id), None)


def prompts_for_role(role):
    """AI prompts first for AI or ML roles, then the classic ones."""
    ai_prompts = [p for p in PROMPTS if p["for_ai_roles"]]
    classic_prompts = [p for p in PROMPTS if not p["for_ai_roles"]]
    if AI_ROLE_WORDS.search(role or ""):
        return ai_prompts + classic_prompts
    return classic_prompts + ai_prompts
