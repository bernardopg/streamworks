/**
 * Portão de escrita para ReadableStream cujo produtor vive mais que o consumidor.
 *
 * O consumidor (renderer trocando de canal, fetch abortado) fecha o controller
 * por fora, via `cancel()`. Produtores assíncronos — stdout do ffmpeg, laço de
 * segmentos HLS — ainda entregam alguns chunks depois disso, e `enqueue`/`close`
 * num controller fechado lançam `ERR_INVALID_STATE`. Em handler de evento
 * síncrono isso vira `uncaughtException` e derruba o processo main inteiro.
 *
 * O portão centraliza o estado `closed` fora de `start()`, para que `cancel()`
 * consiga marcá-lo, e trata qualquer throw residual como fechamento.
 */
export interface StreamGate<T> {
  attach(controller: ReadableStreamDefaultController<T>): void;
  enqueue(chunk: T): void;
  close(): void;
  error(err: unknown): void;
  /** Chamado no `cancel()` do stream: o controller já está fechado. */
  release(): void;
  readonly closed: boolean;
}

export function createStreamGate<T>(): StreamGate<T> {
  let controller: ReadableStreamDefaultController<T> | null = null;
  let closed = false;

  return {
    attach(next) {
      controller = next;
    },
    enqueue(chunk) {
      if (closed || !controller) return;
      try {
        controller.enqueue(chunk);
      } catch {
        closed = true;
      }
    },
    close() {
      if (closed || !controller) return;
      closed = true;
      try {
        controller.close();
      } catch {
        // já fechado por fora; nada a fazer
      }
    },
    error(err) {
      if (closed || !controller) return;
      closed = true;
      try {
        controller.error(err);
      } catch {
        // idem
      }
    },
    release() {
      closed = true;
    },
    get closed() {
      return closed;
    },
  };
}
