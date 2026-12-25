export interface RuntimeConfig {
  wsPort?: number;
  version?: string;
}

export interface UploadRecipeResponse {
  ok: boolean;
  name?: string;
  flows?: string[];
  flowCount?: number;
  nodeCount?: number;
  error?: string;
}

let runtimeConfigPromise: Promise<RuntimeConfig> | null = null;

export function apiGet<T>(path: string): Promise<T> {
  return fetch(path, {headers: {'Accept': 'application/json'}}).then((r) => {
    if (!r.ok) throw new Error(`HTTP ${r.status} on ${path}`);
    return r.json() as Promise<T>;
  });
}

export function getRuntimeConfig(forceRefresh = false): Promise<RuntimeConfig> {
  if (!runtimeConfigPromise || forceRefresh) {
    runtimeConfigPromise = apiGet<RuntimeConfig>('/api/config').catch(() => ({} as RuntimeConfig));
  }
  return runtimeConfigPromise;
}

export function uploadRecipe(file: File): Promise<UploadRecipeResponse> {
  return fetch(`/api/upload?filename=${encodeURIComponent(file.name)}`, {
    method: 'POST',
    body: file,
  }).then(async (r) => {
    const j = (await r.json()) as UploadRecipeResponse;
    if (!r.ok && j && !j.error) j.error = `HTTP ${r.status}`;
    return j;
  });
}
