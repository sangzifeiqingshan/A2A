import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, getToken, setToken } from '../src/api'

describe('真实 API 客户端契约（fetch 使用测试替身）', () => {
  const store = new Map<string, string>()
  const dispatchEvent = vi.fn()

  beforeEach(() => {
    store.clear()
    dispatchEvent.mockReset()
    vi.stubGlobal('sessionStorage', {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    })
    vi.stubGlobal('window', { setTimeout, clearTimeout, dispatchEvent })
  })
  afterEach(() => vi.unstubAllGlobals())

  it('只在 Bearer 头发送当前会话 token，并读取真实响应对象', async () => {
    setToken('fictional-test-token')
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] }), { status: 200 }))
    vi.stubGlobal('fetch', fetch)
    expect(await api('/sessions')).toEqual({ items: [] })
    const [path, options] = fetch.mock.calls[0]!
    expect(path).toBe('/api/v1/sessions')
    expect((options.headers as Headers).get('Authorization')).toBe('Bearer fictional-test-token')
    expect(String(path)).not.toContain('fictional-test-token')
  })

  it('401清除token并通知界面退出，不显示服务端任意错误文本', async () => {
    setToken('fictional-test-token')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ message: 'DO-NOT-DISPLAY-INTERNAL-DETAIL' }), { status: 401 })))
    await expect(api('/sessions')).rejects.toMatchObject({ status: 401, message: '登录已失效，请重新登录。' })
    expect(getToken()).toBeNull()
    expect(dispatchEvent).toHaveBeenCalledOnce()
  })

  it('网络失败不会伪装成成功结果', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network')))
    await expect(api('/sessions')).rejects.toBeInstanceOf(ApiError)
    await expect(api('/sessions')).rejects.toMatchObject({ code: 'NETWORK' })
  })
})
