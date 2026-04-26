# `QueryStreamConsumer` — WebSocket consumer documentation

This document explains the purpose and behavior of the `QueryStreamConsumer` WebSocket
consumer implemented in `apps/api/consumers.py`.

## Purpose

- Provides a WebSocket endpoint for streaming large-language-model (LLM) responses to
  clients token-by-token in real time.
- Typical URL: `ws://<host>/ws/stream/?token=<jwt_token>` where `token` is a JWT AccessToken.

## High-level flow

1. Client opens a WebSocket connection and includes a JWT access token as a query parameter.
2. Server validates the JWT; if invalid or missing, the connection is closed with code `4001`.
3. Client sends a JSON message with a `query` field (e.g. `{"query": "What is 2+2?"}`).
4. The consumer validates the request payload using `QueryRequestSerializer`.
5. The consumer constructs LLM `Message` objects (system + user) and asks the `LLMGateway`
   to `stream(...)` tokens using an `LLMConfig` set to `stream=True`.
6. Tokens are forwarded to the client as JSON messages of the form `{"token": "..."}`.
7. When streaming finishes, a final message `{"done": true}` is sent.

## Authentication

- The consumer extracts the `token` query parameter from `scope['query_string']`.
- It validates the token using `rest_framework_simplejwt.tokens.AccessToken`.
- On success the consumer records `user_id` and `username` from the token payload.
- On failure it logs and closes the connection (close code `4001`).

## Concurrency and timeouts

- The consumer spawns a background timeout task (`STREAM_TIMEOUT_SECONDS`, default 20s)
  to detect long-running/hung streams.
- The LLM stream is consumed asynchronously via `async for` semantics (the code uses
  `stream_task.__anext__()` inside a loop and `asyncio.wait_for` with a short per-iteration
  timeout to remain responsive).
- If the overall timeout elapses, the consumer sends an `{"error": "Stream timeout"}` message.

## Message schema

- Incoming (from client): JSON object with `query` string.
- Outgoing (server -> client):
  - `{"token": "<token_text>"}` — incremental token text delivered as received.
  - `{"done": true}` — indicates stream completion.
  - `{"error": "..."}` — error conditions (invalid JSON, validation error, stream error, timeout).

## Error handling

- Invalid JSON: returns `{"error": "Invalid JSON format"}`.
- Empty or invalid query: returns `{"error": "Query cannot be empty"}` or validation details.
- LLM stream exceptions: logged and returned to client as `{"error": "Stream error: ..."}`.

## Settings and configuration

- `LLM_DEFAULT_MODEL` (settings) — model string used when creating `LLMConfig`.
- `LLM_TIMEOUT` (settings) — per-request timeout used when constructing `LLMConfig`.
- `STREAM_TIMEOUT_SECONDS` (class constant) — overall stream timeout for the consumer.

## Example usage (client)

Client connects with a valid JWT and sends a JSON query. The client should append tokens
as they arrive and stop when receiving `{"done": true}`.

## Notes and considerations

- The consumer expects the `LLMGateway.stream()` method to be an asynchronous iterator
  that yields token strings. If provider implementations return different shapes,
  adapt the consumer accordingly.
- The consumer keeps no persistent session state beyond `username` and `user_id`.
- For production consider moving token extraction into an authentication middleware
  (Channels middleware) and using `scope['user']` instead of raw JWT parsing here.

---
File: apps/api/consumers.py
