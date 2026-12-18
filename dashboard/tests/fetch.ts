/** The typed client sends a Request, the older helpers a path. */
export function requestPath(input: RequestInfo | URL): string {
  return input instanceof Request ? new URL(input.url).pathname : String(input)
}

/** The JSON a request sent. */
export async function requestBody(input: RequestInfo | URL): Promise<unknown> {
  return input instanceof Request ? input.clone().json() : null
}

/** The typed client calls fetch after its middleware, so wait a turn for the call. */
export function settled(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0))
}
