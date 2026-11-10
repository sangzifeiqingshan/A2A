const TOKEN_KEY = 'datainsight.access_token'

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token)
  else sessionStorage.removeItem(TOKEN_KEY)
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body) headers.set('Content-Type', 'application/json')
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  // Analysis may legitimately run up to the backend budget (220s); keep a margin.
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), 300000)
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, { ...options, headers, signal: controller.signal })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError(0, 'TIMEOUT', '请求等待超时。任务可能仍在执行，请刷新当前会话核对结果。')
    }
    throw new ApiError(0, 'NETWORK', '无法连接服务，请检查后端是否已启动。')
  } finally {
    window.clearTimeout(timer)
  }
  const body = await response.json().catch(() => null) as Record<string, unknown> | null
  if (!response.ok) {
    if (response.status === 401) {
      setToken(null)
      window.dispatchEvent(new Event('datainsight:unauthorized'))
    }
    const code = typeof body?.code === 'string' ? body.code : 'REQUEST_FAILED'
    const messages: Record<number, string> = {
      401: '登录已失效，请重新登录。',
      403: '当前账号没有此操作的权限。',
      404: '会话或结果不存在，或不属于当前账号。',
      409: '请求发生冲突，请刷新后重试。',
      422: '输入内容不符合要求，请检查后重试。',
      429: '请求过于频繁，请稍后再试。',
    }
    throw new ApiError(response.status, code, messages[response.status] ?? '服务暂时无法完成请求，请稍后重试。')
  }
  return body as T
}
