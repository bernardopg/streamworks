import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { exportLibrary, importLibrary, installAddon } from '@/api/client'
import type { LibraryImportSummary } from '@/api/client'
import LibraryTransferPanel from './LibraryTransferPanel'

vi.mock('@/api/client', () => ({ exportLibrary: vi.fn(), importLibrary: vi.fn(), installAddon: vi.fn() }))

const summary: LibraryImportSummary = {
  ok: true, applied: false,
  favorites: { new: 1, existing: 2, waiting: 6, over_limit: 3 }, progress: { new: 4, updated: 1, unchanged: 5, over_limit: 7 }, ignored: 1,
  addons: [
    { id: 'a', name: 'Bom', url: 'https://a.example.test/manifest.json', state: 'new' },
    { id: 'b', name: 'Fora', url: 'https://b.example.test/manifest.json', state: 'new' },
    { id: 'c', name: 'Com token', url: '', state: 'needs_url' },
    { id: 'd', name: 'Já tenho', url: '', state: 'installed' },
  ],
}
const file = (text: string) => new File([text], 'biblioteca.json', { type: 'application/json' })
const pick = (chosen: File) => userEvent.upload(screen.getByLabelText('Arquivo da biblioteca'), chosen)

beforeEach(() => { for (const mock of [exportLibrary, importLibrary, installAddon]) vi.mocked(mock).mockReset() })
afterEach(() => vi.restoreAllMocks())

describe('LibraryTransferPanel', () => {
  it('exporta o documento do servidor como arquivo', async () => {
    vi.mocked(exportLibrary).mockResolvedValue({ format: 'streamworks-library', version: 1 })
    let saved: Blob | undefined
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: (blob: Blob) => { saved = blob; return 'blob:x' }, revokeObjectURL: vi.fn() }))
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    render(<LibraryTransferPanel />)
    await userEvent.click(screen.getByRole('button', { name: 'Exportar biblioteca' }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(JSON.parse(await saved!.text())).toEqual({ format: 'streamworks-library', version: 1 })
    vi.unstubAllGlobals()
  })

  it('mostra o resumo, só aplica depois de confirmar e instala os addons um a um', async () => {
    vi.mocked(importLibrary).mockResolvedValueOnce(summary).mockResolvedValueOnce({ ...summary, applied: true })
    vi.mocked(installAddon).mockResolvedValueOnce({ ok: true } as never).mockRejectedValueOnce(new Error('sem resposta'))
    const onImported = vi.fn()
    render(<LibraryTransferPanel onImported={onImported} />)
    await pick(file('{"format":"streamworks-library"}'))
    const review = await screen.findByRole('region', { name: 'Resumo da importação' })
    expect(review).toHaveTextContent('Favoritos: 1 novo, 2 que você já tem, 6 à espera de canal no catálogo ou de vaga na lista, 3 além do limite.')
    expect(review).toHaveTextContent('Progresso: 4 títulos novos, 1 atualizado, 5 sem mudança, 7 sem espaço.')
    expect(review).toHaveTextContent('Bom (https://a.example.test/manifest.json)')
    expect(review).toHaveTextContent('Instale com a sua URL: Com token.')
    expect(review).toHaveTextContent('1 item inválido será ignorado')
    expect(importLibrary).toHaveBeenCalledTimes(1)
    expect(installAddon).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('button', { name: 'Confirmar importação' }))
    const result = await screen.findByRole('status')
    expect(importLibrary).toHaveBeenLastCalledWith({ format: 'streamworks-library' }, true)
    expect(result).toHaveTextContent('1 favorito novo e 5 títulos atualizados.')
    expect(result).toHaveTextContent('Bom: instalado.')
    expect(result).toHaveTextContent('Fora: sem resposta')
    expect(onImported).toHaveBeenCalled()
  })

  it('cancelar não muda nada', async () => {
    vi.mocked(importLibrary).mockResolvedValue({ ...summary, ignored: 0, addons: [], favorites: { new: 0, existing: 0, waiting: 0, over_limit: 0 } })
    render(<LibraryTransferPanel />)
    await pick(file('{}'))
    await userEvent.click(await screen.findByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('region')).toBeNull()
    expect(importLibrary).toHaveBeenCalledTimes(1)
  })

  it('recusa arquivo ilegível, grande demais ou de outro formato', async () => {
    render(<LibraryTransferPanel />)
    await pick(file('{'))
    expect(await screen.findByRole('alert')).toHaveTextContent('não é um JSON válido')
    const big = file('{}')
    Object.defineProperty(big, 'size', { value: 9 * 1024 * 1024 })
    await pick(big)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('grande demais'))
    vi.mocked(importLibrary).mockRejectedValue('não é uma exportação')
    await pick(file('[]'))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('não é uma exportação'))
  })
})
