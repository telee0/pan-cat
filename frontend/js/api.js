async function requestJson(path, options = {}) {
  const response = await fetch(path, {
    headers: { Accept: "application/json", ...(options.headers || {}) },
    ...options,
  });
  const payload = await response.json();
  if (!response.ok || !payload.success) {
    const err = payload.error || { code: "HTTP_ERROR", message: response.statusText };
    const error = new Error(err.message);
    error.code = err.code;
    error.retryable = Boolean(err.retryable);
    throw error;
  }
  return payload.data;
}

export const apiGet = (path) => requestJson(path, { method: "GET" });

export const apiPost = (path, body) =>
  requestJson(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const apiPut = (path, body) =>
  requestJson(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const apiDelete = (path) => requestJson(path, { method: "DELETE" });