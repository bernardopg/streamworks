import { expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend, type RealBackend, type RealBackendOptions } from './realBackend'

// AUD-42 (COV-12): aba Operações → Execuções contra o control_room_server.py
// real. Run-state, snapshots e ponteiro são sintéticos e gravados antes de o
// servidor subir; os run_ids são inventados.
//
// - Host só de publicação (`publish-source.json` com `role: publish-target`):
//   sem botão de ativar, a dica aparece uma vez e o POST de ativação dá 409
//   sem tocar no `playlists/current.json`.
// - Backend local comum: o botão existe e a ativação troca o ponteiro.

const HOUR = 3_600_000
const BASE_RUN = 'e2e-base-0000'
const DAILY_OK = 'e2e-daily-ok-0001'
const DAILY_HUNG = 'e2e-daily-hung-0002'
const VOD_OK = 'e2e-vod-ok-0003'

function iso(msAgo: number): string {
  // Mesmo formato do tools/ci/run_state.py (UTC, segundos, `+00:00`): o
  // histórico ordena pelo texto de `started_at`.
  return new Date(Date.now() - msAgo).toISOString().replace(/\.\d{3}Z$/, '+00:00')
}

function scenario(publishTarget: boolean): RealBackendOptions {
  return {
    publishTarget,
    snapshots: [BASE_RUN, DAILY_OK],
    currentRunId: BASE_RUN,
    runState: [
      {
        run_id: DAILY_OK,
        kind: 'daily',
        preset: 'balanced',
        status: 'completed',
        exit_code: 0,
        started_at: iso(2 * HOUR),
        finished_at: iso(1 * HOUR),
        duration: '1h00m',
        // Sem log na raiz: os números só podem vir do próprio estado.
        log: '/app/logs/pipeline-e2e.log',
        results: { total: 1234, valid: 987, published: 950, invalid: 247, cache_hits: 321 },
      },
      {
        run_id: VOD_OK,
        kind: 'vod',
        preset: 'vod',
        status: 'completed',
        exit_code: 0,
        started_at: iso(30 * HOUR),
        finished_at: iso(29 * HOUR),
      },
      {
        // Daily interrompido sem estado terminal, como o da migração.
        run_id: DAILY_HUNG,
        kind: 'daily',
        preset: 'balanced',
        status: 'running',
        started_at: iso(72 * HOUR + 10 * 60_000),
      },
    ],
  }
}

async function openHistory(page: Page, backend: RealBackend) {
  await page.goto(`${backend.baseUrl}/app/#/operations/history`)
  await expect(page.getByRole('navigation', { name: 'Seções de Operações' })
    .getByRole('link', { name: 'Execuções' })).toHaveAttribute('aria-current', 'page')
  const history = page.getByLabel('Histórico de playlists e execuções')
  await expect(history.getByRole('listitem')).toHaveCount(3)
  return history
}

function runItem(page: Page, runId: string) {
  return page.getByLabel('Histórico de playlists e execuções').getByRole('listitem')
    .filter({ hasText: `${runId.slice(0, 12)}…` })
}

async function expand(page: Page, runId: string) {
  const item = runItem(page, runId)
  await item.getByRole('button').first().click()
  await expect(item.getByText('Snapshot em disco', { exact: true })).toBeVisible()
  return item
}

/** POST pela própria página: mesma origem, cookie HttpOnly do token de controle. */
async function postActivate(page: Page, runId: string) {
  return page.evaluate(async id => {
    const response = await fetch('/api/run-history/activate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ run_id: id }),
    })
    return { status: response.status, body: await response.json() as { ok?: boolean; error?: string } }
  }, runId)
}

function pointerRunId(backend: RealBackend): string | null {
  const raw = backend.readRootFile('playlists/current.json')
  return raw ? String((JSON.parse(raw) as { run_id?: unknown }).run_id ?? '') : null
}

test.describe.configure({ mode: 'serial' })

test.describe('host só de publicação', () => {
  let backend: RealBackend

  test.beforeAll(async () => {
    backend = await startRealBackend(scenario(true))
  })

  test.afterAll(async () => {
    await backend?.close()
  })

  test.afterEach(async ({ page: _page }, testInfo) => {
    if (testInfo.status !== testInfo.expectedStatus) {
      await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
    }
  })

  test('API recusa ativar e explica onde ativar', async ({ page }) => {
    const response = await page.request.get(`${backend.baseUrl}/api/run-history?limit=30`)
    expect(response.status()).toBe(200)
    const body = await response.json() as {
      can_activate: boolean
      activate_hint: string | null
      runs: { run_id: string; status: string; reason: string | null; has_snapshot: boolean }[]
    }
    expect(body.can_activate).toBe(false)
    expect(body.activate_hint).toContain('snapshot-rollback')
    expect(body.runs.map(run => run.run_id)).toEqual([DAILY_OK, VOD_OK, DAILY_HUNG])
    const hung = body.runs.find(run => run.run_id === DAILY_HUNG)
    expect(hung).toMatchObject({ status: 'interrupted', reason: 'sem conclusão há 72h' })
    // O arquivo do run não é reescrito: a interrupção é só leitura.
    const state = JSON.parse(backend.readRootFile(`data/run-state/run-${DAILY_HUNG}.json`) ?? '{}') as { status?: string }
    expect(state.status).toBe('running')
  })

  test('Execuções: ordem, resultados do estado, interrompido e dica sem botão', async ({ page }) => {
    const hint = (await (await page.request.get(`${backend.baseUrl}/api/run-history`)).json() as { activate_hint: string }).activate_hint
    const history = await openHistory(page, backend)

    // Mais recente primeiro: daily concluído (2 h), VOD (30 h), daily parado (72 h).
    const items = history.getByRole('listitem')
    await expect(items.nth(0)).toContainText(`${DAILY_OK.slice(0, 12)}…`)
    await expect(items.nth(0)).toContainText('Pipeline diário')
    await expect(items.nth(1)).toContainText('Pipeline VOD')
    await expect(items.nth(2)).toContainText(`${DAILY_HUNG.slice(0, 12)}…`)

    // A dica aparece uma vez, acima da lista, e não por run.
    await expect(page.getByText(hint, { exact: true })).toHaveCount(1)

    // Números do `results` gravado no run-state (não há log na raiz).
    const ok = runItem(page, DAILY_OK)
    await expect(ok).toContainText('concluído')
    for (const [value, label] of [['987', 'válidos'], ['247', 'inválidos'], ['950', 'publicados']]) {
      await expect(ok.getByText(label, { exact: true }).locator('xpath=preceding-sibling::div[1]')).toHaveText(value)
    }

    const hung = runItem(page, DAILY_HUNG)
    await expect(hung).toContainText('interrompido')
    await expect(hung).toContainText('sem conclusão há 72h')
    await expect(history.getByText('em execução', { exact: true })).toHaveCount(0)

    // Nem o run com snapshot íntegro e fora do ar oferece ativação.
    const expanded = await expand(page, DAILY_OK)
    await expect(expanded.getByText('Total testado', { exact: true }).locator('xpath=following-sibling::div[1]')).toHaveText('1.234')
    await expect(expanded.getByText('Cache hits', { exact: true }).locator('xpath=following-sibling::div[1]')).toHaveText('321')
    await expect(expanded.getByText('Snapshot em disco', { exact: true }).locator('xpath=following-sibling::div[1]')).toHaveText('sim')
    await expect(page.getByRole('button', { name: 'Usar esta playlist no frontend' })).toHaveCount(0)
    await expect(expanded.getByText(/Sem snapshot em disco/)).toHaveCount(0)

    const expandedHung = await expand(page, DAILY_HUNG)
    await expect(expandedHung.getByText('Motivo', { exact: true }).locator('xpath=following-sibling::div[1]')).toHaveText('sem conclusão há 72h')
    await expect(page.getByRole('button', { name: 'Usar esta playlist no frontend' })).toHaveCount(0)
    await expect(page.getByText(hint, { exact: true })).toHaveCount(1)
  })

  test('POST de ativação responde 409 com a dica e não troca o current.json', async ({ page }) => {
    const hint = (await (await page.request.get(`${backend.baseUrl}/api/run-history`)).json() as { activate_hint: string }).activate_hint
    const before = backend.readRootFile('playlists/current.json')
    expect(pointerRunId(backend)).toBe(BASE_RUN)

    await openHistory(page, backend)
    const result = await postActivate(page, DAILY_OK)
    expect(result.status).toBe(409)
    expect(result.body).toEqual({ ok: false, error: hint })
    expect(backend.readRootFile('playlists/current.json')).toBe(before)

    // Depois de recarregar, nada mudou na tela: nenhum run foi ao ar.
    await page.reload()
    await expect(page.getByLabel('Histórico de playlists e execuções').getByRole('listitem')).toHaveCount(3)
    await expect(page.getByText('no ar agora')).toHaveCount(0)
  })
})

test.describe('backend local comum', () => {
  let backend: RealBackend

  test.beforeAll(async () => {
    backend = await startRealBackend(scenario(false))
  })

  test.afterAll(async () => {
    await backend?.close()
  })

  test.afterEach(async ({ page: _page }, testInfo) => {
    if (testInfo.status !== testInfo.expectedStatus) {
      await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
    }
  })

  test('API permite ativar e não manda dica', async ({ page }) => {
    const body = await (await page.request.get(`${backend.baseUrl}/api/run-history`)).json() as {
      can_activate: boolean
      activate_hint: string | null
    }
    expect(body.can_activate).toBe(true)
    expect(body.activate_hint).toBeNull()
  })

  test('botão de ativar existe e publica o snapshot no current.json', async ({ page }) => {
    await openHistory(page, backend)
    await expect(page.getByText(/só recebe a publicação/)).toHaveCount(0)
    await expect(page.getByText('A ativação de runs é feita na máquina de cálculo.')).toHaveCount(0)

    // Sem snapshot, o run interrompido não oferece o botão, só a explicação.
    const hung = await expand(page, DAILY_HUNG)
    await expect(hung.getByText('Sem snapshot em disco — não pode ser publicada sem revalidar.')).toBeVisible()
    await expect(hung.getByRole('button', { name: 'Usar esta playlist no frontend' })).toHaveCount(0)

    const ok = await expand(page, DAILY_OK)
    const activate = ok.getByRole('button', { name: 'Usar esta playlist no frontend' })
    await expect(activate).toBeVisible()
    expect(pointerRunId(backend)).toBe(BASE_RUN)

    page.once('dialog', dialog => void dialog.accept())
    await activate.click()
    await expect.poll(() => pointerRunId(backend)).toBe(DAILY_OK)
    await expect(runItem(page, DAILY_OK)).toContainText('no ar agora')
  })
})
