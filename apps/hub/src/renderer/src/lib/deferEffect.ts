/**
 * Inicia trabalho assíncrono de um efeito fora do corpo síncrono dele.
 *
 * As regras do React Compiler (`react-hooks/set-state-in-effect`) recusam
 * efeitos que chamam, de forma síncrona, uma função que faz `setState`: o
 * React re-renderiza em cascata antes de pintar. Carregadores como
 * `load()`/`refresh()` limpam mensagens e ligam `loading` antes do `await`,
 * exatamente esse caso. Agendar a chamada numa microtarefa mantém o mesmo
 * comportamento observável (o carregamento começa logo após o commit) sem a
 * renderização síncrona extra, e o retorno cancela a chamada se o efeito for
 * desfeito antes dela (StrictMode, troca rápida de dependências).
 */
export function deferEffect(task: () => unknown): () => void {
  let active = true
  void Promise.resolve().then(() => {
    if (active) return task()
    return undefined
  })
  return () => {
    active = false
  }
}
