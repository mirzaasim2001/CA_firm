/**
 * Raises Node's default undici fetch timeouts.
 *
 * The proxy route's fetch() to the API can legitimately take several minutes
 * when running the local Ollama model on CPU - especially on a cold start,
 * where Ollama has to load the model into memory first. Node's undici client
 * has a hard 300s headers timeout by default, which was killing those requests
 * with UND_ERR_HEADERS_TIMEOUT and surfacing as a generic "Could not reach the
 * API" in the browser even though the Python API was working the whole time.
 *
 * Side-effect import only - importing this file once is enough, module
 * caching means setGlobalDispatcher only runs once per process.
 */
import { Agent, setGlobalDispatcher } from "undici";

const TIMEOUT_MS = 15 * 60 * 1000; // 15 minutes

setGlobalDispatcher(
  new Agent({
    headersTimeout: TIMEOUT_MS,
    bodyTimeout: TIMEOUT_MS,
  }),
);
